"""Licensed CSV / first-party task adapter and reproducible fit rubric."""

import csv
import io
import os
import unicodedata
from datetime import date
from typing import Literal
from urllib.parse import urlsplit
from uuid import UUID

from b2b_core import policy
from b2b_core.models import AcquisitionTask, Lead
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select

from .store import digest, now, require

PACKS = {"SG": "新加坡 · 美甲", "MY": "马来西亚 · 美甲", "HK": "香港 · 美发美容"}


class Form(BaseModel):
    model_config = ConfigDict(
        extra="forbid", str_strip_whitespace=True, str_max_length=500
    )


class Product(Form):
    sku: str = Field(min_length=1)
    category: str = Field(min_length=1)
    spec: str = ""
    moq: int | None = Field(default=None, gt=0, le=10000000)
    capacity: int | None = Field(default=None, gt=0, le=10000000)
    cents: int | None = Field(default=None, gt=0, le=100000000)
    currency: Literal["USD", "SGD", "MYR", "HKD", "CNY"]
    markets: list[Literal["SG", "MY", "HK"]] = Field(min_length=1, max_length=3)


class Batch(Form):
    request_id: str = Field(min_length=8, max_length=64)
    market: Literal["SG", "MY", "HK"]
    source: str = Field(min_length=2, max_length=100)
    license_ref: str = Field(min_length=3)
    authorized: Literal[True]
    exportable: bool = False
    kind: Literal["csv", "trade", "legacy"] = "csv"
    legacy_task: UUID | None = None
    content: str = Field(default="", max_length=1000000)
    product: Product
    cost: int = Field(ge=0, le=100000000)
    budget: int = Field(ge=0, le=100000000)
    preview_hash: str = ""


class Observation(Form):
    name: str = Field(min_length=1, max_length=255)
    observed: date
    url: str = ""
    registration: str = ""
    address: str = ""
    email: str = Field(default="", pattern=r"^$|^[^\s@]+@[^\s@]+\.[^\s@]+$")
    category: str = ""
    role: Literal["importer", "distributor", "hq", "school", "store", "unknown"] = (
        "unknown"
    )
    outlets: int | None = Field(default=None, gt=0, le=100000)
    need: int | None = Field(default=None, gt=0, le=10000000)
    spec: str = ""
    intent: Literal["unknown", "inquiry", "sample", "positive"] = "unknown"
    trade_ref: str = ""
    supplier: str = ""


def norm(value):
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def domain(url):
    try:
        parts = urlsplit(url)
        if parts.scheme in ("http", "https") and parts.hostname and not parts.username:
            return parts.hostname.lower().removeprefix("www.")
    except ValueError:
        pass
    return ""


def identity(market, row, source):
    if row["registration"]:
        return digest(market, "registration", norm(row["registration"]))
    # A chain website alone is never sufficient to collapse independent outlets.
    address = norm(row["address"])
    site = domain(row["url"])
    return digest(
        market,
        "local",
        norm(row["name"]),
        address,
        site,
        "" if address and site else source,
        "" if address else norm(row["email"]),
    )


CATEGORY_ALIASES = {
    "SG": {
        "nail lamp": {"美甲灯", "uv nail lamp", "nail lamp"},
        "nail tools": {"美甲工具", "nail tools"},
    },
    "MY": {
        "nail lamp": {"美甲灯", "lampu kuku", "nail lamp"},
        "nail tools": {"美甲工具", "alat kuku", "nail tools"},
    },
    "HK": {
        "hair dryer": {"風筒", "吹風機", "hair dryer"},
        "hair brush": {"髮梳", "hair brush"},
    },
}


def category(market, name):
    term = norm(name)
    return next(
        (key for key, values in CATEGORY_ALIASES[market].items() if term in values),
        term,
    )


