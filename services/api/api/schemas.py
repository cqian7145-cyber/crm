"""Pydantic v2 API request and response models."""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Any

from pydantic import BaseModel, Field


class EmailVerificationOut(BaseModel):
    id: uuid.UUID
    email: str
    source_page: str | None = None
    syntax_valid: bool
    has_mx_records: bool
    mx_records: list[str] | None = None
    is_disposable: bool
    is_role_account: bool
    is_catch_all: bool
    smtp_reachable: bool | None = None
    smtp_deliverable: bool | None = None
    smtp_response: str | None = None
    mocked: bool
    status: str
    verified_at: dt.datetime

    model_config = {"from_attributes": True}


class AIEnrichmentOut(BaseModel):
    id: uuid.UUID
    raw_markdown_summary: str | None = None
    crawled_urls: list[str] = []
    company_type: str | None = None
    main_products: list[str] = []
    icp_score: int | None = None
    icp_passed: bool | None = None
    icp_reason: str | None = None
    icp_breakdown: dict[str, Any] | None = None
    icebreaker: str | None = None
    icebreaker_edited: bool = False
    llm_model: str | None = None
    raw_llm_json: dict[str, Any] | None = None

    model_config = {"from_attributes": True}


class OutreachPlanOut(BaseModel):
    id: uuid.UUID
    lead_id: uuid.UUID
    task_id: uuid.UUID | None = None
    email_subject: str
    email_body: str
    recommended_products_json: list[dict[str, Any]] = []
    followup_steps_json: list[dict[str, Any]] = []
    key_talking_points_json: list[str] = []
    status: str
    created_at: dt.datetime
    updated_at: dt.datetime

    model_config = {"from_attributes": True}


class SurveyResponseOut(BaseModel):
    id: uuid.UUID
    lead_id: uuid.UUID
    typebot_result_id: str | None = None
    purchase_volume: str | None = None
    pain_points: str | None = None
    budget_range: str | None = None
    raw_answers: dict[str, Any] = {}
    submitted_at: dt.datetime

    model_config = {"from_attributes": True}


class IntentSignalSummaryOut(BaseModel):
    id: uuid.UUID
    source_platform: str
    source_url: str
    author_handle: str | None = None
    title: str
    ai_intent_score: int
    ai_pain_point: str | None = None
    suggested_angle: str | None = None
    detected_at: dt.datetime

    model_config = {"from_attributes": True}


class LeadContactOut(BaseModel):
    id: uuid.UUID
    lead_id: uuid.UUID
    full_name: str
    first_name: str | None = None
    job_title: str | None = None
    role_category: str
    email: str
    email_verification_id: uuid.UUID | None = None
    linkedin_url: str | None = None
    source_provider: str
    is_primary: bool = False
    confidence_score: float | None = None
    created_at: dt.datetime

    model_config = {"from_attributes": True}


class LeadOut(BaseModel):
    research_origin: str = "UNVERIFIED"
    research_evidence: dict | None = None
    id: uuid.UUID
    company_name: str
    category: str | None = None
    country: str | None = None
    city: str | None = None
    address: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    timezone: str | None = None
    phone: str | None = None
    phone_e164: str | None = None
    wa_status: str = "UNKNOWN"
    wa_checked_at: dt.datetime | None = None
    website_url: str | None = None
    google_maps_url: str | None = None
    rating: float | None = None
    review_count: int | None = None
    source: str
    lead_source: str = "GOOGLE_MAPS"
    status: str
    intent_level: str
    icp_score: int | None = None
    icp_override: bool = False
    snooze_until: dt.datetime | None = None
    ooo_reschedule_count: int = 0
    primary_email: str | None = None
    notes: str | None = None
    deal_value_usd: float | None = None
    deal_currency: str = "USD"
    won_at: dt.datetime | None = None
    task_id: uuid.UUID | None = None
    is_demo: bool = False
    customer_type: str | None = None
    recommended_action: str | None = None
    source_detail: str | None = None
    research_status: str = "PENDING"
    research_error: str | None = None
    source_channel: str | None = None
    created_at: dt.datetime
    updated_at: dt.datetime
    ai_enrichment: AIEnrichmentOut | None = None
    outreach_plan: OutreachPlanOut | None = None
    email_verifications: list[EmailVerificationOut] = []
    contacts: list[LeadContactOut] = []
    intent_signals: list[IntentSignalSummaryOut] = []
    calcom_booking_url: str | None = None

    model_config = {"from_attributes": True}


