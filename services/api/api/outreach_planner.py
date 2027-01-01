"""Structured B2B outreach plan generator & Studio research orchestration helpers."""

from __future__ import annotations

import json
import logging
import os
import re
from typing import Any

from openai import OpenAI
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from b2b_core.config import get_settings
from b2b_core.enums import (
    EmailVerificationStatus,
    KnowledgeDocumentStatus,
    OutreachPlanStatus,
)
from b2b_core.icp_defaults import get_or_create_active_icp_config
from b2b_core.models import (
    AcquisitionTask,
    AIEnrichment,
    KnowledgeDocument,
    Lead,
    OutreachPlan,
)
from b2b_core.system_settings import resolve_llm_config
from enricher.pipeline import EnrichLeadSummary, enrich_lead_async
from enricher.verifier_client import EmailVerifierClient

logger = logging.getLogger(__name__)

OUTREACH_PLAN_SYSTEM_PROMPT = """You are a senior cross-border B2B sales strategist.
Based on the prospect research report, customer type, seller's product, and optional product catalog excerpts, generate a high-converting structured B2B outreach plan.

Return ONLY valid JSON with exact keys:
{
  "email_subject": "Concise, natural plain-text subject line matching buyer's business language",
  "email_body": "Concise plain-text cold email (100-160 words). Focus on prospect's specific business hook and a low-friction CTA (sample/spec sheet/quick reply). No hype or spam.",
  "recommended_products": [
    {
      "item_name": "Product / kit name",
      "angle": "Why this fits this specific buyer type",
      "suggested_moq_or_offer": "Concrete MOQ / starter offer / OEM term"
    }
  ],
  "followup_steps": [
    {
      "day_offset": 0,
      "channel": "Email",
      "objective": "首封破冰",
      "message_draft": "Short summary or opening draft for Day 0"
    },
    {
      "day_offset": 3,
      "channel": "Email",
      "objective": "补充案例与样品切入",
      "message_draft": "Short Day 3 follow-up email draft"
    },
    {
      "day_offset": 7,
      "channel": "WhatsApp / Phone",
      "objective": "换通道轻触达与需求确认",
      "message_draft": "Short Day 7 WhatsApp/call script"
    }
  ],
  "key_talking_points": ["Point 1", "Point 2", "Point 3"]
}
Rules:
- recommended_products must have 2 to 3 concrete items tailored to the buyer's customer_type.
- followup_steps must have exactly 3 steps (day_offset 0, 3, 7).
- Never wrap JSON in markdown fences."""


def _extract_json(raw: str) -> dict[str, Any]:
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end != -1 and end > start:
        cleaned = cleaned[start : end + 1]
    return json.loads(cleaned)


def _fetch_optional_catalog_context(db: Session, query_text: str) -> str:
    """Recall product catalog / pricing excerpts if READY knowledge docs exist."""
    try:
        ready_count = int(
            db.execute(
                select(func.count(KnowledgeDocument.id)).where(
                    KnowledgeDocument.status == KnowledgeDocumentStatus.READY.value
                )
            ).scalar_one()
            or 0
        )
        if ready_count == 0:
            return ""
        from knowledge_rag.retriever import retrieve_knowledge_for_query

        retrieval = retrieve_knowledge_for_query(db, query_text, top_k=3)
        snippets: list[str] = []
        for tier in retrieval.valid_price_tiers[:3]:
            snippets.append(
                f"SKU {tier.sku_code} ({tier.product_name}): MOQ {tier.moq}, "
                f"{tier.currency} {tier.unit_price:.2f} {tier.incoterm}, lead time {tier.lead_time_days or '7-15 days'}"
            )
        for chunk in retrieval.chunks[:2]:
            if not chunk.is_expired:
                snippets.append(f"[{chunk.filename}] {chunk.content_markdown[:240]}")
        return "\n".join(snippets)
    except Exception as exc:  # noqa: BLE001
        logger.debug("Optional RAG context skipped: %s", exc)
        return ""


