"""Idempotent passenger and agent messages, notes and conversation reads."""
from uuid import UUID
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload
from app.core.errors import ConflictError, ForbiddenError, NotFoundError
from app.models import Case, Trip, Message, InternalNote, User
from app.models.enums import CaseStatus, MessageStatus, SenderType
from app.services.assistant import recover_stale_case_streams
from app.services.cases import get_agent_case


async def _owned_case(session: AsyncSession, user: User, case_id: int, *, lock: bool = False) -> Case:
    query = select(Case).join(Trip).where(Case.id == case_id, Trip.passenger_id == user.id)
    if lock:
        query = query.with_for_update(of=Case)
    case = await session.scalar(query)
    if not case:
        raise NotFoundError("Case not found")
    return case


async def _visible_messages(session: AsyncSession, case_id: int) -> list[Message]:
    await recover_stale_case_streams(session, case_id)
    return list(
        await session.scalars(
            select(Message)
            .where(Message.case_id == case_id, Message.status != MessageStatus.STREAMING)
            .order_by(Message.id)
        )
    )


async def history(session: AsyncSession, user: User, case_id: int) -> list[Message]:
    case = await _owned_case(session, user, case_id)
    return await _visible_messages(session, case.id)


async def agent_history(session: AsyncSession, case_id: int) -> list[Message]:
    await get_agent_case(session, case_id)
    return await _visible_messages(session, case_id)


async def save_passenger_message(session: AsyncSession, user: User, case_id: int, body: str, client_id: UUID) -> tuple[Message, bool]:
    # Writers of one case take turns, so the status checked below can't change before the commit.
    case = await _owned_case(session, user, case_id, lock=True)
    existing = await session.scalar(select(Message).where(Message.case_id == case_id, Message.sender_id == user.id, Message.client_message_id == client_id))
    if existing:
        return existing, False
    if case.status == CaseStatus.CLOSED:
        raise ConflictError("This case is closed")
    message = Message(case_id=case_id, sender_type=SenderType.PASSENGER, sender_id=user.id,
                      client_message_id=client_id, body=body, status=MessageStatus.COMPLETE)
    session.add(message)
    case.updated_at = __import__("datetime").datetime.now(__import__("datetime").timezone.utc)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        existing = await session.scalar(select(Message).where(Message.case_id == case_id, Message.sender_id == user.id, Message.client_message_id == client_id))
        if existing:
            return existing, False
        raise ConflictError("Message could not be saved")
    await session.refresh(message)
    return message, True


async def save_agent_reply(session: AsyncSession, agent: User, case_id: int, body: str, client_id: UUID) -> Message:
    case = await session.scalar(select(Case).where(Case.id == case_id).with_for_update())
    if not case:
        raise NotFoundError("Case not found")
    if case.assignee_id != agent.id or case.status != CaseStatus.IN_PROGRESS:
        raise ForbiddenError("Only the currently assigned agent can reply")
    existing = await session.scalar(select(Message).where(Message.case_id == case_id, Message.sender_id == agent.id, Message.client_message_id == client_id))
    if existing:
        return existing
    message = Message(case_id=case_id, sender_type=SenderType.AGENT, sender_id=agent.id,
                      client_message_id=client_id, body=body, status=MessageStatus.COMPLETE)
    session.add(message)
    case.updated_at = __import__("datetime").datetime.now(__import__("datetime").timezone.utc)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        existing = await session.scalar(select(Message).where(
            Message.case_id == case_id, Message.sender_id == agent.id,
            Message.client_message_id == client_id))
        if existing:
            return existing
        raise ConflictError("Reply could not be saved")
    await session.refresh(message)
    return message


async def _find_note(session: AsyncSession, agent: User, case_id: int, client_id: UUID) -> InternalNote | None:
    """The note with its author loaded, because the response includes the author."""
    return await session.scalar(select(InternalNote).options(joinedload(InternalNote.author)).where(
        InternalNote.case_id == case_id, InternalNote.author_id == agent.id,
        InternalNote.client_note_id == client_id))


async def add_note(session: AsyncSession, agent: User, case_id: int, body: str, client_id: UUID) -> InternalNote:
    # Saving a note raises the case version, so writers must take turns.
    case = await session.scalar(select(Case).where(Case.id == case_id).with_for_update())
    if not case:
        raise NotFoundError("Case not found")
    existing = await _find_note(session, agent, case_id, client_id)
    if existing:
        return existing
    note = InternalNote(case_id=case_id, author_id=agent.id, client_note_id=client_id, body=body)
    case.updated_at = __import__("datetime").datetime.now(__import__("datetime").timezone.utc)
    session.add(note)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        existing = await _find_note(session, agent, case_id, client_id)
        if existing:
            return existing
        raise ConflictError("Note could not be saved")
    return await _find_note(session, agent, case_id, client_id)


async def list_notes(session: AsyncSession, case_id: int) -> list[InternalNote]:
    return list(await session.scalars(select(InternalNote).options(joinedload(InternalNote.author)).where(InternalNote.case_id == case_id).order_by(InternalNote.id)))
