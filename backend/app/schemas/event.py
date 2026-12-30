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
    case_tracking_code: str | None
    item_id: int | None
    reservation_id: int | None
    # Which driver report was corrected or merged, such as F-71.
    report_tracking_code: str | None
    reason: str | None
    created_at: datetime
