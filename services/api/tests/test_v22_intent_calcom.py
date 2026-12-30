"""V2.2 automated tests: Intent Signal Radar + Cal.com HMAC Webhook Booking Loop."""

from __future__ import annotations

import datetime as dt
import json
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from b2b_core.calcom import compute_calcom_signature
from b2b_core.config import get_settings
from b2b_core.database import SessionLocal
from b2b_core.enums import (
    EmailLogStatus,
    EmailVerificationStatus,
    IntentLevel,
    IntentSignalStatus,
    LeadSource,
    LeadStatus,
    MeetingStatus,
    WADirection,
    WAMessageStatus,
    WATriggerType,
)
from b2b_core.icp_defaults import get_or_create_active_icp_config
from b2b_core.models import (
    AIEnrichment,
    EmailLog,
    EmailVerification,
    IntentSignal,
    Lead,
    Meeting,
    WAMessage,
)
from api.main import app


@pytest.fixture()
def client():
    return TestClient(app)


@pytest.fixture()
def db():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


def test_intent_signal_dedup_scoring_and_promote(client, db, monkeypatch):
    monkeypatch.setenv("MOCK_LLM", "true")
    monkeypatch.setenv("INTENT_WEBHOOK_SECRET", "test_intent_secret")

    ext_id = f"subscope_test_{uuid.uuid4().hex[:8]}"
    signal_payload = {
        "source_platform": "SUBSCOPE",
        "external_id": ext_id,
        "source_url": f"https://reddit.com/r/solar/comments/{ext_id}",
        "author_handle": "u/apex_solar_buyer",
        "title": "Looking for supplier of 500 units commercial solar panels wholesale MOQ",
        "raw_text": (
            "We need a reliable manufacturer / OEM factory for 500 units of 550W panels. "
            "Current distributor lead times are 10 weeks. Please share wholesale catalog & FOB quote."
        ),
    }

    try:
        # 1. Wrong secret rejected
        bad = client.post(
            "/api/webhooks/intent-signals",
            json=signal_payload,
            headers={"X-Webhook-Secret": "wrong"},
        )
        assert bad.status_code == 401

        # 2. First ingest inserts & scores high
        r1 = client.post(
            "/api/webhooks/intent-signals",
            json=signal_payload,
            headers={"X-Webhook-Secret": "test_intent_secret"},
        )
        assert r1.status_code == 200
        d1 = r1.json()
        assert d1["inserted"] == 1
        assert d1["skipped_duplicates"] == 0
        sig_id = uuid.UUID(d1["signal_ids"][0])

        # 3. Duplicate push with same (source_platform, external_id) is skipped
        r2 = client.post(
            "/api/webhooks/intent-signals",
            json=signal_payload,
            headers={"X-Webhook-Secret": "test_intent_secret"},
        )
        assert r2.status_code == 200
        assert r2.json()["inserted"] == 0
        assert r2.json()["skipped_duplicates"] == 1

        sig = db.get(IntentSignal, sig_id)
        assert sig is not None
        assert sig.ai_intent_score >= 75
        assert sig.ai_pain_point
        assert sig.suggested_angle

        # 4. Promote to Lead -> lead_source == INTENT_SIGNAL + AIEnrichment populated
        promo = client.post(f"/api/intent-signals/{sig_id}/promote")
        assert promo.status_code == 200
        pdata = promo.json()
        assert pdata["signal_status"] == IntentSignalStatus.PROMOTED.value
        assert pdata["lead_source"] == LeadSource.INTENT_SIGNAL.value
        lead_id = uuid.UUID(pdata["lead_id"])

        db.expire_all()
        lead = db.get(Lead, lead_id)
        assert lead is not None
        assert lead.lead_source == LeadSource.INTENT_SIGNAL.value
        assert lead.intent_level == IntentLevel.HIGH_INTENT.value

        enrichment = db.execute(select(AIEnrichment).where(AIEnrichment.lead_id == lead_id)).scalar_one_or_none()
        assert enrichment is not None
        assert sig.source_url in enrichment.crawled_urls
        assert enrichment.icebreaker == sig.suggested_angle
    finally:
        db.expire_all()
        sig = db.execute(select(IntentSignal).where(IntentSignal.external_id == ext_id)).scalar_one_or_none()
        lead_id_to_del = sig.promoted_lead_id if sig else None
        if sig:
            db.delete(sig)
            db.flush()
        if lead_id_to_del:
            lead_obj = db.get(Lead, lead_id_to_del)
            if lead_obj:
                db.delete(lead_obj)
        db.commit()


