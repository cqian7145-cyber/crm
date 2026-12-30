"""Cal.com pre-filled booking URL builder, MOQ threshold parser, and HMAC-SHA256 webhook signature helpers."""

from __future__ import annotations

import hashlib
import hmac
import os
import re
import uuid
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from b2b_core.config import get_settings


def resolve_calcom_base_url(configured_url: str | None = None) -> str | None:
    """Resolve Cal.com booking URL from ICPConfig or CALCOM_BOOKING_URL env fallback."""
    url = (configured_url or os.getenv("CALCOM_BOOKING_URL") or get_settings().calcom_booking_url or "").strip()
    return url or None


def build_calcom_booking_url(
    base_url: str | None,
    *,
    lead_id: uuid.UUID | str,
    name: str | None = None,
    email: str | None = None,
    notes: str | None = None,
) -> str | None:
    """Generate a Cal.com pre-filled booking URL with metadata[lead_id], name, email, and notes."""
    resolved = resolve_calcom_base_url(base_url)
    if not resolved:
        return None

    parsed = urlparse(resolved)
    params = list(parse_qsl(parsed.query, keep_blank_values=True))
    existing_keys = {k for k, _ in params}

    additions: list[tuple[str, str]] = []
    if name and name.strip() and "name" not in existing_keys:
        additions.append(("name", name.strip()[:120]))
    if email and email.strip() and "email" not in existing_keys:
        additions.append(("email", email.strip()[:255]))
    additions.append(("metadata[lead_id]", str(lead_id)))
    if notes and notes.strip():
        additions.append(("notes", notes.strip()[:500]))

    merged_query = urlencode(params + additions)
    return urlunparse(parsed._replace(query=merged_query))


def parse_purchase_volume_units(raw_volume: str | int | float | None) -> int | None:
    """Parse human-entered purchase volume strings (e.g. '500 units', '1,200 pcs', '2k/mo', '200-500') into an integer."""
    if raw_volume is None:
        return None
    if isinstance(raw_volume, (int, float)):
        return max(0, int(raw_volume))

    text = str(raw_volume).strip().lower()
    if not text:
        return None

    # Match numbers with optional 'k' suffix (e.g. '1.5k', '500', '1,200')
    matches = re.findall(r"(\d[\d,]*(?:\.\d+)?)\s*(k)?", text)
    if not matches:
        return None

    values: list[int] = []
    for num_str, k_suffix in matches:
        try:
            val = float(num_str.replace(",", ""))
            if k_suffix == "k":
                val *= 1000
            values.append(int(val))
        except ValueError:
            continue

    return max(values) if values else None


def compute_calcom_signature(raw_body: bytes, secret: str) -> str:
    """Compute Cal.com HMAC-SHA256 hex digest matching `x-cal-signature-256`."""
    return hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()


def verify_calcom_signature(raw_body: bytes, signature_header: str | None, secret: str) -> bool:
    """Verify Cal.com `x-cal-signature-256` header (supports raw hex or `sha256=<hex>`)."""
    if not signature_header or not secret:
        return False
    provided = signature_header.strip()
    if provided.lower().startswith("sha256="):
        provided = provided.split("=", 1)[1].strip()
    expected = compute_calcom_signature(raw_body, secret)
    return hmac.compare_digest(provided.lower(), expected.lower())
