from sqlalchemy import CheckConstraint, ForeignKey, Index, Text, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, CreatedAtMixin, enum_column
from app.models.case import Case
from app.models.enums import EventType
from app.models.item import DriverReport
from app.models.user import User


class HistoryEvent(CreatedAtMixin, Base):
    """Append-only history. Write each event in the same transaction as its change."""

    __tablename__ = "history_events"
    __table_args__ = (
        CheckConstraint("case_id IS NOT NULL OR item_id IS NOT NULL", name="has_subject"),
        CheckConstraint(
            "event_type NOT IN ('item_reserved', 'reservation_cancelled')"
            " OR (reservation_id IS NOT NULL AND reason IS NOT NULL)",
            name="reservation_change_has_reason",
        ),
        CheckConstraint(
            "event_type <> 'report_updated' OR report_id IS NOT NULL",
            name="report_update_has_report",
        ),
        # Each reservation is reserved, cancelled and delivered at most once.
        Index(
            "uq_history_events_reservation_id_event_type",
            "reservation_id",
            "event_type",
            unique=True,
            postgresql_where=text("reservation_id IS NOT NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    event_type: Mapped[EventType] = mapped_column(enum_column(EventType, "event_type"))
    actor_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    case_id: Mapped[int | None] = mapped_column(ForeignKey("cases.id"), index=True)
    item_id: Mapped[int | None] = mapped_column(ForeignKey("items.id"), index=True)
    reservation_id: Mapped[int | None] = mapped_column(ForeignKey("reservations.id"))
    # The corrected report, or the one a merge moved here. A merged item has several, so the item alone doesn't say which.
    report_id: Mapped[int | None] = mapped_column(ForeignKey("driver_reports.id"))
    # The new assignee, for transfers.
    target_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    reason: Mapped[str | None] = mapped_column(Text)

    actor: Mapped[User] = relationship(lazy="raise", foreign_keys=[actor_id])
    target_user: Mapped[User | None] = relationship(lazy="raise", foreign_keys=[target_user_id])
    report: Mapped[DriverReport | None] = relationship(lazy="raise")
    case: Mapped[Case | None] = relationship(lazy="raise")

    @property
    def report_tracking_code(self) -> str | None:
        return self.report.tracking_code if self.report else None

    @property
    def case_tracking_code(self) -> str | None:
        return self.case.tracking_code if self.case else None