def _resolve_my_product_for_lead(
    db: Session,
    lead: Lead,
    explicit_my_product: str | None = None,
) -> tuple[str, str | None]:
    """Return (my_product, target_industry) from explicit arg -> task -> system_settings -> ICPConfig."""
    task = db.get(AcquisitionTask, lead.task_id) if lead.task_id else None
    from b2b_core.system_settings import get_or_create_system_settings

    sys_cfg = get_or_create_system_settings(db)
    icp_cfg = get_or_create_active_icp_config(db)

    my_product = (
        (explicit_my_product or "").strip()
        or (task.my_product.strip() if task and task.my_product else "")
        or (sys_cfg.default_product_desc.strip() if sys_cfg.default_product_desc else "")
        or (icp_cfg.product_summary.strip() if icp_cfg.product_summary else "")
        or "Cross-border B2B Wholesale Supply"
    )
    target_industry = (
        (task.target_industry.strip() if task and task.target_industry else "")
        or (lead.category or "")
        or (icp_cfg.target_industries.strip() if icp_cfg.target_industries else None)
    )
    return my_product, target_industry


def refresh_task_counters(db: Session, task_id) -> AcquisitionTask | None:
    """Recompute exact P0-2 funnel telemetry counters for an AcquisitionTask."""
    if not task_id:
        return None
    db.expire_all()
    task = db.get(AcquisitionTask, task_id)
    if task is None:
        return None

    from sqlalchemy.orm import selectinload

    leads = (
        db.execute(
            select(Lead)
            .options(
                selectinload(Lead.ai_enrichment),
                selectinload(Lead.email_verifications),
                selectinload(Lead.outreach_plan),
            )
            .where(Lead.task_id == task_id)
        )
        .scalars()
        .all()
    )
    task.discovered_count = len(leads)
    if not leads:
        task.contacts_extracted_count = 0
        task.verified_valid_count = 0
        task.risky_or_invalid_count = 0
        task.researched_count = 0
        task.qualified_count = 0
        task.plans_generated_count = 0
        task.failed_count = 0
        db.commit()
        return task

    contacts_extracted = 0
    verified_valid = 0
    risky_or_invalid = 0
    researched = 0
    qualified = 0
    plans_generated = 0
    failed = 0

    for lead in leads:
        evs = lead.email_verifications or []
        if evs or lead.primary_email or lead.phone:
            contacts_extracted += 1

        if not task.is_demo and lead.research_origin != 'LIVE':
            failed += int(lead.research_status == 'FAILED')
            continue
        has_valid = any(
            ev.status == EmailVerificationStatus.VALID.value
            and not ev.is_catch_all
            and (task.is_demo or not ev.mocked)
            and not ev.is_disposable
            for ev in evs
        )
        has_risky_or_invalid = any(
            ev.is_catch_all
            or ev.status in (EmailVerificationStatus.RISKY.value, EmailVerificationStatus.INVALID.value)
            for ev in evs
        )
        if has_valid:
            verified_valid += 1
        elif has_risky_or_invalid:
            risky_or_invalid += 1

        if lead.research_status == "FAILED":
            failed += 1
        elif lead.ai_enrichment is not None or lead.research_status == "COMPLETED":
            researched += 1
            if (lead.icp_score is not None and lead.icp_score >= 70) or (
                lead.ai_enrichment is not None and bool(lead.ai_enrichment.icp_passed)
            ):
                qualified += 1

        if lead.outreach_plan is not None:
            plans_generated += 1

    task.contacts_extracted_count = contacts_extracted
    task.verified_valid_count = verified_valid
    task.risky_or_invalid_count = risky_or_invalid
    task.researched_count = researched
    task.qualified_count = qualified
    task.plans_generated_count = plans_generated
    task.failed_count = failed
    db.commit()
    return task


