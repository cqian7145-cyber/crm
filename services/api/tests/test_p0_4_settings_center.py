"""P0-4 backend tests: tiered runtime modes, LIVE_DISCOVERY send lock, Pre-flight, DNS health, SMTP/IMAP probe."""

from __future__ import annotations

import uuid

from fastapi.testclient import TestClient

from b2b_core.database import SessionLocal
from b2b_core.enums import EmailVerificationStatus, LeadStatus, OutreachPlanStatus
from b2b_core.models import EmailLog, EmailVerification, Lead, OutreachPlan, SendingAccount
from b2b_core.system_settings import get_or_create_system_settings
from api.main import app


def _reset_settings_to_demo():
    with SessionLocal() as db:
        row = get_or_create_system_settings(db)
        row.runtime_mode = "DEMO"
        row.llm_api_key_enc = None
        row.discovery_api_key_enc = None
        row.web_search_api_key_enc = None
        row.webhook_secret_enc = None
        row.onboarding_completed = True
        db.commit()


def test_p0_4_tiered_runtime_modes_and_live_discovery_locks_auto_send(monkeypatch):
    # Stand in for verified providers. The unpatched readiness policy is tested separately.
    monkeypatch.setattr("api.routers.settings.validate_live_settings",lambda db,mode:None)
    client = TestClient(app)
    _reset_settings_to_demo()

    # 1. Persist unified settings fields & encrypted keys
    put_resp = client.put(
        "/api/settings",
        json={
            "runtime_mode": "LIVE_DISCOVERY",
            "default_country_market": "Singapore",
            "default_target_industry": "Nail Salon & Beauty Supply",
            "default_product_desc": "UV Gel Polish OEM/Wholesale",
            "company_intro": "10-year GMP cosmetic manufacturer in Guangzhou.",
            "typebot_survey_url": "https://survey.example.com/nail-b2b",
            "web_search_api_key": "serper-web-secret-9988",
            "webhook_secret": "whsec_demo_12345678",
        },
    )
    assert put_resp.status_code == 200
    body = put_resp.json()
    assert body["runtime_mode"] == "LIVE_DISCOVERY"
    assert body["default_country_market"] == "Singapore"
    assert body["default_target_industry"] == "Nail Salon & Beauty Supply"
    assert body["company_intro"] == "10-year GMP cosmetic manufacturer in Guangzhou."
    assert body["typebot_survey_url"] == "https://survey.example.com/nail-b2b"
    assert body["web_search_configured"] is True
    assert "9988" in (body["web_search_api_key_masked"] or "")
    assert "serper-web-secret-9988" not in (body["web_search_api_key_masked"] or "")
    assert body["webhook_secret_configured"] is True
    assert "whsec_demo_12345678" not in (body["webhook_secret_masked"] or "")

    # 2. Create a valid lead + DRAFT outreach plan and verify LIVE_DISCOVERY blocks auto-queue
    lead_id = None
    plan_id = None
    try:
        with SessionLocal() as db:
            lead = Lead(
                company_name="P0-4 Lock Test Salon Pte Ltd",
                country="Singapore",
                website_url="https://p04-lock-test.example.com",
                primary_email="buyer@p04-lock-test.example.com",
                status=LeadStatus.VERIFIED.value,
                icp_score=91,
                is_demo=True,
            )
            db.add(lead)
            db.flush()
            ev = EmailVerification(
                lead_id=lead.id,
                email="buyer@p04-lock-test.example.com",
                syntax_valid=True,
                has_mx_records=True,
                is_disposable=False,
                is_catch_all=False,
                status=EmailVerificationStatus.VALID.value,
                mocked=True,
            )
            db.add(ev)
            plan = OutreachPlan(
                lead_id=lead.id,
                email_subject="UV Gel OEM Sample Kit",
                email_body="Hi team, happy to share samples.",
                recommended_products_json=[],
                followup_steps_json=[],
                key_talking_points_json=[],
                status=OutreachPlanStatus.DRAFT.value,
            )
            db.add(plan)
            db.commit()
            lead_id = lead.id
            plan_id = plan.id

        # Attempt auto-queue under LIVE_DISCOVERY -> MUST be blocked with LIVE_DISCOVERY_LOCKED
        q_resp = client.post(f"/api/outreach/plans/{plan_id}/approve-queue", json={})
        assert q_resp.status_code == 200
        q_data = q_resp.json()
        assert q_data["queued"] is False
        assert q_data["blocked"] is True
        assert q_data["block_code"] == "LIVE_DISCOVERY_LOCKED"

        # Confirm zero rows written to email_logs
        with SessionLocal() as db:
            logs_count = db.query(EmailLog).filter(EmailLog.lead_id == lead_id).count()
            assert logs_count == 0

        # Manual-sent MUST still work under LIVE_DISCOVERY
        m_resp = client.post(f"/api/outreach/plans/{plan_id}/mark-manual-sent", json={})
        assert m_resp.status_code == 200
        assert m_resp.json()["status"] == OutreachPlanStatus.REVIEWED.value
    finally:
        with SessionLocal() as db:
            if lead_id:
                lead = db.get(Lead, lead_id)
                if lead:
                    db.delete(lead)
            db.commit()
        _reset_settings_to_demo()


