"""Unified 6-source B2B Discovery Engine:
1. google_maps (Serper Places / Google Places / Gosom / Demo)
2. company_website (deep subpage scanning /about /contact /products /team)
3. yellow_pages (WebDirectoryDiscoveryProvider via Search API + Crawl4AI + LLM)
4. industry_association (WebDirectoryDiscoveryProvider via Search API + Crawl4AI + LLM)
5. trade_show (WebDirectoryDiscoveryProvider via Search API + Crawl4AI + LLM)
6. buyer_intent (linked directly to intent_signals / intent_radar)
"""

from __future__ import annotations

import abc
import asyncio
import csv
import hashlib
import io
import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
import uuid
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

import httpx
from openai import OpenAI
from sqlalchemy import select
from sqlalchemy.orm import Session

from b2b_core.config import get_settings
from b2b_core.enums import (
    DiscoveryProviderType,
    DiscoverySourceChannel,
    IntentSignalStatus,
    LeadSource,
    LeadStatus,
)
from b2b_core.models import AcquisitionTask, IntentSignal, Lead
from b2b_core.system_settings import (
    resolve_discovery_config,
    resolve_llm_config,
    resolve_web_search_api_key,
)
from enricher.crawler import crawl_website
from intent_radar.service import RawSignalInput, ingest_intent_signals
from api.geo import resolve_timezone
from api.gosom_importer import normalize_phone, normalize_website_domain
from wa_channel.phone import normalize_phone_e164

logger = logging.getLogger(__name__)

WEB_DIRECTORY_CHANNELS = {
    DiscoverySourceChannel.YELLOW_PAGES.value,
    DiscoverySourceChannel.INDUSTRY_ASSOCIATION.value,
    DiscoverySourceChannel.TRADE_SHOW.value,
}

CHANNEL_LABELS: dict[str, str] = {
    DiscoverySourceChannel.GOOGLE_MAPS.value: "Google Maps",
    DiscoverySourceChannel.COMPANY_WEBSITE.value: "企业官网",
    DiscoverySourceChannel.YELLOW_PAGES.value: "商业黄页",
    DiscoverySourceChannel.INDUSTRY_ASSOCIATION.value: "行业协会",
    DiscoverySourceChannel.TRADE_SHOW.value: "展会名录",
    DiscoverySourceChannel.BUYER_INTENT.value: "采购需求帖",
}


@dataclass
class DiscoveredBusiness:
    company_name: str
    category: str | None = None
    country: str | None = None
    city: str | None = None
    address: str | None = None
    phone: str | None = None
    website_url: str | None = None
    google_maps_url: str | None = None
    google_place_id: str | None = None
    rating: float | None = None
    review_count: int | None = None
    latitude: float | None = None
    longitude: float | None = None
    source: str = "google_maps"
    lead_source: str = LeadSource.GOOGLE_MAPS.value
    source_channel: str = DiscoverySourceChannel.GOOGLE_MAPS.value
    source_detail: str = "Google Maps"
    emails: list[str] = field(default_factory=list)
    customer_type_hint: str | None = None
    notes: str | None = None
    intent_signal_id: uuid.UUID | None = None


class DiscoveryProviderError(RuntimeError):
    """Readable error surfaced to the task record and UI when live discovery fails."""


class DiscoveryProvider(abc.ABC):
    @abc.abstractmethod
    def discover(
        self,
        *,
        country_market: str,
        target_industry: str,
        my_product: str,
        target_count: int,
    ) -> list[DiscoveredBusiness]:
        raise NotImplementedError


def build_localized_queries(country_market: str, target_industry: str) -> list[str]:
    """Generate focused localized search queries from market + industry."""
    market = country_market.strip()
    industry = target_industry.strip()
    base_queries = [
        f"{industry} in {market}",
        f"{industry} wholesale distributor {market}",
        f"{industry} supplier {market}",
        f"commercial {industry} {market}",
    ]
    seen: set[str] = set()
    unique: list[str] = []
    for q in base_queries:
        k = q.lower()
        if k not in seen:
            seen.add(k)
            unique.append(q)
    return unique


def build_directory_queries(channel: str, country_market: str, target_industry: str) -> list[str]:
    """Build search queries for Yellow Pages / Industry Associations / Trade Shows."""
    market = country_market.strip()
    industry = target_industry.strip()
    if channel == DiscoverySourceChannel.YELLOW_PAGES.value:
        return [
            f'"{industry}" "{market}" directory OR "yellow pages"',
            f'{industry} wholesale business directory {market}',
        ]
    if channel == DiscoverySourceChannel.INDUSTRY_ASSOCIATION.value:
        return [
            f'"{industry}" "{market}" association members',
            f'{industry} trade association member directory {market}',
        ]
    # trade_show
    return [
        f'"{industry}" "{market}" trade show exhibitors',
        f'{industry} expo exhibition exhibitor list {market}',
    ]


# ---------------------------------------------------------------------------
# Market Profiles & Archetypes (shared across Demo providers)
# ---------------------------------------------------------------------------

MARKET_PROFILES: dict[str, dict[str, Any]] = {
    "singapore": {
        "country": "Singapore",
        "cities": ["Orchard", "Bugis", "Tanjong Pagar", "Jurong East", "Tampines", "Marina Bay", "Novena"],
        "streets": ["Orchard Road", "North Bridge Road", "Tras Street", "Victoria Street", "Bencoolen Street", "Raffles Quay"],
        "phone_prefix": "+65 6",
        "lat": 1.3521,
        "lng": 103.8198,
        "tld": "sg.example.com",
        "expo": "BeautyAsia Singapore",
        "directory": "Singapore Business Yellow Pages",
        "association": "Singapore Trade & Beauty Association",
    },
    "usa": {
        "country": "USA",
        "cities": ["Austin", "Los Angeles", "Miami", "New York", "Chicago", "Dallas", "Seattle"],
        "streets": ["Sunset Blvd", "Congress Ave", "Brickell Ave", "Madison Ave", "Wabash Ave", "Commerce St"],
        "phone_prefix": "+1 310 555 ",
        "lat": 34.0522,
        "lng": -118.2437,
        "tld": "example.com",
        "expo": "Cosmoprof North America",
        "directory": "US Commercial Yellow Pages",
        "association": "North America Distributors Association",
    },
    "germany": {
        "country": "Germany",
        "cities": ["Munich", "Berlin", "Hamburg", "Frankfurt", "Cologne", "Dusseldorf"],
        "streets": ["Maximilianstrasse", "Kurfuerstendamm", "Mönckebergstrasse", "Zeil", "Schildergasse"],
        "phone_prefix": "+49 30 8",
        "lat": 52.5200,
        "lng": 13.4050,
        "tld": "example.de",
        "expo": "BEAUTY Dusseldorf",
        "directory": "Gelbe Seiten B2B Directory",
        "association": "Bundesverband Handel Deutschland",
    },
    "uk": {
        "country": "United Kingdom",
        "cities": ["London", "Manchester", "Birmingham", "Leeds", "Bristol"],
        "streets": ["Oxford Street", "King Street", "New Street", "Briggate", "Clifton Road"],
        "phone_prefix": "+44 20 7946 ",
        "lat": 51.5072,
        "lng": -0.1276,
        "tld": "example.com",
        "expo": "Professional Beauty London",
        "directory": "UK Yell Business Directory",
        "association": "British Wholesale & Retail Association",
    },
    "australia": {
        "country": "Australia",
        "cities": ["Sydney", "Melbourne", "Brisbane", "Perth", "Adelaide"],
        "streets": ["George Street", "Collins Street", "Queen Street", "St Georges Terrace"],
        "phone_prefix": "+61 2 9",
        "lat": -33.8688,
        "lng": 151.2093,
        "tld": "example.com.au",
        "expo": "Beauty Expo Australia",
        "directory": "Australian Yellow Pages B2B",
        "association": "Australian Industry Suppliers Guild",
    },
    "uae": {
        "country": "UAE",
        "cities": ["Dubai", "Abu Dhabi", "Sharjah"],
        "streets": ["Sheikh Zayed Road", "Jumeirah Beach Road", "Al Maryah Island"],
        "phone_prefix": "+971 4 3",
        "lat": 25.2048,
        "lng": 55.2708,
        "tld": "example.com",
        "expo": "Beautyworld Middle East Dubai",
        "directory": "UAE Yellow Pages Trade Directory",
        "association": "Dubai Chamber Trade Council",
    },
}