async def research_lead_for_studio(
    db: Session,
    lead: Lead,
    *,
    my_product: str | None = None,
    target_industry: str | None = None,
    verifier_client: EmailVerifierClient | None = None,
    deep_website_crawl: bool = True,
    refresh_parent_task: bool = True,
) -> EnrichLeadSummary:
    """Run one-click research on a single lead using dynamic settings & transparent email verification."""
    resolved_product, resolved_industry = _resolve_my_product_for_lead(db, lead, my_product)
    if target_industry:
        resolved_industry = target_industry
    llm_cfg = resolve_llm_config(db)

    original_url = lead.website_url
    try:
        if not deep_website_crawl:
            # Respect user unchecked 'company_website': evaluate from listing info without crawling subpages
            lead.website_url = None
        summary = await enrich_lead_async(
            db=db,
            lead=lead,
            verifier_client=verifier_client,
            mock_llm=(True if llm_cfg.runtime_mode == "DEMO" else None),
            prefer_crawl4ai=False,
            skip_verify_on_low_fit=False,
            auto_waterfall=False,
            my_product=resolved_product,
            target_industry=resolved_industry,
            llm_config=llm_cfg,
        )
        if not deep_website_crawl and original_url:
            lead.website_url = original_url
        lead.research_status = "COMPLETED"
        lead.research_error = None
        db.commit()
    except Exception as exc:
        db.rollback()
        lead.research_origin="FAILED"
        lead.research_evidence={"quality":"failed","error_type":type(exc).__name__}
        lead.research_status = "FAILED"
        lead.research_error = type(exc).__name__
        db.commit()
        if refresh_parent_task and lead.task_id:
            refresh_task_counters(db, lead.task_id)
        raise

    if refresh_parent_task and lead.task_id:
        refresh_task_counters(db, lead.task_id)
    return summary


