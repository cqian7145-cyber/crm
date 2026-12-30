"""Hybrid Retriever: Structured SKU Tiered Pricing Lookup + pgvector Cosine & PostgreSQL FTS (RRF)."""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from b2b_core.enums import KnowledgeDocumentStatus
from b2b_core.models import KnowledgeChunk, KnowledgeDocument, ProductPriceTier
from knowledge_rag.embeddings import embed_text

SKU_REGEX = re.compile(r"\b([A-Z]{1,5}-\d{2,5}[A-Z]?|[A-Z]{2,4}\d{3,5}[A-Z]?)\b")
QTY_REGEX = re.compile(
    r"\b(\d{1,3}(?:,\d{3})+|\d{2,6})\s*(?:pcs|pieces|units|sets|cartons|boxes|件|台|套)\b",
    re.IGNORECASE,
)
QTY_PREFIX_REGEX = re.compile(
    r"\b(?:qty|quantity|moq|order|for)\s*[:=]?\s*(\d{1,3}(?:,\d{3})+|\d{2,6})\b",
    re.IGNORECASE,
)
INCOTERM_REGEX = re.compile(r"\b(DDP|CIF|FOB|EXW)\b", re.IGNORECASE)
DDP_DEST_REGEX = re.compile(r"\bDDP\s+([A-Za-z][A-Za-z\s]{1,28}?)(?:[,.?!\n]|$)", re.IGNORECASE)

SKU_STOP_WORDS = {
    "ISO9001", "ISO-9001", "UL61730", "UL-61730", "IEC61215", "IEC-61215",
    "MOQ100", "MOQ500", "USD100", "USD500", "FOB2026", "EXW2026",
}


@dataclass
class QueryIntent:
    sku_codes: list[str]
    requested_qty: int | None
    requested_incoterms: list[str]
    ddp_destination: str | None


@dataclass
class MatchedTierHit:
    tier_id: str
    document_id: str
    filename: str
    document_title: str
    sku_code: str
    product_name: str
    category: str | None
    moq: int
    max_qty: int | None
    unit_price: float
    currency: str
    incoterm: str
    lead_time_days: str | None
    packaging_info: str | None
    certifications: list[str]
    effective_until: str | None
    is_expired: bool
    exact_qty_match: bool


@dataclass
class MatchedChunkHit:
    chunk_id: str
    document_id: str
    filename: str
    document_title: str
    section_title: str | None
    page_or_sheet: str | None
    chunk_type: str
    content_markdown: str
    rrf_score: float
    vector_score: float | None
    fts_score: float | None
    effective_until: str | None
    is_expired: bool


@dataclass
class RetrievalResult:
    query_text: str
    intent: QueryIntent
    price_tiers: list[MatchedTierHit] = field(default_factory=list)
    valid_price_tiers: list[MatchedTierHit] = field(default_factory=list)
    expired_price_tiers: list[MatchedTierHit] = field(default_factory=list)
    chunks: list[MatchedChunkHit] = field(default_factory=list)
    rag_citations: list[dict[str, Any]] = field(default_factory=list)
    pricing_warning: str | None = None
    missing_placeholders: list[str] = field(default_factory=list)


def extract_query_intent(query_text: str) -> QueryIntent:
    text = query_text or ""
    raw_skus = SKU_REGEX.findall(text.upper())
    skus: list[str] = []
    for s in raw_skus:
        if s in SKU_STOP_WORDS:
            continue
        if s not in skus:
            skus.append(s)

    qty: int | None = None
    m_qty = QTY_REGEX.search(text) or QTY_PREFIX_REGEX.search(text)
    if m_qty:
        try:
            qty = int(m_qty.group(1).replace(",", ""))
        except ValueError:
            qty = None

    incoterms: list[str] = []
    for term in INCOTERM_REGEX.findall(text):
        u = term.upper()
        if u not in incoterms:
            incoterms.append(u)

    ddp_dest: str | None = None
    m_ddp = DDP_DEST_REGEX.search(text)
    if m_ddp:
        cand = m_ddp.group(1).strip()
        # Trim trailing generic words
        cand = re.sub(r"\b(price|pricing|quote|quotation|freight|shipping|cost|and|or|to|please)\b.*$", "", cand, flags=re.IGNORECASE).strip()
        if cand:
            ddp_dest = cand

    return QueryIntent(
        sku_codes=skus,
        requested_qty=qty,
        requested_incoterms=incoterms,
        ddp_destination=ddp_dest,
    )


