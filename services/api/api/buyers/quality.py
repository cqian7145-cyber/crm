"""Separate observable facts from commercial hypotheses and time-limited intent."""

from datetime import date, timedelta
from typing import Literal
from urllib.parse import urlencode

from pydantic import Field

from .connectors import DATASETS
from .research import Form, domain, norm
from .store import now, require


class Confirmation(Form):
    task: str
    event: Literal["rfq", "sample", "withdrawn"]
    excerpt: str = Field(min_length=10, max_length=350)
    url: str
    observed: date
    expires: date
    verified: Literal[True]


def confirm(s, aid, body):
    from .router import blocked, match_info

    s.admin()
    require(not blocked(s, s.get("account", aid)), "禁止跟进", 403)
    _, m, _ = match_info(s, aid, body.task)
    require(
        domain(body.url)
        and body.url.startswith("https://")
        and body.observed <= now().date()
        and body.observed <= body.expires <= body.observed + timedelta(days=90),
        "请提供原始 HTTPS 链接和有效日期，最长 90 天",
        422,
    )
    record = dict(body.model_dump(mode="json"), by=s.m.user)
    data = dict(m["data"], confirmation=record)
    data.pop("report", None)
    s.update("match", m["id"], data)
    s.log(aid, "verify", task=body.task, note=body.event, record=record)
    s.db.commit()
    return dict(ok=True)


def status(row, match, signal=None):
    record = match.get("confirmation")
    today = now().date()
    if record:
        if record["event"] == "withdrawn":
            return "WITHDRAWN"
        return (
            "CONFIRMED" if date.fromisoformat(record["expires"]) >= today else "EXPIRED"
        )
    if signal:
        return "SIGNAL" if (today - signal.date()).days <= 90 else "EXPIRED"
    if row.get("trade_ref") and row["kind"] in ("sg_gebiz", "trade"):
        return "HISTORICAL"
    return "UNKNOWN"


def reference(row):
    kind = row["kind"]
    if kind in DATASETS:
        key = row["registration"] if kind == "sg_acra" else row["trade_ref"]
        return "https://data.gov.sg/api/action/datastore_search?" + urlencode(
            dict(resource_id=DATASETS[kind], q=key, limit=10)
        )
    if kind == "serper_places":
        params = dict(api=1, query=row["name"] + " " + row["address"])
        if row.get("place_id", "").startswith("ChI"):
            params["query_place_id"] = row["place_id"]
        return "https://www.google.com/maps/search/?" + urlencode(params)
    return row["url"] if row["kind"] == "supplement" else ""


def claims(product, rows, facts):
    result = []
    for index, item in enumerate(rows):
        v = item["data"]
        if v["kind"] == "sg_acra":
            result.append(
                dict(
                    field="企业登记",
                    text="ACRA 在册记录 · " + v["registration"] + "，官网归属仍需核对",
                    basis=facts[index]["id"],
                )
            )
        if v["kind"] == "sg_gebiz":
            result.append(
                dict(
                    field="历史采购",
                    text="授标记录 " + v["trade_ref"] + "，不代表正在招标",
                    basis=facts[index]["id"],
                )
            )
    for fact in facts:
        if fact["kind"] == "website":
            term = norm(product["category"])
            aliases = {
                "照明": "lighting",
                "灯具": "lighting",
                "美甲灯": "nail lamp",
                "储能": "energy storage",
                "家具": "furniture",
                "光伏": "solar",
            }
            word = next(
                (
                    t
                    for t in (term, aliases.get(term, ""))
                    if len(t) >= 2 and t in norm(fact["text"])
                ),
                "",
            )
            match = bool(word)
            result.append(
                dict(
                    field="官网品类",
                    text=(
                        "页面提及「" + word + "」，需核实经营范围和采购角色"
                        if match
                        else "摘录未命中商品品类，无法判断经营范围"
                    ),
                    basis=fact["id"],
                )
            )
    return result