class LeadUpdateIn(BaseModel):
    status: str | None = None
    intent_level: str | None = None
    notes: str | None = None


class IcebreakerUpdateIn(BaseModel):
    icebreaker: str = Field(..., min_length=1, max_length=2000)


class EnrichTriggerIn(BaseModel):
    lead_ids: list[uuid.UUID] = Field(..., min_length=1)
    sync: bool = False


class SendingAccountCreateIn(BaseModel):
    label: str = Field(..., min_length=1, max_length=128)
    from_name: str = Field(..., min_length=1, max_length=128)
    email: str = Field(..., min_length=3, max_length=320)
    smtp_host: str
    smtp_port: int = 587
    smtp_use_tls: bool = True
    smtp_username: str
    smtp_password: str
    imap_host: str
    imap_port: int = 993
    imap_use_ssl: bool = True
    imap_username: str
    imap_password: str
    daily_limit: int = Field(default=40, ge=1, le=200)
    is_active: bool = True


class SendingAccountUpdateIn(BaseModel):
    label: str | None = None
    from_name: str | None = None
    daily_limit: int | None = Field(default=None, ge=1, le=200)
    health_status: str | None = None
    is_active: bool | None = None


class SendingAccountOut(BaseModel):
    id: uuid.UUID
    label: str
    from_name: str
    email: str
    smtp_host: str
    smtp_port: int
    imap_host: str
    imap_port: int
    daily_limit: int
    sent_today: int
    consecutive_errors: int
    bounces_today: int
    health_status: str
    last_error: str | None = None
    is_active: bool
    last_sent_at: dt.datetime | None = None
    last_imap_sync_at: dt.datetime | None = None

    model_config = {"from_attributes": True}


class SuppressionCreateIn(BaseModel):
    email: str | None = None
    domain: str | None = None
    phone_e164: str | None = None
    reason: str = "MANUAL_DNC"
    notes: str | None = None


class SuppressionOut(BaseModel):
    id: uuid.UUID
    email: str | None = None
    domain: str | None = None
    phone_e164: str | None = None
    reason: str
    notes: str | None = None
    created_at: dt.datetime

    model_config = {"from_attributes": True}


class SequenceStepIn(BaseModel):
    step_number: int = Field(..., ge=1)
    delay_days: int = Field(default=0, ge=0)
    subject_template: str = Field(..., min_length=1, max_length=255)
    body_template: str = Field(..., min_length=1)


class SequenceCreateIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=160)
    description: str | None = None
    steps: list[SequenceStepIn] = Field(..., min_length=1)
    min_delay_seconds: int = Field(default=180, ge=10)
    max_delay_seconds: int = Field(default=480, ge=10)
    survey_base_url: str | None = None


class SequenceUpdateIn(BaseModel):
    name: str | None = None
    description: str | None = None
    steps: list[SequenceStepIn] | None = None
    min_delay_seconds: int | None = Field(default=None, ge=10)
    max_delay_seconds: int | None = Field(default=None, ge=10)
    survey_base_url: str | None = None


class SequenceOut(BaseModel):
    id: uuid.UUID
    name: str
    description: str | None = None
    status: str
    steps: list[dict[str, Any]]
    min_delay_seconds: int
    max_delay_seconds: int
    survey_base_url: str | None = None
    created_at: dt.datetime
    updated_at: dt.datetime

    model_config = {"from_attributes": True}


class SequenceEnrollIn(BaseModel):
    lead_ids: list[uuid.UUID] | None = None


class EmailLogOut(BaseModel):
    id: uuid.UUID
    lead_id: uuid.UUID
    sequence_id: uuid.UUID | None = None
    sending_account_id: uuid.UUID | None = None
    step_number: int
    recipient_email: str
    subject: str
    body_text: str
    scheduled_at: dt.datetime
    sent_at: dt.datetime | None = None
    status: str
    message_id: str | None = None
    reply_snippet: str | None = None
    replied_at: dt.datetime | None = None
    error_message: str | None = None

    model_config = {"from_attributes": True}