BRAND_PREFIXES = [
    "Luxe", "Aura", "Velvet", "Verve", "Apex", "Prime", "Nordic", "Harbor", "Solis", "Crown",
    "Meridian", "Opal", "Atelier", "Bespoke", "Prism", "Zenith", "Vanguard", "Saffron", "Nova",
    "Crest", "Kinetix", "PureLine", "Belle", "Midas", "Pacific", "Sterling", "Summit", "Cora",
    "Verbena", "Lumina", "Vela", "Elysian", "Kanso", "Brio", "Aurelia", "Orchid", "Jade", "Nectar",
    "Citadel", "Beacon", "Vesper", "Tropic", "Avenue", "Monarch", "SilkRoad", "Clover", "Radiant",
    "Pinnacle", "Harbour", "Metro",
]


def _pick_market_profile(country_market: str) -> dict[str, Any]:
    low = (country_market or "").strip().lower()
    for key, profile in MARKET_PROFILES.items():
        if key in low or profile["country"].lower() in low:
            return profile
    if any(k in low for k in ("新加坡", "sg")):
        return MARKET_PROFILES["singapore"]
    if any(k in low for k in ("美国", "united states", "us")):
        return MARKET_PROFILES["usa"]
    if any(k in low for k in ("德国", "deutschland", "de")):
        return MARKET_PROFILES["germany"]
    if any(k in low for k in ("英国", "england", "britain")):
        return MARKET_PROFILES["uk"]
    if any(k in low for k in ("澳洲", "澳大利亚")):
        return MARKET_PROFILES["australia"]
    if any(k in low for k in ("迪拜", "阿联酋", "dubai")):
        return MARKET_PROFILES["uae"]

    clean_country = country_market.strip() or "Global"
    return {
        "country": clean_country,
        "cities": [f"{clean_country} Central", f"{clean_country} Business District", f"{clean_country} North"],
        "streets": ["Commerce Avenue", "Industrial Park Road", "Central Plaza"],
        "phone_prefix": "+1 415 555 ",
        "lat": 1.3521,
        "lng": 103.8198,
        "tld": "example.com",
        "expo": f"{clean_country} International Trade Expo",
        "directory": f"{clean_country} Commercial Yellow Pages",
        "association": f"{clean_country} Industry Association",
    }


def _industry_archetypes(target_industry: str) -> list[tuple[str, str, str]]:
    """Return list of (suffix, maps_category, customer_type_hint) tailored to the industry."""
    low = (target_industry or "").lower()
    if any(k in low for k in ("nail", "beauty", "salon", "gel", "美甲", "美妆", "美容")):
        return [
            ("Nail Lounge & Chain", "Nail Salon Chain & Beauty Supply", "美甲连锁店"),
            ("Beauty Wholesale Pte", "Beauty Supply Wholesaler", "批发经销商"),
            ("Nail Bar Studio", "Nail Salon", "独立门店"),
            ("Cosmetics Import Trading", "Beauty Cosmetics Importer", "进口贸易商"),
            ("Gel & Spa Group", "Nail & Spa Chain", "连锁门店"),
        ]
    if any(k in low for k in ("solar", "inverter", "energy", "光伏", "储能")):
        return [
            ("Solar Distribution", "Solar Energy Equipment Distributor", "批发经销商"),
            ("CleanTech Energy Importers", "Renewable Energy Importer", "进口贸易商"),
            ("Commercial Solar Group", "Commercial Solar Installer Chain", "连锁门店"),
            ("Power Systems Supply", "Electrical & Solar Wholesaler", "批发经销商"),
        ]
    if any(k in low for k in ("pet", "宠物")):
        return [
            ("Pet Boutique Chain", "Pet Supply Chain Store", "连锁门店"),
            ("Pet Care Wholesale", "Pet Product Wholesaler", "批发经销商"),
            ("Animal Nutrition Imports", "Pet Supplies Importer", "进口贸易商"),
            ("Paws & Grooming Studio", "Pet Retail Store", "独立门店"),
        ]
    if any(k in low for k in ("coffee", "roast", "cafe", "咖啡")):
        return [
            ("Specialty Coffee Roasters", "Coffee Roaster & Wholesale", "批发经销商"),
            ("Espresso Bar Group", "Cafe Chain", "连锁门店"),
            ("Beverage Supply Trading", "Coffee Equipment Importer", "进口贸易商"),
            ("Artisan Cafe", "Independent Coffee Shop", "独立门店"),
        ]
    clean_ind = target_industry.strip() or "Commercial Supply"
    return [
        (f"{clean_ind} Distribution", f"{clean_ind} Wholesaler", "批发经销商"),
        (f"{clean_ind} Chain Group", f"{clean_ind} Chain", "连锁门店"),
        (f"{clean_ind} Import & Trade", f"{clean_ind} Importer", "进口贸易商"),
        (f"{clean_ind} Boutique", f"{clean_ind} Store", "独立门店"),
    ]


# ---------------------------------------------------------------------------
# 1. DemoDiscoveryProvider (Google Maps channel in DEMO mode)
# ---------------------------------------------------------------------------


