"""Docling + lightweight fallback parser for PDF product catalogs and Excel tiered pricing sheets."""

from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import openpyxl
from pypdf import PdfReader

from b2b_core.config import get_settings
from b2b_core.enums import Incoterm, KnowledgeChunkType, ParserEngine

logger = logging.getLogger(__name__)

VALID_INCOTERMS = {i.value for i in Incoterm}
CERT_PATTERNS = ("CE", "UL-61730", "UL 61730", "UL", "RoHS", "TUV", "TÜV", "FCC", "ISO9001", "ISO 9001", "IEC", "CB")


@dataclass
class ParsedChunk:
    section_title: str | None
    page_or_sheet: str
    chunk_type: str
    content_markdown: str
    metadata_json: dict[str, Any] = field(default_factory=dict)


@dataclass
class ParsedPriceTier:
    sku_code: str
    product_name: str
    category: str | None
    moq: int
    max_qty: int | None
    unit_price: Decimal
    currency: str
    incoterm: str
    lead_time_days: str | None = None
    packaging_info: str | None = None
    certifications: list[str] = field(default_factory=list)
    raw_row_json: dict[str, Any] = field(default_factory=dict)
    sheet_name: str | None = None


@dataclass
class ParseOutput:
    parser_engine: str
    chunks: list[ParsedChunk]
    price_tiers: list[ParsedPriceTier]


def _parse_decimal_price(val: Any) -> Decimal | None:
    if val is None:
        return None
    if isinstance(val, (int, float, Decimal)):
        try:
            d = Decimal(str(val))
            return d.quantize(Decimal("0.0001")) if d >= 0 else None
        except InvalidOperation:
            return None
    cleaned = re.sub(r"[^0-9.\-]", "", str(val).replace(",", ""))
    if not cleaned:
        return None
    try:
        d = Decimal(cleaned)
        return d.quantize(Decimal("0.0001")) if d >= 0 else None
    except InvalidOperation:
        return None


def _parse_qty_range(text: str) -> tuple[int, int | None] | None:
    """Parse qty expressions like '100-499', 'MOQ 100-499', '500+', '>=1000', '500' into (moq, max_qty)."""
    s = str(text or "").replace(",", "").strip()
    m_range = re.search(r"(\d+)\s*[-–~to]+\s*(\d+)", s, re.IGNORECASE)
    if m_range:
        lo, hi = int(m_range.group(1)), int(m_range.group(2))
        if lo >= 1 and hi >= lo:
            return lo, hi
    m_plus = re.search(r"(?:>=|≥)?\s*(\d+)\s*(?:\+|and above|or more|pcs|units)?", s, re.IGNORECASE)
    if m_plus:
        lo = int(m_plus.group(1))
        if lo >= 1:
            return lo, None
    return None


def _detect_incoterm(text: str, default: str = "FOB") -> str:
    upper = str(text or "").upper()
    for term in ("DDP", "CIF", "FOB", "EXW"):
        if re.search(rf"\b{term}\b", upper):
            return term
    return default if default in VALID_INCOTERMS else "FOB"


def _extract_certs(text: str) -> list[str]:
    if not text:
        return []
    found: list[str] = []
    for cert in CERT_PATTERNS:
        if re.search(rf"(?<![A-Za-z0-9]){re.escape(cert)}(?![A-Za-z0-9])", text, re.IGNORECASE):
            normalized = cert.upper().replace("ROHS", "RoHS").replace("TÜV", "TUV")
            if normalized not in found:
                found.append(normalized)
    return found


def _read_unmerged_sheet_rows(ws) -> list[list[Any]]:
    """Read an openpyxl worksheet with all merged cells forward-filled from top-left."""
    merged_values: dict[tuple[int, int], Any] = {}
    for merged_range in ws.merged_cells.ranges:
        top_left_val = ws.cell(merged_range.min_row, merged_range.min_col).value
        for r in range(merged_range.min_row, merged_range.max_row + 1):
            for c in range(merged_range.min_col, merged_range.max_col + 1):
                merged_values[(r, c)] = top_left_val

    rows: list[list[Any]] = []
    for r_idx in range(1, ws.max_row + 1):
        row_vals: list[Any] = []
        for c_idx in range(1, ws.max_column + 1):
            if (r_idx, c_idx) in merged_values:
                val = merged_values[(r_idx, c_idx)]
            else:
                val = ws.cell(r_idx, c_idx).value
            row_vals.append(val)
        if any(v is not None and str(v).strip() != "" for v in row_vals):
            rows.append(row_vals)
    return rows


