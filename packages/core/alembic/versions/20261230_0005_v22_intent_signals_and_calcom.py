"""V2.2 migration: Intent Signal Radar & Cal.com Meeting Booking Loop.

Revision ID: 20261230_0005
Revises: 20261230_0004
Create Date: 2026-12-30 08:16:00+00:00
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "20261230_0005"
down_revision: Union[str, None] = "20261230_0004"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Extend `leads`: add MEETING_BOOKED status and `lead_source` column
    op.drop_constraint("ck_leads_status", "leads", type_="check")
    op.create_check_constraint(
        "ck_leads_status",
        "leads",
        "status IN ('SCRAPED','ENRICHED','LOW_FIT','VERIFIED','CONTACTED','REPLIED','SURVEYED','MEETING_BOOKED','DISQUALIFIED')",
    )
    op.add_column(
        "leads",
        sa.Column(
            "lead_source",
            sa.String(length=32),
            nullable=False,
            server_default="GOOGLE_MAPS",
        ),
    )
    op.create_check_constraint(
        "ck_leads_lead_source",
        "leads",
        "lead_source IN ('GOOGLE_MAPS','INTENT_SIGNAL','MANUAL')",
    )
    op.create_index("ix_leads_lead_source", "leads", ["lead_source"])

    # 2. Extend `icp_configs`: intent_keywords, calcom_booking_url, calcom_min_moq
    op.add_column(
        "icp_configs",
        sa.Column(
            "intent_keywords",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text(
                '\'["looking for supplier","wholesale MOQ","private label manufacturer","bulk distributor","OEM factory","request quote","reliable manufacturer"]\'::jsonb'
            ),
        ),
    )
    op.add_column("icp_configs", sa.Column("calcom_booking_url", sa.Text(), nullable=True))
    op.add_column(
        "icp_configs",
        sa.Column("calcom_min_moq", sa.Integer(), nullable=True, server_default="100"),
    )

    # 3. Create `intent_signals` table
    op.create_table(
        "intent_signals",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("source_platform", sa.String(length=32), nullable=False),
        sa.Column("external_id", sa.String(length=255), nullable=False),
        sa.Column("source_url", sa.String(length=1024), nullable=False),
        sa.Column("author_handle", sa.String(length=160), nullable=True),
        sa.Column("title", sa.String(length=512), nullable=False),
        sa.Column("raw_text", sa.Text(), nullable=False),
        sa.Column(
            "matched_keywords",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("ai_intent_score", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("ai_pain_point", sa.Text(), nullable=True),
        sa.Column("suggested_angle", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="NEW"),
        sa.Column(
            "promoted_lead_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("leads.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("detected_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("source_platform", "external_id", name="uq_intent_signals_platform_external_id"),
        sa.CheckConstraint(
            "source_platform IN ('REDDIT','FORUM_RSS','LINKEDIN_WEBHOOK','SUBSCOPE','OTHER')",
            name="ck_intent_signals_source_platform",
        ),
        sa.CheckConstraint(
            "ai_intent_score >= 0 AND ai_intent_score <= 100",
            name="ck_intent_signals_ai_intent_score",
        ),
        sa.CheckConstraint(
            "status IN ('NEW','PROMOTED','IGNORED')",
            name="ck_intent_signals_status",
        ),
    )
    op.create_index("ix_intent_signals_source_platform", "intent_signals", ["source_platform"])
    op.create_index("ix_intent_signals_ai_intent_score", "intent_signals", ["ai_intent_score"])
    op.create_index("ix_intent_signals_status", "intent_signals", ["status"])
    op.create_index("ix_intent_signals_promoted_lead_id", "intent_signals", ["promoted_lead_id"])
    op.create_index("ix_intent_signals_status_score", "intent_signals", ["status", "ai_intent_score"])

    # 4. Create `meetings` table
    op.create_table(
        "meetings",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column(
            "lead_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("leads.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("cal_booking_uid", sa.String(length=160), nullable=False, unique=True),
        sa.Column("event_type", sa.String(length=255), nullable=True),
        sa.Column("attendee_name", sa.String(length=255), nullable=True),
        sa.Column("attendee_email", sa.String(length=320), nullable=False),
        sa.Column("attendee_timezone", sa.String(length=64), nullable=True),
        sa.Column("start_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("end_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("meeting_url", sa.String(length=1024), nullable=True),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="SCHEDULED"),
        sa.Column("needs_manual_attention", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("cancellation_reason", sa.Text(), nullable=True),
        sa.Column(
            "raw_payload",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "status IN ('SCHEDULED','RESCHEDULED','CANCELLED')",
            name="ck_meetings_status",
        ),
    )
    op.create_index("ix_meetings_lead_id", "meetings", ["lead_id"])
    op.create_index("ix_meetings_cal_booking_uid", "meetings", ["cal_booking_uid"])
    op.create_index("ix_meetings_attendee_email", "meetings", ["attendee_email"])
    op.create_index("ix_meetings_start_time", "meetings", ["start_time"])
    op.create_index("ix_meetings_status", "meetings", ["status"])


def downgrade() -> None:
    op.drop_table("meetings")
    op.drop_table("intent_signals")

    op.drop_column("icp_configs", "calcom_min_moq")
    op.drop_column("icp_configs", "calcom_booking_url")
    op.drop_column("icp_configs", "intent_keywords")

    op.drop_index("ix_leads_lead_source", table_name="leads")
    op.drop_constraint("ck_leads_lead_source", "leads", type_="check")
    op.drop_column("leads", "lead_source")

    op.execute("UPDATE leads SET status = 'SURVEYED' WHERE status = 'MEETING_BOOKED';")
    op.drop_constraint("ck_leads_status", "leads", type_="check")
    op.create_check_constraint(
        "ck_leads_status",
        "leads",
        "status IN ('SCRAPED','ENRICHED','LOW_FIT','VERIFIED','CONTACTED','REPLIED','SURVEYED','DISQUALIFIED')",
    )
