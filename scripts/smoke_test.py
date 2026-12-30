#!/usr/bin/env python3
"""Phase 5 End-to-End Smoke Test:
1. Import infra/samples/gosom_sample.csv via FastAPI (/api/leads/import-gosom)
2. Enrich leads (website crawl + Go email-verifier on :8081 + Mock LLM icebreaker)
3. Provision 2 subdomain sending accounts + 2-step plain-text sequence
4. Enroll verified leads & run Dry-run multi-inbox rotation dispatch
5. Simulate Typebot Webhook (/api/webhooks/typebot)
6. Verify lead becomes SURVEYED + HIGH_INTENT and Step 2 follow-up is CANCELLED
"""

from __future__ import annotations

import datetime as dt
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
from b2b_core.enums import EmailLogStatus, IntentLevel, LeadStatus
from b2b_core.models import EmailLog, EmailSequence, Lead, SendingAccount
from enricher.pipeline import enrich_lead
from enricher.verifier_client import EmailVerifierClient

ROOT = pathlib.Path(__file__).resolve().parents[1]
SAMPLE_CSV = ROOT / "infra" / "samples" / "gosom_sample.csv"
VERIFIER_URL = os.getenv("LOCAL_EMAIL_VERIFIER_URL", "http://127.0.0.1:8081")
API_URL = os.getenv("SMOKE_API_URL", "http://127.0.0.1:8000")


def wait_for_health(url: str, timeout: float = 25.0) -> None:
    deadline = time.monotonic() + timeout
    last_err = ""
    while time.monotonic() < deadline:
        try:
            r = httpx.get(url, timeout=2.0)
            if r.status_code == 200:
                return
            last_err = f"HTTP {r.status_code}"
        except Exception as exc:  # noqa: BLE001
            last_err = str(exc)
        time.sleep(0.4)
    raise RuntimeError(f"Service did not become healthy at {url}: {last_err}")