def _build_deterministic_outreach_plan(
    *,
    lead: Lead,
    my_product: str,
    enrichment: AIEnrichment | None,
    catalog_context: str,
) -> dict[str, Any]:
    company = lead.company_name
    country = lead.country or "your market"
    city = lead.city or country
    customer_type = lead.customer_type or (enrichment.company_type if enrichment else None) or "独立门店"
    main_products = (enrichment.main_products if enrichment and enrichment.main_products else None) or [
        lead.category or "core retail lines"
    ]
    focus_line = main_products[0]
    action = lead.recommended_action or "推荐样品"

    is_volume_buyer = any(k in customer_type for k in ("批发", "进口", "经销", "连锁", "Distributor", "Chain"))

    if is_volume_buyer:
        email_subject = f"{my_product} supply & private-label margin for {company}"
        email_body = (
            f"Hi {company} purchasing team,\n\n"
            f"I noticed {company}'s strong footprint in {city} across {focus_line}. "
            f"We specialize in factory-direct {my_product} for regional chains and distributors in {country}.\n\n"
            f"For multi-outlet and wholesale partners, we offer stable batch QC, custom private-label packaging, "
            f"and 7–12 day air/sea replenishment with tiered wholesale margins.\n\n"
            f"Would it be useful if I share our latest 2026 wholesale price sheet and send a curated evaluation sample kit?\n\n"
            f"Best regards,\n"
            f"Export Partnerships Team"
        )
        recommended_products = [
            {
                "item_name": f"{my_product} — 批发主力套装 (Wholesale Core Line)",
                "angle": f"匹配{customer_type}稳定复购需求，强调批次一致性与毛利空间",
                "suggested_moq_or_offer": "MOQ 200 pcs / 阶梯批发价 + 7天常备现货发运",
            },
            {
                "item_name": f"{my_product} — OEM 贴牌定制方案 (Private Label Program)",
                "angle": f"帮助 {company} 在 {country} 打造自有高毛利货架款",
                "suggested_moq_or_offer": "MOQ 500 pcs 起支持 Logo/包装定制，首单免设计打样费",
            },
            {
                "item_name": "畅销爆款测试样品盒 (Buyer Evaluation Sample Kit)",
                "angle": "降低首次切换供应商决策阻力，便于采购团队实测品质",
                "suggested_moq_or_offer": "6–12 款热销色/规格样品盒，首单返还样品费",
            },
        ]
    else:
        email_subject = f"Low-MOQ starter kit of {my_product} for {company}"
        email_body = (
            f"Hi {company} team,\n\n"
            f"Came across {company} in {city} and loved your focus on {focus_line}. "
            f"We supply salon- and retail-ready {my_product} directly from our export facility.\n\n"
            f"Many independent stores in {country} start with our low-MOQ trial kit (mixed colors/SKUs, fast 5-day courier delivery) "
            f"so they can test customer feedback without tying up inventory cash.\n\n"
            f"Happy to send over our quick catalog & trial kit pricing — would you like me to share it here?\n\n"
            f"Warm regards,\n"
            f"Export Partnerships Team"
        )
        recommended_products = [
            {
                "item_name": f"{my_product} — 低起订量试单套装 (Low-MOQ Trial Kit)",
                "angle": f"专为{customer_type}设计，支持混款混色试销，零库存压力",
                "suggested_moq_or_offer": "MOQ 30–50 pcs 混批，DHL/FedEx 5–7 天直达",
            },
            {
                "item_name": f"{my_product} — 高复购热销单品组合 (Bestseller Refill Pack)",
                "angle": f"贴合 {country} 门店高频耗材/零售补货节奏，提升单店毛利",
                "suggested_moq_or_offer": "满 $300 享 95 折 + 附赠门店陈列卡",
            },
        ]

    if catalog_context:
        recommended_products[0]["angle"] += "（已参考产品知识库报价与规格）"

    followup_steps = [
        {
            "day_offset": 0,
            "channel": "Email",
            "objective": f"首封破冰（动作：{action}）",
            "message_draft": f"Subject: {email_subject}\n发送首封个性开发信，聚焦 {company} 的 {focus_line} 业务切入，提出轻量报价单/样品盒钩子。",
        },
        {
            "day_offset": 3,
            "channel": "Email",
            "objective": "补充同市场案例与样品切入",
            "message_draft": (
                f"Hi {company} team — just bumping this in case it got buried. "
                f"We recently supplied a {customer_type} in {country} with our {my_product} trial assortment and can ship a small test pack within 48h. "
                f"Should I send the 1-page spec & MOQ sheet?"
            ),
        },
        {
            "day_offset": 7,
            "channel": "WhatsApp / Phone",
            "objective": "换通道轻触达与需求确认",
            "message_draft": (
                f"Hi {company}! Quick note from our export team — we emailed about {my_product} for {city} buyers. "
                f"Are you currently reviewing new suppliers this quarter, or is it better to reconnect next season?"
            ),
        },
    ]

    key_talking_points = [
        f"客户定位：{customer_type}，当前推荐动作「{action}」",
        f"产品切入：将「{my_product}」与对方主营 {focus_line} 绑定，避免泛泛群发",
        f"区域履约：针对 {country} 市场强调交期确定性、合规文件与低风险试单",
        "多触点节奏：Day 0 邮件破冰 → Day 3 案例/样品跟进 → Day 7 WhatsApp 轻确认",
    ]
    if catalog_context:
        key_talking_points.append("知识库联动：已自动召回内部目录与阶梯价参考信息")

    return {
        "email_subject": email_subject,
        "email_body": email_body,
        "recommended_products": recommended_products,
        "followup_steps": followup_steps,
        "key_talking_points": key_talking_points,
    }


