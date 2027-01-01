export const API_BASE_URL =
  typeof window !== "undefined"
    ? ""
    : (process.env.API_INTERNAL_URL || process.env.NEXT_PUBLIC_API_URL || "http://127.0.0.1:8000").replace(/\/$/, "");

export interface EmailVerification {
  id: string;
  email: string;
  source_page: string | null;
  syntax_valid: boolean;
  has_mx_records: boolean;
  mx_records: string[] | null;
  is_disposable: boolean;
  is_role_account: boolean;
  is_catch_all: boolean;
  smtp_reachable: boolean | null;
  smtp_deliverable: boolean | null;
  smtp_response: string | null;
  mocked: boolean;
  status: "VALID" | "INVALID" | "RISKY";
  verified_at: string;
}

export interface ICPBreakdown {
  industry_fit?: number;
  business_model_fit?: number;
  scale_signal?: number;
  red_flags?: string[];
}

export interface AIEnrichment {
  id: string;
  raw_markdown_summary: string | null;
  crawled_urls: string[];
  company_type: string | null;
  main_products: string[];
  icp_score: number | null;
  icp_passed: boolean | null;
  icp_reason: string | null;
  icp_breakdown: ICPBreakdown | null;
  icebreaker: string | null;
  icebreaker_edited: boolean;
  llm_model: string | null;
  raw_llm_json?: {
    business_summary?: string;
    customer_type?: string;
    recommended_action?: string;
    my_product_context?: string;
    target_industry_context?: string;
    [key: string]: unknown;
  } | null;
}

export interface RecommendedProductItem {
  item_name: string;
  angle: string;
  suggested_moq_or_offer: string;
}

export interface FollowupStepItem {
  day_offset: number;
  channel: string;
  objective: string;
  message_draft: string;
}

export interface OutreachPlan {
  id: string;
  lead_id: string;
  task_id: string | null;
  email_subject: string;
  email_body: string;
  recommended_products_json: RecommendedProductItem[];
  followup_steps_json: FollowupStepItem[];
  key_talking_points_json: string[];
  status: "DRAFT" | "REVIEWED" | "QUEUED_OR_SENT" | "SKIPPED";
  created_at: string;
  updated_at: string;
}

export interface OutreachQueueEligibility {
  can_auto_queue: boolean;
  valid_email: string | null;
  block_code: string | null;
  block_reason: string | null;
  is_demo_dry_run: boolean;
}

export interface OutreachReviewItem extends OutreachPlan {
  survey_link: string;
  queue_eligibility: OutreachQueueEligibility;
  lead: {
    id: string;
    company_name: string;
    country: string | null;
    city: string | null;
    website_url: string | null;
    primary_email: string | null;
    phone: string | null;
    icp_score: number | null;
    customer_type: string | null;
    recommended_action: string | null;
    source_detail: string | null;
    is_demo: boolean;
    status: string;
    business_summary: string | null;
    icp_reason: string | null;
    main_products: string[];
    email_verifications: Array<{
      id: string;
      email: string;
      status: "VALID" | "INVALID" | "RISKY";
      is_catch_all: boolean;
      is_disposable: boolean;
      is_role_account: boolean;
      smtp_response: string | null;
    }>;
  };
}

export type RuntimeModeValue = "DEMO" | "LIVE_DISCOVERY" | "LIVE_FULL" | "LIVE";

export interface OutreachPlansResponse {
  runtime_mode: RuntimeModeValue;
  outreach_paused: boolean;
  has_active_account: boolean;
  status_counts: Record<string, number>;
  items: OutreachReviewItem[];
}

export interface OutreachOverviewResponse {
  runtime_mode: RuntimeModeValue;
  outreach_paused: boolean;
  queue_stats: {
    queued: number;
    sending: number;
    sent: number;
    replied: number;
    failed: number;
    cancelled: number;
    paused_accounts: number;
    simulated: number;
    unknown: number;
  };
  sending_accounts: Array<{
    id: string;
    label: string;
    from_name: string;
    email: string;
    daily_limit: number;
    sent_today: number;
    bounces_today: number;
    consecutive_errors: number;
    health_status: string;
    last_error: string | null;
    is_active: boolean;
  }>;
  recent_email_logs: Array<{
    message_id: string | null;
    simulated_at: string | null;
    id: string;
    lead_id: string;
    company_name: string | null;
    step_number: number;
    recipient_email: string;
    subject: string;
    status: string;
    scheduled_at: string;
    sent_at: string | null;
    error_message: string | null;
  }>;
  high_intent_surveys: Array<{
    id: string;
    lead_id: string;
    company_name: string;
    country: string | null;
    city: string | null;
    primary_email: string | null;
    icp_score: number | null;
    customer_type: string | null;
    lead_status: string | null;
    purchase_volume: string | null;
    budget_range: string | null;
    pain_points: string | null;
    submitted_at: string;
  }>;
}

export interface SystemSettings {
  id: number;
  runtime_mode: RuntimeModeValue;
  onboarding_completed: boolean;
  llm_provider: "deepseek" | "gemini" | "openai_compatible";
  llm_base_url: string;
  llm_model: string;
  llm_api_key_masked: string | null;
  llm_is_configured: boolean;
  discovery_provider: "gosom" | "serper_places" | "google_places";
  discovery_api_key_masked: string | null;
  discovery_is_configured: boolean;
  web_search_api_key_masked?: string | null;
  web_search_configured?: boolean;
  default_product_desc: string | null;
  default_country_market?: string | null;
  default_target_industry?: string | null;
  company_intro?: string | null;
  typebot_survey_url?: string | null;
  webhook_endpoint_url?: string;
  webhook_secret_masked?: string | null;
  webhook_secret_configured?: boolean;
  outreach_paused?: boolean;
  demo_leads_count: number;
  demo_tasks_count: number;
  live_leads_count?: number;
  live_tasks_count?: number;
  healthy_sending_accounts_count?: number;
  updated_at: string;
}

export interface ConnectionCheckResult {
  target: string;
  ok: boolean;
  latency_ms: number;
  message: string;
  details?: Record<string, unknown>;
}

export interface ConnectionTestResponse {
  target: string;
  all_ok: boolean;
  live_ready: boolean;
  live_discovery_ready?: boolean;
  live_full_ready?: boolean;
  checks: Record<string, ConnectionCheckResult>;
}

export interface DnsRecordCheck {
  status: "green" | "yellow" | "red";
  ok: boolean;
  records: string[];
  summary: string;
}

export interface DnsHealthResponse {
  domain: string;
  overall_status: "green" | "yellow" | "red";
  overall_message: string;
  latency_ms: number;
  checks: {
    mx: DnsRecordCheck;
    spf: DnsRecordCheck;
    dmarc: DnsRecordCheck;
  };
}

