"""V3.2 migration: DocuSeal Sample Agreement / PI E-Sign Documents, Webhook Idempotency & Deal Progression.

Revision ID: 20261230_0008
Revises: 20261230_0007
Create Date: 2026-12-30
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261230_0008"
down_revision: Union[str, None] = "20261230_0007"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Extend leads status CHECK constraint with SAMPLE_CONFIRMED & DEAL_WON + deal value columns
    op.drop_constraint("ck_leads_status", "leads", type_="check")
    op.create_check_constraint(
        "ck_leads_status",
        "leads",
        "status IN ('SCRAPED','ENRICHED','LOW_FIT','VERIFIED','CONTACTED','REPLIED','SURVEYED','MEETING_BOOKED','SAMPLE_CONFIRMED','DEAL_WON','DISQUALIFIED')",
    )
    op.add_column("leads", sa.Column("deal_value_usd", sa.Numeric(precision=12, scale=2), nullable=True))
    op.add_column(
        "leads",
        sa.Column("deal_currency", sa.String(length=8), nullable=False, server_default="USD"),
    )
    op.add_column("leads", sa.Column("won_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index("ix_leads_won_at", "leads", ["won_at"])

    # 2. Extend icp_configs with seller billing info & deal-won outbound webhook
    op.add_column("icp_configs", sa.Column("seller_company_name", sa.Text(), nullable=True))
    op.add_column("icp_configs", sa.Column("seller_address", sa.Text(), nullable=True))
    op.add_column("icp_configs", sa.Column("seller_bank_details", sa.Text(), nullable=True))
    op.add_column(
        "icp_configs",
        sa.Column(
            "default_payment_terms_sample",
            sa.Text(),
            nullable=False,
            server_default="100% Prepaid via PayPal / Stripe / T/T before sample dispatch",
        ),
    )
    op.add_column(
        "icp_configs",
        sa.Column(
            "default_payment_terms_bulk",
            sa.Text(),
            nullable=False,
            server_default="30% T/T deposit upon PI confirmation, 70% balance before shipment",
        ),
    )
    op.add_column("icp_configs", sa.Column("deal_won_webhook_url", sa.Text(), nullable=True))

    # 3. Create esign_documents table
    op.create_table(
        "esign_documents",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("lead_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("leads.id", ondelete="CASCADE"), nullable=False),
        sa.Column("reply_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("email_replies.id", ondelete="SET NULL"), nullable=True),
        sa.Column("document_number", sa.String(length=48), nullable=False, unique=True),
        sa.Column("doc_type", sa.String(length=32), nullable=False, server_default="SAMPLE_AGREEMENT"),
        sa.Column("provider", sa.String(length=24), nullable=False, server_default="mock"),
        sa.Column("external_submission_id", sa.String(length=160), nullable=False, unique=True),
        sa.Column("signing_url", sa.Text(), nullable=False),
        sa.Column("signed_pdf_url", sa.Text(), nullable=True),
        sa.Column("audit_log_url", sa.Text(), nullable=True),
        sa.Column("buyer_company", sa.String(length=255), nullable=False),
        sa.Column("buyer_name", sa.String(length=255), nullable=False),
        sa.Column("buyer_email", sa.String(length=320), nullable=False),
        sa.Column("currency", sa.String(length=8), nullable=False, server_default="USD"),
        sa.Column("incoterm", sa.String(length=16), nullable=False, server_default="FOB"),
        sa.Column("payment_terms", sa.Text(), nullable=False),
        sa.Column("line_items_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("subtotal_amount", sa.Numeric(precision=12, scale=2), nullable=False, server_default="0.00"),
        sa.Column("shipping_fee", sa.Numeric(precision=12, scale=2), nullable=False, server_default="0.00"),
        sa.Column("discount_amount", sa.Numeric(precision=12, scale=2), nullable=False, server_default="0.00"),
        sa.Column("total_amount", sa.Numeric(precision=12, scale=2), nullable=False, server_default="0.00"),
        sa.Column("valid_until", sa.Date(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("rendered_html", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="SENT"),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("viewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("declined_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decline_reason", sa.Text(), nullable=True),
        sa.Column("raw_webhook_payload", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("doc_type IN ('SAMPLE_AGREEMENT','FORMAL_PI')", name="ck_esign_documents_doc_type"),
        sa.CheckConstraint("provider IN ('docuseal','documenso','mock')", name="ck_esign_documents_provider"),
        sa.CheckConstraint("incoterm IN ('EXW','FOB','CIF','DDP')", name="ck_esign_documents_incoterm"),
        sa.CheckConstraint(
            "status IN ('SENT','VIEWED','COMPLETED','DECLINED','VOIDED','EXPIRED')",
            name="ck_esign_documents_status",
        ),
        sa.CheckConstraint("subtotal_amount >= 0", name="ck_esign_documents_subtotal_nonneg"),
        sa.CheckConstraint("shipping_fee >= 0", name="ck_esign_documents_shipping_nonneg"),
        sa.CheckConstraint("discount_amount >= 0", name="ck_esign_documents_discount_nonneg"),
        sa.CheckConstraint("total_amount >= 0", name="ck_esign_documents_total_nonneg"),
    )
    op.create_index("ix_esign_documents_lead_id", "esign_documents", ["lead_id"])
    op.create_index("ix_esign_documents_reply_id", "esign_documents", ["reply_id"])
    op.create_index("ix_esign_documents_doc_type", "esign_documents", ["doc_type"])
    op.create_index("ix_esign_documents_status", "esign_documents", ["status"])
    op.create_index("ix_esign_documents_lead_status", "esign_documents", ["lead_id", "status"])

    # 4. Create esign_webhook_events idempotency & audit log table
    op.create_table(
        "esign_webhook_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("provider", sa.String(length=24), nullable=False),
        sa.Column("event_key", sa.String(length=255), nullable=False, unique=True),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("external_submission_id", sa.String(length=160), nullable=True),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("payload_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
    )
    op.create_index("ix_esign_webhook_events_provider", "esign_webhook_events", ["provider"])
    op.create_index("ix_esign_webhook_events_event_type", "esign_webhook_events", ["event_type"])
    op.create_index("ix_esign_webhook_events_ext_sub", "esign_webhook_events", ["external_submission_id"])


def downgrade() -> None:
    op.drop_index("ix_esign_webhook_events_ext_sub", table_name="esign_webhook_events")
    op.drop_index("ix_esign_webhook_events_event_type", table_name="esign_webhook_events")
    op.drop_index("ix_esign_webhook_events_provider", table_name="esign_webhook_events")
    op.drop_table("esign_webhook_events")

    op.drop_index("ix_esign_documents_lead_status", table_name="esign_documents")
    op.drop_index("ix_esign_documents_status", table_name="esign_documents")
    op.drop_index("ix_esign_documents_doc_type", table_name="esign_documents")
    op.drop_index("ix_esign_documents_reply_id", table_name="esign_documents")
    op.drop_index("ix_esign_documents_lead_id", table_name="esign_documents")
    op.drop_table("esign_documents")

    op.drop_column("icp_configs", "deal_won_webhook_url")
    op.drop_column("icp_configs", "default_payment_terms_bulk")
    op.drop_column("icp_configs", "default_payment_terms_sample")
    op.drop_column("icp_configs", "seller_bank_details")
    op.drop_column("icp_configs", "seller_address")
    op.drop_column("icp_configs", "seller_company_name")

    op.drop_index("ix_leads_won_at", table_name="leads")
    op.drop_column("leads", "won_at")
    op.drop_column("leads", "deal_currency")
    op.drop_column("leads", "deal_value_usd")

    op.execute(
        "UPDATE leads SET status = 'MEETING_BOOKED' WHERE status IN ('SAMPLE_CONFIRMED','DEAL_WON')"
    )
    op.drop_constraint("ck_leads_status", "leads", type_="check")
    op.create_check_constraint(
        "ck_leads_status",
        "leads",
        "status IN ('SCRAPED','ENRICHED','LOW_FIT','VERIFIED','CONTACTED','REPLIED','SURVEYED','MEETING_BOOKED','DISQUALIFIED')",
    )
