from datetime import datetime

from app.models.enums import SummaryStatus
from app.schemas.base import NonEmptyText, RequestModel, ResponseModel


class SummaryApprove(RequestModel):
    """The text the agent approves, including any edits."""

    item_details: NonEmptyText
    unclear_points: NonEmptyText
    suggested_question: NonEmptyText


class SummaryRead(ResponseModel):
    """Agent-only."""

    id: int
    case_id: int
    last_message_id: int
    status: SummaryStatus
    item_details: str | None
    unclear_points: str | None
    suggested_question: str | None
    created_at: datetime
