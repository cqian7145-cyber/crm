"""V3.1 BYOK Cost-Ordered Waterfall Decision-Maker Enrichment, Cache, Budget & Mailer Tests."""

from __future__ import annotations

import datetime as dt
import os
import uuid
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from b2b_core.database import SessionLocal
from b2b_core.enums import (
    AccountHealthStatus,
    EmailLogStatus,
    EmailVerificationStatus,
    LeadStatus,
    LookupOutcome,
    SequenceStatus,
)
from b2b_core.icp_defaults import ensure_default_enrichment_providers, get_or_create_active_icp_config
from b2b_core.models import (
    EmailLog,
    EmailSequence,
    EmailVerification,
    EnrichmentLookupLog,
    EnrichmentProvider,
    Lead,
    LeadContact,
    SendingAccount,
)
from enricher.waterfall.orchestrator import (
    LocalMockEmailVerifierClient,
    get_enrichment_cost_stats,
    run_waterfall_for_lead,
)
from mailer.dispatcher import send_single_email_log
from mailer.renderer import render_template
from api.main import app


@pytest.fixture()
def v31_env(monkeypatch):
    monkeypatch.setenv("MOCK_ENRICH_PROVIDERS", "true")
    monkeypatch.setenv("MOCK_SMTP_CHECK", "true")
    monkeypatch.setenv("MAILER_DRY_RUN", "true")
    monkeypatch.setenv("IGNORE_TIMEZONE_WINDOW", "true")

    db: Session = SessionLocal()
    cfg = get_or_create_active_icp_config(db)
    orig_cfg = {
        "waterfall_enabled": cfg.waterfall_enabled,
        "waterfall_min_icp_score": cfg.waterfall_min_icp_score,
        "waterfall_daily_budget_usd": cfg.waterfall_daily_budget_usd,
        "waterfall_monthly_budget_usd": cfg.waterfall_monthly_budget_usd,
        "waterfall_cache_ttl_days": cfg.waterfall_cache_ttl_days,
    }
    ensure_default_enrichment_providers(db)

    created_lead_ids: list[uuid.UUID] = []
    created_account_ids: list[uuid.UUID] = []
    created_sequence_ids: list[uuid.UUID] = []
    created_domains: list[str] = []

    try:
        yield db, created_lead_ids, created_account_ids, created_sequence_ids, created_domains
    finally:
        # Clean up test lookup logs, leads, sequences, accounts, and restore config
        if created_domains:
            db.execute(
                delete(EnrichmentLookupLog).where(EnrichmentLookupLog.normalized_domain.in_(created_domains))
            )
        if created_lead_ids:
            db.execute(delete(EnrichmentLookupLog).where(EnrichmentLookupLog.lead_id.in_(created_lead_ids)))
            db.execute(delete(EmailLog).where(EmailLog.lead_id.in_(created_lead_ids)))
            db.execute(delete(LeadContact).where(LeadContact.lead_id.in_(created_lead_ids)))
            db.execute(delete(EmailVerification).where(EmailVerification.lead_id.in_(created_lead_ids)))
            db.execute(delete(Lead).where(Lead.id.in_(created_lead_ids)))
        if created_sequence_ids:
            db.execute(delete(EmailSequence).where(EmailSequence.id.in_(created_sequence_ids)))
        if created_account_ids:
            db.execute(delete(SendingAccount).where(SendingAccount.id.in_(created_account_ids)))

        cfg = get_or_create_active_icp_config(db)
        for k, v in orig_cfg.items():
            setattr(cfg, k, v)
        db.commit()
        db.close()


def _make_lead(
    db: Session,
    created_lead_ids: list[uuid.UUID],
    created_domains: list[str],
    *,
    company_name: str,
    domain: str,
    icp_score: int,
    role_email: str | None = None,
    personal_email: str | None = None,
    status: str = LeadStatus.VERIFIED.value,
) -> tuple[Lead, EmailVerification | None]:
    created_domains.append(domain.lower())
    lead = Lead(
        company_name=company_name,
        website_url=f"https://{domain}",
        primary_email=personal_email or role_email,
        icp_score=icp_score,
        status=status,
        timezone="America/New_York",
        source="v31_pytest",
    )
    db.add(lead)
    db.flush()
    created_lead_ids.append(lead.id)

    ev: EmailVerification | None = None
    target_email = personal_email or role_email
    if target_email:
        is_role = role_email is not None and personal_email is None
        ev = EmailVerification(
            lead_id=lead.id,
            email=target_email.lower(),
            syntax_valid=True,
            has_mx_records=True,
            mx_records=[f"mx1.{domain}"],
            is_disposable=False,
            is_role_account=is_role,
            is_catch_all=False,
            smtp_reachable=True,
            smtp_deliverable=True,
            mocked=True,
            status=EmailVerificationStatus.VALID.value,
        )
        db.add(ev)
        db.flush()

    db.commit()
    db.refresh(lead)
    return lead, ev


