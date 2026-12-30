"""V3.0 migration: Docling + pgvector Product Catalog, Tiered Pricing & RAG Citations.

Revision ID: 20261230_0006
Revises: 20261230_0005
Create Date: 2026-12-30 08:32:00+00:00
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql

revision: str = "20261230_0006"
down_revision: Union[str, None] = "20261230_0005"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 0. Ensure pgvector extension is enabled
    op.execute("CREATE EXTENSION IF NOT EXISTS vector;")

    # 1. Create `knowledge_documents`
    op.create_table(
        "knowledge_documents",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("filename", sa.String(length=255), nullable=False),
        sa.Column("file_type", sa.String(length=32), nullable=False, server_default="PDF_CATALOG"),
        sa.Column("storage_path", sa.String(length=1024), nullable=False),
        sa.Column("sha256_hash", sa.String(length=64), nullable=False, unique=True),
        sa.Column("parser_engine", sa.String(length=24), nullable=False, server_default="lightweight"),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="PENDING"),
        sa.Column("chunk_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("sku_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("currency", sa.String(length=16), nullable=False, server_default="USD"),
        sa.Column("incoterm_default", sa.String(length=16), nullable=False, server_default="FOB"),
        sa.Column("effective_from", sa.Date(), nullable=True),
        sa.Column("effective_until", sa.Date(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "file_type IN ('PDF_CATALOG','EXCEL_PRICING','CERTIFICATION','OTHER')",
            name="ck_knowledge_documents_file_type",
        ),
        sa.CheckConstraint(
            "parser_engine IN ('docling','lightweight')",
            name="ck_knowledge_documents_parser_engine",
        ),
        sa.CheckConstraint(
            "status IN ('PENDING','PROCESSING','READY','FAILED')",
            name="ck_knowledge_documents_status",
        ),
        sa.CheckConstraint(
            "incoterm_default IN ('EXW','FOB','CIF','DDP')",
            name="ck_knowledge_documents_incoterm_default",
        ),
    )
    op.create_index("ix_knowledge_documents_file_type", "knowledge_documents", ["file_type"])
    op.create_index("ix_knowledge_documents_sha256_hash", "knowledge_documents", ["sha256_hash"])
    op.create_index("ix_knowledge_documents_status", "knowledge_documents", ["status"])
    op.create_index("ix_knowledge_documents_effective_until", "knowledge_documents", ["effective_until"])
    op.create_index("ix_knowledge_documents_is_active", "knowledge_documents", ["is_active"])

    # 2. Create `knowledge_chunks` with pgvector(1536), HNSW cosine index, and GIN full-text search index
    op.create_table(
        "knowledge_chunks",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column(
            "document_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("knowledge_documents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("chunk_index", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("section_title", sa.String(length=255), nullable=True),
        sa.Column("page_or_sheet", sa.String(length=128), nullable=True),
        sa.Column("chunk_type", sa.String(length=24), nullable=False, server_default="TEXT"),
        sa.Column("content_markdown", sa.Text(), nullable=False),
        sa.Column(
            "metadata_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("embedding", Vector(1536), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "chunk_type IN ('TEXT','TABLE','SKU_ROW')",
            name="ck_knowledge_chunks_chunk_type",
        ),
    )
    op.create_index("ix_knowledge_chunks_document_id", "knowledge_chunks", ["document_id"])
    op.create_index("ix_knowledge_chunks_chunk_type", "knowledge_chunks", ["chunk_type"])
    op.create_index("ix_knowledge_chunks_doc_idx", "knowledge_chunks", ["document_id", "chunk_index"])
    op.execute(
        "CREATE INDEX ix_knowledge_chunks_embedding_hnsw ON knowledge_chunks "
        "USING hnsw (embedding vector_cosine_ops);"
    )
    op.execute(
        "CREATE INDEX ix_knowledge_chunks_content_fts ON knowledge_chunks "
        "USING gin (to_tsvector('english', content_markdown));"
    )

    # 3. Create `product_price_tiers` with case-insensitive SKU index
    op.create_table(
        "product_price_tiers",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column(
            "document_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("knowledge_documents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("sku_code", sa.String(length=128), nullable=False),
        sa.Column("product_name", sa.String(length=255), nullable=False),
        sa.Column("category", sa.String(length=128), nullable=True),
        sa.Column("moq", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("max_qty", sa.Integer(), nullable=True),
        sa.Column("unit_price", sa.Numeric(12, 4), nullable=False),
        sa.Column("currency", sa.String(length=16), nullable=False, server_default="USD"),
        sa.Column("incoterm", sa.String(length=16), nullable=False, server_default="FOB"),
        sa.Column("lead_time_days", sa.String(length=128), nullable=True),
        sa.Column("packaging_info", sa.Text(), nullable=True),
        sa.Column(
            "certifications",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "raw_row_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.CheckConstraint("moq >= 1", name="ck_product_price_tiers_moq"),
        sa.CheckConstraint("max_qty IS NULL OR max_qty >= moq", name="ck_product_price_tiers_max_qty"),
        sa.CheckConstraint("unit_price >= 0", name="ck_product_price_tiers_unit_price"),
        sa.CheckConstraint(
            "incoterm IN ('EXW','FOB','CIF','DDP')",
            name="ck_product_price_tiers_incoterm",
        ),
    )
    op.create_index("ix_product_price_tiers_document_id", "product_price_tiers", ["document_id"])
    op.create_index("ix_product_price_tiers_sku_code", "product_price_tiers", ["sku_code"])
    op.create_index("ix_product_price_tiers_incoterm", "product_price_tiers", ["incoterm"])
    op.create_index("ix_product_price_tiers_is_active", "product_price_tiers", ["is_active"])
    op.execute("CREATE INDEX ix_product_price_tiers_sku_lower ON product_price_tiers (LOWER(sku_code));")

    # 4. Extend `email_replies` and `wa_messages` with rag_citations & pricing_warning
    op.add_column(
        "email_replies",
        sa.Column(
            "rag_citations",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
    )
    op.add_column("email_replies", sa.Column("pricing_warning", sa.Text(), nullable=True))

    op.add_column(
        "wa_messages",
        sa.Column(
            "rag_citations",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
    )
    op.add_column("wa_messages", sa.Column("pricing_warning", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("wa_messages", "pricing_warning")
    op.drop_column("wa_messages", "rag_citations")
    op.drop_column("email_replies", "pricing_warning")
    op.drop_column("email_replies", "rag_citations")

    op.execute("DROP INDEX IF EXISTS ix_product_price_tiers_sku_lower;")
    op.drop_table("product_price_tiers")

    op.execute("DROP INDEX IF EXISTS ix_knowledge_chunks_content_fts;")
    op.execute("DROP INDEX IF EXISTS ix_knowledge_chunks_embedding_hnsw;")
    op.drop_table("knowledge_chunks")

    op.drop_table("knowledge_documents")
