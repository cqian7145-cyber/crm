"""Phase 3 automated tests covering Gosom dedup/timezone, blacklist, 7-day domain cap, circuit breaker, IMAP, Typebot webhook & dry-run rotation."""

from __future__ import annotations

import datetime as dt
import pathlib
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from api.main import app
from b2b_core.config import get_settings
from b2b_core.database import SessionLocal
from b2b_core.enums import (
    AccountHealthStatus,
    EmailLogStatus,
    EmailVerificationStatus,
    IntentLevel,
    LeadStatus,
    SequenceStatus,
    SuppressionReason,
)
from b2b_core.models import (
    AIEnrichment,
    EmailLog,
    EmailSequence,
    EmailVerification,
    Lead,
    SendingAccount,
    SuppressionEntry,
    SurveyResponse,
)
from mailer.dispatcher import run_dispatch_cycle, send_single_email_log
from mailer.guards import (
    add_to_suppression_list,
    is_within_sending_window,
    record_account_send_error,
)
from mailer.imap_listener import IncomingEmailEvent, process_incoming_message

SAMPLE_CSV_PATH = pathlib.Path(__file__).resolve().parents[3] / "infra" / "samples" / "gosom_sample.csv"


@pytest.fixture()
def client():
    return TestClient(app)


@pytest.fixture()
def clean_db():
    """Provide a session and clean up any test records created during the test."""
    db = SessionLocal()
    tracked_leads: list[uuid.UUID] = []
    tracked_accounts: list[uuid.UUID] = []
    tracked_sequences: list[uuid.UUID] = []
    tracked_suppressions: list[uuid.UUID] = []
    try:
        yield db, tracked_leads, tracked_accounts, tracked_sequences, tracked_suppressions
    finally:
        for sid in tracked_suppressions:
            obj = db.get(SuppressionEntry, sid)
            if obj:
                db.delete(obj)
        for lid in tracked_leads:
            obj = db.get(Lead, lid)
            if obj:
                db.delete(obj)
        for seq_id in tracked_sequences:
            obj = db.get(EmailSequence, seq_id)
            if obj:
                db.delete(obj)
        for aid in tracked_accounts:
            obj = db.get(SendingAccount, aid)
            if obj:
                db.delete(obj)
        db.commit()
        db.close()


def _create_verified_lead(db, tracked_leads, company: str, email: str, tz: str = "America/Chicago"):
    lead = Lead(
        company_name=company,
        website_url=f"https://{email.split('@')[1]}",
        timezone=tz,
        status=LeadStatus.VERIFIED.value,
        primary_email=email,
    )
    db.add(lead)
    db.flush()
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
        main_products=["Commercial Equipment"],
        icebreaker=f"Impressed by {company}'s local footprint.",
        llm_model="mock-llm",
    )
    db.add_all([ev, ai])
    db.commit()
    return lead, ev


def _create_sending_account(db, tracked_accounts, label: str, email: str, daily_limit: int = 40):
    acct = SendingAccount(
        label=label,
        from_name="Alex Chen",
        email=email,
        smtp_host="smtp.example.com",
        smtp_username=email,
        smtp_password="secret",
        imap_host="imap.example.com",
        imap_username=email,
        imap_password="secret",
        daily_limit=daily_limit,
        health_status=AccountHealthStatus.HEALTHY.value,
        is_active=True,
    )
    db.add(acct)
    db.commit()
    tracked_accounts.append(acct.id)
    return acct


