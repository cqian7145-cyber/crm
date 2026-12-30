"""Gosom Google Maps Scraper CSV importer with domain/phone deduplication and timezone resolution."""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass
from urllib.parse import urlparse

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from b2b_core.enums import LeadStatus
from b2b_core.models import Lead
from api.geo import resolve_timezone
from wa_channel.phone import normalize_phone_e164


@dataclass
class ImportSummary:
    total_rows: int
    imported: int
    skipped_duplicates: int
    lead_ids: list[str]


def normalize_website_domain(url: str | None) -> str | None:
    if not url:
        return None
    cleaned = url.strip().lower()
    if not cleaned:
        return None
    if not cleaned.startswith(("http://", "https://")):
        cleaned = "https://" + cleaned
    host = urlparse(cleaned).netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    return host or None


def normalize_phone(phone: str | None) -> str | None:
    if not phone:
        return None
    digits = re.sub(r"\D+", "", phone)
    return digits if len(digits) >= 7 else None


def _parse_float(raw: str | None) -> float | None:
    if raw is None or not str(raw).strip():
        return None
    try:
        return float(str(raw).strip())
    except ValueError:
        return None


def _parse_int(raw: str | None) -> int | None:
    if raw is None or not str(raw).strip():
        return None
    try:
        return int(float(str(raw).strip()))
    except ValueError:
        return None


def _extract_country_city(address: str | None) -> tuple[str | None, str | None]:
    if not address:
        return None, None
    parts = [p.strip() for p in address.split(",") if p.strip()]
    if len(parts) >= 3:
        country = parts[-1]
        city = re.sub(r"\b\d{4,6}\b", "", parts[-2]).strip() or parts[-2]
        return country, city
    if len(parts) == 2:
        return parts[-1], parts[0]
    return None, None


def import_gosom_csv_text(db: Session, csv_text: str) -> ImportSummary:
    """Parse Gosom CSV, deduplicate by google_place_id / website domain / phone, and resolve timezone."""
    reader = csv.DictReader(io.StringIO(csv_text.lstrip("\ufeff")))

    existing_leads = db.execute(select(Lead)).scalars().all()
    seen_place_ids: set[str] = {l.google_place_id for l in existing_leads if l.google_place_id}
    seen_domains: set[str] = {
        d for l in existing_leads if (d := normalize_website_domain(l.website_url)) is not None
    }
    seen_phones: set[str] = {
        p for l in existing_leads if (p := normalize_phone(l.phone)) is not None
    }

    total_rows = 0
    imported = 0
    skipped = 0
    created_ids: list[str] = []

    for row in reader:
        company = (row.get("title") or row.get("company_name") or row.get("name") or "").strip()
        if not company:
            continue
        total_rows += 1

        place_id = (row.get("cid") or row.get("place_id") or row.get("google_place_id") or "").strip() or None
        website = (row.get("website") or row.get("website_url") or "").strip() or None
        if website and not website.startswith(("http://", "https://")):
            website = "https://" + website
        phone = (row.get("phone") or "").strip() or None

        norm_domain = normalize_website_domain(website)
        norm_phone = normalize_phone(phone)

        if (
            (place_id and place_id in seen_place_ids)
            or (norm_domain and norm_domain in seen_domains)
            or (norm_phone and norm_phone in seen_phones)
        ):
            skipped += 1
            continue

        address = (row.get("address") or row.get("complete_address") or "").strip() or None
        country, city = _extract_country_city(address)
        if row.get("country"):
            country = row["country"].strip()
        if row.get("city"):
            city = row["city"].strip()

        lat = _parse_float(row.get("latitude") or row.get("lat"))
        lng = _parse_float(row.get("longitude") or row.get("long") or row.get("lng"))
        tz_name = resolve_timezone(latitude=lat, longitude=lng, country=country, address=address)

        raw_emails = (row.get("emails") or "").strip()
        first_email = None
        if raw_emails:
            for candidate in re.split(r"[,;\s]+", raw_emails):
                if "@" in candidate:
                    first_email = candidate.strip().lower()
                    break

        phone_e164 = normalize_phone_e164(phone, country=country, timezone=tz_name, address=address)

        lead = Lead(
            company_name=company,
            category=(row.get("category") or "").strip() or None,
            country=country,
            city=city,
            address=address,
            latitude=lat,
            longitude=lng,
            timezone=tz_name,
            phone=phone,
            phone_e164=phone_e164,
            website_url=website,
            google_maps_url=(row.get("link") or row.get("google_maps_url") or "").strip() or None,
            google_place_id=place_id,
            rating=_parse_float(row.get("review_rating") or row.get("rating")),
            review_count=_parse_int(row.get("review_count")),
            source="gosom_gmaps",
            status=LeadStatus.SCRAPED.value,
            primary_email=first_email,
        )
        db.add(lead)
        db.flush()

        if place_id:
            seen_place_ids.add(place_id)
        if norm_domain:
            seen_domains.add(norm_domain)
        if norm_phone:
            seen_phones.add(norm_phone)

        imported += 1
        created_ids.append(str(lead.id))

    db.commit()
    return ImportSummary(
        total_rows=total_rows,
        imported=imported,
        skipped_duplicates=skipped,
        lead_ids=created_ids,
    )
