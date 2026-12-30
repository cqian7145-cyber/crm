"""E.164 international phone normalization using phonenumbers and wa.me deep-link helpers."""

from __future__ import annotations

import logging
import re
from urllib.parse import quote

import phonenumbers

logger = logging.getLogger(__name__)

COUNTRY_TO_REGION: dict[str, str] = {
    "usa": "US",
    "united states": "US",
    "us": "US",
    "canada": "CA",
    "uk": "GB",
    "united kingdom": "GB",
    "germany": "DE",
    "deutschland": "DE",
    "france": "FR",
    "spain": "ES",
    "italy": "IT",
    "netherlands": "NL",
    "australia": "AU",
    "new zealand": "NZ",
    "japan": "JP",
    "singapore": "SG",
    "uae": "AE",
    "mexico": "MX",
    "brazil": "BR",
    "china": "CN",
}

TIMEZONE_PREFIX_TO_REGION: dict[str, str] = {
    "America/New_York": "US",
    "America/Chicago": "US",
    "America/Denver": "US",
    "America/Los_Angeles": "US",
    "America/Toronto": "CA",
    "Europe/London": "GB",
    "Europe/Berlin": "DE",
    "Europe/Paris": "FR",
    "Europe/Madrid": "ES",
    "Europe/Rome": "IT",
    "Europe/Amsterdam": "NL",
    "Australia/": "AU",
    "Pacific/Auckland": "NZ",
    "Asia/Tokyo": "JP",
    "Asia/Singapore": "SG",
    "Asia/Dubai": "AE",
}


def infer_region_code(
    country: str | None = None,
    timezone: str | None = None,
    address: str | None = None,
) -> str | None:
    haystack = f"{country or ''} {address or ''}".lower()
    for key, code in COUNTRY_TO_REGION.items():
        if key in haystack:
            return code
    tz = (timezone or "").strip()
    for prefix, code in TIMEZONE_PREFIX_TO_REGION.items():
        if tz.startswith(prefix):
            return code
    return "US"


def normalize_phone_e164(
    raw_phone: str | None,
    country: str | None = None,
    timezone: str | None = None,
    address: str | None = None,
) -> str | None:
    """Convert raw local/international phone string into strict E.164 (e.g. +13105550199)."""
    if not raw_phone or not raw_phone.strip():
        return None

    cleaned = raw_phone.strip()
    region = None if cleaned.startswith("+") else infer_region_code(country, timezone, address)

    try:
        parsed = phonenumbers.parse(cleaned, region)
        # Accept possible international/test numbers (e.g. 555 fictional numbers in samples) as long as structure is valid
        if not phonenumbers.is_possible_number(parsed):
            logger.warning("Phone '%s' is not a possible phone number (region=%s)", raw_phone, region)
            return None
        formatted = phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164)
        digits_only = re.sub(r"\D+", "", formatted)
        if len(digits_only) < 8 or len(digits_only) > 15:
            return None
        return formatted
    except phonenumbers.NumberParseException as exc:
        logger.warning("Failed to parse phone '%s' (region=%s): %s", raw_phone, region, exc)
        return None


def e164_to_remote_jid(phone_e164: str) -> str:
    digits = re.sub(r"\D+", "", phone_e164)
    return f"{digits}@s.whatsapp.net"


def remote_jid_to_e164(remote_jid: str) -> str | None:
    if not remote_jid or "@g.us" in remote_jid:
        return None
    local = remote_jid.split("@", 1)[0]
    digits = re.sub(r"\D+", "", local)
    if len(digits) < 8 or len(digits) > 15:
        return None
    return f"+{digits}"


def build_wa_me_link(phone_e164: str, text: str = "") -> str:
    """Generate fallback manual https://wa.me/{digits}?text={encoded} link."""
    digits = re.sub(r"\D+", "", phone_e164)
    if text.strip():
        return f"https://wa.me/{digits}?text={quote(text.strip())}"
    return f"https://wa.me/{digits}"
