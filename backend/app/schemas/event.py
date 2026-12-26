from datetime import datetime

from app.models.enums import EventType
from app.schemas.base import ResponseModel
from app.schemas.user import UserSummary


class HistoryEventRead(ResponseModel):
    """Agent-only, because it includes reasons."""

    id: int
    event_type: EventType
    actor: UserSummary
    target_user: UserSummary | None
    case_id: int | None
    item_id: int | None
    reservation_id: int | None
    reason: str | None
    created_at: datetime
