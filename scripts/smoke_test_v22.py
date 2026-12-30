"""V2.2 End-to-End Smoke Test: Intent Signal Radar + Typebot Cal.com CTA + HMAC Booking Lifecycle.

Run via: `make smoke-test-v2-2`
"""

from __future__ import annotations

import datetime as dt
import json
import os
import sys
import uuid

from fastapi.testclient import TestClient
from sqlalchemy import select

from b2b_core.calcom import compute_calcom_signature
from b2b_core.config import get_settings
from b2b_core.database import SessionLocal
from b2b_core.enums import (
    EmailLogStatus,
    EmailVerificationStatus,
    IntentLevel,
    LeadSource,
    LeadStatus,
    MeetingStatus,
    WADirection,
    WAMessageStatus,
    WATriggerType,
)
from b2b_core.icp_defaults import get_or_create_active_icp_config
from b2b_core.models import EmailLog, EmailVerification, Lead, Meeting, WAMessage
from api.main import app


def banner(step: str) -> None:
    print(f"\n{'=' * 72}\n[V2.2 SMOKE] {step}\n{'=' * 72}")


def main() -> int:
    os.environ.setdefault("MOCK_INTENT_FEED", "true")
    os.environ.setdefault("MOCK_LLM", "true")
    os.environ.setdefault("ENABLE_DEV_ENDPOINTS", "true")
    os.environ.setdefault("MAILER_DRY_RUN", "true")
    os.environ.setdefault("WA_DRY_RUN", "true")

    settings = get_settings()
    intent_secret = os.getenv("INTENT_WEBHOOK_SECRET") or settings.intent_webhook_secret
    typebot_secret = os.getenv("TYPEBOT_WEBHOOK_SECRET") or settings.typebot_webhook_secret
    calcom_secret = os.getenv("CALCOM_WEBHOOK_SECRET") or settings.calcom_webhook_secret

    client = TestClient(app)
    db = SessionLocal()

    try:
        # Step 1: Ensure Cal.com config & intent keywords are populated
        banner("1. Configure ICP Intent Keywords & Cal.com Booking Threshold")
        cfg = get_or_create_active_icp_config(db)
        cfg_resp = client.put(
            "/api/config/icp",
            json={
                "calcom_booking_url": cfg.calcom_booking_url or "https://cal.com/b2b-export-team/15min-wholesale",
                "calcom_min_moq": 100,
                "intent_keywords": [
                    "looking for supplier",
                    "wholesale MOQ",
                    "private label manufacturer",
                    "bulk distributor",
                    "OEM factory",
                    "request quote",
                ],
            },
        )
        assert cfg_resp.status_code == 200, cfg_resp.text
        print("Active ICP/Cal.com config:", {
            "min_score": cfg_resp.json()["min_score"],
            "calcom_booking_url": cfg_resp.json()["calcom_booking_url"],
            "calcom_min_moq": cfg_resp.json()["calcom_min_moq"],
            "intent_keywords_count": len(cfg_resp.json()["intent_keywords"]),
        })

        # Step 2: Scan Mock Intent Feed (5 posts: 3 high-intent + 2 noise) & push external webhook + dedup
        banner("2. Scan Mock Intent Feed & Verify Webhook Deduplication")
        scan_resp = client.post("/api/intent-signals/scan?force_mock=true")
        assert scan_resp.status_code == 200, scan_resp.text
        print("Mock feed scan:", {k: scan_resp.json()[k] for k in ("received", "inserted", "skipped_duplicates")})

        ext_uid = f"subscope_smoke_{uuid.uuid4().hex[:8]}"
        wh_payload = {
            "source_platform": "SUBSCOPE",
            "external_id": ext_uid,
            "source_url": f"https://www.reddit.com/r/solar/comments/{ext_uid}/wholesale_inverter_rfq",
            "author_handle": f"u/pacific_solar_dist_{uuid.uuid4().hex[:4]}",
            "title": "Looking for supplier of 400 units UL hybrid inverters — wholesale MOQ & OEM factory",
            "raw_text": (
                "Regional commercial installer in California seeking reliable manufacturer / OEM factory "
                "for 400 units hybrid inverters. Current distributor lead time is 9 weeks; need 20-day delivery."
            ),
        }
        r_push_1 = client.post(
            "/api/webhooks/intent-signals",
            json=wh_payload,
            headers={"X-Webhook-Secret": intent_secret},
        )
        assert r_push_1.status_code == 200 and r_push_1.json()["inserted"] == 1, r_push_1.text
        signal_id = r_push_1.json()["signal_ids"][0]

        r_push_dup = client.post(
            "/api/webhooks/intent-signals",
            json=wh_payload,
            headers={"X-Webhook-Secret": intent_secret},
        )
        assert r_push_dup.status_code == 200 and r_push_dup.json()["skipped_duplicates"] == 1
        print(f"Webhook push OK (signal_id={signal_id}); duplicate skipped=1.")

        # Step 3: Promote high-intent signal to Lead (INTENT_SIGNAL)
        banner("3. Promote High-Intent Signal -> INTENT_SIGNAL Lead")
        promo = client.post(f"/api/intent-signals/{signal_id}/promote")
        assert promo.status_code == 200, promo.text
        pdata = promo.json()
        assert pdata["lead_source"] == LeadSource.INTENT_SIGNAL.value
        lead_id = uuid.UUID(pdata["lead_id"])
        print("Promoted Lead:", pdata)

        # Attach verified email + phone + pending Email & WA follow-ups to verify cross-channel stop on booking
        lead = db.get(Lead, lead_id)
        lead.primary_email = f"buying+{uuid.uuid4().hex[:6]}@pacificsolar.example"
        lead.phone_e164 = "+14155551234"
        lead.timezone = "America/Los_Angeles"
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
        pending_email = EmailLog(
            lead_id=lead.id,
            email_verification_id=ev.id,
            step_number=2,
            recipient_email=lead.primary_email,
            subject="Follow-up on 400-unit inverter quote",
            body_text="Checking in on your Q1 sourcing timeline.",
            scheduled_at=now + dt.timedelta(days=2),
            status=EmailLogStatus.QUEUED.value,
        )
        pending_wa = WAMessage(
            lead_id=lead.id,
            direction=WADirection.OUTBOUND.value,
            trigger_type=WATriggerType.EMAIL_FOLLOWUP.value,
            remote_jid="14155551234@s.whatsapp.net",
            body_text="Quick WhatsApp follow-up on our wholesale inverter specs.",
            status=WAMessageStatus.PENDING.value,
            scheduled_at=now + dt.timedelta(days=1),
        )
        db.add_all([pending_email, pending_wa])
        db.commit()

        # Step 4: Typebot Webhook returns show_booking_cta=true & pre-filled Cal.com URL when MOQ >= 100
        banner("4. Typebot High-MOQ Survey -> Pre-filled Cal.com Booking CTA")
        tb_resp = client.post(
            "/api/webhooks/typebot",
            headers={"X-Webhook-Secret": typebot_secret},
            json={
                "lead_id": str(lead.id),
                "result_id": f"smoke_v22_tb_{uuid.uuid4().hex[:8]}",
                "purchase_volume": "400 units",
                "budget_range": "$60,000",
                "pain_points": "9-week lead time from current distributor",
            },
        )
        assert tb_resp.status_code == 200, tb_resp.text
        tb_data = tb_resp.json()
        assert tb_data["show_booking_cta"] is True
        assert tb_data["booking_url"] and f"metadata%5Blead_id%5D={lead.id}" in tb_data["booking_url"]
        print("Typebot response:", {
            "show_booking_cta": tb_data["show_booking_cta"],
            "parsed_purchase_volume": tb_data["parsed_purchase_volume"],
            "booking_url": tb_data["booking_url"],
        })

        # Re-add fresh pending Email + WA tasks so Step 5 proves Cal.com BOOKING_CREATED stops BOTH channels
        pending_email_2 = EmailLog(
            lead_id=lead.id,
            email_verification_id=ev.id,
            step_number=3,
            recipient_email=lead.primary_email,
            subject="Pre-meeting reminder",
            body_text="Automated check-in.",
            scheduled_at=now + dt.timedelta(days=3),
            status=EmailLogStatus.QUEUED.value,
        )
        pending_wa_2 = WAMessage(
            lead_id=lead.id,
            direction=WADirection.OUTBOUND.value,
            trigger_type=WATriggerType.EMAIL_FOLLOWUP.value,
            remote_jid="14155551234@s.whatsapp.net",
            body_text="Automated WA nudge.",
            status=WAMessageStatus.PENDING.value,
            scheduled_at=now + dt.timedelta(days=3),
        )
        db.add_all([pending_email_2, pending_wa_2])
        db.commit()

        # Step 5: Cal.com HMAC Signature Verification + BOOKING_CREATED Cross-Channel Stop
        banner("5. Cal.com HMAC-SHA256 Webhook (Reject Bad Sig -> BOOKING_CREATED)")
        booking_uid = f"cal_smoke_{uuid.uuid4().hex[:8]}"
        start_dt = (now + dt.timedelta(days=2)).replace(hour=17, minute=0, second=0, microsecond=0)
        end_dt = start_dt + dt.timedelta(minutes=15)
        booking_body = {
            "triggerEvent": "BOOKING_CREATED",
            "createdAt": now.isoformat(),
            "payload": {
                "uid": booking_uid,
                "type": "15min-wholesale",
                "startTime": start_dt.isoformat(),
                "endTime": end_dt.isoformat(),
                "meetingUrl": "https://meet.google.com/b2b-v22-smoke",
                "attendees": [
                    {
                        "name": "Sarah Chen (Pacific Solar)",
                        "email": lead.primary_email,
                        "timeZone": "America/Los_Angeles",
                    }
                ],
                "metadata": {"lead_id": str(lead.id)},
            },
        }
        raw_created = json.dumps(booking_body).encode("utf-8")

        bad_sig_resp = client.post(
            "/api/webhooks/calcom",
            content=raw_created,
            headers={"Content-Type": "application/json", "x-cal-signature-256": "invalid_signature"},
        )
        assert bad_sig_resp.status_code == 401, f"Expected 401, got {bad_sig_resp.status_code}"
        print("Bad HMAC signature properly rejected with HTTP 401.")

        valid_sig = compute_calcom_signature(raw_created, calcom_secret)
        ok_resp = client.post(
            "/api/webhooks/calcom",
            content=raw_created,
            headers={"Content-Type": "application/json", "x-cal-signature-256": valid_sig},
        )
        assert ok_resp.status_code == 200, ok_resp.text
        ok_data = ok_resp.json()
        assert ok_data["lead_status"] == LeadStatus.MEETING_BOOKED.value
        assert ok_data["cancelled_emails"] == 1
        assert ok_data["cancelled_wa"] == 1
        print("BOOKING_CREATED accepted:", ok_data)

        # Step 6: Simulate BOOKING_CANCELLED on a separate booking via Dev Endpoint & Verify No Auto-Restart
        banner("6. Cal.com BOOKING_CANCELLED -> Manual Attention, ZERO Cold Outreach Restart")
        sim_cancel = client.post(
            "/api/dev/simulate-calcom-booking",
            json={
                "event": "BOOKING_CANCELLED",
                "lead_id": str(lead.id),
                "cal_booking_uid": f"cal_smoke_cancel_{uuid.uuid4().hex[:6]}",
                "attendee_name": "Sarah Chen (Pacific Solar)",
                "attendee_email": lead.primary_email,
                "attendee_timezone": "America/Los_Angeles",
                "cancellation_reason": "Need to move call to next Tuesday after warehouse audit",
            },
        )
        assert sim_cancel.status_code == 200, sim_cancel.text
        cdata = sim_cancel.json()
        assert cdata["meeting_status"] == MeetingStatus.CANCELLED.value
        assert cdata["needs_manual_attention"] is True
        assert cdata["restarted_automation"] is False
        assert cdata["simulated_signature_verified"] is True

        db.expire_all()
        queued_emails = db.execute(
            select(EmailLog).where(EmailLog.lead_id == lead.id, EmailLog.status == EmailLogStatus.QUEUED.value)
        ).scalars().all()
        pending_was = db.execute(
            select(WAMessage).where(WAMessage.lead_id == lead.id, WAMessage.status == WAMessageStatus.PENDING.value)
        ).scalars().all()
        assert len(queued_emails) == 0 and len(pending_was) == 0
        print("BOOKING_CANCELLED verified (manual attention flagged, 0 automated tasks restarted):", cdata)

        # Step 7: Verify Dashboard stats reflect V2.2 KPIs
        banner("7. Verify Dashboard V2.2 KPIs")
        dash = client.get("/api/dashboard/stats")
        assert dash.status_code == 200, dash.text
        dstats = dash.json()
        assert dstats["meetings_booked_count"] >= 1
        assert dstats["meetings_cancelled_attention_count"] >= 1
        assert dstats["funnel_counts"]["MEETING_BOOKED"] >= 1
        print("Dashboard V2.2 KPIs:", {
            "high_intent_signals_new_count": dstats["high_intent_signals_new_count"],
            "meetings_booked_count": dstats["meetings_booked_count"],
            "meetings_cancelled_attention_count": dstats["meetings_cancelled_attention_count"],
            "MEETING_BOOKED_leads": dstats["funnel_counts"]["MEETING_BOOKED"],
        })

        print("\n[SUCCESS] V2.2 SMOKE TEST PASSED 100%!")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