def test_gosom_csv_import_dedup_and_timezone(client: TestClient, clean_db):
    db, tracked_leads, *_ = clean_db
    # Ensure clean slate for sample domains before test
    db.execute(delete(Lead).where(Lead.google_place_id.in_(["10001", "10002", "10003"])))
    db.execute(delete(Lead).where(Lead.website_url.ilike("%sunpeaksolar.example.com%")))
    db.commit()

    csv_bytes = SAMPLE_CSV_PATH.read_bytes()
    resp1 = client.post(
        "/api/leads/import-gosom",
        files={"file": ("gosom_sample.csv", csv_bytes, "text/csv")},
    )
    assert resp1.status_code == 200, resp1.text
    data1 = resp1.json()
    assert data1["total_rows"] == 3
    assert data1["imported"] == 3
    assert data1["skipped_duplicates"] == 0
    for lid in data1["lead_ids"]:
        tracked_leads.append(uuid.UUID(lid))

    # Re-importing the exact same CSV must deduplicate all 3 rows
    resp2 = client.post(
        "/api/leads/import-gosom",
        files={"file": ("gosom_sample.csv", csv_bytes, "text/csv")},
    )
    assert resp2.status_code == 200
    data2 = resp2.json()
    assert data2["imported"] == 0
    assert data2["skipped_duplicates"] == 3

    # Verify offline timezonefinder resolved Austin, Munich, Melbourne accurately
    leads = db.execute(select(Lead).where(Lead.id.in_(tracked_leads))).scalars().all()
    tz_by_name = {l.company_name: l.timezone for l in leads}
    assert tz_by_name["SunPeak Solar Distributors LLC"] == "America/Chicago"
    assert tz_by_name["AlpenPfote Pet Boutique GmbH"] == "Europe/Berlin"
    assert tz_by_name["Southern Cross Coffee Roasters"] == "Australia/Melbourne"


def test_timezone_window_enforces_weekday_0830_to_1130():
    # Wednesday 2026-12-30 15:00 UTC == 09:00 America/Chicago (inside 08:30-11:30)
    wed_morning = dt.datetime(2026, 12, 30, 15, 0, tzinfo=dt.timezone.utc)
    ok, _ = is_within_sending_window("America/Chicago", now_utc=wed_morning, ignore_window=False)
    assert ok is True

    # Wednesday 2026-12-30 22:00 UTC == 16:00 America/Chicago (outside window)
    wed_afternoon = dt.datetime(2026, 12, 30, 22, 0, tzinfo=dt.timezone.utc)
    ok2, reason2 = is_within_sending_window("America/Chicago", now_utc=wed_afternoon, ignore_window=False)
    assert ok2 is False and "outside_window" in reason2

    # Saturday 2027-01-02 15:00 UTC == Saturday 09:00 America/Chicago (weekend -> blocked)
    sat_morning = dt.datetime(2027, 1, 2, 15, 0, tzinfo=dt.timezone.utc)
    ok3, _ = is_within_sending_window("America/Chicago", now_utc=sat_morning, ignore_window=False)
    assert ok3 is False

    # IGNORE_TIMEZONE_WINDOW=true bypasses window
    ok4, _ = is_within_sending_window("America/Chicago", now_utc=sat_morning, ignore_window=True)
    assert ok4 is True


def test_suppression_list_blocks_email_and_domain(clean_db):
    db, tracked_leads, tracked_accounts, _, tracked_suppressions = clean_db
    domain = f"blocked-{uuid.uuid4().hex[:6]}.example.com"
    acct = _create_sending_account(db, tracked_accounts, "Sub A", f"a-{uuid.uuid4().hex[:6]}@sub.example.com")
    lead, ev = _create_verified_lead(db, tracked_leads, "Blocked Co", f"ceo@{domain}")

    entry = add_to_suppression_list(db, reason=SuppressionReason.MANUAL_DNC.value, domain=domain)
    db.commit()
    tracked_suppressions.append(entry.id)

    log = EmailLog(
        lead_id=lead.id,
        email_verification_id=ev.id,
        step_number=1,
        recipient_email=ev.email,
        subject="Hello",
        body_text="Test",
        scheduled_at=dt.datetime.now(dt.timezone.utc) - dt.timedelta(seconds=5),
    )
    db.add(log)
    db.commit()

    outcome = send_single_email_log(db, log, dry_run=True, ignore_timezone_window=True)
    assert outcome.status == EmailLogStatus.CANCELLED.value
    assert "suppressed:MANUAL_DNC" in outcome.detail
    db.refresh(acct)
    assert acct.sent_today == 0


