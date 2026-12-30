"""V3.1 migration: BYOK Cost-Ordered Waterfall Decision-Maker Enrichment, Cost Ledger & 90-day Cache.

Revision ID: 20261230_0007
Revises: 20261230_0006
Create Date: 2026-12-30 12:20:00+00:00
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "20261230_0007"
down_revision: Union[str, None] = "20261230_0006"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Extend `icp_configs` with V3.1 waterfall trigger, budget, title, and cache TTL settings
    op.add_column(
        "icp_configs",
        sa.Column("waterfall_enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
    )
    op.add_column(
        "icp_configs",
        sa.Column("waterfall_min_icp_score", sa.Integer(), nullable=False, server_default="80"),
    )
    op.add_column(
        "icp_configs",
        sa.Column(
            "target_buyer_titles",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text(
                '\'["Purchasing Manager","Procurement Director","Head of Supply Chain","Buyer","Category Manager","Managing Director","Owner"]\'::jsonb'
            ),
        ),
    )
    op.add_column(
        "icp_configs",
        sa.Column("waterfall_daily_budget_usd", sa.Numeric(10, 2), nullable=False, server_default="5.00"),
    )
    op.add_column(
        "icp_configs",
        sa.Column("waterfall_monthly_budget_usd", sa.Numeric(10, 2), nullable=False, server_default="50.00"),
    )
    op.add_column(
        "icp_configs",
        sa.Column("waterfall_cache_ttl_days", sa.Integer(), nullable=False, server_default="90"),
    )
    op.create_check_constraint(
        "ck_icp_configs_waterfall_min_icp_score",
        "icp_configs",
        "waterfall_min_icp_score >= 0 AND waterfall_min_icp_score <= 100",
    )
    op.create_check_constraint(
        "ck_icp_configs_waterfall_budgets",
        "icp_configs",
        "waterfall_daily_budget_usd >= 0 AND waterfall_monthly_budget_usd >= 0",
    )
    op.create_check_constraint(
        "ck_icp_configs_waterfall_cache_ttl_days",
        "icp_configs",
        "waterfall_cache_ttl_days >= 1 AND waterfall_cache_ttl_days <= 365",
    )

    # 2. Create `enrichment_providers` (BYOK metadata & unit cost — NEVER stores plaintext API keys)
    op.create_table(
        "enrichment_providers",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("provider_key", sa.String(length=64), nullable=False, unique=True),
        sa.Column("display_name", sa.String(length=160), nullable=False),
        sa.Column("is_enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("priority", sa.Integer(), nullable=False, server_default="100"),
        sa.Column("cost_per_lookup_usd", sa.Numeric(10, 4), nullable=False, server_default="0.0000"),
        sa.Column("billing_mode", sa.String(length=24), nullable=False, server_default="PER_REQUEST"),
        sa.Column("api_key_env_var", sa.String(length=128), nullable=True),
        sa.Column("base_url", sa.String(length=512), nullable=True),
        sa.Column("timeout_sec", sa.Integer(), nullable=False, server_default="15"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "billing_mode IN ('FREE','PER_REQUEST','PER_VERIFIED_HIT')",
            name="ck_enrichment_providers_billing_mode",
        ),
        sa.CheckConstraint("cost_per_lookup_usd >= 0", name="ck_enrichment_providers_cost_nonneg"),
        sa.CheckConstraint("timeout_sec >= 1 AND timeout_sec <= 120", name="ck_enrichment_providers_timeout"),
    )
    op.create_index("ix_enrichment_providers_provider_key", "enrichment_providers", ["provider_key"])
    op.create_index("ix_enrichment_providers_is_enabled", "enrichment_providers", ["is_enabled"])
    op.create_index("ix_enrichment_providers_priority", "enrichment_providers", ["priority"])

    # Seed default 4 cost-ordered providers
    op.execute(
        """
        INSERT INTO enrichment_providers
            (provider_key, display_name, is_enabled, priority, cost_per_lookup_usd, billing_mode, api_key_env_var, base_url, timeout_sec)
        VALUES
            ('website_team_crawl', 'Tier 0 · Website Team & Pattern Crawl (Free)', true, 10, 0.0000, 'FREE', NULL, NULL, 15),
            ('hunter', 'Tier 1 · Hunter.io Domain Search (BYOK)', true, 20, 0.0100, 'PER_REQUEST', 'HUNTER_API_KEY', 'https://api.hunter.io/v2', 15),
            ('apollo', 'Tier 2 · Apollo.io People Match (BYOK)', true, 30, 0.0250, 'PER_VERIFIED_HIT', 'APOLLO_API_KEY', 'https://api.apollo.io/api/v1', 15),
            ('prospeo', 'Tier 3 · Prospeo Domain Email Finder (BYOK)', true, 40, 0.0400, 'PER_VERIFIED_HIT', 'PROSPEO_API_KEY', 'https://api.prospeo.io', 15)
        ON CONFLICT (provider_key) DO NOTHING;
        """
    )

    # 3. Create `lead_contacts` (decision-maker contacts with unique (lead_id, lower(email)))
    op.create_table(
        "lead_contacts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column(
            "lead_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("leads.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("full_name", sa.String(length=255), nullable=False),
        sa.Column("first_name", sa.String(length=120), nullable=True),
        sa.Column("job_title", sa.String(length=255), nullable=True),
        sa.Column("role_category", sa.String(length=24), nullable=False, server_default="GENERAL"),
        sa.Column("email", sa.String(length=320), nullable=False),
        sa.Column(
            "email_verification_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("email_verifications.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("linkedin_url", sa.String(length=512), nullable=True),
        sa.Column("source_provider", sa.String(length=64), nullable=False),
        sa.Column("is_primary", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("confidence_score", sa.Float(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "role_category IN ('PROCUREMENT','OWNER_EXEC','OPERATIONS','SALES_MGMT','GENERAL')",
            name="ck_lead_contacts_role_category",
        ),
    )
    op.create_index("ix_lead_contacts_lead_id", "lead_contacts", ["lead_id"])
    op.create_index("ix_lead_contacts_email", "lead_contacts", ["email"])
    op.create_index("ix_lead_contacts_email_verification_id", "lead_contacts", ["email_verification_id"])
    op.create_index("ix_lead_contacts_source_provider", "lead_contacts", ["source_provider"])
    op.create_index("ix_lead_contacts_is_primary", "lead_contacts", ["is_primary"])
    op.execute("CREATE INDEX ix_lead_contacts_email_lower ON lead_contacts (LOWER(email));")
    op.execute("CREATE UNIQUE INDEX uq_lead_contacts_lead_email_lower ON lead_contacts (lead_id, LOWER(email));")

    # 4. Create `enrichment_lookup_logs` (per-provider cost ledger + 90-day no-double-purchase cache)
    op.create_table(
        "enrichment_lookup_logs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column(
            "lead_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("leads.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("normalized_domain", sa.String(length=255), nullable=False),
        sa.Column("provider_key", sa.String(length=64), nullable=False),
        sa.Column("role_group", sa.String(length=64), nullable=False, server_default="buyer_exec"),
        sa.Column("cache_key", sa.String(length=64), nullable=False),
        sa.Column("cache_hit", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("outcome", sa.String(length=32), nullable=False),
        sa.Column("billed_cost_usd", sa.Numeric(10, 4), nullable=False, server_default="0.0000"),
        sa.Column("returned_email", sa.String(length=320), nullable=True),
        sa.Column("returned_contact_name", sa.String(length=255), nullable=True),
        sa.Column("returned_title", sa.String(length=255), nullable=True),
        sa.Column("raw_summary_json", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "outcome IN ('HIT_VERIFIED','HIT_REJECTED_BY_VERIFIER','MISS','NO_API_KEY','BUDGET_BLOCKED','ERROR')",
            name="ck_enrichment_lookup_logs_outcome",
        ),
        sa.CheckConstraint("billed_cost_usd >= 0", name="ck_enrichment_lookup_logs_cost_nonneg"),
    )
    op.create_index("ix_enrichment_lookup_logs_lead_id", "enrichment_lookup_logs", ["lead_id"])
    op.create_index("ix_enrichment_lookup_logs_normalized_domain", "enrichment_lookup_logs", ["normalized_domain"])
    op.create_index("ix_enrichment_lookup_logs_provider_key", "enrichment_lookup_logs", ["provider_key"])
    op.create_index("ix_enrichment_lookup_logs_cache_key", "enrichment_lookup_logs", ["cache_key"])
    op.create_index("ix_enrichment_lookup_logs_cache_hit", "enrichment_lookup_logs", ["cache_hit"])
    op.create_index("ix_enrichment_lookup_logs_outcome", "enrichment_lookup_logs", ["outcome"])
    op.create_index("ix_enrichment_lookup_logs_expires_at", "enrichment_lookup_logs", ["expires_at"])
    op.create_index("ix_enrichment_lookup_logs_created_at", "enrichment_lookup_logs", ["created_at"])
    op.create_index("ix_enrichment_lookup_logs_cache_expires", "enrichment_lookup_logs", ["cache_key", "expires_at"])


def downgrade() -> None:
    op.drop_table("enrichment_lookup_logs")
    op.execute("DROP INDEX IF EXISTS uq_lead_contacts_lead_email_lower;")
    op.execute("DROP INDEX IF EXISTS ix_lead_contacts_email_lower;")
    op.drop_table("lead_contacts")
    op.drop_table("enrichment_providers")

    op.drop_constraint("ck_icp_configs_waterfall_cache_ttl_days", "icp_configs", type_="check")
    op.drop_constraint("ck_icp_configs_waterfall_budgets", "icp_configs", type_="check")
    op.drop_constraint("ck_icp_configs_waterfall_min_icp_score", "icp_configs", type_="check")
    op.drop_column("icp_configs", "waterfall_cache_ttl_days")
    op.drop_column("icp_configs", "waterfall_monthly_budget_usd")
    op.drop_column("icp_configs", "waterfall_daily_budget_usd")
    op.drop_column("icp_configs", "target_buyer_titles")
    op.drop_column("icp_configs", "waterfall_min_icp_score")
    op.drop_column("icp_configs", "waterfall_enabled")
