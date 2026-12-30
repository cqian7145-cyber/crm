"""V3.2 DocuSeal Sample Agreement / PI E-Sign & Deal Closing State Machine Tests."""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from b2b_core.database import SessionLocal
from b2b_core.enums import (
    DraftStatus,
    ESignDocType,
    ESignDocumentStatus,
    EmailLogStatus,
    EmailVerificationStatus,
    LeadStatus,
    ReplyCategory,
    WADirection,
    WAMessageStatus,
    WATriggerType,
)
from b2b_core.models import (
    ESignDocument,
    ESignWebhookEvent,
    EmailLog,
    EmailReply,
    EmailVerification,
    Lead,
    WAMessage,
)
from api.main import app


@pytest.fixture()
def v32_env(monkeypatch):
    monkeypatch.setenv("MOCK_ESIGN", "true")
    monkeypatch.setenv("DOCUSEAL_WEBHOOK_SECRET", "test-docuseal-secret-v32")
    monkeypatch.setenv("ENABLE_DEV_ENDPOINTS", "true")

    db: Session = SessionLocal()
    created_lead_ids: list[uuid.UUID] = []
    created_event_keys: list[str] = []
    client = TestClient(app)

    try:
        yield db, client, created_lead_ids, created_event_keys
    finally:
        if created_lead_ids:
            doc_sub_ids = (
                db.execute(
                    select(ESignDocument.external_submission_id).where(
                        ESignDocument.lead_id.in_(created_lead_ids)
                    )
                )
                .scalars()
                .all()
            )
            if doc_sub_ids:
                db.execute(
                    delete(ESignWebhookEvent).where(
                        ESignWebhookEvent.external_submission_id.in_(doc_sub_ids)
                    )
                )
            db.execute(delete(ESignDocument).where(ESignDocument.lead_id.in_(created_lead_ids)))
            db.execute(delete(EmailReply).where(EmailReply.lead_id.in_(created_lead_ids)))
            db.execute(delete(EmailLog).where(EmailLog.lead_id.in_(created_lead_ids)))
            db.execute(delete(WAMessage).where(WAMessage.lead_id.in_(created_lead_ids)))
            db.execute(delete(EmailVerification).where(EmailVerification.lead_id.in_(created_lead_ids)))
            db.execute(delete(Lead).where(Lead.id.in_(created_lead_ids)))
        if created_event_keys:
            db.execute(delete(ESignWebhookEvent).where(ESignWebhookEvent.event_key.in_(created_event_keys)))
        db.commit()
        db.close()


def _create_lead_with_pending_outreach(db: Session, created_lead_ids: list[uuid.UUID], company: str) -> tuple[Lead, EmailLog, WAMessage, EmailReply]:
    suffix = uuid.uuid4().hex[:6]
    email = f"buyer.{suffix}@solardist.example.com"
    lead = Lead(
        company_name=company,
        website_url=f"https://solardist-{suffix}.example.com",
        primary_email=email,
        phone_e164=f"+1310555{suffix[:4].replace('a','1').replace('b','2').replace('c','3').replace('d','4').replace('e','5').replace('f','6')}",
        status=LeadStatus.REPLIED.value,
        intent_level="HIGH_INTENT",
        source="v32_pytest",
    )
    db.add(lead)
    db.flush()
    created_lead_ids.append(lead.id)

    ev = EmailVerification(
        lead_id=lead.id,
        email=email,
        syntax_valid=True,
        has_mx_records=True,
        mx_records=["mx1.solardist.example.com"],
        is_disposable=False,
        is_role_account=False,
        is_catch_all=False,
        smtp_reachable=True,
        smtp_deliverable=True,
        mocked=True,
        status=EmailVerificationStatus.VALID.value,
    )
    db.add(ev)
    db.flush()

    queued_email = EmailLog(
        lead_id=lead.id,
        email_verification_id=ev.id,
        step_number=2,
        recipient_email=email,
        subject="Follow-up on solar catalog",
        body_text="Checking in on your sample order.",
        scheduled_at=dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=2),
        status=EmailLogStatus.QUEUED.value,
    )
    pending_wa = WAMessage(
        lead_id=lead.id,
        direction=WADirection.OUTBOUND.value,
        trigger_type=WATriggerType.EMAIL_FOLLOWUP.value,
        remote_jid="13105550199@s.whatsapp.net",
        body_text="Quick WA follow-up on your solar panel quote.",
        scheduled_at=dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=1),
        status=WAMessageStatus.PENDING.value,
    )
    reply = EmailReply(
        lead_id=lead.id,
        message_id=f"<reply-{suffix}@solardist.example.com>",
        sender_email=email,
        subject="Re: 400W Solar Panel wholesale inquiry",
        body_text="Please send us a sample agreement for 2 units of SP-400.",
        ai_category=ReplyCategory.INTERESTED.value,
        ai_confidence=0.95,
        ai_summary="Buyer requested sample agreement.",
        draft_subject="Re: 400W Solar Panel wholesale inquiry",
        draft_body="Hi there,\n\nGlad to prepare your sample order.",
        draft_status=DraftStatus.PENDING.value,
    )
    db.add_all([queued_email, pending_wa, reply])
    db.commit()
    db.refresh(lead)
    db.refresh(queued_email)
    db.refresh(pending_wa)
    db.refresh(reply)
    return lead, queued_email, pending_wa, reply