class DemoDiscoveryProvider(DiscoveryProvider):
    """Generates scenario-tailored demo businesses (with is_demo=true) for zero-cost testing."""

    def __init__(self, *, channel: str = DiscoverySourceChannel.GOOGLE_MAPS.value, offset: int = 0) -> None:
        self.channel = channel
        self.offset = offset

    def discover(
        self,
        *,
        country_market: str,
        target_industry: str,
        my_product: str,
        target_count: int,
    ) -> list[DiscoveredBusiness]:
        profile = _pick_market_profile(country_market)
        archetypes = _industry_archetypes(target_industry)
        count = max(1, min(int(target_count or 20), 200))
        seed_hex = hashlib.sha1(f"{self.channel}|{country_market}|{target_industry}|{my_product}".encode()).hexdigest()[:6]

        if self.channel == DiscoverySourceChannel.YELLOW_PAGES.value:
            source_detail = f"商业黄页 · {profile['directory']}"
            lead_source = LeadSource.MANUAL.value
        elif self.channel == DiscoverySourceChannel.INDUSTRY_ASSOCIATION.value:
            source_detail = f"行业协会 · {profile['association']}"
            lead_source = LeadSource.MANUAL.value
        elif self.channel == DiscoverySourceChannel.TRADE_SHOW.value:
            source_detail = f"展会名录 · {profile['expo']}"
            lead_source = LeadSource.MANUAL.value
        else:
            source_detail = f"Google Maps (演示) · {profile['country']}"
            lead_source = LeadSource.GOOGLE_MAPS.value

        results: list[DiscoveredBusiness] = []
        for idx in range(count):
            global_idx = idx + self.offset
            prefix = BRAND_PREFIXES[global_idx % len(BRAND_PREFIXES)]
            if global_idx >= len(BRAND_PREFIXES):
                prefix = f"{prefix} {global_idx // len(BRAND_PREFIXES) + 1}"
            suffix, category, ctype_hint = archetypes[global_idx % len(archetypes)]
            city = profile["cities"][global_idx % len(profile["cities"])]
            street = profile["streets"][global_idx % len(profile["streets"])]
            company_name = f"{prefix} {suffix}"

            slug = re.sub(r"[^a-z0-9]+", "-", f"{prefix}-{suffix}".lower()).strip("-")[:32]
            mod = global_idx % 10
            if mod == 9 and self.channel == DiscoverySourceChannel.GOOGLE_MAPS.value:
                website_url = None
                emails: list[str] = []
            elif mod in (3, 7):
                domain = f"catchall.{slug}.{profile['tld']}"
                website_url = f"https://{domain}"
                emails = [f"catchall@{domain}"]
            elif mod == 8:
                domain = f"{slug}.{profile['tld']}"
                website_url = f"https://{domain}"
                emails = [f"bounce@{domain}"]
            else:
                domain = f"{slug}.{profile['tld']}"
                website_url = f"https://{domain}"
                local_part = (
                    "procurement"
                    if ctype_hint in ("批发经销商", "进口贸易商", "连锁门店", "美甲连锁店")
                    else "hello"
                )
                emails = [f"{local_part}@{domain}"]

            phone_num = f"{profile['phone_prefix']}{1000 + global_idx * 17:04d}"
            rating = round(4.1 + ((global_idx * 7) % 9) * 0.1, 1)
            reviews = 24 + ((global_idx * 37) % 240)
            lat = profile["lat"] + ((global_idx % 7) - 3) * 0.012
            lng = profile["lng"] + ((global_idx % 5) - 2) * 0.015

            results.append(
                DiscoveredBusiness(
                    company_name=company_name,
                    category=category,
                    country=profile["country"],
                    city=city,
                    address=f"{10 + global_idx * 3} {street}, {city}, {profile['country']}",
                    phone=phone_num,
                    website_url=website_url,
                    google_maps_url=(
                        f"https://maps.google.com/?cid=demo-{seed_hex}-{idx + 1}"
                        if self.channel == DiscoverySourceChannel.GOOGLE_MAPS.value
                        else None
                    ),
                    google_place_id=(
                        f"demo-place-{seed_hex}-{idx + 1}-{uuid.uuid4().hex[:6]}"
                        if self.channel == DiscoverySourceChannel.GOOGLE_MAPS.value
                        else None
                    ),
                    rating=rating if self.channel == DiscoverySourceChannel.GOOGLE_MAPS.value else None,
                    review_count=reviews if self.channel == DiscoverySourceChannel.GOOGLE_MAPS.value else None,
                    latitude=lat,
                    longitude=lng,
                    source=f"demo_{self.channel}",
                    lead_source=lead_source,
                    source_channel=self.channel,
                    source_detail=source_detail,
                    emails=emails,
                    customer_type_hint=ctype_hint,
                )
            )
        return results


# ---------------------------------------------------------------------------
# 2. SerperPlacesProvider / GooglePlacesProvider / GosomRunnerProvider (LIVE Google Maps)
# ---------------------------------------------------------------------------


class SerperPlacesProvider(DiscoveryProvider):
    def __init__(self, api_key: str, timeout_seconds: float = 20.0) -> None:
        self.api_key = api_key.strip()
        self.timeout_seconds = timeout_seconds

    def discover(
        self,
        *,
        country_market: str,
        target_industry: str,
        my_product: str,
        target_count: int,
    ) -> list[DiscoveredBusiness]:
        if not self.api_key:
            raise DiscoveryProviderError("未配置 Serper Places API Key，请先在「集成与设置」中填写。")

        queries = build_localized_queries(country_market, target_industry)
        collected: list[DiscoveredBusiness] = []
        seen_keys: set[str] = set()

        headers = {"X-API-KEY": self.api_key, "Content-Type": "application/json"}
        with httpx.Client(timeout=self.timeout_seconds) as client:
            for query in queries:
                if len(collected) >= target_count:
                    break
                for page in (1, 2):
                    if len(collected) >= target_count:
                        break
                    try:
                        resp = client.post(
                            "https://google.serper.dev/places",
                            headers=headers,
                            json={"q": query, "page": page},
                        )
                        if resp.status_code in (401, 403):
                            raise DiscoveryProviderError(
                                f"Serper Places API 鉴权失败（HTTP {resp.status_code}），请检查 API Key 是否有效。"
                            )
                        resp.raise_for_status()
                        payload = resp.json()
                    except DiscoveryProviderError:
                        raise
                    except Exception as exc:  # noqa: BLE001
                        raise DiscoveryProviderError(f"调用 Serper Places API 失败：{exc}") from exc

                    places = payload.get("places") or []
                    if not places:
                        break
                    for item in places:
                        title = str(item.get("title") or "").strip()
                        if not title:
                            continue
                        cid = str(item.get("cid") or item.get("placeId") or "").strip() or None
                        dedup_key = cid or title.lower()
                        if dedup_key in seen_keys:
                            continue
                        seen_keys.add(dedup_key)

                        website = str(item.get("website") or "").strip() or None
                        if website and not website.startswith(("http://", "https://")):
                            website = "https://" + website
                        address = str(item.get("address") or "").strip() or None
                        collected.append(
                            DiscoveredBusiness(
                                company_name=title,
                                category=str(item.get("category") or target_industry).strip() or None,
                                country=country_market.strip(),
                                city=None,
                                address=address,
                                phone=str(item.get("phoneNumber") or "").strip() or None,
                                website_url=website,
                                google_maps_url=(
                                    f"https://www.google.com/maps?cid={cid}" if cid else None
                                ),
                                google_place_id=cid,
                                rating=float(item["rating"]) if item.get("rating") is not None else None,
                                review_count=int(item["ratingCount"]) if item.get("ratingCount") is not None else None,
                                latitude=float(item["latitude"]) if item.get("latitude") is not None else None,
                                longitude=float(item["longitude"]) if item.get("longitude") is not None else None,
                                source="serper_places",
                                lead_source=LeadSource.GOOGLE_MAPS.value,
                                source_channel=DiscoverySourceChannel.GOOGLE_MAPS.value,
                                source_detail=f"Google Maps · {country_market.strip()}",
                            )
                        )
                        if len(collected) >= target_count:
                            break
        return collected


