"""Base types, domain normalization, role ranking, and cache key helpers for V3.1 waterfall."""

from __future__ import annotations

import hashlib
import re
from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field
from decimal import Decimal
from typing import Any
from urllib.parse import urlparse

from b2b_core.enums import ContactRoleCategory

ROLE_PREFIXES: frozenset[str] = frozenset(
    {
        "info",
        "sales",
        "contact",
        "support",
        "admin",
        "hello",
        "office",
        "help",
        "billing",
        "orders",
        "enquiries",
        "inquiries",
        "service",
        "team",
        "marketing",
        "hr",
        "careers",
        "jobs",
        "noreply",
        "no-reply",
        "postmaster",
        "webmaster",
        "mail",
        "general",
        "reception",
        "customerservice",
        "customercare",
    }
)

FREE_WEBMAIL_DOMAINS: frozenset[str] = frozenset(
    {
        "gmail.com",
        "yahoo.com",
        "outlook.com",
        "hotmail.com",
        "icloud.com",
        "aol.com",
        "protonmail.com",
        "live.com",
        "msn.com",
        "qq.com",
        "163.com",
        "126.com",
    }
)

ROLE_CATEGORY_RANK: dict[str, int] = {
    ContactRoleCategory.PROCUREMENT.value: 0,
    ContactRoleCategory.OWNER_EXEC.value: 1,
    ContactRoleCategory.OPERATIONS.value: 2,
    ContactRoleCategory.SALES_MGMT.value: 3,
    ContactRoleCategory.GENERAL.value: 4,
}


def normalize_domain(website_url: str | None = None, email: str | None = None) -> str | None:
    """Extract lowercase root hostname without www/port/path; reject free webmail."""
    candidate = (website_url or "").strip()
    if candidate:
        if "://" not in candidate:
            candidate = f"https://{candidate}"
        parsed = urlparse(candidate)
        host = (parsed.netloc or parsed.path.split("/")[0]).strip().lower()
        host = host.split(":")[0].lstrip(".")
        if host.startswith("www."):
            host = host[4:]
        if "." in host and " " not in host and host not in FREE_WEBMAIL_DOMAINS:
            return host

    raw_email = (email or "").strip().lower()
    if "@" in raw_email:
        domain = raw_email.split("@", 1)[1].strip().lstrip(".")
        if domain.startswith("www."):
            domain = domain[4:]
        if "." in domain and " " not in domain and domain not in FREE_WEBMAIL_DOMAINS:
            return domain

    return None


def is_role_email(email: str | None) -> bool:
    if not email or "@" not in email:
        return False
    local = email.strip().lower().split("@", 1)[0]
    if local in ROLE_PREFIXES:
        return True
    cleaned = re.sub(r"[._-]+", "", local)
    return cleaned in ROLE_PREFIXES


def compute_cache_key(normalized_domain: str, provider_key: str, role_group: str = "buyer_exec") -> str:
    raw = f"{normalized_domain.strip().lower()}:{provider_key.strip().lower()}:{role_group.strip().lower()}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def classify_role_category(job_title: str | None) -> str:
    """Map job title to B2B decision-maker role category (PROCUREMENT > OWNER_EXEC > OPERATIONS)."""
    t = (job_title or "").strip().lower()
    if not t:
        return ContactRoleCategory.GENERAL.value
    if any(
        kw in t
        for kw in (
            "purchas",
            "procure",
            "buyer",
            "sourcing",
            "supply chain",
            "category manager",
            "merchandising",
            "vendor",
            "import",
        )
    ):
        return ContactRoleCategory.PROCUREMENT.value
    if any(
        kw in t
        for kw in (
            "owner",
            "founder",
            "ceo",
            "chief executive",
            "managing director",
            "president",
            "partner",
            "principal",
            "general manager",
            "director",
        )
    ):
        return ContactRoleCategory.OWNER_EXEC.value
    if any(kw in t for kw in ("operation", "logistics", "warehouse", "inventory", "plant", "coo")):
        return ContactRoleCategory.OPERATIONS.value
    if any(kw in t for kw in ("sales", "commercial", "business development", "account")):
        return ContactRoleCategory.SALES_MGMT.value
    return ContactRoleCategory.GENERAL.value