def test_scenario1_decimal_recalculation_and_html_docuseal_tags(v32_env):
    db, client, lead_ids, _ = v32_env
    lead, _, _, reply = _create_lead_with_pending_outreach(db, lead_ids, "Precision Solar Wholesale")

    # Client sends intentionally wrong total_amount="1.00" — backend MUST ignore & recalculate with Decimal!
    resp = client.post(
        "/api/esign/documents",
        json={
            "lead_id": str(lead.id),
            "reply_id": str(reply.id),
            "doc_type": "SAMPLE_AGREEMENT",
            "buyer_name": "Elena Vance",
            "incoterm": "FOB",
            "line_items": [
                {"sku_code": "SP-400", "product_name": "400W Solar Panel", "qty": 3, "unit_price": "19.995", "lead_time_days": "5 days"},
                {"sku_code": "SP-600", "product_name": "600W Bifacial Panel", "qty": 7, "unit_price": "86.50", "lead_time_days": "7 days"},
            ],
            "shipping_fee": "125.45",
            "discount_amount": "25.00",
            "total_amount": "1.00",  # Tampered client total!
        },
    )
    assert resp.status_code == 200, resp.text
    doc = resp.json()

    # Exact Decimal math:
    # Line 1: 3 * 19.995 = 59.985 -> 59.99 (ROUND_HALF_UP)
    # Line 2: 7 * 86.50  = 605.50
    # Subtotal = 665.49; + shipping 125.45 - discount 25.00 = 765.94
    assert doc["document_number"].startswith("SA-")
    assert doc["subtotal_amount"] == pytest.approx(665.49)
    assert doc["shipping_fee"] == pytest.approx(125.45)
    assert doc["discount_amount"] == pytest.approx(25.00)
    assert doc["total_amount"] == pytest.approx(765.94)
    assert "<signature-field" in doc["rendered_html"]
    assert "<date-field" in doc["rendered_html"]
    assert doc["signing_url"].startswith("http")

    # Attach signing link into unsent reply draft — MUST stay PENDING (never auto-send!)
    attach_resp = client.post(
        f"/api/replies/{reply.id}/attach-signing-link",
        json={"document_id": doc["id"]},
    )
    assert attach_resp.status_code == 200
    attached = attach_resp.json()
    assert attached["draft_status"] == DraftStatus.PENDING.value
    assert doc["signing_url"] in attached["draft_body"]
    assert doc["document_number"] in attached["draft_body"]


def test_scenario2_invalid_webhook_secret_returns_401(v32_env):
    _, client, _, _ = v32_env

    # Missing header
    r1 = client.post("/api/webhooks/docuseal", json={"event_type": "form.viewed", "data": {}})
    assert r1.status_code == 401

    # Wrong secret
    r2 = client.post(
        "/api/webhooks/docuseal",
        headers={"X-Docuseal-Secret": "wrong-secret"},
        json={"event_type": "form.viewed", "data": {}},
    )
    assert r2.status_code == 401


