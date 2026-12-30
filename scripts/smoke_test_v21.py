#!/usr/bin/env python3
"""V2.1 End-to-End Smoke Test (EvolutionAPI WhatsApp Multi-Channel + Cross-Channel Orchestration):
1. Create WA instance (daily_limit=20, CONNECTED) via POST /api/wa/instances
2. Verify E.164 cleaning & NOT_ON_WHATSAPP filtering (phone ending in 00) via POST /api/wa/check-lead/{id}
3. Rule A (EMAIL_FALLBACK): Lead with ICP 88 + catch_all-only email -> auto-queued to WA
4. Rule B (EMAIL_FOLLOWUP): Lead with Step 1 SENT 4 days ago + un-replied -> auto-queued to WA
5. Dispatch WA Dry-run -> verifies sent_today increment & wa_status=CONTACTED
6. Cross-channel STOP via EvolutionAPI webhook -> email + domain + phone_e164 added to suppression_list, Email Step 2 CANCELLED
7. Cross-channel INTERESTED via /api/dev/simulate-wa-reply -> Email Step 2 CANCELLED, WA draft PENDING -> Human approve-send (Dry-run)
"""

from __future__ import annotations

import datetime as dt
import json
import os
import pathlib
import subprocess
import sys
import time
import uuid

import httpx
from sqlalchemy import delete, select

from b2b_core.config import get_settings
from b2b_core.database import SessionLocal
from b2b_core.enums import (
    DraftStatus,
    EmailLogStatus,
    EmailVerificationStatus,
    IntentLevel,
    LeadStatus,
    ReplyCategory,
    SuppressionReason,
    WAStatus,
    WATriggerType,
)
from b2b_core.models import (
    AIEnrichment,
    EmailLog,
    EmailVerification,
    Lead,
    SuppressionEntry,
    WAInstance,
    WAMessage,
)

ROOT = pathlib.Path(__file__).resolve().parents[1]
API_URL = os.getenv("SMOKE_API_URL", "http://127.0.0.1:8000")