def test_mock_intent_feed_scan_separates_high_and_low_intent(client, db, monkeypatch):
    monkeypatch.setenv("MOCK_INTENT_FEED", "true")
    monkeypatch.setenv("MOCK_LLM", "true")

    # Ensure clean mock external_ids first
    mock_ids = [
        "mock_reddit_solar_tx_001",
        "mock_subscope_coffee_de_002",
        "mock_forum_uk_dist_003",
        "mock_reddit_hobby_004",
        "mock_forum_seo_ad_005",
    ]
    db.execute(delete(IntentSignal).where(IntentSignal.external_id.in_(mock_ids)))
    db.commit()

    try:
        resp = client.post("/api/intent-signals/scan?force_mock=true")
        assert resp.status_code == 200
        data = resp.json()
        assert data["received"] == 5
        assert data["inserted"] == 5

        signals = data["signals"]
        high = [s for s in signals if s["ai_intent_score"] >= 70]
        low = [s for s in signals if s["ai_intent_score"] < 50]
        assert len(high) == 3
        assert len(low) == 2

        # Second scan skips all 5 as duplicates
        resp2 = client.post("/api/intent-signals/scan?force_mock=true")
        assert resp2.status_code == 200
        assert resp2.json()["inserted"] == 0
        assert resp2.json()["skipped_duplicates"] == 5
    finally:
        db.execute(delete(IntentSignal).where(IntentSignal.external_id.in_(mock_ids)))
        db.commit()


def test_typebot_webhook_moq_threshold_and_calcom_booking_url(client, db, monkeypatch):
    monkeypatch.setenv("TYPEBOT_WEBHOOK_SECRET", "tb_secret_v22")

    cfg = get_or_create_active_icp_config(db)
    orig_url = cfg.calcom_booking_url
    orig_moq = cfg.calcom_min_moq
    cfg.calcom_booking_url = "https://cal.com/factory-sales/15min-wholesale"
    cfg.calcom_min_moq = 100
    db.commit()

    lead_low = Lead(
        company_name="Small Cafe Trial",
        primary_email="small@cafe-trial.example",
        status=LeadStatus.CONTACTED.value,
    )
    lead_high = Lead(
        company_name="Big Solar Distributor",
        primary_email="buying@bigsolar.example",
        status=LeadStatus.CONTACTED.value,
    )
    db.add_all([lead_low, lead_high])
    db.commit()

    try:
        # 1. Below MOQ (20 < 100) -> show_booking_cta = False
        r_low = client.post(
            "/api/webhooks/typebot",
            headers={"X-Webhook-Secret": "tb_secret_v22"},
            json={
                "lead_id": str(lead_low.id),
                "result_id": f"res_low_{uuid.uuid4().hex[:8]}",
                "purchase_volume": "20 units",
                "budget_range": "$1,500",
            },
        )
        assert r_low.status_code == 200
        dl = r_low.json()
        assert dl["show_booking_cta"] is False
        assert dl["booking_url"] is None
        assert dl["parsed_purchase_volume"] == 20

        # 2. Meets MOQ (500 >= 100) -> show_booking_cta = True + pre-filled booking_url
        r_high = client.post(
            "/api/webhooks/typebot",
            headers={"X-Webhook-Secret": "tb_secret_v22"},
            json={
                "lead_id": str(lead_high.id),
                "result_id": f"res_high_{uuid.uuid4().hex[:8]}",
                "purchase_volume": "500 units / quarter",
                "pain_points": "Need faster 20-day delivery",
                "budget_range": "$45,000",
            },
        )
        assert r_high.status_code == 200
        dh = r_high.json()
        assert dh["show_booking_cta"] is True
        assert dh["parsed_purchase_volume"] == 500
        assert dh["booking_url"] is not None
        assert "cal.com/factory-sales/15min-wholesale" in dh["booking_url"]
        assert f"metadata%5Blead_id%5D={lead_high.id}" in dh["booking_url"]
        assert "buying%40bigsolar.example" in dh["booking_url"]
    finally:
        cfg = get_or_create_active_icp_config(db)
        cfg.calcom_booking_url = orig_url
        cfg.calcom_min_moq = orig_moq
        db.delete(db.get(Lead, lead_low.id))
        db.delete(db.get(Lead, lead_high.id))
        db.commit()