export interface SendingAccountTestResponse {
  account_id: string;
  email: string;
  ok: boolean;
  smtp: { ok: boolean; latency_ms: number; message: string };
  imap: { ok: boolean; latency_ms: number; message: string };
}

export type TaskStageState =
  | "pending"
  | "in_progress"
  | "done"
  | "partial_failed"
  | "cancelled"
  | "skipped";

export interface AcquisitionTask {
  id: string;
  is_demo: boolean;
  country_market: string;
  target_industry: string;
  my_product: string;
  target_count: number;
  sources_json: string[];
  status:
    | "PENDING"
    | "DISCOVERING"
    | "RESEARCHING"
    | "GENERATING_PLANS"
    | "COMPLETED"
    | "PARTIAL_FAILED"
    | "CANCELLED"
    | "FAILED";
  current_step: string;
  discovered_count: number;
  deduped_count: number;
  contacts_extracted_count: number;
  verified_valid_count: number;
  risky_or_invalid_count: number;
  researched_count: number;
  qualified_count: number;
  plans_generated_count: number;
  failed_count: number;
  cancel_requested: boolean;
  stage_status_json: Record<string, TaskStageState>;
  error_message: string | null;
  created_at: string;
  completed_at: string | null;
}

export interface AcquisitionTaskDetail extends AcquisitionTask {
  leads: Lead[];
}

export interface EmailLogItem {
  id: string;
  lead_id: string;
  step_number: number;
  recipient_email: string;
  subject: string;
  body_text: string;
  scheduled_at: string;
  sent_at: string | null;
  status: string;
  replied_at: string | null;
  error_message: string | null;
  created_at: string;
}

export interface LeadHistoryResponse {
  lead_id: string;
  email_logs: Array<{
    id: string;
    step_number: number;
    recipient_email: string;
    subject: string;
    body_text: string;
    status: string;
    scheduled_at: string;
    sent_at: string | null;
    replied_at: string | null;
    error_message: string | null;
  }>;
  replies: Array<{
    id: string;
    sender_email: string;
    subject: string;
    body_text: string;
    ai_category: string;
    ai_summary: string | null;
    draft_status: string;
    received_at: string;
  }>;
  surveys: Array<{
    id: string;
    purchase_volume: string | null;
    pain_points: string | null;
    budget_range: string | null;
    submitted_at: string;
  }>;
  esign_documents: Array<{
    id: string;
    document_number: string;
    doc_type: string;
    status: string;
    total_amount: number;
    currency: string;
    signing_url: string;
    created_at: string;
  }>;
}

export interface IntentSignalSummary {
  id: string;
  source_platform: string;
  source_url: string;
  author_handle: string | null;
  title: string;
  ai_intent_score: number;
  ai_pain_point: string | null;
  suggested_angle: string | null;
  detected_at: string;
}

export interface IntentSignalItem {
  id: string;
  source_platform: "REDDIT" | "FORUM_RSS" | "LINKEDIN_WEBHOOK" | "SUBSCOPE" | "OTHER";
  external_id: string;
  source_url: string;
  author_handle: string | null;
  title: string;
  raw_text: string;
  matched_keywords: string[];
  ai_intent_score: number;
  ai_pain_point: string | null;
  suggested_angle: string | null;
  status: "NEW" | "PROMOTED" | "IGNORED";
  promoted_lead_id: string | null;
  detected_at: string;
  created_at: string;
}

export interface MeetingItem {
  id: string;
  lead_id: string | null;
  cal_booking_uid: string;
  event_type: string | null;
  attendee_name: string | null;
  attendee_email: string;
  attendee_timezone: string | null;
  start_time: string;
  end_time: string;
  meeting_url: string | null;
  status: "SCHEDULED" | "RESCHEDULED" | "CANCELLED";
  needs_manual_attention: boolean;
  cancellation_reason: string | null;
  created_at: string;
  updated_at: string;
  lead_summary: {
    company_name: string;
    status: string;
    intent_level: string;
    lead_source: string;
    country: string | null;
    city: string | null;
    timezone: string | null;
    primary_email: string | null;
    phone_e164: string | null;
  } | null;
}

export interface LeadContact {
  id: string;
  lead_id: string;
  full_name: string;
  first_name: string | null;
  job_title: string | null;
  role_category: "PROCUREMENT" | "OWNER_EXEC" | "OPERATIONS" | "SALES_MGMT" | "GENERAL";
  email: string;
  email_verification_id: string | null;
  linkedin_url: string | null;
  source_provider: string;
  is_primary: boolean;
  confidence_score: number | null;
  created_at: string;
}

export interface Lead {
  id: string;
  company_name: string;
  category: string | null;
  country: string | null;
  city: string | null;
  address: string | null;
  latitude: number | null;
  longitude: number | null;
  timezone: string | null;
  phone: string | null;
  phone_e164: string | null;
  wa_status: "UNKNOWN" | "VALID" | "NOT_ON_WHATSAPP" | "CONTACTED" | "REPLIED" | "OPTED_OUT";
  wa_checked_at: string | null;
  website_url: string | null;
  google_maps_url: string | null;
  rating: number | null;
  review_count: number | null;
  source: string;
  lead_source: "GOOGLE_MAPS" | "INTENT_SIGNAL" | "MANUAL";
  status:
    | "SCRAPED"
    | "ENRICHED"
    | "LOW_FIT"
    | "VERIFIED"
    | "CONTACTED"
    | "REPLIED"
    | "SURVEYED"
    | "MEETING_BOOKED"
    | "SAMPLE_CONFIRMED"
    | "DEAL_WON"
    | "DISQUALIFIED";
  intent_level: "UNKNOWN" | "LOW" | "MEDIUM" | "HIGH_INTENT";
  icp_score: number | null;
  icp_override: boolean;
  snooze_until: string | null;
  ooo_reschedule_count: number;
  primary_email: string | null;
  notes: string | null;
  deal_value_usd?: number | null;
  deal_currency?: string;
  won_at?: string | null;
  task_id?: string | null;
  is_demo?: boolean;
  customer_type?: string | null;
  recommended_action?: string | null;
  source_detail?: string | null;
  research_status?: "PENDING" | "COMPLETED" | "FAILED";
  research_error?: string | null;
  source_channel?: string | null;
  created_at: string;
  updated_at: string;
  ai_enrichment: AIEnrichment | null;
  outreach_plan?: OutreachPlan | null;
  email_verifications: EmailVerification[];
  contacts?: LeadContact[];
  intent_signals: IntentSignalSummary[];
  calcom_booking_url: string | null;
}