def test_scenario1_auto_waterfall_skips_low_score_and_existing_personal_email(v31_env):
    db, lead_ids, _, _, domains = v31_env
    verifier = LocalMockEmailVerifierClient()

    # 1a. ICP score 76 < 80 -> auto waterfall MUST skip ($0)
    dom1 = f"waterfall-low76-{uuid.uuid4().hex[:6]}.example.com"
    lead_76, _ = _make_lead(
        db, lead_ids, domains,
        company_name="Borderline Parts LLC",
        domain=dom1,
        icp_score=76,
        role_email=f"info@{dom1}",
    )
    res_76 = run_waterfall_for_lead(db, lead_76, verifier_client=verifier, manual_trigger=False)
    assert res_76.triggered is False
    assert res_76.skip_reason and "icp_score_below_waterfall_min" in res_76.skip_reason
    assert res_76.total_billed_cost_usd == 0.0
    assert res_76.steps == []

    # 1b. ICP score 90 BUT already has valid non-role personal email -> auto waterfall MUST skip ($0)
    dom2 = f"waterfall-haspersonal-{uuid.uuid4().hex[:6]}.example.com"
    lead_personal, _ = _make_lead(
        db, lead_ids, domains,
        company_name="Direct Buyer Corp",
        domain=dom2,
        icp_score=90,
        personal_email=f"jane.doe@{dom2}",
    )
    res_p = run_waterfall_for_lead(db, lead_personal, verifier_client=verifier, manual_trigger=False)
    assert res_p.triggered is False
    assert res_p.skip_reason == "already_has_valid_personal_email"
    assert res_p.total_billed_cost_usd == 0.0
    assert res_p.steps == []


def test_scenario2_high_icp_waterfall_fallthrough_verifier_reject_and_short_circuit(v31_env):
    db, lead_ids, _, _, domains = v31_env
    verifier = LocalMockEmailVerifierClient()

    dom = f"waterfall-acme-{uuid.uuid4().hex[:6]}.example.com"
    lead, _ = _make_lead(
        db, lead_ids, domains,
        company_name="Acme Industrial Wholesale",
        domain=dom,
        icp_score=88,
        role_email=f"info@{dom}",
    )

    res = run_waterfall_for_lead(db, lead, verifier_client=verifier, manual_trigger=False)
    assert res.triggered is True
    assert res.matched is True
    assert res.winning_provider == "apollo"
    assert res.matched_contact is not None
    assert res.matched_contact["full_name"] == "Michael Brooks"
    assert res.matched_contact["job_title"] == "Purchasing Manager"
    assert res.matched_contact["email"] == f"michael.brooks@{dom}"

    # Verify exact tier execution & short-circuit (prospeo MUST NOT be called!)
    called_keys = [s.provider_key for s in res.steps]
    assert called_keys == ["website_team_crawl", "hunter", "apollo"]
    assert "prospeo" not in called_keys

    # Tier 0: MISS ($0.00), Tier 1 Hunter: HIT_REJECTED_BY_VERIFIER ($0.01 PER_REQUEST),
    # Tier 2 Apollo: HIT_VERIFIED ($0.025 PER_VERIFIED_HIT)
    assert res.steps[0].outcome == LookupOutcome.MISS.value
    assert res.steps[0].billed_cost_usd == 0.0
    assert res.steps[1].outcome == LookupOutcome.HIT_REJECTED_BY_VERIFIER.value
    assert res.steps[1].billed_cost_usd == pytest.approx(0.01, abs=1e-4)
    assert res.steps[2].outcome == LookupOutcome.HIT_VERIFIED.value
    assert res.steps[2].billed_cost_usd == pytest.approx(0.025, abs=1e-4)
    assert res.total_billed_cost_usd == pytest.approx(0.035, abs=1e-4)

    # Confirm Hunter's catch-all address was persisted as RISKY (never VALID)
    hunter_ev = db.execute(
        select(EmailVerification).where(
            EmailVerification.lead_id == lead.id,
            EmailVerification.email == f"catchall-buyer@{dom}",
        )
    ).scalar_one()
    assert hunter_ev.is_catch_all is True
    assert hunter_ev.status == EmailVerificationStatus.RISKY.value


