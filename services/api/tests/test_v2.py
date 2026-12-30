"""V2.0 automated tests: ICP 0-100 scoring gate, manual override, and IMAP AI 4-category reply triage + drafts."""

from __future__ import annotations

import datetime as dt
import uuid
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from api.main import app
from b2b_core.database import SessionLocal
from b2b_core.enums import (
    AccountHealthStatus,
    DraftStatus,
    EmailLogStatus,
    EmailVerificationStatus,
    IntentLevel,
    LeadStatus,
    ReplyCategory,
    SuppressionReason,
)
from b2b_core.models import (
    AIEnrichment,
    EmailLog,
    EmailReply,
    EmailVerification,
    Lead,
    SendingAccount,
    SuppressionEntry,
)
from enricher.pipeline import enrich_lead
from enricher.verifier_client import VerificationResult, parse_verification_result
from mailer.dispatcher import send_single_email_log


class SpyVerifierClient:
    """Tracks every call to verify_batch so we can prove SKIP_VERIFY_ON_LOW_FIT saves SMTP calls."""

    def __init__(self) -> None:
        self.calls: list[list[str]] = []

    def verify_batch(self, emails: list[str]) -> list[VerificationResult]:
        self.calls.append(list(emails))
        out: list[VerificationResult] = []
        for email in emails:
            out.append(
                parse_verification_result(
                    {
                        "email": email,
                        "syntax_valid": True,
                        "has_mx_records": True,
                        "mx_records": ["mx1.example.com"],
                        "is_disposable": False,
                        "is_role_account": email.startswith(("sales@", "info@")),
                        "is_catch_all": False,
                        "smtp_reachable": True,
                        "smtp_deliverable": True,
                        "smtp_response": "mock: 250 OK",
                        "mocked": True,
                        "status": "VALID",
                    }
                )
            )
        return out


@pytest.fixture()
def client():
    return TestClient(app)


@pytest.fixture()
def v2_db():
    db = SessionLocal()
    tracked_leads: list[uuid.UUID] = []
    tracked_accounts: list[uuid.UUID] = []
    tracked_suppressions: list[uuid.UUID] = []
    try:
        yield db, tracked_leads, tracked_accounts, tracked_suppressions
    finally:
        for sid in tracked_suppressions:
            obj = db.get(SuppressionEntry, sid)
            if obj:
                db.delete(obj)
        for lid in tracked_leads:
            obj = db.get(Lead, lid)
            if obj:
                db.delete(obj)
        for aid in tracked_accounts:
            obj = db.get(SendingAccount, aid)
            if obj:
                db.delete(obj)
        db.commit()
        db.close()


def _seed_contacted_lead_with_followup(db, tracked_leads, tracked_accounts, name: str, domain_prefix: str, tz: str = "America/Chicago"):
    suffix = uuid.uuid4().hex[:6]
    email = f"buyer@{domain_prefix}-{suffix}.example.com"
    acct = SendingAccount(
        label=f"V2 Acct {suffix}",
        from_name="Alex Chen",
        email=f"alex-{suffix}@sub-v2.example.com",
        smtp_host="smtp.example.com",
        smtp_username=f"alex-{suffix}@sub-v2.example.com",
        smtp_password="secret",
        imap_host="imap.example.com",
        imap_username=f"alex-{suffix}@sub-v2.example.com",
        imap_password="secret",
        daily_limit=40,
        health_status=AccountHealthStatus.HEALTHY.value,
        is_active=True,
    )
    lead = Lead(
        company_name=name,
        website_url=f"https://{domain_prefix}-{suffix}.example.com",
        timezone=tz,
        status=LeadStatus.CONTACTED.value,
        icp_score=88,
        primary_email=email,
    )
    db.add_all([acct, lead])
    db.flush()
    tracked_accounts.append(acct.id)
    tracked_leads.append(lead.id)

    ev = EmailVerification(
        lead_id=lead.id,
        email=email,
        syntax_valid=True,
        has_mx_records=True,
        is_disposable=False,
        is_catch_all=False,
        smtp_reachable=True,
        smtp_deliverable=True,
        mocked=True,
        status=EmailVerificationStatus.VALID.value,
    )
    ai = AIEnrichment(
        lead_id=lead.id,
        company_type="Regional Distributor",
        main_products=["Commercial Solar Panels"],
        icp_score=88,
        icp_passed=True,
        icp_reason="Strong wholesale distributor fit.",
        icebreaker=f"Noticed {name}'s wholesale catalog.",
        llm_model="mock-llm",
    )
    db.add_all([ev, ai])
    db.flush()

    now = dt.datetime.now(dt.timezone.utc)
    sent_log = EmailLog(
        lead_id=lead.id,
        email_verification_id=ev.id,
        sending_account_id=acct.id,
        step_number=1,
        recipient_email=email,
        subject=f"Wholesale inquiry for {name}",
        body_text="Initial outreach body",
        scheduled_at=now - dt.timedelta(hours=2),
        sent_at=now - dt.timedelta(hours=2),
        status=EmailLogStatus.SENT.value,
        message_id=f"<orig-{suffix}@sub-v2.example.com>",
    )
    followup_log = EmailLog(
        lead_id=lead.id,
        email_verification_id=ev.id,
        step_number=2,
        recipient_email=email,
        subject=f"Re: Wholesale inquiry for {name}",
        body_text="Follow-up body",
        scheduled_at=now + dt.timedelta(days=2),
        status=EmailLogStatus.QUEUED.value,
    )
    db.add_all([sent_log, followup_log])
    db.commit()
    return lead, acct, sent_log, followup_log


