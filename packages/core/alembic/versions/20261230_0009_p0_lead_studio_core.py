"""P0 B2B Lead Studio migration: system_settings, acquisition_tasks, outreach_plans, and Lead extensions.

Revision ID: 20261230_0009
Revises: 20261230_0008
Create Date: 2026-12-30
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261230_0009"
down_revision: Union[str, None] = "20261230_0008"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Create system_settings singleton table
    op.create_table(
        "system_settings",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("runtime_mode", sa.String(length=16), nullable=False, server_default="DEMO"),
        sa.Column(
            "onboarding_completed",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column("llm_provider", sa.String(length=32), nullable=False, server_default="deepseek"),
        sa.Column(
            "llm_base_url",
            sa.String(length=512),
            nullable=False,
            server_default="https://api.deepseek.com/v1",
        ),
        sa.Column("llm_model", sa.String(length=128), nullable=False, server_default="deepseek-chat"),
        sa.Column("llm_api_key_enc", sa.Text(), nullable=True),
        sa.Column(
            "discovery_provider",
            sa.String(length=32),
            nullable=False,
            server_default="serper_places",
        ),
        sa.Column("discovery_api_key_enc", sa.Text(), nullable=True),
        sa.Column("default_product_desc", sa.Text(), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint("id = 1", name="ck_system_settings_singleton"),
        sa.CheckConstraint("runtime_mode IN ('DEMO','LIVE')", name="ck_system_settings_runtime_mode"),
        sa.CheckConstraint(
            "llm_provider IN ('deepseek','gemini','openai_compatible')",
            name="ck_system_settings_llm_provider",
        ),
        sa.CheckConstraint(
            "discovery_provider IN ('gosom','serper_places','google_places')",
            name="ck_system_settings_discovery_provider",
        ),
    )

    # Auto-seed default singleton row
    op.execute(
        """
        INSERT INTO system_settings (
            id, runtime_mode, onboarding_completed, llm_provider, llm_base_url,
            llm_model, discovery_provider
        )
        VALUES (
            1, 'DEMO', false, 'deepseek', 'https://api.deepseek.com/v1',
            'deepseek-chat', 'serper_places'
        )
        ON CONFLICT (id) DO NOTHING
        """
    )

    # 2. Create acquisition_tasks table
    op.create_table(
        "acquisition_tasks",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("is_demo", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("country_market", sa.String(length=128), nullable=False),
        sa.Column("target_industry", sa.String(length=255), nullable=False),
        sa.Column("my_product", sa.Text(), nullable=False),
        sa.Column("target_count", sa.Integer(), nullable=False, server_default="20"),
        sa.Column(
            "sources_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="PENDING"),
        sa.Column("current_step", sa.String(length=255), nullable=False, server_default="PENDING"),
        sa.Column("discovered_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("researched_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("qualified_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("plans_generated_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('PENDING','DISCOVERING','RESEARCHING','GENERATING_PLANS','COMPLETED','FAILED')",
            name="ck_acquisition_tasks_status",
        ),
        sa.CheckConstraint(
            "target_count >= 1 AND target_count <= 500",
            name="ck_acquisition_tasks_target_count",
        ),
        sa.CheckConstraint("discovered_count >= 0", name="ck_acquisition_tasks_discovered_nonneg"),
        sa.CheckConstraint("researched_count >= 0", name="ck_acquisition_tasks_researched_nonneg"),
        sa.CheckConstraint("qualified_count >= 0", name="ck_acquisition_tasks_qualified_nonneg"),
        sa.CheckConstraint(
            "plans_generated_count >= 0", name="ck_acquisition_tasks_plans_nonneg"
        ),
    )
    op.create_index("ix_acquisition_tasks_is_demo", "acquisition_tasks", ["is_demo"])
    op.create_index("ix_acquisition_tasks_status", "acquisition_tasks", ["status"])
    op.create_index("ix_acquisition_tasks_created_at", "acquisition_tasks", ["created_at"])

    # 3. Extend leads table with task linkage, demo isolation, and research summary columns
    op.add_column(
        "leads",
        sa.Column(
            "task_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("acquisition_tasks.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column(
        "leads",
        sa.Column("is_demo", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.add_column("leads", sa.Column("customer_type", sa.Text(), nullable=True))
    op.add_column("leads", sa.Column("recommended_action", sa.Text(), nullable=True))
    op.add_column("leads", sa.Column("source_detail", sa.Text(), nullable=True))
    op.create_index("ix_leads_task_id", "leads", ["task_id"])
    op.create_index("ix_leads_is_demo", "leads", ["is_demo"])

    # 4. Create outreach_plans table
    op.create_table(
        "outreach_plans",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "lead_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("leads.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        sa.Column(
            "task_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("acquisition_tasks.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("email_subject", sa.Text(), nullable=False),
        sa.Column("email_body", sa.Text(), nullable=False),
        sa.Column(
            "recommended_products_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "followup_steps_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "key_talking_points_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="DRAFT"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint(
            "status IN ('DRAFT','REVIEWED','QUEUED_OR_SENT')",
            name="ck_outreach_plans_status",
        ),
    )
    op.create_index("ix_outreach_plans_lead_id", "outreach_plans", ["lead_id"])
    op.create_index("ix_outreach_plans_task_id", "outreach_plans", ["task_id"])
    op.create_index("ix_outreach_plans_status", "outreach_plans", ["status"])


def downgrade() -> None:
    op.drop_index("ix_outreach_plans_status", table_name="outreach_plans")
    op.drop_index("ix_outreach_plans_task_id", table_name="outreach_plans")
    op.drop_index("ix_outreach_plans_lead_id", table_name="outreach_plans")
    op.drop_table("outreach_plans")

    op.drop_index("ix_leads_is_demo", table_name="leads")
    op.drop_index("ix_leads_task_id", table_name="leads")
    op.drop_column("leads", "source_detail")
    op.drop_column("leads", "recommended_action")
    op.drop_column("leads", "customer_type")
    op.drop_column("leads", "is_demo")
    op.drop_column("leads", "task_id")

    op.drop_index("ix_acquisition_tasks_created_at", table_name="acquisition_tasks")
    op.drop_index("ix_acquisition_tasks_status", table_name="acquisition_tasks")
    op.drop_index("ix_acquisition_tasks_is_demo", table_name="acquisition_tasks")
    op.drop_table("acquisition_tasks")

    op.drop_table("system_settings")