def _rows_to_markdown_table(headers: list[str], body_rows: list[list[Any]]) -> str:
    clean_headers = [str(h or "").replace("|", "/").strip() or f"Col{i+1}" for i, h in enumerate(headers)]
    lines = [
        "| " + " | ".join(clean_headers) + " |",
        "| " + " | ".join(["---"] * len(clean_headers)) + " |",
    ]
    for r in body_rows:
        padded = list(r) + [""] * max(0, len(clean_headers) - len(r))
        cells = [str(v if v is not None else "").replace("|", "/").replace("\n", " ").strip() for v in padded[: len(clean_headers)]]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def extract_excel_chunks_and_tiers(
    file_path: Path,
    *,
    currency_default: str = "USD",
    incoterm_default: str = "FOB",
) -> tuple[list[ParsedChunk], list[ParsedPriceTier]]:
    """Parse multi-sheet Excel workbooks (handling merged cells + single-row multi-tier & multi-row tiers)."""
    wb = openpyxl.load_workbook(file_path, data_only=True)
    chunks: list[ParsedChunk] = []
    tiers: list[ParsedPriceTier] = []

    for sheet_name in wb.sheetnames:
        ws = wb[sheet_name]
        rows = _read_unmerged_sheet_rows(ws)
        if not rows:
            continue

        sheet_incoterm = _detect_incoterm(sheet_name, default=incoterm_default)

        # Find header row within first 10 non-empty rows
        header_idx = 0
        for idx, row in enumerate(rows[:10]):
            joined = " ".join(str(c or "").lower() for c in row)
            if any(k in joined for k in ("sku", "model", "item code", "part no")) and any(
                k in joined for k in ("price", "moq", "qty", "fob", "exw", "usd", "100")
            ):
                header_idx = idx
                break

        headers = [str(c or "").strip() for c in rows[header_idx]]
        data_rows = rows[header_idx + 1 :]
        if not data_rows:
            continue

        # Identify column indices
        col_sku = col_name = col_cat = col_moq = col_max = col_price = None
        col_incoterm = col_lead = col_pack = col_cert = col_curr = None
        tier_cols: list[tuple[int, int, int | None, str, str]] = []  # (col_idx, moq, max_qty, incoterm, raw_header)

        for i, h in enumerate(headers):
            hl = h.lower()
            if col_sku is None and any(k in hl for k in ("sku", "model", "item code", "part no")):
                col_sku = i
            elif col_name is None and any(k in hl for k in ("product", "name", "description", "item")):
                col_name = i
            elif col_cat is None and "category" in hl:
                col_cat = i
            elif col_incoterm is None and "incoterm" in hl:
                col_incoterm = i
            elif col_curr is None and "currency" in hl:
                col_curr = i
            elif col_lead is None and ("lead" in hl or "delivery" in hl):
                col_lead = i
            elif col_pack is None and ("pack" in hl or "carton" in hl or "pallet" in hl or "weight" in hl):
                col_pack = i
            elif col_cert is None and ("cert" in hl or "standard" in hl):
                col_cert = i
            elif col_max is None and ("max_qty" in hl or "max qty" in hl):
                col_max = i
            elif re.search(r"(\d+\s*[-–~]\s*\d+|\d+\+)", hl):
                # Single-row multi-tier column header e.g. "MOQ 100-499 (FOB)" or "500-999 FOB USD" or "1000+ EXW"
                parsed_range = _parse_qty_range(h)
                if parsed_range:
                    moq_v, max_v = parsed_range
                    col_term = _detect_incoterm(h, default=sheet_incoterm)
                    tier_cols.append((i, moq_v, max_v, col_term, h))
            elif col_moq is None and ("moq" in hl or "qty" in hl or "quantity" in hl):
                col_moq = i
            elif col_price is None and ("price" in hl or "usd" in hl or "fob" in hl or "exw" in hl):
                col_price = i

        # Add overview Markdown table chunk for the sheet
        table_md = _rows_to_markdown_table(headers, data_rows[:40])
        chunks.append(
            ParsedChunk(
                section_title=f"Sheet: {sheet_name}",
                page_or_sheet=f"Sheet: {sheet_name}",
                chunk_type=KnowledgeChunkType.TABLE.value,
                content_markdown=f"### {sheet_name}\n\n{table_md}",
                metadata_json={"sheet_name": sheet_name, "row_count": len(data_rows)},
            )
        )

        # Forward-fill SKU & Product Name if a multi-row sheet left cells blank below
        last_sku = ""
        last_name = ""
        last_cat: str | None = None
        sku_grouped_rows: dict[str, list[ParsedPriceTier]] = {}

        for r in data_rows:
            def _cell(idx: int | None) -> Any:
                return r[idx] if idx is not None and idx < len(r) else None

            raw_sku = str(_cell(col_sku) or "").strip()
            raw_name = str(_cell(col_name) or "").strip()
            raw_cat = str(_cell(col_cat) or "").strip() or None

            if raw_sku:
                last_sku = raw_sku
            if raw_name:
                last_name = raw_name
            if raw_cat:
                last_cat = raw_cat

            sku_code = raw_sku or last_sku
            if not sku_code or sku_code.lower() in ("sku", "model", "total", "notes", "note"):
                continue

            product_name = raw_name or last_name or sku_code
            category = raw_cat or last_cat
            currency = str(_cell(col_curr) or currency_default or "USD").strip().upper()[:16]
            row_incoterm = _detect_incoterm(str(_cell(col_incoterm) or ""), default=sheet_incoterm)
            lead_time = str(_cell(col_lead) or "").strip() or None
            packaging = str(_cell(col_pack) or "").strip() or None
            certs = _extract_certs(str(_cell(col_cert) or ""))

            raw_row_dict = {
                headers[idx] or f"col_{idx}": (str(r[idx]) if idx < len(r) and r[idx] is not None else None)
                for idx in range(len(headers))
            }

            if tier_cols:
                # Layout A: Multiple tiered price columns on a single row
                for c_idx, moq_v, max_v, col_term, col_hdr in tier_cols:
                    price = _parse_decimal_price(_cell(c_idx))
                    if price is None:
                        continue
                    tier_incoterm = col_term if _detect_incoterm(col_hdr, default="") else row_incoterm
                    tier = ParsedPriceTier(
                        sku_code=sku_code,
                        product_name=product_name,
                        category=category,
                        moq=moq_v,
                        max_qty=max_v,
                        unit_price=price,
                        currency=currency,
                        incoterm=tier_incoterm,
                        lead_time_days=lead_time,
                        packaging_info=packaging,
                        certifications=certs,
                        raw_row_json={**raw_row_dict, "_tier_column": col_hdr},
                        sheet_name=sheet_name,
                    )
                    tiers.append(tier)
                    sku_grouped_rows.setdefault(sku_code, []).append(tier)
            elif col_price is not None:
                # Layout B: One tier per row
                price = _parse_decimal_price(_cell(col_price))
                if price is None:
                    continue
                moq_v = 1
                max_v: int | None = None
                moq_cell = _cell(col_moq)
                if moq_cell is not None:
                    parsed_r = _parse_qty_range(str(moq_cell))
                    if parsed_r:
                        moq_v, max_v = parsed_r
                max_cell = _cell(col_max)
                if max_cell is not None and str(max_cell).strip():
                    m_digits = re.search(r"\d+", str(max_cell).replace(",", ""))
                    if m_digits:
                        max_v = int(m_digits.group(0))
                if max_v is not None and max_v < moq_v:
                    max_v = None
                tier = ParsedPriceTier(
                    sku_code=sku_code,
                    product_name=product_name,
                    category=category,
                    moq=moq_v,
                    max_qty=max_v,
                    unit_price=price,
                    currency=currency,
                    incoterm=row_incoterm,
                    lead_time_days=lead_time,
                    packaging_info=packaging,
                    certifications=certs,
                    raw_row_json=raw_row_dict,
                    sheet_name=sheet_name,
                )
                tiers.append(tier)
                sku_grouped_rows.setdefault(sku_code, []).append(tier)

        # Create clean per-SKU Markdown chunks for Hybrid RAG search
        for sku_code, sku_tiers in sku_grouped_rows.items():
            first = sku_tiers[0]
            tier_lines = [
                f"### SKU {sku_code} — {first.product_name}",
                f"- Category: {first.category or 'General'}",
                f"- Certifications: {', '.join(first.certifications) if first.certifications else 'See catalog'}",
                f"- Lead Time: {first.lead_time_days or 'Standard'}",
                f"- Packaging: {first.packaging_info or 'Standard export carton'}",
                "",
                "| Incoterm | MOQ Range | Unit Price |",
                "| --- | --- | --- |",
            ]
            for t in sorted(sku_tiers, key=lambda x: (x.incoterm, x.moq)):
                qty_label = f"{t.moq}-{t.max_qty}" if t.max_qty else f"{t.moq}+"
                tier_lines.append(f"| {t.incoterm} | {qty_label} pcs | {t.currency} {t.unit_price:.2f} |")
            chunks.append(
                ParsedChunk(
                    section_title=f"SKU {sku_code} Pricing ({sheet_name})",
                    page_or_sheet=f"Sheet: {sheet_name}",
                    chunk_type=KnowledgeChunkType.SKU_ROW.value,
                    content_markdown="\n".join(tier_lines),
                    metadata_json={
                        "sku_code": sku_code,
                        "sheet_name": sheet_name,
                        "incoterms": sorted({t.incoterm for t in sku_tiers}),
                    },
                )
            )

    wb.close()
    return chunks, tiers