def test_scenario3_no_double_purchase_90day_cache_reuses_at_zero_cost(v31_env):
    db, lead_ids, _, _, domains = v31_env
    verifier = LocalMockEmailVerifierClient()

    dom = f"waterfall-cache-{uuid.uuid4().hex[:6]}.example.com"
    lead1, _ = _make_lead(
        db, lead_ids, domains,
        company_name="CacheTest Branch West",
        domain=dom,
        icp_score=89,
        role_email=f"info@{dom}",
    )
    first = run_waterfall_for_lead(db, lead1, verifier_client=verifier, manual_trigger=False)
    assert first.matched is True
    assert first.total_billed_cost_usd == pytest.approx(0.035, abs=1e-4)
    assert all(not s.cache_hit for s in first.steps)

    # Re-trigger manually on SAME lead -> every step MUST be cache_hit=True and $0.00!
    second = run_waterfall_for_lead(db, lead1, verifier_client=verifier, manual_trigger=True)
    assert second.matched is True
    assert second.total_billed_cost_usd == 0.0
    assert len(second.steps) == 3
    assert all(s.cache_hit is True and s.billed_cost_usd == 0.0 for s in second.steps)

    # Trigger on a SECOND lead sharing the exact same domain -> ALSO $0.00 cache reuse and attaches contact!
    lead2, _ = _make_lead(
        db, lead_ids, domains,
        company_name="CacheTest Branch East",
        domain=dom,
        icp_score=86,
        role_email=f"sales@{dom}",
    )
    third = run_waterfall_for_lead(db, lead2, verifier_client=verifier, manual_trigger=False)
    assert third.matched is True
    assert third.total_billed_cost_usd == 0.0
    assert all(s.cache_hit is True and s.billed_cost_usd == 0.0 for s in third.steps)
    assert third.matched_contact is not None
    assert third.matched_contact["email"] == f"michael.brooks@{dom}"
    assert lead2.primary_email == f"michael.brooks@{dom}"


def test_scenario4_catchall_domain_skips_tier0_prefix_guessing(v31_env):
    db, lead_ids, _, _, domains = v31_env
    verifier = LocalMockEmailVerifierClient()

    dom = f"catchall.auto-{uuid.uuid4().hex[:6]}.example.com"
    lead, _ = _make_lead(
        db, lead_ids, domains,
        company_name="CatchAll Industrial Supply",
        domain=dom,
        icp_score=91,
        role_email=None,
        status=LeadStatus.ENRICHED.value,
    )
    res = run_waterfall_for_lead(db, lead, verifier_client=verifier, manual_trigger=False)
    assert res.triggered is True
    assert res.matched is False  # Catch-all emails can NEVER pass verifier red line!

    # Tier 0 MUST have detected catch-all and skipped all prefix guesses!
    tier0 = res.steps[0]
    assert tier0.provider_key == "website_team_crawl"
    assert tier0.outcome == LookupOutcome.MISS.value
    assert tier0.raw_summary.get("catch_all_guess_skipped") is True
    assert tier0.raw_summary.get("guessed_emails_tried") == []

    # Ensure zero VALID email_verifications were ever created for this catch-all domain
    valid_evs = db.execute(
        select(EmailVerification).where(
            EmailVerification.lead_id == lead.id,
            EmailVerification.status == EmailVerificationStatus.VALID.value,
        )
    ).scalars().all()
    assert valid_evs == []


