"""V3.0 Knowledge Base (Docling + pgvector) API: document upload, SKU tiered pricing, and Hybrid RAG search."""

from __future__ import annotations

import datetime as dt
import uuid
from dataclasses import asdict
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import asc, desc, func, select
from sqlalchemy.orm import Session, selectinload

from b2b_core.database import get_db
from b2b_core.models import KnowledgeChunk, KnowledgeDocument, ProductPriceTier
from knowledge_rag.ingestion import DuplicateDocumentError, ingest_knowledge_file
from knowledge_rag.retriever import retrieve_knowledge_for_reply

router = APIRouter(prefix="/api/knowledge", tags=["knowledge"])


class KnowledgeDocumentUpdateIn(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=255)
    is_active: bool | None = None
    currency: str | None = Field(default=None, min_length=1, max_length=16)
    incoterm_default: str | None = None
    effective_from: dt.date | None = None
    effective_until: dt.date | None = None
    clear_effective_until: bool = False


class KnowledgeSearchIn(BaseModel):
    query: str = Field(..., min_length=1, max_length=2000)
    top_k: int = Field(default=5, ge=1, le=20)


def _is_expired(effective_until: dt.date | None) -> bool:
    return effective_until is not None and effective_until < dt.date.today()


def _serialize_document(doc: KnowledgeDocument) -> dict[str, Any]:
    return {
        "id": str(doc.id),
        "title": doc.title,
        "filename": doc.filename,
        "file_type": doc.file_type,
        "sha256_hash": doc.sha256_hash,
        "parser_engine": doc.parser_engine,
        "status": doc.status,
        "chunk_count": doc.chunk_count,
        "sku_count": doc.sku_count,
        "currency": doc.currency,
        "incoterm_default": doc.incoterm_default,
        "effective_from": doc.effective_from.isoformat() if doc.effective_from else None,
        "effective_until": doc.effective_until.isoformat() if doc.effective_until else None,
        "is_expired": _is_expired(doc.effective_until),
        "is_active": doc.is_active,
        "error_message": doc.error_message,
        "created_at": doc.created_at.isoformat(),
        "updated_at": doc.updated_at.isoformat(),
    }


def _serialize_tier(t: ProductPriceTier, doc: KnowledgeDocument | None = None) -> dict[str, Any]:
    parent = doc or t.document
    eff_until = parent.effective_until if parent else None
    return {
        "id": str(t.id),
        "document_id": str(t.document_id),
        "document_title": parent.title if parent else None,
        "filename": parent.filename if parent else None,
        "sku_code": t.sku_code,
        "product_name": t.product_name,
        "category": t.category,
        "moq": t.moq,
        "max_qty": t.max_qty,
        "unit_price": float(t.unit_price),
        "currency": t.currency,
        "incoterm": t.incoterm,
        "lead_time_days": t.lead_time_days,
        "packaging_info": t.packaging_info,
        "certifications": list(t.certifications or []),
        "is_active": bool(t.is_active and (parent.is_active if parent else True)),
        "effective_until": eff_until.isoformat() if eff_until else None,
        "is_expired": _is_expired(eff_until),
    }


def _parse_optional_date(raw: str | None) -> dt.date | None:
    if not raw or not raw.strip():
        return None
    try:
        return dt.date.fromisoformat(raw.strip()[:10])
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"Invalid date format (expected YYYY-MM-DD): {raw}") from exc


@router.post("/upload", status_code=201)
async def upload_knowledge_document(
    file: UploadFile = File(...),
    title: str | None = Form(default=None),
    file_type: str | None = Form(default=None),
    currency: str = Form(default="USD"),
    incoterm_default: str = Form(default="FOB"),
    effective_from: str | None = Form(default=None),
    effective_until: str | None = Form(default=None),
    db: Session = Depends(get_db),
):
    from api.upload_guard import LIMIT, validate_file
    raw_bytes = await file.read(LIMIT+1)
    validate_file(file.filename,raw_bytes,file_type)
    if not raw_bytes:
        raise HTTPException(status_code=400, detail="Uploaded file is empty")

    eff_from = _parse_optional_date(effective_from)
    eff_until = _parse_optional_date(effective_until)

    try:
        doc = ingest_knowledge_file(
            db=db,
            file_bytes=raw_bytes,
            filename=file.filename or "upload.bin",
            title=title,
            file_type=file_type,
            currency=currency,
            incoterm_default=incoterm_default,
            effective_from=eff_from,
            effective_until=eff_until,
        )
    except DuplicateDocumentError as exc:
        raise HTTPException(
            status_code=409,
            detail={
                "message": str(exc),
                "duplicate": True,
                "existing_document_id": str(exc.existing.id),
                "existing_filename": exc.existing.filename,
            },
        ) from exc
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"Document parsing failed: {exc}") from exc

    return _serialize_document(doc)


@router.get("/documents")
def list_knowledge_documents(
    file_type: str | None = Query(default=None),
    is_active: bool | None = Query(default=None),
    db: Session = Depends(get_db),
):
    stmt = select(KnowledgeDocument).order_by(desc(KnowledgeDocument.created_at))
    if file_type:
        stmt = stmt.where(KnowledgeDocument.file_type == file_type.upper())
    if is_active is not None:
        stmt = stmt.where(KnowledgeDocument.is_active.is_(is_active))
    docs = db.execute(stmt).scalars().all()
    return [_serialize_document(d) for d in docs]


