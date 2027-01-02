"""Read-only connectors. Preserve the observed role and source, never imply consent."""

import os
from datetime import datetime
from typing import Literal

import httpx
from b2b_core import policy
from pydantic import Field

from .research import Form, Observation, Product, domain, identity, norm
from .store import digest, now, require

DATASETS = {
    "sg_acra": "d_3f960c10fed6145404ca7b821f263b87",
    "sg_gebiz": "d_acde1106003906a75c3fa052592f2fcb",
}
NAMES = {
    "sg_acra": "ACRA · 在册企业",
    "sg_gebiz": "GeBIZ · 历史授标",
    "serper_places": "Serper · 地点搜索",
}
MARKETS = {"SG": "Singapore", "MY": "Malaysia", "HK": "Hong Kong"}


class Search(Form):
    source: Literal["sg_acra", "sg_gebiz", "serper_places"]
    market: Literal["SG", "MY", "HK"]
    keyword: str = Field(min_length=2, max_length=80, pattern=r"^[^\x00-\x1f]+$")
    product: Product
    limit: int = Field(default=10, ge=1, le=30)
    daily: bool = False


def grant(workspace, source):
    require(
        workspace in os.getenv("BUYER_DISCOVERY_WORKSPACES", "").split(",")
        or (
            policy.enabled("STUDIO_MODE")
            and os.getenv("BUYER_DISCOVERY_WORKSPACES") == "*"
        ),
        "未启用此工作区的真实研究，请配置 BUYER_DISCOVERY_WORKSPACES",
        403,
    )
    require(not policy.enabled("CRM_KILL_SWITCH"), "全局暂停中", 403)
    try:
        ref = policy.sources([source])[source]["reference"]
    except policy.PolicyDenied:
        require(False, f"请配置或续期 CRM_SOURCE_GRANTS 中的 {source}", 403)
    if source == "serper_places":
        require(os.getenv("SERPER_API_KEY"), "缺少 SERPER_API_KEY", 403)
    return ref


def validate(s, spec):
    s.admin()
    require(
        spec.market in spec.product.markets
        and (
            not spec.product.capacity
            or not spec.product.moq
            or spec.product.capacity >= spec.product.moq
        ),
        "请确认可交付市场、起订量和供货量",
        422,
    )
    require(
        spec.market == "SG" or spec.source not in DATASETS, "该来源只支持新加坡", 422
    )
    require(
        spec.market != "HK" or os.getenv("BUYER_EXPANSION") == "1",
        "尚未启用香港市场",
        403,
    )
    require("\\u0000" not in spec.model_dump_json(), "无效字符", 422)
    return grant(s.m.workspace, spec.source)


def download(spec, page):
    with httpx.Client(timeout=10, trust_env=False, follow_redirects=False) as client:
        if spec.source in DATASETS:
            params = dict(
                resource_id=DATASETS[spec.source],
                q=spec.keyword,
                limit=50,
                offset=50 * page,
            )
            key = os.getenv("DATA_GOV_SG_KEY")
            result = client.get(
                "https://data.gov.sg/api/action/datastore_search",
                params=params,
                headers={"x-api-key": key} if key else {},
            )
            result.raise_for_status()
            payload = result.json()
            records = payload["result"]["records"]
        else:
            result = client.post(
                "https://google.serper.dev/places",
                headers={"X-API-KEY": os.environ["SERPER_API_KEY"]},
                json={
                    "q": spec.keyword + " " + MARKETS[spec.market],
                    "gl": spec.market.lower(),
                    "page": page + 1,
                },
            )
            result.raise_for_status()
            records = result.json()["places"]
    if not isinstance(records, list) or any(not isinstance(r, dict) for r in records):
        raise ValueError("Source contract changed")
    return records


def normalize(spec, raw):
    def field(key):
        return " ".join(str(raw.get(key) or "").replace("\x00", "").split())[:500]

    extra = {}
    src = spec.source
    if src in DATASETS:
        extra["reference_url"] = f"https://data.gov.sg/datasets/{DATASETS[src]}/view"
    if src == "sg_acra":
        if norm(field("uen_status_desc")) != "registered" or not field("uen"):
            return None
        if norm(spec.keyword) not in norm(field("entity_name") + " " + field("uen")):
            return None
        extra["entity_type"] = field("entity_type_desc")
        obs = Observation(
            name=field("entity_name"),
            observed=now().date(),
            registration=field("uen"),
            address=(field("reg_street_name") + " " + field("reg_postal_code")).strip(),
        )
    elif src == "sg_gebiz":
        if (
            not norm(field("tender_detail_status")).startswith("awarded")
            or not field("tender_no")
            or not field("supplier_name")
            or "no supplier" in norm(field("supplier_name"))
        ):
            return None
        if norm(spec.keyword) not in norm(
            field("tender_description") + " " + field("agency")
        ):
            return None
        extra.update(
            description=field("tender_description"), amount_sgd=field("awarded_amt")
        )
        obs = Observation(
            name=field("agency"),
            observed=datetime.strptime(field("award_date"), "%d/%m/%Y").date(),
            supplier=field("supplier_name"),
            trade_ref=field("tender_no"),
        )
    else:
        site = field("website")
        if not field("address"):
            return None
        obs = Observation(
            name=field("title"),
            observed=now().date(),
            url=site if domain(site) else "",
            address=field("address"),
            category=field("type"),
        )
        extra["place_id"] = field("placeId") or field("cid")
    if obs.observed > now().date():
        return None
    row = dict(
        **obs.model_dump(mode="json"),
        market=spec.market,
        source=NAMES[src],
        kind=src,
        **extra,
    )
    key = (
        digest("sg_gebiz", norm(obs.name))
        if src == "sg_gebiz"
        else identity(spec.market, row, src)
    )
    return key, row


def signature(key, row):
    # Fetch day is not a new fact. Award dates are material.
    return digest(
        key,
        {k: v for k, v in row.items() if k != "observed" or row["kind"] == "sg_gebiz"},
    )


def scan(spec, page, seen):
    raw = download(spec, page)
    rows, invalid, repeated, consumed = [], 0, 0, 0
    for record in raw:
        consumed += 1
        try:
            pair = normalize(spec, record)
        except (ValueError, TypeError):
            pair = None
        if not pair:
            invalid += 1
            continue
        sig = signature(*pair)
        if sig in seen:
            repeated += 1
            continue
        rows.append(pair)
        seen.add(sig)
        if len(rows) == spec.limit:
            break
    more = consumed < len(raw)
    # Revisit unfinished pages, then cycle back to page one for updates.
    last = 9 if spec.source in DATASETS else 2
    full = len(raw) >= (50 if spec.source in DATASETS else 10)
    cursor = page if more else page + 1 if full and page < last else 0
    return rows, dict(
        scanned=consumed, filtered=invalid, repeated=repeated, cursor=cursor
    )
