"""Financial-grade Decimal pricing calculator & conditional V3.0 SKU expiry checker."""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any

from sqlalchemy import func, inspect, select
from sqlalchemy.orm import Session

TWO_DP = Decimal("0.01")
FOUR_DP = Decimal("0.0001")
ZERO = Decimal("0.00")


def to_decimal(val: Decimal | int | float | str | None, default: Decimal = ZERO) -> Decimal:
    if val is None or val == "":
        return default
    if isinstance(val, Decimal):
        return val
    try:
        # Always convert via str() to avoid binary float drift
        return Decimal(str(val).strip())
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"Invalid numeric amount: {val!r}") from exc


@dataclass
class LineItemInput:
    sku_code: str
    product_name: str
    qty: int
    unit_price: Decimal | str | int | float
    lead_time_days: str | None = None


@dataclass
class ComputedLineItem:
    sku_code: str
    product_name: str
    qty: int
    unit_price: Decimal
    line_total: Decimal
    lead_time_days: str | None = None

    def to_json(self) -> dict[str, Any]:
        return {
            "sku_code": self.sku_code,
            "product_name": self.product_name,
            "qty": self.qty,
            "unit_price": f"{self.unit_price:.4f}",
            "line_total": f"{self.line_total:.2f}",
            "lead_time_days": self.lead_time_days,
        }


@dataclass
class ComputedTotals:
    line_items: list[ComputedLineItem]
    subtotal_amount: Decimal
    shipping_fee: Decimal
    discount_amount: Decimal
    total_amount: Decimal


def calculate_document_totals(
    items: list[LineItemInput],
    *,
    shipping_fee: Decimal | str | int | float = ZERO,
    discount_amount: Decimal | str | int | float = ZERO,
) -> ComputedTotals:
    """Authoritative backend Decimal recalculation — NEVER trusts frontend totals or floats."""
    if not items:
        raise ValueError("At least one SKU line item is required")

    computed_items: list[ComputedLineItem] = []
    subtotal = ZERO

    for raw in items:
        sku = (raw.sku_code or "").strip()
        name = (raw.product_name or "").strip()
        if not sku or not name:
            raise ValueError("Each line item must include non-empty sku_code and product_name")
        qty = int(raw.qty)
        if qty < 1:
            raise ValueError(f"Quantity for SKU {sku} must be >= 1")
        unit_price = to_decimal(raw.unit_price).quantize(FOUR_DP, rounding=ROUND_HALF_UP)
        if unit_price < ZERO:
            raise ValueError(f"Unit price for SKU {sku} cannot be negative")
        line_total = (Decimal(qty) * unit_price).quantize(TWO_DP, rounding=ROUND_HALF_UP)
        subtotal += line_total
        computed_items.append(
            ComputedLineItem(
                sku_code=sku,
                product_name=name,
                qty=qty,
                unit_price=unit_price,
                line_total=line_total,
                lead_time_days=(raw.lead_time_days or "").strip() or None,
            )
        )

    ship = to_decimal(shipping_fee).quantize(TWO_DP, rounding=ROUND_HALF_UP)
    disc = to_decimal(discount_amount).quantize(TWO_DP, rounding=ROUND_HALF_UP)
    if ship < ZERO:
        raise ValueError("shipping_fee cannot be negative")
    if disc < ZERO:
        raise ValueError("discount_amount cannot be negative")

    subtotal = subtotal.quantize(TWO_DP, rounding=ROUND_HALF_UP)
    gross = subtotal + ship
    if disc > gross:
        raise ValueError("discount_amount cannot exceed subtotal_amount + shipping_fee")
    total = (gross - disc).quantize(TWO_DP, rounding=ROUND_HALF_UP)

    return ComputedTotals(
        line_items=computed_items,
        subtotal_amount=subtotal,
        shipping_fee=ship,
        discount_amount=disc,
        total_amount=total,
    )


def check_sku_pricing_warnings(
    db: Session,
    items: list[ComputedLineItem],
    incoterm: str,
) -> list[str]:
    """Conditionally check V3.0 product_price_tiers for expired price lists (safe if V3.0 absent)."""
    warnings: list[str] = []
    try:
        bind = db.get_bind()
        if bind is None or not inspect(bind).has_table("product_price_tiers"):
            return warnings
        from b2b_core.models import KnowledgeDocument, ProductPriceTier

        today = dt.date.today()
        for item in items:
            tiers = (
                db.execute(
                    select(ProductPriceTier, KnowledgeDocument)
                    .join(KnowledgeDocument, KnowledgeDocument.id == ProductPriceTier.document_id)
                    .where(
                        func.lower(ProductPriceTier.sku_code) == item.sku_code.lower(),
                        ProductPriceTier.is_active.is_(True),
                        KnowledgeDocument.is_active.is_(True),
                    )
                )
                .all()
            )
            if not tiers:
                continue
            valid_tiers = [
                (t, d)
                for t, d in tiers
                if d.effective_until is None or d.effective_until >= today
            ]
            expired_tiers = [
                (t, d)
                for t, d in tiers
                if d.effective_until is not None and d.effective_until < today
            ]
            if not valid_tiers and expired_tiers:
                latest_doc = expired_tiers[0][1]
                warnings.append(
                    f"SKU {item.sku_code} 仅匹配到已过期报价表（{latest_doc.filename}，有效期至 {latest_doc.effective_until}），请人工核对最新单价后再发给客户。"
                )
            elif valid_tiers:
                matching_incoterm = [t for t, _ in valid_tiers if t.incoterm.upper() == incoterm.upper()]
                if not matching_incoterm:
                    avail = sorted({t.incoterm for t, _ in valid_tiers})
                    warnings.append(
                        f"SKU {item.sku_code} 库内有效条款为 {', '.join(avail)}，当前单据选择 {incoterm}，请确认运费/关税已核实。"
                    )
    except Exception:
        return warnings
    return warnings