def test_same_domain_7day_cap_limits_to_two_people(clean_db):
    db, tracked_leads, tracked_accounts, _, _ = clean_db
    domain = f"cap7d-{uuid.uuid4().hex[:6]}.example.com"
    _create_sending_account(db, tracked_accounts, "Sub Cap", f"cap-{uuid.uuid4().hex[:6]}@sub.example.com")

    leads_evs = [
        _create_verified_lead(db, tracked_leads, f"Cap Co Person {i}", f"person{i}@{domain}")
        for i in range(1, 4)
    ]

    outcomes = []
    for lead, ev in leads_evs:
        log = EmailLog(
            lead_id=lead.id,
            email_verification_id=ev.id,
            step_number=1,
            recipient_email=ev.email,
            subject="Hi",
            body_text="Body",
            scheduled_at=dt.datetime.now(dt.timezone.utc) - dt.timedelta(seconds=5),
        )
        db.add(log)
        db.commit()
        outcomes.append(send_single_email_log(db, log, dry_run=True, ignore_timezone_window=True))

        if len(outcomes) <= 2:
            assert log.status == "SIMULATED" and log.sent_at is None
            # Seed confirmed history explicitly for the domain cap test.
            log.status = "SENT"
            log.sent_at = dt.datetime.now(dt.timezone.utc)
            log.simulated_at = None
            db.commit()

    assert outcomes[0].status == "SIMULATED"
    assert outcomes[1].status == "SIMULATED"
    assert outcomes[2].status == EmailLogStatus.CANCELLED.value
    assert "domain_7d_cap_reached" in outcomes[2].detail


def test_circuit_breaker_trips_on_3_consecutive_errors_and_resets_via_api(client: TestClient, clean_db, monkeypatch):
    monkeypatch.setattr("mailer.dispatcher._is_dry_run", lambda *_: False)
    monkeypatch.setattr("mailer.dispatcher.policy.allow_delivery", lambda *_: None)
    db, tracked_leads, tracked_accounts, _, _ = clean_db
    acct = _create_sending_account(db, tracked_accounts, "Fragile Sub", f"fragile-{uuid.uuid4().hex[:6]}@sub.example.com")

    def failing_smtp(_account, _log, _mid):
        raise RuntimeError("SMTP 421 Temporary failure")

    for i in range(3):
        lead, ev = _create_verified_lead(
            db, tracked_leads, f"Err Co {i}", f"buyer@{uuid.uuid4().hex[:6]}.example.com"
        )
        log = EmailLog(
            lead_id=lead.id,
            email_verification_id=ev.id,
            step_number=1,
            recipient_email=ev.email,
            subject="Hi",
            body_text="Body",
            scheduled_at=dt.datetime.now(dt.timezone.utc) - dt.timedelta(seconds=5),
        )
        db.add(log)
        db.commit()
        send_single_email_log(
            db, log, dry_run=False, ignore_timezone_window=True, smtp_sender=failing_smtp
        )
        assert log.status == "UNKNOWN" and log.sent_at is None
        with pytest.raises(ValueError, match="no longer pending"):
            send_single_email_log(db, log, smtp_sender=failing_smtp)
        db.rollback()

    db.refresh(acct)
    assert acct.consecutive_errors == 3
    assert acct.health_status == AccountHealthStatus.PAUSED_ERROR.value

    # Dashboard reports circuit breaker alert
    dash = client.get("/api/dashboard/stats").json()
    assert dash["circuit_breaker_alerts_count"] >= 1

    # Reset via API restores HEALTHY
    reset = client.post(f"/api/sending-accounts/{acct.id}/reset-circuit-breaker")
    assert reset.status_code == 200
    assert reset.json()["health_status"] == AccountHealthStatus.HEALTHY.value
    assert reset.json()["consecutive_errors"] == 0


