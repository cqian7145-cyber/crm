"""B2B Commercial Sample Agreement / Proforma Invoice (PI) HTML Renderer & Document Numbering."""

from __future__ import annotations

import datetime as dt
import html
import uuid
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from b2b_core.enums import ESignDocType
from b2b_core.models import ESignDocument, ICPConfig
from api.esign.calculator import ComputedTotals


def generate_document_number(db: Session, doc_type: str) -> str:
    """Generate unique SA-YYYYMM-XXXX or PI-YYYYMM-XXXX document numbers."""
    prefix = "PI" if doc_type == ESignDocType.FORMAL_PI.value else "SA"
    ym = dt.datetime.now(dt.timezone.utc).strftime("%Y%m")
    pattern = f"{prefix}-{ym}-%"
    existing_count = int(
        db.execute(
            select(func.count(ESignDocument.id)).where(ESignDocument.document_number.like(pattern))
        ).scalar_one()
        or 0
    )
    for seq in range(existing_count + 1, existing_count + 50):
        candidate = f"{prefix}-{ym}-{seq:04d}"
        taken = db.execute(
            select(ESignDocument.id).where(ESignDocument.document_number == candidate)
        ).scalar_one_or_none()
        if taken is None:
            return candidate
    return f"{prefix}-{ym}-{uuid.uuid4().hex[:6].upper()}"


def _esc(val: str | None, fallback: str = "") -> str:
    return html.escape((val or fallback).strip())