class GooglePlacesProvider(DiscoveryProvider):
    def __init__(self, api_key: str, timeout_seconds: float = 20.0) -> None:
        self.api_key = api_key.strip()
        self.timeout_seconds = timeout_seconds

    def discover(
        self,
        *,
        country_market: str,
        target_industry: str,
        my_product: str,
        target_count: int,
    ) -> list[DiscoveredBusiness]:
        if not self.api_key:
            raise DiscoveryProviderError("未配置 Google Places API Key，请先在「集成与设置」中填写。")

        queries = build_localized_queries(country_market, target_industry)
        collected: list[DiscoveredBusiness] = []
        seen_ids: set[str] = set()

        headers = {
            "X-Goog-Api-Key": self.api_key,
            "X-Goog-FieldMask": (
                "places.id,places.displayName,places.formattedAddress,places.internationalPhoneNumber,"
                "places.websiteUri,places.googleMapsUri,places.rating,places.userRatingCount,"
                "places.primaryTypeDisplayName,places.location,nextPageToken"
            ),
            "Content-Type": "application/json",
        }

        with httpx.Client(timeout=self.timeout_seconds) as client:
            for query in queries:
                if len(collected) >= target_count:
                    break
                next_token: str | None = None
                for _ in range(3):
                    if len(collected) >= target_count:
                        break
                    body: dict[str, Any] = {
                        "textQuery": query,
                        "pageSize": min(20, max(1, target_count - len(collected))),
                    }
                    if next_token:
                        body["pageToken"] = next_token
                    try:
                        resp = client.post(
                            "https://places.googleapis.com/v1/places:searchText",
                            headers=headers,
                            json=body,
                        )
                        if resp.status_code in (401, 403):
                            raise DiscoveryProviderError(
                                f"Google Places API 鉴权失败（HTTP {resp.status_code}），请确认 API Key 与 Places API (New) 权限。"
                            )
                        resp.raise_for_status()
                        payload = resp.json()
                    except DiscoveryProviderError:
                        raise
                    except Exception as exc:  # noqa: BLE001
                        raise DiscoveryProviderError(f"调用 Google Places API 失败：{exc}") from exc

                    places = payload.get("places") or []
                    if not places:
                        break
                    for item in places:
                        place_id = str(item.get("id") or "").strip() or None
                        name_obj = item.get("displayName") or {}
                        title = str(name_obj.get("text") or "").strip()
                        if not title:
                            continue
                        dedup_key = place_id or title.lower()
                        if dedup_key in seen_ids:
                            continue
                        seen_ids.add(dedup_key)

                        loc = item.get("location") or {}
                        ptype = item.get("primaryTypeDisplayName") or {}
                        collected.append(
                            DiscoveredBusiness(
                                company_name=title,
                                category=str(ptype.get("text") or target_industry).strip() or None,
                                country=country_market.strip(),
                                address=str(item.get("formattedAddress") or "").strip() or None,
                                phone=str(item.get("internationalPhoneNumber") or "").strip() or None,
                                website_url=str(item.get("websiteUri") or "").strip() or None,
                                google_maps_url=str(item.get("googleMapsUri") or "").strip() or None,
                                google_place_id=place_id,
                                rating=float(item["rating"]) if item.get("rating") is not None else None,
                                review_count=int(item["userRatingCount"])
                                if item.get("userRatingCount") is not None
                                else None,
                                latitude=float(loc["latitude"]) if loc.get("latitude") is not None else None,
                                longitude=float(loc["longitude"]) if loc.get("longitude") is not None else None,
                                source="google_places",
                                lead_source=LeadSource.GOOGLE_MAPS.value,
                                source_channel=DiscoverySourceChannel.GOOGLE_MAPS.value,
                                source_detail=f"Google Maps · {country_market.strip()}",
                            )
                        )
                        if len(collected) >= target_count:
                            break
                    next_token = payload.get("nextPageToken")
                    if not next_token:
                        break
        return collected


def _parse_gosom_output(raw_text: str, country_market: str, target_industry: str) -> list[DiscoveredBusiness]:
    cleaned = raw_text.lstrip("\ufeff").strip()
    if not cleaned:
        return []
    items: list[dict[str, Any]] = []
    if cleaned.startswith("["):
        items = json.loads(cleaned)
    elif cleaned.startswith("{"):
        for line in cleaned.splitlines():
            if line.strip():
                items.append(json.loads(line))
    else:
        reader = csv.DictReader(io.StringIO(cleaned))
        items = list(reader)

    results: list[DiscoveredBusiness] = []
    for row in items:
        title = str(row.get("title") or row.get("company_name") or row.get("name") or "").strip()
        if not title:
            continue
        website = str(row.get("website") or row.get("website_url") or "").strip() or None
        if website and not website.startswith(("http://", "https://")):
            website = "https://" + website
        raw_emails = str(row.get("emails") or "").strip()
        emails = [e.strip().lower() for e in re.split(r"[,;\s]+", raw_emails) if "@" in e]
        results.append(
            DiscoveredBusiness(
                company_name=title,
                category=str(row.get("category") or target_industry).strip() or None,
                country=str(row.get("country") or country_market).strip(),
                city=str(row.get("city") or "").strip() or None,
                address=str(row.get("address") or row.get("complete_address") or "").strip() or None,
                phone=str(row.get("phone") or "").strip() or None,
                website_url=website,
                google_maps_url=str(row.get("link") or row.get("google_maps_url") or "").strip() or None,
                google_place_id=str(row.get("cid") or row.get("place_id") or "").strip() or None,
                rating=float(row["review_rating"]) if str(row.get("review_rating") or "").strip() else None,
                review_count=int(float(row["review_count"])) if str(row.get("review_count") or "").strip() else None,
                latitude=float(row["latitude"]) if str(row.get("latitude") or "").strip() else None,
                longitude=float(row["longitude"]) if str(row.get("longitude") or "").strip() else None,
                source="gosom_gmaps",
                lead_source=LeadSource.GOOGLE_MAPS.value,
                source_channel=DiscoverySourceChannel.GOOGLE_MAPS.value,
                source_detail=f"Gosom Google Maps · {country_market.strip()}",
                emails=emails,
            )
        )
    return results