def _split_markdown_sections(markdown_text: str, page_label: str, max_chars: int = 1200) -> list[ParsedChunk]:
    """Split markdown text into clean chunks preserving tables and section headings."""
    chunks: list[ParsedChunk] = []
    blocks = re.split(r"\n(?=#{1,3}\s+)", markdown_text.strip())
    for block in blocks:
        clean = block.strip()
        if not clean:
            continue
        first_line = clean.splitlines()[0].strip()
        section_title = first_line.lstrip("#").strip()[:200] if first_line.startswith("#") else None
        is_table = "| ---" in clean or "|---" in clean
        chunk_type = KnowledgeChunkType.TABLE.value if is_table else KnowledgeChunkType.TEXT.value

        if len(clean) <= max_chars:
            chunks.append(
                ParsedChunk(
                    section_title=section_title,
                    page_or_sheet=page_label,
                    chunk_type=chunk_type,
                    content_markdown=clean,
                    metadata_json={"page_or_sheet": page_label},
                )
            )
        else:
            # Split long sections along paragraph boundaries
            paragraphs = clean.split("\n\n")
            buf: list[str] = []
            buf_len = 0
            for para in paragraphs:
                if buf and buf_len + len(para) > max_chars:
                    chunks.append(
                        ParsedChunk(
                            section_title=section_title,
                            page_or_sheet=page_label,
                            chunk_type=chunk_type,
                            content_markdown="\n\n".join(buf),
                            metadata_json={"page_or_sheet": page_label},
                        )
                    )
                    buf = []
                    buf_len = 0
                buf.append(para)
                buf_len += len(para) + 2
            if buf:
                chunks.append(
                    ParsedChunk(
                        section_title=section_title,
                        page_or_sheet=page_label,
                        chunk_type=chunk_type,
                        content_markdown="\n\n".join(buf),
                        metadata_json={"page_or_sheet": page_label},
                    )
                )
    return chunks


