from datetime import datetime

from app.schemas.base import ResponseModel


class VehicleRead(ResponseModel):
    id: int
    plate: str
    model: str
    color: str


class TripRead(ResponseModel):
    id: int
    origin: str
    destination: str
    started_at: datetime
    ended_at: datetime
    vehicle: VehicleRead
