"""Document ingestion pipeline: SHA-256 dedup, disk persistence, Docling/lightweight parse, embeddings & SQL storage."""

from __future__ import annotations

import datetime as dt
import hashlib
import os
import re
import uuid
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from b2b_core.config import get_settings
from b2b_core.enums import Incoterm, KnowledgeDocumentStatus, KnowledgeFileType
from b2b_core.models import KnowledgeChunk, KnowledgeDocument, ProductPriceTier
from knowledge_rag.embeddings import embed_texts
from knowledge_rag.parser import DoclingParser


class DuplicateDocumentError(Exception):
    def __init__(self, existing: KnowledgeDocument) -> None:
        self.existing = existing
        super().__init__(
            f"Duplicate file already uploaded (id={existing.id}, filename={existing.filename}, sha256={existing.sha256_hash[:12]}...)"
        )


def _safe_filename(name: str) -> str:
    base = Path(name or "document.bin").name
    cleaned = re.sub(r"[^A-Za-z0-9._\-]+", "_", base).strip("_")
    return cleaned or "document.bin"


def _infer_file_type(filename: str, explicit: str | None) -> str:
    valid = {f.value for f in KnowledgeFileType}
    if explicit and explicit.upper() in valid:
        return explicit.upper()
    ext = Path(filename).suffix.lower()
    if ext in (".xlsx", ".xlsm", ".csv"):
        return KnowledgeFileType.EXCEL_PRICING.value
    if ext == ".pdf":
        return KnowledgeFileType.PDF_CATALOG.value
    return KnowledgeFileType.OTHER.value


def ingest_knowledge_file(
    db: Session,
    *,
    file_bytes: bytes,
    filename: str,
    title: str | None = None,
    file_type: str | None = None,
    currency: str = "USD",
    incoterm_default: str = "FOB",
    effective_from: dt.date | None = None,
    effective_until: dt.date | None = None,
    is_active: bool = True,
    parser_mode: str | None = None,
) -> KnowledgeDocument:
    """Persist uploaded PDF/XLSX, deduplicate by SHA-256, parse chunks & SKU tiers, embed, and save to Postgres."""
    if not file_bytes:
        raise ValueError("Uploaded file is empty")

    sha256_hex = hashlib.sha256(file_bytes).hexdigest()
    existing = db.execute(
        select(KnowledgeDocument).where(KnowledgeDocument.sha256_hash == sha256_hex)
    ).scalar_one_or_none()
    if existing is not None:
        raise DuplicateDocumentError(existing)

    settings = get_settings()
    upload_root = Path(os.getenv("KNOWLEDGE_UPLOAD_DIR") or settings.knowledge_upload_dir).resolve()
    upload_root.mkdir(parents=True, exist_ok=True)

    safe_name = _safe_filename(filename)
    doc_id = uuid.uuid4()
    disk_path = upload_root / f"{doc_id.hex[:12]}_{safe_name}"
    disk_path.write_bytes(file_bytes)

    resolved_type = _infer_file_type(safe_name, file_type)
    resolved_incoterm = incoterm_default.strip().upper() if incoterm_default else Incoterm.FOB.value
    if resolved_incoterm not in {i.value for i in Incoterm}:
        resolved_incoterm = Incoterm.FOB.value

    doc = KnowledgeDocument(
        id=doc_id,
        title=(title or Path(safe_name).stem).strip()[:255],
        filename=safe_name[:255],
        file_type=resolved_type,
        storage_path=str(disk_path),
        sha256_hash=sha256_hex,
        status=KnowledgeDocumentStatus.PROCESSING.value,
        currency=(currency or "USD").strip().upper()[:16],
        incoterm_default=resolved_incoterm,
        effective_from=effective_from,
        effective_until=effective_until,
        is_active=is_active,
    )
    db.add(doc)
    db.flush()

    try:
        parser = DoclingParser(mode=parser_mode)
        parsed = parser.parse(
            disk_path,
            currency_default=doc.currency,
            incoterm_default=doc.incoterm_default,
        )
        doc.parser_engine = parsed.parser_engine

        # Batch-compute embeddings for all chunks
        texts = [c.content_markdown for c in parsed.chunks]
        vectors = embed_texts(texts) if texts else []

        for idx, (chunk, vec) in enumerate(zip(parsed.chunks, vectors)):
            db.add(
                KnowledgeChunk(
                    document_id=doc.id,
                    chunk_index=idx,
                    section_title=chunk.section_title,
                    page_or_sheet=chunk.page_or_sheet,
                    chunk_type=chunk.chunk_type,
                    content_markdown=chunk.content_markdown,
                    metadata_json=chunk.metadata_json,
                    embedding=vec,
                )
            )

        for tier in parsed.price_tiers:
            db.add(
                ProductPriceTier(
                    document_id=doc.id,
                    sku_code=tier.sku_code,
                    product_name=tier.product_name,
                    category=tier.category,
                    moq=tier.moq,
                    max_qty=tier.max_qty,
                    unit_price=tier.unit_price,
                    currency=tier.currency,
                    incoterm=tier.incoterm,
                    lead_time_days=tier.lead_time_days,
                    packaging_info=tier.packaging_info,
                    certifications=tier.certifications,
                    raw_row_json=tier.raw_row_json,
                    is_active=True,
                )
            )

        doc.chunk_count = len(parsed.chunks)
        doc.sku_count = len(parsed.price_tiers)
        doc.status = KnowledgeDocumentStatus.READY.value
        doc.error_message = None
        db.commit()
        db.refresh(doc)
        return doc
    except Exception as exc:
        doc.status = KnowledgeDocumentStatus.FAILED.value
        doc.error_message = str(exc)[:2000]
        db.commit()
        db.refresh(doc)
        raise
