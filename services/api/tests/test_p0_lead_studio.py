"""P0 B2B Lead Studio tests:
- Demo/Live isolation & demo data cleanup
- One-click lead discovery & domain/name+phone deduplication
- Dynamic product-anchored research with email verification & no-website fallback
- Structured outreach plan generation, editing persistence, and queue push guards
- Encrypted system settings, masked GET output, and connectivity self-checks
"""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from b2b_core.crypto import decrypt_secret, encrypt_secret, mask_secret
from b2b_core.database import SessionLocal
from b2b_core.enums import EmailVerificationStatus, LeadStatus
from b2b_core.models import (
    AcquisitionTask,
    EmailLog,
    EmailVerification,
    Lead,
    OutreachPlan,
    SendingAccount,
    SystemSettings,
)
from enricher.verifier_client import EmailVerifierClient, VerificationResult
from api.discovery import (
    DiscoveredBusiness,
    DiscoveryProviderError,
    GosomRunnerProvider,
    persist_discovered_businesses,
)
from api.main import app


class FakeVerifierClient(EmailVerifierClient):
    """Deterministic verifier mirroring Go email-verifier red-line rules."""

    def __init__(self) -> None:
        super().__init__("http://fake-verifier:8081")

    def verify_batch(self, emails: list[str]) -> list[VerificationResult]:
        results: list[VerificationResult] = []
        for raw in emails:
            email = raw.strip().lower()
            is_catch_all = "catchall" in email
            is_invalid = email.startswith("bounce@") or "invalid" in email
            if is_invalid:
                status = EmailVerificationStatus.INVALID.value
                deliverable = False
            elif is_catch_all:
                status = EmailVerificationStatus.RISKY.value
                deliverable = True
            else:
                status = EmailVerificationStatus.VALID.value
                deliverable = True
            results.append(
                VerificationResult(
                    email=email,
                    syntax_valid=True,
                    has_mx_records=not is_invalid,
                    mx_records=[] if is_invalid else ["mx1.example.com"],
                    is_disposable=False,
                    is_role_account=email.startswith(("info@", "sales@")),
                    is_catch_all=is_catch_all,
                    smtp_reachable=True,
                    smtp_deliverable=deliverable,
                    smtp_response="250 OK" if deliverable else "550 User unknown",
                    mocked=True,
                    status=status,
                )
            )
        return results


@pytest.fixture()
def p0_env(monkeypatch):
    monkeypatch.setenv("MOCK_LLM", "true")
    monkeypatch.setattr(
        "enricher.pipeline.EmailVerifierClient",
        lambda *args, **kwargs: FakeVerifierClient(),
    )

    db: Session = SessionLocal()
    client = TestClient(app)
    created_lead_ids: list[uuid.UUID] = []
    created_task_ids: list[uuid.UUID] = []
    created_account_ids: list[uuid.UUID] = []

    # Reset singleton system_settings to clean DEMO defaults before each test
    row = db.get(SystemSettings, 1)
    if row is not None:
        row.runtime_mode = "DEMO"
        row.onboarding_completed = False
        row.llm_provider = "deepseek"
        row.llm_base_url = "https://api.deepseek.com/v1"
        row.llm_model = "deepseek-chat"
        row.llm_api_key_enc = None
        row.discovery_provider = "serper_places"
        row.discovery_api_key_enc = None
        row.default_product_desc = None
        db.commit()

    try:
        yield db, client, created_lead_ids, created_task_ids, created_account_ids
    finally:
        db.rollback()
        if created_lead_ids:
            db.execute(delete(EmailLog).where(EmailLog.lead_id.in_(created_lead_ids)))
            db.execute(delete(OutreachPlan).where(OutreachPlan.lead_id.in_(created_lead_ids)))
            db.execute(delete(Lead).where(Lead.id.in_(created_lead_ids)))
        if created_task_ids:
            # Also clean any leads created by those tasks
            db.execute(delete(Lead).where(Lead.task_id.in_(created_task_ids)))
            db.execute(delete(AcquisitionTask).where(AcquisitionTask.id.in_(created_task_ids)))
        if created_account_ids:
            db.execute(delete(SendingAccount).where(SendingAccount.id.in_(created_account_ids)))
        row = db.get(SystemSettings, 1)
        if row is not None:
            row.runtime_mode = "DEMO"
            row.llm_api_key_enc = None
            row.discovery_api_key_enc = None
            row.onboarding_completed = False
        db.commit()
        db.close()


