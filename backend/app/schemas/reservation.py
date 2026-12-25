"""Agent-only schemas. Passengers see the outcome as a chat message."""

from datetime import datetime
from uuid import UUID

from app.models.enums import ReservationStatus
from app.schemas.base import NonEmptyText, RequestModel, ResponseModel


class ReservationCreate(RequestModel):
    item_id: int
    case_id: int
    reason: NonEmptyText
    client_request_id: UUID


class ReservationCancel(RequestModel):
    reason: NonEmptyText


class ReservationRead(ResponseModel):
    id: int
    item_id: int
    case_id: int
    status: ReservationStatus
    created_at: datetime
