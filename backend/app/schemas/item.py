"""Agent-only schemas. Never return these to a passenger."""

from datetime import datetime

from pydantic import AwareDatetime

from app.models.enums import ItemStatus, ItemType
from app.schemas.base import NonEmptyText, RequestModel, ResponseModel, ShortText
from app.schemas.trip import VehicleRead


class DriverReportWrite(RequestModel):
    """Used to create a report and to correct one. A correction sends every field."""

    vehicle_id: int
    item_type: ItemType
    description: NonEmptyText
    found_location: ShortText
    found_at: AwareDatetime
    private_mark: NonEmptyText


class DriverReportRead(ResponseModel):
    id: int
    tracking_code: str
    item_id: int
    vehicle: VehicleRead
    item_type: ItemType
    description: str
    found_location: str
    found_at: datetime
    private_mark: str
    created_at: datetime


class ItemRead(ResponseModel):
    id: int
    # Not a column: the service works it out from the item's reservations.
    status: ItemStatus
    reports: list[DriverReportRead]


class ItemMerge(RequestModel):
    duplicate_item_id: int
