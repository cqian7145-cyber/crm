"""Core PostgreSQL ORM models for the Cross-Border B2B Outbound Workbench.

Strict Architecture Invariants enforced at the schema level:
1. `email_verifications` forbids marking a catch-all mailbox as `VALID`
   (`ck_email_verifications_no_valid_catch_all`).
2. `email_logs` requires a foreign key to `email_verifications`, and a Postgres
   BEFORE INSERT/UPDATE trigger (`trg_enforce_verified_non_catchall_email`)
   blocks enqueueing any unverified or `catch_all` email address.
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from b2b_core.database import Base
from sqlalchemy import JSON as PolicyJSON
from b2b_core.crypto import MailSecret
from b2b_core.enums import (
    AccountHealthStatus,
    AcquisitionTaskStatus,
    ContactRoleCategory,
    DiscoveryProviderType,
    DraftStatus,
    ESignDocType,
    ESignDocumentStatus,
    ESignProviderName,
    EmailLogStatus,
    EmailVerificationStatus,
    Incoterm,
    IntentLevel,
    IntentSignalStatus,
    IntentSourcePlatform,
    KnowledgeChunkType,
    KnowledgeDocumentStatus,
    KnowledgeFileType,
    LLMProvider,
    LeadSource,
    LeadStatus,
    LookupOutcome,
    MeetingStatus,
    OutreachPlanStatus,
    ParserEngine,
    ProviderBillingMode,
    ReplyCategory,
    RuntimeMode,
    SequenceStatus,
    SuppressionReason,
    WADirection,
    WAInstanceStatus,
    WAMessageStatus,
    WAStatus,
    WATriggerType,
)


class TimestampMixin:
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class Lead(TimestampMixin, Base):
    __tablename__ = "leads"
    research_origin: Mapped[str] = mapped_column(String(24),server_default="UNVERIFIED")
    research_evidence = mapped_column(PolicyJSON, nullable=True)
    __table_args__ = (
        CheckConstraint(
            "status IN ('SCRAPED','ENRICHED','LOW_FIT','VERIFIED','CONTACTED','REPLIED','SURVEYED','MEETING_BOOKED','SAMPLE_CONFIRMED','DEAL_WON','DISQUALIFIED')",
            name="ck_leads_status",
        ),
        CheckConstraint(
            "lead_source IN ('GOOGLE_MAPS','INTENT_SIGNAL','MANUAL')",
            name="ck_leads_lead_source",
        ),
        CheckConstraint(
            "intent_level IN ('UNKNOWN','LOW','MEDIUM','HIGH_INTENT')",
            name="ck_leads_intent_level",
        ),
        CheckConstraint(
            "icp_score IS NULL OR (icp_score >= 0 AND icp_score <= 100)",
            name="ck_leads_icp_score_range",
        ),
        CheckConstraint(
            "wa_status IN ('UNKNOWN','VALID','NOT_ON_WHATSAPP','CONTACTED','REPLIED','OPTED_OUT')",
            name="ck_leads_wa_status",
        ),
        Index("ix_leads_status_intent", "status", "intent_level"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    company_name: Mapped[str] = mapped_column(String(255), nullable=False)
    category: Mapped[str | None] = mapped_column(String(255), nullable=True)
    country: Mapped[str | None] = mapped_column(String(100), nullable=True, index=True)
    city: Mapped[str | None] = mapped_column(String(120), nullable=True)
    address: Mapped[str | None] = mapped_column(Text, nullable=True)
    latitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    longitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    timezone: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    phone: Mapped[str | None] = mapped_column(String(64), nullable=True)
    phone_e164: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    wa_status: Mapped[str] = mapped_column(
        String(24),
        nullable=False,
        default=WAStatus.UNKNOWN.value,
        server_default=WAStatus.UNKNOWN.value,
        index=True,
    )
    wa_checked_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    website_url: Mapped[str | None] = mapped_column(String(512), nullable=True, index=True)
    google_maps_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    google_place_id: Mapped[str | None] = mapped_column(String(128), unique=True, nullable=True)
    rating: Mapped[float | None] = mapped_column(Float, nullable=True)
    review_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    source: Mapped[str] = mapped_column(String(64), nullable=False, default="gosom_gmaps", server_default="gosom_gmaps")
    lead_source: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=LeadSource.GOOGLE_MAPS.value,
        server_default=LeadSource.GOOGLE_MAPS.value,
        index=True,
    )

    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=LeadStatus.SCRAPED.value,
        server_default=LeadStatus.SCRAPED.value,
        index=True,
    )
    intent_level: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=IntentLevel.UNKNOWN.value,
        server_default=IntentLevel.UNKNOWN.value,
        index=True,
    )
    icp_score: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    icp_override: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
    )
    snooze_until: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ooo_reschedule_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default="0",
    )
    primary_email: Mapped[str | None] = mapped_column(String(320), nullable=True, index=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    # V3.2 Deal Closing Fields
    deal_value_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    deal_currency: Mapped[str] = mapped_column(String(8), nullable=False, default="USD", server_default="USD")
    won_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)

    # P0 B2B Lead Studio Fields
    task_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("acquisition_tasks.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    is_demo: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
        index=True,
    )
    customer_type: Mapped[str | None] = mapped_column(Text, nullable=True)
    recommended_action: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    research_status: Mapped[str] = mapped_column(
        String(24),
        nullable=False,
        default="PENDING",
        server_default="PENDING",
        index=True,
    )
    research_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_channel: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)

    # Relationships
    task: Mapped[AcquisitionTask | None] = relationship(back_populates="leads")
    outreach_plan: Mapped[OutreachPlan | None] = relationship(
        back_populates="lead",
        uselist=False,
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    email_verifications: Mapped[list[EmailVerification]] = relationship(
        back_populates="lead",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    ai_enrichment: Mapped[AIEnrichment | None] = relationship(
        back_populates="lead",
        uselist=False,
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    email_logs: Mapped[list[EmailLog]] = relationship(
        back_populates="lead",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    survey_responses: Mapped[list[SurveyResponse]] = relationship(
        back_populates="lead",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    email_replies: Mapped[list[EmailReply]] = relationship(
        back_populates="lead",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    wa_messages: Mapped[list[WAMessage]] = relationship(
        back_populates="lead",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    intent_signals: Mapped[list[IntentSignal]] = relationship(
        back_populates="promoted_lead",
        foreign_keys="IntentSignal.promoted_lead_id",
    )
    meetings: Mapped[list[Meeting]] = relationship(
        back_populates="lead",
    )
    contacts: Mapped[list[LeadContact]] = relationship(
        back_populates="lead",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    esign_documents: Mapped[list[ESignDocument]] = relationship(
        back_populates="lead",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class EmailVerification(TimestampMixin, Base):
    __tablename__ = "email_verifications"
    __table_args__ = (
        UniqueConstraint("lead_id", "email", name="uq_email_verifications_lead_email"),
        CheckConstraint(
            "status IN ('VALID','INVALID','RISKY')",
            name="ck_email_verifications_status",
        ),
        # Hard red-line invariant: a catch-all email can NEVER be classified as VALID.
        CheckConstraint(
            "NOT (status = 'VALID' AND is_catch_all = TRUE)",
            name="ck_email_verifications_no_valid_catch_all",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    lead_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("leads.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    email: Mapped[str] = mapped_column(String(320), nullable=False, index=True)
    source_page: Mapped[str | None] = mapped_column(String(512), nullable=True)

    syntax_valid: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    has_mx_records: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    mx_records: Mapped[list[str] | None] = mapped_column(JSONB, nullable=True)
    is_disposable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    is_role_account: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    is_catch_all: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))

    smtp_reachable: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    smtp_deliverable: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    smtp_response: Mapped[str | None] = mapped_column(Text, nullable=True)
    mocked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))

    status: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default=EmailVerificationStatus.INVALID.value,
        server_default=EmailVerificationStatus.INVALID.value,
        index=True,
    )
    verified_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    lead: Mapped[Lead] = relationship(back_populates="email_verifications")


class AIEnrichment(TimestampMixin, Base):
    __tablename__ = "ai_enrichments"
    __table_args__ = (
        CheckConstraint(
            "icp_score IS NULL OR (icp_score >= 0 AND icp_score <= 100)",
            name="ck_ai_enrichments_icp_score_range",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    lead_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("leads.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )
    raw_markdown_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    crawled_urls: Mapped[list[str]] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    company_type: Mapped[str | None] = mapped_column(String(128), nullable=True)
    main_products: Mapped[list[str]] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    icp_score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    icp_passed: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    icp_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    icp_breakdown: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    icebreaker: Mapped[str | None] = mapped_column(Text, nullable=True)
    icebreaker_edited: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
    )
    llm_model: Mapped[str | None] = mapped_column(String(128), nullable=True)
    raw_llm_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)

    lead: Mapped[Lead] = relationship(back_populates="ai_enrichment")


class SendingAccount(TimestampMixin, Base):
    __tablename__ = "sending_accounts"
    __table_args__ = (
        CheckConstraint(
            "daily_limit >= 1 AND daily_limit <= 200",
            name="ck_sending_accounts_daily_limit",
        ),
        CheckConstraint("sent_today >= 0", name="ck_sending_accounts_sent_today"),
        CheckConstraint(
            "health_status IN ('HEALTHY','WARMING','COOLDOWN','ERROR','PAUSED','PAUSED_ERROR')",
            name="ck_sending_accounts_health_status",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    label: Mapped[str] = mapped_column(String(128), nullable=False)
    from_name: Mapped[str] = mapped_column(String(128), nullable=False)
    email: Mapped[str] = mapped_column(String(320), unique=True, nullable=False, index=True)

    smtp_host: Mapped[str] = mapped_column(String(255), nullable=False)
    smtp_port: Mapped[int] = mapped_column(Integer, nullable=False, default=587, server_default="587")
    smtp_use_tls: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=text("true"))
    smtp_username: Mapped[str] = mapped_column(String(320), nullable=False)
    smtp_password: Mapped[str] = mapped_column(MailSecret(), nullable=False)

    imap_host: Mapped[str] = mapped_column(String(255), nullable=False)
    imap_port: Mapped[int] = mapped_column(Integer, nullable=False, default=993, server_default="993")
    imap_use_ssl: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=text("true"))
    imap_username: Mapped[str] = mapped_column(String(320), nullable=False)
    imap_password: Mapped[str] = mapped_column(MailSecret(), nullable=False)

    daily_limit: Mapped[int] = mapped_column(Integer, nullable=False, default=40, server_default="40")
    sent_today: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    consecutive_errors: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    bounces_today: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    daily_counter_reset_date: Mapped[dt.date] = mapped_column(
        Date,
        nullable=False,
        default=dt.date.today,
        server_default=func.current_date(),
    )
    last_sent_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_imap_sync_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    health_status: Mapped[str] = mapped_column(
        String(24),
        nullable=False,
        default=AccountHealthStatus.HEALTHY.value,
        server_default=AccountHealthStatus.HEALTHY.value,
        index=True,
    )
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=text("true"))

    email_logs: Mapped[list[EmailLog]] = relationship(back_populates="sending_account")


class EmailSequence(TimestampMixin, Base):
    __tablename__ = "email_sequences"
    __table_args__ = (
        CheckConstraint(
            "status IN ('DRAFT','ACTIVE','PAUSED','ARCHIVED')",
            name="ck_email_sequences_status",
        ),
        CheckConstraint("min_delay_seconds >= 10", name="ck_email_sequences_min_delay"),
        CheckConstraint(
            "max_delay_seconds >= min_delay_seconds",
            name="ck_email_sequences_delay_range",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(
        String(24),
        nullable=False,
        default=SequenceStatus.DRAFT.value,
        server_default=SequenceStatus.DRAFT.value,
        index=True,
    )
    # Ordered list of steps: [{step_number, delay_days, subject_template, body_template}]
    steps: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    min_delay_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=180, server_default="180")
    max_delay_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=480, server_default="480")
    survey_base_url: Mapped[str | None] = mapped_column(String(512), nullable=True)

    email_logs: Mapped[list[EmailLog]] = relationship(back_populates="sequence")


class EmailLog(TimestampMixin, Base):
    __tablename__ = "email_logs"
    simulated_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        CheckConstraint(
            "status IN ('QUEUED','SENDING','SENT','FAILED','CANCELLED','REPLIED','SIMULATED','UNKNOWN')",
            name="ck_email_logs_status",
        ),
        CheckConstraint("step_number >= 1", name="ck_email_logs_step_number"),
        Index("ix_email_logs_status_scheduled_at", "status", "scheduled_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    lead_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("leads.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # Mandatory link to the verified email record — validated by DB trigger
    email_verification_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("email_verifications.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    sequence_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("email_sequences.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    sending_account_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sending_accounts.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    step_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    recipient_email: Mapped[str] = mapped_column(String(320), nullable=False, index=True)
    subject: Mapped[str] = mapped_column(String(255), nullable=False)
    body_text: Mapped[str] = mapped_column(Text, nullable=False)

    scheduled_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    sent_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(
        String(24),
        nullable=False,
        default=EmailLogStatus.QUEUED.value,
        server_default=EmailLogStatus.QUEUED.value,
        index=True,
    )

    message_id: Mapped[str | None] = mapped_column(String(255), unique=True, nullable=True, index=True)
    in_reply_to_message_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    reply_snippet: Mapped[str | None] = mapped_column(Text, nullable=True)
    replied_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    lead: Mapped[Lead] = relationship(back_populates="email_logs")
    email_verification: Mapped[EmailVerification] = relationship()
    sequence: Mapped[EmailSequence | None] = relationship(back_populates="email_logs")
    sending_account: Mapped[SendingAccount | None] = relationship(back_populates="email_logs")


class SurveyResponse(Base):
    __tablename__ = "survey_responses"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    lead_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("leads.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    typebot_result_id: Mapped[str | None] = mapped_column(String(128), unique=True, nullable=True)
    purchase_volume: Mapped[str | None] = mapped_column(String(255), nullable=True)
    pain_points: Mapped[str | None] = mapped_column(Text, nullable=True)
    budget_range: Mapped[str | None] = mapped_column(String(255), nullable=True)
    raw_answers: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    submitted_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    lead: Mapped[Lead] = relationship(back_populates="survey_responses")


class SuppressionEntry(Base):
    __tablename__ = "suppression_list"
    __table_args__ = (
        CheckConstraint(
            "reason IN ('UNSUBSCRIBED','HARD_BOUNCE','MANUAL_DNC')",
            name="ck_suppression_list_reason",
        ),
        CheckConstraint(
            "email IS NOT NULL OR domain IS NOT NULL OR phone_e164 IS NOT NULL",
            name="ck_suppression_list_email_or_domain",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    domain: Mapped[str | None] = mapped_column(String(255), nullable=True)
    phone_e164: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    reason: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=SuppressionReason.MANUAL_DNC.value,
        server_default=SuppressionReason.MANUAL_DNC.value,
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )


class ICPConfig(TimestampMixin, Base):
    __tablename__ = "icp_configs"
    __table_args__ = (
        CheckConstraint("min_score >= 0 AND min_score <= 100", name="ck_icp_configs_min_score"),
        CheckConstraint(
            "wa_followup_delay_days >= 1 AND wa_followup_delay_days <= 30",
            name="ck_icp_configs_wa_followup_delay_days",
        ),
        CheckConstraint(
            "waterfall_min_icp_score >= 0 AND waterfall_min_icp_score <= 100",
            name="ck_icp_configs_waterfall_min_icp_score",
        ),
        CheckConstraint(
            "waterfall_daily_budget_usd >= 0 AND waterfall_monthly_budget_usd >= 0",
            name="ck_icp_configs_waterfall_budgets",
        ),
        CheckConstraint(
            "waterfall_cache_ttl_days >= 1 AND waterfall_cache_ttl_days <= 365",
            name="ck_icp_configs_waterfall_cache_ttl_days",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=text("true"),
        index=True,
    )
    product_summary: Mapped[str] = mapped_column(Text, nullable=False)
    target_industries: Mapped[str] = mapped_column(Text, nullable=False)
    disqualify_keywords: Mapped[str] = mapped_column(Text, nullable=False)
    min_score: Mapped[int] = mapped_column(Integer, nullable=False, default=75, server_default="75")
    faq_knowledge_base: Mapped[str] = mapped_column(Text, nullable=False)

    # V2.1 Cross-channel WhatsApp strategy & templates
    wa_fallback_enabled: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=text("true"),
    )
    wa_followup_enabled: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=text("true"),
    )
    wa_followup_delay_days: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=3,
        server_default="3",
    )
    wa_fallback_template: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default=(
            "Hi {{company_name}} team! {{icebreaker}} "
            "Would you like our latest wholesale catalog? Quick 60s spec link: {{survey_link}}"
        ),
        server_default=(
            "Hi {{company_name}} team! {{icebreaker}} "
            "Would you like our latest wholesale catalog? Quick 60s spec link: {{survey_link}}"
        ),
    )
    wa_followup_template: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default=(
            "Hi {{company_name}} team, quick follow-up on the email I sent ({{email_subject}}). "
            "Happy to send MOQ/lead-time specs here or via {{survey_link}} — let me know if helpful!"
        ),
        server_default=(
            "Hi {{company_name}} team, quick follow-up on the email I sent ({{email_subject}}). "
            "Happy to send MOQ/lead-time specs here or via {{survey_link}} — let me know if helpful!"
        ),
    )

    # V2.2 Intent Radar & Cal.com Meeting Booking Loop
    intent_keywords: Mapped[list[str]] = mapped_column(
        JSONB,
        nullable=False,
        default=lambda: [
            "looking for supplier",
            "wholesale MOQ",
            "private label manufacturer",
            "bulk distributor",
            "OEM factory",
            "request quote",
            "reliable manufacturer",
        ],
        server_default=text(
            '\'["looking for supplier","wholesale MOQ","private label manufacturer","bulk distributor","OEM factory","request quote","reliable manufacturer"]\'::jsonb'
        ),
    )
    calcom_booking_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    calcom_min_moq: Mapped[int | None] = mapped_column(Integer, nullable=True, default=100, server_default="100")

    # V3.1 BYOK Cost-Ordered Waterfall Decision-Maker Enrichment Config
    waterfall_enabled: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=text("true"),
    )
    waterfall_min_icp_score: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=80,
        server_default="80",
    )
    target_buyer_titles: Mapped[list[str]] = mapped_column(
        JSONB,
        nullable=False,
        default=lambda: [
            "Purchasing Manager",
            "Procurement Director",
            "Head of Supply Chain",
            "Buyer",
            "Category Manager",
            "Managing Director",
            "Owner",
        ],
        server_default=text(
            '\'["Purchasing Manager","Procurement Director","Head of Supply Chain","Buyer","Category Manager","Managing Director","Owner"]\'::jsonb'
        ),
    )
    waterfall_daily_budget_usd: Mapped[Decimal] = mapped_column(
        Numeric(10, 2),
        nullable=False,
        default=Decimal("5.00"),
        server_default="5.00",
    )
    waterfall_monthly_budget_usd: Mapped[Decimal] = mapped_column(
        Numeric(10, 2),
        nullable=False,
        default=Decimal("50.00"),
        server_default="50.00",
    )
    waterfall_cache_ttl_days: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=90,
        server_default="90",
    )

    # V3.2 Seller Billing / PI Header & Deal-Won Outbound Webhook
    seller_company_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    seller_address: Mapped[str | None] = mapped_column(Text, nullable=True)
    seller_bank_details: Mapped[str | None] = mapped_column(Text, nullable=True)
    default_payment_terms_sample: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="100% Prepaid via PayPal / Stripe / T/T before sample dispatch",
        server_default="100% Prepaid via PayPal / Stripe / T/T before sample dispatch",
    )
    default_payment_terms_bulk: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="30% T/T deposit upon PI confirmation, 70% balance before shipment",
        server_default="30% T/T deposit upon PI confirmation, 70% balance before shipment",
    )
    deal_won_webhook_url: Mapped[str | None] = mapped_column(Text, nullable=True)


class EmailReply(TimestampMixin, Base):
    __tablename__ = "email_replies"
    __table_args__ = (
        CheckConstraint(
            "ai_category IN ('INTERESTED','OBJECTION','OOO','UNSUBSCRIBE')",
            name="ck_email_replies_ai_category",
        ),
        CheckConstraint(
            "draft_status IN ('NOT_NEEDED','PENDING','APPROVED_SENT','DISCARDED','SIMULATED','UNKNOWN')",
            name="ck_email_replies_draft_status",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    lead_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("leads.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    email_log_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("email_logs.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    sending_account_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sending_accounts.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    message_id: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    in_reply_to: Mapped[str | None] = mapped_column(String(255), nullable=True)
    sender_email: Mapped[str] = mapped_column(String(320), nullable=False, index=True)
    subject: Mapped[str] = mapped_column(String(255), nullable=False)
    body_text: Mapped[str] = mapped_column(Text, nullable=False)
    received_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    ai_category: Mapped[str] = mapped_column(
        String(24),
        nullable=False,
        default=ReplyCategory.INTERESTED.value,
        index=True,
    )
    ai_confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.0, server_default="0.0")
    ai_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    ooo_return_date: Mapped[dt.date | None] = mapped_column(Date, nullable=True)

    draft_subject: Mapped[str | None] = mapped_column(String(255), nullable=True)
    draft_body: Mapped[str | None] = mapped_column(Text, nullable=True)
    draft_status: Mapped[str] = mapped_column(
        String(24),
        nullable=False,
        default=DraftStatus.NOT_NEEDED.value,
        server_default=DraftStatus.NOT_NEEDED.value,
        index=True,
    )
    reviewed_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    rag_citations: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    pricing_warning: Mapped[str | None] = mapped_column(Text, nullable=True)

    lead: Mapped[Lead] = relationship(back_populates="email_replies")
    email_log: Mapped[EmailLog | None] = relationship()
    sending_account: Mapped[SendingAccount | None] = relationship()


class WAInstance(TimestampMixin, Base):
    __tablename__ = "wa_instances"
    __table_args__ = (
        CheckConstraint(
            "status IN ('CONNECTED','DISCONNECTED','PAUSED_ERROR','QR_PENDING')",
            name="ck_wa_instances_status",
        ),
        CheckConstraint("daily_limit >= 1 AND daily_limit <= 100", name="ck_wa_instances_daily_limit"),
        CheckConstraint("sent_today >= 0", name="ck_wa_instances_sent_today"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    instance_name: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    phone_number: Mapped[str | None] = mapped_column(String(32), nullable=True)
    api_base_url: Mapped[str] = mapped_column(
        String(512),
        nullable=False,
        default="http://evolution-api:8080",
        server_default="http://evolution-api:8080",
    )
    status: Mapped[str] = mapped_column(
        String(24),
        nullable=False,
        default=WAInstanceStatus.CONNECTED.value,
        server_default=WAInstanceStatus.CONNECTED.value,
        index=True,
    )
    daily_limit: Mapped[int] = mapped_column(Integer, nullable=False, default=20, server_default="20")
    sent_today: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    daily_counter_reset_date: Mapped[dt.date] = mapped_column(
        Date,
        nullable=False,
        default=dt.date.today,
        server_default=func.current_date(),
    )
    consecutive_errors: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    last_sent_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_health_check_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    wa_messages: Mapped[list[WAMessage]] = relationship(back_populates="wa_instance")


class WAMessage(TimestampMixin, Base):
    __tablename__ = "wa_messages"
    __table_args__ = (
        CheckConstraint("direction IN ('OUTBOUND','INBOUND')", name="ck_wa_messages_direction"),
        CheckConstraint(
            "trigger_type IN ('EMAIL_FALLBACK','EMAIL_FOLLOWUP','MANUAL','INBOUND_REPLY')",
            name="ck_wa_messages_trigger_type",
        ),
        CheckConstraint(
            "status IN ('PENDING','SENT','FAILED','CANCELLED','RECEIVED','SIMULATED','UNKNOWN')",
            name="ck_wa_messages_status",
        ),
        CheckConstraint(
            "ai_category IS NULL OR ai_category IN ('INTERESTED','OBJECTION','OOO','UNSUBSCRIBE')",
            name="ck_wa_messages_ai_category",
        ),
        CheckConstraint(
            "draft_status IN ('NOT_NEEDED','PENDING','APPROVED_SENT','DISCARDED','SIMULATED','UNKNOWN')",
            name="ck_wa_messages_draft_status",
        ),
        Index("ix_wa_messages_status_scheduled_at", "status", "scheduled_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    lead_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("leads.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    wa_instance_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("wa_instances.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    direction: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default=WADirection.OUTBOUND.value,
        index=True,
    )
    trigger_type: Mapped[str] = mapped_column(
        String(24),
        nullable=False,
        default=WATriggerType.MANUAL.value,
    )
    remote_jid: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    body_text: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(
        String(24),
        nullable=False,
        default=WAMessageStatus.PENDING.value,
        server_default=WAMessageStatus.PENDING.value,
        index=True,
    )
    scheduled_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
        index=True,
    )
    sent_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    external_message_id: Mapped[str | None] = mapped_column(String(255), unique=True, nullable=True, index=True)
    ai_category: Mapped[str | None] = mapped_column(String(24), nullable=True)
    ai_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    ai_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    draft_body: Mapped[str | None] = mapped_column(Text, nullable=True)
    draft_status: Mapped[str] = mapped_column(
        String(24),
        nullable=False,
        default=DraftStatus.NOT_NEEDED.value,
        server_default=DraftStatus.NOT_NEEDED.value,
        index=True,
    )
    reviewed_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    rag_citations: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    pricing_warning: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    lead: Mapped[Lead] = relationship(back_populates="wa_messages")
    wa_instance: Mapped[WAInstance | None] = relationship(back_populates="wa_messages")


class IntentSignal(Base):
    __tablename__ = "intent_signals"
    research_origin = mapped_column(String(24), nullable=False, server_default="UNVERIFIED")
    __table_args__ = (
        UniqueConstraint(
            "source_platform",
            "external_id",
            name="uq_intent_signals_platform_external_id",
        ),
        CheckConstraint(
            "source_platform IN ('REDDIT','FORUM_RSS','LINKEDIN_WEBHOOK','SUBSCOPE','OTHER')",
            name="ck_intent_signals_source_platform",
        ),
        CheckConstraint(
            "ai_intent_score >= 0 AND ai_intent_score <= 100",
            name="ck_intent_signals_ai_intent_score",
        ),
        CheckConstraint(
            "status IN ('NEW','PROMOTED','IGNORED')",
            name="ck_intent_signals_status",
        ),
        Index("ix_intent_signals_status_score", "status", "ai_intent_score"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    source_platform: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=IntentSourcePlatform.OTHER.value,
        index=True,
    )
    external_id: Mapped[str] = mapped_column(String(255), nullable=False)
    source_url: Mapped[str] = mapped_column(String(1024), nullable=False)
    author_handle: Mapped[str | None] = mapped_column(String(160), nullable=True)
    title: Mapped[str] = mapped_column(String(512), nullable=False)
    raw_text: Mapped[str] = mapped_column(Text, nullable=False)
    matched_keywords: Mapped[list[str]] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    ai_intent_score: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", index=True)
    ai_pain_point: Mapped[str | None] = mapped_column(Text, nullable=True)
    suggested_angle: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(
        String(24),
        nullable=False,
        default=IntentSignalStatus.NEW.value,
        server_default=IntentSignalStatus.NEW.value,
        index=True,
    )
    promoted_lead_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("leads.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    detected_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    promoted_lead: Mapped[Lead | None] = relationship(
        back_populates="intent_signals",
        foreign_keys=[promoted_lead_id],
    )


class Meeting(TimestampMixin, Base):
    __tablename__ = "meetings"
    __table_args__ = (
        CheckConstraint(
            "status IN ('SCHEDULED','RESCHEDULED','CANCELLED')",
            name="ck_meetings_status",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    lead_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("leads.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    cal_booking_uid: Mapped[str] = mapped_column(String(160), unique=True, nullable=False, index=True)
    event_type: Mapped[str | None] = mapped_column(String(255), nullable=True)
    attendee_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    attendee_email: Mapped[str] = mapped_column(String(320), nullable=False, index=True)
    attendee_timezone: Mapped[str | None] = mapped_column(String(64), nullable=True)
    start_time: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    end_time: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    meeting_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    status: Mapped[str] = mapped_column(
        String(24),
        nullable=False,
        default=MeetingStatus.SCHEDULED.value,
        server_default=MeetingStatus.SCHEDULED.value,
        index=True,
    )
    needs_manual_attention: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
    )
    cancellation_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    raw_payload: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )

    lead: Mapped[Lead | None] = relationship(back_populates="meetings")


class KnowledgeDocument(TimestampMixin, Base):
    __tablename__ = "knowledge_documents"
    __table_args__ = (
        CheckConstraint(
            "file_type IN ('PDF_CATALOG','EXCEL_PRICING','CERTIFICATION','OTHER')",
            name="ck_knowledge_documents_file_type",
        ),
        CheckConstraint(
            "parser_engine IN ('docling','lightweight')",
            name="ck_knowledge_documents_parser_engine",
        ),
        CheckConstraint(
            "status IN ('PENDING','PROCESSING','READY','FAILED')",
            name="ck_knowledge_documents_status",
        ),
        CheckConstraint(
            "incoterm_default IN ('EXW','FOB','CIF','DDP')",
            name="ck_knowledge_documents_incoterm_default",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    file_type: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=KnowledgeFileType.PDF_CATALOG.value,
        server_default=KnowledgeFileType.PDF_CATALOG.value,
        index=True,
    )
    storage_path: Mapped[str] = mapped_column(String(1024), nullable=False)
    sha256_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    parser_engine: Mapped[str] = mapped_column(
        String(24),
        nullable=False,
        default=ParserEngine.LIGHTWEIGHT.value,
        server_default=ParserEngine.LIGHTWEIGHT.value,
    )
    status: Mapped[str] = mapped_column(
        String(24),
        nullable=False,
        default=KnowledgeDocumentStatus.PENDING.value,
        server_default=KnowledgeDocumentStatus.PENDING.value,
        index=True,
    )
    chunk_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    sku_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    currency: Mapped[str] = mapped_column(String(16), nullable=False, default="USD", server_default="USD")
    incoterm_default: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default=Incoterm.FOB.value,
        server_default=Incoterm.FOB.value,
    )
    effective_from: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    effective_until: Mapped[dt.date | None] = mapped_column(Date, nullable=True, index=True)
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=text("true"),
        index=True,
    )
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    chunks: Mapped[list[KnowledgeChunk]] = relationship(
        back_populates="document",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    price_tiers: Mapped[list[ProductPriceTier]] = relationship(
        back_populates="document",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class KnowledgeChunk(Base):
    __tablename__ = "knowledge_chunks"
    __table_args__ = (
        CheckConstraint(
            "chunk_type IN ('TEXT','TABLE','SKU_ROW')",
            name="ck_knowledge_chunks_chunk_type",
        ),
        Index("ix_knowledge_chunks_doc_idx", "document_id", "chunk_index"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("knowledge_documents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    section_title: Mapped[str | None] = mapped_column(String(255), nullable=True)
    page_or_sheet: Mapped[str | None] = mapped_column(String(128), nullable=True)
    chunk_type: Mapped[str] = mapped_column(
        String(24),
        nullable=False,
        default=KnowledgeChunkType.TEXT.value,
        server_default=KnowledgeChunkType.TEXT.value,
        index=True,
    )
    content_markdown: Mapped[str] = mapped_column(Text, nullable=False)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    embedding: Mapped[list[float] | None] = mapped_column(Vector(1536), nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    document: Mapped[KnowledgeDocument] = relationship(back_populates="chunks")


class ProductPriceTier(Base):
    __tablename__ = "product_price_tiers"
    __table_args__ = (
        CheckConstraint("moq >= 1", name="ck_product_price_tiers_moq"),
        CheckConstraint("max_qty IS NULL OR max_qty >= moq", name="ck_product_price_tiers_max_qty"),
        CheckConstraint("unit_price >= 0", name="ck_product_price_tiers_unit_price"),
        CheckConstraint(
            "incoterm IN ('EXW','FOB','CIF','DDP')",
            name="ck_product_price_tiers_incoterm",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("knowledge_documents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    sku_code: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    product_name: Mapped[str] = mapped_column(String(255), nullable=False)
    category: Mapped[str | None] = mapped_column(String(128), nullable=True)
    moq: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    max_qty: Mapped[int | None] = mapped_column(Integer, nullable=True)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    currency: Mapped[str] = mapped_column(String(16), nullable=False, default="USD", server_default="USD")
    incoterm: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default=Incoterm.FOB.value,
        server_default=Incoterm.FOB.value,
        index=True,
    )
    lead_time_days: Mapped[str | None] = mapped_column(String(128), nullable=True)
    packaging_info: Mapped[str | None] = mapped_column(Text, nullable=True)
    certifications: Mapped[list[str]] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    raw_row_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=text("true"),
        index=True,
    )

    document: Mapped[KnowledgeDocument] = relationship(back_populates="price_tiers")


class EnrichmentProvider(Base):
    __tablename__ = "enrichment_providers"
    __table_args__ = (
        CheckConstraint(
            "billing_mode IN ('FREE','PER_REQUEST','PER_VERIFIED_HIT')",
            name="ck_enrichment_providers_billing_mode",
        ),
        CheckConstraint("cost_per_lookup_usd >= 0", name="ck_enrichment_providers_cost_nonneg"),
        CheckConstraint("timeout_sec >= 1 AND timeout_sec <= 120", name="ck_enrichment_providers_timeout"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    provider_key: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    display_name: Mapped[str] = mapped_column(String(160), nullable=False)
    is_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=text("true"), index=True)
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=100, server_default="100", index=True)
    cost_per_lookup_usd: Mapped[Decimal] = mapped_column(
        Numeric(10, 4),
        nullable=False,
        default=Decimal("0.0000"),
        server_default="0.0000",
    )
    billing_mode: Mapped[str] = mapped_column(
        String(24),
        nullable=False,
        default=ProviderBillingMode.PER_REQUEST.value,
        server_default=ProviderBillingMode.PER_REQUEST.value,
    )
    # Only stores the ENV VAR NAME (e.g. HUNTER_API_KEY) — NEVER raw API secret values!
    api_key_env_var: Mapped[str | None] = mapped_column(String(128), nullable=True)
    base_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    timeout_sec: Mapped[int] = mapped_column(Integer, nullable=False, default=15, server_default="15")
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class LeadContact(Base):
    __tablename__ = "lead_contacts"
    __table_args__ = (
        CheckConstraint(
            "role_category IN ('PROCUREMENT','OWNER_EXEC','OPERATIONS','SALES_MGMT','GENERAL')",
            name="ck_lead_contacts_role_category",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    lead_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("leads.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    full_name: Mapped[str] = mapped_column(String(255), nullable=False)
    first_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    job_title: Mapped[str | None] = mapped_column(String(255), nullable=True)
    role_category: Mapped[str] = mapped_column(
        String(24),
        nullable=False,
        default=ContactRoleCategory.GENERAL.value,
        server_default=ContactRoleCategory.GENERAL.value,
    )
    email: Mapped[str] = mapped_column(String(320), nullable=False, index=True)
    email_verification_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("email_verifications.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    linkedin_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    source_provider: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    is_primary: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"), index=True)
    confidence_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    lead: Mapped[Lead] = relationship(back_populates="contacts")
    email_verification: Mapped[EmailVerification | None] = relationship()


class EnrichmentLookupLog(Base):
    __tablename__ = "enrichment_lookup_logs"
    __table_args__ = (
        CheckConstraint(
            "outcome IN ('HIT_VERIFIED','HIT_REJECTED_BY_VERIFIER','MISS','NO_API_KEY','BUDGET_BLOCKED','ERROR')",
            name="ck_enrichment_lookup_logs_outcome",
        ),
        CheckConstraint("billed_cost_usd >= 0", name="ck_enrichment_lookup_logs_cost_nonneg"),
        Index("ix_enrichment_lookup_logs_cache_expires", "cache_key", "expires_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    lead_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("leads.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    normalized_domain: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    provider_key: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    role_group: Mapped[str] = mapped_column(String(64), nullable=False, default="buyer_exec", server_default="buyer_exec")
    cache_key: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    cache_hit: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"), index=True)
    outcome: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    billed_cost_usd: Mapped[Decimal] = mapped_column(
        Numeric(10, 4),
        nullable=False,
        default=Decimal("0.0000"),
        server_default="0.0000",
    )
    returned_email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    returned_contact_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    returned_title: Mapped[str | None] = mapped_column(String(255), nullable=True)
    raw_summary_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    expires_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
        index=True,
    )

    lead: Mapped[Lead | None] = relationship()


class ESignDocument(TimestampMixin, Base):
    __tablename__ = "esign_documents"
    __table_args__ = (
        CheckConstraint(
            "doc_type IN ('SAMPLE_AGREEMENT','FORMAL_PI')",
            name="ck_esign_documents_doc_type",
        ),
        CheckConstraint(
            "provider IN ('docuseal','documenso','mock')",
            name="ck_esign_documents_provider",
        ),
        CheckConstraint(
            "incoterm IN ('EXW','FOB','CIF','DDP')",
            name="ck_esign_documents_incoterm",
        ),
        CheckConstraint(
            "status IN ('SENT','VIEWED','COMPLETED','DECLINED','VOIDED','EXPIRED')",
            name="ck_esign_documents_status",
        ),
        CheckConstraint("subtotal_amount >= 0", name="ck_esign_documents_subtotal_nonneg"),
        CheckConstraint("shipping_fee >= 0", name="ck_esign_documents_shipping_nonneg"),
        CheckConstraint("discount_amount >= 0", name="ck_esign_documents_discount_nonneg"),
        CheckConstraint("total_amount >= 0", name="ck_esign_documents_total_nonneg"),
        Index("ix_esign_documents_lead_status", "lead_id", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    lead_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("leads.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    reply_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("email_replies.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    document_number: Mapped[str] = mapped_column(String(48), unique=True, nullable=False, index=True)
    doc_type: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=ESignDocType.SAMPLE_AGREEMENT.value,
        index=True,
    )
    provider: Mapped[str] = mapped_column(
        String(24),
        nullable=False,
        default=ESignProviderName.MOCK.value,
    )
    external_submission_id: Mapped[str] = mapped_column(String(160), unique=True, nullable=False, index=True)
    signing_url: Mapped[str] = mapped_column(Text, nullable=False)
    signed_pdf_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    audit_log_url: Mapped[str | None] = mapped_column(Text, nullable=True)

    buyer_company: Mapped[str] = mapped_column(String(255), nullable=False)
    buyer_name: Mapped[str] = mapped_column(String(255), nullable=False)
    buyer_email: Mapped[str] = mapped_column(String(320), nullable=False)
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="USD", server_default="USD")
    incoterm: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default=Incoterm.FOB.value,
        server_default=Incoterm.FOB.value,
    )
    payment_terms: Mapped[str] = mapped_column(Text, nullable=False)
    line_items_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    subtotal_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False, default=Decimal("0.00"))
    shipping_fee: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        nullable=False,
        default=Decimal("0.00"),
        server_default="0.00",
    )
    discount_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        nullable=False,
        default=Decimal("0.00"),
        server_default="0.00",
    )
    total_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False, default=Decimal("0.00"))
    valid_until: Mapped[dt.date] = mapped_column(Date, nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    rendered_html: Mapped[str | None] = mapped_column(Text, nullable=True)

    status: Mapped[str] = mapped_column(
        String(24),
        nullable=False,
        default=ESignDocumentStatus.SENT.value,
        server_default=ESignDocumentStatus.SENT.value,
        index=True,
    )
    sent_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    viewed_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    declined_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    decline_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    raw_webhook_payload: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)

    lead: Mapped[Lead] = relationship(back_populates="esign_documents")
    reply: Mapped[EmailReply | None] = relationship()


class ESignWebhookEvent(Base):
    __tablename__ = "esign_webhook_events"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    provider: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    event_key: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    external_submission_id: Mapped[str | None] = mapped_column(String(160), nullable=True, index=True)
    processed_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    payload_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )


class SystemSettings(Base):
    __tablename__ = "system_settings"
    __table_args__ = (
        CheckConstraint("id = 1", name="ck_system_settings_singleton"),
        CheckConstraint(
            "runtime_mode IN ('DEMO','LIVE','LIVE_DISCOVERY','LIVE_FULL')",
            name="ck_system_settings_runtime_mode",
        ),
        CheckConstraint(
            "llm_provider IN ('deepseek','gemini','openai_compatible')",
            name="ck_system_settings_llm_provider",
        ),
        CheckConstraint(
            "discovery_provider IN ('gosom','serper_places','google_places')",
            name="ck_system_settings_discovery_provider",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False, default=1)
    runtime_mode: Mapped[str] = mapped_column(
        String(24),
        nullable=False,
        default=RuntimeMode.DEMO.value,
        server_default=RuntimeMode.DEMO.value,
    )
    onboarding_completed: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
    )
    llm_provider: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=LLMProvider.DEEPSEEK.value,
        server_default=LLMProvider.DEEPSEEK.value,
    )
    llm_base_url: Mapped[str] = mapped_column(
        String(512),
        nullable=False,
        default="https://api.deepseek.com/v1",
        server_default="https://api.deepseek.com/v1",
    )
    llm_model: Mapped[str] = mapped_column(
        String(128),
        nullable=False,
        default="deepseek-chat",
        server_default="deepseek-chat",
    )
    llm_api_key_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    discovery_provider: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=DiscoveryProviderType.SERPER_PLACES.value,
        server_default=DiscoveryProviderType.SERPER_PLACES.value,
    )
    discovery_api_key_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    web_search_api_key_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    default_product_desc: Mapped[str | None] = mapped_column(Text, nullable=True)
    default_country_market: Mapped[str | None] = mapped_column(String(128), nullable=True)
    default_target_industry: Mapped[str | None] = mapped_column(String(255), nullable=True)
    company_intro: Mapped[str | None] = mapped_column(Text, nullable=True)
    typebot_survey_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    webhook_secret_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    outreach_paused: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
    )
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class AcquisitionTask(Base):
    __tablename__ = "acquisition_tasks"
    source_policy = mapped_column(PolicyJSON, nullable=True)
    request_key = mapped_column(String(96),unique=True,nullable=True)
    request_hash = mapped_column(String(96),nullable=True)
    __table_args__ = (
        CheckConstraint(
            "status IN ('PENDING','DISCOVERING','RESEARCHING','GENERATING_PLANS','COMPLETED','PARTIAL_FAILED','CANCELLED','FAILED')",
            name="ck_acquisition_tasks_status",
        ),
        CheckConstraint(
            "target_count >= 1 AND target_count <= 500",
            name="ck_acquisition_tasks_target_count",
        ),
        CheckConstraint("discovered_count >= 0", name="ck_acquisition_tasks_discovered_nonneg"),
        CheckConstraint("deduped_count >= 0", name="ck_acquisition_tasks_deduped_nonneg"),
        CheckConstraint("contacts_extracted_count >= 0", name="ck_acquisition_tasks_contacts_nonneg"),
        CheckConstraint("verified_valid_count >= 0", name="ck_acquisition_tasks_verified_valid_nonneg"),
        CheckConstraint("risky_or_invalid_count >= 0", name="ck_acquisition_tasks_risky_invalid_nonneg"),
        CheckConstraint("researched_count >= 0", name="ck_acquisition_tasks_researched_nonneg"),
        CheckConstraint("qualified_count >= 0", name="ck_acquisition_tasks_qualified_nonneg"),
        CheckConstraint("plans_generated_count >= 0", name="ck_acquisition_tasks_plans_nonneg"),
        CheckConstraint("failed_count >= 0", name="ck_acquisition_tasks_failed_nonneg"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    is_demo: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
        index=True,
    )
    country_market: Mapped[str] = mapped_column(String(128), nullable=False)
    target_industry: Mapped[str] = mapped_column(String(255), nullable=False)
    my_product: Mapped[str] = mapped_column(Text, nullable=False)
    target_count: Mapped[int] = mapped_column(Integer, nullable=False, default=20, server_default="20")
    sources_json: Mapped[list[str]] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=AcquisitionTaskStatus.PENDING.value,
        server_default=AcquisitionTaskStatus.PENDING.value,
        index=True,
    )
    current_step: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        default=AcquisitionTaskStatus.PENDING.value,
        server_default=AcquisitionTaskStatus.PENDING.value,
    )
    discovered_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    deduped_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    contacts_extracted_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    verified_valid_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    risky_or_invalid_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    researched_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    qualified_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    plans_generated_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    failed_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    cancel_requested: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
    )
    stage_status_json: Mapped[dict[str, str]] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
        index=True,
    )
    completed_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    leads: Mapped[list[Lead]] = relationship(back_populates="task")
    outreach_plans: Mapped[list[OutreachPlan]] = relationship(back_populates="task")


class OutreachPlan(TimestampMixin, Base):
    __tablename__ = "outreach_plans"
    __table_args__ = (
        CheckConstraint(
            "status IN ('DRAFT','REVIEWED','QUEUED_OR_SENT','SKIPPED')",
            name="ck_outreach_plans_status",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    lead_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("leads.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )
    task_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("acquisition_tasks.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    email_subject: Mapped[str] = mapped_column(Text, nullable=False)
    email_body: Mapped[str] = mapped_column(Text, nullable=False)
    recommended_products_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    followup_steps_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    key_talking_points_json: Mapped[list[str]] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=OutreachPlanStatus.DRAFT.value,
        server_default=OutreachPlanStatus.DRAFT.value,
        index=True,
    )

    lead: Mapped[Lead] = relationship(back_populates="outreach_plan")
    task: Mapped[AcquisitionTask | None] = relationship(back_populates="outreach_plans")