def generate_outreach_plan_for_lead(
    db: Session,
    lead: Lead,
    *,
    my_product: str | None = None,
) -> OutreachPlan:
    """Generate (or regenerate) a structured OutreachPlan for a lead and persist to outreach_plans."""
    resolved_product, resolved_industry = _resolve_my_product_for_lead(db, lead, my_product)
    enrichment = db.execute(
        select(AIEnrichment).where(AIEnrichment.lead_id == lead.id)
    ).scalar_one_or_none()
    catalog_context = _fetch_optional_catalog_context(
        db, f"{resolved_product} {lead.category or ''} {lead.company_name}"
    )

    llm_cfg = resolve_llm_config(db)
    use_live_llm = (
        llm_cfg.runtime_mode in ("LIVE", "LIVE_DISCOVERY", "LIVE_FULL")
        and llm_cfg.is_configured
        and os.getenv("MOCK_LLM", "").lower() not in ("true", "1", "yes")
    )

    plan_data: dict[str, Any] | None = None
    if use_live_llm:
        try:
            client = OpenAI(api_key=llm_cfg.api_key, base_url=llm_cfg.base_url)
            prompt = (
                f"Seller Product: {resolved_product}\n"
                f"Target Industry: {resolved_industry or 'B2B'}\n"
                f"Prospect Company: {lead.company_name}\n"
                f"Market / City: {lead.country or 'Unknown'} / {lead.city or 'Unknown'}\n"
                f"Category: {lead.category or 'Unknown'}\n"
                f"Customer Type: {lead.customer_type or (enrichment.company_type if enrichment else 'Unknown')}\n"
                f"Recommended Action: {lead.recommended_action or '联系采购'}\n"
                f"ICP Score: {lead.icp_score if lead.icp_score is not None else 'Not scored'}\n"
                f"Research Summary: {enrichment.icp_reason if enrichment else 'N/A'}\n"
                f"Main Products: {', '.join(enrichment.main_products) if enrichment and enrichment.main_products else 'N/A'}\n"
            )
            if catalog_context:
                prompt += f"\nInternal Product Catalog & Pricing Excerpts:\n{catalog_context}\n"

            completion = client.chat.completions.create(
                model=llm_cfg.model,
                temperature=0.35,
                response_format={"type": "json_object"},
                messages=[
                    {"role": "system", "content": OUTREACH_PLAN_SYSTEM_PROMPT},
                    {"role": "user", "content": prompt},
                ],
            )
            raw = completion.choices[0].message.content or "{}"
            parsed = _extract_json(raw)
            if parsed.get("email_subject") and parsed.get("email_body"):
                plan_data = {
                    "email_subject": str(parsed["email_subject"]).strip(),
                    "email_body": str(parsed["email_body"]).strip(),
                    "recommended_products": list(parsed.get("recommended_products") or [])[:3],
                    "followup_steps": list(parsed.get("followup_steps") or [])[:3],
                    "key_talking_points": [
                        str(x).strip() for x in (parsed.get("key_talking_points") or []) if str(x).strip()
                    ][:6],
                }
        except Exception as exc:  # noqa: BLE001
            logger.warning("Live LLM outreach plan failed for lead %s (%s); using deterministic template", lead.id, exc)

    if plan_data is None:
        plan_data = _build_deterministic_outreach_plan(
            lead=lead,
            my_product=resolved_product,
            enrichment=enrichment,
            catalog_context=catalog_context,
        )

    existing = db.execute(
        select(OutreachPlan).where(OutreachPlan.lead_id == lead.id)
    ).scalar_one_or_none()
    if existing is None:
        existing = OutreachPlan(
            lead_id=lead.id,
            task_id=lead.task_id,
            email_subject=plan_data["email_subject"],
            email_body=plan_data["email_body"],
            recommended_products_json=plan_data["recommended_products"],
            followup_steps_json=plan_data["followup_steps"],
            key_talking_points_json=plan_data["key_talking_points"],
            status=OutreachPlanStatus.DRAFT.value,
        )
        db.add(existing)
    else:
        existing.task_id = lead.task_id or existing.task_id
        existing.email_subject = plan_data["email_subject"]
        existing.email_body = plan_data["email_body"]
        existing.recommended_products_json = plan_data["recommended_products"]
        existing.followup_steps_json = plan_data["followup_steps"]
        existing.key_talking_points_json = plan_data["key_talking_points"]
        existing.status = OutreachPlanStatus.DRAFT.value

    db.commit()
    db.refresh(existing)
    if lead.task_id:
        refresh_task_counters(db, lead.task_id)
    return existing
