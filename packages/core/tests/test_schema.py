"""Phase 1 self-tests: schema migration, relationships, Redis, and DB red-line guards."""

from __future__ import annotations

import datetime as dt
import os
import uuid

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from b2b_core.enums import (
    EmailLogStatus,
    EmailVerificationStatus,
    IntentLevel,
    LeadStatus,
    SequenceStatus,
)
from b2b_core.models import (
    AIEnrichment,
    EmailLog,
    EmailSequence,
    EmailVerification,
    Lead,
    SendingAccount,
    SurveyResponse,
)
from b2b_core.queues import QUEUE_ENRICH_LEAD, enqueue_job, get_redis_client


DATABASE_URL = os.getenv(
    "LOCAL_DATABASE_URL",
    os.getenv("DATABASE_URL", "postgresql+psycopg://b2b_crm:b2b_crm_dev_password@127.0.0.1:5432/b2b_crm"),
)
REDIS_URL = os.getenv("LOCAL_REDIS_URL", os.getenv("REDIS_URL", "redis://127.0.0.1:6379/0"))


@pytest.fixture()
def db_session():
    engine = create_engine(DATABASE_URL, future=True)
    connection = engine.connect()
    transaction = connection.begin()
    SessionFactory = sessionmaker(bind=connection, autoflush=False, autocommit=False)
    session: Session = SessionFactory()
    try:
        yield session
    finally:
        session.close()
        if transaction.is_active:
            transaction.rollback()
        connection.close()
        engine.dispose()


def test_all_core_tables_exist():
    engine = create_engine(DATABASE_URL, future=True)
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    engine.dispose()

    expected = {
        "leads",
        "email_verifications",
        "ai_enrichments",
        "sending_accounts",
        "email_sequences",
        "email_logs",
        "survey_responses",
        "alembic_version",
    }
    assert expected.issubset(tables), f"Missing tables: {expected - tables}"


def test_full_funnel_relational_persistence(db_session: Session):
    lead = Lead(
        company_name="SunPeak Solar Distributors LLC",
        category="Solar energy equipment supplier",
        country="USA",
        city="Austin",
        website_url="https://sunpeaksolar.example.com",
        google_place_id=f"place-{uuid.uuid4().hex[:8]}",
        status=LeadStatus.VERIFIED.value,
    )
    db_session.add(lead)
    db_session.flush()

    ev = EmailVerification(
        lead_id=lead.id,
        email="buyer@sunpeaksolar.example.com",
        source_page="https://sunpeaksolar.example.com/contact",
        syntax_valid=True,
        has_mx_records=True,
        mx_records=["mx1.sunpeaksolar.example.com"],
        is_disposable=False,
        is_role_account=False,
        is_catch_all=False,
        smtp_reachable=True,
        smtp_deliverable=True,
        mocked=True,
        status=EmailVerificationStatus.VALID.value,
    )
    enrichment = AIEnrichment(
        lead_id=lead.id,
        raw_markdown_summary="# SunPeak Solar\nCommercial solar distributor in Texas.",
        crawled_urls=["https://sunpeaksolar.example.com", "https://sunpeaksolar.example.com/about"],
        company_type="Regional Distributor",
        main_products=["Commercial Solar Panels", "Hybrid Inverters"],
        icebreaker="Noticed SunPeak supplies commercial hybrid inverters across Austin — congrats on the 84 five-star local installs.",
        llm_model="deepseek-chat",
    )
    account = SendingAccount(
        label="Outreach Subdomain 01",
        from_name="Alex Chen",
        email=f"alex-{uuid.uuid4().hex[:6]}@outreach-a.example.com",
        smtp_host="smtp.example.com",
        smtp_username="alex@outreach-a.example.com",
        smtp_password="app-password",
        imap_host="imap.example.com",
        imap_username="alex@outreach-a.example.com",
        imap_password="app-password",
        daily_limit=40,
    )
    sequence = EmailSequence(
        name="US Solar Distributor Q1",
        status=SequenceStatus.ACTIVE.value,
        steps=[
            {
                "step_number": 1,
                "delay_days": 0,
                "subject_template": "Quick question for {{company_name}}",
                "body_template": "{{icebreaker}}\n\nQuick 60s survey: {{survey_link}}",
            }
        ],
    )
    db_session.add_all([ev, enrichment, account, sequence])
    db_session.flush()

    log = EmailLog(
        lead_id=lead.id,
        email_verification_id=ev.id,
        sequence_id=sequence.id,
        sending_account_id=account.id,
        step_number=1,
        recipient_email="buyer@sunpeaksolar.example.com",
        subject="Quick question for SunPeak Solar Distributors LLC",
        body_text="Plain text cold email body",
        scheduled_at=dt.datetime.now(dt.timezone.utc),
        status=EmailLogStatus.QUEUED.value,
        message_id=f"<{uuid.uuid4().hex}@outreach-a.example.com>",
    )
    survey = SurveyResponse(
        lead_id=lead.id,
        typebot_result_id=f"tb-{uuid.uuid4().hex[:8]}",
        purchase_volume="2x 40HQ containers / quarter",
        pain_points="Long lead times on UL-certified inverters",
        budget_range="$150k - $300k",
        raw_answers={"volume": "2x 40HQ", "budget": "$150k-$300k"},
    )
    lead.intent_level = IntentLevel.HIGH_INTENT.value
    lead.status = LeadStatus.SURVEYED.value

    db_session.add_all([log, survey])
    db_session.flush()

    assert lead.ai_enrichment.company_type == "Regional Distributor"
    assert len(lead.email_verifications) == 1
    assert len(lead.email_logs) == 1
    assert len(lead.survey_responses) == 1


