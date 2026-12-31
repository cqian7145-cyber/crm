"""P0-3 migration: Outreach plan SKIPPED status & global outreach_paused master switch.

Revision ID: 20261230_0011
Revises: 20261230_0010
Create Date: 2026-12-30
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "20261230_0011"
down_revision: Union[str, None] = "20261230_0010"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_constraint("ck_outreach_plans_status", "outreach_plans", type_="check")
    op.create_check_constraint(
        "ck_outreach_plans_status",
        "outreach_plans",
        "status IN ('DRAFT','REVIEWED','QUEUED_OR_SENT','SKIPPED')",
    )
    op.add_column(
        "system_settings",
        sa.Column(
            "outreach_paused",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )


def downgrade() -> None:
    op.drop_column("system_settings", "outreach_paused")
    op.execute("UPDATE outreach_plans SET status = 'DRAFT' WHERE status = 'SKIPPED'")
    op.drop_constraint("ck_outreach_plans_status", "outreach_plans", type_="check")
    op.create_check_constraint(
        "ck_outreach_plans_status",
        "outreach_plans",
        "status IN ('DRAFT','REVIEWED','QUEUED_OR_SENT')",
    )
