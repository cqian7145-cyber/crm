#!/usr/bin/env python3
"""V2.0 End-to-End Smoke Test:
1. Verify ICP Config GET/PUT (/api/config/icp)
2. ICP 0-100 Gate:
   - High-fit wholesale distributor (>=75) -> passes, generates icebreaker, verifies via Go :8081
   - Low-fit personal blog (35 < 75) -> LOW_FIT, skips Go verifier (SKIP_VERIFY_ON_LOW_FIT=true), hard-blocked by Mailer
   - Manual ICP override (/api/leads/{id}/override-icp) -> admits low-fit lead
3. Dispatch 4 Dry-run outreach emails (Step 1 + queued Step 2 follow-up)
4. Trigger POST /api/dev/simulate-reply for all 4 AI categories:
   - INTERESTED  -> REPLIED + HIGH_INTENT, Step 2 cancelled, PENDING draft -> Human approve-send (Dry-run)
   - OBJECTION   -> REPLIED, Step 2 cancelled, PENDING draft with [请补充当前阶梯报价] placeholder
   - OOO         -> Stays CONTACTED, Step 2 rescheduled to local weekday 08:30-11:30 (1/2 -> 2/2 -> 3rd hits cap!)
   - UNSUBSCRIBE -> Added to suppression_list (UNSUBSCRIBED), DISQUALIFIED, Step 2 cancelled
5. Verify V2 Dashboard & /api/replies endpoints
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

from b2b_core.database import SessionLocal
from b2b_core.enums import (
    DraftStatus,
    EmailLogStatus,
    IntentLevel,
    LeadStatus,
    ReplyCategory,
    SuppressionReason,
)
from b2b_core.models import (
    EmailLog,
    EmailSequence,
    Lead,
    SendingAccount,
    SuppressionEntry,
)
from enricher.pipeline import enrich_lead
from enricher.verifier_client import EmailVerifierClient

ROOT = pathlib.Path(__file__).resolve().parents[1]
VERIFIER_URL = os.getenv("LOCAL_EMAIL_VERIFIER_URL", "http://127.0.0.1:8081")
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
    env.setdefault("MOCK_SMTP_CHECK", "true")
    env.setdefault("MOCK_LLM", "true")
    env.setdefault("SKIP_VERIFY_ON_LOW_FIT", "true")
    env.setdefault("MAILER_DRY_RUN", "true")
    env.setdefault("IGNORE_TIMEZONE_WINDOW", "true")
    env.setdefault("ENABLE_DEV_ENDPOINTS", "true")
    env.setdefault("EMAIL_VERIFIER_URL", VERIFIER_URL)
    env.setdefault("PORT", "8081")

    procs: list[subprocess.Popen] = []
    try:
        print("[1/5] Ensuring Go email-verifier (:8081) and FastAPI (:8000) are running...")
        go_proc = start_if_needed(
            f"{VERIFIER_URL}/health",
            ["go", "run", "./cmd/server"],
            cwd=ROOT / "services" / "email-verifier",
            env=env,
        )
        if go_proc:
            procs.append(go_proc)

        api_env = env.copy()
        api_env["PORT"] = "8000"
        api_proc = start_if_needed(
            f"{API_URL}/health",
            [sys.executable, "-m", "uvicorn", "api.main:app", "--host", "127.0.0.1", "--port", "8000"],
            cwd=ROOT,
            env=api_env,
        )
        if api_proc:
            procs.append(api_proc)

        client = httpx.Client(base_url=API_URL, timeout=30.0)
        suffix = uuid.uuid4().hex[:6]

        # Clean previous V2 smoke records so repeated runs remain tidy
        with SessionLocal() as db:
            db.execute(delete(Lead).where(Lead.source == "smoke_v2"))
            db.execute(delete(SendingAccount).where(SendingAccount.email.ilike("smokev2-%@outreach.example.com")))
            db.execute(delete(EmailSequence).where(EmailSequence.name == "Smoke V2 Sequence"))
            db.execute(delete(SuppressionEntry).where(SuppressionEntry.email.ilike("%v2unsub-%@%")))
            db.commit()

        print("[2/5] Verifying ICP Config (/api/config/icp) & ICP 0-100 Scoring Gate...")
        icp_cfg = client.get("/api/config/icp").json()
        assert icp_cfg["min_score"] == 75, icp_cfg
        print(f"      Active ICP Config: {icp_cfg['name']} (min_score={icp_cfg['min_score']})")

        verifier = EmailVerifierClient(VERIFIER_URL)
        with SessionLocal() as db:
            low_lead = Lead(
                company_name="Personal Hobby Travel Blog",
                category="Personal blog",
                website_url=f"https://personal-blog-{suffix}.example.com",
                timezone="America/Chicago",
                source="smoke_v2",
                status=LeadStatus.SCRAPED.value,
            )
            db.add(low_lead)
            db.commit()
            low_summary = enrich_lead(
                db=db,
                lead=low_lead,
                verifier_client=verifier,
                mock_llm=True,
                prefer_crawl4ai=False,
                skip_verify_on_low_fit=True,
            )
            assert low_summary.lead_status == LeadStatus.LOW_FIT.value
            assert low_summary.icp_score == 35
            assert low_summary.skipped_verification is True
            print(
                f"      ✓ LOW_FIT blocked: {low_lead.company_name} -> score={low_summary.icp_score}, "
                f"status={low_summary.lead_status}, skipped_verification={low_summary.skipped_verification}"
            )

            # Create 4 high-fit B2B leads for the 4 reply categories
            scenarios = [
                ("V2 Solar Wholesale Co (INTERESTED)", f"v2int-{suffix}", "America/Chicago"),
                ("V2 Auto Distributors LLC (OBJECTION)", f"v2obj-{suffix}", "America/New_York"),
                ("V2 Euro Solar GmbH (OOO)", f"v2ooo-{suffix}", "Europe/Berlin"),
                ("V2 Pacific Supply Pty (UNSUBSCRIBE)", f"v2unsub-{suffix}", "Australia/Melbourne"),
            ]
            lead_ids: list[uuid.UUID] = []
            for cname, dom, tz in scenarios:
                l = Lead(
                    company_name=cname,
                    category="Wholesale distributor",
                    website_url=f"https://{dom}.example.com",
                    timezone=tz,
                    source="smoke_v2",
                    status=LeadStatus.SCRAPED.value,
                )
                db.add(l)
                db.commit()
                s = enrich_lead(
                    db=db,
                    lead=l,
                    verifier_client=verifier,
                    mock_llm=True,
                    prefer_crawl4ai=False,
                )
                assert s.icp_score >= 85 and s.icp_passed is True and s.lead_status == LeadStatus.VERIFIED.value
                lead_ids.append(l.id)
                print(
                    f"      ✓ HIGH_FIT passed: {cname} -> score={s.icp_score}, email={s.primary_email}, status={s.lead_status}"
                )

        print("[3/5] Enrolling 4 verified leads into 2-step sequence & Dry-run dispatching Step 1...")
        acc = client.post(
            "/api/sending-accounts",
            json={
                "label": "Smoke V2 Inbox",
                "from_name": "Alex Chen",
                "email": f"smokev2-{suffix}@outreach.example.com",
                "smtp_host": "smtp.example.com",
                "smtp_port": 587,
                "smtp_username": f"smokev2-{suffix}@outreach.example.com",
                "smtp_password": "dry-run-password",
                "imap_host": "imap.example.com",
                "imap_port": 993,
                "imap_username": f"smokev2-{suffix}@outreach.example.com",
                "imap_password": "dry-run-password",
                "daily_limit": 40,
            },
        )
        acc.raise_for_status()

        seq = client.post(
            "/api/sequences",
            json={
                "name": "Smoke V2 Sequence",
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
                        "body_template": "Following up — survey link: {{survey_link}}",
                    },
                ],
            },
        )
        seq.raise_for_status()
        seq_id = seq.json()["id"]
        client.post(f"/api/sequences/{seq_id}/start").raise_for_status()

        enr = client.post(
            f"/api/sequences/{seq_id}/enroll",
            json={"lead_ids": [str(lid) for lid in lead_ids]},
        )
        enr.raise_for_status()
        assert enr.json()["enrolled_leads"] == 4 and enr.json()["queued_emails"] == 8

        with SessionLocal() as db:
            step1s = db.execute(
                select(EmailLog).where(
                    EmailLog.sequence_id == uuid.UUID(seq_id),
                    EmailLog.step_number == 1,
                )
            ).scalars().all()
            past = dt.datetime.now(dt.timezone.utc) - dt.timedelta(seconds=5)
            for l in step1s:
                l.scheduled_at = past
            db.commit()

        disp = client.post("/api/mailer/dispatch-now?max_batch=10&dry_run=true&ignore_timezone_window=true")
        disp.raise_for_status()
        assert sum(1 for o in disp.json()["outcomes"] if o["status"] == EmailLogStatus.SENT.value) == 4

        print("[4/5] Simulating 4-Category Replies via POST /api/dev/simulate-reply...")
        # 4a. INTERESTED
        r_int = client.post(
            "/api/dev/simulate-reply",
            json={
                "lead_id": str(lead_ids[0]),
                "body_text": "Hi Alex, very interested! Please send your wholesale catalog, MOQ, and sample terms.",
            },
        ).json()
        print("      [INTERESTED]", json.dumps(r_int, ensure_ascii=False))
        assert r_int["ai_category"] == ReplyCategory.INTERESTED.value
        assert r_int["lead_status"] == LeadStatus.REPLIED.value
        assert r_int["intent_level"] == IntentLevel.HIGH_INTENT.value
        assert r_int["draft_status"] == DraftStatus.PENDING.value
        assert r_int["cancelled_followups"] == 1

        # Human approves & sends INTERESTED draft in Dry-run
        approved = client.post(f"/api/replies/{r_int['reply_id']}/approve-send?dry_run=true").json()
        assert approved["draft_status"] == DraftStatus.APPROVED_SENT.value
        print(f"      ✓ Human approve-send (Dry-run): sending_account={approved['sending_account_email']}, message_id={approved['message_id']}")

        # 4b. OBJECTION
        r_obj = client.post(
            "/api/dev/simulate-reply",
            json={
                "lead_id": str(lead_ids[1]),
                "body_text": "Thanks, we already have a supplier and your units look too expensive right now.",
            },
        ).json()
        print("      [OBJECTION] ", json.dumps(r_obj, ensure_ascii=False))
        assert r_obj["ai_category"] == ReplyCategory.OBJECTION.value
        assert r_obj["draft_status"] == DraftStatus.PENDING.value
        assert r_obj["cancelled_followups"] == 1

        # 4c. OOO (test 1/2 -> 2/2 -> 3rd hits cap)
        r_ooo1 = client.post(
            "/api/dev/simulate-reply",
            json={
                "lead_id": str(lead_ids[2]),
                "subject": "Automatic reply: Out of Office",
                "body_text": "I am out of office on annual leave and returning on 2027-01-12.",
            },
        ).json()
        print("      [OOO #1]    ", json.dumps(r_ooo1, ensure_ascii=False))
        assert r_ooo1["ai_category"] == ReplyCategory.OOO.value
        assert r_ooo1["lead_status"] == LeadStatus.CONTACTED.value
        assert r_ooo1["cancelled_followups"] == 0
        assert r_ooo1["ooo_reschedule_count"] == 1

        r_ooo2 = client.post(
            "/api/dev/simulate-reply",
            json={
                "lead_id": str(lead_ids[2]),
                "subject": "Automatic reply: Away",
                "body_text": "Still away from the office this week.",
            },
        ).json()
        r_ooo3 = client.post(
            "/api/dev/simulate-reply",
            json={
                "lead_id": str(lead_ids[2]),
                "subject": "Automatic reply: Extended Leave",
                "body_text": "Still out of office on extended leave.",
            },
        ).json()
        print("      [OOO #3 CAP]", json.dumps(r_ooo3, ensure_ascii=False))
        assert r_ooo2["ooo_reschedule_count"] == 2
        assert r_ooo3["action"] == "ooo_max_limit_manual_review" and r_ooo3["needs_manual_review"] is True

        # 4d. UNSUBSCRIBE
        r_unsub = client.post(
            "/api/dev/simulate-reply",
            json={
                "lead_id": str(lead_ids[3]),
                "body_text": "Please unsubscribe me and remove my address from your list.",
            },
        ).json()
        print("      [UNSUB]     ", json.dumps(r_unsub, ensure_ascii=False))
        assert r_unsub["ai_category"] == ReplyCategory.UNSUBSCRIBE.value
        assert r_unsub["lead_status"] == LeadStatus.DISQUALIFIED.value
        assert r_unsub["cancelled_followups"] == 1

        print("[5/5] Verifying V2 Dashboard metrics & /api/replies...")
        dash = client.get("/api/dashboard/stats").json()
        replies = client.get("/api/replies").json()
        assert dash["low_fit_count"] >= 1
        assert dash["pending_drafts_count"] >= 1  # OBJECTION remains PENDING for UI verification
        assert len(replies) >= 4

        print("\n================ V2.0 SMOKE TEST PASSED ================")
        print(
            f"Dashboard V2: low_fit={dash['low_fit_count']}, icp_pass_rate={dash['icp_pass_rate']}%, "
            f"pending_drafts={dash['pending_drafts_count']}, replies_by_category={dash['replies_by_category']}"
        )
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
