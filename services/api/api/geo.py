"""Offline timezone lookup using timezonefinder with country/city fallback."""

from __future__ import annotations

from functools import lru_cache
from timezonefinder import TimezoneFinder

COUNTRY_TIMEZONE_FALLBACK: dict[str, str] = {
    "usa": "America/New_York",
    "united states": "America/New_York",
    "us": "America/New_York",
    "canada": "America/Toronto",
    "uk": "Europe/London",
    "united kingdom": "Europe/London",
    "germany": "Europe/Berlin",
    "deutschland": "Europe/Berlin",
    "france": "Europe/Paris",
    "spain": "Europe/Madrid",
    "italy": "Europe/Rome",
    "netherlands": "Europe/Amsterdam",
    "australia": "Australia/Sydney",
    "new zealand": "Pacific/Auckland",
    "japan": "Asia/Tokyo",
    "singapore": "Asia/Singapore",
    "uae": "Asia/Dubai",
}


@lru_cache(maxsize=1)
def _get_tf() -> TimezoneFinder:
    return TimezoneFinder()


def resolve_timezone(
    latitude: float | None = None,
    longitude: float | None = None,
    country: str | None = None,
    address: str | None = None,
) -> str:
    """Resolve IANA timezone offline from lat/lng, falling back to country/address heuristics."""
    if latitude is not None and longitude is not None:
        try:
            tz = _get_tf().timezone_at(lat=float(latitude), lng=float(longitude))
            if tz:
                return tz
        except Exception:  # noqa: BLE001
            pass

    haystack = f"{country or ''} {address or ''}".lower()
    if "melbourne" in haystack:
        return "Australia/Melbourne"
    if "austin" in haystack or "texas" in haystack or ", tx" in haystack:
        return "America/Chicago"
    if "california" in haystack or ", ca" in haystack:
        return "America/Los_Angeles"
    if "muenchen" in haystack or "munich" in haystack:
        return "Europe/Berlin"

    for key, tz_name in COUNTRY_TIMEZONE_FALLBACK.items():
        if key in haystack:
            return tz_name

    return "UTC"
