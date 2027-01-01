"""One bounded page per execution. Release all DB locks before network I/O."""

import json
import logging
import os
from datetime import timedelta
from uuid import uuid4

import httpx
from fastapi import HTTPException
from sqlalchemy import select

from .connectors import NAMES, Search, grant, scan, signature, validate
from .research import Batch, collect
from .store import T, Member, Store, digest, now, require

log = logging.getLogger(__name__)


def status(s):
    result = {}
    for src, label in NAMES.items():
        try:
            grant(s.m.workspace, src)
            error = ""
        except HTTPException as exc:
            error = exc.detail
        result[src] = dict(label=label, error=error)
    return result


def member_enabled(member):
    return any(
        all(config.get(k) == v for k, v in member.model_dump().items())
        for token, config in json.loads(os.getenv("BUYER_MEMBERS") or "{}").items()
        if len(token) >= 32 and isinstance(config, dict)
    )


def seen_records(s, spec):
    ids = {r["id"]: r["identity"] for r in s.rows("account")}
    tasks = {
        r["id"]
        for r in s.rows("task")
        if r["data"]["product"] == spec.product.model_dump()
    }
    accounts = {r["account"] for r in s.rows("match") if r["task"] in tasks}
    return {
        signature(ids[r["account"]], r["data"])
        for r in s.rows("evidence")
        if r["account"] in accounts and r["data"]["kind"] == spec.source
    }


def start(s, spec):
    ref = validate(s, spec)
    data = dict(spec=spec.model_dump(), by=s.m.user, grant=ref, cursor=0, runs=[])
    sid = digest(spec.model_dump(exclude={"daily"}))
    previous = s.find("search", id=sid)
    if previous:
        require(not previous["lease"], "该搜索正在运行")
        data.update(cursor=previous["data"]["cursor"], runs=previous["data"]["runs"])
        s.update("search", sid, data)
    else:
        require(len(s.rows("search")) < 100, "请先删除旧搜索")
        s.add("search", data, id=sid)
    return execute(s, sid)


def execute(s, sid, *, scheduled=False):
    s.admin()
    job = s.get("search", sid)
    data = dict(job["data"])
    spec = Search.model_validate(data["spec"])
    if not scheduled:
        require(not job["lease"], "该搜索正在运行")
        data.update(grant=validate(s, spec), by=s.m.user)
    lease = uuid4().hex
    s.update("search", sid, data, lease=lease, next_run=now() + timedelta(minutes=3))
    s.db.commit()
    summary = {"at": now().isoformat(), "added": 0}
    try:
        require(member_enabled(s.m), "原管理员权限已撤销", 403)
        require(
            validate(s, spec) == data["grant"], "来源授权已变更，请手动重新运行", 403
        )
        seen = seen_records(s, spec)
        plan = s.plan()
        require(plan["used"] < plan["cap"], "导入额度不足", 429)
        s.db.rollback()
        bounded = spec.model_copy(
            update={"limit": min(spec.limit, plan["cap"] - plan["used"])}
        )
        rows, counts = scan(bounded, data["cursor"], seen)
        s.lock()
        require(s.get("search", sid)["lease"] == lease, "搜索已取消")
        require(
            member_enabled(s.m) and validate(s, spec) == data["grant"],
            "权限或来源授权已变更",
            403,
        )
        current = seen_records(s, spec)
        fresh = [(k, r) for k, r in rows if signature(k, r) not in current]
        if fresh:
            b = Batch(
                request_id=lease,
                market=spec.market,
                source=NAMES[spec.source],
                authorized=True,
                license_ref=data["grant"],
                product=spec.product,
                cost=0,
                budget=0,
            )
            prepared = digest(spec.source, data["grant"]), fresh
            preview = collect(s, b, prepared=prepared, commit=False)
            b.preview_hash = preview["hash"]
            result = collect(s, b, prepared=prepared, commit=False)
            summary.update(
                task=result["task"],
                added=preview["unique"] - preview["reuse"],
                observations=len(fresh),
            )
        data["cursor"] = counts.pop("cursor")
        summary.update(counts)
    except Exception as exc:
        s.db.rollback()
        s.lock()
        if isinstance(exc, HTTPException):
            message = exc.detail
        elif isinstance(exc, httpx.HTTPStatusError):
            message = f"来源 HTTP {exc.response.status_code}，请核对密钥或限流状态"
        elif isinstance(exc, httpx.RequestError):
            message = "无法连接数据源，请稍后重试"
        else:
            log.warning("Buyer discovery failed: %s", type(exc).__name__)
            message = "来源格式或写入异常，本轮未导入"
        summary["error"] = message
    current_job = s.find("search", id=sid)
    if not current_job or current_job["lease"] != lease:
        s.db.rollback()
        return {"cancelled": True}
    data["runs"] = [summary, *data["runs"][:9]]
    next_run = now() + timedelta(days=1) if spec.daily else None
    s.update("search", sid, data, lease=None, next_run=next_run)
    s.db.commit()
    return summary


def tick(db, *, workspace=None):
    table = T["search"]
    # Claim in workspace lock order, then recheck eligibility under that lock.
    due = (
        select(table)
        .where(table.c.next_run <= now())
        .order_by(table.c.next_run)
        .limit(1)
    )
    if workspace:
        due = due.where(table.c.workspace == workspace)
    job = db.execute(due).mappings().first()
    if not job:
        return False
    member = Member(workspace=job["workspace"], user=job["data"]["by"], role="admin")
    s = Store(db, member)
    s.lock()
    current = (
        db.execute(s.query("search", id=job["id"]).where(table.c.next_run <= now()))
        .mappings()
        .first()
    )
    if not current or current["data"]["by"] != member.user:
        db.rollback()
        return False
    execute(s, job["id"], scheduled=True)
    return True