def _qty_in_tier(qty: int | None, moq: int, max_qty: int | None) -> bool:
    if qty is None:
        return False
    if qty < moq:
        return False
    if max_qty is not None and qty > max_qty:
        return False
    return True


def _is_doc_expired(effective_until: dt.date | None, today: dt.date) -> bool:
    return effective_until is not None and effective_until < today


def retrieve_knowledge_for_reply(
    db: Session,
    query_text: str,
    *,
    top_k: int = 5,
    today: dt.date | None = None,
) -> RetrievalResult:
    """Two-path retrieval: (1) Exact SQL SKU tiered pricing lookup; (2) pgvector + Postgres FTS RRF hybrid search."""
    ref_today = today or dt.date.today()
    intent = extract_query_intent(query_text)

    # ------------------------------------------------------------------
    # Path 1: Structured SQL SKU Tiered Pricing Lookup (active docs only)
    # ------------------------------------------------------------------
    base_tier_stmt = (
        select(ProductPriceTier)
        .join(KnowledgeDocument, ProductPriceTier.document_id == KnowledgeDocument.id)
        .options(selectinload(ProductPriceTier.document))
        .where(
            KnowledgeDocument.is_active.is_(True),
            KnowledgeDocument.status == KnowledgeDocumentStatus.READY.value,
            ProductPriceTier.is_active.is_(True),
        )
    )

    matched_rows: list[ProductPriceTier] = []
    if intent.sku_codes:
        lowered = [s.lower() for s in intent.sku_codes]
        compact = [s.replace("-", "").lower() for s in intent.sku_codes]
        matched_rows = list(
            db.execute(
                base_tier_stmt.where(
                    or_(
                        func.lower(ProductPriceTier.sku_code).in_(lowered),
                        func.replace(func.lower(ProductPriceTier.sku_code), "-", "").in_(compact),
                    )
                )
            )
            .scalars()
            .all()
        )
    else:
        # Broad keyword lookup against product_name / category when no explicit SKU is present
        tokens = [
            t for t in re.findall(r"[a-zA-Z0-9]{3,}", query_text.lower())
            if t not in {"the", "for", "and", "with", "price", "quote", "pcs", "units", "please", "need", "your"}
        ][:5]
        if tokens:
            conds = [
                or_(
                    ProductPriceTier.product_name.ilike(f"%{tok}%"),
                    ProductPriceTier.sku_code.ilike(f"%{tok}%"),
                    ProductPriceTier.category.ilike(f"%{tok}%"),
                )
                for tok in tokens
            ]
            matched_rows = list(db.execute(base_tier_stmt.where(or_(*conds)).limit(20)).scalars().all())

    tier_hits: list[MatchedTierHit] = []
    for row in matched_rows:
        doc = row.document
        expired = _is_doc_expired(doc.effective_until, ref_today)
        qty_match = _qty_in_tier(intent.requested_qty, row.moq, row.max_qty)
        tier_hits.append(
            MatchedTierHit(
                tier_id=str(row.id),
                document_id=str(doc.id),
                filename=doc.filename,
                document_title=doc.title,
                sku_code=row.sku_code,
                product_name=row.product_name,
                category=row.category,
                moq=row.moq,
                max_qty=row.max_qty,
                unit_price=float(row.unit_price),
                currency=row.currency,
                incoterm=row.incoterm,
                lead_time_days=row.lead_time_days,
                packaging_info=row.packaging_info,
                certifications=list(row.certifications or []),
                effective_until=doc.effective_until.isoformat() if doc.effective_until else None,
                is_expired=expired,
                exact_qty_match=qty_match,
            )
        )

    # Sort: non-expired first, exact qty match first, requested incoterm match first, then lowest moq
    req_terms = set(intent.requested_incoterms)
    tier_hits.sort(
        key=lambda t: (
            1 if t.is_expired else 0,
            0 if t.exact_qty_match else 1,
            0 if (not req_terms or t.incoterm in req_terms) else 1,
            t.sku_code.lower(),
            t.moq,
        )
    )

    valid_tiers = [t for t in tier_hits if not t.is_expired]
    expired_tiers = [t for t in tier_hits if t.is_expired]

    # ------------------------------------------------------------------
    # Path 2: Hybrid Search (pgvector Cosine Distance + PostgreSQL FTS -> RRF)
    # ------------------------------------------------------------------
    query_vec = embed_text(query_text)
    candidate_limit = max(top_k * 3, 15)

    vec_dist_col = KnowledgeChunk.embedding.cosine_distance(query_vec).label("distance")
    vec_rows = db.execute(
        select(KnowledgeChunk, vec_dist_col)
        .join(KnowledgeDocument, KnowledgeChunk.document_id == KnowledgeDocument.id)
        .options(selectinload(KnowledgeChunk.document))
        .where(
            KnowledgeDocument.is_active.is_(True),
            KnowledgeDocument.status == KnowledgeDocumentStatus.READY.value,
            KnowledgeChunk.embedding.is_not(None),
        )
        .order_by(vec_dist_col.asc())
        .limit(candidate_limit)
    ).all()

    ts_query = func.plainto_tsquery("english", query_text)
    ts_vector = func.to_tsvector("english", KnowledgeChunk.content_markdown)
    fts_rank_col = func.ts_rank(ts_vector, ts_query).label("fts_rank")
    fts_rows = db.execute(
        select(KnowledgeChunk, fts_rank_col)
        .join(KnowledgeDocument, KnowledgeChunk.document_id == KnowledgeDocument.id)
        .options(selectinload(KnowledgeChunk.document))
        .where(
            KnowledgeDocument.is_active.is_(True),
            KnowledgeDocument.status == KnowledgeDocumentStatus.READY.value,
            ts_vector.op("@@")(ts_query),
        )
        .order_by(fts_rank_col.desc())
        .limit(candidate_limit)
    ).all()

    k_rrf = 60.0
    fused: dict[str, dict[str, Any]] = {}

    for rank_idx, (chunk, dist) in enumerate(vec_rows, start=1):
        cid = str(chunk.id)
        sim = max(0.0, 1.0 - float(dist)) if dist is not None else 0.0
        entry = fused.setdefault(
            cid,
            {"chunk": chunk, "rrf": 0.0, "vec_sim": sim, "fts_rank": None},
        )
        entry["rrf"] += 1.0 / (k_rrf + rank_idx)
        entry["vec_sim"] = round(sim, 4)

    for rank_idx, (chunk, fts_score) in enumerate(fts_rows, start=1):
        cid = str(chunk.id)
        entry = fused.setdefault(
            cid,
            {"chunk": chunk, "rrf": 0.0, "vec_sim": None, "fts_rank": float(fts_score or 0.0)},
        )
        entry["rrf"] += 1.0 / (k_rrf + rank_idx)
        entry["fts_rank"] = round(float(fts_score or 0.0), 4)

    # Boost chunks that explicitly contain a queried SKU code
    if intent.sku_codes:
        for entry in fused.values():
            md_upper = entry["chunk"].content_markdown.upper()
            if any(sku in md_upper for sku in intent.sku_codes):
                entry["rrf"] += 0.02

    ranked_chunks = sorted(fused.values(), key=lambda e: e["rrf"], reverse=True)[:top_k]
    chunk_hits: list[MatchedChunkHit] = []
    for item in ranked_chunks:
        ch: KnowledgeChunk = item["chunk"]
        doc = ch.document
        chunk_hits.append(
            MatchedChunkHit(
                chunk_id=str(ch.id),
                document_id=str(doc.id),
                filename=doc.filename,
                document_title=doc.title,
                section_title=ch.section_title,
                page_or_sheet=ch.page_or_sheet,
                chunk_type=ch.chunk_type,
                content_markdown=ch.content_markdown,
                rrf_score=round(item["rrf"], 5),
                vector_score=item["vec_sim"],
                fts_score=item["fts_rank"],
                effective_until=doc.effective_until.isoformat() if doc.effective_until else None,
                is_expired=_is_doc_expired(doc.effective_until, ref_today),
            )
        )

    # ------------------------------------------------------------------
    # Build Citations, Missing Placeholders & Pricing Warnings
    # ------------------------------------------------------------------
    warnings: list[str] = []
    placeholders: list[str] = []
    citations: list[dict[str, Any]] = []
    seen_citation_keys: set[tuple[str, str | None, str | None]] = set()

    # Check missing SKUs
    matched_sku_set = {t.sku_code.upper() for t in tier_hits}
    for req_sku in intent.sku_codes:
        if req_sku.upper() not in matched_sku_set:
            placeholders.append(f"[请补充未收录型号 {req_sku} 的规格与报价]")
            warnings.append(f"客户询盘型号 {req_sku} 未在当前生效报价库中找到记录，已插入人工补充占位符。")

    # Check expired pricing
    if expired_tiers and not valid_tiers:
        exp_dates = sorted({t.effective_until for t in expired_tiers if t.effective_until})
        exp_files = sorted({t.filename for t in expired_tiers})
        date_str = exp_dates[-1] if exp_dates else "已过期"
        warnings.append(
            f"命中过期报价表（{', '.join(exp_files)}，有效期至 {date_str}），已严禁直接套用旧价，请核对最新报价！"
        )
        placeholders.append(f"[原报价表已于 {date_str} 过期，请核对最新单价]")
    elif expired_tiers and valid_tiers:
        exp_files = sorted({t.filename for t in expired_tiers})
        warnings.append(
            f"检测到同时存在已过期报价文档（{', '.join(exp_files)}），已自动忽略过期价格，仅引用有效阶梯价。"
        )

    # Check requested Incoterm (e.g. DDP Los Angeles) not available in valid tiers
    available_incoterms = {t.incoterm for t in valid_tiers}
    for req_term in intent.requested_incoterms:
        if valid_tiers and req_term not in available_incoterms:
            sku_label = intent.sku_codes[0] if intent.sku_codes else valid_tiers[0].sku_code
            dest_suffix = f" {intent.ddp_destination}" if req_term == "DDP" and intent.ddp_destination else ""
            ph = f"[请补充 {sku_label} {req_term}{dest_suffix} 运费与含税报价]"
            placeholders.append(ph)
            warnings.append(
                f"客户要求 {req_term}{dest_suffix} 报价，但当前有效报价表仅包含 {', '.join(sorted(available_incoterms))} 条款，未编造运费并已插入占位符。"
            )
        elif not valid_tiers and not expired_tiers and req_term == "DDP":
            sku_label = intent.sku_codes[0] if intent.sku_codes else "目标产品"
            dest_suffix = f" {intent.ddp_destination}" if intent.ddp_destination else ""
            placeholders.append(f"[请补充 {sku_label} DDP{dest_suffix} 运费与报价]")
            warnings.append(f"知识库未收录 DDP{dest_suffix} 运费条款，已插入人工补充占位符。")

    # Check if requested_qty is below minimum MOQ across valid tiers
    if intent.requested_qty is not None and valid_tiers:
        any_covers = any(t.exact_qty_match for t in valid_tiers)
        min_moq = min(t.moq for t in valid_tiers)
        if not any_covers and intent.requested_qty < min_moq:
            sku_label = valid_tiers[0].sku_code
            placeholders.append(f"[客户数量 {intent.requested_qty} 低于标准 MOQ {min_moq}，请确认小批量试单价]")
            warnings.append(f"客户需求数量 ({intent.requested_qty}) 低于最低起订量 MOQ ({min_moq})。")

    # Assemble citations from tiers & top chunks
    for t in (valid_tiers[:4] + expired_tiers[:2]):
        ckey = (t.document_id, t.sku_code, f"{t.incoterm}:{t.moq}")
        if ckey in seen_citation_keys:
            continue
        seen_citation_keys.add(ckey)
        qty_range = f"{t.moq}-{t.max_qty}" if t.max_qty else f"{t.moq}+"
        citations.append(
            {
                "document_id": t.document_id,
                "filename": t.filename,
                "page_or_sheet": t.document_title,
                "sku_code": t.sku_code,
                "excerpt": (
                    f"{t.sku_code} ({t.product_name}) | {t.incoterm} {t.currency} {t.unit_price:.2f} "
                    f"| MOQ {qty_range} pcs | Lead time: {t.lead_time_days or 'N/A'}"
                    + (f" | Certs: {', '.join(t.certifications)}" if t.certifications else "")
                ),
                "is_expired": t.is_expired,
                "effective_until": t.effective_until,
            }
        )

    for ch in chunk_hits[:3]:
        ckey = (ch.document_id, ch.page_or_sheet, ch.section_title)
        if ckey in seen_citation_keys:
            continue
        seen_citation_keys.add(ckey)
        citations.append(
            {
                "document_id": ch.document_id,
                "filename": ch.filename,
                "page_or_sheet": ch.page_or_sheet or ch.section_title or "Document",
                "sku_code": None,
                "excerpt": ch.content_markdown.replace("\n", " ")[:240],
                "is_expired": ch.is_expired,
                "effective_until": ch.effective_until,
            }
        )

    return RetrievalResult(
        query_text=query_text,
        intent=intent,
        price_tiers=tier_hits,
        valid_price_tiers=valid_tiers,
        expired_price_tiers=expired_tiers,
        chunks=chunk_hits,
        rag_citations=citations,
        pricing_warning=" ".join(warnings) if warnings else None,
        missing_placeholders=placeholders,
    )
