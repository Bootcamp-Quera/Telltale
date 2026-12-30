"""Reserve and cancel found items in one transaction."""

from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, ForbiddenError, NotFoundError
from app.models import Case, DriverReport, HistoryEvent, Item, Message, Reservation, User
from app.models.enums import CaseStatus, EventType, MessageStatus, ReservationStatus, SenderType
from app.schemas.reservation import (
    ReservationCreate,
    ReservationRead,
)


async def reserve_item(
    session: AsyncSession,
    agent: User,
    data: ReservationCreate,
) -> ReservationRead:
    """Reserve an available item for a case assigned to the requesting agent."""

    case = await _lock_case(session, data.case_id)
    _require_assignee(case, agent)

    previous = await session.scalar(
        select(Reservation).where(
            Reservation.case_id == case.id,
            Reservation.client_request_id == data.client_request_id,
        )
    )
    if previous is not None:
        return await _reservation_read(session, previous)

    item = await session.scalar(
        select(Item).where(Item.id == data.item_id).with_for_update()
    )
    if item is None:
        raise NotFoundError("Item not found")
    if item.merged_into_id is not None:
        # The agent chose this item on a page opened before the merge.
        raise ConflictError("Item was merged into another item", code="item_merged")

    existing_item_reservation = await session.scalar(
        select(Reservation.id).where(
            Reservation.item_id == item.id,
            Reservation.status.in_([ReservationStatus.ACTIVE, ReservationStatus.DELIVERED]),
        )
    )
    if existing_item_reservation is not None:
        raise ConflictError("Item is no longer available")

    existing_case_reservation = await session.scalar(
        select(Reservation.id).where(
            Reservation.case_id == case.id,
            Reservation.status.in_([ReservationStatus.ACTIVE, ReservationStatus.DELIVERED]),
        )
    )
    if existing_case_reservation is not None:
        raise ConflictError("Case already has an active reservation")

    reservation = Reservation(
        item_id=item.id,
        case_id=case.id,
        client_request_id=data.client_request_id,
        status=ReservationStatus.ACTIVE,
    )
    session.add(reservation)

    try:
        await session.flush()
        session.add(
            HistoryEvent(
                event_type=EventType.ITEM_RESERVED,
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
                body="یک وسیلهٔ پیدا شده برای پروندهٔ شما رزرو شد.",
                status=MessageStatus.COMPLETE,
            )
        )
        case.updated_at = datetime.now(timezone.utc)
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise ConflictError("Item or case already has an active reservation") from exc

    return await _reservation_read(session, reservation)