def _extract_pdf_lightweight(file_path: Path) -> list[ParsedChunk]:
    reader = PdfReader(str(file_path))
    chunks: list[ParsedChunk] = []
    for idx, page in enumerate(reader.pages, start=1):
        text = (page.extract_text() or "").strip()
        if not text:
            continue
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        section_title = lines[0][:180] if lines else f"Page {idx}"
        chunks.extend(_split_markdown_sections("\n".join(lines), page_label=f"Page {idx}"))
        if chunks and not chunks[-1].section_title:
            chunks[-1].section_title = section_title
    return chunks


def _try_parse_with_docling(file_path: Path, enable_ocr: bool = False) -> list[ParsedChunk] | None:
    """Attempt to parse PDF/XLSX with Docling DocumentConverter (disabled heavy image generation)."""
    try:
        from docling.datamodel.base_models import InputFormat
        from docling.datamodel.pipeline_options import PdfPipelineOptions
        from docling.document_converter import DocumentConverter, PdfFormatOption
    except ImportError:
        return None

    try:
        pdf_opts = PdfPipelineOptions()
        pdf_opts.do_ocr = enable_ocr
        if hasattr(pdf_opts, "generate_picture_images"):
            pdf_opts.generate_picture_images = False
        converter = DocumentConverter(
            format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=pdf_opts)}
        )
        result = converter.convert(str(file_path))
        md = result.document.export_to_markdown()
        if not md or not md.strip():
            return None
        return _split_markdown_sections(md, page_label="Docling Markdown")
    except Exception as exc:
        logger.warning("Docling parsing failed for %s (%s); will fall back if mode=auto.", file_path.name, exc)
        return None


