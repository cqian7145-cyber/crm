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
    SAMPLE_CONFIRMED = "SAMPLE_CONFIRMED"
    DEAL_WON = "DEAL_WON"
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
    SIMULATED = "SIMULATED"
    UNKNOWN = "UNKNOWN"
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
    SIMULATED = "SIMULATED"
    UNKNOWN = "UNKNOWN"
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
    SIMULATED = "SIMULATED"
    UNKNOWN = "UNKNOWN"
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


class ProviderBillingMode(StrEnum):
    FREE = "FREE"
    PER_REQUEST = "PER_REQUEST"
    PER_VERIFIED_HIT = "PER_VERIFIED_HIT"


class ContactRoleCategory(StrEnum):
    PROCUREMENT = "PROCUREMENT"
    OWNER_EXEC = "OWNER_EXEC"
    OPERATIONS = "OPERATIONS"
    SALES_MGMT = "SALES_MGMT"
    GENERAL = "GENERAL"


class LookupOutcome(StrEnum):
    HIT_VERIFIED = "HIT_VERIFIED"
    HIT_REJECTED_BY_VERIFIER = "HIT_REJECTED_BY_VERIFIER"
    MISS = "MISS"
    NO_API_KEY = "NO_API_KEY"
    BUDGET_BLOCKED = "BUDGET_BLOCKED"
    ERROR = "ERROR"


class ESignDocType(StrEnum):
    SAMPLE_AGREEMENT = "SAMPLE_AGREEMENT"
    FORMAL_PI = "FORMAL_PI"


class ESignProviderName(StrEnum):
    DOCUSEAL = "docuseal"
    DOCUMENSO = "documenso"
    MOCK = "mock"


class ESignDocumentStatus(StrEnum):
    SENT = "SENT"
    VIEWED = "VIEWED"
    COMPLETED = "COMPLETED"
    DECLINED = "DECLINED"
    VOIDED = "VOIDED"
    EXPIRED = "EXPIRED"


class RuntimeMode(StrEnum):
    DEMO = "DEMO"
    LIVE_DISCOVERY = "LIVE_DISCOVERY"
    LIVE_FULL = "LIVE_FULL"
    LIVE = "LIVE"  # Backward-compatible alias for LIVE_FULL


class LLMProvider(StrEnum):
    DEEPSEEK = "deepseek"
    GEMINI = "gemini"
    OPENAI_COMPATIBLE = "openai_compatible"


class DiscoveryProviderType(StrEnum):
    GOSOM = "gosom"
    SERPER_PLACES = "serper_places"
    GOOGLE_PLACES = "google_places"


class AcquisitionTaskStatus(StrEnum):
    PENDING = "PENDING"
    DISCOVERING = "DISCOVERING"
    RESEARCHING = "RESEARCHING"
    GENERATING_PLANS = "GENERATING_PLANS"
    COMPLETED = "COMPLETED"
    PARTIAL_FAILED = "PARTIAL_FAILED"
    CANCELLED = "CANCELLED"
    FAILED = "FAILED"


class LeadResearchStatus(StrEnum):
    PENDING = "PENDING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class DiscoverySourceChannel(StrEnum):
    GOOGLE_MAPS = "google_maps"
    COMPANY_WEBSITE = "company_website"
    YELLOW_PAGES = "yellow_pages"
    INDUSTRY_ASSOCIATION = "industry_association"
    TRADE_SHOW = "trade_show"
    BUYER_INTENT = "buyer_intent"


class OutreachPlanStatus(StrEnum):
    DRAFT = "DRAFT"
    REVIEWED = "REVIEWED"
    QUEUED_OR_SENT = "QUEUED_OR_SENT"
    SKIPPED = "SKIPPED"