async def cancel_reservation(
    session: AsyncSession,
    agent: User,
    reservation_id: int,
    reason: str,
) -> ReservationRead:
    """Cancel this specific reservation, so a retry cannot cancel a later one."""

    refs = await session.execute(
        select(Reservation.case_id, Reservation.item_id).where(Reservation.id == reservation_id)
    )
    reference = refs.one_or_none()
    if reference is None:
        raise NotFoundError("Reservation not found")
    case_id, item_id = reference

    case = await _lock_case(session, case_id)
    _require_assignee(case, agent)

    # Keep lock ordering consistent with reservation creation: case, then item.
    item = await session.scalar(select(Item).where(Item.id == item_id).with_for_update())
    if item is None:
        raise NotFoundError("Item not found")

    reservation = await session.scalar(
        select(Reservation).where(Reservation.id == reservation_id).with_for_update()
    )
    if reservation is None:
        raise NotFoundError("Reservation not found")
    if reservation.status == ReservationStatus.CANCELLED:
        return await _reservation_read(session, reservation)
    if reservation.status == ReservationStatus.DELIVERED:
        raise ConflictError("Delivered reservations cannot be cancelled")

    reservation.status = ReservationStatus.CANCELLED
    session.add(
        HistoryEvent(
            event_type=EventType.RESERVATION_CANCELLED,
            actor_id=agent.id,
            case_id=case.id,
            item_id=item.id,
            reservation_id=reservation.id,
            reason=reason,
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
    case.updated_at = datetime.now(timezone.utc)
    
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise ConflictError("Reservation could not be cancelled") from exc

    return await _reservation_read(session, reservation)


async def deliver_reservation(
    session: AsyncSession,
    agent: User,
    reservation_id: int,
) -> ReservationRead:
    """Deliver an active reservation and close its case atomically."""

    case_id, item_id = await _reservation_references(session, reservation_id)
    case = await _lock_case(session, case_id)
    _require_assignee_identity(case, agent)

    item = await session.scalar(select(Item).where(Item.id == item_id).with_for_update())
    if item is None:
        raise NotFoundError("Item not found")
    reservation = await session.scalar(
        select(Reservation).where(Reservation.id == reservation_id).with_for_update()
    )
    if reservation is None:
        raise NotFoundError("Reservation not found")
    if reservation.status == ReservationStatus.DELIVERED:
        return await _reservation_read(session, reservation)
    if reservation.status != ReservationStatus.ACTIVE:
        raise ConflictError("Only an active reservation can be delivered")
    _require_open_case(case)

    reservation.status = ReservationStatus.DELIVERED
    case.status = CaseStatus.CLOSED
    case.closed_at = datetime.now(timezone.utc)
    case.close_reason = None
    session.add(
        HistoryEvent(
            event_type=EventType.ITEM_DELIVERED,
            actor_id=agent.id,
            case_id=case.id,
            item_id=item.id,
            reservation_id=reservation.id,
        )
    )
    session.add(
        Message(
            case_id=case.id,
            sender_type=SenderType.SYSTEM,
            body="وسیلهٔ پیدا شده به شما تحویل داده شد و پرونده بسته شد.",
            status=MessageStatus.COMPLETE,
        )
    )

    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise ConflictError("Reservation could not be delivered") from exc

    return await _reservation_read(session, reservation)


async def _lock_case(session: AsyncSession, case_id: int) -> Case:
    case = await session.scalar(select(Case).where(Case.id == case_id).with_for_update())
    if case is None:
        raise NotFoundError("Case not found")
    return case


async def _reservation_references(session: AsyncSession, reservation_id: int) -> tuple[int, int]:
    references = await session.execute(
        select(Reservation.case_id, Reservation.item_id).where(Reservation.id == reservation_id)
    )
    reference = references.one_or_none()
    if reference is None:
        raise NotFoundError("Reservation not found")
    return reference.case_id, reference.item_id


def _require_assignee(case: Case, agent: User) -> None:
    _require_assignee_identity(case, agent)
    _require_open_case(case)


def _require_assignee_identity(case: Case, agent: User) -> None:
    if case.assignee_id != agent.id:
        raise ForbiddenError("Only the assigned agent can manage this reservation")


def _require_open_case(case: Case) -> None:
    if case.status != CaseStatus.IN_PROGRESS:
        raise ConflictError("Case is not open for reservation changes")


async def _reservation_read(session: AsyncSession, reservation: Reservation) -> ReservationRead:
    case_tracking_code = await session.scalar(
        select(Case.tracking_code).where(Case.id == reservation.case_id)
    )
    # After a merge, a cancelled reservation can still point at the duplicate.
    current_item_id = (
        select(func.coalesce(Item.merged_into_id, Item.id))
        .where(Item.id == reservation.item_id)
        .scalar_subquery()
    )
    report_codes = await session.scalars(
        select(DriverReport.tracking_code)
        .where(DriverReport.item_id == current_item_id)
        .order_by(DriverReport.id)
    )
    return ReservationRead(
        id=reservation.id,
        item_id=reservation.item_id,
        case_id=reservation.case_id,
        case_tracking_code=case_tracking_code,
        item_tracking_codes=list(report_codes),
        status=reservation.status,
        created_at=reservation.created_at,
    )
