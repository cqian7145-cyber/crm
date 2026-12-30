"""V3.0 automated tests: Docling/Lightweight Knowledge Ingestion, pgvector Hybrid Search, & RAG Reply Drafting."""

from __future__ import annotations

import datetime as dt
import io
import uuid
from pathlib import Path

import openpyxl
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from b2b_core.database import SessionLocal
from b2b_core.enums import (
    AccountHealthStatus,
    DraftStatus,
    EmailLogStatus,
    EmailVerificationStatus,
    LeadStatus,
)
from b2b_core.models import (
    EmailLog,
    EmailReply,
    EmailVerification,
    KnowledgeDocument,
    Lead,
    ProductPriceTier,
    SendingAccount,
)
from api.main import app

SAMPLES_DIR = Path(__file__).resolve().parents[3] / "infra" / "samples"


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


def _make_excel_bytes(sheet_name: str, headers: list[str], rows: list[list[object]]) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = sheet_name
    ws.append(headers)
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _create_sent_lead_fixture(db, tag: str) -> tuple[Lead, SendingAccount, EmailLog]:
    lead = Lead(
        company_name=f"V3 RAG Test Buyer {tag}",
        primary_email=f"buyer-{tag}@ragtest.example.com",
        status=LeadStatus.CONTACTED.value,
        timezone="America/Los_Angeles",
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

    acct = SendingAccount(
        label=f"V3 Test Sender {tag}",
        from_name="Factory Export Team",
        email=f"sales-{tag}@export-v3.example.com",
        smtp_host="smtp.example.com",
        smtp_port=587,
        smtp_username=f"sales-{tag}@export-v3.example.com",
        smtp_password="secret",
        imap_host="imap.example.com",
        imap_port=993,
        imap_username=f"sales-{tag}@export-v3.example.com",
        imap_password="secret",
        health_status=AccountHealthStatus.HEALTHY.value,
    )
    db.add(acct)
    db.flush()

    log = EmailLog(
        lead_id=lead.id,
        email_verification_id=ev.id,
        sending_account_id=acct.id,
        step_number=1,
        recipient_email=lead.primary_email,
        subject="Wholesale commercial solar catalog & factory pricing",
        body_text="Hi, sharing our 2026 wholesale solar lineup.",
        scheduled_at=dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=2),
        sent_at=dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=2),
        status=EmailLogStatus.SENT.value,
        message_id=f"<v3-sent-{tag}@export-v3.example.com>",
    )
    db.add(log)
    db.commit()
    return lead, acct, log


