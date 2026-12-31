"""P0-4 tiered runtime modes (DEMO / LIVE_DISCOVERY / LIVE_FULL) and unified settings columns.

Revision ID: 20261230_0012
Revises: 20261230_0011
Create Date: 2026-12-30 20:00:00
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "20261230_0012"
down_revision = "20261230_0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("ck_system_settings_runtime_mode", "system_settings", type_="check")
    op.alter_column(
        "system_settings",
        "runtime_mode",
        existing_type=sa.String(length=16),
        type_=sa.String(length=24),
        existing_nullable=False,
        existing_server_default="DEMO",
    )
    op.create_check_constraint(
        "ck_system_settings_runtime_mode",
        "system_settings",
        "runtime_mode IN ('DEMO','LIVE','LIVE_DISCOVERY','LIVE_FULL')",
    )

    op.add_column("system_settings", sa.Column("web_search_api_key_enc", sa.Text(), nullable=True))
    op.add_column(
        "system_settings",
        sa.Column("default_country_market", sa.String(length=128), nullable=True),
    )
    op.add_column(
        "system_settings",
        sa.Column("default_target_industry", sa.String(length=255), nullable=True),
    )
    op.add_column("system_settings", sa.Column("company_intro", sa.Text(), nullable=True))
    op.add_column(
        "system_settings",
        sa.Column("typebot_survey_url", sa.String(length=512), nullable=True),
    )
    op.add_column("system_settings", sa.Column("webhook_secret_enc", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("system_settings", "webhook_secret_enc")
    op.drop_column("system_settings", "typebot_survey_url")
    op.drop_column("system_settings", "company_intro")
    op.drop_column("system_settings", "default_target_industry")
    op.drop_column("system_settings", "default_country_market")
    op.drop_column("system_settings", "web_search_api_key_enc")

    op.execute(
        "UPDATE system_settings SET runtime_mode = 'LIVE' "
        "WHERE runtime_mode IN ('LIVE_DISCOVERY','LIVE_FULL')"
    )
    op.drop_constraint("ck_system_settings_runtime_mode", "system_settings", type_="check")
    op.alter_column(
        "system_settings",
        "runtime_mode",
        existing_type=sa.String(length=24),
        type_=sa.String(length=16),
        existing_nullable=False,
        existing_server_default="DEMO",
    )
    op.create_check_constraint(
        "ck_system_settings_runtime_mode",
        "system_settings",
        "runtime_mode IN ('DEMO','LIVE')",
    )
