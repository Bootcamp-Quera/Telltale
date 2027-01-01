"""Case lifecycle, ownership, agent queues, and case closure."""

from datetime import datetime, timezone

from sqlalchemy import desc, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload, selectinload

from app.core.errors import ConflictError, ForbiddenError, NotFoundError
from app.models import Case, HistoryEvent, Item, Message, Reservation, Trip, User
from app.models.enums import (
    CaseStatus,
    EventType,
    ItemType,
    MessageStatus,
    ReservationStatus,
    SenderType,
    UserRole,
)
from app.schemas.case import CaseClose, CaseCreate
from app.services.assistant import recover_stale_case_streams


def _case_query():
    return select(Case).options(
        joinedload(Case.trip).joinedload(Trip.vehicle),
        joinedload(Case.trip).joinedload(Trip.passenger),
        joinedload(Case.assignee),
        selectinload(Case.messages),
    )


async def create_case(session: AsyncSession, user: User, body: CaseCreate) -> Case:
    existing = await session.scalar(
        _case_query().join(Trip).where(
            Trip.passenger_id == user.id,
            Case.trip_id == body.trip_id,
            Case.client_request_id == body.client_request_id,
        )
    )
    if existing is not None:
        return existing

    trip = await session.scalar(
        select(Trip).where(Trip.id == body.trip_id, Trip.passenger_id == user.id)
    )
    if trip is None:
        raise NotFoundError("Trip not found")

    case = Case(
        trip_id=trip.id,
        client_request_id=body.client_request_id,
        item_type=body.item_type,
        status=CaseStatus.ASSISTANT,
        version=1,
    )
    session.add(case)
    try:
        await session.flush()
        session.add(
            Message(
                case_id=case.id,
                sender_type=SenderType.PASSENGER,
                sender_id=user.id,
                client_message_id=body.client_message_id,
                body=body.description,
                status=MessageStatus.COMPLETE,
            )
        )
        session.add(
            HistoryEvent(
                case_id=case.id,
                actor_id=user.id,
                event_type=EventType.CASE_CREATED,
            )
        )
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        existing = await session.scalar(
            _case_query().join(Trip).where(
                Trip.passenger_id == user.id,
                Case.trip_id == body.trip_id,
                Case.client_request_id == body.client_request_id,
            )
        )
        if existing is not None:
            return existing
        raise ConflictError("Could not create case") from exc

    return await session.scalar(_case_query().where(Case.id == case.id))


async def get_passenger_case(session: AsyncSession, user: User, case_id: int) -> Case:
    case = await session.scalar(
        _case_query()
        .join(Trip)
        .where(Case.id == case_id, Trip.passenger_id == user.id)
    )
    if case is None:
        raise NotFoundError("Case not found")
    return case


async def get_agent_case(session: AsyncSession, case_id: int) -> Case:
    case = await session.scalar(_case_query().where(Case.id == case_id))
    if case is None:
        raise NotFoundError("Case not found")
    return case


async def list_passenger_cases(session: AsyncSession, user: User) -> list[Case]:
    result = await session.scalars(
        _case_query()
        .join(Trip)
        .where(Trip.passenger_id == user.id)
        .order_by(desc(Case.updated_at))
    )
    return list(result.unique())


async def list_agent_cases(
    session: AsyncSession,
    user: User,
    queue: str,
    tracking_code: str | None,
    item_type: ItemType | None,
    limit: int,
    offset: int,
) -> list[Case]:
    query = _case_query()
    if queue == "waiting":
        query = query.where(Case.status == CaseStatus.WAITING_AGENT, Case.assignee_id.is_(None))
    elif queue == "mine":
        query = query.where(Case.assignee_id == user.id, Case.status != CaseStatus.CLOSED)
    elif queue == "closed":
        query = query.where(Case.status == CaseStatus.CLOSED)
    else:
        raise ForbiddenError("Unknown queue")

    if tracking_code and tracking_code.strip():
        query = query.where(Case.tracking_code.icontains(tracking_code.strip(), autoescape=True))
    if item_type is not None:
        query = query.where(Case.item_type == item_type)

    result = await session.scalars(
        query.order_by(desc(Case.updated_at)).limit(limit).offset(offset)
    )
    return list(result.unique())


async def request_agent(session: AsyncSession, user: User, case_id: int) -> Case:
    case = await session.scalar(
        select(Case)
        .join(Trip)
        .where(Case.id == case_id, Trip.passenger_id == user.id)
        .with_for_update()
    )
    if case is None:
        raise NotFoundError("Case not found")
    if case.status == CaseStatus.CLOSED:
        raise ConflictError("Closed case cannot be transferred to support")
    if case.status == CaseStatus.ASSISTANT:
        case.status = CaseStatus.WAITING_AGENT
        session.add(
            HistoryEvent(
                case_id=case.id,
                actor_id=user.id,
                event_type=EventType.AGENT_REQUESTED,
            )
        )
        await session.commit()
    await recover_stale_case_streams(session, case.id)
    return await get_passenger_case(session, user, case_id)