def test_v30_ingestion_dedup_tiered_moq_deactivate_and_expiry(client, db, monkeypatch):
    monkeypatch.setenv("MOCK_EMBEDDING", "true")
    monkeypatch.setenv("DOCLING_PARSER_MODE", "lightweight")

    created_doc_ids: list[str] = []
    # Clean any existing sample files with matching hashes before test
    pdf_bytes = (SAMPLES_DIR / "sample_catalog_2026.pdf").read_bytes()
    xlsx_bytes = (SAMPLES_DIR / "sample_tiered_pricing_2026.xlsx").read_bytes()
    exp_bytes = (SAMPLES_DIR / "sample_expired_pricing_2024.xlsx").read_bytes()

    import hashlib
    sample_hashes = [hashlib.sha256(b).hexdigest() for b in (pdf_bytes, xlsx_bytes, exp_bytes)]
    db.execute(delete(KnowledgeDocument).where(KnowledgeDocument.sha256_hash.in_(sample_hashes)))
    db.commit()

    try:
        # 1. Upload PDF catalog
        r_pdf = client.post(
            "/api/knowledge/upload",
            files={"file": ("sample_catalog_2026.pdf", pdf_bytes, "application/pdf")},
            data={
                "title": "2026 Commercial Solar Catalog",
                "file_type": "PDF_CATALOG",
                "currency": "USD",
                "incoterm_default": "FOB",
                "effective_until": "2027-12-31",
            },
        )
        assert r_pdf.status_code == 201, r_pdf.text
        pdf_doc = r_pdf.json()
        created_doc_ids.append(pdf_doc["id"])
        assert pdf_doc["status"] == "READY"
        assert pdf_doc["chunk_count"] >= 2

        # 2. Duplicate SHA-256 upload rejected with HTTP 409
        r_dup = client.post(
            "/api/knowledge/upload",
            files={"file": ("sample_catalog_2026.pdf", pdf_bytes, "application/pdf")},
            data={"title": "Duplicate Catalog"},
        )
        assert r_dup.status_code == 409
        assert r_dup.json()["detail"]["duplicate"] is True

        # 3. Upload Excel tiered pricing (multi-column FOB + merged-cell EXW)
        r_xlsx = client.post(
            "/api/knowledge/upload",
            files={
                "file": (
                    "sample_tiered_pricing_2026.xlsx",
                    xlsx_bytes,
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
            },
            data={
                "title": "2026 Tiered Price List",
                "file_type": "EXCEL_PRICING",
                "currency": "USD",
                "incoterm_default": "FOB",
                "effective_until": "2027-12-31",
            },
        )
        assert r_xlsx.status_code == 201, r_xlsx.text
        xlsx_doc = r_xlsx.json()
        created_doc_ids.append(xlsx_doc["id"])
        assert xlsx_doc["sku_count"] == 9  # 6 FOB tiers (SP-400 + SP-600) + 3 EXW merged-cell tiers (SP-400)

        # 4. Hybrid Search hits exact MOQ 500-999 FOB tier ($86.50) & 1000+ FOB tier ($79.00)
        s500 = client.post(
            "/api/knowledge/search",
            json={"query": "Need FOB price for 500 pcs SP-400 and UL certification"},
        )
        assert s500.status_code == 200, s500.text
        d500 = s500.json()
        assert d500["intent"]["sku_codes"] == ["SP-400"]
        assert d500["intent"]["requested_qty"] == 500
        top_tier = d500["valid_price_tiers"][0]
        assert top_tier["sku_code"] == "SP-400"
        assert top_tier["incoterm"] == "FOB"
        assert top_tier["exact_qty_match"] is True
        assert abs(top_tier["unit_price"] - 86.50) < 0.01
        assert len(d500["chunks"]) >= 1

        s1200 = client.post(
            "/api/knowledge/search",
            json={"query": "Quote for 1,200 units SP-400 FOB Shenzhen"},
        )
        assert s1200.status_code == 200
        assert abs(s1200.json()["valid_price_tiers"][0]["unit_price"] - 79.00) < 0.01

        # 5. Deactivating document hides its tiers & chunks from search
        r_off = client.patch(f"/api/knowledge/documents/{xlsx_doc['id']}", json={"is_active": False})
        assert r_off.status_code == 200 and r_off.json()["is_active"] is False

        s_after_off = client.post("/api/knowledge/search", json={"query": "Price for 500 pcs SP-400 FOB"})
        assert len(s_after_off.json()["valid_price_tiers"]) == 0

        # Re-activate
        client.patch(f"/api/knowledge/documents/{xlsx_doc['id']}", json={"is_active": True})

        # 6. Upload expired 2024 price sheet -> flagged is_expired & pricing_warning
        r_exp = client.post(
            "/api/knowledge/upload",
            files={
                "file": (
                    "sample_expired_pricing_2024.xlsx",
                    exp_bytes,
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
            },
            data={
                "title": "2024 Expired Legacy Pricing",
                "file_type": "EXCEL_PRICING",
                "effective_until": "2024-12-31",
            },
        )
        assert r_exp.status_code == 201, r_exp.text
        exp_doc = r_exp.json()
        created_doc_ids.append(exp_doc["id"])
        assert exp_doc["is_expired"] is True

        s_exp = client.post("/api/knowledge/search", json={"query": "Quote for 500 pcs SP-900 FOB"})
        assert s_exp.status_code == 200
        dexp = s_exp.json()
        assert len(dexp["valid_price_tiers"]) == 0
        assert len(dexp["expired_price_tiers"]) >= 1
        assert dexp["pricing_warning"] is not None
        assert "2024-12-31" in dexp["pricing_warning"]
    finally:
        for did in created_doc_ids:
            client.delete(f"/api/knowledge/documents/{did}")


def test_v30_rag_reply_drafting_four_core_scenarios(client, db, monkeypatch):
    monkeypatch.setenv("MOCK_EMBEDDING", "true")
    monkeypatch.setenv("MOCK_LLM", "true")
    monkeypatch.setenv("DOCLING_PARSER_MODE", "lightweight")
    monkeypatch.setenv("ENABLE_DEV_ENDPOINTS", "true")
    monkeypatch.setenv("MAILER_DRY_RUN", "true")

    created_doc_ids: list[str] = []
    created_lead_ids: list[uuid.UUID] = []
    created_acct_ids: list[uuid.UUID] = []

    tag = uuid.uuid4().hex[:6]

    # Build isolated unique Excel sheets (unique tag in sheet note so SHA-256 never collides with other tests)
    valid_xlsx = _make_excel_bytes(
        "FOB_2026",
        ["SKU", "Product Name", "MOQ 100-499 (FOB USD)", "500-999 (FOB USD)", "1000+ (FOB USD)", "Lead Time", "Certifications"],
        [
            ["SP-400", f"400W Commercial Solar Panel ({tag})", 92.00, 86.50, 79.00, "12-15 days", "CE, UL-61730, RoHS"],
        ],
    )
    expired_xlsx = _make_excel_bytes(
        "FOB_2024",
        ["SKU", "Product Name", "MOQ 100-499 (FOB USD)", "500+ (FOB USD)", "Lead Time", "Certifications"],
        [
            ["SP-900", f"900W Legacy Pack ({tag})", 410.00, 375.00, "20 days", "CE"],
        ],
    )
    new_sku_xlsx = _make_excel_bytes(
        "FOB_2026_NEW",
        ["SKU", "Product Name", "MOQ 100-499 (FOB USD)", "500+ (FOB USD)", "Lead Time", "Certifications"],
        [
            ["SP-777", f"777W NextGen Hybrid Panel ({tag})", 155.00, 142.00, "14 days", "CE, UL, RoHS"],
        ],
    )

    try:
        # Upload valid + expired sheets first
        r1 = client.post(
            "/api/knowledge/upload",
            files={"file": (f"pricing_2026_{tag}.xlsx", valid_xlsx, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            data={"title": f"Valid Pricing {tag}", "file_type": "EXCEL_PRICING", "effective_until": "2027-12-31"},
        )
        assert r1.status_code == 201, r1.text
        created_doc_ids.append(r1.json()["id"])

        r2 = client.post(
            "/api/knowledge/upload",
            files={"file": (f"expired_2024_{tag}.xlsx", expired_xlsx, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            data={"title": f"Expired Pricing {tag}", "file_type": "EXCEL_PRICING", "effective_until": "2024-12-31"},
        )
        assert r2.status_code == 201, r2.text
        created_doc_ids.append(r2.json()["id"])

        # Scenario 1: Inquiry for recorded SKU SP-400 + 500 pcs FOB -> exact $86.50 + UL/CE certs + citations
        l1, a1, _ = _create_sent_lead_fixture(db, f"s1-{tag}")
        created_lead_ids.append(l1.id)
        created_acct_ids.append(a1.id)

        sim1 = client.post(
            "/api/dev/simulate-reply",
            json={
                "lead_id": str(l1.id),
                "body_text": "Hi, please send your FOB price for 500 pcs SP-400 and confirm UL / CE certifications.",
            },
        )
        assert sim1.status_code == 200, sim1.text
        d1 = sim1.json()
        assert d1["ai_category"] == "INTERESTED"
        assert d1["draft_status"] == DraftStatus.PENDING.value
        assert "86.50" in d1["draft_body"]
        assert "FOB" in d1["draft_body"]
        assert "UL-61730" in d1["draft_body"] or "UL" in d1["draft_body"]
        assert len(d1["rag_citations"]) >= 1
        assert d1["pricing_warning"] is None

        # Scenario 2: Inquiry asks for unrecorded DDP Los Angeles freight -> placeholder inserted, no fabricated DDP rate
        l2, a2, _ = _create_sent_lead_fixture(db, f"s2-{tag}")
        created_lead_ids.append(l2.id)
        created_acct_ids.append(a2.id)

        sim2 = client.post(
            "/api/dev/simulate-reply",
            json={
                "lead_id": str(l2.id),
                "body_text": "We need 500 pcs SP-400 delivered DDP Los Angeles. Can you send DDP pricing?",
            },
        )
        assert sim2.status_code == 200, sim2.text
        d2 = sim2.json()
        assert d2["draft_status"] == DraftStatus.PENDING.value
        assert "[请补充" in d2["draft_body"]
        assert "DDP" in d2["draft_body"]
        assert d2["pricing_warning"] is not None
        assert "DDP" in d2["pricing_warning"]

        # Scenario 3: Inquiry hits ONLY expired quote (SP-900) -> pricing_warning set, NEVER quotes old $375/$410 price
        l3, a3, _ = _create_sent_lead_fixture(db, f"s3-{tag}")
        created_lead_ids.append(l3.id)
        created_acct_ids.append(a3.id)

        sim3 = client.post(
            "/api/dev/simulate-reply",
            json={
                "lead_id": str(l3.id),
                "body_text": "Can you quote 500 pcs of SP-900 FOB?",
            },
        )
        assert sim3.status_code == 200, sim3.text
        d3 = sim3.json()
        assert d3["draft_status"] == DraftStatus.PENDING.value
        assert d3["pricing_warning"] is not None
        assert "2024-12-31" in d3["pricing_warning"]
        assert "375.00" not in d3["draft_body"]
        assert "410.00" not in d3["draft_body"]
        assert "原报价表已于 2024-12-31 过期" in d3["draft_body"]

        # Scenario 4: Inquiry for missing SKU SP-777 -> upload new pricing sheet -> regenerate-draft refreshes accurately!
        l4, a4, _ = _create_sent_lead_fixture(db, f"s4-{tag}")
        created_lead_ids.append(l4.id)
        created_acct_ids.append(a4.id)

        sim4 = client.post(
            "/api/dev/simulate-reply",
            json={
                "lead_id": str(l4.id),
                "body_text": "Interested in 600 pcs of SP-777 FOB. What is your unit price?",
            },
        )
        assert sim4.status_code == 200, sim4.text
        d4_before = sim4.json()
        reply_id_4 = d4_before["reply_id"]
        assert "SP-777" in d4_before["draft_body"]
        assert "[请补充" in d4_before["draft_body"]
        assert "142.00" not in d4_before["draft_body"]

        # Now upload SP-777 price list and regenerate draft
        r3 = client.post(
            "/api/knowledge/upload",
            files={"file": (f"pricing_sp777_{tag}.xlsx", new_sku_xlsx, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            data={"title": f"New SP-777 Pricing {tag}", "file_type": "EXCEL_PRICING", "effective_until": "2027-12-31"},
        )
        assert r3.status_code == 201, r3.text
        created_doc_ids.append(r3.json()["id"])

        regen = client.post(f"/api/replies/{reply_id_4}/regenerate-draft")
        assert regen.status_code == 200, regen.text
        d4_after = regen.json()
        assert "142.00" in d4_after["draft_body"]
        assert d4_after["pricing_warning"] is None
        assert any(c.get("sku_code") == "SP-777" for c in d4_after["rag_citations"])

        # Approve send (Dry-run), then verify regenerate-draft is blocked on APPROVED_SENT
        ap = client.post(f"/api/replies/{reply_id_4}/approve-send?dry_run=true")
        assert ap.status_code == 200
        regen_blocked = client.post(f"/api/replies/{reply_id_4}/regenerate-draft")
        assert regen_blocked.status_code == 400
    finally:
        for did in created_doc_ids:
            client.delete(f"/api/knowledge/documents/{did}")
        db.expire_all()
        for lid in created_lead_ids:
            obj = db.get(Lead, lid)
            if obj:
                db.delete(obj)
        for aid in created_acct_ids:
            obj = db.get(SendingAccount, aid)
            if obj:
                db.delete(obj)
        db.commit()
