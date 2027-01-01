"""V3.1 Cost-Ordered Waterfall Orchestrator, No-Double-Purchase Cache, Budget Breaker & Cost Ledger."""

from __future__ import annotations

import datetime as dt
import logging
import os
import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from b2b_core.config import get_settings
from b2b_core.enums import (
    EmailVerificationStatus,
    LeadStatus,
    LookupOutcome,
    ProviderBillingMode,
)
from b2b_core.icp_defaults import (
    DEFAULT_TARGET_BUYER_TITLES,
    ensure_default_enrichment_providers,
    get_or_create_active_icp_config,
)
from b2b_core.models import (
    EmailVerification,
    EnrichmentLookupLog,
    EnrichmentProvider,
    ICPConfig,
    Lead,
    LeadContact,
    SuppressionEntry,
)
from enricher.verifier_client import EmailVerifierClient, VerificationResult, enforce_redline_status
from enricher.waterfall.base import (
    ContactCandidate,
    WaterfallRunResult,
    WaterfallStepTrace,
    build_email_patterns,
    classify_role_category,
    compute_cache_key,
    decimal_to_float,
    is_role_email,
    normalize_domain,
    split_first_name,
)
from enricher.waterfall.providers import get_provider_adapter

logger = logging.getLogger(__name__)

CACHEABLE_OUTCOMES = (
    LookupOutcome.HIT_VERIFIED.value,
    LookupOutcome.HIT_REJECTED_BY_VERIFIER.value,
    LookupOutcome.MISS.value,
)
ZERO_USD = Decimal("0.0000")


class LocalMockEmailVerifierClient(EmailVerifierClient):
    """Deterministic local verifier mirroring Go email-verifier's MOCK_SMTP_CHECK rules.

    Used only when tests inject it or when MOCK_SMTP_CHECK=true and the Go HTTP verifier
    is unreachable in offline environments. Always enforces the exact same catch-all/disposable red line.
    """

    def __init__(self) -> None:
        super().__init__(base_url="http://mock-local")

    def verify_single(self, email: str) -> VerificationResult:
        cleaned = email.strip().lower()
        if "@" not in cleaned or "." not in cleaned.split("@", 1)[1]:
            return VerificationResult(
                email=cleaned,
                syntax_valid=False,
                has_mx_records=False,
                mx_records=[],
                is_disposable=False,
                is_role_account=False,
                is_catch_all=False,
                smtp_reachable=False,
                smtp_deliverable=False,
                smtp_response="invalid email syntax",
                mocked=True,
                status=EmailVerificationStatus.INVALID.value,
            )

        username, domain = cleaned.split("@", 1)
        is_disposable = any(d in domain for d in ("mailinator.com", "tempmail", "guerrillamail", "10minutemail"))
        is_role = is_role_email(cleaned)
        is_catch_all = (
            "catchall" in username
            or "catch-all" in username
            or domain.startswith("catchall.")
            or "catchall" in domain
        )
        is_invalid = any(tok in username for tok in ("invalid", "bounce", "undeliverable"))
        is_timeout = any(tok in username for tok in ("timeout", "unreachable"))

        if is_disposable:
            payload = {
                "email": cleaned,
                "syntax_valid": True,
                "has_mx_records": False,
                "is_disposable": True,
                "is_role_account": is_role,
                "is_catch_all": False,
                "smtp_reachable": False,
                "smtp_deliverable": False,
            }
            resp_msg = "mock: disposable email domain rejected"
        elif is_catch_all:
            payload = {
                "email": cleaned,
                "syntax_valid": True,
                "has_mx_records": True,
                "is_disposable": False,
                "is_role_account": is_role,
                "is_catch_all": True,
                "smtp_reachable": True,
                "smtp_deliverable": True,
            }
            resp_msg = "mock: domain detected as catch-all"
        elif is_invalid:
            payload = {
                "email": cleaned,
                "syntax_valid": True,
                "has_mx_records": True,
                "is_disposable": False,
                "is_role_account": is_role,
                "is_catch_all": False,
                "smtp_reachable": True,
                "smtp_deliverable": False,
            }
            resp_msg = "mock: 550 5.1.1 user unknown"
        elif is_timeout:
            payload = {
                "email": cleaned,
                "syntax_valid": True,
                "has_mx_records": True,
                "is_disposable": False,
                "is_role_account": is_role,
                "is_catch_all": False,
                "smtp_reachable": False,
                "smtp_deliverable": False,
            }
            resp_msg = "mock: smtp port 25 timeout"
        else:
            payload = {
                "email": cleaned,
                "syntax_valid": True,
                "has_mx_records": True,
                "is_disposable": False,
                "is_role_account": is_role,
                "is_catch_all": False,
                "smtp_reachable": True,
                "smtp_deliverable": True,
            }
            resp_msg = "mock: 250 OK deliverable"

        status = enforce_redline_status(payload)
        return VerificationResult(
            email=cleaned,
            syntax_valid=payload["syntax_valid"],
            has_mx_records=payload["has_mx_records"],
            mx_records=[f"mx1.{domain}"] if payload["has_mx_records"] else [],
            is_disposable=payload["is_disposable"],
            is_role_account=payload["is_role_account"],
            is_catch_all=payload["is_catch_all"],
            smtp_reachable=payload["smtp_reachable"],
            smtp_deliverable=payload["smtp_deliverable"],
            smtp_response=resp_msg,
            mocked=True,
            status=status,
        )

    def verify_batch(self, emails: list[str]) -> list[VerificationResult]:
        return [self.verify_single(e) for e in emails]