def test_calcom_hmac_verification_created_rescheduled_and_cancelled_no_restart(client, db, monkeypatch):
    secret = "calcom_hmac_test_secret_2026"
    monkeypatch.setenv("CALCOM_WEBHOOK_SECRET", secret)

    lead = Lead(
        company_name="Euro Solar Wholesale GmbH",
        primary_email=f"procurement-{uuid.uuid4().hex[:6]}@eurosolar.de",
        phone_e164="+493012345678",
        status=LeadStatus.CONTACTED.value,
        intent_level=IntentLevel.MEDIUM.value,
    )
    db.add(lead)
    db.flush()

    ev = EmailVerification(
        lead_id=lead.id,
        email=lead.primary_email,
        syntax_valid=True,
        has_mx_records=True,
        is_disposable=False,
        is_role_account=False,
        is_catch_all=False,
        status=EmailVerificationStatus.VALID.value,
        mocked=True,
    )
    db.add(ev)
    db.flush()

    now = dt.datetime.now(dt.timezone.utc)
    queued_email = EmailLog(
        lead_id=lead.id,
        email_verification_id=ev.id,
        step_number=2,
        recipient_email=lead.primary_email,
        subject="Follow-up: solar wholesale catalog",
        body_text="Checking in on our wholesale offer.",
        scheduled_at=now + dt.timedelta(days=2),
        status=EmailLogStatus.QUEUED.value,
    )
    pending_wa = WAMessage(
        lead_id=lead.id,
        direction=WADirection.OUTBOUND.value,
        trigger_type=WATriggerType.EMAIL_FOLLOWUP.value,
        remote_jid="493012345678@s.whatsapp.net",
        body_text="Quick WA follow-up on our solar quote.",
        status=WAMessageStatus.PENDING.value,
        scheduled_at=now + dt.timedelta(days=1),
    )
    db.add_all([queued_email, pending_wa])
    db.commit()

    booking_uid = f"cal_uid_{uuid.uuid4().hex[:10]}"
    start_dt = (now + dt.timedelta(days=3)).replace(hour=14, minute=0, second=0, microsecond=0)
    end_dt = start_dt + dt.timedelta(minutes=15)

    created_payload = {
        "triggerEvent": "BOOKING_CREATED",
        "createdAt": now.isoformat(),
        "payload": {
            "uid": booking_uid,
            "type": "15min-wholesale",
            "startTime": start_dt.isoformat(),
            "endTime": end_dt.isoformat(),
            "meetingUrl": "https://meet.google.com/abc-defg-hij",
            "attendees": [
                {
                    "name": "Hans Weber",
                    "email": lead.primary_email,
                    "timeZone": "Europe/Berlin",
                }
            ],
            "metadata": {"lead_id": str(lead.id)},
        },
    }
    raw_created = json.dumps(created_payload).encode("utf-8")

    try:
        # 1. Invalid / missing HMAC signature MUST return 401
        bad_sig = client.post(
            "/api/webhooks/calcom",
            content=raw_created,
            headers={"Content-Type": "application/json", "x-cal-signature-256": "deadbeef1234"},
        )
        assert bad_sig.status_code == 401

        # 2. Valid HMAC signature for BOOKING_CREATED -> MEETING_BOOKED + cancels BOTH Email & WA
        valid_sig = compute_calcom_signature(raw_created, secret)
        ok_resp = client.post(
            "/api/webhooks/calcom",
            content=raw_created,
            headers={"Content-Type": "application/json", "x-cal-signature-256": valid_sig},
        )
        assert ok_resp.status_code == 200
        body = ok_resp.json()
        assert body["meeting_status"] == MeetingStatus.SCHEDULED.value
        assert body["lead_status"] == LeadStatus.MEETING_BOOKED.value
        assert body["cancelled_emails"] == 1
        assert body["cancelled_wa"] == 1

        db.expire_all()
        refreshed_lead = db.get(Lead, lead.id)
        assert refreshed_lead.status == LeadStatus.MEETING_BOOKED.value
        assert refreshed_lead.intent_level == IntentLevel.HIGH_INTENT.value
        assert db.get(EmailLog, queued_email.id).status == EmailLogStatus.CANCELLED.value
        assert db.get(WAMessage, pending_wa.id).status == WAMessageStatus.CANCELLED.value

        # 3. BOOKING_RESCHEDULED updates times & status
        new_start = start_dt + dt.timedelta(days=1)
        new_end = new_start + dt.timedelta(minutes=15)
        resched_payload = {
            "triggerEvent": "BOOKING_RESCHEDULED",
            "payload": {
                "uid": booking_uid,
                "startTime": new_start.isoformat(),
                "endTime": new_end.isoformat(),
                "attendees": [{"name": "Hans Weber", "email": lead.primary_email, "timeZone": "Europe/Berlin"}],
                "metadata": {"lead_id": str(lead.id)},
            },
        }
        raw_resched = json.dumps(resched_payload).encode("utf-8")
        r_resched = client.post(
            "/api/webhooks/calcom",
            content=raw_resched,
            headers={
                "Content-Type": "application/json",
                "x-cal-signature-256": compute_calcom_signature(raw_resched, secret),
            },
        )
        assert r_resched.status_code == 200
        assert r_resched.json()["meeting_status"] == MeetingStatus.RESCHEDULED.value

        # 4. BOOKING_CANCELLED marks CANCELLED + needs_manual_attention=True, NEVER restarts cold outreach
        cancel_payload = {
            "triggerEvent": "BOOKING_CANCELLED",
            "payload": {
                "uid": booking_uid,
                "cancellationReason": "Flight delayed, need to reschedule next week",
                "startTime": new_start.isoformat(),
                "endTime": new_end.isoformat(),
                "attendees": [{"name": "Hans Weber", "email": lead.primary_email, "timeZone": "Europe/Berlin"}],
                "metadata": {"lead_id": str(lead.id)},
            },
        }
        raw_cancel = json.dumps(cancel_payload).encode("utf-8")
        r_cancel = client.post(
            "/api/webhooks/calcom",
            content=raw_cancel,
            headers={
                "Content-Type": "application/json",
                "x-cal-signature-256": compute_calcom_signature(raw_cancel, secret),
            },
        )
        assert r_cancel.status_code == 200
        cdata = r_cancel.json()
        assert cdata["meeting_status"] == MeetingStatus.CANCELLED.value
        assert cdata["needs_manual_attention"] is True
        assert cdata["restarted_automation"] is False

        db.expire_all()
        # Verify NO new QUEUED emails or PENDING WA messages were created/restored
        active_emails = (
            db.execute(
                select(EmailLog).where(
                    EmailLog.lead_id == lead.id,
                    EmailLog.status == EmailLogStatus.QUEUED.value,
                )
            )
            .scalars()
            .all()
        )
        active_wa = (
            db.execute(
                select(WAMessage).where(
                    WAMessage.lead_id == lead.id,
                    WAMessage.status == WAMessageStatus.PENDING.value,
                )
            )
            .scalars()
            .all()
        )
        assert len(active_emails) == 0
        assert len(active_wa) == 0
        assert db.get(EmailLog, queued_email.id).status == EmailLogStatus.CANCELLED.value
        assert db.get(WAMessage, pending_wa.id).status == WAMessageStatus.CANCELLED.value
    finally:
        db.expire_all()
        db.execute(delete(Meeting).where(Meeting.cal_booking_uid == booking_uid))
        lead_obj = db.get(Lead, lead.id)
        if lead_obj:
            db.delete(lead_obj)
        db.commit()