export interface DashboardStats {
  total_leads: number;
  valid_verified_leads: number;
  low_fit_count: number;
  icp_scored_count: number;
  icp_pass_rate: number;
  replies_by_category: Record<"INTERESTED" | "OBJECTION" | "OOO" | "UNSUBSCRIBE", number>;
  pending_drafts_count: number;
  high_intent_signals_new_count: number;
  total_new_signals_count: number;
  meetings_booked_count: number;
  meetings_cancelled_attention_count: number;
  sample_confirmed_count?: number;
  deal_won_count?: number;
  pending_signatures_count?: number;
  declined_signatures_count?: number;
  signed_deal_value_usd?: number;
  waterfall_today_spend_usd?: number;
  waterfall_month_spend_usd?: number;
  waterfall_daily_budget_usd?: number;
  waterfall_monthly_budget_usd?: number;
  waterfall_cache_hits_saved?: number;
  waterfall_cache_savings_usd?: number;
  waterfall_verified_contacts?: number;
  waterfall_cpa_usd?: number | null;
  mailer_dry_run: boolean;
  funnel_counts: Record<string, number>;
  email_counts: Record<string, number>;
  emails_sent: number;
  delivery_rate: number;
  reply_rate: number;
  survey_responses_count: number;
  survey_response_rate: number;
  circuit_breaker_alerts_count: number;
  paused_error_accounts: Array<{
    id: string;
    label: string;
    email: string;
    consecutive_errors: number;
    bounces_today: number;
    last_error: string | null;
  }>;
}

export interface ICPConfig {
  id: string;
  name: string;
  is_active: boolean;
  product_summary: string;
  target_industries: string;
  disqualify_keywords: string;
  min_score: number;
  faq_knowledge_base: string;
  intent_keywords: string[];
  calcom_booking_url: string | null;
  calcom_min_moq: number | null;
  waterfall_enabled: boolean;
  waterfall_min_icp_score: number;
  target_buyer_titles: string[];
  waterfall_daily_budget_usd: number;
  waterfall_monthly_budget_usd: number;
  waterfall_cache_ttl_days: number;
  seller_company_name: string | null;
  seller_address: string | null;
  seller_bank_details: string | null;
  default_payment_terms_sample: string;
  default_payment_terms_bulk: string;
  deal_won_webhook_url: string | null;
  updated_at: string;
}

export interface RagCitation {
  document_id: string;
  filename: string;
  page_or_sheet: string | null;
  sku_code: string | null;
  excerpt: string;
  is_expired?: boolean;
  effective_until?: string | null;
}

export interface EmailReplyItem {
  id: string;
  lead_id: string;
  email_log_id: string | null;
  sending_account_id: string | null;
  sending_account_email: string | null;
  message_id: string;
  in_reply_to: string | null;
  sender_email: string;
  subject: string;
  body_text: string;
  received_at: string;
  ai_category: "INTERESTED" | "OBJECTION" | "OOO" | "UNSUBSCRIBE";
  ai_confidence: number;
  ai_summary: string | null;
  ooo_return_date: string | null;
  draft_subject: string | null;
  draft_body: string | null;
  draft_status: "NOT_NEEDED" | "PENDING" | "APPROVED_SENT" | "SIMULATED" | "UNKNOWN" | "DISCARDED";
  reviewed_at: string | null;
  rag_citations?: RagCitation[];
  pricing_warning?: string | null;
  mailer_dry_run: boolean;
  lead_summary: {
    company_name: string;
    status: string;
    intent_level: string;
    icp_score: number | null;
    country: string | null;
    city: string | null;
    timezone: string | null;
    website_url: string | null;
    snooze_until: string | null;
    ooo_reschedule_count: number;
    company_type: string | null;
  } | null;
}

export interface WAInstance {
  id: string;
  instance_name: string;
  phone_number: string | null;
  api_base_url: string;
  status: "CONNECTED" | "DISCONNECTED" | "PAUSED_ERROR" | "QR_PENDING";
  daily_limit: number;
  sent_today: number;
  consecutive_errors: number;
  last_error: string | null;
  last_sent_at: string | null;
  last_health_check_at: string | null;
  created_at: string;
}

export interface WASettings {
  wa_fallback_enabled: boolean;
  wa_followup_enabled: boolean;
  wa_followup_delay_days: number;
  wa_fallback_template: string;
  wa_followup_template: string;
  wa_dry_run: boolean;
  mock_wa: boolean;
}

export interface WAMessageItem {
  id: string;
  lead_id: string;
  wa_instance_id: string | null;
  instance_name: string | null;
  direction: "OUTBOUND" | "INBOUND";
  trigger_type: "EMAIL_FALLBACK" | "EMAIL_FOLLOWUP" | "MANUAL" | "INBOUND_REPLY";
  remote_jid: string;
  body_text: string;
  status: "PENDING" | "SENT" | "FAILED" | "CANCELLED" | "RECEIVED";
  scheduled_at: string;
  sent_at: string | null;
  external_message_id: string | null;
  ai_category: "INTERESTED" | "OBJECTION" | "OOO" | "UNSUBSCRIBE" | null;
  ai_confidence: number | null;
  ai_summary: string | null;
  draft_body: string | null;
  draft_status: "NOT_NEEDED" | "PENDING" | "APPROVED_SENT" | "SIMULATED" | "UNKNOWN" | "DISCARDED";
  reviewed_at: string | null;
  rag_citations?: RagCitation[];
  pricing_warning?: string | null;
  error_message: string | null;
  created_at: string;
  wa_dry_run: boolean;
  lead_summary: {
    company_name: string;
    status: string;
    wa_status: string;
    intent_level: string;
    phone_e164: string | null;
    primary_email: string | null;
    country: string | null;
    city: string | null;
  } | null;
}

export interface SendingAccount {
  id: string;
  label: string;
  from_name: string;
  email: string;
  smtp_host: string;
  smtp_port: number;
  imap_host: string;
  imap_port: number;
  daily_limit: number;
  sent_today: number;
  consecutive_errors: number;
  bounces_today: number;
  health_status: "HEALTHY" | "WARMING" | "COOLDOWN" | "ERROR" | "PAUSED" | "PAUSED_ERROR";
  last_error: string | null;
  is_active: boolean;
  last_sent_at: string | null;
  last_imap_sync_at: string | null;
}

export interface SuppressionEntry {
  id: string;
  email: string | null;
  domain: string | null;
  phone_e164: string | null;
  reason: "UNSUBSCRIBED" | "HARD_BOUNCE" | "MANUAL_DNC";
  notes: string | null;
  created_at: string;
}

export interface SequenceStep {
  step_number: number;
  delay_days: number;
  subject_template: string;
  body_template: string;
}

export interface EmailSequence {
  id: string;
  name: string;
  description: string | null;
  status: "DRAFT" | "ACTIVE" | "PAUSED" | "ARCHIVED";
  steps: SequenceStep[];
  min_delay_seconds: number;
  max_delay_seconds: number;
  survey_base_url: string | null;
  created_at: string;
  updated_at: string;
}

