from sqlalchemy import ForeignKey, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, CreatedAtMixin, enum_column
from app.models.enums import LlmCallStatus, LlmPurpose, SummaryStatus


class CaseSummary(CreatedAtMixin, Base):
    """One row per request, so a late model reply can only fill its own pending row."""

    __tablename__ = "case_summaries"

    id: Mapped[int] = mapped_column(primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    requested_by_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    # Outdated when the chat has a newer passenger or agent message than this one.
    last_message_id: Mapped[int] = mapped_column(ForeignKey("messages.id"))
    status: Mapped[SummaryStatus] = mapped_column(
        enum_column(SummaryStatus, "status"), default=SummaryStatus.PENDING
    )
    item_details: Mapped[str | None] = mapped_column(Text)
    unclear_points: Mapped[str | None] = mapped_column(Text)
    suggested_question: Mapped[str | None] = mapped_column(Text)


class LlmCall(CreatedAtMixin, Base):
    """Timing and token usage of one model request."""

    __tablename__ = "llm_calls"

    id: Mapped[int] = mapped_column(primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    purpose: Mapped[LlmPurpose] = mapped_column(enum_column(LlmPurpose, "purpose"))
    status: Mapped[LlmCallStatus] = mapped_column(enum_column(LlmCallStatus, "status"))
    first_chunk_ms: Mapped[int | None]
    total_ms: Mapped[int]
    input_tokens: Mapped[int]
    output_tokens: Mapped[int]
