"""Import every model here so Base.metadata holds the full schema."""

from app.models.case import Case, InternalNote, Message
from app.models.event import HistoryEvent
from app.models.item import DriverReport, Item, Reservation
from app.models.llm import CaseSummary, LlmCall
from app.models.trip import Trip, Vehicle
from app.models.user import User

__all__ = [
    "Case",
    "CaseSummary",
    "DriverReport",
    "HistoryEvent",
    "InternalNote",
    "Item",
    "LlmCall",
    "Message",
    "Reservation",
    "Trip",
    "User",
    "Vehicle",
]
