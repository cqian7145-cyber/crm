"""End-to-end V2.0 enrichment pipeline:
Crawl4AI -> ICP 0-100 Scoring Gate -> (If pass or override) Go Email Verifier -> Postgres.
"""

from __future__ import annotations

import asyncio
import datetime as dt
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
from enricher.crawler import SiteCrawlResult, crawl_website, normalize_url
from enricher.llm_icebreaker import generate_icebreaker
from enricher.verifier_client import EmailVerifierClient, VerificationResult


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


async def enrich_lead_async(
    db: Session,
    lead: Lead,
    verifier_client: EmailVerifierClient | None = None,
    mock_llm: bool | None = None,
    extra_emails: list[str] | None = None,
    prefer_crawl4ai: bool = True,
    skip_verify_on_low_fit: bool | None = None,
    auto_waterfall: bool = True,
) -> EnrichLeadSummary:
    settings = get_settings()
    icp_config = get_or_create_active_icp_config(db)

    website_url = normalize_url(lead.website_url or "")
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

    # Step 1: Score ICP 0-100 FIRST (gate before SMTP verification to save cost)
    ice = generate_icebreaker(
        company_name=lead.company_name,
        website_markdown=crawl_result.clean_markdown or f"Company: {lead.company_name}\nWebsite: {website_url}",
        category=lead.category,
        mock_llm=mock_llm,
        website_url=website_url,
        icp_config=icp_config,
    )

    # Manual override allows low-fit leads to bypass the gate on re-enrichment
    effective_passed = ice.icp_passed or bool(lead.icp_override)
    lead.icp_score = ice.icp_score

    ai_row = db.execute(
        select(AIEnrichment).where(AIEnrichment.lead_id == lead.id)
    ).scalar_one_or_none()
    if ai_row is None:
        ai_row = AIEnrichment(lead_id=lead.id)
        db.add(ai_row)

    ai_row.raw_markdown_summary = crawl_result.clean_markdown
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
        verifications = verifier.verify_batch(candidate_emails) if candidate_emails else []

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
        if effective_passed and auto_waterfall:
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
        main_products=ice.main_products,
        icp_score=ice.icp_score,
        icp_passed=ice.icp_passed,
        icp_reason=ice.icp_reason,
        icp_breakdown=ice.icp_breakdown,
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