def start_if_needed(health_url: str, cmd: list[str], cwd: pathlib.Path, env: dict[str, str]):
    try:
        r = httpx.get(health_url, timeout=1.0)
        if r.status_code == 200:
            return None
    except Exception:  # noqa: BLE001
        pass
    proc = subprocess.Popen(
        cmd,
        cwd=str(cwd),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    wait_for_health(health_url)
    return proc


def main() -> int:
    env = os.environ.copy()
    env.setdefault("MOCK_SMTP_CHECK", "true")
    env.setdefault("MOCK_LLM", "true")
    env.setdefault("MAILER_DRY_RUN", "true")
    env.setdefault("IGNORE_TIMEZONE_WINDOW", "true")
    env.setdefault("EMAIL_VERIFIER_URL", VERIFIER_URL)
    env.setdefault("PORT", "8081")

    procs: list[subprocess.Popen] = []
    try:
        print("[1/6] Ensuring Go email-verifier (:8081) and FastAPI (:8000) are running...")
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

        # Clean previous smoke-test sample rows so smoke-test is cleanly repeatable
        with SessionLocal() as db:
            db.execute(delete(Lead).where(Lead.google_place_id.in_(["10001", "10002", "10003"])))
            db.execute(delete(Lead).where(Lead.website_url.ilike("%sunpeaksolar.example.com%")))
            db.execute(delete(SendingAccount).where(SendingAccount.email.ilike("smoke-%@outreach-%.example.com")))
            db.execute(delete(EmailSequence).where(EmailSequence.name == "Smoke Test Cold Outreach"))
            db.commit()

        client = httpx.Client(base_url=API_URL, timeout=30.0)

        print("[2/6] Importing infra/samples/gosom_sample.csv via POST /api/leads/import-gosom...")
        imp = client.post(
            "/api/leads/import-gosom",
            files={"file": ("gosom_sample.csv", SAMPLE_CSV.read_bytes(), "text/csv")},
        )
        imp.raise_for_status()
        imp_data = imp.json()
        assert imp_data["imported"] == 3, f"Expected 3 imported leads, got {imp_data}"
        lead_ids = [uuid.UUID(lid) for lid in imp_data["lead_ids"]]
        print(f"      Imported {imp_data['imported']} leads (skipped duplicates: {imp_data['skipped_duplicates']})")

        print("[3/6] Running Crawl4AI/Mock Enrich + Go Email Verifier + Mock LLM Icebreaker...")
        verifier_client = EmailVerifierClient(VERIFIER_URL)
        with SessionLocal() as db:
            for lid in lead_ids:
                lead = db.get(Lead, lid)
                assert lead is not None
                summary = enrich_lead(
                    db=db,
                    lead=lead,
                    verifier_client=verifier_client,
                    mock_llm=True,
                    prefer_crawl4ai=False,
                )
                assert summary.lead_status == LeadStatus.VERIFIED.value, f"Lead not VERIFIED: {summary}"
                assert summary.primary_email is not None
                print(
                    f"      ✓ {summary.company_name} -> {summary.primary_email} | tz={lead.timezone} | type={summary.company_type}"
                )

        print("[4/6] Creating 2 subdomain sending accounts & 2-step plain-text sequence, enrolling & Dry-run dispatching...")
        suffix = uuid.uuid4().hex[:6]
        for idx in (1, 2):
            acc_resp = client.post(
                "/api/sending-accounts",
                json={
                    "label": f"Smoke Subdomain {idx}",
                    "from_name": f"Alex {idx}",
                    "email": f"smoke-{suffix}-{idx}@outreach-{idx}.example.com",
                    "smtp_host": "smtp.example.com",
                    "smtp_port": 587,
                    "smtp_username": f"smoke-{suffix}-{idx}@outreach-{idx}.example.com",
                    "smtp_password": "dry-run-password",
                    "imap_host": "imap.example.com",
                    "imap_port": 993,
                    "imap_username": f"smoke-{suffix}-{idx}@outreach-{idx}.example.com",
                    "imap_password": "dry-run-password",
                    "daily_limit": 40,
                },
            )
            acc_resp.raise_for_status()

        seq_resp = client.post(
            "/api/sequences",
            json={
                "name": "Smoke Test Cold Outreach",
                "steps": [
                    {
                        "step_number": 1,
                        "delay_days": 0,
                        "subject_template": "Wholesale partnership inquiry for {{company_name}}",
                        "body_template": "{{icebreaker}}\n\nQuick 60s survey: {{survey_link}}",
                    },
                    {
                        "step_number": 2,
                        "delay_days": 3,
                        "subject_template": "Re: Wholesale partnership inquiry for {{company_name}}",
                        "body_template": "Following up — drop your MOQ specs here: {{survey_link}}",
                    },
                ],
            },
        )
        seq_resp.raise_for_status()
        seq_id = seq_resp.json()["id"]
        client.post(f"/api/sequences/{seq_id}/start").raise_for_status()

        enroll = client.post(
            f"/api/sequences/{seq_id}/enroll",
            json={"lead_ids": [str(lid) for lid in lead_ids]},
        )
        enroll.raise_for_status()
        enroll_data = enroll.json()
        assert enroll_data["enrolled_leads"] == 3 and enroll_data["queued_emails"] == 6, enroll_data

        # Make Step 1 emails due immediately for Dry-run dispatch demo
        with SessionLocal() as db:
            step1_logs = db.execute(
                select(EmailLog).where(
                    EmailLog.sequence_id == uuid.UUID(seq_id),
                    EmailLog.step_number == 1,
                )
            ).scalars().all()
            past = dt.datetime.now(dt.timezone.utc) - dt.timedelta(seconds=5)
            for l in step1_logs:
                l.scheduled_at = past
            db.commit()

        disp = client.post("/api/mailer/dispatch-now?max_batch=10&dry_run=true&ignore_timezone_window=true")
        disp.raise_for_status()
        disp_data = disp.json()
        sent_outcomes = [o for o in disp_data["outcomes"] if o["status"] == EmailLogStatus.SENT.value]
        assert len(sent_outcomes) == 3, f"Expected 3 dry-run sends, got {disp_data}"
        rotated_accounts = {o["sending_account_email"] for o in sent_outcomes}
        assert len(rotated_accounts) >= 2, f"Expected rotation across >=2 accounts, got {rotated_accounts}"
        print(f"      ✓ Dry-run dispatched {len(sent_outcomes)} Step-1 emails across {len(rotated_accounts)} rotated inboxes")

        print("[5/6] Simulating Typebot Webhook (/api/webhooks/typebot) for lead #1...")
        target_lead_id = lead_ids[0]
        secret = os.getenv("TYPEBOT_WEBHOOK_SECRET") or get_settings().typebot_webhook_secret
        wh = client.post(
            "/api/webhooks/typebot",
            json={
                "lead_id": str(target_lead_id),
                "result_id": f"smoke-tb-{suffix}",
                "purchase_volume": "2x 40HQ containers / quarter",
                "pain_points": "Long supplier lead time & inconsistent UL stock",
                "budget_range": "$180,000 - $320,000",
                "answers": {"incoterms": "FOB Shenzhen", "sample_requested": True},
            },
            headers={"X-Webhook-Secret": secret},
        )
        wh.raise_for_status()
        wh_data = wh.json()
        assert wh_data["lead_status"] == LeadStatus.SURVEYED.value, wh_data
        assert wh_data["intent_level"] == IntentLevel.HIGH_INTENT.value, wh_data
        assert wh_data["cancelled_followups"] == 1, wh_data
        print(
            f"      ✓ Lead {target_lead_id} upgraded -> status={wh_data['lead_status']}, "
            f"intent={wh_data['intent_level']}, cancelled_followups={wh_data['cancelled_followups']}"
        )

        print("[6/6] Verifying Dashboard, Inbox, and cancelled Step-2 state...")
        with SessionLocal() as db:
            step2 = db.execute(
                select(EmailLog).where(
                    EmailLog.lead_id == target_lead_id,
                    EmailLog.step_number == 2,
                )
            ).scalar_one()
            assert step2.status == EmailLogStatus.CANCELLED.value

        dash = client.get("/api/dashboard/stats").json()
        inbox = client.get("/api/inbox").json()
        assert dash["survey_responses_count"] >= 1
        assert any(item["lead_id"] == str(target_lead_id) for item in inbox)

        print("\n================ SMOKE TEST PASSED ================")
        print(
            f"Dashboard: total_leads={dash['total_leads']}, valid_verified={dash['valid_verified_leads']}, "
            f"emails_sent={dash['emails_sent']}, delivery_rate={dash['delivery_rate']}%, "
            f"survey_responses={dash['survey_responses_count']}, alerts={dash['circuit_breaker_alerts_count']}"
        )
        print(f"Inbox High-Intent Items: {len(inbox)}")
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
