"""DiscoveryProvider abstraction & concrete adapters (Demo, Serper Places, Google Places, Gosom)."""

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

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from b2b_core.config import get_settings
from b2b_core.enums import DiscoveryProviderType, LeadSource, LeadStatus
from b2b_core.models import AcquisitionTask, Lead
from b2b_core.system_settings import resolve_discovery_config
from api.geo import resolve_timezone
from api.gosom_importer import normalize_phone, normalize_website_domain
from wa_channel.phone import normalize_phone_e164

logger = logging.getLogger(__name__)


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
    source_detail: str = "Google Maps"
    emails: list[str] = field(default_factory=list)
    customer_type_hint: str | None = None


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


# ---------------------------------------------------------------------------
# 1. DemoDiscoveryProvider (when runtime_mode == DEMO)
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
    },
    "usa": {
        "country": "USA",
        "cities": ["Austin", "Los Angeles", "Miami", "New York", "Chicago", "Dallas", "Seattle"],
        "streets": ["Sunset Blvd", "Congress Ave", "Brickell Ave", "Madison Ave", "Wabash Ave", "Commerce St"],
        "phone_prefix": "+1 310 555 ",
        "lat": 34.0522,
        "lng": -118.2437,
        "tld": "example.com",
    },
    "germany": {
        "country": "Germany",
        "cities": ["Munich", "Berlin", "Hamburg", "Frankfurt", "Cologne", "Dusseldorf"],
        "streets": ["Maximilianstrasse", "Kurfuerstendamm", "Mönckebergstrasse", "Zeil", "Schildergasse"],
        "phone_prefix": "+49 30 8",
        "lat": 52.5200,
        "lng": 13.4050,
        "tld": "example.de",
    },
    "uk": {
        "country": "United Kingdom",
        "cities": ["London", "Manchester", "Birmingham", "Leeds", "Bristol"],
        "streets": ["Oxford Street", "King Street", "New Street", "Briggate", "Clifton Road"],
        "phone_prefix": "+44 20 7946 ",
        "lat": 51.5072,
        "lng": -0.1276,
        "tld": "example.com",
    },
    "australia": {
        "country": "Australia",
        "cities": ["Sydney", "Melbourne", "Brisbane", "Perth", "Adelaide"],
        "streets": ["George Street", "Collins Street", "Queen Street", "St Georges Terrace"],
        "phone_prefix": "+61 2 9",
        "lat": -33.8688,
        "lng": 151.2093,
        "tld": "example.com.au",
    },
    "uae": {
        "country": "UAE",
        "cities": ["Dubai", "Abu Dhabi", "Sharjah"],
        "streets": ["Sheikh Zayed Road", "Jumeirah Beach Road", "Al Maryah Island"],
        "phone_prefix": "+971 4 3",
        "lat": 25.2048,
        "lng": 55.2708,
        "tld": "example.com",
    },
}

BRAND_PREFIXES = [
    "Luxe", "Aura", "Velvet", "Verve", "Apex", "Prime", "Nordic", "Harbor", "Solis", "Crown",
    "Meridian", "Opal", "Atelier", "Bespoke", "Prism", "Zenith", "Vanguard", "Saffron", "Nova",
    "C Crest", "Kinetix", "PureLine", "Belle", "Midas", "Pacific", "Sterling", "Summit", "Cora",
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


class DemoDiscoveryProvider(DiscoveryProvider):
    """Generates scenario-tailored demo businesses (with is_demo=true) for zero-cost testing."""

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
        seed_hex = hashlib.sha1(f"{country_market}|{target_industry}|{my_product}".encode()).hexdigest()[:6]

        results: list[DiscoveredBusiness] = []
        for idx in range(count):
            prefix = BRAND_PREFIXES[idx % len(BRAND_PREFIXES)]
            if idx >= len(BRAND_PREFIXES):
                prefix = f"{prefix} {idx // len(BRAND_PREFIXES) + 1}"
            suffix, category, ctype_hint = archetypes[idx % len(archetypes)]
            city = profile["cities"][idx % len(profile["cities"])]
            street = profile["streets"][idx % len(profile["streets"])]
            company_name = f"{prefix} {suffix}"

            slug = re.sub(r"[^a-z0-9]+", "-", f"{prefix}-{suffix}".lower()).strip("-")[:32]
            # Mix realistic email / domain patterns:
            # - ~70% normal valid corporate domains
            # - ~15% catch-all domains (so Go verifier flags catch_all transparently!)
            # - ~10% invalid/unreachable email test case
            # - ~5% no website (tests graceful Google Maps fallback!)
            mod = idx % 10
            if mod == 9:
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
                local_part = "procurement" if ctype_hint in ("批发经销商", "进口贸易商", "连锁门店", "美甲连锁店") else "hello"
                emails = [f"{local_part}@{domain}"]

            phone_num = f"{profile['phone_prefix']}{1000 + idx * 17:04d}"
            rating = round(4.1 + ((idx * 7) % 9) * 0.1, 1)
            reviews = 24 + ((idx * 37) % 240)
            lat = profile["lat"] + ((idx % 7) - 3) * 0.012
            lng = profile["lng"] + ((idx % 5) - 2) * 0.015

            results.append(
                DiscoveredBusiness(
                    company_name=company_name,
                    category=category,
                    country=profile["country"],
                    city=city,
                    address=f"{10 + idx * 3} {street}, {city}, {profile['country']}",
                    phone=phone_num,
                    website_url=website_url,
                    google_maps_url=f"https://maps.google.com/?cid=demo-{seed_hex}-{idx + 1}",
                    google_place_id=f"demo-place-{seed_hex}-{idx + 1}-{uuid.uuid4().hex[:6]}",
                    rating=rating,
                    review_count=reviews,
                    latitude=lat,
                    longitude=lng,
                    source="demo_gmaps",
                    source_detail=f"Google Maps (演示) · {profile['country']}",
                    emails=emails,
                    customer_type_hint=ctype_hint,
                )
            )
        return results


# ---------------------------------------------------------------------------
# 2. SerperPlacesProvider (LIVE fast channel)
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
                                source_detail=f"Serper Places · {country_market.strip()}",
                            )
                        )
                        if len(collected) >= target_count:
                            break
        return collected