def test_v2_icp_high_fit_pass_low_fit_block_and_manual_override(client: TestClient, v2_db):
    db, tracked_leads, tracked_accounts, _ = v2_db

    # 1. Verify GET/PUT /api/config/icp works
    cfg_resp = client.get("/api/config/icp")
    assert cfg_resp.status_code == 200
    assert cfg_resp.json()["min_score"] == 75

    # 2. High-fit B2B wholesale distributor passes ICP >= 75, generates icebreaker, runs verifier
    high_lead = Lead(
        company_name="Apex Auto Wholesale Distributors",
        category="Automotive parts wholesaler",
        website_url="https://apex-auto-wholesale.example.com",
        status=LeadStatus.SCRAPED.value,
    )
    db.add(high_lead)
    db.commit()
    tracked_leads.append(high_lead.id)

    spy_high = SpyVerifierClient()
    high_summary = enrich_lead(
        db=db,
        lead=high_lead,
        verifier_client=spy_high,
        mock_llm=True,
        prefer_crawl4ai=False,
        skip_verify_on_low_fit=True,
    )
    assert high_summary.icp_score >= 85
    assert high_summary.icp_passed is True
    assert high_summary.skipped_verification is False
    assert len(spy_high.calls) == 1
    assert high_summary.lead_status == LeadStatus.VERIFIED.value
    assert high_summary.icebreaker != ""

    # 3. Low-fit personal blog scores 35 < 75 -> LOW_FIT, empty icebreaker, skips Go verifier completely!
    low_lead = Lead(
        company_name="Jane's Personal Travel Blog",
        category="Personal blog",
        website_url="https://personal-blog.example.com",
        status=LeadStatus.SCRAPED.value,
    )
    db.add(low_lead)
    db.commit()
    tracked_leads.append(low_lead.id)

    spy_low = SpyVerifierClient()
    low_summary = enrich_lead(
        db=db,
        lead=low_lead,
        verifier_client=spy_low,
        mock_llm=True,
        prefer_crawl4ai=False,
        skip_verify_on_low_fit=True,
    )
    assert low_summary.icp_score == 35
    assert low_summary.icp_passed is False
    assert low_summary.skipped_verification is True
    assert len(spy_low.calls) == 0  # Zero SMTP verification calls made!
    assert low_summary.lead_status == LeadStatus.LOW_FIT.value
    assert low_summary.icebreaker == ""

    # 4. Mailer hard gate refuses to send to LOW_FIT lead even if a VALID EmailVerification exists
    acct = SendingAccount(
        label="V2 Gate Acct",
        from_name="Alex",
        email=f"gate-{uuid.uuid4().hex[:6]}@sub-v2.example.com",
        smtp_host="smtp.example.com",
        smtp_username="gate@sub-v2.example.com",
        smtp_password="secret",
        imap_host="imap.example.com",
        imap_username="gate@sub-v2.example.com",
        imap_password="secret",
        daily_limit=40,
    )
    low_ev = EmailVerification(
        lead_id=low_lead.id,
        email="hello@personal-blog.example.com",
        syntax_valid=True,
        has_mx_records=True,
        is_disposable=False,
        is_catch_all=False,
        smtp_reachable=True,
        smtp_deliverable=True,
        mocked=True,
        status=EmailVerificationStatus.VALID.value,
    )
    db.add_all([acct, low_ev])
    db.flush()
    tracked_accounts.append(acct.id)

    blocked_log = EmailLog(
        lead_id=low_lead.id,
        email_verification_id=low_ev.id,
        step_number=1,
        recipient_email=low_ev.email,
        subject="Should be blocked by V2 ICP gate",
        body_text="Body",
        scheduled_at=dt.datetime.now(dt.timezone.utc) - dt.timedelta(seconds=5),
    )
    db.add(blocked_log)
    db.commit()

    blocked_outcome = send_single_email_log(db, blocked_log, dry_run=True, ignore_timezone_window=True)
    assert blocked_outcome.status == EmailLogStatus.CANCELLED.value
    assert "icp_low_fit_blocked" in blocked_outcome.detail

    # 5. Human manual override admits the lead and allows sending!
    ov_resp = client.post(f"/api/leads/{low_lead.id}/override-icp")
    assert ov_resp.status_code == 200
    assert ov_resp.json()["icp_override"] is True
    assert ov_resp.json()["status"] == LeadStatus.VERIFIED.value
    db.expire_all()

    allowed_log = EmailLog(
        lead_id=low_lead.id,
        email_verification_id=low_ev.id,
        step_number=1,
        recipient_email=low_ev.email,
        subject="Now allowed after manual override",
        body_text="Body",
        scheduled_at=dt.datetime.now(dt.timezone.utc) - dt.timedelta(seconds=5),
    )
    db.add(allowed_log)
    db.commit()

    allowed_outcome = send_single_email_log(db, allowed_log, dry_run=True, ignore_timezone_window=True)
    assert allowed_outcome.status == EmailLogStatus.SENT.value