def _resolve_mock_providers_flag(override: bool | None = None) -> bool:
    if override is not None:
        return override
    env_val = os.getenv("MOCK_ENRICH_PROVIDERS")
    if env_val is not None:
        return env_val.strip().lower() in ("true", "1", "yes")
    return get_settings().mock_enrich_providers


def _resolve_mock_smtp_flag() -> bool:
    env_val = os.getenv("MOCK_SMTP_CHECK")
    if env_val is not None:
        return env_val.strip().lower() in ("true", "1", "yes")
    return get_settings().mock_smtp_check


def _verify_email_with_fallback(verifier: EmailVerifierClient, email: str) -> VerificationResult:
    """Verify through Go email-verifier service; only fall back to local mock when MOCK_SMTP_CHECK=true."""
    try:
        if hasattr(verifier, "verify_single"):
            return verifier.verify_single(email)
        return verifier.verify_batch([email])[0]
    except Exception as exc:
        if _resolve_mock_smtp_flag():
            logger.warning("Go email-verifier unreachable (%s); using local mock verifier red-line fallback", exc)
            return LocalMockEmailVerifierClient().verify_single(email)
        raise


def _is_domain_or_email_suppressed(db: Session, domain: str, email: str | None = None) -> bool:
    dom_row = db.execute(
        select(SuppressionEntry.id).where(func.lower(SuppressionEntry.domain) == domain.lower()).limit(1)
    ).scalar_one_or_none()
    if dom_row is not None:
        return True
    if email:
        em_row = db.execute(
            select(SuppressionEntry.id).where(func.lower(SuppressionEntry.email) == email.lower()).limit(1)
        ).scalar_one_or_none()
        if em_row is not None:
            return True
    return False


def lead_has_valid_personal_email(db: Session, lead_id: uuid.UUID) -> bool:
    """Return True if the lead already has a VALID, non-catch-all, non-disposable, non-role email."""
    rows = (
        db.execute(
            select(EmailVerification).where(
                EmailVerification.lead_id == lead_id,
                EmailVerification.status == EmailVerificationStatus.VALID.value,
                EmailVerification.is_catch_all.is_(False),
                EmailVerification.is_disposable.is_(False),
                EmailVerification.is_role_account.is_(False),
            )
        )
        .scalars()
        .all()
    )
    return any(not is_role_email(r.email) for r in rows)


def should_auto_run_waterfall(
    db: Session,
    lead: Lead,
    icp_config: ICPConfig,
) -> tuple[bool, str | None, str | None]:
    """Evaluate strict V3.1 automatic trigger gate.

    Returns (allowed, skip_reason, normalized_domain).
    """
    domain = normalize_domain(lead.website_url, lead.primary_email)
    if not icp_config.waterfall_enabled:
        return False, "waterfall_disabled", domain
    if lead.status in (LeadStatus.LOW_FIT.value, LeadStatus.DISQUALIFIED.value):
        return False, f"blocked_lead_status:{lead.status}", domain
    min_score = int(icp_config.waterfall_min_icp_score)
    if lead.icp_score is None or lead.icp_score < min_score:
        return False, f"icp_score_below_waterfall_min:{lead.icp_score}<{min_score}", domain
    if not domain:
        return False, "missing_valid_domain", None
    if _is_domain_or_email_suppressed(db, domain, lead.primary_email):
        return False, f"suppressed_domain:{domain}", domain
    if lead_has_valid_personal_email(db, lead.id):
        return False, "already_has_valid_personal_email", domain
    return True, None, domain