def test_redline_catch_all_cannot_be_marked_valid(db_session: Session):
    lead = Lead(company_name="CatchAll Corp")
    db_session.add(lead)
    db_session.flush()

    bad_ev = EmailVerification(
        lead_id=lead.id,
        email="any@catchall.example.com",
        syntax_valid=True,
        has_mx_records=True,
        is_catch_all=True,
        status=EmailVerificationStatus.VALID.value,
    )
    db_session.add(bad_ev)
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()


def test_redline_trigger_blocks_catch_all_and_invalid_in_email_logs(db_session: Session):
    lead = Lead(company_name="Risky Mail Co")
    db_session.add(lead)
    db_session.flush()

    risky_catch_all = EmailVerification(
        lead_id=lead.id,
        email="info@risky.example.com",
        syntax_valid=True,
        has_mx_records=True,
        is_catch_all=True,
        is_role_account=True,
        status=EmailVerificationStatus.RISKY.value,
    )
    db_session.add(risky_catch_all)
    db_session.flush()

    forbidden_log = EmailLog(
        lead_id=lead.id,
        email_verification_id=risky_catch_all.id,
        step_number=1,
        recipient_email="info@risky.example.com",
        subject="Should be rejected by DB trigger",
        body_text="Red-line test",
        scheduled_at=dt.datetime.now(dt.timezone.utc),
    )
    db_session.add(forbidden_log)
    with pytest.raises(DBAPIError) as exc_info:
        db_session.flush()
    assert "RED-LINE VIOLATION" in str(exc_info.value)
    db_session.rollback()


def test_redis_connectivity_and_queue_roundtrip():
    client = get_redis_client(REDIS_URL)
    assert client.ping() is True
    test_queue = f"{QUEUE_ENRICH_LEAD}:test:{uuid.uuid4().hex[:6]}"
    try:
        length = enqueue_job(client, test_queue, {"lead_id": "test-123"})
        assert length == 1
        popped = client.lpop(test_queue)
        assert popped is not None and "test-123" in popped
    finally:
        client.delete(test_queue)
        client.close()