def test_v2_interested_reply_draft_edit_and_human_approve_send(client: TestClient, v2_db):
    db, tracked_leads, tracked_accounts, _ = v2_db
    lead, acct, sent_log, followup_log = _seed_contacted_lead_with_followup(
        db, tracked_leads, tracked_accounts, "Solar Interest Co", "solar-int"
    )

    sim = client.post(
        "/api/dev/simulate-reply",
        json={
            "lead_id": str(lead.id),
            "body_text": (
                "Hi Alex, thanks for reaching out! Please send your latest wholesale catalog, MOQ, and sample terms.\n\n"
                "> On Tue, Alex wrote:\n> Initial outreach body"
            ),
        },
    )
    assert sim.status_code == 200, sim.text
    res = sim.json()
    assert res["ai_category"] == ReplyCategory.INTERESTED.value
    assert res["lead_status"] == LeadStatus.REPLIED.value
    assert res["intent_level"] == IntentLevel.HIGH_INTENT.value
    assert res["draft_status"] == DraftStatus.PENDING.value
    assert res["cancelled_followups"] == 1

    reply_id = res["reply_id"]
    # Verify Step 2 follow-up was cancelled & reply body cleaned quoted lines
    db.expire_all()
    assert db.get(EmailLog, followup_log.id).status == EmailLogStatus.CANCELLED.value
    reply_row = db.get(EmailReply, uuid.UUID(reply_id))
    assert "> On Tue" not in reply_row.body_text

    # Human edits the draft before approving
    patch = client.patch(
        f"/api/replies/{reply_id}/draft",
        json={"draft_body": "Hi team, attached is our 2027 catalog. MOQ is 50 units — FOB pricing $112/unit."},
    )
    assert patch.status_code == 200
    assert patch.json()["draft_status"] == DraftStatus.PENDING.value

    # Human approves & sends (Dry-run), strictly reusing original sending_account + threading headers
    approved = client.post(f"/api/replies/{reply_id}/approve-send?dry_run=true")
    assert approved.status_code == 200, approved.text
    app_data = approved.json()
    assert app_data["draft_status"] == DraftStatus.APPROVED_SENT.value
    assert app_data["sending_account_email"] == acct.email
    assert app_data["in_reply_to"] == reply_row.message_id
    assert sent_log.message_id in app_data["references"]


def test_v2_objection_reply_generates_placeholder_draft_and_can_discard(client: TestClient, v2_db):
    db, tracked_leads, tracked_accounts, _ = v2_db
    lead, _, _, followup_log = _seed_contacted_lead_with_followup(
        db, tracked_leads, tracked_accounts, "Objection Buyer Co", "obj-co"
    )

    sim = client.post(
        "/api/dev/simulate-reply",
        json={
            "lead_id": str(lead.id),
            "body_text": "Thanks, we already have a supplier in Shenzhen and your units look too expensive for our market.",
        },
    )
    assert sim.status_code == 200, sim.text
    res = sim.json()
    assert res["ai_category"] == ReplyCategory.OBJECTION.value
    assert res["lead_status"] == LeadStatus.REPLIED.value
    assert res["draft_status"] == DraftStatus.PENDING.value
    assert res["cancelled_followups"] == 1

    replies = client.get(f"/api/replies?lead_id={lead.id}").json()
    assert len(replies) == 1
    assert "[请补充当前阶梯报价]" in (replies[0]["draft_body"] or "")

    # Discard draft via PATCH
    disc = client.patch(f"/api/replies/{res['reply_id']}/draft", json={"discard": True})
    assert disc.status_code == 200
    assert disc.json()["draft_status"] == DraftStatus.DISCARDED.value
    db.expire_all()
    assert db.get(EmailLog, followup_log.id).status == EmailLogStatus.CANCELLED.value