def test_scenarios_3_4_5_6_7_full_lifecycle_no_downgrade_idempotency_decline_and_void_409(v32_env):
    db, client, lead_ids, _ = v32_env
    lead, queued_email, pending_wa, _ = _create_lead_with_pending_outreach(
        db, lead_ids, "Pacific Grid Distributors"
    )
    headers = {"X-Docuseal-Secret": "test-docuseal-secret-v32"}

    # Create Sample Agreement #1 ($450.00)
    sa1 = client.post(
        "/api/esign/documents",
        json={
            "lead_id": str(lead.id),
            "doc_type": "SAMPLE_AGREEMENT",
            "buyer_name": "Marcus Cole",
            "incoterm": "FOB",
            "line_items": [{"sku_code": "SP-400", "product_name": "400W Sample Kit", "qty": 5, "unit_price": "80.00"}],
            "shipping_fee": "50.00",
        },
    ).json()

    # Scenario 3: form.viewed -> VIEWED, then form.completed -> SAMPLE_CONFIRMED + cancel Email & WA follow-ups
    v_resp = client.post(
        "/api/webhooks/docuseal",
        headers=headers,
        json={
            "event_type": "form.viewed",
            "event_id": f"evt_view_{sa1['document_number']}",
            "data": {"submission_id": sa1["external_submission_id"]},
        },
    )
    assert v_resp.status_code == 200
    assert v_resp.json()["document_status"] == ESignDocumentStatus.VIEWED.value

    comp_evt_id = f"evt_comp_{sa1['document_number']}"
    c_resp = client.post(
        "/api/webhooks/docuseal",
        headers=headers,
        json={
            "event_type": "form.completed",
            "event_id": comp_evt_id,
            "data": {
                "submission_id": sa1["external_submission_id"],
                "signed_pdf_url": "https://docuseal.example.com/signed/sa1.pdf",
            },
        },
    )
    assert c_resp.status_code == 200
    c_data = c_resp.json()
    assert c_data["document_status"] == ESignDocumentStatus.COMPLETED.value
    assert c_data["lead_status"] == LeadStatus.SAMPLE_CONFIRMED.value
    assert c_data["lead_deal_value_usd"] == pytest.approx(450.00)
    assert c_data["cancelled_outreach"]["cancelled_emails"] == 1
    assert c_data["cancelled_outreach"]["cancelled_wa"] == 1

    db.expire_all()
    assert db.get(EmailLog, queued_email.id).status == EmailLogStatus.CANCELLED.value
    assert db.get(WAMessage, pending_wa.id).status == WAMessageStatus.CANCELLED.value

    # Scenario 6: Webhook Idempotency — duplicate event_key MUST return duplicate_ignored & NOT double-count deal value!
    dup_resp = client.post(
        "/api/webhooks/docuseal",
        headers=headers,
        json={
            "event_type": "form.completed",
            "event_id": comp_evt_id,
            "data": {"submission_id": sa1["external_submission_id"]},
        },
    )
    assert dup_resp.status_code == 200
    assert dup_resp.json()["status"] == "duplicate_ignored"
    db.expire_all()
    assert Decimal(str(db.get(Lead, lead.id).deal_value_usd)) == Decimal("450.00")

    # Scenario 7b: Voiding an already COMPLETED document MUST return 409 Conflict!
    void_409 = client.post(f"/api/esign/documents/{sa1['id']}/void")
    assert void_409.status_code == 409

    # Scenario 4: Create & complete FORMAL_PI ($43,250.00) -> DEAL_WON + won_at + accumulated deal_value_usd
    pi = client.post(
        "/api/esign/documents",
        json={
            "lead_id": str(lead.id),
            "doc_type": "FORMAL_PI",
            "buyer_name": "Marcus Cole",
            "incoterm": "FOB",
            "line_items": [{"sku_code": "SP-400", "product_name": "400W Bulk Order", "qty": 500, "unit_price": "86.50"}],
        },
    ).json()
    assert pi["document_number"].startswith("PI-")
    assert pi["total_amount"] == pytest.approx(43250.00)

    pi_comp = client.post(
        "/api/webhooks/docuseal",
        headers=headers,
        json={
            "event_type": "form.completed",
            "event_id": f"evt_comp_{pi['document_number']}",
            "data": {
                "submission_id": pi["external_submission_id"],
                "signed_pdf_url": "https://docuseal.example.com/signed/pi1.pdf",
            },
        },
    )
    assert pi_comp.status_code == 200
    assert pi_comp.json()["lead_status"] == LeadStatus.DEAL_WON.value
    assert pi_comp.json()["lead_deal_value_usd"] == pytest.approx(43700.00)
    db.expire_all()
    won_lead = db.get(Lead, lead.id)
    assert won_lead.status == LeadStatus.DEAL_WON.value
    assert won_lead.won_at is not None

    # Scenario 5: NO-DOWNGRADE RULE — delayed SAMPLE_AGREEMENT completion MUST NOT regress DEAL_WON to SAMPLE_CONFIRMED!
    sa_late = client.post(
        "/api/esign/documents",
        json={
            "lead_id": str(lead.id),
            "doc_type": "SAMPLE_AGREEMENT",
            "buyer_name": "Marcus Cole",
            "incoterm": "EXW",
            "line_items": [{"sku_code": "SP-600", "product_name": "Extra Sample", "qty": 1, "unit_price": "100.00"}],
        },
    ).json()
    late_comp = client.post(
        "/api/webhooks/docuseal",
        headers=headers,
        json={
            "event_type": "form.completed",
            "event_id": f"evt_comp_{sa_late['document_number']}",
            "data": {"submission_id": sa_late["external_submission_id"]},
        },
    )
    assert late_comp.status_code == 200
    assert late_comp.json()["lead_status"] == LeadStatus.DEAL_WON.value  # Stayed DEAL_WON!

    # Scenario 7a: form.declined records decline_reason & NEVER restarts cancelled cold emails
    sa_decl = client.post(
        "/api/esign/documents",
        json={
            "lead_id": str(lead.id),
            "doc_type": "SAMPLE_AGREEMENT",
            "buyer_name": "Marcus Cole",
            "incoterm": "CIF",
            "line_items": [{"sku_code": "SP-600", "product_name": "Accessory Kit", "qty": 2, "unit_price": "50.00"}],
        },
    ).json()
    decl_resp = client.post(
        "/api/webhooks/docuseal",
        headers=headers,
        json={
            "event_type": "form.declined",
            "event_id": f"evt_decl_{sa_decl['document_number']}",
            "data": {
                "submission_id": sa_decl["external_submission_id"],
                "decline_reason": "Need DDP quote with customs included",
            },
        },
    )
    assert decl_resp.status_code == 200
    assert decl_resp.json()["document_status"] == ESignDocumentStatus.DECLINED.value
    db.expire_all()
    assert db.get(ESignDocument, uuid.UUID(sa_decl["id"])).decline_reason == "Need DDP quote with customs included"
    # Cold email queue remains CANCELLED — never restarted!
    assert db.get(EmailLog, queued_email.id).status == EmailLogStatus.CANCELLED.value

    # Voiding an unsigned SENT document succeeds
    sa_void = client.post(
        "/api/esign/documents",
        json={
            "lead_id": str(lead.id),
            "doc_type": "SAMPLE_AGREEMENT",
            "buyer_name": "Marcus Cole",
            "incoterm": "FOB",
            "line_items": [{"sku_code": "SP-400", "product_name": "Voidable Sample", "qty": 1, "unit_price": "90.00"}],
        },
    ).json()
    v_ok = client.post(f"/api/esign/documents/{sa_void['id']}/void")
    assert v_ok.status_code == 200
    assert v_ok.json()["status"] == ESignDocumentStatus.VOIDED.value