class GosomRunnerProvider(DiscoveryProvider):
    """Non-blocking wrapper for Gosom sidecar API or local google-maps-scraper binary."""

    def __init__(
        self,
        *,
        bin_path: str | None = None,
        sidecar_url: str | None = None,
        timeout_seconds: int = 90,
    ) -> None:
        settings = get_settings()
        self.bin_path = (bin_path or os.getenv("GOSOM_BIN_PATH") or settings.gosom_bin_path).strip()
        self.sidecar_url = (sidecar_url or os.getenv("GOSOM_API_URL") or settings.gosom_api_url).strip()
        self.timeout_seconds = timeout_seconds

    def discover(
        self,
        *,
        country_market: str,
        target_industry: str,
        my_product: str,
        target_count: int,
    ) -> list[DiscoveredBusiness]:
        queries = build_localized_queries(country_market, target_industry)[:2]

        if self.sidecar_url:
            try:
                with httpx.Client(timeout=self.timeout_seconds) as client:
                    resp = client.post(
                        f"{self.sidecar_url.rstrip('/')}/api/v1/jobs",
                        json={"keywords": queries, "depth": 2, "email": True},
                    )
                    resp.raise_for_status()
                    return _parse_gosom_output(resp.text, country_market, target_industry)[:target_count]
            except Exception as exc:  # noqa: BLE001
                raise DiscoveryProviderError(
                    f"Gosom Sidecar ({self.sidecar_url}) 调用失败：{exc}。请确认 sidecar 已启动或改用 Serper Places。"
                ) from exc

        resolved_bin = shutil.which(self.bin_path)
        if not resolved_bin:
            raise DiscoveryProviderError(
                f"未检测到本地 Gosom 采集器（{self.bin_path}）且未配置 GOSOM_API_URL。"
                "请先安装 google-maps-scraper，或在「集成与设置」中切换为 Serper Places / Google Places。"
            )

        with tempfile.TemporaryDirectory(prefix="gosom_") as tmpdir:
            queries_file = os.path.join(tmpdir, "queries.txt")
            results_file = os.path.join(tmpdir, "results.csv")
            with open(queries_file, "w", encoding="utf-8") as fh:
                fh.write("\n".join(queries) + "\n")

            cmd = [
                resolved_bin,
                "-input",
                queries_file,
                "-results",
                results_file,
                "-depth",
                "2",
                "-c",
                "2",
                "-email",
            ]
            try:
                proc = subprocess.run(
                    cmd,
                    capture_output=True,
                    text=True,
                    timeout=self.timeout_seconds,
                    check=False,
                )
            except subprocess.TimeoutExpired as exc:
                raise DiscoveryProviderError(
                    f"Gosom 采集超时（>{self.timeout_seconds}s），建议减少目标数量或切换为 Serper Places 高速通道。"
                ) from exc

            if proc.returncode != 0 and not os.path.exists(results_file):
                err_tail = (proc.stderr or proc.stdout or "").strip()[-300:]
                raise DiscoveryProviderError(f"Gosom 执行失败（退出码 {proc.returncode}）：{err_tail}")

            if not os.path.exists(results_file):
                return []
            with open(results_file, "r", encoding="utf-8-sig", errors="replace") as fh:
                raw_csv = fh.read()
            return _parse_gosom_output(raw_csv, country_market, target_industry)[:target_count]


# ---------------------------------------------------------------------------
# 3. WebDirectoryDiscoveryProvider (Unified: Yellow Pages / Association / Trade Show)
# ---------------------------------------------------------------------------

DIRECTORY_EXTRACT_SYSTEM_PROMPT = """You extract B2B companies from a scraped directory, trade show exhibitor list, or industry association member webpage.
Return ONLY a valid JSON object:
{
  "companies": [
    {
      "company_name": "Company Name",
      "website_url": "https://example.com or null",
      "country": "Country name",
      "city": "City or null",
      "category": "Business type or null",
      "phone": "Phone or null",
      "email": "Public email or null"
    }
  ]
}
Rules:
- Extract only real commercial companies/exhibitors/members listed on the page.
- Ignore navigation links, privacy policies, social platforms (facebook/instagram/linkedin), and directory site itself.
- Return at most 15 companies. Never wrap JSON in markdown fences."""


def extract_companies_from_directory_markdown(
    *,
    markdown: str,
    page_title: str,
    source_url: str,
    channel: str,
    country_market: str,
    target_industry: str,
    llm_api_key: str = "",
    llm_base_url: str = "",
    llm_model: str = "",
) -> list[DiscoveredBusiness]:
    """Extract structured company records from crawled directory/exhibitor markdown via LLM + regex fallback."""
    channel_label = CHANNEL_LABELS.get(channel, "行业名录")
    clean_title = (page_title or urlparse(source_url).netloc or channel_label).strip()[:80]
    source_detail = f"{channel_label} · {clean_title}"

    raw_companies: list[dict[str, Any]] = []
    if llm_api_key and llm_base_url and llm_model and os.getenv("MOCK_LLM", "").lower() not in ("true", "1", "yes"):
        try:
            client = OpenAI(api_key=llm_api_key, base_url=llm_base_url)
            completion = client.chat.completions.create(
                model=llm_model,
                temperature=0.1,
                response_format={"type": "json_object"},
                messages=[
                    {"role": "system", "content": DIRECTORY_EXTRACT_SYSTEM_PROMPT},
                    {
                        "role": "user",
                        "content": (
                            f"Channel: {channel_label}\nTarget Industry: {target_industry}\n"
                            f"Target Market: {country_market}\nSource Page: {page_title} ({source_url})\n\n"
                            f"Page Markdown:\n{markdown[:7000]}"
                        ),
                    },
                ],
            )
            content = (completion.choices[0].message.content or "{}").strip()
            start, end = content.find("{"), content.rfind("}")
            if start != -1 and end > start:
                parsed = json.loads(content[start : end + 1])
                raw_companies = list(parsed.get("companies") or [])
        except Exception as exc:  # noqa: BLE001
            logger.warning("LLM directory extraction failed for %s (%s); using heuristic parser", source_url, exc)

    if not raw_companies:
        # Deterministic structured fallback: extract lines matching `Name - https://domain` or markdown links `[Name](https://...)`
        source_host = urlparse(source_url).netloc.lower()
        link_pattern = re.compile(r"\[([^\]]{3,80})\]\((https?://[^\s)]+)\)")
        seen_names: set[str] = set()
        for name, url in link_pattern.findall(markdown or ""):
            host = urlparse(url).netloc.lower()
            if not host or host == source_host:
                continue
            if any(skip in host for skip in ("facebook.", "instagram.", "linkedin.", "twitter.", "x.com", "youtube.")):
                continue
            clean_name = name.strip(" -|•*")
            if len(clean_name) < 3 or clean_name.lower() in seen_names:
                continue
            seen_names.add(clean_name.lower())
            raw_companies.append(
                {
                    "company_name": clean_name,
                    "website_url": url.strip(),
                    "country": country_market,
                    "category": target_industry,
                }
            )
            if len(raw_companies) >= 15:
                break

        # Also parse plain bullet/table entries with explicit URLs on the same line
        if not raw_companies:
            url_line_pattern = re.compile(r"([A-Z][A-Za-z0-9 &.,'-]{2,70})\s*(?:[-|–:]\s*)(https?://[^\s,)]+)")
            for name, url in url_line_pattern.findall(markdown or ""):
                clean_name = name.strip()
                if clean_name.lower() in seen_names:
                    continue
                seen_names.add(clean_name.lower())
                raw_companies.append(
                    {
                        "company_name": clean_name,
                        "website_url": url.strip(),
                        "country": country_market,
                        "category": target_industry,
                    }
                )
                if len(raw_companies) >= 15:
                    break

    businesses: list[DiscoveredBusiness] = []
    for item in raw_companies:
        name = str(item.get("company_name") or "").strip()
        if not name:
            continue
        website = str(item.get("website_url") or "").strip() or None
        if website and not website.startswith(("http://", "https://")):
            website = "https://" + website
        email = str(item.get("email") or "").strip().lower()
        businesses.append(
            DiscoveredBusiness(
                company_name=name,
                category=str(item.get("category") or target_industry).strip() or None,
                country=str(item.get("country") or country_market).strip(),
                city=str(item.get("city") or "").strip() or None,
                phone=str(item.get("phone") or "").strip() or None,
                website_url=website,
                source=channel,
                lead_source=LeadSource.MANUAL.value,
                source_channel=channel,
                source_detail=source_detail,
                emails=[email] if ("@" in email) else [],
                notes=f"来源页面：{source_url}",
            )
        )
    return businesses