def test_v2_ooo_reschedules_in_local_window_and_enforces_max_2_cap(client: TestClient, v2_db):
    db, tracked_leads, tracked_accounts, _ = v2_db
    lead, _, _, followup_log = _seed_contacted_lead_with_followup(
        db, tracked_leads, tracked_accounts, "OOO Prospect GmbH", "ooo-gmbh", tz="Europe/Berlin"
    )

    # 1st OOO with explicit return date
    sim1 = client.post(
        "/api/dev/simulate-reply",
        json={
            "lead_id": str(lead.id),
            "subject": "Automatic reply: Out of Office",
            "body_text": "I am currently out of office on annual leave and returning on 2027-01-12 with limited access to email.",
        },
    )
    assert sim1.status_code == 200, sim1.text
    r1 = sim1.json()
    assert r1["ai_category"] == ReplyCategory.OOO.value
    assert r1["action"] == "ooo_rescheduled"
    assert r1["lead_status"] == LeadStatus.CONTACTED.value  # MUST NOT mark REPLIED!
    assert r1["cancelled_followups"] == 0  # MUST NOT cancel follow-ups!
    assert r1["ooo_return_date"] == "2027-01-12"
    assert r1["ooo_reschedule_count"] == 1
    assert r1["draft_status"] == DraftStatus.NOT_NEEDED.value

    db.expire_all()
    qlog = db.get(EmailLog, followup_log.id)
    assert qlog.status == EmailLogStatus.QUEUED.value
    local_sched = qlog.scheduled_at.astimezone(ZoneInfo("Europe/Berlin"))
    assert local_sched.weekday() < 5
    assert dt.time(8, 30) <= local_sched.time() <= dt.time(11, 30)
    assert local_sched.date() >= dt.date(2027, 1, 13)

    # Dispatcher respects snooze_until and defers instead of sending or cancelling
    snoozed_outcome = send_single_email_log(db, qlog, dry_run=True, ignore_timezone_window=True)
    assert snoozed_outcome.status == EmailLogStatus.QUEUED.value
    assert "deferred:snoozed_until" in snoozed_outcome.detail

    # 2nd OOO without return date -> defaults +3d, count=2
    sim2 = client.post(
        "/api/dev/simulate-reply",
        json={
            "lead_id": str(lead.id),
            "subject": "Auto-Reply: Away",
            "body_text": "Thank you for your email. I am away from the office this week.",
        },
    )
    assert sim2.status_code == 200
    assert sim2.json()["ooo_reschedule_count"] == 2
    assert sim2.json()["action"] == "ooo_rescheduled"

    # 3rd OOO -> hits max limit (2/2), stops auto-rescheduling and flags manual review!
    sim3 = client.post(
        "/api/dev/simulate-reply",
        json={
            "lead_id": str(lead.id),
            "subject": "Auto-Reply: Still Away",
            "body_text": "Still out of office on extended leave.",
        },
    )
    assert sim3.status_code == 200
    r3 = sim3.json()
    assert r3["action"] == "ooo_max_limit_manual_review"
    assert r3["needs_manual_review"] is True
    assert r3["ooo_reschedule_count"] == 2


def test_v2_unsubscribe_auto_suppresses_disqualifies_and_cancels_followups(client: TestClient, v2_db):
    db, tracked_leads, tracked_accounts, tracked_suppressions = v2_db
    lead, _, _, followup_log = _seed_contacted_lead_with_followup(
        db, tracked_leads, tracked_accounts, "OptOut Corp", "optout"
    )

    sim = client.post(
        "/api/dev/simulate-reply",
        json={
            "lead_id": str(lead.id),
            "body_text": "Please unsubscribe me and remove my email from your list. Do not contact again.",
        },
    )
    assert sim.status_code == 200, sim.text
    res = sim.json()
    assert res["ai_category"] == ReplyCategory.UNSUBSCRIBE.value
    assert res["lead_status"] == LeadStatus.DISQUALIFIED.value
    assert res["draft_status"] == DraftStatus.NOT_NEEDED.value
    assert res["cancelled_followups"] == 1

    db.expire_all()
    assert db.get(EmailLog, followup_log.id).status == EmailLogStatus.CANCELLED.value
    sup = db.execute(
        select(SuppressionEntry).where(SuppressionEntry.email == lead.primary_email)
    ).scalar_one_or_none()
    assert sup is not None
    assert sup.reason == SuppressionReason.UNSUBSCRIBED.value
    tracked_suppressions.append(sup.id)

    # Verify V2 dashboard metrics expose replies_by_category, low_fit_count, icp_pass_rate, pending_drafts_count
    dash = client.get("/api/dashboard/stats").json()
    assert "low_fit_count" in dash
    assert "icp_pass_rate" in dash
    assert "pending_drafts_count" in dash
    assert dash["replies_by_category"]["UNSUBSCRIBE"] >= 1