export interface InboxItem {
  lead_id: string;
  company_name: string;
  category: string | null;
  country: string | null;
  city: string | null;
  primary_email: string | null;
  phone: string | null;
  website_url: string | null;
  status: string;
  intent_level: string;
  company_type: string | null;
  main_products: string[];
  surveys: Array<{
    id: string;
    typebot_result_id: string | null;
    purchase_volume: string | null;
    pain_points: string | null;
    budget_range: string | null;
    raw_answers: Record<string, unknown>;
    submitted_at: string | null;
  }>;
  replies: Array<{
    id: string;
    subject: string;
    recipient_email: string;
    reply_snippet: string | null;
    replied_at: string | null;
  }>;
  updated_at: string;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const hasJsonBody = init?.body !== undefined && !(init.body instanceof FormData);
  const res = await fetch(`${API_BASE_URL}${path}`, {
    ...init,
    cache: "no-store",
    headers: {
      ...(hasJsonBody ? { "Content-Type": "application/json" } : {}),
      ...(init?.headers || {}),
    },
  });
  if (res.status === 401 && typeof window !== "undefined") window.dispatchEvent(new Event("crm:expired"));
  if (!res.ok) {
    const text = await res.text();
    throw new Error(text || `HTTP ${res.status}`);
  }
  if (res.status === 204) {
    return undefined as T;
  }
  return res.json() as Promise<T>;
}

