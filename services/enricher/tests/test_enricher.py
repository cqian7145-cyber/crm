"""Phase 2 pytest suite: email extraction, red-line status mapping, and mock-mode DB persistence."""

from __future__ import annotations

import os
import uuid

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from b2b_core.enums import EmailVerificationStatus, LeadStatus
from b2b_core.models import AIEnrichment, EmailVerification, Lead
from enricher.crawler import clean_html_to_markdown, discover_contact_about_links
from enricher.email_extractor import extract_emails_from_text, is_junk_email
from enricher.pipeline import enrich_lead, pick_best_verified_email
from enricher.verifier_client import (
    VerificationResult,
    enforce_redline_status,
    parse_verification_result,
)

DATABASE_URL = os.getenv(
    "LOCAL_DATABASE_URL",
    os.getenv("DATABASE_URL", "postgresql+psycopg://b2b_crm:b2b_crm_dev_password@127.0.0.1:5432/b2b_crm"),
)


class StubVerifierClient:
    """Deterministic verifier matching Go email-verifier red-line behavior."""

    def verify_batch(self, emails: list[str]) -> list[VerificationResult]:
        out: list[VerificationResult] = []
        for email in emails:
            lower = email.lower()
            if "catchall" in lower:
                payload = {
                    "email": lower,
                    "syntax_valid": True,
                    "has_mx_records": True,
                    "mx_records": ["mx1.example.com"],
                    "is_disposable": False,
                    "is_role_account": False,
                    "is_catch_all": True,
                    "smtp_reachable": True,
                    "smtp_deliverable": True,
                    "smtp_response": "mock: catch-all",
                    "mocked": True,
                    "status": "VALID",  # Intentionally bad upstream value — red-line guard must downgrade to RISKY!
                }
            elif "mailinator" in lower:
                payload = {
                    "email": lower,
                    "syntax_valid": True,
                    "has_mx_records": True,
                    "mx_records": ["mx1.mailinator.com"],
                    "is_disposable": True,
                    "is_role_account": False,
                    "is_catch_all": False,
                    "smtp_reachable": True,
                    "smtp_deliverable": True,
                    "smtp_response": "disposable",
                    "mocked": True,
                    "status": "VALID",  # Red-line guard must downgrade to INVALID!
                }
            else:
                payload = {
                    "email": lower,
                    "syntax_valid": True,
                    "has_mx_records": True,
                    "mx_records": ["mx1.example.com"],
                    "is_disposable": False,
                    "is_role_account": lower.startswith(("sales@", "info@")),
                    "is_catch_all": False,
                    "smtp_reachable": True,
                    "smtp_deliverable": True,
                    "smtp_response": "mock: 250 OK",
                    "mocked": True,
                    "status": "VALID",
                }
            out.append(parse_verification_result(payload))
        return out


@pytest.fixture()
def db_session():
    engine = create_engine(DATABASE_URL, future=True)
    SessionFactory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session: Session = SessionFactory()
    created_ids: list[uuid.UUID] = []
    try:
        yield session, created_ids
    finally:
        for lid in created_ids:
            obj = session.get(Lead, lid)
            if obj is not None:
                session.delete(obj)
        session.commit()
        session.close()
        engine.dispose()


def test_email_extractor_filters_assets_and_platform_junk():
    sample_html = """
    <html>
      <body>
        <img src="hero-logo@2x.png" />
        <img src="banner@3x.webp" />
        <script>const dsn = "a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4@o123.ingest.sentry.io";</script>
        <a href="mailto:buyer@sunpeaksolar.example.com?subject=Wholesale">Email Buyer</a>
        <p>Support: noreply@sunpeaksolar.example.com | Wix: 99aabbcc@sentry-next.wixpress.com</p>
        <p>Wholesale desk: sales@sunpeaksolar.example.com</p>
      </body>
    </html>
    """
    extracted = extract_emails_from_text(sample_html, source_page="https://sunpeaksolar.example.com/contact")
    found = [e.email for e in extracted]
    assert "buyer@sunpeaksolar.example.com" in found
    assert "sales@sunpeaksolar.example.com" in found
    assert not any("sentry" in e or "wix" in e or ".png" in e or "noreply" in e for e in found)
    assert is_junk_email("icon@2x.svg") is True


