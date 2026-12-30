"""V3.0 End-to-End Smoke Test: Docling/Lightweight Catalog & Tiered Pricing Ingestion -> Hybrid RAG Reply -> Expiry Alert.

Run via: `make smoke-test-v3`
"""

from __future__ import annotations

import datetime as dt
import hashlib
import os
import sys
import uuid
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import select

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
    EmailVerification,
    KnowledgeDocument,
    Lead,
    SendingAccount,
)
from api.main import app

SAMPLES_DIR = Path(__file__).resolve().parents[1] / "infra" / "samples"


def banner(step: str) -> None:
    print(f"\n{'=' * 74}\n[V3.0 SMOKE] {step}\n{'=' * 74}")


def _upload_or_reuse(
    client: TestClient,
    db,
    file_path: Path,
    *,
    title: str,
    file_type: str,
    effective_until: str,
) -> dict:
    raw = file_path.read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    existing = db.execute(select(KnowledgeDocument).where(KnowledgeDocument.sha256_hash == sha)).scalar_one_or_none()
    if existing is not None:
        # Ensure active for smoke test
        r_upd = client.patch(
            f"/api/knowledge/documents/{existing.id}",
            json={"is_active": True, "effective_until": effective_until},
        )
        assert r_upd.status_code == 200, r_upd.text
        return r_upd.json()

    mime = (
        "application/pdf"
        if file_path.suffix.lower() == ".pdf"
        else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    resp = client.post(
        "/api/knowledge/upload",
        files={"file": (file_path.name, raw, mime)},
        data={
            "title": title,
            "file_type": file_type,
            "currency": "USD",
            "incoterm_default": "FOB",
            "effective_until": effective_until,
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _seed_contacted_lead(db, label: str) -> Lead:
    tag = uuid.uuid4().hex[:6]
    lead = Lead(
        company_name=f"{label} ({tag})",
        primary_email=f"procurement-{tag}@solarbuyer.example.com",
        status=LeadStatus.CONTACTED.value,
        timezone="America/Los_Angeles",
        country="United States",
        city="Los Angeles",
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

    acct = db.execute(select(SendingAccount).order_by(SendingAccount.created_at.asc())).scalars().first()
    if acct is None:
        acct = SendingAccount(
            label="V3 Smoke Sender",
            from_name="SunDirect Export",
            email=f"export-{tag}@sundirect.example.com",
            smtp_host="smtp.example.com",
            smtp_port=587,
            smtp_username=f"export-{tag}@sundirect.example.com",
            smtp_password="secret",
            imap_host="imap.example.com",
            imap_port=993,
            imap_username=f"export-{tag}@sundirect.example.com",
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
        subject="2026 Commercial Solar Panel Wholesale Catalog",
        body_text="Sharing our commercial solar panel lineup.",
        scheduled_at=dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=3),
        sent_at=dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=3),
        status=EmailLogStatus.SENT.value,
        message_id=f"<v3-smoke-{tag}@sundirect.example.com>",
    )
    db.add(log)
    db.commit()
    db.refresh(lead)
    return lead


def main() -> int:
    os.environ.setdefault("MOCK_EMBEDDING", "true")
    os.environ.setdefault("MOCK_LLM", "true")
    os.environ.setdefault("DOCLING_PARSER_MODE", "auto")
    os.environ.setdefault("MAILER_DRY_RUN", "true")
    os.environ.setdefault("ENABLE_DEV_ENDPOINTS", "true")

    # Ensure sample files exist
    pdf_path = SAMPLES_DIR / "sample_catalog_2026.pdf"
    xlsx_path = SAMPLES_DIR / "sample_tiered_pricing_2026.xlsx"
    exp_path = SAMPLES_DIR / "sample_expired_pricing_2024.xlsx"
    assert pdf_path.exists() and xlsx_path.exists() and exp_path.exists(), (
        "Run `.venv/bin/python infra/samples/generate_v3_samples.py` first!"
    )

    client = TestClient(app)
    db = SessionLocal()
    try:
        banner("1. Upload 2026 PDF Catalog, 2026 Tiered Pricing XLSX & 2024 Expired Pricing XLSX")
        pdf_doc = _upload_or_reuse(
            client,
            db,
            pdf_path,
            title="2026 Commercial Solar Catalog",
            file_type="PDF_CATALOG",
            effective_until="2027-12-31",
        )
        xlsx_doc = _upload_or_reuse(
            client,
            db,
            xlsx_path,
            title="2026 FOB & EXW Tiered Price List",
            file_type="EXCEL_PRICING",
            effective_until="2027-12-31",
        )
        exp_doc = _upload_or_reuse(
            client,
            db,
            exp_path,
            title="2024 Legacy Price Sheet (Expired)",
            file_type="EXCEL_PRICING",
            effective_until="2024-12-31",
        )
        print("PDF Catalog:", {k: pdf_doc[k] for k in ("filename", "parser_engine", "status", "chunk_count", "sku_count")})
        print("2026 Pricing:", {k: xlsx_doc[k] for k in ("filename", "parser_engine", "status", "chunk_count", "sku_count")})
        print("2024 Expired:", {k: exp_doc[k] for k in ("filename", "effective_until", "is_expired", "sku_count")})

        # Verify duplicate SHA-256 protection
        dup_resp = client.post(
            "/api/knowledge/upload",
            files={"file": (xlsx_path.name, xlsx_path.read_bytes(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            data={"title": "Dup Test"},
        )
        assert dup_resp.status_code == 409
        print("Duplicate SHA-256 protection verified (HTTP 409).")

        banner("2. Hybrid RAG Debug Search: 'Price for 500 pcs SP-400 FOB and UL cert?'")
        sr = client.post(
            "/api/knowledge/search",
            json={"query": "Price for 500 pcs SP-400 FOB and UL cert?", "top_k": 5},
        )
        assert sr.status_code == 200, sr.text
        sdata = sr.json()
        assert sdata["valid_price_tiers"][0]["sku_code"] == "SP-400"
        assert abs(sdata["valid_price_tiers"][0]["unit_price"] - 86.50) < 0.01
        print("Top SQL Tier Hit:", sdata["valid_price_tiers"][0])
        print("Hybrid RRF Chunks Returned:", len(sdata["chunks"]))

        banner("3. Simulate Prospect Inquiry (SP-400, 500 pcs FOB + UL Cert) -> Grounded RAG Draft")
        lead_ok = _seed_contacted_lead(db, "SunWest Distributors LLC")
        rep_ok = client.post(
            "/api/dev/simulate-reply",
            json={
                "lead_id": str(lead_ok.id),
                "body_text": "Hi! What is your FOB price for 500 pcs of SP-400? Also please confirm UL and CE certifications.",
            },
        )
        assert rep_ok.status_code == 200, rep_ok.text
        d_ok = rep_ok.json()
        assert d_ok["draft_status"] == DraftStatus.PENDING.value
        assert "86.50" in d_ok["draft_body"]
        assert "UL-61730" in d_ok["draft_body"]
        assert len(d_ok["rag_citations"]) >= 1
        assert d_ok["pricing_warning"] is None
        print("Generated Grounded Draft:\n" + d_ok["draft_body"])
        print("RAG Citations Count:", len(d_ok["rag_citations"]))

        banner("4. Simulate Unrecorded DDP Los Angeles Inquiry -> Zero-Hallucination Placeholder + Warning")
        lead_ddp = _seed_contacted_lead(db, "CalCoast Solar EPC")
        rep_ddp = client.post(
            "/api/dev/simulate-reply",
            json={
                "lead_id": str(lead_ddp.id),
                "body_text": "Can you quote 500 pcs SP-400 DDP Los Angeles door-to-door?",
            },
        )
        assert rep_ddp.status_code == 200, rep_ddp.text
        d_ddp = rep_ddp.json()
        assert "[请补充" in d_ddp["draft_body"] and "DDP" in d_ddp["draft_body"]
        assert d_ddp["pricing_warning"] is not None
        print("DDP Pricing Warning:", d_ddp["pricing_warning"])
        print("DDP Draft:\n" + d_ddp["draft_body"])

        banner("5. Simulate Expired Quote Inquiry (SP-900) -> Blocks Old Price + Strong Warning")
        lead_exp = _seed_contacted_lead(db, "Legacy Energy Partners")
        rep_exp = client.post(
            "/api/dev/simulate-reply",
            json={
                "lead_id": str(lead_exp.id),
                "body_text": "Please send FOB pricing for 500 pcs of SP-900.",
            },
        )
        assert rep_exp.status_code == 200, rep_exp.text
        d_exp = rep_exp.json()
        assert d_exp["pricing_warning"] is not None and "2024-12-31" in d_exp["pricing_warning"]
        assert "375.00" not in d_exp["draft_body"] and "410.00" not in d_exp["draft_body"]
        assert "原报价表已于 2024-12-31 过期" in d_exp["draft_body"]
        print("Expired Quote Warning:", d_exp["pricing_warning"])
        print("Expired Quote Draft:\n" + d_exp["draft_body"])

        print("\n[SUCCESS] V3.0 DOCLING + PGVECTOR RAG SMOKE TEST PASSED 100%!")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