def split_first_name(full_name: str | None) -> str | None:
    parts = [p for p in (full_name or "").strip().split() if p]
    return parts[0] if parts else None


def build_email_patterns(full_name: str, domain: str) -> list[str]:
    """Generate up to 3 common corporate email permutations (first.last@, first@, f.last@)."""
    cleaned = re.sub(r"[^a-zA-Z\s-]", " ", full_name).strip().lower()
    parts = [p for p in re.split(r"[\s-]+", cleaned) if p]
    if not parts:
        return []
    first = parts[0]
    last = parts[-1] if len(parts) >= 2 else ""
    patterns: list[str] = []
    if last:
        patterns.append(f"{first}.{last}@{domain}")
        patterns.append(f"{first}@{domain}")
        patterns.append(f"{first[0]}.{last}@{domain}")
    else:
        patterns.append(f"{first}@{domain}")
    # Preserve order & deduplicate, max 3
    deduped: list[str] = []
    for p in patterns:
        if p not in deduped:
            deduped.append(p)
    return deduped[:3]


@dataclass
class ContactCandidate:
    full_name: str
    email: str | None = None
    first_name: str | None = None
    job_title: str | None = None
    role_category: str = ContactRoleCategory.GENERAL.value
    linkedin_url: str | None = None
    confidence_score: float | None = None
    source_detail: str | None = None

    def __post_init__(self) -> None:
        if not self.first_name and self.full_name:
            self.first_name = split_first_name(self.full_name)
        if self.job_title and self.role_category == ContactRoleCategory.GENERAL.value:
            self.role_category = classify_role_category(self.job_title)
        if self.email:
            self.email = self.email.strip().lower()


@dataclass
class ProviderLookupResult:
    candidates: list[ContactCandidate] = field(default_factory=list)
    raw_summary: dict[str, Any] = field(default_factory=dict)
    error: str | None = None


@dataclass
class WaterfallStepTrace:
    provider_key: str
    display_name: str
    billing_mode: str
    cache_hit: bool
    outcome: str
    billed_cost_usd: float
    returned_email: str | None = None
    returned_contact_name: str | None = None
    returned_title: str | None = None
    detail: str | None = None
    raw_summary: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class WaterfallRunResult:
    lead_id: str
    normalized_domain: str | None
    triggered: bool
    skip_reason: str | None
    matched: bool
    winning_provider: str | None = None
    matched_contact: dict[str, Any] | None = None
    total_billed_cost_usd: float = 0.0
    steps: list[WaterfallStepTrace] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "lead_id": self.lead_id,
            "normalized_domain": self.normalized_domain,
            "triggered": self.triggered,
            "skip_reason": self.skip_reason,
            "matched": self.matched,
            "winning_provider": self.winning_provider,
            "matched_contact": self.matched_contact,
            "total_billed_cost_usd": round(float(self.total_billed_cost_usd), 4),
            "steps": [s.to_dict() for s in self.steps],
        }


class BaseContactProvider(ABC):
    provider_key: str = ""

    @abstractmethod
    def lookup(
        self,
        *,
        domain: str,
        company_name: str,
        target_titles: list[str],
        api_key: str | None,
        base_url: str | None,
        timeout_sec: int,
        mock_mode: bool,
        website_url: str | None = None,
    ) -> ProviderLookupResult:
        """Return prioritized decision-maker candidates for a normalized domain."""
        raise NotImplementedError


def sort_candidates_by_role(candidates: list[ContactCandidate]) -> list[ContactCandidate]:
    return sorted(
        candidates,
        key=lambda c: (
            ROLE_CATEGORY_RANK.get(c.role_category, 99),
            -(c.confidence_score or 0.0),
        ),
    )


def decimal_to_float(val: Decimal | float | int | None) -> float:
    if val is None:
        return 0.0
    return float(val)
