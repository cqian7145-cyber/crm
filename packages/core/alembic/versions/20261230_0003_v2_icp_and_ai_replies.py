"""V2.0 migration: ICP 0-100 scoring gate, icp_configs knowledge base, and email_replies AI triage.

Revision ID: 20261230_0003
Revises: 20261230_0002
Create Date: 2026-12-30 07:48:00+00:00
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "20261230_0003"
down_revision: Union[str, None] = "20261230_0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Extend `leads` status CHECK constraint with LOW_FIT + add ICP & OOO columns
    op.drop_constraint("ck_leads_status", "leads", type_="check")
    op.create_check_constraint(
        "ck_leads_status",
        "leads",
        "status IN ('SCRAPED','ENRICHED','LOW_FIT','VERIFIED','CONTACTED','REPLIED','SURVEYED','DISQUALIFIED')",
    )
    op.add_column("leads", sa.Column("icp_score", sa.Integer(), nullable=True))
    op.add_column(
        "leads",
        sa.Column("icp_override", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.add_column("leads", sa.Column("snooze_until", sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        "leads",
        sa.Column("ooo_reschedule_count", sa.Integer(), nullable=False, server_default="0"),
    )
    op.create_check_constraint(
        "ck_leads_icp_score_range",
        "leads",
        "icp_score IS NULL OR (icp_score >= 0 AND icp_score <= 100)",
    )
    op.create_index("ix_leads_icp_score", "leads", ["icp_score"])

    # 2. Extend `ai_enrichments` with ICP score, pass flag, reason, and JSONB breakdown
    op.add_column("ai_enrichments", sa.Column("icp_score", sa.Integer(), nullable=True))
    op.add_column("ai_enrichments", sa.Column("icp_passed", sa.Boolean(), nullable=True))
    op.add_column("ai_enrichments", sa.Column("icp_reason", sa.Text(), nullable=True))
    op.add_column(
        "ai_enrichments",
        sa.Column("icp_breakdown", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.create_check_constraint(
        "ck_ai_enrichments_icp_score_range",
        "ai_enrichments",
        "icp_score IS NULL OR (icp_score >= 0 AND icp_score <= 100)",
    )

    # 3. Create `icp_configs` table + seed default active row
    op.create_table(
        "icp_configs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("product_summary", sa.Text(), nullable=False),
        sa.Column("target_industries", sa.Text(), nullable=False),
        sa.Column("disqualify_keywords", sa.Text(), nullable=False),
        sa.Column("min_score", sa.Integer(), nullable=False, server_default="75"),
        sa.Column("faq_knowledge_base", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("min_score >= 0 AND min_score <= 100", name="ck_icp_configs_min_score"),
    )
    op.create_index("ix_icp_configs_is_active", "icp_configs", ["is_active"])

    # Seed one default editable ICP config if table is empty
    op.execute(
        """
        INSERT INTO icp_configs (
            name, is_active, product_summary, target_industries, disqualify_keywords, min_score, faq_knowledge_base
        )
        SELECT
            'Default Cross-Border B2B Wholesale ICP',
            TRUE,
            'Direct factory supplier of commercial solar panels, hybrid inverters, specialty coffee equipment, and wholesale B2B supply lines with CE/UL certifications, stable 15-25 day lead times, and flexible OEM packaging.',
            'Regional distributors, B2B wholesalers, offline specialty retail chains, commercial installers, automotive/equipment dealers, and local service providers.',
            'personal blog, news portal, government agency, non-profit charity, student project, job board, individual freelancer portfolio, affiliate review site',
            75,
            '- MOQ: Standard trial order starts at 50 units (mixed SKUs supported for first order); container pricing applies at 500+ units.' || E'\n' ||
            '- Lead Time: 7-12 business days for stocked SKUs; 18-25 days for custom OEM/private-label orders.' || E'\n' ||
            '- Samples: Paid evaluation samples ship via DHL/FedEx within 3-5 business days; sample fee is 100% credited on first bulk order.' || E'\n' ||
            '- Certifications & Warranty: CE, RoHS, and UL-listed variants available; 24-month commercial warranty with spare-part buffer.' || E'\n' ||
            '- Pricing Policy: Never fabricate unverified prices — invite prospect to confirm volume or use [请补充当前阶梯报价] placeholder for human review.'
        WHERE NOT EXISTS (SELECT 1 FROM icp_configs);
        """
    )

    # 4. Create `email_replies` table for IMAP reply triage & human-in-the-loop drafts
    op.create_table(
        "email_replies",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column(
            "lead_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("leads.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "email_log_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("email_logs.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "sending_account_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sending_accounts.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("message_id", sa.String(length=255), nullable=False, unique=True),
        sa.Column("in_reply_to", sa.String(length=255), nullable=True),
        sa.Column("sender_email", sa.String(length=320), nullable=False),
        sa.Column("subject", sa.String(length=255), nullable=False),
        sa.Column("body_text", sa.Text(), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("ai_category", sa.String(length=24), nullable=False),
        sa.Column("ai_confidence", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("ai_summary", sa.Text(), nullable=True),
        sa.Column("ooo_return_date", sa.Date(), nullable=True),
        sa.Column("draft_subject", sa.String(length=255), nullable=True),
        sa.Column("draft_body", sa.Text(), nullable=True),
        sa.Column("draft_status", sa.String(length=24), nullable=False, server_default="NOT_NEEDED"),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "ai_category IN ('INTERESTED','OBJECTION','OOO','UNSUBSCRIBE')",
            name="ck_email_replies_ai_category",
        ),
        sa.CheckConstraint(
            "draft_status IN ('NOT_NEEDED','PENDING','APPROVED_SENT','DISCARDED')",
            name="ck_email_replies_draft_status",
        ),
    )
    op.create_index("ix_email_replies_lead_id", "email_replies", ["lead_id"])
    op.create_index("ix_email_replies_email_log_id", "email_replies", ["email_log_id"])
    op.create_index("ix_email_replies_sending_account_id", "email_replies", ["sending_account_id"])
    op.create_index("ix_email_replies_sender_email", "email_replies", ["sender_email"])
    op.create_index("ix_email_replies_ai_category", "email_replies", ["ai_category"])
    op.create_index("ix_email_replies_draft_status", "email_replies", ["draft_status"])


def downgrade() -> None:
    op.drop_table("email_replies")
    op.drop_table("icp_configs")

    op.drop_constraint("ck_ai_enrichments_icp_score_range", "ai_enrichments", type_="check")
    op.drop_column("ai_enrichments", "icp_breakdown")
    op.drop_column("ai_enrichments", "icp_reason")
    op.drop_column("ai_enrichments", "icp_passed")
    op.drop_column("ai_enrichments", "icp_score")

    op.drop_index("ix_leads_icp_score", table_name="leads")
    op.drop_constraint("ck_leads_icp_score_range", "leads", type_="check")
    op.drop_column("leads", "ooo_reschedule_count")
    op.drop_column("leads", "snooze_until")
    op.drop_column("leads", "icp_override")
    op.drop_column("leads", "icp_score")

    op.execute("UPDATE leads SET status = 'ENRICHED' WHERE status = 'LOW_FIT';")
    op.drop_constraint("ck_leads_status", "leads", type_="check")
    op.create_check_constraint(
        "ck_leads_status",
        "leads",
        "status IN ('SCRAPED','ENRICHED','VERIFIED','CONTACTED','REPLIED','SURVEYED','DISQUALIFIED')",
    )