class DoclingParser:
    """Unified V3.0 document parser supporting `docling`, `lightweight`, and `auto` fallback modes."""

    def __init__(self, mode: str | None = None, enable_ocr: bool | None = None) -> None:
        settings = get_settings()
        env_mode = os.getenv("DOCLING_PARSER_MODE")
        self.mode = (mode or env_mode or settings.docling_parser_mode or "auto").strip().lower()
        self.enable_ocr = enable_ocr if enable_ocr is not None else settings.docling_enable_ocr

    def parse(
        self,
        file_path: Path,
        *,
        currency_default: str = "USD",
        incoterm_default: str = "FOB",
    ) -> ParseOutput:
        ext = file_path.suffix.lower()

        # Excel pricing sheets always run our structured merged-cell tier extractor
        if ext in (".xlsx", ".xlsm"):
            excel_chunks, tiers = extract_excel_chunks_and_tiers(
                file_path,
                currency_default=currency_default,
                incoterm_default=incoterm_default,
            )
            if self.mode in ("docling", "auto"):
                docling_chunks = _try_parse_with_docling(file_path, enable_ocr=self.enable_ocr)
                if docling_chunks:
                    # Keep structured SKU_ROW chunks alongside Docling markdown tables
                    sku_chunks = [c for c in excel_chunks if c.chunk_type == KnowledgeChunkType.SKU_ROW.value]
                    return ParseOutput(
                        parser_engine=ParserEngine.DOCLING.value,
                        chunks=sku_chunks + docling_chunks,
                        price_tiers=tiers,
                    )
                if self.mode == "docling":
                    raise RuntimeError("DOCLING_PARSER_MODE=docling requested but Docling is unavailable.")
            return ParseOutput(
                parser_engine=ParserEngine.LIGHTWEIGHT.value,
                chunks=excel_chunks,
                price_tiers=tiers,
            )

        if ext == ".pdf":
            if self.mode in ("docling", "auto"):
                docling_chunks = _try_parse_with_docling(file_path, enable_ocr=self.enable_ocr)
                if docling_chunks:
                    return ParseOutput(
                        parser_engine=ParserEngine.DOCLING.value,
                        chunks=docling_chunks,
                        price_tiers=[],
                    )
                if self.mode == "docling":
                    raise RuntimeError("DOCLING_PARSER_MODE=docling requested but Docling is unavailable.")
            pdf_chunks = _extract_pdf_lightweight(file_path)
            return ParseOutput(
                parser_engine=ParserEngine.LIGHTWEIGHT.value,
                chunks=pdf_chunks,
                price_tiers=[],
            )

        # Fallback plain text / markdown
        raw_text = file_path.read_text(encoding="utf-8", errors="ignore")
        return ParseOutput(
            parser_engine=ParserEngine.LIGHTWEIGHT.value,
            chunks=_split_markdown_sections(raw_text, page_label=file_path.name),
            price_tiers=[],
        )