export const api = {
  getDashboardStats: () => request<DashboardStats>("/api/dashboard/stats"),

  // P0 Settings & Connectivity
  getSettings: () => request<SystemSettings>("/api/settings"),

  updateSettings: (payload: {
    runtime_mode?: RuntimeModeValue;
    onboarding_completed?: boolean;
    llm_provider?: "deepseek" | "gemini" | "openai_compatible";
    llm_base_url?: string;
    llm_model?: string;
    llm_api_key?: string;
    clear_llm_api_key?: boolean;
    discovery_provider?: "gosom" | "serper_places" | "google_places";
    discovery_api_key?: string;
    clear_discovery_api_key?: boolean;
    web_search_api_key?: string;
    clear_web_search_api_key?: boolean;
    default_product_desc?: string;
    default_country_market?: string;
    default_target_industry?: string;
    company_intro?: string;
    typebot_survey_url?: string;
    webhook_secret?: string;
    clear_webhook_secret?: boolean;
  }) =>
    request<SystemSettings>("/api/settings", {
      method: "PUT",
      body: JSON.stringify(payload),
    }),

  testConnection: (
    target: "llm" | "discovery" | "web_search" | "email_verifier" | "sending_accounts" | "all" = "all"
  ) =>
    request<ConnectionTestResponse>("/api/settings/test-connection", {
      method: "POST",
      body: JSON.stringify({ target }),
    }),

  checkDnsHealth: (domain: string) =>
    request<DnsHealthResponse>("/api/settings/dns-health", {
      method: "POST",
      body: JSON.stringify({ domain }),
    }),

  testSendingAccountConnection: (accountId: string) =>
    request<SendingAccountTestResponse>(`/api/sending-accounts/${accountId}/test-connection`, {
      method: "POST",
    }),

  clearDemoData: () =>
    request<{ deleted_demo_leads: number; deleted_demo_tasks: number; message: string }>(
      "/api/dev/demo-data",
      { method: "DELETE" }
    ),

  // P0 Acquisition Tasks
  createTask: (payload: {
    country_market: string;
    target_industry: string;
    my_product: string;
    target_count: number;
    sources?: string[];
    auto_research?: boolean;
    auto_generate_plans?: boolean;
    sync?: boolean;
  }) =>
    request<AcquisitionTask>("/api/tasks", {
      method: "POST",
      headers: { "Idempotency-Key": crypto.randomUUID() },
      body: JSON.stringify(payload),
    }),

  getTasks: (params?: { is_demo?: boolean; include_demo?: boolean; limit?: number }) => {
    const sp = new URLSearchParams();
    if (params?.is_demo !== undefined) sp.set("is_demo", String(params.is_demo));
    if (params?.include_demo !== undefined) sp.set("include_demo", String(params.include_demo));
    if (params?.limit) sp.set("limit", String(params.limit));
    const qs = sp.toString();
    return request<AcquisitionTask[]>(`/api/tasks${qs ? `?${qs}` : ""}`);
  },

  getTaskDetail: (taskId: string) => request<AcquisitionTaskDetail>(`/api/tasks/${taskId}`),

  getTaskEventsUrl: (taskId: string) => `${API_BASE_URL}/api/tasks/${taskId}/events`,

  cancelTask: (taskId: string) =>
    request<AcquisitionTask>(`/api/tasks/${taskId}/cancel`, { method: "POST" }),

  retryFailedTask: (taskId: string, sync = false) =>
    request<AcquisitionTask>(`/api/tasks/${taskId}/retry-failed${sync ? "?sync=true" : ""}`, {
      method: "POST",
    }),

  researchTask: (taskId: string, onlyUnresearched = false) =>
    request<AcquisitionTask>(
      `/api/tasks/${taskId}/research?only_unresearched=${onlyUnresearched ? "true" : "false"}`,
      { method: "POST" }
    ),

  generateTaskPlans: (taskId: string, minScore = 0) =>
    request<AcquisitionTask>(`/api/tasks/${taskId}/generate-plans?min_score=${minScore}`, {
      method: "POST",
    }),

  // P0 Leads & Research & Outreach Plans
  getLeads: (params?: {
    status?: string;
    email_status?: string;
    q?: string;
    is_demo?: boolean;
    include_demo?: boolean;
    task_id?: string;
    min_score?: number;
    customer_type?: string;
    limit?: number;
  }) => {
    const sp = new URLSearchParams();
    if (params?.status) sp.set("status", params.status);
    if (params?.email_status) sp.set("email_status", params.email_status);
    if (params?.q) sp.set("q", params.q);
    if (params?.is_demo !== undefined) sp.set("is_demo", String(params.is_demo));
    if (params?.include_demo !== undefined) sp.set("include_demo", String(params.include_demo));
    if (params?.task_id) sp.set("task_id", params.task_id);
    if (params?.min_score !== undefined) sp.set("min_score", String(params.min_score));
    if (params?.customer_type) sp.set("customer_type", params.customer_type);
    if (params?.limit) sp.set("limit", String(params.limit));
    const qs = sp.toString();
    return request<Lead[]>(`/api/leads${qs ? `?${qs}` : ""}`);
  },

  getLead: (leadId: string) => request<Lead>(`/api/leads/${leadId}`),

  researchLead: (leadId: string, payload?: { my_product?: string; target_industry?: string }) =>
    request<Lead>(`/api/leads/${leadId}/research`, {
      method: "POST",
      body: JSON.stringify(payload || {}),
    }),

  batchResearchLeads: (leadIds: string[], myProduct?: string) =>
    request<{ requested: number; researched: number; errors: Array<{ lead_id: string; error: string }> }>(
      "/api/leads/batch-research",
      {
        method: "POST",
        body: JSON.stringify({ lead_ids: leadIds, my_product: myProduct }),
      }
    ),

  getOutreachPlan: (leadId: string) => request<OutreachPlan | null>(`/api/leads/${leadId}/outreach-plan`),

  generateOutreachPlan: (leadId: string, myProduct?: string) =>
    request<OutreachPlan>(`/api/leads/${leadId}/outreach-plan`, {
      method: "POST",
      body: JSON.stringify({ my_product: myProduct }),
    }),

  updateOutreachPlan: (
    leadId: string,
    payload: {
      email_subject?: string;
      email_body?: string;
      recommended_products_json?: RecommendedProductItem[];
      followup_steps_json?: FollowupStepItem[];
      key_talking_points_json?: string[];
      status?: "DRAFT" | "REVIEWED" | "QUEUED_OR_SENT";
    }
  ) =>
    request<OutreachPlan>(`/api/leads/${leadId}/outreach-plan`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),

  pushOutreachPlanToQueue: (leadId: string) =>
    request<{
      queued: boolean;
      requires_sending_account: boolean;
      email_log_id?: string;
      recipient_email?: string;
      plan_status: string;
      message: string;
    }>(`/api/leads/${leadId}/outreach-plan/push-to-queue`, { method: "POST" }),

  batchGenerateOutreachPlans: (leadIds: string[], myProduct?: string) =>
    request<{ requested: number; generated: number; errors: Array<{ lead_id: string; error: string }> }>(
      "/api/leads/batch-outreach-plans",
      {
        method: "POST",
        body: JSON.stringify({ lead_ids: leadIds, my_product: myProduct }),
      }
    ),

  getLeadHistory: (leadId: string) => request<LeadHistoryResponse>(`/api/leads/${leadId}/history`),

  // P0-3 AI Marketing Center (/outreach)
  getOutreachPlans: (params?: { status?: string; include_demo?: boolean; limit?: number }) => {
    const sp = new URLSearchParams();
    if (params?.status) sp.set("status", params.status);
    if (params?.include_demo !== undefined) sp.set("include_demo", String(params.include_demo));
    if (params?.limit) sp.set("limit", String(params.limit));
    const qs = sp.toString();
    return request<OutreachPlansResponse>(`/api/outreach/plans${qs ? `?${qs}` : ""}`);
  },

  approveAndQueuePlan: (
    planId: string,
    payload: {
      email_subject?: string;
      email_body?: string;
      include_survey_link?: boolean;
      include_followups?: boolean;
      strict_live_only?: boolean;
    }
  ) =>
    request<{
      queued: boolean;
      blocked: boolean;
      block_code: string | null;
      is_demo_dry_run?: boolean;
      recipient_email?: string;
      queued_count?: number;
      queued_email_ids: string[];
      plan_status: string;
      message: string;
    }>(`/api/outreach/plans/${planId}/approve-queue`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  markPlanManualSent: (
    planId: string,
    payload?: { email_subject?: string; email_body?: string; include_survey_link?: boolean }
  ) =>
    request<{ id: string; lead_id: string; status: string; lead_status: string | null; message: string }>(
      `/api/outreach/plans/${planId}/mark-manual-sent`,
      { method: "POST", body: JSON.stringify(payload || {}) }
    ),

  skipOutreachPlan: (planId: string) =>
    request<{ id: string; lead_id: string; status: string; message: string }>(
      `/api/outreach/plans/${planId}/skip`,
      { method: "POST" }
    ),

  revokeEmail: (id: string) =>
    request<{status: string}>(`/api/outreach/email-logs/${id}/revoke`,{method:"POST"}),

  getOutreachOverview: (limit = 80) =>
    request<OutreachOverviewResponse>(`/api/outreach/overview?limit=${limit}`),

  toggleOutreachPause: (paused?: boolean) =>
    request<{ outreach_paused: boolean; message: string }>("/api/outreach/pause-toggle", {
      method: "POST",
      body: JSON.stringify(paused === undefined ? {} : { paused }),
    }),

  importGosomCsv: (file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return request<{ total_rows: number; imported: number; skipped_duplicates: number; lead_ids: string[] }>(
      "/api/leads/import-gosom",
      { method: "POST", body: fd }
    );
  },

  triggerEnrich: (leadIds: string[], sync = false) =>
    request<{ mode: string; queued?: number; count?: number }>("/api/leads/enrich", {
      method: "POST",
      body: JSON.stringify({ lead_ids: leadIds, sync }),
    }),

  updateIcebreaker: (leadId: string, icebreaker: string) =>
    request<{ lead_id: string; icebreaker: string; icebreaker_edited: boolean }>(
      `/api/leads/${leadId}/icebreaker`,
      { method: "PATCH", body: JSON.stringify({ icebreaker }) }
    ),

  overrideLeadIcp: (leadId: string) =>
    request<Lead>(`/api/leads/${leadId}/override-icp`, { method: "POST" }),

  getIcpConfig: () => request<ICPConfig>("/api/config/icp"),

  updateIcpConfig: (payload: Partial<ICPConfig>) =>
    request<ICPConfig>("/api/config/icp", {
      method: "PUT",
      body: JSON.stringify(payload),
    }),

  getReplies: (params?: { ai_category?: string; draft_status?: string }) => {
    const sp = new URLSearchParams();
    if (params?.ai_category) sp.set("ai_category", params.ai_category);
    if (params?.draft_status) sp.set("draft_status", params.draft_status);
    const qs = sp.toString();
    return request<EmailReplyItem[]>(`/api/replies${qs ? `?${qs}` : ""}`);
  },

  updateReplyDraft: (
    replyId: string,
    payload: { draft_subject?: string; draft_body?: string; discard?: boolean }
  ) =>
    request<{ id: string; draft_subject: string | null; draft_body: string | null; draft_status: string }>(
      `/api/replies/${replyId}/draft`,
      { method: "PATCH", body: JSON.stringify(payload) }
    ),

  approveSendReplyDraft: (replyId: string) =>
    request<{
      reply_id: string;
      draft_status: string;
      email_log_id: string;
      sending_account_email: string;
      message_id: string;
      dry_run: boolean;
    }>(`/api/replies/${replyId}/approve-send`, { method: "POST" }),

  // V2.1 WhatsApp endpoints
  getWaInstances: () => request<WAInstance[]>("/api/wa/instances"),

  createWaInstance: (payload: {
    instance_name: string;
    phone_number?: string;
    api_base_url?: string;
    daily_limit?: number;
  }) =>
    request<WAInstance>("/api/wa/instances", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  resetWaInstanceBreaker: (id: string) =>
    request<WAInstance>(`/api/wa/instances/${id}/reset-breaker`, { method: "POST" }),

  deleteWaInstance: (id: string) =>
    request<void>(`/api/wa/instances/${id}`, { method: "DELETE" }),

  getWaSettings: () => request<WASettings>("/api/wa/settings"),

  updateWaSettings: (payload: Partial<WASettings>) =>
    request<WASettings>("/api/wa/settings", {
      method: "PUT",
      body: JSON.stringify(payload),
    }),

  checkLeadWa: (leadId: string) =>
    request<{
      lead_id: string;
      phone_e164: string | null;
      wa_status: string;
      exists: boolean;
      wa_me_link: string | null;
    }>(`/api/wa/check-lead/${leadId}`, { method: "POST" }),

  queueManualWa: (leadId: string, bodyText?: string, enqueue = false) =>
    request<{
      lead_id: string;
      phone_e164: string;
      body_text: string;
      wa_me_link: string;
      wa_message_id: string | null;
    }>("/api/wa/queue-manual", {
      method: "POST",
      body: JSON.stringify({ lead_id: leadId, body_text: bodyText, enqueue }),
    }),

  orchestrateWa: () =>
    request<{ fallback_queued: number; followup_queued: number }>("/api/wa/orchestrate", {
      method: "POST",
    }),

  dispatchWaNow: () =>
    request<{ processed: number; outcomes: Array<{ message_id: string; status: string; detail: string }> }>(
      "/api/wa/dispatch-now?dry_run=true&ignore_timezone_window=true",
      { method: "POST" }
    ),

  getWaMessages: (params?: { direction?: string; ai_category?: string; draft_status?: string }) => {
    const sp = new URLSearchParams();
    if (params?.direction) sp.set("direction", params.direction);
    if (params?.ai_category) sp.set("ai_category", params.ai_category);
    if (params?.draft_status) sp.set("draft_status", params.draft_status);
    const qs = sp.toString();
    return request<WAMessageItem[]>(`/api/wa/messages${qs ? `?${qs}` : ""}`);
  },

  updateWaDraft: (messageId: string, payload: { draft_body?: string; discard?: boolean }) =>
    request<{ id: string; draft_body: string | null; draft_status: string }>(
      `/api/wa/messages/${messageId}/draft`,
      { method: "PATCH", body: JSON.stringify(payload) }
    ),

  approveSendWaDraft: (messageId: string, draftBody?: string) =>
    request<{
      inbound_message_id: string;
      outbound_message_id: string;
      draft_status: string;
      instance_name: string;
      external_message_id: string;
      dry_run: boolean;
    }>(`/api/wa/messages/${messageId}/approve-send`, {
      method: "POST",
      body: JSON.stringify({ draft_body: draftBody }),
    }),

  getSendingAccounts: () => request<SendingAccount[]>("/api/sending-accounts"),

  createSendingAccount: (payload: Record<string, unknown>) =>
    request<SendingAccount>("/api/sending-accounts", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  deleteSendingAccount: (id: string) =>
    request<void>(`/api/sending-accounts/${id}`, { method: "DELETE" }),

  resetCircuitBreaker: (id: string) =>
    request<SendingAccount>(`/api/sending-accounts/${id}/reset-circuit-breaker`, {
      method: "POST",
    }),

  getSequences: () => request<EmailSequence[]>("/api/sequences"),

  createSequence: (payload: {
    name: string;
    description?: string;
    steps: SequenceStep[];
    min_delay_seconds?: number;
    max_delay_seconds?: number;
    survey_base_url?: string;
  }) =>
    request<EmailSequence>("/api/sequences", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  startSequence: (id: string) =>
    request<EmailSequence>(`/api/sequences/${id}/start`, { method: "POST" }),

  pauseSequence: (id: string) =>
    request<EmailSequence>(`/api/sequences/${id}/pause`, { method: "POST" }),

  enrollSequence: (id: string) =>
    request<{ enrolled_leads: number; queued_emails: number; skipped: Array<{ lead_id: string; reason: string }> }>(
      `/api/sequences/${id}/enroll`,
      { method: "POST", body: JSON.stringify({}) }
    ),

  dispatchNow: () =>
    request<{ processed: number; outcomes: Array<{ log_id: string; status: string; detail: string }> }>(
      "/api/mailer/dispatch-now?dry_run=true&ignore_timezone_window=true",
      { method: "POST" }
    ),

  getEmailLogs: (params?: { lead_id?: string; status?: string; limit?: number }) => {
    const sp = new URLSearchParams();
    if (params?.lead_id) sp.set("lead_id", params.lead_id);
    if (params?.status) sp.set("status", params.status);
    if (params?.limit) sp.set("limit", String(params.limit));
    const qs = sp.toString();
    return request<EmailLogItem[]>(`/api/email-logs${qs ? `?${qs}` : ""}`);
  },

  getSuppressionList: () => request<SuppressionEntry[]>("/api/suppression-list"),

  addSuppression: (payload: { email?: string; domain?: string; phone_e164?: string; reason: string; notes?: string }) =>
    request<SuppressionEntry>("/api/suppression-list", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  deleteSuppression: (id: string) =>
    request<void>(`/api/suppression-list/${id}`, { method: "DELETE" }),

  getInbox: () => request<InboxItem[]>("/api/inbox"),

  // V2.2 Intent Signal Radar & Cal.com Meetings
  getIntentSignals: (params?: { status?: string; source_platform?: string; min_score?: number }) => {
    const sp = new URLSearchParams();
    if (params?.status) sp.set("status", params.status);
    if (params?.source_platform) sp.set("source_platform", params.source_platform);
    if (params?.min_score !== undefined) sp.set("min_score", String(params.min_score));
    const qs = sp.toString();
    return request<IntentSignalItem[]>(`/api/intent-signals${qs ? `?${qs}` : ""}`);
  },

  scanIntentSignals: (forceMock?: boolean) =>
    request<{
      received: number;
      inserted: number;
      skipped_duplicates: number;
      signals: IntentSignalItem[];
    }>(`/api/intent-signals/scan${forceMock ? "?force_mock=true" : ""}`, { method: "POST" }),

  promoteIntentSignal: (signalId: string) =>
    request<{
      signal_id: string;
      signal_status: string;
      lead_id: string;
      lead_company_name: string;
      lead_source: string;
      lead_status: string;
      intent_level: string;
    }>(`/api/intent-signals/${signalId}/promote`, { method: "POST" }),

  ignoreIntentSignal: (signalId: string) =>
    request<IntentSignalItem>(`/api/intent-signals/${signalId}/ignore`, { method: "POST" }),

  getMeetings: (status?: string) => {
    const sp = new URLSearchParams();
    if (status) sp.set("status", status);
    const qs = sp.toString();
    return request<MeetingItem[]>(`/api/meetings${qs ? `?${qs}` : ""}`);
  },

  // V3.0 Docling + pgvector Knowledge Base & RAG
  uploadKnowledgeDocument: (formData: FormData) =>
    request<KnowledgeDocumentItem>("/api/knowledge/upload", {
      method: "POST",
      body: formData,
    }),

  getKnowledgeDocuments: (params?: { file_type?: string; is_active?: boolean }) => {
    const sp = new URLSearchParams();
    if (params?.file_type) sp.set("file_type", params.file_type);
    if (params?.is_active !== undefined) sp.set("is_active", String(params.is_active));
    const qs = sp.toString();
    return request<KnowledgeDocumentItem[]>(`/api/knowledge/documents${qs ? `?${qs}` : ""}`);
  },

  getKnowledgeDocumentDetail: (docId: string) =>
    request<KnowledgeDocumentDetail>(`/api/knowledge/documents/${docId}`),

  updateKnowledgeDocument: (
    docId: string,
    payload: {
      title?: string;
      is_active?: boolean;
      effective_until?: string | null;
      clear_effective_until?: boolean;
    }
  ) =>
    request<KnowledgeDocumentItem>(`/api/knowledge/documents/${docId}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),

  deleteKnowledgeDocument: (docId: string) =>
    request<void>(`/api/knowledge/documents/${docId}`, { method: "DELETE" }),

  getKnowledgeSkus: (params?: { sku_code?: string; incoterm?: string; is_active?: boolean }) => {
    const sp = new URLSearchParams();
    if (params?.sku_code) sp.set("sku_code", params.sku_code);
    if (params?.incoterm) sp.set("incoterm", params.incoterm);
    if (params?.is_active !== undefined) sp.set("is_active", String(params.is_active));
    const qs = sp.toString();
    return request<ProductPriceTierItem[]>(`/api/knowledge/skus${qs ? `?${qs}` : ""}`);
  },

  searchKnowledge: (query: string, top_k = 5) =>
    request<KnowledgeSearchResponse>("/api/knowledge/search", {
      method: "POST",
      body: JSON.stringify({ query, top_k }),
    }),

  regenerateReplyDraft: (replyId: string) =>
    request<{
      id: string;
      ai_category: string;
      ai_summary: string;
      draft_subject: string | null;
      draft_body: string | null;
      draft_status: string;
      rag_citations: RagCitation[];
      pricing_warning: string | null;
    }>(`/api/replies/${replyId}/regenerate-draft`, { method: "POST" }),

  // V3.1 BYOK Waterfall Decision-Maker Enrichment & Cost Ledger
  getEnrichmentProviders: () => request<EnrichmentProvider[]>("/api/enrichment/providers"),

  updateEnrichmentProvider: (
    providerKey: string,
    payload: {
      is_enabled?: boolean;
      priority?: number;
      cost_per_lookup_usd?: number;
      billing_mode?: string;
      timeout_sec?: number;
    }
  ) =>
    request<EnrichmentProvider>(`/api/enrichment/providers/${providerKey}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),

  getEnrichmentCosts: (days = 30) =>
    request<EnrichmentCostStats>(`/api/enrichment/costs?days=${days}`),

  enrichLeadDecisionMaker: (leadId: string, overrideIcpThreshold = true) =>
    request<WaterfallRunResult>(`/api/leads/${leadId}/enrich-decision-maker`, {
      method: "POST",
      body: JSON.stringify({ override_icp_threshold: overrideIcpThreshold }),
    }),

  batchEnrichDecisionMaker: (leadIds: string[], respectAutoGate = false) =>
    request<{
      processed: number;
      matched: number;
      total_billed_cost_usd: number;
      results: WaterfallRunResult[];
    }>("/api/leads/batch-enrich-decision-maker", {
      method: "POST",
      body: JSON.stringify({ lead_ids: leadIds, respect_auto_gate: respectAutoGate }),
    }),

  getLeadContacts: (leadId: string) =>
    request<{
      lead_id: string;
      contacts: LeadContact[];
      lookup_logs: EnrichmentLookupLogItem[];
    }>(`/api/leads/${leadId}/contacts`),

  // V3.2 DocuSeal Sample Agreement / PI E-Sign & Deal Closing
  createEsignDocument: (payload: {
    lead_id: string;
    reply_id?: string | null;
    doc_type: "SAMPLE_AGREEMENT" | "FORMAL_PI";
    buyer_company?: string;
    buyer_name?: string;
    buyer_email?: string;
    currency?: string;
    incoterm: "EXW" | "FOB" | "CIF" | "DDP";
    payment_terms?: string;
    line_items: Array<{
      sku_code: string;
      product_name: string;
      qty: number;
      unit_price: string | number;
      lead_time_days?: string | null;
    }>;
    shipping_fee?: string | number;
    discount_amount?: string | number;
    valid_until?: string;
    notes?: string;
  }) =>
    request<ESignDocumentItem>("/api/esign/documents", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  getEsignDocuments: (params?: { lead_id?: string; doc_type?: string; status?: string }) => {
    const sp = new URLSearchParams();
    if (params?.lead_id) sp.set("lead_id", params.lead_id);
    if (params?.doc_type) sp.set("doc_type", params.doc_type);
    if (params?.status) sp.set("status", params.status);
    const qs = sp.toString();
    return request<ESignDocumentItem[]>(`/api/esign/documents${qs ? `?${qs}` : ""}`);
  },

  getEsignDocument: (docId: string) => request<ESignDocumentItem>(`/api/esign/documents/${docId}`),

  voidEsignDocument: (docId: string) =>
    request<ESignDocumentItem>(`/api/esign/documents/${docId}/void`, { method: "POST" }),

  attachSigningLinkToReply: (replyId: string, documentId: string) =>
    request<{
      reply_id: string;
      document_id: string;
      document_number: string;
      draft_subject: string | null;
      draft_body: string | null;
      draft_status: string;
    }>(`/api/replies/${replyId}/attach-signing-link`, {
      method: "POST",
      body: JSON.stringify({ document_id: documentId }),
    }),

  simulateDocuSealWebhook: (payload: {
    document_id: string;
    event_type: "form.viewed" | "form.completed" | "form.declined" | "submission.expired";
    decline_reason?: string;
  }) =>
    request<{
      status: string;
      event_key: string;
      event_type: string;
      document_id?: string;
      document_number?: string;
      document_status?: string;
      lead_status?: string;
      lead_deal_value_usd?: number | null;
      cancelled_outreach?: { cancelled_emails: number; cancelled_wa: number };
    }>("/api/dev/simulate-docuseal-webhook", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
};

export interface ESignLineItem {
  sku_code: string;
  product_name: string;
  qty: number;
  unit_price: string;
  line_total: string;
  lead_time_days: string | null;
}

export interface ESignDocumentItem {
  id: string;
  lead_id: string;
  reply_id: string | null;
  document_number: string;
  doc_type: "SAMPLE_AGREEMENT" | "FORMAL_PI";
  provider: "docuseal" | "documenso" | "mock";
  external_submission_id: string;
  signing_url: string;
  signed_pdf_url: string | null;
  audit_log_url: string | null;
  buyer_company: string;
  buyer_name: string;
  buyer_email: string;
  currency: string;
  incoterm: "EXW" | "FOB" | "CIF" | "DDP";
  payment_terms: string;
  line_items: ESignLineItem[];
  subtotal_amount: number;
  shipping_fee: number;
  discount_amount: number;
  total_amount: number;
  valid_until: string;
  notes: string | null;
  rendered_html?: string | null;
  pricing_warnings?: string[];
  status: "SENT" | "VIEWED" | "COMPLETED" | "DECLINED" | "VOIDED" | "EXPIRED";
  sent_at: string;
  viewed_at: string | null;
  completed_at: string | null;
  declined_at: string | null;
  decline_reason: string | null;
  created_at: string;
  updated_at: string;
  mock_esign: boolean;
}

export interface EnrichmentProvider {
  id: string;
  provider_key: string;
  display_name: string;
  is_enabled: boolean;
  priority: number;
  cost_per_lookup_usd: number;
  billing_mode: "FREE" | "PER_REQUEST" | "PER_VERIFIED_HIT";
  api_key_env_var: string | null;
  has_api_key: boolean;
  mock_mode: boolean;
  base_url: string | null;
  timeout_sec: number;
  updated_at: string;
}

export interface WaterfallStepTrace {
  provider_key: string;
  display_name: string;
  billing_mode: string;
  cache_hit: boolean;
  outcome:
    | "HIT_VERIFIED"
    | "HIT_REJECTED_BY_VERIFIER"
    | "MISS"
    | "NO_API_KEY"
    | "BUDGET_BLOCKED"
    | "ERROR";
  billed_cost_usd: number;
  returned_email: string | null;
  returned_contact_name: string | null;
  returned_title: string | null;
  detail: string | null;
  raw_summary: Record<string, unknown>;
}

export interface WaterfallRunResult {
  lead_id: string;
  normalized_domain: string | null;
  triggered: boolean;
  skip_reason: string | null;
  matched: boolean;
  winning_provider: string | null;
  matched_contact: LeadContact | null;
  total_billed_cost_usd: number;
  steps: WaterfallStepTrace[];
}

export interface EnrichmentLookupLogItem {
  id: string;
  normalized_domain: string;
  provider_key: string;
  role_group: string;
  cache_key: string;
  cache_hit: boolean;
  outcome:
    | "HIT_VERIFIED"
    | "HIT_REJECTED_BY_VERIFIER"
    | "MISS"
    | "NO_API_KEY"
    | "BUDGET_BLOCKED"
    | "ERROR";
  billed_cost_usd: number;
  returned_email: string | null;
  returned_contact_name: string | null;
  returned_title: string | null;
  raw_summary_json: Record<string, unknown> | null;
  expires_at: string | null;
  created_at: string | null;
}

export interface ProviderCostRow {
  provider_key: string;
  display_name: string;
  billing_mode: string;
  cost_per_lookup_usd: number;
  total_lookups: number;
  paid_lookups: number;
  cache_hits_saved: number;
  verified_hits: number;
  rejected_by_verifier: number;
  budget_blocked: number;
  verified_hit_rate: number;
  total_spend_usd: number;
  cache_savings_usd: number;
  cost_per_verified_contact_usd: number | null;
}

export interface EnrichmentCostStats {
  window_days: number;
  today_spend_usd: number;
  month_spend_usd: number;
  period_spend_usd: number;
  daily_budget_usd: number;
  monthly_budget_usd: number;
  daily_remaining_usd: number;
  monthly_remaining_usd: number;
  total_verified_hits: number;
  total_cache_hits_saved: number;
  total_cache_savings_usd: number;
  overall_cost_per_verified_contact_usd: number | null;
  providers: ProviderCostRow[];
}

export interface KnowledgeDocumentItem {
  id: string;
  title: string;
  filename: string;
  file_type: "PDF_CATALOG" | "EXCEL_PRICING" | "CERTIFICATION" | "OTHER";
  sha256_hash: string;
  parser_engine: "docling" | "lightweight";
  status: "PENDING" | "PROCESSING" | "READY" | "FAILED";
  chunk_count: number;
  sku_count: number;
  currency: string;
  incoterm_default: "EXW" | "FOB" | "CIF" | "DDP";
  effective_from: string | null;
  effective_until: string | null;
  is_expired: boolean;
  is_active: boolean;
  error_message: string | null;
  created_at: string;
  updated_at: string;
}

export interface ProductPriceTierItem {
  id: string;
  document_id: string;
  document_title: string | null;
  filename: string | null;
  sku_code: string;
  product_name: string;
  category: string | null;
  moq: number;
  max_qty: number | null;
  unit_price: number;
  currency: string;
  incoterm: "EXW" | "FOB" | "CIF" | "DDP";
  lead_time_days: string | null;
  packaging_info: string | null;
  certifications: string[];
  is_active: boolean;
  effective_until: string | null;
  is_expired: boolean;
}

export interface KnowledgeChunkPreview {
  id: string;
  chunk_index: number;
  section_title: string | null;
  page_or_sheet: string | null;
  chunk_type: "TEXT" | "TABLE" | "SKU_ROW";
  content_markdown: string;
  metadata_json: Record<string, unknown>;
}

export interface KnowledgeDocumentDetail extends KnowledgeDocumentItem {
  price_tiers: ProductPriceTierItem[];
  chunks: KnowledgeChunkPreview[];
}

export interface KnowledgeSearchResponse {
  query: string;
  intent: {
    sku_codes: string[];
    requested_qty: number | null;
    requested_incoterms: string[];
    ddp_destination: string | null;
  };
  valid_price_tiers: Array<{
    tier_id: string;
    document_id: string;
    filename: string;
    document_title: string;
    sku_code: string;
    product_name: string;
    moq: number;
    max_qty: number | null;
    unit_price: number;
    currency: string;
    incoterm: string;
    lead_time_days: string | null;
    packaging_info: string | null;
    certifications: string[];
    effective_until: string | null;
    is_expired: boolean;
    exact_qty_match: boolean;
  }>;
  expired_price_tiers: Array<{
    tier_id: string;
    document_id: string;
    filename: string;
    sku_code: string;
    product_name: string;
    unit_price: number;
    currency: string;
    incoterm: string;
    effective_until: string | null;
    is_expired: boolean;
  }>;
  chunks: Array<{
    chunk_id: string;
    document_id: string;
    filename: string;
    document_title: string;
    section_title: string | null;
    page_or_sheet: string | null;
    chunk_type: string;
    content_markdown: string;
    rrf_score: number;
    vector_score: number | null;
    fts_score: number | null;
    effective_until: string | null;
    is_expired: boolean;
  }>;
  rag_citations: RagCitation[];
  pricing_warning: string | null;
  missing_placeholders: string[];
}