async def claim_case(session: AsyncSession, agent: User, case_id: int) -> Case:
    case = await session.scalar(select(Case).where(Case.id == case_id).with_for_update())
    if case is None:
        raise NotFoundError("Case not found")
    if case.status != CaseStatus.WAITING_AGENT or case.assignee_id is not None:
        raise ConflictError("Case has already been claimed or is not waiting")

    case.assignee_id = agent.id
    case.status = CaseStatus.IN_PROGRESS
    session.add(
        HistoryEvent(
            case_id=case.id,
            actor_id=agent.id,
            event_type=EventType.CASE_ACCEPTED,
            target_user_id=agent.id,
        )
    )
    # Interrupt any active assistant response; only complete rows are visible as completed.
    await session.execute(
        update(Message)
        .where(Message.case_id == case.id, Message.status == MessageStatus.STREAMING)
        .values(status=MessageStatus.INTERRUPTED, body="")
    )
    await session.commit()
    return await get_agent_case(session, case_id)


async def transfer_case(
    session: AsyncSession,
    agent: User,
    case_id: int,
    target_id: int,
) -> Case:
    case = await session.scalar(select(Case).where(Case.id == case_id).with_for_update())
    if case is None:
        raise NotFoundError("Case not found")
    if case.assignee_id != agent.id or case.status != CaseStatus.IN_PROGRESS:
        raise ForbiddenError("Only the assigned agent can transfer this case")

    target = await session.scalar(
        select(User).where(User.id == target_id, User.role == UserRole.AGENT)
    )
    if target is None:
        raise NotFoundError("Target agent not found")
    if target.id == agent.id:
        raise ConflictError("Case is already assigned to this agent")

    case.assignee_id = target.id
    session.add(
        HistoryEvent(
            case_id=case.id,
            actor_id=agent.id,
            target_user_id=target.id,
            event_type=EventType.CASE_TRANSFERRED,
        )
    )
    await session.commit()
    return await get_agent_case(session, case_id)


async def list_agents(session: AsyncSession) -> list[User]:
    result = await session.scalars(
        select(User).where(User.role == UserRole.AGENT).order_by(User.display_name)
    )
    return list(result)


async def list_history(session: AsyncSession, case_id: int) -> list[HistoryEvent]:
    result = await session.scalars(
        select(HistoryEvent)
        .options(joinedload(HistoryEvent.actor), joinedload(HistoryEvent.target_user))
        .where(HistoryEvent.case_id == case_id)
        .order_by(HistoryEvent.id)
    )
    return list(result)


async def close_case(
    session: AsyncSession,
    case_id: int,
    agent: User,
    data: CaseClose,
) -> None:
    """Close an assigned case and cancel its active reservation atomically."""

    case = await session.scalar(select(Case).where(Case.id == case_id).with_for_update())
    if case is None:
        raise NotFoundError("Case not found")
    if case.assignee_id != agent.id:
        raise ForbiddenError("Only the assigned agent can close this case")
    if case.status == CaseStatus.CLOSED:
        return
    if case.status != CaseStatus.IN_PROGRESS:
        raise ConflictError("Only an in-progress case can be closed")

    reservation = await session.scalar(
        select(Reservation).where(
            Reservation.case_id == case.id,
            Reservation.status == ReservationStatus.ACTIVE,
        )
    )
    if reservation is not None:
        item = await session.scalar(
            select(Item).where(Item.id == reservation.item_id).with_for_update()
        )
        if item is None:
            raise NotFoundError("Reserved item not found")
        reservation = await session.scalar(
            select(Reservation).where(Reservation.id == reservation.id).with_for_update()
        )
        if reservation is not None and reservation.status == ReservationStatus.ACTIVE:
            reservation.status = ReservationStatus.CANCELLED
            session.add(
                HistoryEvent(
                    event_type=EventType.RESERVATION_CANCELLED,
                    actor_id=agent.id,
                    case_id=case.id,
                    item_id=item.id,
                    reservation_id=reservation.id,
                    reason=data.reason,
                )
            )
            session.add(
                Message(
                    case_id=case.id,
                    sender_type=SenderType.SYSTEM,
                    body="رزرو وسیله برای پروندهٔ شما لغو شد.",
                    status=MessageStatus.COMPLETE,
                )
            )

    case.status = CaseStatus.CLOSED
    case.close_reason = data.reason
    case.closed_at = datetime.now(timezone.utc)
    session.add(
        HistoryEvent(
            event_type=EventType.CASE_CLOSED,
            actor_id=agent.id,
            case_id=case.id,
            reason=data.reason,
        )
    )

    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise ConflictError("Case could not be closed") from exc
