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
    | "DISQUALIFIED";
  intent_level: "UNKNOWN" | "LOW" | "MEDIUM" | "HIGH_INTENT";
  icp_score: number | null;
  icp_override: boolean;
  snooze_until: string | null;
  ooo_reschedule_count: number;
  primary_email: string | null;
  notes: string | null;
  created_at: string;
  updated_at: string;
  ai_enrichment: AIEnrichment | null;
  email_verifications: EmailVerification[];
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
  draft_status: "NOT_NEEDED" | "PENDING" | "APPROVED_SENT" | "DISCARDED";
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
  draft_status: "NOT_NEEDED" | "PENDING" | "APPROVED_SENT" | "DISCARDED";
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

  getLeads: (params?: { status?: string; email_status?: string; q?: string }) => {
    const sp = new URLSearchParams();
    if (params?.status) sp.set("status", params.status);
    if (params?.email_status) sp.set("email_status", params.email_status);
    if (params?.q) sp.set("q", params.q);
    const qs = sp.toString();
    return request<Lead[]>(`/api/leads${qs ? `?${qs}` : ""}`);
  },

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
};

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