def test_scenario5_daily_budget_blocks_paid_tiers_but_allows_free_and_cache(v31_env):
    db, lead_ids, _, _, domains = v31_env
    verifier = LocalMockEmailVerifierClient()

    # First populate cache for one domain BEFORE tightening budget
    cached_dom = f"waterfall-prebudget-{uuid.uuid4().hex[:6]}.example.com"
    lead_pre, _ = _make_lead(
        db, lead_ids, domains,
        company_name="PreBudget Wholesale",
        domain=cached_dom,
        icp_score=87,
        role_email=f"info@{cached_dom}",
    )
    pre_res = run_waterfall_for_lead(db, lead_pre, verifier_client=verifier, manual_trigger=False)
    assert pre_res.matched is True

    # Now set daily budget to $0.00 so ALL paid lookups are over budget
    cfg = get_or_create_active_icp_config(db)
    cfg.waterfall_daily_budget_usd = Decimal("0.00")
    db.commit()

    # 5a. New paid waterfall domain -> Tier 0 runs (FREE), paid tiers MUST be BUDGET_BLOCKED!
    dom_blocked = f"waterfall-blocked-{uuid.uuid4().hex[:6]}.example.com"
    lead_blocked, _ = _make_lead(
        db, lead_ids, domains,
        company_name="BudgetBlocked Corp",
        domain=dom_blocked,
        icp_score=90,
        role_email=f"info@{dom_blocked}",
    )
    res_blocked = run_waterfall_for_lead(db, lead_blocked, verifier_client=verifier, manual_trigger=False)
    assert res_blocked.triggered is True
    assert res_blocked.matched is False
    assert res_blocked.total_billed_cost_usd == 0.0
    assert res_blocked.steps[0].provider_key == "website_team_crawl"
    assert res_blocked.steps[0].outcome == LookupOutcome.MISS.value
    paid_steps = [s for s in res_blocked.steps if s.provider_key != "website_team_crawl"]
    assert len(paid_steps) == 3
    assert all(s.outcome == LookupOutcome.BUDGET_BLOCKED.value and s.billed_cost_usd == 0.0 for s in paid_steps)

    # 5b. Tier 0 FREE hit domain still succeeds even with $0.00 daily budget!
    dom_free = f"tier0hit-{uuid.uuid4().hex[:6]}.example.com"
    lead_free, _ = _make_lead(
        db, lead_ids, domains,
        company_name="Tier0 Free Team Co",
        domain=dom_free,
        icp_score=85,
        role_email=f"info@{dom_free}",
    )
    res_free = run_waterfall_for_lead(db, lead_free, verifier_client=verifier, manual_trigger=False)
    assert res_free.matched is True
    assert res_free.winning_provider == "website_team_crawl"
    assert res_free.total_billed_cost_usd == 0.0
    assert res_free.matched_contact is not None
    assert res_free.matched_contact["email"] == f"sarah.chen@{dom_free}"

    # 5c. Cached domain still succeeds even with $0.00 daily budget!
    lead_cached2, _ = _make_lead(
        db, lead_ids, domains,
        company_name="PreBudget Sister Co",
        domain=cached_dom,
        icp_score=88,
        role_email=f"sales@{cached_dom}",
    )
    res_cached = run_waterfall_for_lead(db, lead_cached2, verifier_client=verifier, manual_trigger=False)
    assert res_cached.matched is True
    assert res_cached.total_billed_cost_usd == 0.0
    assert all(s.cache_hit is True for s in res_cached.steps)


def test_scenario6_mailer_prefers_decision_maker_over_role_email(v31_env):
    db, lead_ids, acct_ids, seq_ids, domains = v31_env
    verifier = LocalMockEmailVerifierClient()

    dom = f"waterfall-mailer-{uuid.uuid4().hex[:6]}.example.com"
    lead, info_ev = _make_lead(
        db, lead_ids, domains,
        company_name="MailerPref Auto Parts",
        domain=dom,
        icp_score=88,
        role_email=f"info@{dom}",
    )
    assert info_ev is not None

    # Create a healthy sending account and sequence
    acct = SendingAccount(
        label="V31 Test Sender",
        from_name="Alex Export",
        email=f"alex.{uuid.uuid4().hex[:6]}@outreach-v31.example.com",
        smtp_host="smtp.example.com",
        smtp_port=587,
        smtp_username="u",
        smtp_password="p",
        imap_host="imap.example.com",
        imap_port=993,
        imap_username="u",
        imap_password="p",
        daily_limit=40,
        health_status=AccountHealthStatus.HEALTHY.value,
        is_active=True,
    )
    db.add(acct)
    seq = EmailSequence(
        name=f"V31 Decision Maker Seq {uuid.uuid4().hex[:6]}",
        status=SequenceStatus.ACTIVE.value,
        steps=[
            {
                "step_number": 1,
                "delay_days": 0,
                "subject_template": "Wholesale inquiry for {{company_name}}",
                "body_template": "Hi {{contact_first_name}} ({{contact_title}}),\n\n{{icebreaker}}\n{{survey_link}}",
            }
        ],
    )
    db.add(seq)
    db.commit()
    acct_ids.append(acct.id)
    seq_ids.append(seq.id)

    # Queue an EmailLog initially pointing at info@ BEFORE waterfall discovers the Purchasing Manager
    log = EmailLog(
        lead_id=lead.id,
        email_verification_id=info_ev.id,
        sequence_id=seq.id,
        step_number=1,
        recipient_email=info_ev.email,
        subject="Wholesale inquiry for MailerPref Auto Parts",
        body_text="Hi {{contact_first_name}} ({{contact_title}}), let's connect!",
        scheduled_at=dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=1),
        status=EmailLogStatus.QUEUED.value,
    )
    db.add(log)
    db.commit()

    # Run waterfall -> discovers Michael Brooks (Purchasing Manager)
    wf = run_waterfall_for_lead(db, lead, verifier_client=verifier, manual_trigger=False)
    assert wf.matched is True
    assert wf.matched_contact is not None
    assert wf.matched_contact["email"] == f"michael.brooks@{dom}"

    # Dry-run dispatch MUST upgrade recipient from info@ to michael.brooks@ and substitute contact vars!
    outcome = send_single_email_log(db, log, dry_run=True, ignore_timezone_window=True)
    assert outcome.status == EmailLogStatus.SENT.value
    db.refresh(log)
    assert log.recipient_email == f"michael.brooks@{dom}"
    assert "Hi Michael (Purchasing Manager)" in log.body_text

    # Also check render_template fallback when no contact exists
    fallback_body = render_template("Hi {{contact_first_name}}, welcome to {{company_name}}", lead, contact=None)
    assert fallback_body.startswith("Hi there,")