def test_redline_status_mapping_never_marks_catchall_or_disposable_valid():
    catchall_status = enforce_redline_status(
        {
            "syntax_valid": True,
            "has_mx_records": True,
            "is_disposable": False,
            "is_catch_all": True,
            "smtp_reachable": True,
            "smtp_deliverable": True,
        }
    )
    assert catchall_status == EmailVerificationStatus.RISKY.value

    disposable_status = enforce_redline_status(
        {
            "syntax_valid": True,
            "has_mx_records": True,
            "is_disposable": True,
            "is_catch_all": False,
            "smtp_reachable": True,
            "smtp_deliverable": True,
        }
    )
    assert disposable_status == EmailVerificationStatus.INVALID.value

    valid_status = enforce_redline_status(
        {
            "syntax_valid": True,
            "has_mx_records": True,
            "is_disposable": False,
            "is_catch_all": False,
            "smtp_reachable": True,
            "smtp_deliverable": True,
        }
    )
    assert valid_status == EmailVerificationStatus.VALID.value


def test_crawler_markdown_cleaning_and_subpage_discovery():
    html = """
    <html>
      <body>
        <nav><a href="/about-us">About Us</a><a href="/contact">Contact</a><a href="https://other.com/contact">External</a></nav>
        <main><h1>AlpenPfote Pet Boutique</h1><p>Wholesale organic pet accessories in Munich.</p></main>
        <footer>Copyright 2026 Noise</footer>
      </body>
    </html>
    """
    links = discover_contact_about_links("https://alpenpfote.example.de", html)
    assert "https://alpenpfote.example.de/about-us" in links
    assert "https://alpenpfote.example.de/contact" in links
    assert all("other.com" not in link for link in links)

    md = clean_html_to_markdown(html)
    assert "AlpenPfote Pet Boutique" in md
    assert "Copyright 2026 Noise" not in md


def test_mock_mode_enrichment_persists_to_postgres(db_session):
    session, created_ids = db_session
    lead = Lead(
        company_name="SunPeak Solar Distributors LLC",
        category="Solar energy equipment supplier",
        website_url="https://sunpeaksolar.example.com",
        status=LeadStatus.SCRAPED.value,
    )
    session.add(lead)
    session.commit()
    created_ids.append(lead.id)

    summary = enrich_lead(
        db=session,
        lead=lead,
        verifier_client=StubVerifierClient(),
        mock_llm=True,
        extra_emails=["catchall@sunpeaksolar.example.com", "temp@mailinator.com"],
        prefer_crawl4ai=False,
    )

    assert summary.lead_status == LeadStatus.VERIFIED.value
    # Non-role valid buyer@ must be preferred over role sales@ and catchall@ must be excluded
    assert summary.primary_email == "buyer@sunpeaksolar.example.com"
    assert summary.company_type == "Regional Distributor"
    assert len(summary.main_products) >= 1
    assert "SunPeak Solar Distributors LLC" in summary.icebreaker

    # Verify DB persistence in email_verifications & ai_enrichments
    evs = session.execute(select(EmailVerification).where(EmailVerification.lead_id == lead.id)).scalars().all()
    by_email = {e.email: e for e in evs}
    assert by_email["buyer@sunpeaksolar.example.com"].status == EmailVerificationStatus.VALID.value
    assert by_email["catchall@sunpeaksolar.example.com"].is_catch_all is True
    assert by_email["catchall@sunpeaksolar.example.com"].status == EmailVerificationStatus.RISKY.value
    assert by_email["temp@mailinator.com"].is_disposable is True
    assert by_email["temp@mailinator.com"].status == EmailVerificationStatus.INVALID.value

    ai = session.execute(select(AIEnrichment).where(AIEnrichment.lead_id == lead.id)).scalar_one()
    assert ai.company_type == "Regional Distributor"
    assert ai.icebreaker == summary.icebreaker
    assert pick_best_verified_email(StubVerifierClient().verify_batch(["catchall@sunpeaksolar.example.com"])) is None