def _persist_email_verification(
    db: Session,
    lead_id: uuid.UUID,
    v: VerificationResult,
    source_page: str,
) -> EmailVerification:
    existing = db.execute(
        select(EmailVerification).where(
            EmailVerification.lead_id == lead_id,
            func.lower(EmailVerification.email) == v.email.lower(),
        )
    ).scalar_one_or_none()
    now = dt.datetime.now(dt.timezone.utc)
    if existing is None:
        existing = EmailVerification(lead_id=lead_id, email=v.email.lower())
        db.add(existing)
    existing.source_page = source_page
    existing.syntax_valid = v.syntax_valid
    existing.has_mx_records = v.has_mx_records
    existing.mx_records = v.mx_records
    existing.is_disposable = v.is_disposable
    existing.is_role_account = v.is_role_account or is_role_email(v.email)
    existing.is_catch_all = v.is_catch_all
    existing.smtp_reachable = v.smtp_reachable
    existing.smtp_deliverable = v.smtp_deliverable
    existing.smtp_response = v.smtp_response
    existing.mocked = v.mocked
    # Defense-in-depth red line before writing to DB
    existing.status = enforce_redline_status(
        {
            "syntax_valid": v.syntax_valid,
            "has_mx_records": v.has_mx_records,
            "is_disposable": v.is_disposable,
            "is_catch_all": v.is_catch_all,
            "smtp_reachable": v.smtp_reachable,
            "smtp_deliverable": v.smtp_deliverable,
        }
    )
    existing.verified_at = now
    db.flush()
    return existing


def _upsert_primary_contact(
    db: Session,
    *,
    lead: Lead,
    full_name: str,
    first_name: str | None,
    job_title: str | None,
    role_category: str,
    email: str,
    email_verification_id: uuid.UUID | None,
    linkedin_url: str | None,
    source_provider: str,
    confidence_score: float | None,
) -> LeadContact:
    # Unset previous primary contacts on this lead
    prev_primaries = (
        db.execute(
            select(LeadContact).where(LeadContact.lead_id == lead.id, LeadContact.is_primary.is_(True))
        )
        .scalars()
        .all()
    )
    for pc in prev_primaries:
        pc.is_primary = False

    existing = db.execute(
        select(LeadContact).where(
            LeadContact.lead_id == lead.id,
            func.lower(LeadContact.email) == email.lower(),
        )
    ).scalar_one_or_none()
    if existing is None:
        existing = LeadContact(
            lead_id=lead.id,
            full_name=full_name,
            first_name=first_name or split_first_name(full_name),
            job_title=job_title,
            role_category=role_category or classify_role_category(job_title),
            email=email.lower(),
            email_verification_id=email_verification_id,
            linkedin_url=linkedin_url,
            source_provider=source_provider,
            is_primary=True,
            confidence_score=confidence_score,
        )
        db.add(existing)
    else:
        existing.full_name = full_name or existing.full_name
        existing.first_name = first_name or split_first_name(full_name) or existing.first_name
        existing.job_title = job_title or existing.job_title
        existing.role_category = role_category or existing.role_category
        existing.email_verification_id = email_verification_id or existing.email_verification_id
        existing.linkedin_url = linkedin_url or existing.linkedin_url
        existing.source_provider = source_provider
        existing.is_primary = True
        if confidence_score is not None:
            existing.confidence_score = confidence_score

    # Promote lead primary_email and status (never downgrade CONTACTED/REPLIED/SURVEYED/MEETING_BOOKED)
    lead.primary_email = email.lower()
    if lead.status in (LeadStatus.SCRAPED.value, LeadStatus.ENRICHED.value):
        lead.status = LeadStatus.VERIFIED.value

    db.flush()
    return existing


def _current_spend_totals(db: Session, now: dt.datetime) -> tuple[Decimal, Decimal]:
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)

    today_spend = db.execute(
        select(func.coalesce(func.sum(EnrichmentLookupLog.billed_cost_usd), 0)).where(
            EnrichmentLookupLog.created_at >= day_start
        )
    ).scalar_one()
    month_spend = db.execute(
        select(func.coalesce(func.sum(EnrichmentLookupLog.billed_cost_usd), 0)).where(
            EnrichmentLookupLog.created_at >= month_start
        )
    ).scalar_one()
    return Decimal(str(today_spend or 0)), Decimal(str(month_spend or 0))


def _is_verified_personal_hit(v: VerificationResult) -> bool:
    return (
        v.status == EmailVerificationStatus.VALID.value
        and not v.is_catch_all
        and not v.is_disposable
        and not v.is_role_account
        and not is_role_email(v.email)
    )


def _contact_to_dict(contact: LeadContact) -> dict[str, Any]:
    return {
        "id": str(contact.id),
        "lead_id": str(contact.lead_id),
        "full_name": contact.full_name,
        "first_name": contact.first_name,
        "job_title": contact.job_title,
        "role_category": contact.role_category,
        "email": contact.email,
        "email_verification_id": str(contact.email_verification_id) if contact.email_verification_id else None,
        "linkedin_url": contact.linkedin_url,
        "source_provider": contact.source_provider,
        "is_primary": contact.is_primary,
        "confidence_score": contact.confidence_score,
    }


