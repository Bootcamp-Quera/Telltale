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
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, CreatedAtMixin, enum_column
from app.models.enums import ItemType, ReservationStatus
from app.models.trip import Vehicle


class Item(CreatedAtMixin, Base):
    """One physical object. Driver reports describe it and reservations claim it.

    There is no status column: an item is delivered or reserved when it has such a
    reservation, and available otherwise.
    """

    __tablename__ = "items"
    __table_args__ = (CheckConstraint("merged_into_id <> id", name="not_merged_into_itself"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    # Set when this item turned out to be a duplicate, so stale pages still resolve.
    merged_into_id: Mapped[int | None] = mapped_column(ForeignKey("items.id"))

    reports: Mapped[list["DriverReport"]] = relationship(
        lazy="raise", back_populates="item", order_by="DriverReport.id"
    )


class DriverReport(CreatedAtMixin, Base):
    """What a driver said on one call. Merging points several reports at one item."""

    __tablename__ = "driver_reports"
    __table_args__ = (UniqueConstraint("created_by_id", "client_request_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tracking_code: Mapped[str] = mapped_column(
        String(16), Computed("'F-' || id::text", persisted=True), unique=True
    )
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"), index=True)
    vehicle_id: Mapped[int] = mapped_column(ForeignKey("vehicles.id"), index=True)
    created_by_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    client_request_id: Mapped[UUID]
    item_type: Mapped[ItemType] = mapped_column(enum_column(ItemType, "item_type"))
    description: Mapped[str] = mapped_column(Text)
    found_location: Mapped[str] = mapped_column(String(200))
    found_at: Mapped[datetime]
    # Agent-only. Never send to passengers or the model.
    private_mark: Mapped[str] = mapped_column(Text)

    item: Mapped[Item] = relationship(lazy="raise", back_populates="reports")
    vehicle: Mapped[Vehicle] = relationship(lazy="raise")


class Reservation(CreatedAtMixin, Base):
    __tablename__ = "reservations"
    __table_args__ = (
        UniqueConstraint("case_id", "client_request_id"),
        # One live claim per item, and none at all after delivery.
        Index(
            "uq_reservations_one_live_per_item",
            "item_id",
            unique=True,
            postgresql_where=text("status IN ('active', 'delivered')"),
        ),
        Index(
            "uq_reservations_one_live_per_case",
            "case_id",
            unique=True,
            postgresql_where=text("status IN ('active', 'delivered')"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"))
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"))
    client_request_id: Mapped[UUID]
    status: Mapped[ReservationStatus] = mapped_column(
        enum_column(ReservationStatus, "status"), default=ReservationStatus.ACTIVE
    )
