#!/usr/bin/env python3
"""V3.1 End-to-End Smoke Test:
BYOK Cost-Ordered Waterfall Decision-Maker Enrichment + Verifier Red-Line +
90-Day No-Double-Purchase Cache + Budget Breaker + Mailer Decision-Maker Preference +
Per-Provider Cost Ledger.
"""

from __future__ import annotations

import datetime as dt
import os
import sys
from decimal import Decimal

os.environ.setdefault("MOCK_ENRICH_PROVIDERS", "true")
os.environ.setdefault("MOCK_SMTP_CHECK", "true")
os.environ.setdefault("MAILER_DRY_RUN", "true")
os.environ.setdefault("IGNORE_TIMEZONE_WINDOW", "true")

from fastapi.testclient import TestClient
from sqlalchemy import delete, select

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
    Lead,
    LeadContact,
    SendingAccount,
)
from enricher.waterfall.orchestrator import LocalMockEmailVerifierClient, run_waterfall_for_lead
from mailer.dispatcher import send_single_email_log
from api.main import app


SMOKE_DOMAINS = [
    "waterfall-v31smoke.example.com",
    "tier0hit-v31smoke.example.com",
    "catchall.v31smoke.example.com",
    "waterfall-low76-v31smoke.example.com",
]


def _cleanup_previous_smoke_rows(db) -> None:
    existing_leads = db.execute(select(Lead.id).where(Lead.source == "v31_smoke")).scalars().all()
    if existing_leads:
        db.execute(delete(EmailLog).where(EmailLog.lead_id.in_(existing_leads)))
        db.execute(delete(LeadContact).where(LeadContact.lead_id.in_(existing_leads)))
        db.execute(delete(EmailVerification).where(EmailVerification.lead_id.in_(existing_leads)))
        db.execute(delete(EnrichmentLookupLog).where(EnrichmentLookupLog.lead_id.in_(existing_leads)))
        db.execute(delete(Lead).where(Lead.id.in_(existing_leads)))
    db.execute(
        delete(EnrichmentLookupLog).where(EnrichmentLookupLog.normalized_domain.in_(SMOKE_DOMAINS))
    )
    db.execute(delete(EmailSequence).where(EmailSequence.name == "V3.1 Smoke Decision-Maker Sequence"))
    db.execute(delete(SendingAccount).where(SendingAccount.email == "smoke-v31@outreach.example.com"))
    db.commit()


def _create_role_lead(db, *, company: str, domain: str, icp_score: int, role_email: str | None) -> tuple[Lead, EmailVerification | None]:
    lead = Lead(
        company_name=company,
        category="Industrial Auto Parts Wholesale",
        country="United States",
        city="Chicago",
        website_url=f"https://{domain}",
        primary_email=role_email,
        icp_score=icp_score,
        status=LeadStatus.VERIFIED.value if role_email else LeadStatus.ENRICHED.value,
        timezone="America/Chicago",
        source="v31_smoke",
    )
    db.add(lead)
    db.flush()
    ev = None
    if role_email:
        ev = EmailVerification(
            lead_id=lead.id,
            email=role_email,
            syntax_valid=True,
            has_mx_records=True,
            mx_records=[f"mx1.{domain}"],
            is_disposable=False,
            is_role_account=True,
            is_catch_all=False,
            smtp_reachable=True,
            smtp_deliverable=True,
            smtp_response="mock: 250 OK deliverable",
            mocked=True,
            status=EmailVerificationStatus.VALID.value,
        )
        db.add(ev)
        db.flush()
    db.commit()
    db.refresh(lead)
    return lead, ev