def run_waterfall_for_lead(
    db: Session,
    lead: Lead,
    *,
    verifier_client: EmailVerifierClient | None = None,
    manual_trigger: bool = False,
    override_icp_threshold: bool = False,
    role_group: str = "buyer_exec",
    mock_providers: bool | None = None,
    commit: bool = True,
) -> WaterfallRunResult:
    """Execute cost-ordered BYOK waterfall decision-maker enrichment with strict red lines."""
    icp_config = get_or_create_active_icp_config(db)
    ensure_default_enrichment_providers(db)

    domain = normalize_domain(lead.website_url, lead.primary_email)
    if not manual_trigger:
        allowed, skip_reason, domain = should_auto_run_waterfall(db, lead, icp_config)
        if not allowed:
            return WaterfallRunResult(
                lead_id=str(lead.id),
                normalized_domain=domain,
                triggered=False,
                skip_reason=skip_reason,
                matched=False,
            )
    else:
        # Manual trigger still enforces domain validity, suppression list, and (optionally) ICP score
        if not domain:
            return WaterfallRunResult(
                lead_id=str(lead.id),
                normalized_domain=None,
                triggered=False,
                skip_reason="missing_valid_domain",
                matched=False,
            )
        if _is_domain_or_email_suppressed(db, domain, lead.primary_email):
            return WaterfallRunResult(
                lead_id=str(lead.id),
                normalized_domain=domain,
                triggered=False,
                skip_reason=f"suppressed_domain:{domain}",
                matched=False,
            )
        if not override_icp_threshold:
            min_score = int(icp_config.waterfall_min_icp_score)
            if lead.icp_score is not None and lead.icp_score < min_score:
                return WaterfallRunResult(
                    lead_id=str(lead.id),
                    normalized_domain=domain,
                    triggered=False,
                    skip_reason=f"icp_score_below_waterfall_min:{lead.icp_score}<{min_score}",
                    matched=False,
                )

    assert domain is not None
    settings = get_settings()
    verifier = verifier_client or EmailVerifierClient(
        os.getenv("EMAIL_VERIFIER_URL") or settings.email_verifier_url
    )
    from b2b_core import policy
    use_mock = _resolve_mock_providers_flag(mock_providers)
    if policy.mode(db)[0]!="DEMO":
        policy.require(not lead.is_demo and not use_mock,"Live enrichment requires live inputs")
        policy.sources(["enrichment"])
        from sqlalchemy import text
        # Serialize concurrent paid lookups and budget reads in the same transaction.
        db.execute(text("select pg_advisory_xact_lock(hashtextextended('crm-enrichment-budget',0))"))
    else:
        use_mock=True
    target_titles = list(icp_config.target_buyer_titles or DEFAULT_TARGET_BUYER_TITLES)
    ttl_days = max(1, int(icp_config.waterfall_cache_ttl_days or 90))

    # Strict cost-ordered provider execution: cost_per_lookup_usd ASC, priority ASC
    providers = (
        db.execute(
            select(EnrichmentProvider)
            .where(EnrichmentProvider.is_enabled.is_(True))
            .order_by(EnrichmentProvider.cost_per_lookup_usd.asc(), EnrichmentProvider.priority.asc())
        )
        .scalars()
        .all()
    )

    now = dt.datetime.now(dt.timezone.utc)
    expires_at = now + dt.timedelta(days=ttl_days)
    today_spend, month_spend = _current_spend_totals(db, now)
    daily_budget = Decimal(str(icp_config.waterfall_daily_budget_usd))
    monthly_budget = Decimal(str(icp_config.waterfall_monthly_budget_usd))

    steps: list[WaterfallStepTrace] = []
    total_billed = ZERO_USD
    winning_contact: LeadContact | None = None
    winning_provider: str | None = None

    for prov in providers:
        cache_key = compute_cache_key(domain, prov.provider_key, ("demo:" if use_mock else "live:")+role_group)

        # 1. NO-DOUBLE-PURCHASE CACHE CHECK (always runs BEFORE budget or external API call)
        cached_log = db.execute(
            select(EnrichmentLookupLog)
            .where(
                EnrichmentLookupLog.cache_key == cache_key,
                EnrichmentLookupLog.cache_hit.is_(False),
                EnrichmentLookupLog.expires_at > now,
                EnrichmentLookupLog.outcome.in_(CACHEABLE_OUTCOMES),
            )
            .order_by(EnrichmentLookupLog.created_at.desc())
            .limit(1)
        ).scalar_one_or_none()

        if cached_log is not None:
            summary = {
                **(cached_log.raw_summary_json or {}),
                "cached_from_log_id": str(cached_log.id),
            }
            cache_entry = EnrichmentLookupLog(
                lead_id=lead.id,
                normalized_domain=domain,
                provider_key=prov.provider_key,
                role_group=role_group,
                cache_key=cache_key,
                cache_hit=True,
                outcome=cached_log.outcome,
                billed_cost_usd=ZERO_USD,
                returned_email=cached_log.returned_email,
                returned_contact_name=cached_log.returned_contact_name,
                returned_title=cached_log.returned_title,
                raw_summary_json=summary,
                expires_at=cached_log.expires_at,
            )
            db.add(cache_entry)
            db.flush()

            steps.append(
                WaterfallStepTrace(
                    provider_key=prov.provider_key,
                    display_name=prov.display_name,
                    billing_mode=prov.billing_mode,
                    cache_hit=True,
                    outcome=cached_log.outcome,
                    billed_cost_usd=0.0,
                    returned_email=cached_log.returned_email,
                    returned_contact_name=cached_log.returned_contact_name,
                    returned_title=cached_log.returned_title,
                    detail="Reused unexpired 90-day cache ($0.00)",
                    raw_summary=summary,
                )
            )

            if cached_log.outcome == LookupOutcome.HIT_VERIFIED.value and cached_log.returned_email:
                # Ensure EmailVerification & LeadContact exist for THIS lead (supports 2nd lead on same domain!)
                ev = db.execute(
                    select(EmailVerification).where(
                        EmailVerification.lead_id == lead.id,
                        func.lower(EmailVerification.email) == cached_log.returned_email.lower(),
                    )
                ).scalar_one_or_none()
                if ev is None:
                    v_res = _verify_email_with_fallback(verifier, cached_log.returned_email)
                    ev = _persist_email_verification(
                        db, lead.id, v_res, source_page=f"waterfall_cache:{prov.provider_key}"
                    )
                if ev.status == EmailVerificationStatus.VALID.value and not ev.is_catch_all and not ev.is_disposable:
                    winning_contact = _upsert_primary_contact(
                        db,
                        lead=lead,
                        full_name=cached_log.returned_contact_name or cached_log.returned_email.split("@")[0].title(),
                        first_name=split_first_name(cached_log.returned_contact_name),
                        job_title=cached_log.returned_title,
                        role_category=classify_role_category(cached_log.returned_title),
                        email=cached_log.returned_email,
                        email_verification_id=ev.id,
                        linkedin_url=(cached_log.raw_summary_json or {}).get("linkedin_url"),
                        source_provider=prov.provider_key,
                        confidence_score=(cached_log.raw_summary_json or {}).get("confidence_score"),
                    )
                    winning_provider = prov.provider_key
                    break
            continue

        # 2. API KEY CHECK (paid providers without env var key skip cleanly when not in mock mode)
        is_free = prov.billing_mode == ProviderBillingMode.FREE.value or prov.cost_per_lookup_usd == ZERO_USD
        api_key = os.getenv(prov.api_key_env_var) if prov.api_key_env_var else None
        if not is_free and not use_mock and not api_key:
            log_row = EnrichmentLookupLog(
                lead_id=lead.id,
                normalized_domain=domain,
                provider_key=prov.provider_key,
                role_group=role_group,
                cache_key=cache_key,
                cache_hit=False,
                outcome=LookupOutcome.NO_API_KEY.value,
                billed_cost_usd=ZERO_USD,
                raw_summary_json={"missing_env_var": prov.api_key_env_var},
                expires_at=now,
            )
            db.add(log_row)
            db.flush()
            steps.append(
                WaterfallStepTrace(
                    provider_key=prov.provider_key,
                    display_name=prov.display_name,
                    billing_mode=prov.billing_mode,
                    cache_hit=False,
                    outcome=LookupOutcome.NO_API_KEY.value,
                    billed_cost_usd=0.0,
                    detail=f"Env var {prov.api_key_env_var} not configured",
                    raw_summary={"missing_env_var": prov.api_key_env_var},
                )
            )
            continue

        # 3. DAILY & MONTHLY BUDGET CIRCUIT BREAKER (never blocks Tier 0 FREE)
        prov_cost = Decimal(str(prov.cost_per_lookup_usd))
        if prov_cost > ZERO_USD:
            if (today_spend + prov_cost > daily_budget) or (month_spend + prov_cost > monthly_budget):
                reason_detail = (
                    f"daily_spend={today_spend:.4f}/{daily_budget:.2f}, "
                    f"month_spend={month_spend:.4f}/{monthly_budget:.2f}, "
                    f"provider_cost={prov_cost:.4f}"
                )
                log_row = EnrichmentLookupLog(
                    lead_id=lead.id,
                    normalized_domain=domain,
                    provider_key=prov.provider_key,
                    role_group=role_group,
                    cache_key=cache_key,
                    cache_hit=False,
                    outcome=LookupOutcome.BUDGET_BLOCKED.value,
                    billed_cost_usd=ZERO_USD,
                    raw_summary_json={
                        "daily_spend_usd": float(today_spend),
                        "daily_budget_usd": float(daily_budget),
                        "month_spend_usd": float(month_spend),
                        "monthly_budget_usd": float(monthly_budget),
                    },
                    expires_at=now,
                )
                db.add(log_row)
                db.flush()
                steps.append(
                    WaterfallStepTrace(
                        provider_key=prov.provider_key,
                        display_name=prov.display_name,
                        billing_mode=prov.billing_mode,
                        cache_hit=False,
                        outcome=LookupOutcome.BUDGET_BLOCKED.value,
                        billed_cost_usd=0.0,
                        detail=f"Budget circuit breaker triggered ({reason_detail})",
                        raw_summary=log_row.raw_summary_json or {},
                    )
                )
                continue

        # 4. EXECUTE PROVIDER LOOKUP
        adapter = get_provider_adapter(prov.provider_key)
        lookup_res = adapter.lookup(
            domain=domain,
            company_name=lead.company_name,
            target_titles=target_titles,
            api_key=api_key,
            base_url=prov.base_url,
            timeout_sec=prov.timeout_sec,
            mock_mode=use_mock,
            website_url=lead.website_url,
        )

        if lookup_res.error:
            log_row = EnrichmentLookupLog(
                lead_id=lead.id,
                normalized_domain=domain,
                provider_key=prov.provider_key,
                role_group=role_group,
                cache_key=cache_key,
                cache_hit=False,
                outcome=LookupOutcome.ERROR.value,
                billed_cost_usd=ZERO_USD,
                raw_summary_json={**lookup_res.raw_summary, "error": lookup_res.error},
                expires_at=now,
            )
            db.add(log_row)
            db.flush()
            steps.append(
                WaterfallStepTrace(
                    provider_key=prov.provider_key,
                    display_name=prov.display_name,
                    billing_mode=prov.billing_mode,
                    cache_hit=False,
                    outcome=LookupOutcome.ERROR.value,
                    billed_cost_usd=0.0,
                    detail=lookup_res.error,
                    raw_summary=log_row.raw_summary_json or {},
                )
            )
            continue

        # 5. VERIFY CANDIDATES THROUGH GO EMAIL-VERIFIER RED LINE
        verified_candidate: ContactCandidate | None = None
        verified_ev: EmailVerification | None = None
        rejected_emails: list[dict[str, Any]] = []
        catch_all_guess_skipped = False
        guessed_emails_tried: list[str] = []
        domain_is_catch_all: bool | None = None

        for cand in lookup_res.candidates:
            candidate_emails: list[str] = []
            if cand.email:
                candidate_emails = [cand.email.lower()]
            elif prov.provider_key == "website_team_crawl":
                # RED LINE #3: Probe catch-all BEFORE any prefix guessing!
                if domain_is_catch_all is None:
                    probe_addr = f"zz-probe-9x7k2m-nonexistent@{domain}"
                    probe_res = _verify_email_with_fallback(verifier, probe_addr)
                    domain_is_catch_all = bool(probe_res.is_catch_all)
                if domain_is_catch_all:
                    catch_all_guess_skipped = True
                    continue
                candidate_emails = build_email_patterns(cand.full_name, domain)
                guessed_emails_tried.extend(candidate_emails)

            for em in candidate_emails:
                if _is_domain_or_email_suppressed(db, domain, em):
                    rejected_emails.append({"email": em, "reason": "suppressed"})
                    continue
                v_res = _verify_email_with_fallback(verifier, em)
                ev_row = _persist_email_verification(
                    db, lead.id, v_res, source_page=f"waterfall:{prov.provider_key}"
                )
                if _is_verified_personal_hit(v_res):
                    cand.email = v_res.email
                    verified_candidate = cand
                    verified_ev = ev_row
                    break
                reason = (
                    "catch_all_rejected"
                    if v_res.is_catch_all
                    else (
                        "role_account_rejected"
                        if (v_res.is_role_account or is_role_email(v_res.email))
                        else (
                            "disposable_rejected"
                            if v_res.is_disposable
                            else f"verifier_status_{v_res.status.lower()}"
                        )
                    )
                )
                rejected_emails.append(
                    {
                        "email": v_res.email,
                        "status": v_res.status,
                        "is_catch_all": v_res.is_catch_all,
                        "is_role_account": v_res.is_role_account,
                        "reason": reason,
                    }
                )
            if verified_candidate is not None:
                break

        # 6. DETERMINE OUTCOME & EXACT BILLING
        if verified_candidate is not None and verified_ev is not None:
            outcome = LookupOutcome.HIT_VERIFIED.value
        elif rejected_emails:
            outcome = LookupOutcome.HIT_REJECTED_BY_VERIFIER.value
        else:
            outcome = LookupOutcome.MISS.value

        if prov.billing_mode == ProviderBillingMode.FREE.value:
            billed = ZERO_USD
        elif prov.billing_mode == ProviderBillingMode.PER_REQUEST.value:
            billed = prov_cost
        elif prov.billing_mode == ProviderBillingMode.PER_VERIFIED_HIT.value:
            billed = prov_cost if outcome == LookupOutcome.HIT_VERIFIED.value else ZERO_USD
        else:
            billed = ZERO_USD

        today_spend += billed
        month_spend += billed
        total_billed += billed

        raw_summary: dict[str, Any] = {
            **lookup_res.raw_summary,
            "rejected_emails": rejected_emails,
            "catch_all_guess_skipped": catch_all_guess_skipped,
            "guessed_emails_tried": guessed_emails_tried,
        }
        if verified_candidate is not None:
            raw_summary["linkedin_url"] = verified_candidate.linkedin_url
            raw_summary["confidence_score"] = verified_candidate.confidence_score
            raw_summary["role_category"] = verified_candidate.role_category

        returned_email = (
            verified_candidate.email
            if verified_candidate is not None
            else (rejected_emails[0]["email"] if rejected_emails else None)
        )
        returned_name = (
            verified_candidate.full_name
            if verified_candidate is not None
            else (lookup_res.candidates[0].full_name if lookup_res.candidates else None)
        )
        returned_title = (
            verified_candidate.job_title
            if verified_candidate is not None
            else (lookup_res.candidates[0].job_title if lookup_res.candidates else None)
        )

        log_row = EnrichmentLookupLog(
            lead_id=lead.id,
            normalized_domain=domain,
            provider_key=prov.provider_key,
            role_group=role_group,
            cache_key=cache_key,
            cache_hit=False,
            outcome=outcome,
            billed_cost_usd=billed,
            returned_email=returned_email,
            returned_contact_name=returned_name,
            returned_title=returned_title,
            raw_summary_json=raw_summary,
            expires_at=expires_at,
        )
        db.add(log_row)
        db.flush()

        detail_msg: str | None = None
        if outcome == LookupOutcome.HIT_VERIFIED.value:
            detail_msg = f"Verified personal decision-maker via Go verifier ({returned_email})"
        elif outcome == LookupOutcome.HIT_REJECTED_BY_VERIFIER.value:
            detail_msg = f"Rejected by verifier: {rejected_emails[0]['reason']} ({rejected_emails[0]['email']})"
        elif catch_all_guess_skipped:
            detail_msg = "Domain detected as catch-all; prefix guessing skipped per red line"
        else:
            detail_msg = "No matching decision-maker returned"

        steps.append(
            WaterfallStepTrace(
                provider_key=prov.provider_key,
                display_name=prov.display_name,
                billing_mode=prov.billing_mode,
                cache_hit=False,
                outcome=outcome,
                billed_cost_usd=decimal_to_float(billed),
                returned_email=returned_email,
                returned_contact_name=returned_name,
                returned_title=returned_title,
                detail=detail_msg,
                raw_summary=raw_summary,
            )
        )

        # SHORT-CIRCUIT immediately on HIT_VERIFIED! Never call pricier downstream providers.
        if outcome == LookupOutcome.HIT_VERIFIED.value and verified_candidate is not None and verified_ev is not None:
            winning_contact = _upsert_primary_contact(
                db,
                lead=lead,
                full_name=verified_candidate.full_name,
                first_name=verified_candidate.first_name,
                job_title=verified_candidate.job_title,
                role_category=verified_candidate.role_category,
                email=verified_candidate.email or verified_ev.email,
                email_verification_id=verified_ev.id,
                linkedin_url=verified_candidate.linkedin_url,
                source_provider=prov.provider_key,
                confidence_score=verified_candidate.confidence_score,
            )
            winning_provider = prov.provider_key
            break

    if commit:
        db.commit()
        db.refresh(lead)
        if winning_contact is not None:
            db.refresh(winning_contact)

    return WaterfallRunResult(
        lead_id=str(lead.id),
        normalized_domain=domain,
        triggered=True,
        skip_reason=None,
        matched=winning_contact is not None,
        winning_provider=winning_provider,
        matched_contact=_contact_to_dict(winning_contact) if winning_contact is not None else None,
        total_billed_cost_usd=decimal_to_float(total_billed),
        steps=steps,
    )


