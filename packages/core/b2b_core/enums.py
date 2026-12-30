"""Domain enumerations for the B2B outbound funnel."""

from enum import StrEnum


class LeadStatus(StrEnum):
    SCRAPED = "SCRAPED"
    ENRICHED = "ENRICHED"
    LOW_FIT = "LOW_FIT"
    VERIFIED = "VERIFIED"
    CONTACTED = "CONTACTED"
    REPLIED = "REPLIED"
    SURVEYED = "SURVEYED"
    MEETING_BOOKED = "MEETING_BOOKED"
    DISQUALIFIED = "DISQUALIFIED"


class LeadSource(StrEnum):
    GOOGLE_MAPS = "GOOGLE_MAPS"
    INTENT_SIGNAL = "INTENT_SIGNAL"
    MANUAL = "MANUAL"


class IntentLevel(StrEnum):
    UNKNOWN = "UNKNOWN"
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH_INTENT = "HIGH_INTENT"


class EmailVerificationStatus(StrEnum):
    VALID = "VALID"
    INVALID = "INVALID"
    RISKY = "RISKY"


class AccountHealthStatus(StrEnum):
    HEALTHY = "HEALTHY"
    WARMING = "WARMING"
    COOLDOWN = "COOLDOWN"
    ERROR = "ERROR"
    PAUSED = "PAUSED"
    PAUSED_ERROR = "PAUSED_ERROR"


class SuppressionReason(StrEnum):
    UNSUBSCRIBED = "UNSUBSCRIBED"
    HARD_BOUNCE = "HARD_BOUNCE"
    MANUAL_DNC = "MANUAL_DNC"


class SequenceStatus(StrEnum):
    DRAFT = "DRAFT"
    ACTIVE = "ACTIVE"
    PAUSED = "PAUSED"
    ARCHIVED = "ARCHIVED"


class EmailLogStatus(StrEnum):
    QUEUED = "QUEUED"
    SENDING = "SENDING"
    SENT = "SENT"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    REPLIED = "REPLIED"


class ReplyCategory(StrEnum):
    INTERESTED = "INTERESTED"
    OBJECTION = "OBJECTION"
    OOO = "OOO"
    UNSUBSCRIBE = "UNSUBSCRIBE"


class DraftStatus(StrEnum):
    NOT_NEEDED = "NOT_NEEDED"
    PENDING = "PENDING"
    APPROVED_SENT = "APPROVED_SENT"
    DISCARDED = "DISCARDED"


class WAStatus(StrEnum):
    UNKNOWN = "UNKNOWN"
    VALID = "VALID"
    NOT_ON_WHATSAPP = "NOT_ON_WHATSAPP"
    CONTACTED = "CONTACTED"
    REPLIED = "REPLIED"
    OPTED_OUT = "OPTED_OUT"


class WAInstanceStatus(StrEnum):
    CONNECTED = "CONNECTED"
    DISCONNECTED = "DISCONNECTED"
    PAUSED_ERROR = "PAUSED_ERROR"
    QR_PENDING = "QR_PENDING"


class WADirection(StrEnum):
    OUTBOUND = "OUTBOUND"
    INBOUND = "INBOUND"


class WATriggerType(StrEnum):
    EMAIL_FALLBACK = "EMAIL_FALLBACK"
    EMAIL_FOLLOWUP = "EMAIL_FOLLOWUP"
    MANUAL = "MANUAL"
    INBOUND_REPLY = "INBOUND_REPLY"


class WAMessageStatus(StrEnum):
    PENDING = "PENDING"
    SENT = "SENT"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    RECEIVED = "RECEIVED"


class IntentSourcePlatform(StrEnum):
    REDDIT = "REDDIT"
    FORUM_RSS = "FORUM_RSS"
    LINKEDIN_WEBHOOK = "LINKEDIN_WEBHOOK"
    SUBSCOPE = "SUBSCOPE"
    OTHER = "OTHER"


class IntentSignalStatus(StrEnum):
    NEW = "NEW"
    PROMOTED = "PROMOTED"
    IGNORED = "IGNORED"


class MeetingStatus(StrEnum):
    SCHEDULED = "SCHEDULED"
    RESCHEDULED = "RESCHEDULED"
    CANCELLED = "CANCELLED"


class KnowledgeFileType(StrEnum):
    PDF_CATALOG = "PDF_CATALOG"
    EXCEL_PRICING = "EXCEL_PRICING"
    CERTIFICATION = "CERTIFICATION"
    OTHER = "OTHER"


class KnowledgeDocumentStatus(StrEnum):
    PENDING = "PENDING"
    PROCESSING = "PROCESSING"
    READY = "READY"
    FAILED = "FAILED"


class KnowledgeChunkType(StrEnum):
    TEXT = "TEXT"
    TABLE = "TABLE"
    SKU_ROW = "SKU_ROW"


class Incoterm(StrEnum):
    EXW = "EXW"
    FOB = "FOB"
    CIF = "CIF"
    DDP = "DDP"


class ParserEngine(StrEnum):
    DOCLING = "docling"
    LIGHTWEIGHT = "lightweight"