class TypebotWebhookIn(BaseModel):
    lead_id: uuid.UUID
    result_id: str | None = None
    purchase_volume: str | None = None
    pain_points: str | None = None
    budget_range: str | None = None
    answers: dict[str, Any] = Field(default_factory=dict)


class ICPConfigOut(BaseModel):
    id: uuid.UUID
    name: str
    is_active: bool
    product_summary: str
    target_industries: str
    disqualify_keywords: str
    min_score: int
    faq_knowledge_base: str
    intent_keywords: list[str] = []
    calcom_booking_url: str | None = None
    calcom_min_moq: int | None = 100
    waterfall_enabled: bool = True
    waterfall_min_icp_score: int = 80
    target_buyer_titles: list[str] = []
    waterfall_daily_budget_usd: float = 5.0
    waterfall_monthly_budget_usd: float = 50.0
    waterfall_cache_ttl_days: int = 90
    seller_company_name: str | None = None
    seller_address: str | None = None
    seller_bank_details: str | None = None
    default_payment_terms_sample: str = "100% Prepaid via PayPal / Stripe / T/T before sample dispatch"
    default_payment_terms_bulk: str = "30% T/T deposit upon PI confirmation, 70% balance before shipment"
    deal_won_webhook_url: str | None = None
    updated_at: dt.datetime

    model_config = {"from_attributes": True}


