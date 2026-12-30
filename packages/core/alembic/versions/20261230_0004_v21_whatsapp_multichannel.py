"""V2.1 migration: EvolutionAPI WhatsApp multi-channel outreach & cross-channel suppression.

Revision ID: 20261230_0004
Revises: 20261230_0003
Create Date: 2026-12-30 08:02:00+00:00
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "20261230_0004"
down_revision: Union[str, None] = "20261230_0003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Extend `suppression_list` with E.164 phone suppression
    op.add_column("suppression_list", sa.Column("phone_e164", sa.String(length=32), nullable=True))
    op.drop_constraint("ck_suppression_list_email_or_domain", "suppression_list", type_="check")
    op.create_check_constraint(
        "ck_suppression_list_email_or_domain",
        "suppression_list",
        "email IS NOT NULL OR domain IS NOT NULL OR phone_e164 IS NOT NULL",
    )
    op.create_index("ix_suppression_list_phone_e164", "suppression_list", ["phone_e164"])
    op.execute(
        "CREATE UNIQUE INDEX uq_suppression_list_phone_e164 ON suppression_list (phone_e164) WHERE phone_e164 IS NOT NULL;"
    )

    # 2. Extend `leads` with phone_e164, wa_status, wa_checked_at
    op.add_column("leads", sa.Column("phone_e164", sa.String(length=32), nullable=True))
    op.add_column(
        "leads",
        sa.Column("wa_status", sa.String(length=24), nullable=False, server_default="UNKNOWN"),
    )
    op.add_column("leads", sa.Column("wa_checked_at", sa.DateTime(timezone=True), nullable=True))
    op.create_check_constraint(
        "ck_leads_wa_status",
        "leads",
        "wa_status IN ('UNKNOWN','VALID','NOT_ON_WHATSAPP','CONTACTED','REPLIED','OPTED_OUT')",
    )
    op.create_index("ix_leads_phone_e164", "leads", ["phone_e164"])
    op.create_index("ix_leads_wa_status", "leads", ["wa_status"])

    # 3. Extend `icp_configs` with cross-channel WA orchestration settings & templates
    op.add_column(
        "icp_configs",
        sa.Column("wa_fallback_enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
    )
    op.add_column(
        "icp_configs",
        sa.Column("wa_followup_enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
    )
    op.add_column(
        "icp_configs",
        sa.Column("wa_followup_delay_days", sa.Integer(), nullable=False, server_default="3"),
    )
    op.add_column(
        "icp_configs",
        sa.Column(
            "wa_fallback_template",
            sa.Text(),
            nullable=False,
            server_default=(
                "Hi {{company_name}} team! {{icebreaker}} "
                "Would you like our latest wholesale catalog? Quick 60s spec link: {{survey_link}}"
            ),
        ),
    )
    op.add_column(
        "icp_configs",
        sa.Column(
            "wa_followup_template",
            sa.Text(),
            nullable=False,
            server_default=(
                "Hi {{company_name}} team, quick follow-up on the email I sent ({{email_subject}}). "
                "Happy to send MOQ/lead-time specs here or via {{survey_link}} — let me know if helpful!"
            ),
        ),
    )
    op.create_check_constraint(
        "ck_icp_configs_wa_followup_delay_days",
        "icp_configs",
        "wa_followup_delay_days >= 1 AND wa_followup_delay_days <= 30",
    )

    # 4. Create `wa_instances` table
    op.create_table(
        "wa_instances",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("instance_name", sa.String(length=128), nullable=False, unique=True),
        sa.Column("phone_number", sa.String(length=32), nullable=True),
        sa.Column("api_base_url", sa.String(length=512), nullable=False, server_default="http://evolution-api:8080"),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="CONNECTED"),
        sa.Column("daily_limit", sa.Integer(), nullable=False, server_default="20"),
        sa.Column("sent_today", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("daily_counter_reset_date", sa.Date(), nullable=False, server_default=sa.func.current_date()),
        sa.Column("consecutive_errors", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("last_health_check_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "status IN ('CONNECTED','DISCONNECTED','PAUSED_ERROR','QR_PENDING')",
            name="ck_wa_instances_status",
        ),
        sa.CheckConstraint("daily_limit >= 1 AND daily_limit <= 100", name="ck_wa_instances_daily_limit"),
        sa.CheckConstraint("sent_today >= 0", name="ck_wa_instances_sent_today"),
    )
    op.create_index("ix_wa_instances_status", "wa_instances", ["status"])

    # 5. Create `wa_messages` table
    op.create_table(
        "wa_messages",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column(
            "lead_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("leads.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "wa_instance_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("wa_instances.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("direction", sa.String(length=16), nullable=False),
        sa.Column("trigger_type", sa.String(length=24), nullable=False),
        sa.Column("remote_jid", sa.String(length=128), nullable=False),
        sa.Column("body_text", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="PENDING"),
        sa.Column("scheduled_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("external_message_id", sa.String(length=255), nullable=True, unique=True),
        sa.Column("ai_category", sa.String(length=24), nullable=True),
        sa.Column("ai_confidence", sa.Float(), nullable=True),
        sa.Column("ai_summary", sa.Text(), nullable=True),
        sa.Column("draft_body", sa.Text(), nullable=True),
        sa.Column("draft_status", sa.String(length=24), nullable=False, server_default="NOT_NEEDED"),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("direction IN ('OUTBOUND','INBOUND')", name="ck_wa_messages_direction"),
        sa.CheckConstraint(
            "trigger_type IN ('EMAIL_FALLBACK','EMAIL_FOLLOWUP','MANUAL','INBOUND_REPLY')",
            name="ck_wa_messages_trigger_type",
        ),
        sa.CheckConstraint(
            "status IN ('PENDING','SENT','FAILED','CANCELLED','RECEIVED')",
            name="ck_wa_messages_status",
        ),
        sa.CheckConstraint(
            "ai_category IS NULL OR ai_category IN ('INTERESTED','OBJECTION','OOO','UNSUBSCRIBE')",
            name="ck_wa_messages_ai_category",
        ),
        sa.CheckConstraint(
            "draft_status IN ('NOT_NEEDED','PENDING','APPROVED_SENT','DISCARDED')",
            name="ck_wa_messages_draft_status",
        ),
    )
    op.create_index("ix_wa_messages_lead_id", "wa_messages", ["lead_id"])
    op.create_index("ix_wa_messages_wa_instance_id", "wa_messages", ["wa_instance_id"])
    op.create_index("ix_wa_messages_direction", "wa_messages", ["direction"])
    op.create_index("ix_wa_messages_status", "wa_messages", ["status"])
    op.create_index("ix_wa_messages_scheduled_at", "wa_messages", ["scheduled_at"])
    op.create_index("ix_wa_messages_draft_status", "wa_messages", ["draft_status"])
    op.create_index("ix_wa_messages_status_scheduled_at", "wa_messages", ["status", "scheduled_at"])


def downgrade() -> None:
    op.drop_table("wa_messages")
    op.drop_table("wa_instances")

    op.drop_constraint("ck_icp_configs_wa_followup_delay_days", "icp_configs", type_="check")
    op.drop_column("icp_configs", "wa_followup_template")
    op.drop_column("icp_configs", "wa_fallback_template")
    op.drop_column("icp_configs", "wa_followup_delay_days")
    op.drop_column("icp_configs", "wa_followup_enabled")
    op.drop_column("icp_configs", "wa_fallback_enabled")

    op.drop_index("ix_leads_wa_status", table_name="leads")
    op.drop_index("ix_leads_phone_e164", table_name="leads")
    op.drop_constraint("ck_leads_wa_status", "leads", type_="check")
    op.drop_column("leads", "wa_checked_at")
    op.drop_column("leads", "wa_status")
    op.drop_column("leads", "phone_e164")

    op.execute("DROP INDEX IF EXISTS uq_suppression_list_phone_e164;")
    op.drop_index("ix_suppression_list_phone_e164", table_name="suppression_list")
    op.execute("DELETE FROM suppression_list WHERE email IS NULL AND domain IS NULL;")
    op.drop_constraint("ck_suppression_list_email_or_domain", "suppression_list", type_="check")
    op.create_check_constraint(
        "ck_suppression_list_email_or_domain",
        "suppression_list",
        "email IS NOT NULL OR domain IS NOT NULL",
    )
    op.drop_column("suppression_list", "phone_e164")