def main() -> int:
    print("=" * 72)
    print("V3.1 SMOKE TEST — BYOK Cost-Ordered Waterfall, Cache, Budget & Mailer")
    print("=" * 72)

    db = SessionLocal()
    verifier = LocalMockEmailVerifierClient()
    client = TestClient(app)

    try:
        _cleanup_previous_smoke_rows(db)
        cfg = get_or_create_active_icp_config(db)
        cfg.waterfall_enabled = True
        cfg.waterfall_min_icp_score = 80
        cfg.waterfall_daily_budget_usd = Decimal("5.00")
        cfg.waterfall_monthly_budget_usd = Decimal("50.00")
        db.commit()
        ensure_default_enrichment_providers(db)

        # Step 1: Verify cost-ordered BYOK provider list & secret red line
        prov_resp = client.get("/api/enrichment/providers")
        assert prov_resp.status_code == 200
        providers = prov_resp.json()
        print("\n[1/7] Cost-Ordered BYOK Providers:")
        for i, p in enumerate(providers):
            print(
                f"  Tier {i}: {p['provider_key']:<20} cost=${p['cost_per_lookup_usd']:.4f} "
                f"mode={p['billing_mode']:<17} env={p['api_key_env_var'] or 'FREE'} "
                f"has_key={p['has_api_key']} mock={p['mock_mode']}"
            )
        assert [p["cost_per_lookup_usd"] for p in providers] == sorted(p["cost_per_lookup_usd"] for p in providers)

        # Step 2: Gate test — ICP 76 < 80 skips auto waterfall ($0.00)
        low_lead, _ = _create_role_lead(
            db,
            company="Midwest Standard Retail",
            domain="waterfall-low76-v31smoke.example.com",
            icp_score=76,
            role_email="info@waterfall-low76-v31smoke.example.com",
        )
        low_res = run_waterfall_for_lead(db, low_lead, verifier_client=verifier, manual_trigger=False)
        assert not low_res.triggered and low_res.total_billed_cost_usd == 0.0
        print(f"\n[2/7] Auto-Gate Skip (ICP 76 < 80): triggered={low_res.triggered}, reason={low_res.skip_reason}, cost=$0.0000")

        # Step 3: High-ICP 88 role-only lead -> Tier 0 MISS -> Tier 1 Hunter catch-all reject ($0.01)
        #         -> Tier 2 Apollo verified hit ($0.025) -> short-circuit (Prospeo skipped!)
        wf_lead1, info_ev = _create_role_lead(
            db,
            company="Apex Industrial Distribution LLC",
            domain="waterfall-v31smoke.example.com",
            icp_score=88,
            role_email="info@waterfall-v31smoke.example.com",
        )
        wf_res1 = run_waterfall_for_lead(db, wf_lead1, verifier_client=verifier, manual_trigger=False)
        assert wf_res1.matched and wf_res1.winning_provider == "apollo"
        assert [s.provider_key for s in wf_res1.steps] == ["website_team_crawl", "hunter", "apollo"]
        print(f"\n[3/7] Waterfall Execution Trace for {wf_lead1.company_name} (ICP={wf_lead1.icp_score}):")
        for s in wf_res1.steps:
            print(
                f"  -> {s.provider_key:<20} outcome={s.outcome:<25} cache_hit={str(s.cache_hit):<5} "
                f"cost=${s.billed_cost_usd:.4f} email={s.returned_email or '-'} | {s.detail}"
            )
        print(
            f"  [WINNER] {wf_res1.matched_contact['full_name']} ({wf_res1.matched_contact['job_title']}) "
            f"<{wf_res1.matched_contact['email']}> | Total=${wf_res1.total_billed_cost_usd:.4f} (Prospeo short-circuited!)"
        )

        # Step 4: No-Double-Purchase 90-day Cache on 2nd lead sharing same domain ($0.00!)
        wf_lead2, _ = _create_role_lead(
            db,
            company="Apex Industrial Distribution - East Branch",
            domain="waterfall-v31smoke.example.com",
            icp_score=85,
            role_email="sales@waterfall-v31smoke.example.com",
        )
        wf_res2 = run_waterfall_for_lead(db, wf_lead2, verifier_client=verifier, manual_trigger=False)
        assert wf_res2.matched and wf_res2.total_billed_cost_usd == 0.0
        assert all(s.cache_hit for s in wf_res2.steps)
        print(f"\n[4/7] No-Double-Purchase Cache Reuse ({wf_lead2.company_name}):")
        for s in wf_res2.steps:
            print(
                f"  -> {s.provider_key:<20} outcome={s.outcome:<25} cache_hit={str(s.cache_hit):<5} "
                f"cost=${s.billed_cost_usd:.4f} email={s.returned_email or '-'}"
            )

        # Step 5: Tier 0 Free hit + Catch-All No-Prefix-Guess red line
        t0_lead, _ = _create_role_lead(
            db,
            company="Summit Equipment Wholesale",
            domain="tier0hit-v31smoke.example.com",
            icp_score=90,
            role_email="info@tier0hit-v31smoke.example.com",
        )
        t0_res = run_waterfall_for_lead(db, t0_lead, verifier_client=verifier, manual_trigger=False)
        assert t0_res.matched and t0_res.winning_provider == "website_team_crawl" and t0_res.total_billed_cost_usd == 0.0

        ca_lead, _ = _create_role_lead(
            db,
            company="CatchAll Parts Group",
            domain="catchall.v31smoke.example.com",
            icp_score=91,
            role_email=None,
        )
        ca_res = run_waterfall_for_lead(db, ca_lead, verifier_client=verifier, manual_trigger=False)
        assert not ca_res.matched
        assert ca_res.steps[0].raw_summary.get("catch_all_guess_skipped") is True
        print(
            f"\n[5/7] Tier 0 Free Hit & Catch-All Guard:\n"
            f"  -> Tier 0 Free Hit: {t0_res.matched_contact['full_name']} <{t0_res.matched_contact['email']}> (cost=$0.0000)\n"
            f"  -> Catch-All Guard: domain={ca_res.normalized_domain}, catch_all_guess_skipped=True, matched=False"
        )

        # Step 6: Mailer dry-run prefers decision-maker email over info@ and substitutes {{contact_first_name}}
        acct = SendingAccount(
            label="V3.1 Smoke Sender",
            from_name="Alex Export",
            email="smoke-v31@outreach.example.com",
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
        seq = EmailSequence(
            name="V3.1 Smoke Decision-Maker Sequence",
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
        db.add_all([acct, seq])
        db.flush()

        assert info_ev is not None
        log = EmailLog(
            lead_id=wf_lead1.id,
            email_verification_id=info_ev.id,
            sequence_id=seq.id,
            step_number=1,
            recipient_email=info_ev.email,  # Initially queued for info@
            subject="Wholesale inquiry for Apex Industrial Distribution LLC",
            body_text="Hi {{contact_first_name}} ({{contact_title}}), sharing our factory catalog.",
            scheduled_at=dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=1),
            status=EmailLogStatus.QUEUED.value,
        )
        db.add(log)
        db.commit()

        dispatch = send_single_email_log(db, log, dry_run=True, ignore_timezone_window=True)
        db.refresh(log)
        assert dispatch.status == EmailLogStatus.SENT.value
        assert log.recipient_email == "michael.brooks@waterfall-v31smoke.example.com"
        assert "Hi Michael (Purchasing Manager)" in log.body_text
        print(
            f"\n[6/7] Mailer Dry-Run Decision-Maker Preference:\n"
            f"  -> Upgraded queued recipient: info@ -> {log.recipient_email}\n"
            f"  -> Rendered greeting: {log.body_text.splitlines()[0]}\n"
            f"  -> Status={log.status} Message-ID={log.message_id}"
        )

        # Step 7: Per-provider cost ledger summary via API
        cost_resp = client.get("/api/enrichment/costs?days=30")
        assert cost_resp.status_code == 200
        costs = cost_resp.json()
        print("\n[7/7] Per-Provider Cost Ledger Summary (GET /api/enrichment/costs?days=30):")
        print(
            f"  Today Spend: ${costs['today_spend_usd']:.4f} / ${costs['daily_budget_usd']:.2f}  |  "
            f"Month Spend: ${costs['month_spend_usd']:.4f} / ${costs['monthly_budget_usd']:.2f}  |  "
            f"Cache Saved: {costs['total_cache_hits_saved']} hits (${costs['total_cache_savings_usd']:.4f})  |  "
            f"Overall CPA: {('$' + format(costs['overall_cost_per_verified_contact_usd'], '.4f')) if costs['overall_cost_per_verified_contact_usd'] is not None else 'N/A'}"
        )
        print(f"  {'Provider':<20} {'Lookups':>7} {'Paid':>5} {'CacheHit':>8} {'Verified':>8} {'HitRate':>8} {'Spend':>9} {'CPA':>9}")
        for row in costs["providers"]:
            cpa_str = f"${row['cost_per_verified_contact_usd']:.4f}" if row["cost_per_verified_contact_usd"] is not None else "—"
            print(
                f"  {row['provider_key']:<20} {row['total_lookups']:>7} {row['paid_lookups']:>5} "
                f"{row['cache_hits_saved']:>8} {row['verified_hits']:>8} {row['verified_hit_rate']:>7.1f}% "
                f"${row['total_spend_usd']:>8.4f} {cpa_str:>9}"
            )

        print("\nALL V3.1 SMOKE TEST CHECKS PASSED!")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