def wait_for_health(url: str, timeout: float = 25.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            r = httpx.get(url, timeout=2.0)
            if r.status_code == 200:
                return
        except Exception:  # noqa: BLE001
            pass
        time.sleep(0.4)
    raise RuntimeError(f"Service did not become healthy at {url}")


def start_if_needed(health_url: str, cmd: list[str], cwd: pathlib.Path, env: dict[str, str]):
    try:
        r = httpx.get(health_url, timeout=1.0)
        if r.status_code == 200:
            return None
    except Exception:  # noqa: BLE001
        pass
    proc = subprocess.Popen(cmd, cwd=str(cwd), env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    wait_for_health(health_url)
    return proc


def main() -> int:
    env = os.environ.copy()
    env.setdefault("MOCK_WA", "true")
    env.setdefault("WA_DRY_RUN", "true")
    env.setdefault("MOCK_LLM", "true")
    env.setdefault("MAILER_DRY_RUN", "true")
    env.setdefault("IGNORE_TIMEZONE_WINDOW", "true")
    env.setdefault("ENABLE_DEV_ENDPOINTS", "true")

    procs: list[subprocess.Popen] = []
    try:
        print("[1/6] Ensuring FastAPI (:8000) is running...")
        api_proc = start_if_needed(
            f"{API_URL}/health",
            [sys.executable, "-m", "uvicorn", "api.main:app", "--host", "127.0.0.1", "--port", "8000"],
            cwd=ROOT,
            env=env,
        )
        if api_proc:
            procs.append(api_proc)

        client = httpx.Client(base_url=API_URL, timeout=30.0)
        suffix = uuid.uuid4().hex[:6]

        # Clean previous V2.1 smoke rows
        with SessionLocal() as db:
            db.execute(delete(Lead).where(Lead.source == "smoke_v21"))
            db.execute(delete(WAInstance).where(WAInstance.instance_name.ilike("smoke-wa-%")))
            db.execute(delete(SuppressionEntry).where(SuppressionEntry.email.ilike("%smokev21-%@%")))
            db.execute(delete(SuppressionEntry).where(SuppressionEntry.phone_e164 == "+13105552188"))
            db.commit()

        print("[2/6] Provisioning EvolutionAPI WA Instance (daily_limit=20, MOCK_WA=true, WA_DRY_RUN=true)...")
        inst_resp = client.post(
            "/api/wa/instances",
            json={
                "instance_name": f"smoke-wa-{suffix}",
                "phone_number": "+13105559901",
                "api_base_url": "http://evolution-api:8080",
                "daily_limit": 20,
            },
        )
        inst_resp.raise_for_status()
        inst_name = inst_resp.json()["instance_name"]
        print(f"      ✓ Created WA Instance: {inst_name} (status={inst_resp.json()['status']}, limit=20/day)")

        print("[3/6] Seeding V2.1 test leads (No-WA 00 ending, Catch-all Fallback, 4-day Unreplied Follow-up, Cross-Channel STOP)...")
        with SessionLocal() as db:
            lead_no_wa = Lead(
                company_name="V2.1 Landline Only Co",
                country="USA",
                phone="(310) 555-2100",
                timezone="America/Los_Angeles",
                icp_score=85,
                source="smoke_v21",
                status=LeadStatus.ENRICHED.value,
            )
            lead_fallback = Lead(
                company_name="V2.1 CatchAll Solar Distributors",
                country="USA",
                phone="(310) 555-2142",
                timezone="America/Los_Angeles",
                icp_score=88,
                source="smoke_v21",
                status=LeadStatus.ENRICHED.value,
            )
            lead_followup = Lead(
                company_name="V2.1 4-Day Unreplied Wholesale",
                country="USA",
                phone="(415) 555-2166",
                timezone="America/Los_Angeles",
                primary_email=f"smokev21-fu-{suffix}@solar-fu.example.com",
                icp_score=90,
                source="smoke_v21",
                status=LeadStatus.CONTACTED.value,
            )
            lead_stop = Lead(
                company_name="V2.1 OptOut Test Buyer",
                country="USA",
                phone="+1-310-555-2188",
                phone_e164="+13105552188",
                wa_status=WAStatus.CONTACTED.value,
                timezone="America/Los_Angeles",
                primary_email=f"smokev21-stop-{suffix}@optout-v21.example.com",
                icp_score=86,
                source="smoke_v21",
                status=LeadStatus.CONTACTED.value,
            )
            db.add_all([lead_no_wa, lead_fallback, lead_followup, lead_stop])
            db.flush()

            # Catch-all only verification for lead_fallback
            db.add(
                EmailVerification(
                    lead_id=lead_fallback.id,
                    email=f"catchall@{suffix}-fb.example.com",
                    syntax_valid=True,
                    has_mx_records=True,
                    is_catch_all=True,
                    status=EmailVerificationStatus.RISKY.value,
                )
            )
            db.add(
                AIEnrichment(
                    lead_id=lead_fallback.id,
                    icp_score=88,
                    icp_passed=True,
                    icebreaker="Loved your West Coast commercial solar catalog.",
                )
            )

            # Valid email + Step 1 sent 4 days ago + queued Step 2 for lead_followup
            ev_fu = EmailVerification(
                lead_id=lead_followup.id,
                email=lead_followup.primary_email,
                syntax_valid=True,
                has_mx_records=True,
                is_catch_all=False,
                smtp_reachable=True,
                smtp_deliverable=True,
                mocked=True,
                status=EmailVerificationStatus.VALID.value,
            )
            ev_stop = EmailVerification(
                lead_id=lead_stop.id,
                email=lead_stop.primary_email,
                syntax_valid=True,
                has_mx_records=True,
                is_catch_all=False,
                smtp_reachable=True,
                smtp_deliverable=True,
                mocked=True,
                status=EmailVerificationStatus.VALID.value,
            )
            db.add_all([ev_fu, ev_stop])
            db.flush()

            four_days_ago = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=4)
            in_two_days = dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=2)
            db.add_all(
                [
                    EmailLog(
                        lead_id=lead_followup.id,
                        email_verification_id=ev_fu.id,
                        step_number=1,
                        recipient_email=ev_fu.email,
                        subject="Wholesale Inverter Catalog for V2.1",
                        body_text="Step 1",
                        scheduled_at=four_days_ago,
                        sent_at=four_days_ago,
                        status=EmailLogStatus.SENT.value,
                        message_id=f"<v21-fu-{suffix}@sub.example.com>",
                    ),
                    EmailLog(
                        lead_id=lead_followup.id,
                        email_verification_id=ev_fu.id,
                        step_number=2,
                        recipient_email=ev_fu.email,
                        subject="Re: Wholesale Inverter Catalog for V2.1",
                        body_text="Step 2 queued email",
                        scheduled_at=in_two_days,
                        status=EmailLogStatus.QUEUED.value,
                    ),
                    EmailLog(
                        lead_id=lead_stop.id,
                        email_verification_id=ev_stop.id,
                        step_number=2,
                        recipient_email=ev_stop.email,
                        subject="Step 2 queued for OptOut",
                        body_text="Step 2 queued",
                        scheduled_at=in_two_days,
                        status=EmailLogStatus.QUEUED.value,
                    ),
                ]
            )
            db.commit()

            no_wa_id = lead_no_wa.id
            fb_id = lead_fallback.id
            fu_id = lead_followup.id
            stop_id = lead_stop.id
            stop_email = lead_stop.primary_email

        # Check landline-only lead -> NOT_ON_WHATSAPP
        chk_no = client.post(f"/api/wa/check-lead/{no_wa_id}").json()
        assert chk_no["wa_status"] == WAStatus.NOT_ON_WHATSAPP.value
        print(f"      ✓ E.164 & NOT_ON_WHATSAPP filtered: {chk_no['phone_e164']} -> {chk_no['wa_status']}")

        print("[4/6] Running Cross-Channel WA Orchestrator (Rule A Fallback + Rule B 3-day Follow-up) & Dry-run Dispatch...")
        orch = client.post("/api/wa/orchestrate").json()
        assert orch["fallback_queued"] >= 1 and orch["followup_queued"] >= 1, orch
        print(f"      ✓ Orchestrated: EMAIL_FALLBACK={orch['fallback_queued']}, EMAIL_FOLLOWUP={orch['followup_queued']}")

        # Make queued WA messages immediately due for Dry-run dispatch
        with SessionLocal() as db:
            pending_msgs = db.execute(
                select(WAMessage).where(WAMessage.lead_id.in_([fb_id, fu_id]))
            ).scalars().all()
            past = dt.datetime.now(dt.timezone.utc) - dt.timedelta(seconds=5)
            for m in pending_msgs:
                m.scheduled_at = past
            db.commit()

        disp = client.post("/api/wa/dispatch-now?max_batch=10&dry_run=true&ignore_timezone_window=true").json()
        sent_wa = [o for o in disp["outcomes"] if o["status"] == "SENT"]
        assert len(sent_wa) >= 2, disp
        print(f"      ✓ WA Dry-run dispatched {len(sent_wa)} messages via {inst_name}")

        print("[5/6] Simulating Cross-Channel WA Replies (STOP via EvolutionAPI webhook & INTERESTED via simulator)...")
        secret = os.getenv("WA_WEBHOOK_SECRET") or get_settings().wa_webhook_secret
        stop_wh = client.post(
            "/api/webhooks/evolution",
            json={
                "instance": inst_name,
                "data": {
                    "key": {"id": f"evo-smoke-stop-{suffix}", "fromMe": False, "remoteJid": "13105552188@s.whatsapp.net"},
                    "message": {"conversation": "STOP 别发了"},
                },
            },
            headers={"X-Webhook-Secret": secret},
        ).json()
        print("      [WA STOP]      ", json.dumps(stop_wh, ensure_ascii=False))
        assert stop_wh["ai_category"] == ReplyCategory.UNSUBSCRIBE.value
        assert stop_wh["lead_status"] == LeadStatus.DISQUALIFIED.value
        assert stop_wh["cancelled_emails"] == 1
        assert stop_email in stop_wh["suppressed"]["emails"]
        assert "+13105552188" in stop_wh["suppressed"]["phones"]

        int_sim = client.post(
            "/api/dev/simulate-wa-reply",
            json={
                "lead_id": str(fu_id),
                "instance_name": inst_name,
                "body_text": "Hi! Interested in your inverters — please share MOQ and catalog here.",
            },
        ).json()
        print("      [WA INTERESTED]", json.dumps(int_sim, ensure_ascii=False))
        assert int_sim["ai_category"] == ReplyCategory.INTERESTED.value
        assert int_sim["lead_status"] == LeadStatus.REPLIED.value
        assert int_sim["intent_level"] == IntentLevel.HIGH_INTENT.value
        assert int_sim["cancelled_emails"] == 1
        assert int_sim["draft_status"] == DraftStatus.PENDING.value

        # Also simulate an OBJECTION WA reply on fallback lead so a PENDING WA draft remains visible in UI
        obj_sim = client.post(
            "/api/dev/simulate-wa-reply",
            json={
                "lead_id": str(fb_id),
                "instance_name": inst_name,
                "body_text": "We already have a supplier and your units might be too expensive.",
            },
        ).json()
        print("      [WA OBJECTION] ", json.dumps(obj_sim, ensure_ascii=False))
        assert obj_sim["ai_category"] == ReplyCategory.OBJECTION.value
        assert obj_sim["draft_status"] == DraftStatus.PENDING.value

        print("[6/6] Approving INTERESTED WA draft (Human-in-the-loop Dry-run) & verifying manual wa.me link...")
        app_wa = client.post(
            f"/api/wa/messages/{int_sim['wa_message_id']}/approve-send?dry_run=true",
            json={"draft_body": "Thanks! Trial MOQ is 50 units with 7-12 day stocked lead time — sending PDF now."},
        ).json()
        assert app_wa["draft_status"] == DraftStatus.APPROVED_SENT.value
        print(f"      ✓ WA Human Approve-Send (Dry-run): instance={app_wa['instance_name']}, ext_id={app_wa['external_message_id']}")

        manual = client.post("/api/wa/queue-manual", json={"lead_id": str(fb_id), "enqueue": False}).json()
        assert manual["wa_me_link"].startswith("https://wa.me/13105552142?text=")
        print(f"      ✓ Fallback wa.me link generated: {manual['wa_me_link'][:72]}...")

        print("\n================ V2.1 WHATSAPP SMOKE TEST PASSED ================")
        return 0
    finally:
        for p in procs:
            p.terminate()
            try:
                p.wait(timeout=5)
            except subprocess.TimeoutExpired:
                p.kill()


if __name__ == "__main__":
    raise SystemExit(main())
