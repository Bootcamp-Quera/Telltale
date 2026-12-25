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
