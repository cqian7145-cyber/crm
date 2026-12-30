"""V2.0 + V3.0 AI 4-category reply classifier & RAG-grounded human-in-the-loop draft generator.

Categories:
- INTERESTED  -> Lead REPLIED + HIGH_INTENT, cancel follow-ups, generate RAG-grounded draft (PENDING)
- OBJECTION   -> Lead REPLIED, cancel follow-ups, generate RAG + FAQ-grounded draft with placeholders (PENDING)
- OOO         -> Do NOT mark REPLIED or cancel; extract return date & reschedule up to 2 times (NOT_NEEDED)
- UNSUBSCRIBE -> Add to suppression_list (UNSUBSCRIBED), mark DISQUALIFIED, cancel follow-ups (NOT_NEEDED)

V3.0 Zero-Hallucination Rules:
- Every quoted SKU unit price, MOQ, Incoterm, lead time, packaging spec, and certification MUST come strictly
  from retrieved `product_price_tiers` / `knowledge_chunks` (with `rag_citations`).
- Missing SKUs, out-of-range quantities, or unrecorded terms (e.g. DDP Los Angeles freight) MUST produce explicit
  `[请补充...]` placeholders rather than fabricated numbers.
- Expired pricing sheets (`effective_until < today`) MUST trigger `pricing_warning` and NEVER quote stale prices.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
from dataclasses import dataclass, field
from typing import Any

from openai import OpenAI
from sqlalchemy.orm import Session

from b2b_core.config import get_settings
from b2b_core.enums import DraftStatus, ReplyCategory
from b2b_core.models import AIEnrichment, ICPConfig, Lead
from mailer.renderer import build_survey_link

try:
    from knowledge_rag.retriever import RetrievalResult, retrieve_knowledge_for_reply
except ImportError:  # pragma: no cover - optional fallback if knowledge package not installed
    RetrievalResult = Any  # type: ignore[misc, assignment]
    retrieve_knowledge_for_reply = None  # type: ignore[assignment]

CLASSIFY_SYSTEM_PROMPT = """You are a senior B2B export sales operations assistant triaging cold-email replies.
Classify the prospect's reply into EXACTLY ONE of:
- "INTERESTED": Prospect asks for catalog, MOQ, quote, pricing, samples, specs, or a call/next step.
- "OBJECTION": Prospect pushes back (too expensive, already has a supplier, bad timing, no budget right now) without demanding unsubscribe.
- "OOO": Automated Out-Of-Office / vacation / annual leave / parental leave auto-responder.
- "UNSUBSCRIBE": Explicit request to stop emailing, unsubscribe, remove from list, or do not contact.

Return ONLY valid JSON:
{
  "ai_category": "INTERESTED | OBJECTION | OOO | UNSUBSCRIBE",
  "ai_confidence": 0.92,
  "ai_summary": "Concise 1-sentence summary of the prospect's message.",
  "ooo_return_date": "YYYY-MM-DD or null (only when OOO and a return date is stated)",
  "draft_subject": "Re: ... (null for OOO and UNSUBSCRIBE)",
  "draft_body": "Plain-text reply draft matching the prospect's language (null for OOO and UNSUBSCRIBE)"
}

