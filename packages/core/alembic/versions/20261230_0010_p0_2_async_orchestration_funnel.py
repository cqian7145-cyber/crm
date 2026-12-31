"""P0-2 migration: Async task funnel telemetry, cancellation/retry tracking, and multi-source channels.

Revision ID: 20261230_0010
Revises: 20261230_0009
Create Date: 2026-12-30
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261230_0010"
down_revision: Union[str, None] = "20261230_0009"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Extend acquisition_tasks status CHECK + funnel stats + cancellation & stage status JSON
    op.drop_constraint("ck_acquisition_tasks_status", "acquisition_tasks", type_="check")
    op.create_check_constraint(
        "ck_acquisition_tasks_status",
        "acquisition_tasks",
        "status IN ('PENDING','DISCOVERING','RESEARCHING','GENERATING_PLANS','COMPLETED','PARTIAL_FAILED','CANCELLED','FAILED')",
    )

    op.add_column(
        "acquisition_tasks",
        sa.Column("deduped_count", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "acquisition_tasks",
        sa.Column("contacts_extracted_count", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "acquisition_tasks",
        sa.Column("verified_valid_count", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "acquisition_tasks",
        sa.Column("risky_or_invalid_count", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "acquisition_tasks",
        sa.Column("failed_count", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "acquisition_tasks",
        sa.Column("cancel_requested", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.add_column(
        "acquisition_tasks",
        sa.Column(
            "stage_status_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
    )

    op.create_check_constraint("ck_acquisition_tasks_deduped_nonneg", "acquisition_tasks", "deduped_count >= 0")
    op.create_check_constraint(
        "ck_acquisition_tasks_contacts_nonneg", "acquisition_tasks", "contacts_extracted_count >= 0"
    )
    op.create_check_constraint(
        "ck_acquisition_tasks_verified_valid_nonneg", "acquisition_tasks", "verified_valid_count >= 0"
    )
    op.create_check_constraint(
        "ck_acquisition_tasks_risky_invalid_nonneg", "acquisition_tasks", "risky_or_invalid_count >= 0"
    )
    op.create_check_constraint("ck_acquisition_tasks_failed_nonneg", "acquisition_tasks", "failed_count >= 0")

    # 2. Extend leads with per-lead research_status, research_error, and standardized source_channel
    op.add_column(
        "leads",
        sa.Column("research_status", sa.String(length=24), nullable=False, server_default="PENDING"),
    )
    op.add_column("leads", sa.Column("research_error", sa.Text(), nullable=True))
    op.add_column("leads", sa.Column("source_channel", sa.String(length=32), nullable=True))

    op.create_check_constraint(
        "ck_leads_research_status",
        "leads",
        "research_status IN ('PENDING','COMPLETED','FAILED')",
    )
    op.create_index("ix_leads_research_status", "leads", ["research_status"])
    op.create_index("ix_leads_source_channel", "leads", ["source_channel"])

    # Backfill existing already-enriched leads as COMPLETED
    op.execute(
        """
        UPDATE leads
        SET research_status = 'COMPLETED'
        WHERE id IN (SELECT lead_id FROM ai_enrichments)
        """
    )


def downgrade() -> None:
    op.drop_index("ix_leads_source_channel", table_name="leads")
    op.drop_index("ix_leads_research_status", table_name="leads")
    op.drop_constraint("ck_leads_research_status", "leads", type_="check")
    op.drop_column("leads", "source_channel")
    op.drop_column("leads", "research_error")
    op.drop_column("leads", "research_status")

    op.drop_constraint("ck_acquisition_tasks_failed_nonneg", "acquisition_tasks", type_="check")
    op.drop_constraint("ck_acquisition_tasks_risky_invalid_nonneg", "acquisition_tasks", type_="check")
    op.drop_constraint("ck_acquisition_tasks_verified_valid_nonneg", "acquisition_tasks", type_="check")
    op.drop_constraint("ck_acquisition_tasks_contacts_nonneg", "acquisition_tasks", type_="check")
    op.drop_constraint("ck_acquisition_tasks_deduped_nonneg", "acquisition_tasks", type_="check")

    op.drop_column("acquisition_tasks", "stage_status_json")
    op.drop_column("acquisition_tasks", "cancel_requested")
    op.drop_column("acquisition_tasks", "failed_count")
    op.drop_column("acquisition_tasks", "risky_or_invalid_count")
    op.drop_column("acquisition_tasks", "verified_valid_count")
    op.drop_column("acquisition_tasks", "contacts_extracted_count")
    op.drop_column("acquisition_tasks", "deduped_count")

    op.execute(
        "UPDATE acquisition_tasks SET status = 'FAILED' WHERE status IN ('PARTIAL_FAILED','CANCELLED')"
    )
    op.drop_constraint("ck_acquisition_tasks_status", "acquisition_tasks", type_="check")
    op.create_check_constraint(
        "ck_acquisition_tasks_status",
        "acquisition_tasks",
        "status IN ('PENDING','DISCOVERING','RESEARCHING','GENERATING_PLANS','COMPLETED','FAILED')",
    )