@router.get("/documents/{doc_id}")
def get_knowledge_document_detail(doc_id: uuid.UUID, db: Session = Depends(get_db)):
    doc = db.get(KnowledgeDocument, doc_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="Knowledge document not found")

    tiers = (
        db.execute(
            select(ProductPriceTier)
            .where(ProductPriceTier.document_id == doc.id)
            .order_by(asc(ProductPriceTier.sku_code), asc(ProductPriceTier.incoterm), asc(ProductPriceTier.moq))
        )
        .scalars()
        .all()
    )
    chunks = (
        db.execute(
            select(KnowledgeChunk)
            .where(KnowledgeChunk.document_id == doc.id)
            .order_by(asc(KnowledgeChunk.chunk_index))
            .limit(20)
        )
        .scalars()
        .all()
    )

    detail = _serialize_document(doc)
    detail["price_tiers"] = [_serialize_tier(t, doc) for t in tiers]
    detail["chunks"] = [
        {
            "id": str(c.id),
            "chunk_index": c.chunk_index,
            "section_title": c.section_title,
            "page_or_sheet": c.page_or_sheet,
            "chunk_type": c.chunk_type,
            "content_markdown": c.content_markdown,
            "metadata_json": c.metadata_json,
        }
        for c in chunks
    ]
    return detail


@router.patch("/documents/{doc_id}")
def update_knowledge_document(
    doc_id: uuid.UUID,
    payload: KnowledgeDocumentUpdateIn,
    db: Session = Depends(get_db),
):
    doc = db.get(KnowledgeDocument, doc_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="Knowledge document not found")

    if payload.title is not None:
        doc.title = payload.title.strip()
    if payload.is_active is not None:
        doc.is_active = payload.is_active
    if payload.currency is not None:
        doc.currency = payload.currency.strip().upper()
    if payload.incoterm_default is not None:
        term = payload.incoterm_default.strip().upper()
        if term not in ("EXW", "FOB", "CIF", "DDP"):
            raise HTTPException(status_code=400, detail=f"Invalid incoterm: {term}")
        doc.incoterm_default = term
    if payload.effective_from is not None:
        doc.effective_from = payload.effective_from
    if payload.clear_effective_until:
        doc.effective_until = None
    elif payload.effective_until is not None:
        doc.effective_until = payload.effective_until

    db.commit()
    db.refresh(doc)
    return _serialize_document(doc)


@router.delete("/documents/{doc_id}", status_code=204)
def delete_knowledge_document(doc_id: uuid.UUID, db: Session = Depends(get_db)):
    doc = db.get(KnowledgeDocument, doc_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="Knowledge document not found")

    storage_path = Path(doc.storage_path) if doc.storage_path else None
    db.delete(doc)
    db.commit()

    if storage_path and storage_path.exists() and storage_path.is_file():
        try:
            storage_path.unlink()
        except OSError:
            pass
    return None


@router.get("/skus")
def list_knowledge_skus(
    sku_code: str | None = Query(default=None),
    incoterm: str | None = Query(default=None),
    is_active: bool | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=500),
    db: Session = Depends(get_db),
):
    stmt = (
        select(ProductPriceTier)
        .join(KnowledgeDocument, ProductPriceTier.document_id == KnowledgeDocument.id)
        .options(selectinload(ProductPriceTier.document))
        .order_by(asc(ProductPriceTier.sku_code), asc(ProductPriceTier.incoterm), asc(ProductPriceTier.moq))
    )
    if sku_code and sku_code.strip():
        like = f"%{sku_code.strip().lower()}%"
        stmt = stmt.where(
            func.lower(ProductPriceTier.sku_code).like(like)
            | func.lower(ProductPriceTier.product_name).like(like)
        )
    if incoterm and incoterm.strip():
        stmt = stmt.where(ProductPriceTier.incoterm == incoterm.strip().upper())
    if is_active is not None:
        if is_active:
            stmt = stmt.where(ProductPriceTier.is_active.is_(True), KnowledgeDocument.is_active.is_(True))
        else:
            stmt = stmt.where(
                ProductPriceTier.is_active.is_(False) | KnowledgeDocument.is_active.is_(False)
            )

    rows = db.execute(stmt.limit(limit)).scalars().all()
    return [_serialize_tier(t) for t in rows]


@router.post("/search")
def search_knowledge_base(payload: KnowledgeSearchIn, db: Session = Depends(get_db)):
    result = retrieve_knowledge_for_reply(db, payload.query, top_k=payload.top_k)
    return {
        "query": result.query_text,
        "intent": asdict(result.intent),
        "valid_price_tiers": [asdict(t) for t in result.valid_price_tiers],
        "expired_price_tiers": [asdict(t) for t in result.expired_price_tiers],
        "chunks": [asdict(c) for c in result.chunks],
        "rag_citations": result.rag_citations,
        "pricing_warning": result.pricing_warning,
        "missing_placeholders": result.missing_placeholders,
    }