def render_commercial_document_html(
    *,
    document_number: str,
    doc_type: str,
    icp_config: ICPConfig,
    buyer_company: str,
    buyer_name: str,
    buyer_email: str,
    currency: str,
    incoterm: str,
    payment_terms: str,
    totals: ComputedTotals,
    valid_until: dt.date,
    notes: str | None = None,
) -> str:
    """Render clean, printable English B2B PI / Sample Agreement HTML with DocuSeal signature tags."""
    is_pi = doc_type == ESignDocType.FORMAL_PI.value
    doc_title = "PROFORMA INVOICE (PI)" if is_pi else "SAMPLE EVALUATION & SUPPLY AGREEMENT"
    doc_subtitle = (
        "Commercial Bulk Order Confirmation" if is_pi else "Pre-Production Evaluation Sample Terms"
    )
    issue_date = dt.date.today().isoformat()

    seller_name = _esc(icp_config.seller_company_name, "Cross-Border B2B Export Supply Co., Ltd.")
    seller_addr = _esc(icp_config.seller_address, "Shenzhen, Guangdong, China")
    seller_bank = _esc(
        icp_config.seller_bank_details,
        "Bank / Payment details to be confirmed upon countersignature.",
    ).replace("\n", "<br/>")

    rows_html_parts: list[str] = []
    for idx, item in enumerate(totals.line_items, start=1):
        rows_html_parts.append(
            f"""
            <tr>
              <td style="padding:10px 8px;border-bottom:1px solid #e4e4e7;color:#52525b;">{idx}</td>
              <td style="padding:10px 8px;border-bottom:1px solid #e4e4e7;font-family:monospace;font-weight:600;">{_esc(item.sku_code)}</td>
              <td style="padding:10px 8px;border-bottom:1px solid #e4e4e7;">{_esc(item.product_name)}</td>
              <td style="padding:10px 8px;border-bottom:1px solid #e4e4e7;text-align:right;">{item.qty:,}</td>
              <td style="padding:10px 8px;border-bottom:1px solid #e4e4e7;text-align:right;font-family:monospace;">{_esc(currency)} {item.unit_price:,.2f}</td>
              <td style="padding:10px 8px;border-bottom:1px solid #e4e4e7;text-align:right;font-family:monospace;font-weight:600;">{_esc(currency)} {item.line_total:,.2f}</td>
              <td style="padding:10px 8px;border-bottom:1px solid #e4e4e7;color:#52525b;">{_esc(item.lead_time_days, 'TBD')}</td>
            </tr>
            """
        )
    rows_html = "\n".join(rows_html_parts)

    discount_row = ""
    if totals.discount_amount > Decimal("0.00"):
        discount_row = f"""
        <tr>
          <td style="padding:4px 0;color:#52525b;">Discount:</td>
          <td style="padding:4px 0;text-align:right;font-family:monospace;color:#059669;">-{_esc(currency)} {totals.discount_amount:,.2f}</td>
        </tr>
        """

    notes_block = ""
    if notes and notes.strip():
        notes_block = f"""
        <div style="margin-top:16px;padding:12px;border:1px solid #e4e4e7;border-radius:6px;background:#fafafa;">
          <div style="font-size:11px;font-weight:700;text-transform:uppercase;color:#52525b;margin-bottom:4px;">Special Notes &amp; Compliance Terms</div>
          <div style="font-size:12px;color:#27272a;line-height:1.5;">{_esc(notes).replace(chr(10), '<br/>')}</div>
        </div>
        """

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>{_esc(doc_title)} - {_esc(document_number)}</title>
</head>
<body style="font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;color:#18181b;margin:0;padding:32px;background:#ffffff;font-size:13px;line-height:1.5;">
  <div style="max-width:800px;margin:0 auto;">
    <div style="display:flex;justify-content:space-between;align-items:flex-start;border-bottom:2px solid #18181b;padding-bottom:16px;margin-bottom:20px;">
      <div>
        <div style="font-size:20px;font-weight:700;letter-spacing:-0.02em;">{seller_name}</div>
        <div style="font-size:12px;color:#52525b;margin-top:4px;max-width:420px;">{seller_addr}</div>
      </div>
      <div style="text-align:right;">
        <div style="font-size:18px;font-weight:700;color:#09090b;">{_esc(doc_title)}</div>
        <div style="font-size:11px;color:#52525b;">{_esc(doc_subtitle)}</div>
        <div style="margin-top:8px;font-family:monospace;font-size:12px;">
          <div><strong>No.:</strong> {_esc(document_number)}</div>
          <div><strong>Date:</strong> {issue_date}</div>
          <div><strong>Valid Until:</strong> {valid_until.isoformat()}</div>
        </div>
      </div>
    </div>

    <div style="display:flex;justify-content:space-between;gap:24px;margin-bottom:20px;">
      <div style="flex:1;padding:12px;border:1px solid #e4e4e7;border-radius:6px;">
        <div style="font-size:11px;font-weight:700;text-transform:uppercase;color:#71717a;margin-bottom:6px;">Buyer / Consignee</div>
        <div style="font-weight:600;font-size:14px;">{_esc(buyer_company)}</div>
        <div style="color:#3f3f46;margin-top:2px;">Attn: {_esc(buyer_name)}</div>
        <div style="color:#52525b;font-family:monospace;font-size:12px;">{_esc(buyer_email)}</div>
      </div>
      <div style="flex:1;padding:12px;border:1px solid #e4e4e7;border-radius:6px;">
        <div style="font-size:11px;font-weight:700;text-transform:uppercase;color:#71717a;margin-bottom:6px;">Trade &amp; Payment Terms</div>
        <div><strong>Incoterm:</strong> {_esc(incoterm)} ({_esc(currency)})</div>
        <div style="margin-top:4px;"><strong>Payment Terms:</strong> {_esc(payment_terms)}</div>
      </div>
    </div>

    <table style="width:100%;border-collapse:collapse;margin-bottom:16px;font-size:12px;">
      <thead>
        <tr style="background:#f4f4f5;text-align:left;font-size:11px;color:#52525b;">
          <th style="padding:10px 8px;border-bottom:1px solid #d4d4d8;">#</th>
          <th style="padding:10px 8px;border-bottom:1px solid #d4d4d8;">SKU</th>
          <th style="padding:10px 8px;border-bottom:1px solid #d4d4d8;">Description</th>
          <th style="padding:10px 8px;border-bottom:1px solid #d4d4d8;text-align:right;">Qty</th>
          <th style="padding:10px 8px;border-bottom:1px solid #d4d4d8;text-align:right;">Unit Price</th>
          <th style="padding:10px 8px;border-bottom:1px solid #d4d4d8;text-align:right;">Amount</th>
          <th style="padding:10px 8px;border-bottom:1px solid #d4d4d8;">Lead Time</th>
        </tr>
      </thead>
      <tbody>
        {rows_html}
      </tbody>
    </table>

    <div style="display:flex;justify-content:flex-end;margin-top:12px;">
      <table style="width:300px;border-collapse:collapse;font-size:12px;">
        <tr>
          <td style="padding:4px 0;color:#52525b;">Subtotal:</td>
          <td style="padding:4px 0;text-align:right;font-family:monospace;">{_esc(currency)} {totals.subtotal_amount:,.2f}</td>
        </tr>
        <tr>
          <td style="padding:4px 0;color:#52525b;">Shipping / Freight ({_esc(incoterm)}):</td>
          <td style="padding:4px 0;text-align:right;font-family:monospace;">{_esc(currency)} {totals.shipping_fee:,.2f}</td>
        </tr>
        {discount_row}
        <tr style="border-top:2px solid #18181b;">
          <td style="padding:8px 0;font-weight:700;font-size:14px;">TOTAL AMOUNT:</td>
          <td style="padding:8px 0;text-align:right;font-family:monospace;font-weight:700;font-size:14px;">{_esc(currency)} {totals.total_amount:,.2f}</td>
        </tr>
      </table>
    </div>

    <div style="margin-top:18px;padding:12px;border:1px solid #e4e4e7;border-radius:6px;background:#fafafa;">
      <div style="font-size:11px;font-weight:700;text-transform:uppercase;color:#52525b;margin-bottom:4px;">Remittance &amp; Payment Instructions</div>
      <div style="font-size:12px;color:#27272a;line-height:1.5;">{seller_bank}</div>
    </div>

    {notes_block}

    <div style="margin-top:28px;padding-top:18px;border-top:1px solid #e4e4e7;display:flex;justify-content:space-between;gap:32px;">
      <div style="flex:1;">
        <div style="font-size:11px;font-weight:700;text-transform:uppercase;color:#52525b;margin-bottom:8px;">Confirmed &amp; Accepted By Buyer</div>
        <div style="font-size:12px;margin-bottom:8px;">{_esc(buyer_company)} — {_esc(buyer_name)}</div>
        <div style="min-height:48px;border-bottom:1px dashed #a1a1aa;margin-bottom:8px;padding-top:6px;">
          <signature-field name="Buyer Signature" role="Buyer" required="true" style="width:220px;height:44px;display:inline-block;"></signature-field>
        </div>
        <div style="font-size:11px;color:#52525b;">
          Date: <date-field name="Date Signed" role="Buyer" required="true" style="width:120px;height:20px;display:inline-block;"></date-field>
        </div>
      </div>
      <div style="flex:1;">
        <div style="font-size:11px;font-weight:700;text-transform:uppercase;color:#52525b;margin-bottom:8px;">Issued By Seller</div>
        <div style="font-size:12px;font-weight:600;">{seller_name}</div>
        <div style="font-size:11px;color:#71717a;margin-top:10px;">Authorized Electronic Issuance · Ref {_esc(document_number)}</div>
      </div>
    </div>
  </div>
</body>
</html>
"""