def test_settings_encryption_masking_and_connection_self_check(p0_env):
    db, client, _, _, _ = p0_env

    # Unit-check crypto helper
    enc = encrypt_secret("sk-live-abcdef1234567890")
    assert enc is not None and enc.startswith("enc:v1:")
    assert "abcdef1234567890" not in enc
    assert decrypt_secret(enc) == "sk-live-abcdef1234567890"
    assert mask_secret("sk-live-abcdef1234567890") == "sk-****7890"

    # Save API keys via PUT /api/settings
    res = client.put(
        "/api/settings",
        json={
            "runtime_mode": "DEMO",
            "onboarding_completed": True,
            "llm_provider": "deepseek",
            "llm_base_url": "https://api.deepseek.com/v1",
            "llm_model": "deepseek-chat",
            "llm_api_key": "sk-secret-key-9988",
            "discovery_provider": "serper_places",
            "discovery_api_key": "serper-token-4321",
            "default_product_desc": "UV Gel Polish OEM/Wholesale",
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert body["runtime_mode"] == "DEMO"
    assert body["onboarding_completed"] is True
    assert body["llm_is_configured"] is True
    assert body["llm_api_key_masked"] == "sk-****9988"
    assert "sk-secret-key-9988" not in res.text
    assert body["discovery_is_configured"] is True
    assert body["discovery_api_key_masked"] == "ser****4321"
    assert "serper-token-4321" not in res.text

    # Confirm ciphertext stored in DB, not plaintext
    db.expire_all()
    row = db.get(SystemSettings, 1)
    assert row is not None
    assert row.llm_api_key_enc is not None and row.llm_api_key_enc.startswith("enc:v1:")
    assert "sk-secret-key-9988" not in row.llm_api_key_enc

    # Clear key and verify connection test returns clear unconfigured error
    res_clear = client.put("/api/settings", json={"clear_llm_api_key": True})
    assert res_clear.status_code == 200
    assert res_clear.json()["llm_is_configured"] is False

    test_res = client.post("/api/settings/test-connection", json={"target": "llm"})
    assert test_res.status_code == 200
    check = test_res.json()["checks"]["llm"]
    assert check["ok"] is False
    assert "尚未配置" in check["message"]


def test_one_click_discovery_dedup_and_demo_live_isolation(p0_env):
    db, client, created_lead_ids, created_task_ids, _ = p0_env

    # Create a real LIVE lead to ensure DEMO cleanup NEVER deletes real data
    live_lead = Lead(
        company_name="Real Live Export Buyer Pte Ltd",
        country="Singapore",
        website_url="https://reallivebuyer.example.sg",
        phone="+65 6999 0001",
        is_demo=False,
        status=LeadStatus.SCRAPED.value,
    )
    db.add(live_lead)
    db.commit()
    db.refresh(live_lead)
    created_lead_ids.append(live_lead.id)

    # Create a DEMO acquisition task (sync=True for deterministic test assertion)
    resp = client.post(
        "/api/tasks",
        json={
            "country_market": "Singapore",
            "target_industry": "Nail Salon & Beauty Supply",
            "my_product": "UV Gel Polish OEM/Wholesale",
            "target_count": 10,
            "sources": ["google_maps", "website_crawl"],
            "auto_research": True,
            "auto_generate_plans": False,
            "sync": True,
        },
    )
    assert resp.status_code == 201
    task_data = resp.json()
    task_id = uuid.UUID(task_data["id"])
    created_task_ids.append(task_id)

    assert task_data["is_demo"] is True
    assert task_data["status"] == "COMPLETED"
    assert task_data["discovered_count"] == 10
    assert task_data["researched_count"] == 10
    assert task_data["qualified_count"] >= 7

    # Inspect task detail leads
    detail = client.get(f"/api/tasks/{task_id}").json()
    assert len(detail["leads"]) == 10
    assert all(l["is_demo"] is True for l in detail["leads"])
    assert any(l["customer_type"] for l in detail["leads"])
    assert any(l["recommended_action"] for l in detail["leads"])

    # Verify transparent email verification statuses (VALID + catch_all RISKY + INVALID present)
    all_verifications = [ev for l in detail["leads"] for ev in l["email_verifications"]]
    assert any(ev["status"] == "VALID" and not ev["is_catch_all"] for ev in all_verifications)
    assert any(ev["status"] == "RISKY" and ev["is_catch_all"] for ev in all_verifications)
    assert any(ev["status"] == "INVALID" for ev in all_verifications)

    # Verify deduplication helper skips duplicate domain and duplicate name+phone
    task_row = db.get(AcquisitionTask, task_id)
    assert task_row is not None
    first_lead = detail["leads"][0]
    dupes = [
        DiscoveredBusiness(
            company_name="Duplicate Domain Co",
            website_url=first_lead["website_url"],
            phone="+65 6111 2222",
            country="Singapore",
        ),
        DiscoveredBusiness(
            company_name=first_lead["company_name"],
            website_url=None,
            phone=first_lead["phone"],
            country="Singapore",
        ),
    ]
    new_leads, skipped = persist_discovered_businesses(db, task=task_row, businesses=dupes, is_demo=True)
    assert len(new_leads) == 0
    assert skipped == 2

    # Verify include_demo=false isolates live leads from demo leads
    live_only = client.get("/api/leads", params={"include_demo": "false"}).json()
    live_ids = {item["id"] for item in live_only}
    assert str(live_lead.id) in live_ids
    assert all(item["is_demo"] is False for item in live_only)

    # Clear demo data: deletes demo tasks & leads, preserves live lead!
    clear_res = client.delete("/api/dev/demo-data")
    assert clear_res.status_code == 200
    assert clear_res.json()["deleted_demo_leads"] >= 10
    assert clear_res.json()["deleted_demo_tasks"] >= 1

    db.expire_all()
    assert db.get(Lead, live_lead.id) is not None
    assert db.get(AcquisitionTask, task_id) is None
    created_task_ids.remove(task_id)


def test_dynamic_product_research_and_no_website_fallback(p0_env):
    db, client, created_lead_ids, _, _ = p0_env

    # Lead without website should still be researched cleanly via Google Maps fallback
    no_web_lead = Lead(
        company_name="Orchid Nail Bar Group",
        category="Nail Salon Chain",
        country="Singapore",
        city="Orchard",
        address="18 Orchard Road, Singapore",
        phone="+65 6888 1234",
        rating=4.7,
        review_count=156,
        website_url=None,
        is_demo=True,
        status=LeadStatus.SCRAPED.value,
    )
    db.add(no_web_lead)
    db.commit()
    db.refresh(no_web_lead)
    created_lead_ids.append(no_web_lead.id)

    res = client.post(
        f"/api/leads/{no_web_lead.id}/research",
        json={
            "my_product": "UV Gel Polish Wholesale OEM",
            "target_industry": "Nail Salon & Beauty Supply",
        },
    )
    assert res.status_code == 200
    lead_out = res.json()
    assert lead_out["icp_score"] is not None and lead_out["icp_score"] >= 70
    assert lead_out["customer_type"] in ("美甲连锁店", "连锁门店", "独立门店", "批发经销商")
    assert lead_out["recommended_action"] in ("联系采购", "提供报价", "推荐样品", "调研需求")
    assert lead_out["ai_enrichment"] is not None
    assert "UV Gel Polish Wholesale OEM" in (lead_out["ai_enrichment"]["icp_reason"] or "")


def test_outreach_plan_generation_edit_persistence_and_queue_push(p0_env):
    db, client, created_lead_ids, _, created_account_ids = p0_env

    # Create a verified lead with a VALID non-catch-all email
    lead = Lead(
        company_name="Luxe Nail Lounge Pte Ltd",
        category="Nail Salon Chain & Beauty Supply",
        country="Singapore",
        city="Orchard",
        website_url="https://luxenail.example.sg",
        primary_email="procurement@luxenail.example.sg",
        phone="+65 6222 8899",
        is_demo=True,
        status=LeadStatus.SCRAPED.value,
    )
    db.add(lead)
    db.commit()
    db.refresh(lead)
    created_lead_ids.append(lead.id)

    # Step 1: Research lead (verifies email via FakeVerifierClient)
    r_res = client.post(
        f"/api/leads/{lead.id}/research",
        json={"my_product": "UV Gel Polish Wholesale", "target_industry": "Nail Salon"},
    )
    assert r_res.status_code == 200
    assert r_res.json()["status"] == LeadStatus.VERIFIED.value

    # Step 2: Generate structured outreach plan
    p_res = client.post(
        f"/api/leads/{lead.id}/outreach-plan",
        json={"my_product": "UV Gel Polish Wholesale"},
    )
    assert p_res.status_code == 200
    plan = p_res.json()
    assert plan["status"] == "DRAFT"
    assert "Luxe Nail Lounge" in plan["email_subject"] or "UV Gel Polish" in plan["email_subject"]
    assert len(plan["recommended_products_json"]) >= 2
    assert len(plan["followup_steps_json"]) == 3
    assert [s["day_offset"] for s in plan["followup_steps_json"]] == [0, 3, 7]
    assert len(plan["key_talking_points_json"]) >= 3

    # Step 3: Edit & persist email subject/body via PATCH
    updated_subject = "Custom UV Gel Polish Sample Kit for Luxe Nail Lounge"
    updated_body = "Hi Luxe Nail team,\n\nSharing our custom edited wholesale offer for Singapore salons."
    patch_res = client.patch(
        f"/api/leads/{lead.id}/outreach-plan",
        json={"email_subject": updated_subject, "email_body": updated_body},
    )
    assert patch_res.status_code == 200
    assert patch_res.json()["email_subject"] == updated_subject
    assert patch_res.json()["email_body"] == updated_body
    assert patch_res.json()["status"] == "REVIEWED"

    # Re-fetch to guarantee DB persistence
    get_res = client.get(f"/api/leads/{lead.id}/outreach-plan")
    assert get_res.status_code == 200
    assert get_res.json()["email_subject"] == updated_subject
    assert get_res.json()["email_body"] == updated_body

    # Step 4: Push to queue without active sending account -> graceful prompt
    # Temporarily check if any active account exists in DB
    existing_accounts = db.execute(select(SendingAccount).where(SendingAccount.is_active.is_(True))).scalars().all()
    if not existing_accounts:
        push_no_acct = client.post(f"/api/leads/{lead.id}/outreach-plan/push-to-queue")
        assert push_no_acct.status_code == 200
        assert push_no_acct.json()["queued"] is False
        assert push_no_acct.json()["requires_sending_account"] is True

    # Add active sending account and push -> succeeds and creates EmailLog
    acct = SendingAccount(
        label="Studio Test Outbox",
        from_name="Export Team",
        email=f"studio-{uuid.uuid4().hex[:6]}@outreach.example.com",
        smtp_host="smtp.example.com",
        smtp_username="u",
        smtp_password="p",
        imap_host="imap.example.com",
        imap_username="u",
        imap_password="p",
        daily_limit=40,
        is_active=True,
    )
    db.add(acct)
    db.commit()
    db.refresh(acct)
    created_account_ids.append(acct.id)

    push_ok = client.post(f"/api/leads/{lead.id}/outreach-plan/push-to-queue")
    assert push_ok.status_code == 200
    assert push_ok.json()["queued"] is True
    assert push_ok.json()["plan_status"] == "QUEUED_OR_SENT"

    # Check history endpoint returns the newly queued email log
    hist = client.get(f"/api/leads/{lead.id}/history")
    assert hist.status_code == 200
    assert len(hist.json()["email_logs"]) == 1


def test_gosom_provider_reports_clear_error_when_binary_missing():
    provider = GosomRunnerProvider(bin_path="nonexistent-gosom-binary-xyz", sidecar_url="")
    with pytest.raises(DiscoveryProviderError) as exc_info:
        provider.discover(
            country_market="Singapore",
            target_industry="Nail Salon",
            my_product="UV Gel",
            target_count=10,
        )
    assert "未检测到本地 Gosom" in str(exc_info.value)