def test_p0_4_preflight_sending_accounts_dns_health_and_smtp_probe():
    client = TestClient(app)
    _reset_settings_to_demo()

    # 1. Pre-flight check with no keys/accounts
    pf_resp = client.post("/api/settings/test-connection", json={"target": "all"})
    assert pf_resp.status_code == 200
    pf = pf_resp.json()
    assert "checks" in pf
    assert "llm" in pf["checks"]
    assert "discovery" in pf["checks"]
    assert "web_search" in pf["checks"]
    assert "email_verifier" in pf["checks"]
    assert "sending_accounts" in pf["checks"]
    assert "live_discovery_ready" in pf
    assert "live_full_ready" in pf
    assert pf["live_full_ready"] is False

    # 2. DNS health endpoint: valid domain format + invalid domain format (never 500)
    dns_invalid = client.post("/api/settings/dns-health", json={"domain": "not a domain"})
    assert dns_invalid.status_code == 200
    assert dns_invalid.json()["overall_status"] == "red"

    dns_valid = client.post("/api/settings/dns-health", json={"domain": "sales@example.com"})
    assert dns_valid.status_code == 200
    d_body = dns_valid.json()
    assert d_body["domain"] == "example.com"
    assert d_body["overall_status"] in ("green", "yellow", "red")
    assert set(d_body["checks"].keys()) == {"mx", "spf", "dmarc"}
    for key in ("mx", "spf", "dmarc"):
        assert d_body["checks"][key]["status"] in ("green", "yellow", "red")
        assert isinstance(d_body["checks"][key]["summary"], str)

    # 3. Sending account SMTP/IMAP test probe returns structured non-500 response
    acct_id = None
    unique_email = f"p04-probe-{uuid.uuid4().hex[:8]}@nonexistent-probe.invalid"
    try:
        create_resp = client.post(
            "/api/sending-accounts",
            json={
                "label": "P0-4 Probe Subdomain",
                "from_name": "Probe Sender",
                "email": unique_email,
                "smtp_host": "127.0.0.1",
                "smtp_port": 19999,
                "smtp_use_tls": False,
                "smtp_username": unique_email,
                "smtp_password": "dummy",
                "imap_host": "127.0.0.1",
                "imap_port": 19998,
                "imap_use_ssl": False,
                "imap_username": unique_email,
                "imap_password": "dummy",
                "daily_limit": 40,
            },
        )
        assert create_resp.status_code == 201
        acct_id = create_resp.json()["id"]

        probe_resp = client.post(f"/api/sending-accounts/{acct_id}/test-connection")
        assert probe_resp.status_code == 200
        p_data = probe_resp.json()
        assert p_data["ok"] is False
        assert p_data["smtp"]["ok"] is False
        assert p_data["imap"]["ok"] is False
        assert "latency_ms" in p_data["smtp"]
        assert "latency_ms" in p_data["imap"]

        # sending_accounts check should now detect the healthy active account
        sa_check = client.post("/api/settings/test-connection", json={"target": "sending_accounts"})
        assert sa_check.status_code == 200
        assert sa_check.json()["checks"]["sending_accounts"]["ok"] is True
    finally:
        if acct_id:
            with SessionLocal() as db:
                acct = db.get(SendingAccount, uuid.UUID(acct_id))
                if acct:
                    db.delete(acct)
                    db.commit()
        _reset_settings_to_demo()