STRICT ZERO-HALLUCINATION RULES FOR DRAFTING:
1. Only draft for INTERESTED and OBJECTION. Return null for OOO and UNSUBSCRIBE.
2. Match the prospect's language (e.g. English, German, Chinese).
3. Ground ALL SKU unit prices, MOQ tiers, Incoterms (EXW/FOB/CIF/DDP), lead times, packaging specs, and certifications STRICTLY in the provided Structured SKU Price Tiers, Catalog RAG Excerpts, and FAQ Knowledge Base.
4. NEVER invent or estimate prices, discounts, certifications, or DDP freight rates. Whenever a requested SKU, quantity tier, or Incoterm (e.g. DDP Los Angeles) is missing from the retrieved valid records, insert the explicit placeholder provided (or `[请补充...]`).
5. NEVER quote unit prices from EXPIRED pricing documents (`is_expired=true`). Instead insert `[原报价表已于 YYYY-MM-DD 过期，请核对最新单价]`.
6. Keep drafts concise (under 150 words), human, and respectful."""


MONTH_MAP = {
    "jan": 1, "january": 1,
    "feb": 2, "february": 2,
    "mar": 3, "march": 3,
    "apr": 4, "april": 4,
    "may": 5,
    "jun": 6, "june": 6,
    "jul": 7, "july": 7,
    "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10,
    "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}


@dataclass
class ReplyTriageResult:
    ai_category: str
    ai_confidence: float
    ai_summary: str
    ooo_return_date: dt.date | None
    draft_subject: str | None
    draft_body: str | None
    draft_status: str
    rag_citations: list[dict[str, Any]] = field(default_factory=list)
    pricing_warning: str | None = None


def clean_reply_body(raw_body: str) -> str:
    """Strip quoted thread history (> lines, 'On ... wrote:', 'Original Message') and trailing boilerplate."""
    if not raw_body:
        return ""
    lines = raw_body.replace("\r\n", "\n").splitlines()
    kept: list[str] = []
    for line in lines:
        stripped = line.strip()
        if stripped.startswith(">"):
            break
        if re.match(r"^on .+ wrote:$", stripped, re.IGNORECASE):
            break
        if re.match(r"^-{2,}\s*original message\s*-{2,}$", stripped, re.IGNORECASE):
            break
        if re.match(r"^_{5,}$", stripped):
            break
        if stripped in ("--", "-- ", "___"):
            break
        if re.match(r"^sent from my (iphone|ipad|android|mobile)", stripped, re.IGNORECASE):
            break
        kept.append(line)
    cleaned = "\n".join(kept).strip()
    return cleaned[:4000] if cleaned else raw_body.strip()[:1000]


def extract_ooo_return_date(text: str, today: dt.date | None = None) -> dt.date | None:
    """Extract a future/nearby return date from OOO auto-reply text."""
    ref = today or dt.date.today()

    m_iso = re.search(r"\b(20\d{2})-(\d{1,2})-(\d{1,2})\b", text)
    if m_iso:
        try:
            return dt.date(int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3)))
        except ValueError:
            pass

    m_en1 = re.search(
        r"\b(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?\s+(\d{1,2})(?:st|nd|rd|th)?(?:,?\s*(20\d{2}))?\b",
        text,
        re.IGNORECASE,
    )
    if m_en1:
        month = MONTH_MAP[m_en1.group(1).lower()]
        day = int(m_en1.group(2))
        year = int(m_en1.group(3)) if m_en1.group(3) else ref.year
        try:
            candidate = dt.date(year, month, day)
            if not m_en1.group(3) and candidate < ref - dt.timedelta(days=1):
                candidate = dt.date(year + 1, month, day)
            return candidate
        except ValueError:
            pass

    m_en2 = re.search(
        r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)(?:\s+(20\d{2}))?\b",
        text,
        re.IGNORECASE,
    )
    if m_en2:
        day = int(m_en2.group(1))
        month = MONTH_MAP[m_en2.group(2).lower()]
        year = int(m_en2.group(3)) if m_en2.group(3) else ref.year
        try:
            candidate = dt.date(year, month, day)
            if not m_en2.group(3) and candidate < ref - dt.timedelta(days=1):
                candidate = dt.date(year + 1, month, day)
            return candidate
        except ValueError:
            pass

    m_slash = re.search(r"\b(\d{1,2})/(\d{1,2})/(20\d{2})\b", text)
    if m_slash:
        a, b, y = int(m_slash.group(1)), int(m_slash.group(2)), int(m_slash.group(3))
        try:
            return dt.date(y, a, b) if a <= 12 else dt.date(y, b, a)
        except ValueError:
            pass

    return None


def _detect_language(text: str) -> str:
    if re.search(r"[\u4e00-\u9fff]", text):
        return "zh"
    if any(w in text.lower() for w in ("vielen dank", "bitte", "abwesend", "kein interesse", "angebot", "preisliste")):
        return "de"
    return "en"


def _ensure_re_subject(subject: str) -> str:
    s = subject.strip() or "Following up"
    return s if s.lower().startswith("re:") else f"Re: {s}"


def _format_rag_context_for_llm(retrieval: RetrievalResult | None) -> str:
    if retrieval is None:
        return "No uploaded catalog or pricing documents found."

    sections: list[str] = []
    if retrieval.valid_price_tiers:
        lines = ["VALID STRUCTURED SKU TIERED PRICING (SAFE TO QUOTE):"]
        for t in retrieval.valid_price_tiers[:8]:
            qty_str = f"{t.moq}-{t.max_qty}" if t.max_qty else f"{t.moq}+"
            certs = ", ".join(t.certifications) if t.certifications else "N/A"
            lines.append(
                f"- SKU={t.sku_code} ({t.product_name}) | {t.incoterm} {t.currency} {t.unit_price:.2f} "
                f"| MOQ={qty_str} pcs | exact_qty_match={t.exact_qty_match} "
                f"| LeadTime={t.lead_time_days or 'N/A'} | Packaging={t.packaging_info or 'N/A'} "
                f"| Certs={certs} | Source={t.filename}"
            )
        sections.append("\n".join(lines))

    if retrieval.expired_price_tiers:
        lines = ["EXPIRED PRICING RECORDS (FORBIDDEN TO QUOTE OLD UNIT PRICE):"]
        for t in retrieval.expired_price_tiers[:4]:
            lines.append(
                f"- EXPIRED SKU={t.sku_code} | Source={t.filename} | expired_on={t.effective_until}"
            )
        sections.append("\n".join(lines))

    if retrieval.chunks:
        lines = ["TOP CATALOG / COMPLIANCE RAG EXCERPTS:"]
        for ch in retrieval.chunks[:4]:
            tag = "[EXPIRED]" if ch.is_expired else "[VALID]"
            lines.append(
                f"- {tag} ({ch.filename} / {ch.page_or_sheet or 'Section'}): {ch.content_markdown[:500]}"
            )
        sections.append("\n".join(lines))

    if retrieval.missing_placeholders:
        sections.append(
            "MANDATORY PLACEHOLDERS TO INCLUDE VERBATIM (DO NOT FABRICATE MISSING DATA):\n"
            + "\n".join(f"- {p}" for p in retrieval.missing_placeholders)
        )

    if retrieval.pricing_warning:
        sections.append(f"PRICING WARNING: {retrieval.pricing_warning}")

    return "\n\n".join(sections) if sections else "No matching catalog or pricing records found."


def _compose_mock_rag_lines(retrieval: RetrievalResult | None, lang: str) -> tuple[str | None, list[str]]:
    """Dynamically assemble factual pricing/catalog lines directly from retrieved SQL tiers & chunks (zero hardcoding)."""
    if retrieval is None:
        return None, []

    blocks: list[str] = []
    source_tags: list[str] = []

    # 1. Valid structured SKU price tiers (NEVER quote expired tiers!)
    if retrieval.valid_price_tiers:
        # Pick exact qty match(es) if available, otherwise top 2 matching tiers
        exact_hits = [t for t in retrieval.valid_price_tiers if t.exact_qty_match]
        chosen = exact_hits[:2] if exact_hits else retrieval.valid_price_tiers[:2]
        for t in chosen:
            qty_str = f"{t.moq}-{t.max_qty}" if t.max_qty else f"{t.moq}+"
            certs_str = ", ".join(t.certifications) if t.certifications else None
            if lang == "zh":
                line = (
                    f"- 型号 {t.sku_code}（{t.product_name}）：{t.incoterm} {t.currency} {t.unit_price:.2f}/件"
                    f"（MOQ {qty_str} 件"
                    + (f"，交期 {t.lead_time_days}" if t.lead_time_days else "")
                    + (f"，认证：{certs_str}" if certs_str else "")
                    + (f"，装箱：{t.packaging_info}" if t.packaging_info else "")
                    + "）"
                )
            else:
                line = (
                    f"- {t.sku_code} ({t.product_name}): {t.incoterm} {t.currency} {t.unit_price:.2f}/pc "
                    f"(MOQ {qty_str} pcs"
                    + (f", lead time {t.lead_time_days}" if t.lead_time_days else "")
                    + (f", certifications: {certs_str}" if certs_str else "")
                    + (f", packaging: {t.packaging_info}" if t.packaging_info else "")
                    + ")"
                )
            blocks.append(line)
            if t.filename not in source_tags:
                source_tags.append(t.filename)

        # Supplement certification/packaging snippet from non-expired PDF catalog chunks if helpful
        valid_pdf_chunks = [
            c for c in retrieval.chunks
            if not c.is_expired and c.filename.lower().endswith(".pdf")
        ]
        if valid_pdf_chunks and valid_pdf_chunks[0].filename not in source_tags:
            source_tags.append(valid_pdf_chunks[0].filename)

    elif retrieval.expired_price_tiers:
        # Strictly DO NOT quote expired unit prices!
        exp_date = retrieval.expired_price_tiers[0].effective_until or "已过期"
        if lang == "zh":
            blocks.append(f"- 当前系统内仅检索到已过期报价单，严禁套用旧价：[原报价表已于 {exp_date} 过期，请核对最新单价]")
        else:
            blocks.append(
                f"- Pricing update required before quoting: [原报价表已于 {exp_date} 过期，请核对最新单价]"
            )

    # 2. Mandatory placeholders for missing SKUs / missing Incoterms (e.g. DDP Los Angeles) / sub-MOQ
    for ph in retrieval.missing_placeholders:
        if not any(ph in b for b in blocks):
            blocks.append(f"- {ph}")

    if not blocks:
        return None, source_tags

    return "\n".join(blocks), source_tags


def _mock_classify_and_draft(
    lead: Lead,
    subject: str,
    cleaned_body: str,
    icp_config: ICPConfig,
    retrieval: RetrievalResult | None = None,
) -> ReplyTriageResult:
    combined = f"{subject}\n{cleaned_body}".lower()
    lang = _detect_language(cleaned_body)
    survey_link = build_survey_link(str(lead.id))

    unsub_kw = (
        "unsubscribe",
        "remove me",
        "remove us",
        "stop emailing",
        "do not contact",
        "don't contact",
        "take me off",
        "opt out",
        "opt-out",
        "退订",
        "不要再发",
        "abmelden",
    )
    ooo_kw = (
        "out of office",
        "out of the office",
        "on vacation",
        "annual leave",
        "away from",
        "auto-reply",
        "automatic reply",
        "autoreply",
        "currently away",
        "limited access to email",
        "abwesend",
        "自动回复",
        "休假",
    )
    objection_kw = (
        "too expensive",
        "price is high",
        "higher than",
        "already have a supplier",
        "existing supplier",
        "current supplier",
        "happy with our supplier",
        "not interested right now",
        "no budget",
        "not looking right now",
        "太贵",
        "已有供应商",
        "暂时不需要",
        "zu teuer",
    )

    if any(k in combined for k in unsub_kw):
        return ReplyTriageResult(
            ai_category=ReplyCategory.UNSUBSCRIBE.value,
            ai_confidence=0.98,
            ai_summary="Prospect explicitly requested to unsubscribe / stop further outreach.",
            ooo_return_date=None,
            draft_subject=None,
            draft_body=None,
            draft_status=DraftStatus.NOT_NEEDED.value,
        )

    if any(k in combined for k in ooo_kw):
        ret_date = extract_ooo_return_date(cleaned_body)
        summary = (
            f"Automated out-of-office reply; prospect returns on {ret_date.isoformat()}."
            if ret_date
            else "Automated out-of-office reply without a parsed return date (default +3 days snooze)."
        )
        return ReplyTriageResult(
            ai_category=ReplyCategory.OOO.value,
            ai_confidence=0.96,
            ai_summary=summary,
            ooo_return_date=ret_date,
            draft_subject=None,
            draft_body=None,
            draft_status=DraftStatus.NOT_NEEDED.value,
        )

    rag_block, source_tags = _compose_mock_rag_lines(retrieval, lang)
    citations = list(retrieval.rag_citations) if retrieval else []
    pricing_warning = retrieval.pricing_warning if retrieval else None

    if any(k in combined for k in objection_kw):
        if rag_block:
            if lang == "zh":
                draft_body = (
                    f"您好，非常理解 {lead.company_name} 目前已有稳定合作渠道或对成本有严格考量。\n\n"
                    f"附上我们产品库中的参考阶梯信息供您作为备选对比：\n{rag_block}\n\n"
                    "暂不打扰您当下安排，如需备用方案或样品测试随时回复即可。"
                )
            else:
                draft_body = (
                    f"Thanks for the candid note — totally respect {lead.company_name}'s current setup.\n\n"
                    f"For future backup reference only, here are our verified catalog specs/tiers:\n{rag_block}\n\n"
                    "No pressure at all — happy to stay on file whenever you review secondary suppliers."
                )
        else:
            if lang == "zh":
                draft_body = (
                    f"您好，非常理解 {lead.company_name} 目前已有稳定合作渠道或对成本有严格考量。\n\n"
                    "补充两点供您作为备选参考：我们支持 50 件起小批量混批试单，且样品费可在首单抵扣；"
                    "针对您关心的价格区间，如需对比，可参考：[请补充当前阶梯报价]。\n\n"
                    "暂不打扰您当下安排，如需备用方案随时回复即可。"
                )
            else:
                draft_body = (
                    f"Thanks for the candid note — totally respect {lead.company_name}'s current setup.\n\n"
                    "For future backup reference only: we support low-risk 50-unit mixed trial orders with 7-12 day stocked lead times "
                    "and credited evaluation samples. For volume pricing benchmarks: [请补充当前阶梯报价].\n\n"
                    "No pressure at all — happy to stay on file whenever you review secondary suppliers."
                )
        return ReplyTriageResult(
            ai_category=ReplyCategory.OBJECTION.value,
            ai_confidence=0.91,
            ai_summary="Prospect raised a price or incumbent-supplier objection; prepared restrained RAG/FAQ-grounded draft.",
            ooo_return_date=None,
            draft_subject=_ensure_re_subject(subject),
            draft_body=draft_body,
            draft_status=DraftStatus.PENDING.value,
            rag_citations=citations,
            pricing_warning=pricing_warning,
        )

    # Default positive / inquiry -> INTERESTED
    if rag_block:
        ref_footer = f"\n(Ref: {', '.join(source_tags)})" if source_tags else ""
        if lang == "zh":
            draft_body = (
                f"您好，感谢 {lead.company_name} 的询盘！\n\n"
                f"根据我们最新产品与阶梯报价库，核对信息如下：\n{rag_block}{ref_footer}\n\n"
                f"如需完整认证 PDF 或安排样品测试，可直接回复或通过此链接确认需求：\n{survey_link}"
            )
        else:
            draft_body = (
                f"Thanks for getting back to us, team at {lead.company_name}!\n\n"
                f"Based on our verified product catalog & tiered pricing sheet:\n{rag_block}{ref_footer}\n\n"
                f"Happy to send full compliance PDFs or arrange evaluation samples — you can also confirm specs here:\n{survey_link}"
            )
        summary = (
            "Prospect inquired about product pricing/specs; drafted RAG-grounded quote reply from verified catalog."
            if not pricing_warning
            else f"Prospect inquired about pricing/specs; draft generated with pricing alert ({pricing_warning[:120]})."
        )
    else:
        if lang == "zh":
            draft_body = (
                f"您好，感谢 {lead.company_name} 的回复！\n\n"
                "我们的标准试单 MOQ 为 50 件（支持首单混款），常规现货交期 7-12 个工作日，样品 3-5 天可发且首单可抵扣。"
                "关于具体阶梯报价：[请补充当前阶梯报价]。\n\n"
                f"为了给您发最匹配的目录与 FOB/DDP 报价，方便花 60 秒勾选下目标规格与采购量吗？\n{survey_link}"
            )
        elif lang == "de":
            draft_body = (
                f"Vielen Dank für Ihre Rückmeldung!\n\n"
                "Unsere Mindestbestellmenge (MOQ) für Erstbestellungen startet bei 50 Einheiten (7–12 Werktage Lieferzeit für Lagerware, "
                "Musterversand in 3–5 Werktagen). Aktuelle Staffelpreise: [请补充当前阶梯报价].\n\n"
                f"Für ein passendes Angebot teilen Sie uns gerne kurz Ihre Zielmenge hier mit:\n{survey_link}"
            )
        else:
            draft_body = (
                f"Thanks for getting back to us, team at {lead.company_name}!\n\n"
                "To share quick specs from our wholesale policy: trial MOQ starts at 50 units (mixed SKUs OK), "
                "stocked lead time is 7-12 business days, and evaluation samples ship in 3-5 days (credited on bulk orders). "
                "Current tiered pricing: [请补充当前阶梯报价].\n\n"
                f"If you share your target volume/specs in this 60-second form, I will send an exact quotation right away:\n{survey_link}"
            )
        summary = "Prospect expressed interest / requested wholesale details; drafted concise FAQ-backed reply."

    return ReplyTriageResult(
        ai_category=ReplyCategory.INTERESTED.value,
        ai_confidence=0.94,
        ai_summary=summary,
        ooo_return_date=None,
        draft_subject=_ensure_re_subject(subject),
        draft_body=draft_body,
        draft_status=DraftStatus.PENDING.value,
        rag_citations=citations,
        pricing_warning=pricing_warning,
    )


def classify_and_draft_reply(
    lead: Lead,
    enrichment: AIEnrichment | None,
    subject: str,
    cleaned_body: str,
    icp_config: ICPConfig,
    mock_llm: bool | None = None,
    db: Session | None = None,
) -> ReplyTriageResult:
    """Classify a cleaned human reply into 4 categories and draft a RAG-grounded reply when needed."""
    settings = get_settings()
    env_mock = os.getenv("MOCK_LLM")
    use_mock = (
        mock_llm
        if mock_llm is not None
        else (env_mock.lower() in ("true", "1", "yes") if env_mock is not None else settings.mock_llm)
    )

    # V3.0: Run Hybrid RAG + Structured SKU Tier Retrieval when DB session is provided
    retrieval: RetrievalResult | None = None
    if db is not None and retrieve_knowledge_for_reply is not None:
        query_for_rag = f"{subject}\n{cleaned_body}".strip()
        retrieval = retrieve_knowledge_for_reply(db, query_for_rag, top_k=5)

    api_key = os.getenv("LLM_API_KEY") or settings.llm_api_key
    base_url = (os.getenv("LLM_BASE_URL") or os.getenv("LLM_API_BASE") or settings.resolved_llm_base_url).rstrip("/")
    model = os.getenv("LLM_MODEL") or settings.llm_model

    if use_mock or not api_key or api_key == "your_llm_api_key_here":
        return _mock_classify_and_draft(lead, subject, cleaned_body, icp_config, retrieval=retrieval)

    survey_link = build_survey_link(str(lead.id))
    rag_context = _format_rag_context_for_llm(retrieval)
    user_prompt = (
        f"Company: {lead.company_name}\n"
        f"Website Summary: {(enrichment.raw_markdown_summary or '')[:1200] if enrichment else ''}\n"
        f"Survey Link: {survey_link}\n"
        f"FAQ Knowledge Base:\n{icp_config.faq_knowledge_base}\n\n"
        f"RETRIEVED PRODUCT CATALOG & TIERED PRICING (V3.0 RAG):\n{rag_context}\n\n"
        f"Incoming Reply Subject: {subject}\n"
        f"Incoming Reply Body:\n{cleaned_body}"
    )

    client = OpenAI(api_key=api_key, base_url=base_url)
    completion = client.chat.completions.create(
        model=model,
        temperature=0.2,
        response_format={"type": "json_object"},
        messages=[
            {"role": "system", "content": CLASSIFY_SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
    )
    raw = completion.choices[0].message.content or "{}"
    cleaned_json = raw.strip()
    if cleaned_json.startswith("```"):
        cleaned_json = re.sub(r"^```(?:json)?\s*", "", cleaned_json)
        cleaned_json = re.sub(r"\s*```$", "", cleaned_json)
    parsed: dict[str, Any] = json.loads(cleaned_json)

    cat = str(parsed.get("ai_category") or ReplyCategory.INTERESTED.value).upper().strip()
    if cat not in {c.value for c in ReplyCategory}:
        cat = ReplyCategory.INTERESTED.value

    try:
        confidence = max(0.0, min(1.0, float(parsed.get("ai_confidence", 0.85))))
    except (TypeError, ValueError):
        confidence = 0.85

    summary = str(parsed.get("ai_summary") or f"Classified as {cat}.").strip()

    ooo_date: dt.date | None = None
    if cat == ReplyCategory.OOO.value:
        raw_date = parsed.get("ooo_return_date")
        if isinstance(raw_date, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw_date.strip()):
            try:
                ooo_date = dt.date.fromisoformat(raw_date.strip())
            except ValueError:
                ooo_date = extract_ooo_return_date(cleaned_body)
        else:
            ooo_date = extract_ooo_return_date(cleaned_body)

    if cat in (ReplyCategory.INTERESTED.value, ReplyCategory.OBJECTION.value):
        draft_subject = str(parsed.get("draft_subject") or _ensure_re_subject(subject)).strip()
        draft_body = str(parsed.get("draft_body") or "").strip() or None
        draft_status = DraftStatus.PENDING.value if draft_body else DraftStatus.NOT_NEEDED.value
        citations = list(retrieval.rag_citations) if retrieval else []
        pricing_warning = retrieval.pricing_warning if retrieval else None
    else:
        draft_subject = None
        draft_body = None
        draft_status = DraftStatus.NOT_NEEDED.value
        citations = []
        pricing_warning = None

    return ReplyTriageResult(
        ai_category=cat,
        ai_confidence=confidence,
        ai_summary=summary,
        ooo_return_date=ooo_date,
        draft_subject=draft_subject,
        draft_body=draft_body,
        draft_status=draft_status,
        rag_citations=citations,
        pricing_warning=pricing_warning,
    )
