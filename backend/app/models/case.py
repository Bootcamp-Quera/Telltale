from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    Computed,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, CreatedAtMixin, enum_column
from app.models.enums import CaseStatus, ItemType, MessageStatus, SenderType
from app.models.trip import Trip
from app.models.user import User


class Case(CreatedAtMixin, Base):
    """A passenger's lost-item report. The owner is the trip's passenger."""

    __tablename__ = "cases"
    __table_args__ = (
        UniqueConstraint("trip_id", "client_request_id"),
        CheckConstraint(
            "status <> 'in_progress' OR assignee_id IS NOT NULL", name="in_progress_has_assignee"
        ),
        CheckConstraint(
            "status NOT IN ('assistant', 'waiting_agent') OR assignee_id IS NULL",
            name="unaccepted_has_no_assignee",
        ),
        Index("ix_cases_status_assignee_id", "status", "assignee_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    tracking_code: Mapped[str] = mapped_column(
        String(16), Computed("'C-' || id::text", persisted=True), unique=True
    )
    trip_id: Mapped[int] = mapped_column(ForeignKey("trips.id"))
    client_request_id: Mapped[UUID]
    item_type: Mapped[ItemType] = mapped_column(enum_column(ItemType, "item_type"))
    status: Mapped[CaseStatus] = mapped_column(
        enum_column(CaseStatus, "status"), default=CaseStatus.ASSISTANT
    )
    assignee_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    close_reason: Mapped[str | None] = mapped_column(Text)
    closed_at: Mapped[datetime | None]
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())
    # Goes up on every ORM update. Clients ignore responses with a lower version.
    version: Mapped[int] = mapped_column()

    trip: Mapped[Trip] = relationship(lazy="raise")
    assignee: Mapped[User | None] = relationship(lazy="raise")
    messages: Mapped[list["Message"]] = relationship(lazy="raise", order_by="Message.id")

    __mapper_args__ = {"version_id_col": version, "eager_defaults": True}

    @property
    def passenger(self) -> User:
        return self.trip.passenger


class Message(CreatedAtMixin, Base):
    """Text the passenger can see. Internal notes are kept in their own table."""

    __tablename__ = "messages"
    __table_args__ = (
        UniqueConstraint("case_id", "sender_id", "client_message_id"),
        CheckConstraint(
            "sender_type NOT IN ('passenger', 'agent')"
            " OR (sender_id IS NOT NULL AND client_message_id IS NOT NULL)",
            name="human_message_has_sender_and_client_id",
        ),
        Index("ix_messages_case_id_id", "case_id", "id"),
        # A retry can't start a second reply while one is still streaming.
        Index(
            "uq_messages_one_stream_per_case",
            "case_id",
            unique=True,
            postgresql_where=text("status = 'streaming'"),
        ),
        Index(
            "uq_messages_assistant_reply_to",
            "reply_to_id",
            unique=True,
            postgresql_where=text("sender_type = 'assistant' AND reply_to_id IS NOT NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"))
    sender_type: Mapped[SenderType] = mapped_column(enum_column(SenderType, "sender_type"))
    sender_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    client_message_id: Mapped[UUID | None]
    reply_to_id: Mapped[int | None] = mapped_column(ForeignKey("messages.id"))
    body: Mapped[str] = mapped_column(Text)
    status: Mapped[MessageStatus] = mapped_column(
        enum_column(MessageStatus, "status"), default=MessageStatus.COMPLETE
    )


class InternalNote(CreatedAtMixin, Base):
    """Agent-only. Never send to passengers or the model."""

    __tablename__ = "internal_notes"
    __table_args__ = (UniqueConstraint("case_id", "author_id", "client_note_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"))
    author_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    client_note_id: Mapped[UUID]
    body: Mapped[str] = mapped_column(Text)

    author: Mapped[User] = relationship(lazy="raise")