def test_dry_run_inbox_rotation_and_typebot_webhook_cancels_followups(client: TestClient, clean_db):
    db, tracked_leads, tracked_accounts, tracked_sequences, _ = clean_db
    acct1 = _create_sending_account(db, tracked_accounts, "Rot 1", f"rot1-{uuid.uuid4().hex[:6]}@sub1.example.com")
    acct2 = _create_sending_account(db, tracked_accounts, "Rot 2", f"rot2-{uuid.uuid4().hex[:6]}@sub2.example.com")

    lead1, _ = _create_verified_lead(db, tracked_leads, "Solar Alpha", f"buy@{uuid.uuid4().hex[:6]}.example.com")
    lead2, _ = _create_verified_lead(db, tracked_leads, "Solar Beta", f"buy@{uuid.uuid4().hex[:6]}.example.com")

    # Create active 2-step sequence via API
    seq_resp = client.post(
        "/api/sequences",
        json={
            "name": "Phase3 Test Sequence",
            "steps": [
                {
                    "step_number": 1,
                    "delay_days": 0,
                    "subject_template": "Wholesale inquiry for {{company_name}}",
                    "body_template": "{{icebreaker}}\n\nQuick 60s survey: {{survey_link}}",
                },
                {
                    "step_number": 2,
                    "delay_days": 3,
                    "subject_template": "Re: Wholesale inquiry for {{company_name}}",
                    "body_template": "Just following up — survey link: {{survey_link}}",
                },
            ],
        },
    )
    assert seq_resp.status_code == 201
    seq_id = uuid.UUID(seq_resp.json()["id"])
    tracked_sequences.append(seq_id)
    assert client.post(f"/api/sequences/{seq_id}/start").status_code == 200

    # Enroll both leads
    enroll_resp = client.post(
        f"/api/sequences/{seq_id}/enroll",
        json={"lead_ids": [str(lead1.id), str(lead2.id)]},
    )
    assert enroll_resp.status_code == 200
    assert enroll_resp.json()["enrolled_leads"] == 2
    assert enroll_resp.json()["queued_emails"] == 4  # 2 leads x 2 steps

    # Make both step-1 emails immediately due so rotation dispatches both
    step1_logs = db.execute(
        select(EmailLog).where(EmailLog.sequence_id == seq_id, EmailLog.step_number == 1)
    ).scalars().all()
    past = dt.datetime.now(dt.timezone.utc) - dt.timedelta(seconds=10)
    for l in step1_logs:
        l.scheduled_at = past
    db.commit()

    outcomes = run_dispatch_cycle(db, max_batch=10, dry_run=True, ignore_timezone_window=True)
    sent_outcomes = [o for o in outcomes if o.status == "SIMULATED"]
    assert len(sent_outcomes) == 2
    # Must rotate across different sending accounts and generate RFC 5322 Message-IDs
    assert len({o.sending_account_email for o in sent_outcomes}) == 2
    assert all(o.message_id and o.message_id.startswith("<") for o in sent_outcomes)

    # Check rendered survey link contains lead_id
    db.expire_all()
    sent_l1 = db.execute(
        select(EmailLog).where(EmailLog.lead_id == lead1.id, EmailLog.step_number == 1)
    ).scalar_one()
    assert f"lead_id={lead1.id}" in sent_l1.body_text
    assert "Impressed by Solar Alpha" in sent_l1.body_text

    # Unauthorized Typebot webhook must fail with 401
    bad_wh = client.post(
        "/api/webhooks/typebot",
        json={"lead_id": str(lead1.id), "purchase_volume": "500 units"},
        headers={"X-Webhook-Secret": "wrong-secret"},
    )
    assert bad_wh.status_code == 401

    # Authorized Typebot webhook upgrades lead1 -> SURVEYED + HIGH_INTENT and cancels Step 2!
    secret = get_settings().typebot_webhook_secret
    ok_wh = client.post(
        "/api/webhooks/typebot",
        json={
            "lead_id": str(lead1.id),
            "result_id": f"tb-{uuid.uuid4().hex[:8]}",
            "purchase_volume": "2x 40HQ containers / quarter",
            "pain_points": "Long supplier lead time",
            "budget_range": "$120k - $250k",
            "answers": {"timeline": "Q1 2027"},
        },
        headers={"X-Webhook-Secret": secret},
    )
    assert ok_wh.status_code == 200, ok_wh.text
    wh_data = ok_wh.json()
    assert wh_data["lead_status"] == LeadStatus.SURVEYED.value
    assert wh_data["intent_level"] == IntentLevel.HIGH_INTENT.value
    assert wh_data["cancelled_followups"] == 1

    # Verify Step 2 for lead1 is now CANCELLED in Postgres
    step2_l1 = db.execute(
        select(EmailLog).where(EmailLog.lead_id == lead1.id, EmailLog.step_number == 2)
    ).scalar_one()
    assert step2_l1.status == EmailLogStatus.CANCELLED.value

    # Verify IMAP reply on lead2 marks lead2 REPLIED and cancels lead2's Step 2!
    sent_l2 = db.execute(
        select(EmailLog).where(EmailLog.lead_id == lead2.id, EmailLog.step_number == 1)
    ).scalar_one()
    imap_res = process_incoming_message(
        db=db,
        account=acct2,
        event=IncomingEmailEvent(
            from_address=lead2.primary_email,
            subject="Re: Wholesale inquiry for Solar Beta",
            body_text="Sounds great, please send your MOQ sheet and FOB prices.",
            in_reply_to=sent_l2.message_id or "",
        ),
    )
    assert imap_res["action"] == "replied"
    assert imap_res["cancelled_followups"] == 1

    db.refresh(lead2)
    assert lead2.status == LeadStatus.REPLIED.value
    step2_l2 = db.execute(
        select(EmailLog).where(EmailLog.lead_id == lead2.id, EmailLog.step_number == 2)
    ).scalar_one()
    assert step2_l2.status == EmailLogStatus.CANCELLED.value

    # Verify /api/inbox returns both HIGH_INTENT surveyed lead1 and REPLIED lead2
    inbox_resp = client.get("/api/inbox")
    assert inbox_resp.status_code == 200
    inbox_ids = {item["lead_id"] for item in inbox_resp.json()}
    assert str(lead1.id) in inbox_ids
    assert str(lead2.id) in inbox_ids


