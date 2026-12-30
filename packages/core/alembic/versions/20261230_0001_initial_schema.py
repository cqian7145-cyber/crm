"""Initial B2B outbound workbench schema with DB-level red-line guards.

Revision ID: 20261230_0001
Revises:
Create Date: 2026-12-30 07:20:00+00:00
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "20261230_0001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS pgcrypto;")

    # 1. leads
    op.create_table(
        "leads",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("company_name", sa.String(length=255), nullable=False),
        sa.Column("category", sa.String(length=255), nullable=True),
        sa.Column("country", sa.String(length=100), nullable=True),
        sa.Column("city", sa.String(length=120), nullable=True),
        sa.Column("address", sa.Text(), nullable=True),
        sa.Column("phone", sa.String(length=64), nullable=True),
        sa.Column("website_url", sa.String(length=512), nullable=True),
        sa.Column("google_maps_url", sa.String(length=512), nullable=True),
        sa.Column("google_place_id", sa.String(length=128), nullable=True, unique=True),
        sa.Column("rating", sa.Float(), nullable=True),
        sa.Column("review_count", sa.Integer(), nullable=True),
        sa.Column("source", sa.String(length=64), nullable=False, server_default="gosom_gmaps"),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="SCRAPED"),
        sa.Column("intent_level", sa.String(length=32), nullable=False, server_default="UNKNOWN"),
        sa.Column("primary_email", sa.String(length=320), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "status IN ('SCRAPED','ENRICHED','VERIFIED','CONTACTED','REPLIED','SURVEYED','DISQUALIFIED')",
            name="ck_leads_status",
        ),
        sa.CheckConstraint(
            "intent_level IN ('UNKNOWN','LOW','MEDIUM','HIGH_INTENT')",
            name="ck_leads_intent_level",
        ),
    )
    op.create_index("ix_leads_country", "leads", ["country"])
    op.create_index("ix_leads_website_url", "leads", ["website_url"])
    op.create_index("ix_leads_status", "leads", ["status"])
    op.create_index("ix_leads_intent_level", "leads", ["intent_level"])
    op.create_index("ix_leads_primary_email", "leads", ["primary_email"])
    op.create_index("ix_leads_status_intent", "leads", ["status", "intent_level"])

    # 2. email_verifications
    op.create_table(
        "email_verifications",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column(
            "lead_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("leads.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("email", sa.String(length=320), nullable=False),
        sa.Column("source_page", sa.String(length=512), nullable=True),
        sa.Column("syntax_valid", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("has_mx_records", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("mx_records", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("is_disposable", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("is_role_account", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("is_catch_all", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("smtp_reachable", sa.Boolean(), nullable=True),
        sa.Column("smtp_deliverable", sa.Boolean(), nullable=True),
        sa.Column("smtp_response", sa.Text(), nullable=True),
        sa.Column("mocked", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="INVALID"),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("lead_id", "email", name="uq_email_verifications_lead_email"),
        sa.CheckConstraint("status IN ('VALID','INVALID','RISKY')", name="ck_email_verifications_status"),
        sa.CheckConstraint(
            "NOT (status = 'VALID' AND is_catch_all = TRUE)",
            name="ck_email_verifications_no_valid_catch_all",
        ),
    )
    op.create_index("ix_email_verifications_lead_id", "email_verifications", ["lead_id"])
    op.create_index("ix_email_verifications_email", "email_verifications", ["email"])
    op.create_index("ix_email_verifications_status", "email_verifications", ["status"])

    # 3. ai_enrichments
    op.create_table(
        "ai_enrichments",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column(
            "lead_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("leads.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        sa.Column("raw_markdown_summary", sa.Text(), nullable=True),
        sa.Column("crawled_urls", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("company_type", sa.String(length=128), nullable=True),
        sa.Column("main_products", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("icebreaker", sa.Text(), nullable=True),
        sa.Column("icebreaker_edited", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("llm_model", sa.String(length=128), nullable=True),
        sa.Column("raw_llm_json", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_ai_enrichments_lead_id", "ai_enrichments", ["lead_id"])

    # 4. sending_accounts
    op.create_table(
        "sending_accounts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("label", sa.String(length=128), nullable=False),
        sa.Column("from_name", sa.String(length=128), nullable=False),
        sa.Column("email", sa.String(length=320), nullable=False, unique=True),
        sa.Column("smtp_host", sa.String(length=255), nullable=False),
        sa.Column("smtp_port", sa.Integer(), nullable=False, server_default="587"),
        sa.Column("smtp_use_tls", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("smtp_username", sa.String(length=320), nullable=False),
        sa.Column("smtp_password", sa.String(length=512), nullable=False),
        sa.Column("imap_host", sa.String(length=255), nullable=False),
        sa.Column("imap_port", sa.Integer(), nullable=False, server_default="993"),
        sa.Column("imap_use_ssl", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("imap_username", sa.String(length=320), nullable=False),
        sa.Column("imap_password", sa.String(length=512), nullable=False),
        sa.Column("daily_limit", sa.Integer(), nullable=False, server_default="40"),
        sa.Column("sent_today", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("daily_counter_reset_date", sa.Date(), nullable=False, server_default=sa.func.current_date()),
        sa.Column("last_sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_imap_sync_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("health_status", sa.String(length=24), nullable=False, server_default="HEALTHY"),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("daily_limit >= 1 AND daily_limit <= 200", name="ck_sending_accounts_daily_limit"),
        sa.CheckConstraint("sent_today >= 0", name="ck_sending_accounts_sent_today"),
        sa.CheckConstraint(
            "health_status IN ('HEALTHY','WARMING','COOLDOWN','ERROR','PAUSED')",
            name="ck_sending_accounts_health_status",
        ),
    )
    op.create_index("ix_sending_accounts_email", "sending_accounts", ["email"])
    op.create_index("ix_sending_accounts_health_status", "sending_accounts", ["health_status"])

    # 5a. email_sequences
    op.create_table(
        "email_sequences",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="DRAFT"),
        sa.Column("steps", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("min_delay_seconds", sa.Integer(), nullable=False, server_default="180"),
        sa.Column("max_delay_seconds", sa.Integer(), nullable=False, server_default="480"),
        sa.Column("survey_base_url", sa.String(length=512), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("status IN ('DRAFT','ACTIVE','PAUSED','ARCHIVED')", name="ck_email_sequences_status"),
        sa.CheckConstraint("min_delay_seconds >= 10", name="ck_email_sequences_min_delay"),
        sa.CheckConstraint("max_delay_seconds >= min_delay_seconds", name="ck_email_sequences_delay_range"),
    )
    op.create_index("ix_email_sequences_status", "email_sequences", ["status"])

    # 5b. email_logs
    op.create_table(
        "email_logs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column(
            "lead_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("leads.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "email_verification_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("email_verifications.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "sequence_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("email_sequences.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "sending_account_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sending_accounts.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("step_number", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("recipient_email", sa.String(length=320), nullable=False),
        sa.Column("subject", sa.String(length=255), nullable=False),
        sa.Column("body_text", sa.Text(), nullable=False),
        sa.Column("scheduled_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="QUEUED"),
        sa.Column("message_id", sa.String(length=255), nullable=True, unique=True),
        sa.Column("in_reply_to_message_id", sa.String(length=255), nullable=True),
        sa.Column("reply_snippet", sa.Text(), nullable=True),
        sa.Column("replied_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "status IN ('QUEUED','SENDING','SENT','FAILED','CANCELLED','REPLIED')",
            name="ck_email_logs_status",
        ),
        sa.CheckConstraint("step_number >= 1", name="ck_email_logs_step_number"),
    )
    op.create_index("ix_email_logs_lead_id", "email_logs", ["lead_id"])
    op.create_index("ix_email_logs_email_verification_id", "email_logs", ["email_verification_id"])
    op.create_index("ix_email_logs_sequence_id", "email_logs", ["sequence_id"])
    op.create_index("ix_email_logs_sending_account_id", "email_logs", ["sending_account_id"])
    op.create_index("ix_email_logs_recipient_email", "email_logs", ["recipient_email"])
    op.create_index("ix_email_logs_scheduled_at", "email_logs", ["scheduled_at"])
    op.create_index("ix_email_logs_status", "email_logs", ["status"])
    op.create_index("ix_email_logs_message_id", "email_logs", ["message_id"])
    op.create_index("ix_email_logs_status_scheduled_at", "email_logs", ["status", "scheduled_at"])

    # 6. survey_responses
    op.create_table(
        "survey_responses",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column(
            "lead_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("leads.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("typebot_result_id", sa.String(length=128), nullable=True, unique=True),
        sa.Column("purchase_volume", sa.String(length=255), nullable=True),
        sa.Column("pain_points", sa.Text(), nullable=True),
        sa.Column("budget_range", sa.String(length=255), nullable=True),
        sa.Column("raw_answers", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_survey_responses_lead_id", "survey_responses", ["lead_id"])

    # Red-line DB Trigger: NEVER allow unverified or catch-all emails into email_logs
    op.execute(
        """
        CREATE OR REPLACE FUNCTION enforce_verified_non_catchall_email()
        RETURNS TRIGGER AS $$
        DECLARE
            v_status VARCHAR(16);
            v_catch_all BOOLEAN;
            v_email VARCHAR(320);
            v_lead_id UUID;
        BEGIN
            SELECT status, is_catch_all, email, lead_id
              INTO v_status, v_catch_all, v_email, v_lead_id
              FROM email_verifications
             WHERE id = NEW.email_verification_id;

            IF NOT FOUND THEN
                RAISE EXCEPTION 'RED-LINE VIOLATION: email_verification_id % does not exist', NEW.email_verification_id;
            END IF;

            IF v_lead_id <> NEW.lead_id THEN
                RAISE EXCEPTION 'RED-LINE VIOLATION: email_verification does not belong to lead_id %', NEW.lead_id;
            END IF;

            IF lower(v_email) <> lower(NEW.recipient_email) THEN
                RAISE EXCEPTION 'RED-LINE VIOLATION: recipient_email (%) does not match verified email (%)', NEW.recipient_email, v_email;
            END IF;

            IF v_status <> 'VALID' OR v_catch_all = TRUE THEN
                RAISE EXCEPTION 'RED-LINE VIOLATION: refusing to enqueue non-VALID or catch_all email (status=%, is_catch_all=%)', v_status, v_catch_all;
            END IF;

            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;

        CREATE TRIGGER trg_enforce_verified_non_catchall_email
        BEFORE INSERT OR UPDATE OF email_verification_id, recipient_email, lead_id
        ON email_logs
        FOR EACH ROW
        EXECUTE FUNCTION enforce_verified_non_catchall_email();
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_enforce_verified_non_catchall_email ON email_logs;")
    op.execute("DROP FUNCTION IF EXISTS enforce_verified_non_catchall_email();")
    op.drop_table("survey_responses")
    op.drop_table("email_logs")
    op.drop_table("email_sequences")
    op.drop_table("sending_accounts")
    op.drop_table("ai_enrichments")
    op.drop_table("email_verifications")
    op.drop_table("leads")