class WebDirectoryDiscoveryProvider(DiscoveryProvider):
    """Unified provider for Yellow Pages, Industry Associations, and Trade Show Exhibitor Lists.

    Constructs localized search queries via Serper Web Search API, crawls top N directory pages
    with Crawl4AI/httpx, and extracts structured companies via LLM (zero hardcoded brittle scrapers).
    """

    def __init__(
        self,
        *,
        channel: str,
        search_api_key: str,
        llm_api_key: str = "",
        llm_base_url: str = "",
        llm_model: str = "",
        max_pages: int = 3,
        timeout_seconds: float = 20.0,
    ) -> None:
        self.channel = channel
        self.search_api_key = search_api_key.strip()
        self.llm_api_key = llm_api_key
        self.llm_base_url = llm_base_url
        self.llm_model = llm_model
        self.max_pages = max_pages
        self.timeout_seconds = timeout_seconds

    def discover(
        self,
        *,
        country_market: str,
        target_industry: str,
        my_product: str,
        target_count: int,
    ) -> list[DiscoveredBusiness]:
        channel_label = CHANNEL_LABELS.get(self.channel, self.channel)
        if not self.search_api_key:
            raise DiscoveryProviderError(
                f"LIVE 模式下使用「{channel_label}」需在「集成与设置」中配置 Serper 搜索 API Key。"
            )

        queries = build_directory_queries(self.channel, country_market, target_industry)
        candidate_pages: list[tuple[str, str]] = []
        seen_urls: set[str] = set()

        headers = {"X-API-KEY": self.search_api_key, "Content-Type": "application/json"}
        with httpx.Client(timeout=self.timeout_seconds) as client:
            for q in queries:
                if len(candidate_pages) >= self.max_pages:
                    break
                try:
                    resp = client.post(
                        "https://google.serper.dev/search",
                        headers=headers,
                        json={"q": q, "num": 5},
                    )
                    if resp.status_code in (401, 403):
                        raise DiscoveryProviderError(
                            f"Serper Web Search API 鉴权失败（HTTP {resp.status_code}），请核对搜索 API Key。"
                        )
                    resp.raise_for_status()
                    data = resp.json()
                except DiscoveryProviderError:
                    raise
                except Exception as exc:  # noqa: BLE001
                    raise DiscoveryProviderError(f"调用搜索 API 检索「{channel_label}」失败：{exc}") from exc

                for org in data.get("organic") or []:
                    link = str(org.get("link") or "").strip()
                    title = str(org.get("title") or "").strip()
                    if not link or link in seen_urls:
                        continue
                    seen_urls.add(link)
                    candidate_pages.append((link, title))
                    if len(candidate_pages) >= self.max_pages:
                        break

        collected: list[DiscoveredBusiness] = []
        for page_url, page_title in candidate_pages:
            if len(collected) >= target_count:
                break
            try:
                crawl_res = asyncio.run(
                    crawl_website(page_url, timeout_seconds=18, max_markdown_chars=9000, prefer_crawl4ai=False)
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("Directory crawl skipped for %s: %s", page_url, exc)
                continue
            if not crawl_res.clean_markdown:
                continue
            extracted = extract_companies_from_directory_markdown(
                markdown=crawl_res.clean_markdown,
                page_title=page_title,
                source_url=page_url,
                channel=self.channel,
                country_market=country_market,
                target_industry=target_industry,
                llm_api_key=self.llm_api_key,
                llm_base_url=self.llm_base_url,
                llm_model=self.llm_model,
            )
            collected.extend(extracted)

        return collected[:target_count]


# ---------------------------------------------------------------------------
# 4. BuyerIntentDiscoveryProvider (Linked directly to intent_signals table)
# ---------------------------------------------------------------------------


class BuyerIntentDiscoveryProvider(DiscoveryProvider):
    """Discovers public buyer procurement demand posts and links them with intent_signals."""

    def __init__(self, db: Session, *, is_demo: bool, search_api_key: str = "") -> None:
        self.db = db
        self.is_demo = is_demo
        self.search_api_key = search_api_key.strip()

    def discover(
        self,
        *,
        country_market: str,
        target_industry: str,
        my_product: str,
        target_count: int,
    ) -> list[DiscoveredBusiness]:
        profile = _pick_market_profile(country_market)
        count = max(1, min(int(target_count or 4), 20))
        businesses: list[DiscoveredBusiness] = []

        if self.is_demo:
            seed = hashlib.sha1(f"intent|{country_market}|{target_industry}|{my_product}".encode()).hexdigest()[:6]
            templates = [
                (
                    f"Looking for reliable {my_product} wholesale supplier for {profile['country']} chain",
                    f"We operate 6 {target_industry} outlets in {profile['cities'][0]} and need consistent OEM/wholesale supply of {my_product}. MOQ 300+.",
                    f"{profile['cities'][0]} {target_industry} Buyer Group",
                    "连锁门店",
                ),
                (
                    f"Seeking factory-direct {my_product} distributor partner in {profile['country']}",
                    f"Importing {target_industry} consumables across {profile['country']}. Looking to replace current supplier with faster lead time.",
                    f"{profile['country']} Beauty & Supply Sourcing Co",
                    "进口贸易商",
                ),
                (
                    f"Anyone recommend OEM manufacturer for {my_product}? ({profile['country']} retail)",
                    f"Launching our private-label line for {target_industry} studios in {profile['cities'][1 % len(profile['cities'])]}.",
                    f"Studio Collective {profile['cities'][0]}",
                    "批发经销商",
                ),
                (
                    f"Need low-MOQ trial order of {my_product} shipped to {profile['country']}",
                    f"Boutique {target_industry} buyer looking for 50-100 unit trial order with DDP/express courier options.",
                    f"Boutique Procurement {profile['country']}",
                    "独立门店",
                ),
            ]
            raw_signals: list[RawSignalInput] = []
            for idx in range(count):
                title, text, company, ctype = templates[idx % len(templates)]
                ext_id = f"demo-intent-{seed}-{idx + 1}-{uuid.uuid4().hex[:5]}"
                raw_signals.append(
                    RawSignalInput(
                        source_platform="REDDIT",
                        external_id=ext_id,
                        source_url=f"https://reddit.com/r/b2bsourcing/comments/{ext_id}",
                        author_handle=f"buyer_{seed}_{idx + 1}",
                        title=title,
                        raw_text=text,
                    )
                )
            ingested = ingest_intent_signals(self.db, raw_signals)
            created_signals: list[IntentSignal] = ingested.get("signals") or []
            for idx, sig in enumerate(created_signals):
                _, _, company, ctype = templates[idx % len(templates)]
                slug = re.sub(r"[^a-z0-9]+", "-", f"intent-{company}-{idx + 1}".lower()).strip("-")[:32]
                domain = f"{slug}.{profile['tld']}"
                businesses.append(
                    DiscoveredBusiness(
                        company_name=f"{company} #{idx + 1}" if idx >= len(templates) else company,
                        category=f"{target_industry} (采购需求帖)",
                        country=profile["country"],
                        city=profile["cities"][idx % len(profile["cities"])],
                        phone=f"{profile['phone_prefix']}{7000 + idx * 19:04d}",
                        website_url=f"https://{domain}",
                        source="buyer_intent",
                        lead_source=LeadSource.INTENT_SIGNAL.value,
                        source_channel=DiscoverySourceChannel.BUYER_INTENT.value,
                        source_detail=f"采购需求帖 · Reddit ({sig.author_handle or 'buyer'})",
                        emails=[f"buyer@{domain}"],
                        customer_type_hint=ctype,
                        notes=f"原始需求帖：{sig.title} ({sig.source_url})",
                        intent_signal_id=sig.id,
                    )
                )
            return businesses

        # LIVE mode: first check existing unpromoted intent_signals in DB, then optionally search Serper Reddit/forums
        existing_signals = (
            self.db.execute(
                select(IntentSignal)
                .where(IntentSignal.research_origin=="LIVE",IntentSignal.status == IntentSignalStatus.NEW.value)
                .order_by(IntentSignal.ai_intent_score.desc())
                .limit(count)
            )
            .scalars()
            .all()
        )
        if len(existing_signals) < count and self.search_api_key:
            try:
                query = f'(site:reddit.com OR site:quora.com) "{target_industry}" ("looking for supplier" OR "wholesale" OR "manufacturer") "{country_market}"'
                with httpx.Client(timeout=15.0) as client:
                    resp = client.post(
                        "https://google.serper.dev/search",
                        headers={"X-API-KEY": self.search_api_key, "Content-Type": "application/json"},
                        json={"q": query, "num": min(10, count)},
                    )
                    if resp.status_code == 200:
                        organic = resp.json().get("organic") or []
                        new_raw = [
                            RawSignalInput(
                                source_platform="REDDIT" if "reddit.com" in str(o.get("link") or "") else "FORUM_RSS",
                                external_id=hashlib.sha1(str(o.get("link") or "").encode()).hexdigest()[:24],
                                source_url=str(o.get("link") or ""),
                                title=str(o.get("title") or "").strip(),
                                raw_text=str(o.get("snippet") or "").strip(),
                            )
                            for o in organic
                            if o.get("link") and o.get("title")
                        ]
                        if new_raw:
                            res = ingest_intent_signals(self.db, new_raw)
                            existing_signals.extend(res.get("signals") or [])
            except Exception as exc:  # noqa: BLE001
                logger.warning("Live buyer_intent search failed gracefully: %s", exc)

        for sig in existing_signals[:count]:
            company_name = (
                f"{sig.author_handle} ({sig.source_platform})"
                if sig.author_handle
                else f"Buyer Demand: {sig.title[:48]}"
            )
            businesses.append(
                DiscoveredBusiness(
                    company_name=company_name,
                    category=target_industry,
                    country=country_market.strip(),
                    source="buyer_intent",
                    lead_source=LeadSource.INTENT_SIGNAL.value,
                    source_channel=DiscoverySourceChannel.BUYER_INTENT.value,
                    source_detail=f"采购需求帖 · {sig.source_platform}",
                    notes=f"{sig.title} | {sig.source_url}",
                    intent_signal_id=sig.id,
                )
            )
        return businesses


# ---------------------------------------------------------------------------
# 5. Unified Multi-Source Discovery Orchestration & Cross-Source Deduplication
# ---------------------------------------------------------------------------


def get_discovery_provider(db: Session) -> tuple[DiscoveryProvider, bool]:
    """Return primary Google Maps provider (kept backwards-compatible with P0-1 callers)."""
    cfg = resolve_discovery_config(db)
    if cfg.runtime_mode == "DEMO":
        return DemoDiscoveryProvider(channel=DiscoverySourceChannel.GOOGLE_MAPS.value), True
    if cfg.provider == DiscoveryProviderType.SERPER_PLACES.value:
        return SerperPlacesProvider(api_key=cfg.api_key), False
    if cfg.provider == DiscoveryProviderType.GOOGLE_PLACES.value:
        return GooglePlacesProvider(api_key=cfg.api_key), False
    return GosomRunnerProvider(), False


def normalize_selected_sources(raw_sources: list[str] | None) -> list[str]:
    """Normalize source identifiers (mapping legacy 'website_crawl' -> 'company_website')."""
    alias_map = {
        "website_crawl": DiscoverySourceChannel.COMPANY_WEBSITE.value,
        "maps": DiscoverySourceChannel.GOOGLE_MAPS.value,
        "intent": DiscoverySourceChannel.BUYER_INTENT.value,
    }
    valid = {c.value for c in DiscoverySourceChannel}
    out: list[str] = []
    for s in raw_sources or []:
        cleaned = alias_map.get(s.strip().lower(), s.strip().lower())
        if cleaned in valid and cleaned not in out:
            out.append(cleaned)
    if out == [DiscoverySourceChannel.COMPANY_WEBSITE.value]:
        out.insert(0,DiscoverySourceChannel.GOOGLE_MAPS.value)
    return out or [DiscoverySourceChannel.GOOGLE_MAPS.value, DiscoverySourceChannel.COMPANY_WEBSITE.value]


def _allocate_counts(channels: list[str], target_count: int) -> dict[str, int]:
    """Distribute target_count across active discovery channels (excluding website crawl modifier)."""
    active = [c for c in channels if c != DiscoverySourceChannel.COMPANY_WEBSITE.value]
    if not active:
        active = [DiscoverySourceChannel.GOOGLE_MAPS.value]
    if len(active) == 1:
        return {active[0]: target_count}

    weights: dict[str, float] = {
        DiscoverySourceChannel.GOOGLE_MAPS.value: 0.45,
        DiscoverySourceChannel.YELLOW_PAGES.value: 0.2,
        DiscoverySourceChannel.INDUSTRY_ASSOCIATION.value: 0.15,
        DiscoverySourceChannel.TRADE_SHOW.value: 0.2,
        DiscoverySourceChannel.BUYER_INTENT.value: 0.15,
    }
    total_w = sum(weights.get(c, 0.2) for c in active)
    alloc: dict[str, int] = {}
    remaining = target_count
    for idx, ch in enumerate(active):
        if idx == len(active) - 1:
            alloc[ch] = max(1, remaining)
        else:
            share = max(1, round(target_count * (weights.get(ch, 0.2) / total_w)))
            share = min(share, max(1, remaining - (len(active) - idx - 1)))
            alloc[ch] = share
            remaining -= share
    return alloc


def discover_multi_source(
    db: Session,
    *,
    country_market: str,
    target_industry: str,
    my_product: str,
    target_count: int,
    sources: list[str],
) -> tuple[list[DiscoveredBusiness], bool, list[str]]:
    """Run unified discovery across all selected sources.

    Returns (combined_businesses, is_demo, channel_warnings).
    Raises DiscoveryProviderError only if ALL selected discovery channels fail.
    """
    normalized = normalize_selected_sources(sources)
    disc_cfg = resolve_discovery_config(db)
    is_demo = disc_cfg.runtime_mode == "DEMO"
    llm_cfg = resolve_llm_config(db)
    web_search_key = resolve_web_search_api_key(db)

    if not is_demo:
        from b2b_core import policy
        policy.sources(normalized)
    alloc = _allocate_counts(normalized, target_count)
    combined: list[DiscoveredBusiness] = []
    warnings: list[str] = []
    errors: list[str] = []

    channel_offsets = {
        DiscoverySourceChannel.GOOGLE_MAPS.value: 0,
        DiscoverySourceChannel.YELLOW_PAGES.value: 15,
        DiscoverySourceChannel.INDUSTRY_ASSOCIATION.value: 28,
        DiscoverySourceChannel.TRADE_SHOW.value: 38,
    }

    for channel, ch_count in alloc.items():
        try:
            if channel == DiscoverySourceChannel.GOOGLE_MAPS.value:
                provider, _ = get_discovery_provider(db)
                items = provider.discover(
                    country_market=country_market,
                    target_industry=target_industry,
                    my_product=my_product,
                    target_count=ch_count,
                )
            elif channel in WEB_DIRECTORY_CHANNELS:
                if is_demo:
                    provider = DemoDiscoveryProvider(channel=channel, offset=channel_offsets.get(channel, 10))
                    # Add 1 intentional cross-source overlap when multiple channels run so dedup telemetry is realistic
                    items = provider.discover(
                        country_market=country_market,
                        target_industry=target_industry,
                        my_product=my_product,
                        target_count=ch_count,
                    )
                    if combined and len(alloc) > 1 and items:
                        # Inject a duplicate domain from channel 1 to exercise cross-source deduplication
                        first_with_web = next((b for b in combined if b.website_url), None)
                        if first_with_web is not None:
                            items.append(
                                DiscoveredBusiness(
                                    company_name=f"{first_with_web.company_name} (Listed)",
                                    category=first_with_web.category,
                                    country=first_with_web.country,
                                    website_url=first_with_web.website_url,
                                    source=f"demo_{channel}",
                                    lead_source=LeadSource.MANUAL.value,
                                    source_channel=channel,
                                    source_detail=items[0].source_detail,
                                )
                            )
                else:
                    provider = WebDirectoryDiscoveryProvider(
                        channel=channel,
                        search_api_key=web_search_key,
                        llm_api_key=llm_cfg.api_key,
                        llm_base_url=llm_cfg.base_url,
                        llm_model=llm_cfg.model,
                    )
                    items = provider.discover(
                        country_market=country_market,
                        target_industry=target_industry,
                        my_product=my_product,
                        target_count=ch_count,
                    )
            elif channel == DiscoverySourceChannel.BUYER_INTENT.value:
                provider = BuyerIntentDiscoveryProvider(
                    db, is_demo=is_demo, search_api_key=web_search_key
                )
                items = provider.discover(
                    country_market=country_market,
                    target_industry=target_industry,
                    my_product=my_product,
                    target_count=ch_count,
                )
            else:
                items = []

            combined.extend(items)
        except DiscoveryProviderError as exc:
            msg = f"[{CHANNEL_LABELS.get(channel, channel)}] {exc}"
            warnings.append(msg)
            errors.append(msg)
            logger.warning("Discovery channel %s failed: %s", channel, exc)
        except Exception as exc:  # noqa: BLE001
            msg = f"[{CHANNEL_LABELS.get(channel, channel)}] 采集异常：{exc}"
            warnings.append(msg)
            errors.append(msg)
            logger.warning("Discovery channel %s crashed: %s", channel, exc)

    if not combined and errors:
        raise DiscoveryProviderError("；".join(errors))

    return combined, is_demo, warnings


def persist_discovered_businesses(
    db: Session,
    *,
    task: AcquisitionTask,
    businesses: list[DiscoveredBusiness],
    is_demo: bool,
) -> tuple[list[Lead], int]:
    """Deduplicate by google_place_id, domain, or (name + phone) across sources & DB, then persist."""
    existing = db.execute(select(Lead).where(Lead.is_demo.is_(is_demo))).scalars().all()
    seen_place_ids: set[str] = {l.google_place_id for l in existing if l.google_place_id}
    seen_domains: set[str] = {
        d for l in existing if (d := normalize_website_domain(l.website_url)) is not None
    }
    seen_name_phones: set[tuple[str, str]] = {
        (l.company_name.strip().lower(), p)
        for l in existing
        if (p := normalize_phone(l.phone)) is not None
    }

    created_leads: list[Lead] = []
    skipped_duplicates = 0

    for biz in businesses:
        name_clean = biz.company_name.strip()
        if not name_clean:
            continue

        norm_domain = normalize_website_domain(biz.website_url)
        norm_phone = normalize_phone(biz.phone)
        name_phone_key = (name_clean.lower(), norm_phone) if norm_phone else None

        if (
            (biz.google_place_id and biz.google_place_id in seen_place_ids)
            or (norm_domain and norm_domain in seen_domains)
            or (name_phone_key and name_phone_key in seen_name_phones)
        ):
            skipped_duplicates += 1
            continue

        tz_name = resolve_timezone(
            latitude=biz.latitude,
            longitude=biz.longitude,
            country=biz.country,
            address=biz.address,
        )
        phone_e164 = normalize_phone_e164(
            biz.phone,
            country=biz.country,
            timezone=tz_name,
            address=biz.address,
        )
        first_email = biz.emails[0].strip().lower() if biz.emails else None

        lead = Lead(
            company_name=name_clean,
            category=biz.category,
            country=biz.country or task.country_market,
            city=biz.city,
            address=biz.address,
            latitude=biz.latitude,
            longitude=biz.longitude,
            timezone=tz_name,
            phone=biz.phone,
            phone_e164=phone_e164,
            website_url=biz.website_url,
            google_maps_url=biz.google_maps_url,
            google_place_id=biz.google_place_id,
            rating=biz.rating,
            review_count=biz.review_count,
            source=biz.source,
            lead_source=biz.lead_source,
            source_channel=biz.source_channel,
            status=LeadStatus.SCRAPED.value,
            primary_email=first_email,
            task_id=task.id,
            is_demo=is_demo,
            customer_type=biz.customer_type_hint,
            source_detail=biz.source_detail,
            notes=biz.notes,
            research_status="PENDING",
            research_error=None,
        )
        db.add(lead)
        db.flush()

        # Link promoted IntentSignal if discovered from buyer_intent
        if biz.intent_signal_id is not None:
            sig = db.get(IntentSignal, biz.intent_signal_id)
            if sig is not None:
                sig.promoted_lead_id = lead.id
                sig.status = IntentSignalStatus.PROMOTED.value

        if biz.google_place_id:
            seen_place_ids.add(biz.google_place_id)
        if norm_domain:
            seen_domains.add(norm_domain)
        if name_phone_key:
            seen_name_phones.add(name_phone_key)

        created_leads.append(lead)

    task.discovered_count = len(created_leads)
    task.deduped_count = skipped_duplicates
    db.commit()
    return created_leads, skipped_duplicates