def test_imap_hard_bounce_adds_suppression_and_trips_bounce_rate_breaker(clean_db):
    db, tracked_leads, tracked_accounts, _, tracked_suppressions = clean_db
    acct = _create_sending_account(
        db, tracked_accounts, "Bounce Acct", f"bounce-{uuid.uuid4().hex[:6]}@sub.example.com"
    )
    acct.sent_today = 10
    db.commit()

    bounced_email = f"dead-{uuid.uuid4().hex[:6]}@target.example.com"
    lead, ev = _create_verified_lead(db, tracked_leads, "Target Bounce Co", bounced_email)

    sent_log = EmailLog(
        lead_id=lead.id,
        email_verification_id=ev.id,
        sending_account_id=acct.id,
        step_number=1,
        recipient_email=bounced_email,
        subject="Wholesale catalog",
        body_text="Hello",
        scheduled_at=dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=5),
        sent_at=dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=4),
        status=EmailLogStatus.SENT.value,
        message_id=f"<bounce-{uuid.uuid4().hex[:8]}@sub.example.com>",
    )
    queued_followup = EmailLog(
        lead_id=lead.id,
        email_verification_id=ev.id,
        step_number=2,
        recipient_email=bounced_email,
        subject="Re: Wholesale catalog",
        body_text="Followup",
        scheduled_at=dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=3),
        status=EmailLogStatus.QUEUED.value,
    )
    db.add_all([sent_log, queued_followup])
    db.commit()

    res = process_incoming_message(
        db=db,
        account=acct,
        event=IncomingEmailEvent(
            from_address="Mail Delivery Subsystem <mailer-daemon@googlemail.com>",
            subject="Delivery Status Notification (Failure)",
            body_text=f"550 5.1.1 Address not found: {bounced_email}",
            in_reply_to=sent_log.message_id or "",
        ),
    )
    assert res["action"] == "hard_bounce"
    assert res["circuit_breaker_tripped"] is True  # 1/10 = 10% > 3%
    assert res["cancelled_followups"] == 1

    db.refresh(acct)
    assert acct.bounces_today == 1
    assert acct.health_status == AccountHealthStatus.PAUSED_ERROR.value

    sup = db.execute(
        select(SuppressionEntry).where(SuppressionEntry.email == bounced_email)
    ).scalar_one_or_none()
    assert sup is not None
    assert sup.reason == SuppressionReason.HARD_BOUNCE.value
    tracked_suppressions.append(sup.id)
