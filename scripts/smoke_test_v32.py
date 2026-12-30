#!/usr/bin/env python3
"""V3.2 End-to-End Smoke Test:
DocuSeal Sample Agreement / Formal PI Dynamic E-Sign Loop + Decimal Backend Recalculation +
Webhook Security & Idempotency + One-Way Deal Progression (SAMPLE_CONFIRMED -> DEAL_WON) +
Cross-Channel Follow-up Auto-Cancel + No-Downgrade Guard.
"""

from __future__ import annotations

import datetime as dt
import os
import sys

os.environ.setdefault("MOCK_ESIGN", "true")
os.environ.setdefault("DOCUSEAL_WEBHOOK_SECRET", "change_me_docuseal_secret")
os.environ.setdefault("ENABLE_DEV_ENDPOINTS", "true")

from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from b2b_core.database import SessionLocal
from b2b_core.enums import (
    DraftStatus,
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


def _cleanup_previous_smoke_rows(db) -> None:
    lead_ids = db.execute(select(Lead.id).where(Lead.source == "v32_smoke")).scalars().all()
    if lead_ids:
        sub_ids = (
            db.execute(select(ESignDocument.external_submission_id).where(ESignDocument.lead_id.in_(lead_ids)))
            .scalars()
            .all()
        )
        if sub_ids:
            db.execute(
                delete(ESignWebhookEvent).where(ESignWebhookEvent.external_submission_id.in_(sub_ids))
            )
        db.execute(delete(ESignDocument).where(ESignDocument.lead_id.in_(lead_ids)))
        db.execute(delete(EmailReply).where(EmailReply.lead_id.in_(lead_ids)))
        db.execute(delete(EmailLog).where(EmailLog.lead_id.in_(lead_ids)))
        db.execute(delete(WAMessage).where(WAMessage.lead_id.in_(lead_ids)))
        db.execute(delete(EmailVerification).where(EmailVerification.lead_id.in_(lead_ids)))
        db.execute(delete(Lead).where(Lead.id.in_(lead_ids)))
    db.commit()


def main() -> int:
    print("=" * 74)
    print("V3.2 SMOKE TEST — DocuSeal Sample Agreement / PI E-Sign & Deal Closing")
    print("=" * 74)

    db = SessionLocal()
    client = TestClient(app)
    webhook_secret = os.getenv("DOCUSEAL_WEBHOOK_SECRET", "change_me_docuseal_secret")
    headers = {"X-Docuseal-Secret": webhook_secret}

    try:
        _cleanup_previous_smoke_rows(db)

        # 1. Seed a high-intent prospect with pending Email & WA follow-ups + unsent AI reply draft
        email = "procurement@helios-wholesale-v32.example.com"
        lead = Lead(
            company_name="Helios Grid Wholesale Inc.",
            category="Commercial Solar Distributor",
            country="United States",
            city="Phoenix",
            website_url="https://helios-wholesale-v32.example.com",
            primary_email=email,
            phone_e164="+16025550199",
            icp_score=93,
            status=LeadStatus.REPLIED.value,
            intent_level="HIGH_INTENT",
            timezone="America/Phoenix",
            source="v32_smoke",
        )
        db.add(lead)
        db.flush()

        ev = EmailVerification(
            lead_id=lead.id,
            email=email,
            syntax_valid=True,
            has_mx_records=True,
            mx_records=["mx1.helios-wholesale-v32.example.com"],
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
            subject="Follow-up: 400W / 600W Solar Panel Wholesale Tiers",
            body_text="Checking in on your sample kit request.",
            scheduled_at=dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=2),
            status=EmailLogStatus.QUEUED.value,
        )
        pending_wa = WAMessage(
            lead_id=lead.id,
            direction=WADirection.OUTBOUND.value,
            trigger_type=WATriggerType.EMAIL_FOLLOWUP.value,
            remote_jid="16025550199@s.whatsapp.net",
            body_text="Hi Helios team, happy to share our sample evaluation sheet.",
            scheduled_at=dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=1),
            status=WAMessageStatus.PENDING.value,
        )
        reply = EmailReply(
            lead_id=lead.id,
            message_id="<helios-v32-smoke-reply@helios-wholesale-v32.example.com>",
            sender_email=email,
            subject="Re: Commercial Solar Panel Wholesale Supply",
            body_text="Please send a sample agreement for 2x SP-400 and 1x SP-600 so we can sign today.",
            ai_category=ReplyCategory.INTERESTED.value,
            ai_confidence=0.97,
            ai_summary="High-intent distributor requested 2-SKU sample agreement for immediate signature.",
            draft_subject="Re: Commercial Solar Panel Wholesale Supply",
            draft_body="Hi David,\n\nThanks for confirming your sample lineup — I've prepared the evaluation agreement below for quick e-signature.",
            draft_status=DraftStatus.PENDING.value,
        )
        db.add_all([queued_email, pending_wa, reply])
        db.commit()
        db.refresh(lead)
        print(f"\n[1/7] Seeded High-Intent Lead: {lead.company_name} (status={lead.status}, 1 queued email + 1 pending WA)")

        # 2. Issue Sample Agreement with 2 SKUs + shipping - discount (passing bogus client total to verify Decimal recalc)
        sa_resp = client.post(
            "/api/esign/documents",
            json={
                "lead_id": str(lead.id),
                "reply_id": str(reply.id),
                "doc_type": "SAMPLE_AGREEMENT",
                "buyer_name": "David Morales",
                "buyer_email": email,
                "currency": "USD",
                "incoterm": "FOB",
                "line_items": [
                    {
                        "sku_code": "SP-400",
                        "product_name": "400W N-Type TOPCon Commercial Solar Panel",
                        "qty": 2,
                        "unit_price": "92.00",
                        "lead_time_days": "5 days",
                    },
                    {
                        "sku_code": "SP-600",
                        "product_name": "600W Bifacial Utility Solar Panel",
                        "qty": 1,
                        "unit_price": "138.50",
                        "lead_time_days": "5 days",
                    },
                ],
                "shipping_fee": "85.00",
                "discount_amount": "20.00",
                "total_amount": "9.99",  # Intentionally wrong — backend Decimal MUST ignore!
                "notes": "Sample fee 100% credited on first 500+ pcs Formal PI order.",
            },
        )
        assert sa_resp.status_code == 200, sa_resp.text
        sa_doc = sa_resp.json()
        # Expected: (2*92.00 + 1*138.50) = 322.50 + 85.00 - 20.00 = 387.50
        assert sa_doc["subtotal_amount"] == 322.50
        assert sa_doc["total_amount"] == 387.50
        assert "<signature-field" in sa_doc["rendered_html"]
        print(
            f"\n[2/7] Issued 2-SKU Sample Agreement: {sa_doc['document_number']} | "
            f"Subtotal=${sa_doc['subtotal_amount']:.2f} + Ship=${sa_doc['shipping_fee']:.2f} "
            f"- Disc=${sa_doc['discount_amount']:.2f} = Total=${sa_doc['total_amount']:.2f} (client $9.99 ignored!)\n"
            f"      Signing URL: {sa_doc['signing_url']}"
        )

        # Attach signing link to reply draft (Human-in-the-loop: remains PENDING)
        attach = client.post(
            f"/api/replies/{reply.id}/attach-signing-link",
            json={"document_id": sa_doc["id"]},
        )
        assert attach.status_code == 200 and attach.json()["draft_status"] == DraftStatus.PENDING.value
        print(f"      Attached signing link into Reply Draft (draft_status={attach.json()['draft_status']}, NOT auto-sent)")

        # 3. Verify Webhook Secret Guard (invalid -> 401)
        bad_wh = client.post(
            "/api/webhooks/docuseal",
            headers={"X-Docuseal-Secret": "invalid-secret"},
            json={"event_type": "form.viewed", "data": {}},
        )
        assert bad_wh.status_code == 401
        print(f"\n[3/7] Webhook Security Guard: invalid secret rejected with HTTP {bad_wh.status_code}")

        # 4. Simulate form.viewed -> form.completed on Sample Agreement -> SAMPLE_CONFIRMED + auto-cancel Email/WA
        view_res = client.post(
            "/api/webhooks/docuseal",
            headers=headers,
            json={
                "event_type": "form.viewed",
                "event_id": f"smoke_v32_view_{sa_doc['document_number']}",
                "data": {"submission_id": sa_doc["external_submission_id"]},
            },
        ).json()
        assert view_res["document_status"] == ESignDocumentStatus.VIEWED.value

        sa_evt_id = f"smoke_v32_comp_{sa_doc['document_number']}"
        sa_comp = client.post(
            "/api/webhooks/docuseal",
            headers=headers,
            json={
                "event_type": "form.completed",
                "event_id": sa_evt_id,
                "data": {
                    "submission_id": sa_doc["external_submission_id"],
                    "signed_pdf_url": f"https://docuseal.local/signed/{sa_doc['document_number']}.pdf",
                },
            },
        ).json()
        assert sa_comp["document_status"] == ESignDocumentStatus.COMPLETED.value
        assert sa_comp["lead_status"] == LeadStatus.SAMPLE_CONFIRMED.value
        assert sa_comp["cancelled_outreach"]["cancelled_emails"] == 1
        assert sa_comp["cancelled_outreach"]["cancelled_wa"] == 1

        # Verify Idempotency (duplicate event_id ignored)
        sa_dup = client.post(
            "/api/webhooks/docuseal",
            headers=headers,
            json={
                "event_type": "form.completed",
                "event_id": sa_evt_id,
                "data": {"submission_id": sa_doc["external_submission_id"]},
            },
        ).json()
        assert sa_dup["status"] == "duplicate_ignored"
        print(
            f"\n[4/7] Sample Agreement Signed ({sa_doc['document_number']}):\n"
            f"      form.viewed -> VIEWED | form.completed -> COMPLETED\n"
            f"      Lead status -> {sa_comp['lead_status']} | Deal Value=${sa_comp['lead_deal_value_usd']:.2f}\n"
            f"      Auto-cancelled follow-ups: Email={sa_comp['cancelled_outreach']['cancelled_emails']}, WA={sa_comp['cancelled_outreach']['cancelled_wa']}\n"
            f"      Duplicate event check -> {sa_dup['status']}"
        )

        # 5. Issue & Complete Formal PI (500 pcs SP-400 @ $86.50 = $43,250.00) -> DEAL_WON
        pi_doc = client.post(
            "/api/esign/documents",
            json={
                "lead_id": str(lead.id),
                "doc_type": "FORMAL_PI",
                "buyer_name": "David Morales",
                "buyer_email": email,
                "currency": "USD",
                "incoterm": "FOB",
                "line_items": [
                    {
                        "sku_code": "SP-400",
                        "product_name": "400W N-Type TOPCon Commercial Solar Panel (Bulk)",
                        "qty": 500,
                        "unit_price": "86.50",
                        "lead_time_days": "12-15 days",
                    }
                ],
                "discount_amount": "387.50",  # Credit sample fee on first bulk order!
            },
        ).json()
        assert pi_doc["document_number"].startswith("PI-")
        assert pi_doc["total_amount"] == 42862.50

        pi_comp = client.post(
            "/api/webhooks/docuseal",
            headers=headers,
            json={
                "event_type": "form.completed",
                "event_id": f"smoke_v32_comp_{pi_doc['document_number']}",
                "data": {
                    "submission_id": pi_doc["external_submission_id"],
                    "signed_pdf_url": f"https://docuseal.local/signed/{pi_doc['document_number']}.pdf",
                },
            },
        ).json()
        assert pi_comp["lead_status"] == LeadStatus.DEAL_WON.value
        assert pi_comp["lead_deal_value_usd"] == 43250.00
        print(
            f"\n[5/7] Formal PI Signed ({pi_doc['document_number']}):\n"
            f"      500x SP-400 @ $86.50 - $387.50 sample credit = ${pi_doc['total_amount']:,.2f}\n"
            f"      Lead status -> {pi_comp['lead_status']} | Accumulated Lead Deal Value=${pi_comp['lead_deal_value_usd']:,.2f}"
        )

        # 6. Verify Voiding a COMPLETED document returns 409 Conflict + Issue 1 pending sample doc for UI demo
        void_409 = client.post(f"/api/esign/documents/{pi_doc['id']}/void")
        assert void_409.status_code == 409
        pending_demo = client.post(
            "/api/esign/documents",
            json={
                "lead_id": str(lead.id),
                "doc_type": "SAMPLE_AGREEMENT",
                "buyer_name": "David Morales",
                "buyer_email": email,
                "currency": "USD",
                "incoterm": "CIF",
                "line_items": [
                    {
                        "sku_code": "SP-600",
                        "product_name": "600W Bifacial Evaluation Unit (Add-on)",
                        "qty": 2,
                        "unit_price": "135.00",
                        "lead_time_days": "7 days",
                    }
                ],
                "shipping_fee": "45.00",
            },
        ).json()
        print(
            f"\n[6/7] Completed Void Protection: HTTP {void_409.status_code} Conflict (protected!)\n"
            f"      Issued additional pending demo doc {pending_demo['document_number']} (${pending_demo['total_amount']:.2f}, status={pending_demo['status']})"
        )

        # 7. Dashboard Deal Closing KPIs check
        stats = client.get("/api/dashboard/stats").json()
        assert stats["deal_won_count"] >= 1
        assert stats["signed_deal_value_usd"] >= 43250.00
        assert stats["pending_signatures_count"] >= 1
        print(
            f"\n[7/7] Dashboard Deal Closing KPIs (GET /api/dashboard/stats):\n"
            f"      Pending Signatures: {stats['pending_signatures_count']} | "
            f"SAMPLE_CONFIRMED: {stats['sample_confirmed_count']} | "
            f"DEAL_WON: {stats['deal_won_count']} | "
            f"Total Signed Value: ${stats['signed_deal_value_usd']:,.2f}"
        )

        print("\nALL V3.2 SMOKE TEST CHECKS PASSED!")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
