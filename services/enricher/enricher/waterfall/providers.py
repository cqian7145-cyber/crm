"""BYOK cost-ordered waterfall providers:
- Tier 0 (FREE): WebsiteTeamProvider (scans /team, /about, /leadership, /people, /impressum)
- Tier 1 (PER_REQUEST): HunterProvider
- Tier 2 (PER_VERIFIED_HIT): ApolloProvider
- Tier 3 (PER_VERIFIED_HIT): ProspeoProvider
- Custom BYOK provider adapter
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urljoin

import httpx

from b2b_core.enums import ContactRoleCategory
from enricher.waterfall.base import (
    BaseContactProvider,
    ContactCandidate,
    ProviderLookupResult,
    classify_role_category,
    is_role_email,
    sort_candidates_by_role,
)

TEAM_SUBPATHS = ("/team", "/about", "/leadership", "/people", "/impressum")
EMAIL_RE = re.compile(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}")
NAME_TITLE_RE = re.compile(
    r"([A-Z][a-z]{1,20}\s+[A-Z][a-z]{1,24})\s*[,|\-–—:]\s*"
    r"((?:Head of |VP of |Director of |Chief )?(?:Purchasing|Procurement|Supply Chain|Buying|Buyer|Category|Managing Director|Owner|Operations|Sourcing)[^<\n|]{0,45})",
    re.IGNORECASE,
)


def _match_target_titles(title: str | None, target_titles: list[str]) -> bool:
    if not title:
        return False
    low = title.lower()
    if classify_role_category(title) in (
        ContactRoleCategory.PROCUREMENT.value,
        ContactRoleCategory.OWNER_EXEC.value,
        ContactRoleCategory.OPERATIONS.value,
    ):
        return True
    return any(t.lower() in low for t in target_titles if t)


class WebsiteTeamProvider(BaseContactProvider):
    """Tier 0 ($0.00 FREE): Extract decision-makers from company /team, /about, /leadership, /people, /impressum."""

    provider_key = "website_team_crawl"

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
        if mock_mode:
            return self._mock_lookup(domain=domain, company_name=company_name)

        root = website_url or f"https://{domain}"
        if "://" not in root:
            root = f"https://{root}"

        candidates: list[ContactCandidate] = []
        visited: list[str] = []
        seen_names: set[str] = set()

        try:
            with httpx.Client(timeout=float(timeout_sec), follow_redirects=True) as client:
                for path in TEAM_SUBPATHS:
                    url = urljoin(root.rstrip("/") + "/", path.lstrip("/"))
                    try:
                        resp = client.get(url, headers={"User-Agent": "B2B-CRM-Enricher/3.1"})
                        if resp.status_code >= 400 or not resp.text:
                            continue
                        visited.append(url)
                        text = re.sub(r"<[^>]+>", " ", resp.text)
                        text = re.sub(r"\s+", " ", text)

                        # Direct non-role emails on the same domain
                        page_emails = [
                            e.lower()
                            for e in EMAIL_RE.findall(text)
                            if e.lower().endswith(f"@{domain}") and not is_role_email(e)
                        ]

                        for m in NAME_TITLE_RE.finditer(text):
                            full_name = m.group(1).strip()
                            title = m.group(2).strip(" .,-|")
                            if full_name.lower() in seen_names:
                                continue
                            if not _match_target_titles(title, target_titles):
                                continue
                            seen_names.add(full_name.lower())
                            first_lower = full_name.split()[0].lower()
                            matched_email = next(
                                (e for e in page_emails if first_lower in e.split("@")[0]),
                                None,
                            )
                            candidates.append(
                                ContactCandidate(
                                    full_name=full_name,
                                    job_title=title,
                                    email=matched_email,
                                    confidence_score=0.85 if matched_email else 0.65,
                                    source_detail=f"team_page:{path}",
                                )
                            )
                    except httpx.HTTPError:
                        continue
        except Exception as exc:
            return ProviderLookupResult(error=str(exc), raw_summary={"visited_urls": visited})

        return ProviderLookupResult(
            candidates=sort_candidates_by_role(candidates),
            raw_summary={"visited_urls": visited, "candidates_found": len(candidates)},
        )

    def _mock_lookup(self, *, domain: str, company_name: str) -> ProviderLookupResult:
        low = domain.lower()
        if "tier0hit" in low:
            # Name found on /team without explicit email -> orchestrator probes catch-all then guesses first.last@
            return ProviderLookupResult(
                candidates=[
                    ContactCandidate(
                        full_name="Sarah Chen",
                        job_title="Purchasing Manager",
                        email=None,
                        confidence_score=0.88,
                        source_detail="mock:/team",
                    )
                ],
                raw_summary={"mock": True, "scanned_paths": list(TEAM_SUBPATHS), "matched_page": "/team"},
            )
        if "catchall" in low:
            # Name-only hit on catch-all domain -> orchestrator MUST detect catch-all and SKIP prefix guessing!
            return ProviderLookupResult(
                candidates=[
                    ContactCandidate(
                        full_name="David Miller",
                        job_title="Head of Supply Chain",
                        email=None,
                        confidence_score=0.82,
                        source_detail="mock:/leadership",
                    )
                ],
                raw_summary={"mock": True, "scanned_paths": list(TEAM_SUBPATHS), "matched_page": "/leadership"},
            )
        # waterfall, prospeohit, nomatch, or generic domain -> Tier 0 misses cleanly
        return ProviderLookupResult(
            candidates=[],
            raw_summary={"mock": True, "scanned_paths": list(TEAM_SUBPATHS), "candidates_found": 0},
        )


class HunterProvider(BaseContactProvider):
    """Tier 1 ($0.0100 PER_REQUEST): Hunter.io Domain Search BYOK adapter."""

    provider_key = "hunter"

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
        if mock_mode:
            return self._mock_lookup(domain=domain)

        endpoint = (base_url or "https://api.hunter.io/v2").rstrip("/") + "/domain-search"
        try:
            with httpx.Client(timeout=float(timeout_sec)) as client:
                resp = client.get(
                    endpoint,
                    params={"domain": domain, "api_key": api_key, "limit": 10},
                )
                resp.raise_for_status()
                payload = resp.json()
        except Exception as exc:
            return ProviderLookupResult(error=str(exc), raw_summary={"provider": "hunter"})

        emails_data = (payload.get("data") or {}).get("emails") or []
        candidates: list[ContactCandidate] = []
        for row in emails_data:
            email = (row.get("value") or "").strip().lower()
            if not email or is_role_email(email):
                continue
            first = (row.get("first_name") or "").strip()
            last = (row.get("last_name") or "").strip()
            full_name = f"{first} {last}".strip() or email.split("@")[0].replace(".", " ").title()
            title = (row.get("position") or "").strip() or None
            candidates.append(
                ContactCandidate(
                    full_name=full_name,
                    first_name=first or None,
                    job_title=title,
                    email=email,
                    linkedin_url=row.get("linkedin"),
                    confidence_score=(float(row.get("confidence") or 0) / 100.0) if row.get("confidence") else 0.7,
                    source_detail="hunter:domain-search",
                )
            )

        return ProviderLookupResult(
            candidates=sort_candidates_by_role(candidates),
            raw_summary={"provider": "hunter", "raw_count": len(emails_data)},
        )

    def _mock_lookup(self, *, domain: str) -> ProviderLookupResult:
        low = domain.lower()
        if "waterfall" in low:
            # Returns a catch-all/unverifiable address so Go verifier rejects it -> falls through to Apollo!
            return ProviderLookupResult(
                candidates=[
                    ContactCandidate(
                        full_name="Mark Evans",
                        job_title="Buyer",
                        email=f"catchall-buyer@{domain}",
                        confidence_score=0.72,
                        source_detail="mock:hunter",
                    )
                ],
                raw_summary={"mock": True, "provider": "hunter", "note": "returns_catchall_for_verifier_reject"},
            )
        if "catchall" in low:
            return ProviderLookupResult(
                candidates=[
                    ContactCandidate(
                        full_name="David Miller",
                        job_title="Head of Supply Chain",
                        email=f"david.miller@{domain}",
                        confidence_score=0.75,
                        source_detail="mock:hunter",
                    )
                ],
                raw_summary={"mock": True, "provider": "hunter"},
            )
        if "nomatch" in low or "prospeohit" in low:
            return ProviderLookupResult(candidates=[], raw_summary={"mock": True, "provider": "hunter", "hits": 0})
        # Realistic demo fallback for normal sample domains (e.g. Gosom imports)
        return ProviderLookupResult(
            candidates=[
                ContactCandidate(
                    full_name="Alex Morgan",
                    job_title="Purchasing Manager",
                    email=f"alex.morgan@{domain}",
                    confidence_score=0.91,
                    source_detail="mock:hunter",
                )
            ],
            raw_summary={"mock": True, "provider": "hunter", "hits": 1},
        )


class ApolloProvider(BaseContactProvider):
    """Tier 2 ($0.0250 PER_VERIFIED_HIT): Apollo.io People Search/Match BYOK adapter."""

    provider_key = "apollo"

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
        if mock_mode:
            return self._mock_lookup(domain=domain)

        endpoint = (base_url or "https://api.apollo.io/api/v1").rstrip("/") + "/mixed_people/search"
        try:
            with httpx.Client(timeout=float(timeout_sec)) as client:
                resp = client.post(
                    endpoint,
                    headers={"X-Api-Key": api_key or "", "Content-Type": "application/json"},
                    json={
                        "q_organization_domains": domain,
                        "person_titles": target_titles,
                        "page": 1,
                        "per_page": 5,
                    },
                )
                resp.raise_for_status()
                payload = resp.json()
        except Exception as exc:
            return ProviderLookupResult(error=str(exc), raw_summary={"provider": "apollo"})

        people = payload.get("people") or []
        candidates: list[ContactCandidate] = []
        for p in people:
            email = (p.get("email") or "").strip().lower()
            if not email or is_role_email(email):
                continue
            full_name = (p.get("name") or f"{p.get('first_name') or ''} {p.get('last_name') or ''}").strip()
            candidates.append(
                ContactCandidate(
                    full_name=full_name or email.split("@")[0].title(),
                    first_name=p.get("first_name"),
                    job_title=p.get("title"),
                    email=email,
                    linkedin_url=p.get("linkedin_url"),
                    confidence_score=0.90,
                    source_detail="apollo:mixed_people",
                )
            )
        return ProviderLookupResult(
            candidates=sort_candidates_by_role(candidates),
            raw_summary={"provider": "apollo", "raw_count": len(people)},
        )

    def _mock_lookup(self, *, domain: str) -> ProviderLookupResult:
        low = domain.lower()
        if "waterfall" in low:
            return ProviderLookupResult(
                candidates=[
                    ContactCandidate(
                        full_name="Michael Brooks",
                        job_title="Purchasing Manager",
                        email=f"michael.brooks@{domain}",
                        linkedin_url=f"https://linkedin.com/in/michael-brooks-{low.split('.')[0]}",
                        confidence_score=0.94,
                        source_detail="mock:apollo",
                    )
                ],
                raw_summary={"mock": True, "provider": "apollo", "hits": 1},
            )
        if "catchall" in low:
            return ProviderLookupResult(
                candidates=[
                    ContactCandidate(
                        full_name="Rachel Green",
                        job_title="Procurement Director",
                        email=f"rachel.green@{domain}",
                        confidence_score=0.89,
                        source_detail="mock:apollo",
                    )
                ],
                raw_summary={"mock": True, "provider": "apollo"},
            )
        if "nomatch" in low or "prospeohit" in low:
            return ProviderLookupResult(candidates=[], raw_summary={"mock": True, "provider": "apollo", "hits": 0})
        return ProviderLookupResult(
            candidates=[
                ContactCandidate(
                    full_name="Jordan Taylor",
                    job_title="Procurement Director",
                    email=f"jordan.taylor@{domain}",
                    confidence_score=0.92,
                    source_detail="mock:apollo",
                )
            ],
            raw_summary={"mock": True, "provider": "apollo", "hits": 1},
        )


class ProspeoProvider(BaseContactProvider):
    """Tier 3 ($0.0400 PER_VERIFIED_HIT): Prospeo Domain Search BYOK adapter."""

    provider_key = "prospeo"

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
        if mock_mode:
            return self._mock_lookup(domain=domain)

        endpoint = (base_url or "https://api.prospeo.io").rstrip("/") + "/domain-search"
        try:
            with httpx.Client(timeout=float(timeout_sec)) as client:
                resp = client.post(
                    endpoint,
                    headers={"X-KEY": api_key or "", "Content-Type": "application/json"},
                    json={"company": domain, "limit": 10},
                )
                resp.raise_for_status()
                payload = resp.json()
        except Exception as exc:
            return ProviderLookupResult(error=str(exc), raw_summary={"provider": "prospeo"})

        email_list = ((payload.get("response") or {}).get("email_list")) or []
        candidates: list[ContactCandidate] = []
        for item in email_list:
            email = (item.get("email") or "").strip().lower()
            if not email or is_role_email(email):
                continue
            first = (item.get("first_name") or "").strip()
            last = (item.get("last_name") or "").strip()
            full_name = f"{first} {last}".strip() or email.split("@")[0].title()
            candidates.append(
                ContactCandidate(
                    full_name=full_name,
                    first_name=first or None,
                    job_title=item.get("position"),
                    email=email,
                    linkedin_url=item.get("linkedin"),
                    confidence_score=0.93,
                    source_detail="prospeo:domain-search",
                )
            )
        return ProviderLookupResult(
            candidates=sort_candidates_by_role(candidates),
            raw_summary={"provider": "prospeo", "raw_count": len(email_list)},
        )

    def _mock_lookup(self, *, domain: str) -> ProviderLookupResult:
        low = domain.lower()
        if "nomatch" in low:
            return ProviderLookupResult(candidates=[], raw_summary={"mock": True, "provider": "prospeo", "hits": 0})
        if "catchall" in low:
            return ProviderLookupResult(
                candidates=[
                    ContactCandidate(
                        full_name="Elena Rostova",
                        job_title="Procurement Director",
                        email=f"elena.rostova@{domain}",
                        confidence_score=0.91,
                        source_detail="mock:prospeo",
                    )
                ],
                raw_summary={"mock": True, "provider": "prospeo"},
            )
        return ProviderLookupResult(
            candidates=[
                ContactCandidate(
                    full_name="Elena Rostova",
                    job_title="Procurement Director",
                    email=f"elena.rostova@{domain}",
                    linkedin_url=f"https://linkedin.com/in/elena-rostova-{low.split('.')[0]}",
                    confidence_score=0.95,
                    source_detail="mock:prospeo",
                )
            ],
            raw_summary={"mock": True, "provider": "prospeo", "hits": 1},
        )


class CustomBYOKProvider(BaseContactProvider):
    """Generic custom BYOK JSON endpoint adapter."""

    provider_key = "custom_byok"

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
        if mock_mode or not base_url:
            return ProviderLookupResult(candidates=[], raw_summary={"mock": mock_mode, "provider": "custom_byok"})
        try:
            with httpx.Client(timeout=float(timeout_sec)) as client:
                resp = client.post(
                    base_url,
                    headers={"Authorization": f"Bearer {api_key or ''}"},
                    json={"domain": domain, "company_name": company_name, "target_titles": target_titles},
                )
                resp.raise_for_status()
                payload: dict[str, Any] = resp.json()
        except Exception as exc:
            return ProviderLookupResult(error=str(exc), raw_summary={"provider": "custom_byok"})

        candidates: list[ContactCandidate] = []
        for row in payload.get("contacts") or []:
            email = (row.get("email") or "").strip().lower()
            if not email or is_role_email(email):
                continue
            candidates.append(
                ContactCandidate(
                    full_name=row.get("full_name") or email.split("@")[0].title(),
                    job_title=row.get("job_title"),
                    email=email,
                    linkedin_url=row.get("linkedin_url"),
                    confidence_score=float(row.get("confidence_score") or 0.8),
                    source_detail="custom_byok",
                )
            )
        return ProviderLookupResult(
            candidates=sort_candidates_by_role(candidates),
            raw_summary={"provider": "custom_byok", "raw_count": len(candidates)},
        )


PROVIDER_REGISTRY: dict[str, BaseContactProvider] = {
    "website_team_crawl": WebsiteTeamProvider(),
    "hunter": HunterProvider(),
    "apollo": ApolloProvider(),
    "prospeo": ProspeoProvider(),
    "custom_byok": CustomBYOKProvider(),
}


def get_provider_adapter(provider_key: str) -> BaseContactProvider:
    return PROVIDER_REGISTRY.get(provider_key) or CustomBYOKProvider()