def assess(p, row):
    qty = row["need"]
    points = {
        "品类": 30
        if category(row["market"], p["category"])
        in {category(row["market"], label) for label in row["category"].split("|")}
        else 0,
        "角色": {
            "importer": 25,
            "distributor": 25,
            "hq": 22,
            "school": 15,
            "store": 5,
        }.get(row["role"], 0),
        "交付": 15 if row["market"] in p["markets"] else 0,
        "规模": 15 if (row["outlets"] or 0) >= 3 else 0,
        "规格与起订量": 15
        if p["spec"]
        and p["moq"]
        and p["capacity"]
        and norm(p["spec"]) == norm(row["spec"])
        and qty
        and p["moq"] <= qty <= p["capacity"]
        else 0,
    }
    if row.get("target_role"):
        points["角色"] = 25 if row["role"] == row["target_role"] else 0
    profile = row.get("profile")
    if profile:
        # Only an observed buyer category can earn category points.
        terms = {
            norm(t) for t in [*profile["terms"], *profile["aliases"], profile["name"]]
        }
        if terms.intersection(norm(v) for v in row["category"].split("|")):
            points["品类"] = 30
        points = {
            key: profile["weights"][key] if value else 0
            for key, value in points.items()
        }
    age = (now().date() - date.fromisoformat(row["observed"])).days
    complete = sum(
        bool(v)
        for v in [
            row["url"] or row["trade_ref"],
            row["category"],
            row["registration"] or row["address"],
            row["role"] != "unknown",
            qty and row["spec"],
        ]
    )
    confidence = round(
        complete / 5 * (1 if age <= 90 else 0.7 if age <= 365 else 0.35), 2
    )
    if row["kind"] == "legacy":
        confidence = min(confidence, 0.4)
    score = sum(points.values())
    return {
        "fit": score,
        "points": points,
        "confidence": confidence,
        "completeness": complete / 5,
        "intent": row["intent"],
        "priority": score >= 90 and confidence >= 0.8,
        "age": age,
        "rubric": profile["version"]
        if profile
        else "target-v2"
        if row.get("target_role")
        else "fit-v1",
    }


def licensed(task):
    if not task or task.is_demo or task.status not in ("COMPLETED", "PARTIAL_FAILED"):
        return False
    try:
        return task.source_policy == policy.sources(task.sources_json)
    except policy.PolicyDenied:
        return False


def legacy(s, b):
    s.admin()
    require(s.m.workspace == os.getenv("BUYER_LEGACY_WORKSPACE"), "未启用旧库导入", 403)
    task = s.db.get(AcquisitionTask, b.legacy_task) if b.legacy_task else None
    require(
        licensed(task) and not b.exportable,
        "只允许授权有效的已结束真实任务，旧库记录不能直接导出",
    )
    leads = s.db.scalars(
        select(Lead)
        .where(
            Lead.task_id == task.id,
            Lead.is_demo.is_(False),
            Lead.research_origin == "LIVE",
        )
        .order_by(Lead.id)
    ).all()
    aliases = {
        "SG": ["sg", "singapore", "新加坡"],
        "MY": ["my", "malaysia", "马来西亚"],
        "HK": ["hk", "hong kong", "香港"],
    }
    require(norm(task.country_market) in aliases[b.market], "请核对旧任务市场")
    return [
        {
            "crm_lead": str(l.id),
            "name": l.company_name,
            "observed": l.created_at.date(),
            "url": l.website_url or "",
            "address": l.address or "",
            "category": l.category or "",
        }
        for l in leads
    ]


def parse(s, b):
    if b.exportable:
        s.admin()
    require(
        r"\u0000" not in b.model_dump_json(),
        "输入包含无效字符",
        422,
    )
    require(b.cost <= b.budget, "超出本批预算")
    require(
        not b.product.capacity
        or not b.product.moq
        or b.product.capacity >= b.product.moq,
        "供货量低于起订量",
    )
    if b.market == "HK" or b.kind == "trade":
        require(os.getenv("BUYER_EXPANSION") == "1", "尚未启用扩展来源", 403)
    if b.kind == "legacy":
        raw = legacy(s, b)
    else:
        try:
            reader = csv.DictReader(
                io.StringIO(b.content.lstrip("\ufeff")), strict=True
            )
            headers = reader.fieldnames or []
            require(
                len(headers) == len(set(headers))
                and set(headers) <= set(Observation.model_fields)
                and {"name", "observed"} <= set(headers),
                "列名有误，请使用模板",
                422,
            )
            raw = []
            for r in reader:
                require(None not in r and len(raw) < 500, "列数不符或超过 500 行", 422)
                raw.append({k: v for k, v in r.items() if v})
        except csv.Error:
            raise HTTPException(422, "CSV 格式错误") from None
    require(0 < len(raw) <= 500, "需提供 1–500 条记录", 422)
    source = digest(b.source, b.license_ref, b.kind, b.exportable)
    rows = []
    for i, r in enumerate(raw, 2):
        try:
            crm = r.pop("crm_lead", None) if b.kind == "legacy" else None
            o = Observation.model_validate(r)
        except ValidationError as e:
            raise HTTPException(
                422, f"第 {i} 行有误，检查 {e.errors()[0]['loc'][0]}"
            ) from None
        require(o.observed <= now().date(), f"第 {i} 行日期晚于今天", 422)
        require(not o.url or domain(o.url), f"第 {i} 行网址无效", 422)
        require(
            crm or o.registration or o.address or (o.email and o.url),
            f"第 {i} 行缺少注册号、地址或网站与邮箱组合",
            422,
        )
        require(not o.supplier or b.kind == "trade", "供应商关系需使用贸易记录", 422)
        if b.kind == "trade":
            require(
                o.trade_ref and o.role in ("importer", "distributor"),
                f"第 {i} 行需贸易记录号及进口/分销身份",
                422,
            )
        row = dict(
            **o.model_dump(mode="json"), market=b.market, source=b.source, kind=b.kind
        )
        key = identity(b.market, row, source)
        if crm:
            row["crm_lead"] = crm
            row["crm_task"] = str(b.legacy_task)
            if not (o.url and o.address):
                key = digest("crm", crm)
        rows.append((key, row))
    return source, rows