# ---------------------------------------------------------------------------
# 3. GooglePlacesProvider (LIVE fast channel — Places API New)
# ---------------------------------------------------------------------------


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
                                source_detail=f"Google Maps · {country_market.strip()}",
                            )
                        )
                        if len(collected) >= target_count:
                            break
                    next_token = payload.get("nextPageToken")
                    if not next_token:
                        break
        return collected


# ---------------------------------------------------------------------------
# 4. GosomRunnerProvider (LIVE free local binary or sidecar HTTP)
# ---------------------------------------------------------------------------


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

        # Option A: HTTP sidecar service
        if self.sidecar_url:
            try:
                with httpx.Client(timeout=self.timeout_seconds) as client:
                    resp = client.post(
                        f"{self.sidecar_url.rstrip('/')}/api/v1/jobs",
                        json={"keywords": queries, "depth": 2, "email": True},
                    )
                    resp.raise_for_status()
                    text = resp.text
                    return _parse_gosom_output(text, country_market, target_industry)[:target_count]
            except Exception as exc:  # noqa: BLE001
                raise DiscoveryProviderError(
                    f"Gosom Sidecar ({self.sidecar_url}) 调用失败：{exc}。请确认 sidecar 已启动或改用 Serper Places。"
                ) from exc

        # Option B: Local binary subprocess with timeout protection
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


def get_discovery_provider(db: Session) -> tuple[DiscoveryProvider, bool]:
    """Return (provider_instance, is_demo) based on persisted system_settings."""
    cfg = resolve_discovery_config(db)
    if cfg.runtime_mode == "DEMO":
        return DemoDiscoveryProvider(), True

    if cfg.provider == DiscoveryProviderType.SERPER_PLACES.value:
        return SerperPlacesProvider(api_key=cfg.api_key), False
    if cfg.provider == DiscoveryProviderType.GOOGLE_PLACES.value:
        return GooglePlacesProvider(api_key=cfg.api_key), False
    return GosomRunnerProvider(), False


def persist_discovered_businesses(
    db: Session,
    *,
    task: AcquisitionTask,
    businesses: list[DiscoveredBusiness],
    is_demo: bool,
) -> tuple[list[Lead], int]:
    """Deduplicate by domain, google_place_id, or (name + phone) and save leads linked to task."""
    existing = (
        db.execute(select(Lead).where(Lead.is_demo.is_(is_demo))).scalars().all()
    )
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
            lead_source=LeadSource.GOOGLE_MAPS.value,
            status=LeadStatus.SCRAPED.value,
            primary_email=first_email,
            task_id=task.id,
            is_demo=is_demo,
            customer_type=biz.customer_type_hint,
            source_detail=biz.source_detail,
        )
        db.add(lead)
        db.flush()

        if biz.google_place_id:
            seen_place_ids.add(biz.google_place_id)
        if norm_domain:
            seen_domains.add(norm_domain)
        if name_phone_key:
            seen_name_phones.add(name_phone_key)

        created_leads.append(lead)

    task.discovered_count = len(created_leads)
    db.commit()
    return created_leads, skipped_duplicates
