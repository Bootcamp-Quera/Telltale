from enum import StrEnum


class UserRole(StrEnum):
    PASSENGER = "passenger"
    AGENT = "agent"


class ItemType(StrEnum):
    HEADPHONES = "headphones"
    PHONE = "phone"
    BAG = "bag"
    WALLET = "wallet"
    KEYS = "keys"
    CLOTHING = "clothing"
    OTHER = "other"


class CaseStatus(StrEnum):
    ASSISTANT = "assistant"
    WAITING_AGENT = "waiting_agent"
    IN_PROGRESS = "in_progress"
    CLOSED = "closed"


class SenderType(StrEnum):
    PASSENGER = "passenger"
    ASSISTANT = "assistant"
    AGENT = "agent"
    SYSTEM = "system"


class MessageStatus(StrEnum):
    STREAMING = "streaming"
    COMPLETE = "complete"
    INTERRUPTED = "interrupted"


class ItemStatus(StrEnum):
    """Worked out from reservations, not stored."""

    AVAILABLE = "available"
    RESERVED = "reserved"
    DELIVERED = "delivered"


class ReservationStatus(StrEnum):
    ACTIVE = "active"
    CANCELLED = "cancelled"
    DELIVERED = "delivered"


class EventType(StrEnum):
    CASE_CREATED = "case_created"
    AGENT_REQUESTED = "agent_requested"
    CASE_ACCEPTED = "case_accepted"
    CASE_TRANSFERRED = "case_transferred"
    ITEM_RESERVED = "item_reserved"
    RESERVATION_CANCELLED = "reservation_cancelled"
    ITEM_DELIVERED = "item_delivered"
    CASE_CLOSED = "case_closed"
    REPORT_UPDATED = "report_updated"
    REPORTS_MERGED = "reports_merged"


class SummaryStatus(StrEnum):
    PENDING = "pending"
    READY = "ready"
    APPROVED = "approved"
    REJECTED = "rejected"
    FAILED = "failed"


class LlmPurpose(StrEnum):
    CHAT = "chat"
    SUMMARY = "summary"


class LlmCallStatus(StrEnum):
    COMPLETE = "complete"
    INTERRUPTED = "interrupted"
    FAILED = "failed"