def collect(s, b, *, prepared=None, commit=True):
    source, rows = prepared if prepared is not None else parse(s, b)
    product = b.product.model_dump()
    fingerprint = digest(source, rows, product, b.cost, b.budget, b.legacy_task)
    task = digest(s.m.user, b.request_id)
    previous = s.find("task", id=task)
    if previous:
        require(previous["data"]["hash"] == fingerprint, "该操作编号已用于另一批数据")
        return {"task": task, "replay": True}
    existing = {a["identity"]: a for a in s.rows("account")}
    keys = {k for k, _ in rows}
    preview = [
        dict(name=r["name"], reuse=k in existing, **assess(product, r))
        for k, r in rows[:10]
    ]
    plan = s.plan()
    require(plan["used"] + len(rows) <= plan["cap"], "导入额度不足", 429)
    if not b.preview_hash:
        return {
            "hash": fingerprint,
            "preview": preview,
            "total": len(rows),
            "unique": len(keys),
            "reuse": len(keys & existing.keys()),
        }
    require(b.preview_hash == fingerprint, "内容已更改，请重新预览")
    if not s.find("source", id=source):
        s.add(
            "source",
            {
                "name": b.source,
                "license": b.license_ref,
                "kind": rows[0][1]["kind"],
                "exportable": b.exportable,
                "registered_by": s.m.user,
            },
            id=source,
        )
    info = {
        "product": product,
        "revision": rows[0][1].get("revision", ""),
        "profile": rows[0][1].get("profile", {}),
        "version": digest(product)[:12],
        "hash": fingerprint,
        "source": b.source,
        "market": b.market,
        "total": len(rows),
        "unique": len(keys),
        "reuse": len(keys & existing.keys()),
        "budget": b.budget,
        "cost": b.cost,
        "legacy_task": str(b.legacy_task or ""),
        "by": s.m.user,
    }
    s.add("task", info, id=task, source=source)
    watches = s.db.execute(select_watch(s)).mappings().all()
    latest = {}
    for k, r in sorted(rows, key=lambda pair: pair[1]["observed"]):
        if k not in existing:
            aid = s.add("account", {"name": r["name"], "market": b.market}, identity=k)
            existing[k] = s.get("account", aid)
        aid = existing[k]["id"]
        eid = digest(aid, source, r)
        if not s.find("evidence", id=eid):
            s.add("evidence", r, id=eid, account=aid, source=source)
            for name, field in [("location", "address"), ("contact", "email")]:
                value = r[field]
                rid = digest(aid, norm(value))
                if value and not s.find(name, id=rid):
                    s.add(name, {field: value, "evidence": eid}, id=rid, account=aid)
            for watch in watches:
                w = watch["data"]
                if w["enabled"] and matches(w, aid, r):
                    alert = digest(
                        watch["id"],
                        aid,
                        source,
                        {k: v for k, v in r.items() if k != "observed"},
                    )
                    if not s.find("alert", id=alert):
                        s.add(
                            "alert",
                            {
                                "evidence": eid,
                                "source": b.source,
                                "observed": r["observed"],
                            },
                            id=alert,
                            account=aid,
                            watch=watch["id"],
                        )
        latest[aid] = eid
    for aid, eid in latest.items():
        s.add("match", {"evidence": eid}, task=task, account=aid)
    s.add(
        "ledger",
        {
            "operation": "import",
            "task": task,
            "units": len(rows),
            "cost": b.cost,
            "by": s.m.user,
        },
    )
    if commit:
        s.db.commit()
    return {"task": task}


def select_watch(s):
    from .store import T

    return T["watch"].select().where(s.scope(T["watch"]))


def matches(w, aid, r):
    return (
        (not w["account"] or w["account"] == aid)
        and (not w["market"] or w["market"] == r["market"])
        and norm(w["keyword"]) in norm(r["name"] + " " + r["category"])
    )