class ICPConfigUpdateIn(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    product_summary: str | None = None
    target_industries: str | None = None
    disqualify_keywords: str | None = None
    min_score: int | None = Field(default=None, ge=0, le=100)
    faq_knowledge_base: str | None = None
    intent_keywords: list[str] | None = None
    calcom_booking_url: str | None = None
    calcom_min_moq: int | None = Field(default=None, ge=0, le=1000000)
    waterfall_enabled: bool | None = None
    waterfall_min_icp_score: int | None = Field(default=None, ge=0, le=100)
    target_buyer_titles: list[str] | None = None
    waterfall_daily_budget_usd: float | None = Field(default=None, ge=0, le=100000)
    waterfall_monthly_budget_usd: float | None = Field(default=None, ge=0, le=1000000)
    waterfall_cache_ttl_days: int | None = Field(default=None, ge=1, le=3650)
    seller_company_name: str | None = None
    seller_address: str | None = None
    seller_bank_details: str | None = None
    default_payment_terms_sample: str | None = None
    default_payment_terms_bulk: str | None = None
    deal_won_webhook_url: str | None = None


class ESignLineItemIn(BaseModel):
    sku_code: str = Field(..., min_length=1, max_length=128)
    product_name: str = Field(..., min_length=1, max_length=255)
    qty: int = Field(..., ge=1, le=10000000)
    unit_price: str | float | int
    lead_time_days: str | None = None


class ESignDocumentCreateIn(BaseModel):
    lead_id: uuid.UUID
    reply_id: uuid.UUID | None = None
    doc_type: str = "SAMPLE_AGREEMENT"
    buyer_company: str | None = None
    buyer_name: str | None = None
    buyer_email: str | None = None
    currency: str = "USD"
    incoterm: str = "FOB"
    payment_terms: str | None = None
    line_items: list[ESignLineItemIn] = Field(..., min_length=1)
    shipping_fee: str | float | int = "0.00"
    discount_amount: str | float | int = "0.00"
    # Intentionally accepted & ignored if a client sends it — backend ALWAYS recalculates with Decimal!
    total_amount: str | float | int | None = None
    valid_until: dt.date | None = None
    notes: str | None = None


class AttachSigningLinkIn(BaseModel):
    document_id: uuid.UUID


class SimulateDocuSealWebhookIn(BaseModel):
    document_id: uuid.UUID
    event_type: str = Field(
        default="form.completed",
        pattern="^(form\\.viewed|form\\.completed|form\\.declined|submission\\.expired)$",
    )
    event_key: str | None = None
    signed_pdf_url: str | None = None
    decline_reason: str | None = None


class EnrichmentProviderOut(BaseModel):
    id: uuid.UUID
    provider_key: str
    display_name: str
    is_enabled: bool
    priority: int
    cost_per_lookup_usd: float
    billing_mode: str
    api_key_env_var: str | None = None
    has_api_key: bool = False
    mock_mode: bool = True
    base_url: str | None = None
    timeout_sec: int = 15
    updated_at: dt.datetime

    model_config = {"from_attributes": True}


class EnrichmentProviderUpdateIn(BaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=160)
    is_enabled: bool | None = None
    priority: int | None = Field(default=None, ge=0, le=10000)
    cost_per_lookup_usd: float | None = Field(default=None, ge=0, le=100)
    billing_mode: str | None = None
    base_url: str | None = None
    timeout_sec: int | None = Field(default=None, ge=1, le=120)


class WaterfallTriggerIn(BaseModel):
    override_icp_threshold: bool = True
    role_group: str = Field(default="buyer_exec", min_length=1, max_length=64)


class BatchWaterfallTriggerIn(BaseModel):
    lead_ids: list[uuid.UUID] = Field(..., min_length=1)
    respect_auto_gate: bool = False
    override_icp_threshold: bool = True
    role_group: str = Field(default="buyer_exec", min_length=1, max_length=64)


class ReplyDraftUpdateIn(BaseModel):
    draft_subject: str | None = None
    draft_body: str | None = None
    discard: bool = False


class SimulateReplyIn(BaseModel):
    lead_id: uuid.UUID
    body_text: str = Field(..., min_length=1)
    subject: str | None = None
    sender_email: str | None = None
    message_id: str | None = None


class IntentSignalIn(BaseModel):
    source_platform: str = "OTHER"
    external_id: str = Field(..., min_length=1, max_length=255)
    source_url: str = Field(..., min_length=1, max_length=1024)
    author_handle: str | None = None
    title: str = Field(..., min_length=1, max_length=512)
    raw_text: str = Field(..., min_length=1)
    detected_at: dt.datetime | str | None = None


class IntentSignalOut(BaseModel):
    id: uuid.UUID
    source_platform: str
    external_id: str
    source_url: str
    author_handle: str | None = None
    title: str
    raw_text: str
    matched_keywords: list[str] = []
    ai_intent_score: int
    ai_pain_point: str | None = None
    suggested_angle: str | None = None
    status: str
    promoted_lead_id: uuid.UUID | None = None
    detected_at: dt.datetime
    created_at: dt.datetime

    model_config = {"from_attributes": True}


class MeetingOut(BaseModel):
    id: uuid.UUID
    lead_id: uuid.UUID | None = None
    cal_booking_uid: str
    event_type: str | None = None
    attendee_name: str | None = None
    attendee_email: str
    attendee_timezone: str | None = None
    start_time: dt.datetime
    end_time: dt.datetime
    meeting_url: str | None = None
    status: str
    needs_manual_attention: bool = False
    cancellation_reason: str | None = None
    created_at: dt.datetime
    updated_at: dt.datetime
    lead_summary: dict[str, Any] | None = None

    model_config = {"from_attributes": True}


class SimulateCalcomBookingIn(BaseModel):
    event: str = Field(default="BOOKING_CREATED", pattern="^(BOOKING_CREATED|BOOKING_RESCHEDULED|BOOKING_CANCELLED)$")
    lead_id: uuid.UUID | None = None
    cal_booking_uid: str | None = None
    attendee_name: str | None = None
    attendee_email: str | None = None
    attendee_timezone: str = "America/New_York"
    start_time: dt.datetime | None = None
    end_time: dt.datetime | None = None
    meeting_url: str = "https://meet.google.com/b2b-export-demo"
    cancellation_reason: str | None = None


# ---------------------------------------------------------------------------
# P0 B2B Lead Studio Schemas
# ---------------------------------------------------------------------------


class SystemSettingsOut(BaseModel):
    id: int = 1
    runtime_mode: str = "DEMO"
    onboarding_completed: bool = False
    llm_provider: str = "deepseek"
    llm_base_url: str = "https://api.deepseek.com/v1"
    llm_model: str = "deepseek-chat"
    llm_api_key_masked: str | None = None
    llm_is_configured: bool = False
    discovery_provider: str = "serper_places"
    discovery_api_key_masked: str | None = None
    discovery_is_configured: bool = False
    web_search_api_key_masked: str | None = None
    web_search_configured: bool = False
    default_product_desc: str | None = None
    default_country_market: str | None = None
    default_target_industry: str | None = None
    company_intro: str | None = None
    typebot_survey_url: str | None = None
    webhook_endpoint_url: str = "/api/webhooks/typebot"
    webhook_secret_masked: str | None = None
    webhook_secret_configured: bool = False
    outreach_paused: bool = False
    demo_leads_count: int = 0
    demo_tasks_count: int = 0
    live_leads_count: int = 0
    live_tasks_count: int = 0
    healthy_sending_accounts_count: int = 0
    updated_at: dt.datetime


class SystemSettingsUpdateIn(BaseModel):
    runtime_mode: str | None = None
    onboarding_completed: bool | None = None
    llm_provider: str | None = None
    llm_base_url: str | None = None
    llm_model: str | None = None
    llm_api_key: str | None = None
    clear_llm_api_key: bool = False
    discovery_provider: str | None = None
    discovery_api_key: str | None = None
    clear_discovery_api_key: bool = False
    web_search_api_key: str | None = None
    clear_web_search_api_key: bool = False
    default_product_desc: str | None = None
    default_country_market: str | None = None
    default_target_industry: str | None = None
    company_intro: str | None = None
    typebot_survey_url: str | None = None
    webhook_secret: str | None = None
    clear_webhook_secret: bool = False


class ConnectionTestIn(BaseModel):
    target: str = Field(
        default="all",
        pattern="^(llm|discovery|web_search|email_verifier|sending_accounts|all)$",
    )


class DnsHealthIn(BaseModel):
    domain: str = Field(..., min_length=1, max_length=255)


class AcquisitionTaskCreateIn(BaseModel):
    country_market: str = Field(..., min_length=1, max_length=128)
    target_industry: str = Field(..., min_length=1, max_length=255)
    my_product: str = Field(..., min_length=1, max_length=2000)
    target_count: int = Field(default=20, ge=1, le=200)
    sources: list[str] = Field(default_factory=lambda: ["google_maps", "company_website"])
    auto_research: bool = True
    auto_generate_plans: bool = False
    sync: bool = False


class AcquisitionTaskOut(BaseModel):
    source_policy: dict | None = None
    id: uuid.UUID
    is_demo: bool
    country_market: str
    target_industry: str
    my_product: str
    target_count: int
    sources_json: list[str] = []
    status: str
    current_step: str
    discovered_count: int
    deduped_count: int = 0
    contacts_extracted_count: int = 0
    verified_valid_count: int = 0
    risky_or_invalid_count: int = 0
    researched_count: int
    qualified_count: int
    plans_generated_count: int
    failed_count: int = 0
    cancel_requested: bool = False
    stage_status_json: dict[str, str] = {}
    error_message: str | None = None
    created_at: dt.datetime
    completed_at: dt.datetime | None = None

    model_config = {"from_attributes": True}


class AcquisitionTaskDetailOut(AcquisitionTaskOut):
    leads: list[LeadOut] = []


class LeadResearchIn(BaseModel):
    my_product: str | None = None
    target_industry: str | None = None


class BatchLeadIdsIn(BaseModel):
    lead_ids: list[uuid.UUID] = Field(..., min_length=1, max_length=200)
    my_product: str | None = None
    target_industry: str | None = None


class OutreachPlanGenerateIn(BaseModel):
    my_product: str | None = None


class OutreachPlanUpdateIn(BaseModel):
    email_subject: str | None = Field(default=None, min_length=1, max_length=500)
    email_body: str | None = Field(default=None, min_length=1)
    recommended_products_json: list[dict[str, Any]] | None = None
    followup_steps_json: list[dict[str, Any]] | None = None
    key_talking_points_json: list[str] | None = None
    status: str | None = None
