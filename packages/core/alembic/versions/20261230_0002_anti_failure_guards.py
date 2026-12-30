"""Add Phase 3 anti-failure tables and columns (suppression_list, lead timezone, circuit breaker).

Revision ID: 20261230_0002
Revises: 20261230_0001
Create Date: 2026-12-30 07:35:00+00:00
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "20261230_0002"
down_revision: Union[str, None] = "20261230_0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Global suppression list (email or domain blacklist)
    op.create_table(
        "suppression_list",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("email", sa.String(length=320), nullable=True),
        sa.Column("domain", sa.String(length=255), nullable=True),
        sa.Column("reason", sa.String(length=32), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "reason IN ('UNSUBSCRIBED','HARD_BOUNCE','MANUAL_DNC')",
            name="ck_suppression_list_reason",
        ),
        sa.CheckConstraint(
            "email IS NOT NULL OR domain IS NOT NULL",
            name="ck_suppression_list_email_or_domain",
        ),
    )
    op.execute(
        "CREATE UNIQUE INDEX uq_suppression_list_lower_email ON suppression_list (lower(email)) WHERE email IS NOT NULL;"
    )
    op.execute(
        "CREATE UNIQUE INDEX uq_suppression_list_lower_domain ON suppression_list (lower(domain)) WHERE domain IS NOT NULL;"
    )

    # 2. Timezone-aware scheduling fields on leads
    op.add_column("leads", sa.Column("latitude", sa.Float(), nullable=True))
    op.add_column("leads", sa.Column("longitude", sa.Float(), nullable=True))
    op.add_column("leads", sa.Column("timezone", sa.String(length=64), nullable=True))
    op.create_index("ix_leads_timezone", "leads", ["timezone"])

    # 3. Sending account circuit breaker fields + PAUSED_ERROR status
    op.add_column(
        "sending_accounts",
        sa.Column("consecutive_errors", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "sending_accounts",
        sa.Column("bounces_today", sa.Integer(), nullable=False, server_default="0"),
    )
    op.drop_constraint("ck_sending_accounts_health_status", "sending_accounts", type_="check")
    op.create_check_constraint(
        "ck_sending_accounts_health_status",
        "sending_accounts",
        "health_status IN ('HEALTHY','WARMING','COOLDOWN','ERROR','PAUSED','PAUSED_ERROR')",
    )


def downgrade() -> None:
    op.drop_constraint("ck_sending_accounts_health_status", "sending_accounts", type_="check")
    op.create_check_constraint(
        "ck_sending_accounts_health_status",
        "sending_accounts",
        "health_status IN ('HEALTHY','WARMING','COOLDOWN','ERROR','PAUSED')",
    )
    op.drop_column("sending_accounts", "bounces_today")
    op.drop_column("sending_accounts", "consecutive_errors")

    op.drop_index("ix_leads_timezone", table_name="leads")
    op.drop_column("leads", "timezone")
    op.drop_column("leads", "longitude")
    op.drop_column("leads", "latitude")

    op.execute("DROP INDEX IF EXISTS uq_suppression_list_lower_domain;")
    op.execute("DROP INDEX IF EXISTS uq_suppression_list_lower_email;")
    op.drop_table("suppression_list")
