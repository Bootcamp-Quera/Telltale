"""Passenger and agent chat endpoints."""
import asyncio
from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from uuid import UUID
from app.api.deps import CurrentAgent, CurrentPassenger, CurrentUser, SessionDep
from app.schemas.message import MessageCreate, MessageRead, NoteCreate, NoteRead
from app.services import messages as service
from app.services.assistant import stream_assistant

router = APIRouter(tags=["messages"])

class RetryRequest(BaseModel):
    reply_to_id: int

@router.get("/cases/{case_id}/messages", response_model=list[MessageRead])
async def get_messages(case_id: int, user: CurrentUser, session: SessionDep):
    if user.role.value == "agent":
        from sqlalchemy import select
        from app.models import Message
        from app.models.enums import MessageStatus
        from app.services.cases import get_agent_case
        await get_agent_case(session, case_id)
        return list(await session.scalars(select(Message).where(
            Message.case_id == case_id, Message.status != MessageStatus.STREAMING
        ).order_by(Message.id)))
    return await service.history(session, user, case_id)

@router.post("/cases/{case_id}/messages", response_model=MessageRead)
async def send_message(case_id: int, body: MessageCreate, user: CurrentPassenger, session: SessionDep):
    message, _ = await service.save_passenger_message(session, user, case_id, body.body, body.client_message_id)
    return message

@router.post("/cases/{case_id}/assistant/stream")
async def assistant_stream(case_id: int, body: RetryRequest, user: CurrentPassenger):
    return StreamingResponse(stream_assistant(user.id, case_id, body.reply_to_id),
                             media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

@router.post("/cases/{case_id}/assistant/retry")
async def assistant_retry(case_id: int, body: RetryRequest, user: CurrentPassenger):
    return StreamingResponse(stream_assistant(user.id, case_id, body.reply_to_id, retry=True),
                             media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

@router.post("/cases/{case_id}/agent-replies", response_model=MessageRead)
async def agent_reply(case_id: int, body: MessageCreate, user: CurrentAgent, session: SessionDep):
    return await service.save_agent_reply(session, user, case_id, body.body, body.client_message_id)

@router.get("/cases/{case_id}/notes", response_model=list[NoteRead])
async def notes(case_id: int, user: CurrentAgent, session: SessionDep):
    from app.services.cases import get_agent_case
    await get_agent_case(session, case_id)
    return await service.list_notes(session, case_id)

@router.post("/cases/{case_id}/notes", response_model=NoteRead)
async def add_note(case_id: int, body: NoteCreate, user: CurrentAgent, session: SessionDep):
    return await service.add_note(session, user, case_id, body.body, body.client_note_id)
