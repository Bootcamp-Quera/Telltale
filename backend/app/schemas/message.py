from datetime import datetime
from uuid import UUID

from app.models.enums import MessageStatus, SenderType
from app.schemas.base import NonEmptyText, RequestModel, ResponseModel
from app.schemas.user import UserSummary


class MessageCreate(RequestModel):
    body: NonEmptyText
    client_message_id: UUID


class MessageRead(ResponseModel):
    id: int
    sender_type: SenderType
    client_message_id: UUID | None
    reply_to_id: int | None = None
    body: str
    status: MessageStatus
    created_at: datetime


class NoteCreate(RequestModel):
    body: NonEmptyText
    client_note_id: UUID


class NoteRead(ResponseModel):
    """Agent-only."""

    id: int
    author: UserSummary
    client_note_id: UUID
    body: str
    created_at: datetime


class AgentReplyRead(MessageRead):
    sender_id: int | None = None


class CaseEventRead(ResponseModel):
    id: int
    event_type: str
    actor_id: int
    actor: UserSummary
    target_user_id: int | None
    target_user: UserSummary | None
    reason: str | None
    created_at: datetime


class AgentListRead(ResponseModel):
    id: int
    display_name: str
