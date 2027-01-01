"""End-to-end V2.0 + P0 enrichment & research pipeline:
Crawl4AI -> Product-Anchored ICP 0-100 Research -> Go Email Verifier -> Postgres.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
import os
import uuid
from dataclasses import asdict, dataclass
from urllib.parse import urlparse

from sqlalchemy import select
from sqlalchemy.orm import Session

from b2b_core.config import get_settings
from b2b_core.enums import EmailVerificationStatus, LeadStatus
from b2b_core.icp_defaults import get_or_create_active_icp_config
from b2b_core.models import AIEnrichment, EmailVerification, Lead
from b2b_core.system_settings import ResolvedLLMConfig, resolve_llm_config
from enricher.crawler import SiteCrawlResult, crawl_website, normalize_url
from enricher.llm_icebreaker import generate_icebreaker
from enricher.verifier_client import EmailVerifierClient, VerificationResult

logger = logging.getLogger(__name__)


@dataclass
class EnrichLeadSummary:
    lead_id: str
    company_name: str
    website_url: str
    lead_status: str
    primary_email: str | None
    crawled_urls: list[str]
    verifications: list[dict]
    company_type: str
    main_products: list[str]
    icp_score: int
    icp_passed: bool
    icp_reason: str
    icp_breakdown: dict
    skipped_verification: bool
    icebreaker: str
    llm_model: str
    customer_type: str = ""
    business_summary: str = ""
    recommended_action: str = ""
    waterfall: dict | None = None

    def to_dict(self) -> dict:
        return asdict(self)


def pick_best_verified_email(verifications: list[VerificationResult]) -> str | None:
    """Choose the best VALID, non-catch-all email (preferring non-role mailboxes)."""
    valid = [
        v
        for v in verifications
        if v.status == EmailVerificationStatus.VALID.value and not v.is_catch_all and not v.is_disposable
    ]
    if not valid:
        return None
    non_role = [v for v in valid if not v.is_role_account]
    chosen = non_role[0] if non_role else valid[0]
    return chosen.email


def _should_skip_verify_on_low_fit(override: bool | None = None) -> bool:
    if override is not None:
        return override
    env_val = os.getenv("SKIP_VERIFY_ON_LOW_FIT")
    if env_val is not None:
        return env_val.lower() in ("true", "1", "yes")
    return get_settings().skip_verify_on_low_fit


def _build_maps_fallback_markdown(lead: Lead, website_url: str) -> str:
    parts = [f"# {lead.company_name}"]
    if lead.category:
        parts.append(f"Category: {lead.category}")
    if lead.country or lead.city:
        parts.append(f"Location: {', '.join(x for x in (lead.city, lead.country) if x)}")
    if lead.address:
        parts.append(f"Address: {lead.address}")
    if lead.rating is not None:
        parts.append(f"Google Maps Rating: {lead.rating:.1f} ({lead.review_count or 0} reviews)")
    if lead.phone:
        parts.append(f"Phone: {lead.phone}")
    if website_url:
        parts.append(f"Website: {website_url} (unreachable; evaluated via public business listing fallback)")
    else:
        parts.append("Website: None listed (evaluated via Google Maps business profile)")
    if lead.notes:
        parts.append(f"Notes: {lead.notes}")
    return "\n".join(parts)


async def enrich_lead_async(
    db: Session,
    lead: Lead,
    verifier_client: EmailVerifierClient | None = None,
    mock_llm: bool | None = None,
    extra_emails: list[str] | None = None,
    prefer_crawl4ai: bool = True,
    skip_verify_on_low_fit: bool | None = None,
    auto_waterfall: bool = True,
    my_product: str | None = None,
    target_industry: str | None = None,
    llm_config: ResolvedLLMConfig | None = None,
) -> EnrichLeadSummary:
    from b2b_core import policy
    live=policy.mode(db)[0]!="DEMO"
    settings = get_settings()
    if live:
        policy.sources(["company_website"])
        policy.require(not lead.is_demo and not mock_llm and not settings.mock_llm,"Live research requires live inputs")
        if lead.task_id:
            from b2b_core.models import AcquisitionTask
            task=db.get(AcquisitionTask,lead.task_id)
            policy.require(task and task.source_policy==policy.sources(task.sources_json),"Task source permission changed")
        llm_config=resolve_llm_config(db)
        policy.require(llm_config.api_key,"Missing research provider key")
    else:
        mock_llm=True
    icp_config = get_or_create_active_icp_config(db)
    resolved_llm = llm_config if llm_config is not None else (
        resolve_llm_config(db) if (my_product or target_industry) else None
    )

    website_url = normalize_url(lead.website_url or "")
    try:
        crawl_result = (
            await crawl_website(
                website_url,
                timeout_seconds=settings.crawl_timeout_seconds,
                max_markdown_chars=settings.crawl_max_markdown_chars,
                prefer_crawl4ai=prefer_crawl4ai,
            )
            if website_url
            else SiteCrawlResult(base_url="")
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("Crawl failed for lead %s (%s); degrading gracefully: %s", lead.id, website_url, exc)
        crawl_result = SiteCrawlResult(base_url=website_url)

    context_markdown = crawl_result.clean_markdown or _build_maps_fallback_markdown(lead, website_url)

    # Step 1: Score ICP 0-100 & produce buyer research anchored on my_product / target_industry
    ice = generate_icebreaker(
        company_name=lead.company_name,
        website_markdown=context_markdown,
        category=lead.category,
        mock_llm=mock_llm,
        website_url=website_url,
        icp_config=icp_config,
        my_product=my_product,
        target_industry=target_industry,
        llm_config=resolved_llm,
        rating=lead.rating,
        review_count=lead.review_count,
    )

    from enricher.crawler import _is_reserved_example_host
    simulated=ice.llm_model=="mock-llm" or lead.is_demo or (website_url and _is_reserved_example_host(website_url))
    lead.research_origin="SIMULATED" if simulated or not live else "LIVE"
    if simulated and resolved_llm and resolved_llm.runtime_mode!="DEMO":
        raise ValueError("Live research requires a real provider")
    effective_passed = ice.icp_passed or bool(lead.icp_override)
    lead.icp_score = ice.icp_score
    lead.customer_type = ice.customer_type
    lead.recommended_action = ice.recommended_action

    ai_row = db.execute(
        select(AIEnrichment).where(AIEnrichment.lead_id == lead.id)
    ).scalar_one_or_none()
    if ai_row is None:
        ai_row = AIEnrichment(lead_id=lead.id)
        db.add(ai_row)

    ai_row.raw_markdown_summary = context_markdown
    ai_row.crawled_urls = crawl_result.crawled_urls
    ai_row.company_type = ice.company_type
    ai_row.main_products = ice.main_products
    ai_row.icp_score = ice.icp_score
    ai_row.icp_passed = ice.icp_passed
    ai_row.icp_reason = ice.icp_reason
    ai_row.icp_breakdown = ice.icp_breakdown
    if not ai_row.icebreaker_edited:
        ai_row.icebreaker = ice.icebreaker or (
            f"Came across {lead.company_name} and wanted to explore B2B supply options."
            if lead.icp_override
            else ""
        )
    ai_row.llm_model = ice.llm_model
    ai_row.raw_llm_json = ice.raw_json
    lead.research_evidence={
        "fetched_at":dt.datetime.now(dt.timezone.utc).isoformat(),
        "provider":getattr(resolved_llm,"provider",None),
        "model":ice.llm_model,
        "website":{"quality":"simulated" if simulated else "observed" if crawl_result.crawled_urls else "unknown",
                   "pages":crawl_result.crawled_urls[:10]},
        "score":{"quality":"simulated" if simulated else "inferred","value":ice.icp_score},
    }

    # Step 2: Gate email verification if low-fit & SKIP_VERIFY_ON_LOW_FIT=true
    skipped_verification = False
    verifications: list[VerificationResult] = []
    waterfall_summary: dict | None = None
    if not effective_passed and _should_skip_verify_on_low_fit(skip_verify_on_low_fit):
        skipped_verification = True
        lead.status = LeadStatus.LOW_FIT.value
    else:
        verifier = verifier_client or EmailVerifierClient(
            os.getenv("EMAIL_VERIFIER_URL") or settings.email_verifier_url
        )
        source_map: dict[str, str] = {}
        for item in crawl_result.extracted_emails:
            source_map.setdefault(item.email.lower(), item.source_page)
        if lead.primary_email:
            source_map.setdefault(lead.primary_email.strip().lower(), "lead_record")
        for raw in extra_emails or []:
            cleaned = raw.strip().lower()
            if cleaned and "@" in cleaned:
                source_map.setdefault(cleaned, "manual_seed")

        candidate_emails = list(source_map.keys())
        if candidate_emails:
            try:
                verifications = verifier.verify_batch(candidate_emails)
            except Exception as exc:  # noqa: BLE001
                if verifier_client is not None:
                    raise
                logger.warning(
                    "Email verifier service unreachable for lead %s (%s); keeping emails unverified",
                    lead.id,
                    exc,
                )
                verifications = []

        now = dt.datetime.now(dt.timezone.utc)
        for v in verifications:
            existing = db.execute(
                select(EmailVerification).where(
                    EmailVerification.lead_id == lead.id,
                    EmailVerification.email == v.email,
                )
            ).scalar_one_or_none()

            if existing is None:
                existing = EmailVerification(lead_id=lead.id, email=v.email)
                db.add(existing)

            existing.source_page = source_map.get(v.email)
            existing.syntax_valid = v.syntax_valid
            existing.has_mx_records = v.has_mx_records
            existing.mx_records = v.mx_records
            existing.is_disposable = v.is_disposable
            existing.is_role_account = v.is_role_account
            existing.is_catch_all = v.is_catch_all
            existing.smtp_reachable = v.smtp_reachable
            existing.smtp_deliverable = v.smtp_deliverable
            existing.smtp_response = v.smtp_response
            existing.mocked = v.mocked
            existing.status = v.status
            existing.verified_at = now

        if resolved_llm and resolved_llm.runtime_mode!="DEMO" and any(v.mocked for v in verifications):
            lead.research_origin="SIMULATED"
            raise ValueError("Live verification requires a real provider")
        best_email = pick_best_verified_email(verifications)
        if not effective_passed:
            lead.status = LeadStatus.LOW_FIT.value
        elif best_email:
            lead.primary_email = best_email
            if lead.status in (LeadStatus.SCRAPED.value, LeadStatus.ENRICHED.value, LeadStatus.LOW_FIT.value):
                lead.status = LeadStatus.VERIFIED.value
        else:
            if lead.status in (LeadStatus.SCRAPED.value, LeadStatus.LOW_FIT.value):
                lead.status = LeadStatus.ENRICHED.value

        db.flush()

        # Step 3 (V3.1): Automatic BYOK cost-ordered waterfall if lead hits high-ICP + role/no-email gate
        if effective_passed and auto_waterfall and (not live or not settings.mock_enrich_providers):
            from enricher.waterfall.orchestrator import run_waterfall_for_lead

            wf_res = run_waterfall_for_lead(
                db=db,
                lead=lead,
                verifier_client=verifier,
                manual_trigger=False,
                commit=False,
            )
            waterfall_summary = wf_res.to_dict()

    db.commit()
    db.refresh(lead)

    return EnrichLeadSummary(
        lead_id=str(lead.id),
        company_name=lead.company_name,
        website_url=website_url,
        lead_status=lead.status,
        primary_email=lead.primary_email,
        crawled_urls=crawl_result.crawled_urls,
        verifications=[asdict(v) for v in verifications],
        company_type=ice.company_type,
        customer_type=ice.customer_type,
        business_summary=ice.business_summary,
        main_products=ice.main_products,
        icp_score=ice.icp_score,
        icp_passed=ice.icp_passed,
        icp_reason=ice.icp_reason,
        icp_breakdown=ice.icp_breakdown,
        recommended_action=ice.recommended_action,
        skipped_verification=skipped_verification,
        icebreaker=ai_row.icebreaker or "",
        llm_model=ice.llm_model,
        waterfall=waterfall_summary,
    )


def enrich_lead(
    db: Session,
    lead: Lead,
    verifier_client: EmailVerifierClient | None = None,
    mock_llm: bool | None = None,
    extra_emails: list[str] | None = None,
    prefer_crawl4ai: bool = True,
    skip_verify_on_low_fit: bool | None = None,
    auto_waterfall: bool = True,
    my_product: str | None = None,
    target_industry: str | None = None,
    llm_config: ResolvedLLMConfig | None = None,
) -> EnrichLeadSummary:
    return asyncio.run(
        enrich_lead_async(
            db=db,
            lead=lead,
            verifier_client=verifier_client,
            mock_llm=mock_llm,
            extra_emails=extra_emails,
            prefer_crawl4ai=prefer_crawl4ai,
            skip_verify_on_low_fit=skip_verify_on_low_fit,
            auto_waterfall=auto_waterfall,
            my_product=my_product,
            target_industry=target_industry,
            llm_config=llm_config,
        )
    )


def upsert_lead_by_url(db: Session, url: str, company_name: str | None = None) -> Lead:
    normalized = normalize_url(url)
    existing = db.execute(select(Lead).where(Lead.website_url == normalized)).scalar_one_or_none()
    if existing is not None:
        return existing
    host = urlparse(normalized).netloc.replace("www.", "")
    inferred_name = company_name or host.split(".")[0].replace("-", " ").title() or "Unknown Company"
    lead = Lead(
        id=uuid.uuid4(),
        company_name=inferred_name,
        website_url=normalized,
        source="cli_enrich",
        status=LeadStatus.SCRAPED.value,
    )
    db.add(lead)
    db.commit()
    db.refresh(lead)
    return lead