def get_enrichment_cost_stats(db: Session, days: int = 30) -> dict[str, Any]:
    """Compute per-provider cost ledger, CPA, cache savings, and budget headroom."""
    icp_config = get_or_create_active_icp_config(db)
    providers = ensure_default_enrichment_providers(db)
    provider_map = {p.provider_key: p for p in providers}

    now = dt.datetime.now(dt.timezone.utc)
    since = now - dt.timedelta(days=max(1, days))
    today_spend, month_spend = _current_spend_totals(db, now)

    logs = (
        db.execute(
            select(EnrichmentLookupLog).where(EnrichmentLookupLog.created_at >= since)
        )
        .scalars()
        .all()
    )

    by_provider: dict[str, dict[str, Any]] = {}
    for p in providers:
        by_provider[p.provider_key] = {
            "provider_key": p.provider_key,
            "display_name": p.display_name,
            "billing_mode": p.billing_mode,
            "cost_per_lookup_usd": decimal_to_float(p.cost_per_lookup_usd),
            "total_lookups": 0,
            "paid_lookups": 0,
            "cache_hits_saved": 0,
            "verified_hits": 0,
            "rejected_by_verifier": 0,
            "budget_blocked": 0,
            "total_spend_usd": Decimal("0.0000"),
            "cache_savings_usd": Decimal("0.0000"),
        }

    total_cache_savings = Decimal("0.0000")
    total_verified_hits = 0
    total_cache_hits_saved = 0

    for row in logs:
        if row.provider_key not in by_provider:
            by_provider[row.provider_key] = {
                "provider_key": row.provider_key,
                "display_name": row.provider_key,
                "billing_mode": ProviderBillingMode.PER_REQUEST.value,
                "cost_per_lookup_usd": 0.0,
                "total_lookups": 0,
                "paid_lookups": 0,
                "cache_hits_saved": 0,
                "verified_hits": 0,
                "rejected_by_verifier": 0,
                "budget_blocked": 0,
                "total_spend_usd": Decimal("0.0000"),
                "cache_savings_usd": Decimal("0.0000"),
            }
        bucket = by_provider[row.provider_key]
        bucket["total_lookups"] += 1
        billed = Decimal(str(row.billed_cost_usd or 0))
        bucket["total_spend_usd"] += billed
        if billed > ZERO_USD:
            bucket["paid_lookups"] += 1
        if row.outcome == LookupOutcome.HIT_VERIFIED.value:
            bucket["verified_hits"] += 1
            total_verified_hits += 1
        elif row.outcome == LookupOutcome.HIT_REJECTED_BY_VERIFIER.value:
            bucket["rejected_by_verifier"] += 1
        elif row.outcome == LookupOutcome.BUDGET_BLOCKED.value:
            bucket["budget_blocked"] += 1

        if row.cache_hit:
            bucket["cache_hits_saved"] += 1
            total_cache_hits_saved += 1
            prov_obj = provider_map.get(row.provider_key)
            if prov_obj and prov_obj.cost_per_lookup_usd > ZERO_USD:
                would_have_cost = ZERO_USD
                if prov_obj.billing_mode == ProviderBillingMode.PER_REQUEST.value:
                    would_have_cost = Decimal(str(prov_obj.cost_per_lookup_usd))
                elif (
                    prov_obj.billing_mode == ProviderBillingMode.PER_VERIFIED_HIT.value
                    and row.outcome == LookupOutcome.HIT_VERIFIED.value
                ):
                    would_have_cost = Decimal(str(prov_obj.cost_per_lookup_usd))
                bucket["cache_savings_usd"] += would_have_cost
                total_cache_savings += would_have_cost

    provider_rows: list[dict[str, Any]] = []
    period_spend = ZERO_USD
    for p_key, b in by_provider.items():
        spend_dec: Decimal = b["total_spend_usd"]
        period_spend += spend_dec
        total_l = b["total_lookups"]
        v_hits = b["verified_hits"]
        hit_rate = round((v_hits / total_l) * 100.0, 2) if total_l > 0 else 0.0
        cpa = round(float(spend_dec) / v_hits, 4) if v_hits > 0 else None
        provider_rows.append(
            {
                "provider_key": b["provider_key"],
                "display_name": b["display_name"],
                "billing_mode": b["billing_mode"],
                "cost_per_lookup_usd": round(float(b["cost_per_lookup_usd"]), 4),
                "total_lookups": total_l,
                "paid_lookups": b["paid_lookups"],
                "cache_hits_saved": b["cache_hits_saved"],
                "verified_hits": v_hits,
                "rejected_by_verifier": b["rejected_by_verifier"],
                "budget_blocked": b["budget_blocked"],
                "verified_hit_rate": hit_rate,
                "total_spend_usd": round(float(spend_dec), 4),
                "cache_savings_usd": round(float(b["cache_savings_usd"]), 4),
                "cost_per_verified_contact_usd": cpa,
            }
        )

    daily_budget = Decimal(str(icp_config.waterfall_daily_budget_usd))
    monthly_budget = Decimal(str(icp_config.waterfall_monthly_budget_usd))
    overall_cpa = round(float(period_spend) / total_verified_hits, 4) if total_verified_hits > 0 else None

    return {
        "window_days": days,
        "today_spend_usd": round(float(today_spend), 4),
        "month_spend_usd": round(float(month_spend), 4),
        "period_spend_usd": round(float(period_spend), 4),
        "daily_budget_usd": round(float(daily_budget), 2),
        "monthly_budget_usd": round(float(monthly_budget), 2),
        "daily_remaining_usd": round(max(0.0, float(daily_budget - today_spend)), 4),
        "monthly_remaining_usd": round(max(0.0, float(monthly_budget - month_spend)), 4),
        "total_verified_hits": total_verified_hits,
        "total_cache_hits_saved": total_cache_hits_saved,
        "total_cache_savings_usd": round(float(total_cache_savings), 4),
        "overall_cost_per_verified_contact_usd": overall_cpa,
        "providers": provider_rows,
    }