def test_v31_api_endpoints_and_cost_ledger_no_secret_leak(v31_env, monkeypatch):
    db, lead_ids, _, _, domains = v31_env
    monkeypatch.setenv("HUNTER_API_KEY", "super-secret-hunter-key-do-not-leak")

    client = TestClient(app)

    # 1. GET /api/enrichment/providers -> sorted by cost, boolean has_api_key, NEVER returns raw key!
    resp = client.get("/api/enrichment/providers")
    assert resp.status_code == 200
    providers = resp.json()
    assert len(providers) >= 4
    costs = [p["cost_per_lookup_usd"] for p in providers]
    assert costs == sorted(costs)
    assert "super-secret-hunter-key-do-not-leak" not in resp.text
    hunter = next(p for p in providers if p["provider_key"] == "hunter")
    assert hunter["has_api_key"] is True
    assert hunter["api_key_env_var"] == "HUNTER_API_KEY"

    # 2. Trigger decision-maker enrichment via API + inspect contacts & cost ledger
    dom = f"waterfall-api-{uuid.uuid4().hex[:6]}.example.com"
    lead, _ = _make_lead(
        db, lead_ids, domains,
        company_name="API Waterfall Buyer Inc",
        domain=dom,
        icp_score=89,
        role_email=f"info@{dom}",
    )

    enr_resp = client.post(f"/api/leads/{lead.id}/enrich-decision-maker", json={"override_icp_threshold": True})
    assert enr_resp.status_code == 200
    enr_data = enr_resp.json()
    assert enr_data["matched"] is True
    assert enr_data["winning_provider"] == "apollo"

    # 3. GET /api/leads/{id}/contacts -> returns contact + trace
    contacts_resp = client.get(f"/api/leads/{lead.id}/contacts")
    assert contacts_resp.status_code == 200
    cdata = contacts_resp.json()
    assert len(cdata["contacts"]) == 1
    assert cdata["contacts"][0]["email"] == f"michael.brooks@{dom}"
    assert len(cdata["lookup_logs"]) >= 3

    # 4. GET /api/enrichment/costs -> per-provider spend & CPA
    costs_resp = client.get("/api/enrichment/costs?days=30")
    assert costs_resp.status_code == 200
    stats = costs_resp.json()
    assert stats["today_spend_usd"] >= 0.035
    assert any(p["provider_key"] == "apollo" and p["verified_hits"] >= 1 for p in stats["providers"])

    # 5. PUT /api/config/icp supports V3.1 waterfall config fields
    cfg_resp = client.put(
        "/api/config/icp",
        json={"waterfall_min_icp_score": 82, "waterfall_daily_budget_usd": 7.5},
    )
    assert cfg_resp.status_code == 200
    assert cfg_resp.json()["waterfall_min_icp_score"] == 82
    assert cfg_resp.json()["waterfall_daily_budget_usd"] == pytest.approx(7.5)
