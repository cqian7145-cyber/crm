"""Buyer pilot endpoints. No outbound messaging or automatic channel fallback."""

import os
from collections import Counter
from datetime import date, datetime, timedelta
from typing import Annotated, Literal

import httpx
from b2b_core.models import SuppressionEntry
from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError

from . import bridge
from .research import PACKS, Batch, Form, assess, collect, domain, norm, select_watch
from .store import Store, digest, now, require, session

router = APIRouter(prefix="/api/buyers", tags=["buyer studio"])


def present(r):
    return dict(**r["data"], id=r["id"], created=r["created"])


def linked(s, aid):
    return [r["data"] for r in s.rows("evidence", account=aid)]


def identifiers(s, a):
    rows = linked(s, a["id"])
    emails = {norm(r["email"]) for r in rows if r["email"]}
    domains = {domain(r["url"]) for r in rows if r["url"]}
    email_domains = {e.split("@")[-1] for e in emails}
    keys = (
        {digest("account", a["identity"])}
        | {digest("email", e) for e in emails}
        | {digest("domain", d) for d in domains}
    )
    return emails, domains | email_domains, keys


def blocked(s, a):
    emails, domains, keys = identifiers(s, a)
    if any(s.find("suppression", id=k) for k in keys):
        return True
    if s.m.workspace == os.getenv("BUYER_LEGACY_WORKSPACE"):
        crm = bridge.leads(s, a["id"], safety=True)
        if any(l.status == "DISQUALIFIED" or l.wa_status == "OPTED_OUT" for l in crm):
            return True
        emails.update(norm(l.primary_email) for l in crm if l.primary_email)
        domains.update(e.split("@")[-1] for e in emails)
        phones = {l.phone_e164 for l in crm if l.phone_e164}
        return (
            s.db.scalar(
                select(SuppressionEntry.id)
                .where(
                    or_(
                        func.lower(SuppressionEntry.email).in_(emails),
                        SuppressionEntry.phone_e164.in_(phones),
                        func.lower(SuppressionEntry.domain).in_(domains),
                    )
                )
                .limit(1)
            )
            is not None
        )
    return False


def match_info(s, aid, task):
    t = s.get("task", task)
    m = s.find("match", task=task, account=aid)
    require(m, "客户不属于此任务", 404)
    e = s.get("evidence", m["data"]["evidence"])
    return t["data"], m, e


@router.post("/import")
def ingest(b: Batch, s: Annotated[Store, Depends(session)]):
    try:
        return collect(s, b)
    except IntegrityError:
        s.db.rollback()
        raise HTTPException(409, "存在不可合并的记录，请由管理员检查批次") from None


def calibration(ranked):
    """Keep the immutable rubric independent from human outcomes."""
    result = []
    for low, high in ((90, 100), (75, 89), (50, 74), (0, 49)):
        group = [a for a in ranked if low <= a["fit"] <= high and a["label"]]
        positive = sum(a["label"] == "fit" for a in group)
        result.append(
            {
                "band": f"{low}–{high}",
                "n": len(group),
                "positive": positive,
                "precision": round(positive / len(group), 3)
                if len(group) >= 20
                else None,
            }
        )
    return result


@router.get("")
def dashboard(s: Annotated[Store, Depends(session)], task: str = ""):
    accounts = {r["id"]: r for r in s.rows("account")}
    tasks = s.rows("task")
    batches = {r["id"]: r["data"] for r in tasks}
    if task:
        require(task in batches, "未找到任务", 404)
    evidence = {
        r["id"]: r["data"] for r in s.rows("evidence") if r["account"] in accounts
    }
    opportunities = {
        r["account"]: r["data"]
        for r in s.rows("opportunity")
        if r["account"] in accounts
    }
    from .analysis import STAGES
    from .quality import status

    signals = {
        (x["account"], x["data"].get("task")): x["created"]
        for x in s.rows("activity")
        if x["data"]["event"] in STAGES
    }
    latest = {}
    for m in s.rows("match"):
        aid = m["account"]
        if aid not in accounts or task and task != m["task"]:
            continue
        row = evidence[m["data"]["evidence"]]
        t = batches[m["task"]]
        a = accounts[aid]
        if aid in latest and latest[aid]["observed"] > row["observed"]:
            continue
        latest[aid] = dict(
            **present(a),
            owner=a["owner"],
            task=m["task"],
            role=row["role"],
            source=row["source"],
            observed=row["observed"],
            sku=t["product"]["sku"],
            label=m["data"].get("label", ""),
            stage=opportunities.get(aid, {}).get("stage", "research"),
            due=opportunities.get(aid, {}).get("due"),
            intent_state=status(row, m["data"], signals.get((aid, m["task"]))),
            **assess(t["product"], row),
        )
    ranked = sorted(
        latest.values(), key=lambda a: (-a["fit"], -a["confidence"], a["id"])
    )
    stats = []
    for source in sorted({a["source"] for a in ranked}):
        group = [a for a in ranked if a["source"] == source]
        labels = [a for a in group if a["label"]]
        top = group[:20]
        stats.append(
            {
                "source": source,
                "total": len(group),
                "labeled": len(labels),
                "precision": round(
                    sum(a["label"] == "fit" for a in labels) / len(labels), 3
                )
                if labels
                else None,
                "p20": sum(a["label"] == "fit" for a in top) / 20
                if len(top) == 20 and all(a["label"] for a in top)
                else None,
                "fresh": sum(a["age"] <= 90 for a in group),
                "cost": sum(
                    t["cost"]
                    for tid, t in batches.items()
                    if t["source"] == source and (not task or tid == task)
                ),
            }
        )
    watches = s.rows("watch")
    ids = {w["id"] for w in watches}
    alerts = [
        dict(**present(r), account=r["account"], watch=r["watch"])
        for r in s.rows("alert")
        if r["watch"] in ids and r["account"] in accounts
    ]
    return {
        "member": s.m,
        "plan": s.plan(),
        "accounts": ranked,
        "stats": stats,
        "packs": PACKS
        if os.getenv("BUYER_EXPANSION") == "1"
        else {k: v for k, v in PACKS.items() if k != "HK"},
        "tasks": [present(t) for t in reversed(tasks)],
        "watches": [present(w) for w in watches],
        "alerts": alerts[::-1],
        "ledger": [present(r) for r in s.rows("ledger")] if s.m.role == "admin" else [],
        "calibration": calibration(ranked),
        "feedback": Counter(a["stage"] for a in ranked),
        "due": [
            dict(account=aid, name=accounts[aid]["data"]["name"], **o)
            for aid, o in opportunities.items()
            if o.get("due")
            and o["due"] <= now().date().isoformat()
            and o["stage"] != "refused"
        ],
    }


@router.get("/accounts/{aid}")
def detail(aid: str, task: str, s: Annotated[Store, Depends(session)]):
    a = s.get("account", aid)
    t, m, e = match_info(s, aid, task)
    op = s.find("opportunity", account=aid)
    match = dict(m["data"])
    if "report" in match:
        from .analysis import fingerprint

        if blocked(s, a) or match["report"]["key"] != fingerprint(s, aid, task, m):
            match.pop("report")
    return {
        "account": present(a),
        "crm": bridge.snapshot(s, aid),
        "product": t["product"],
        "match": match,
        "evidence": present(e),
        "opportunity": op["data"] if op else {},
        "blocked": blocked(s, a),
        "history": [present(r) for r in reversed(s.rows("activity", account=aid))],
        "observations": [present(r) for r in s.rows("evidence", account=aid)],
        "locations": [present(r) for r in s.rows("location", account=aid)],
        "contacts": [present(r) for r in s.rows("contact", account=aid)],
        "quotes": [
            dict(**present(r), version=r["version"])
            for r in reversed(s.rows("quote", account=aid))
        ],
    }


class Watch(Form):
    market: Literal["", "SG", "MY", "HK"] = ""
    keyword: str = ""
    account: str = ""


@router.post("/watch")
def watch(body: Watch, s: Annotated[Store, Depends(session)]):
    if body.account:
        s.get("account", body.account)
    require(body.account or body.market or body.keyword, "请至少选择一个条件")
    wid = digest(s.m.user, body.model_dump())
    if not s.find("watch", id=wid):
        s.add("watch", dict(**body.model_dump(), enabled=True), id=wid, member=s.m.user)
    s.db.commit()
    return {"id": wid}


@router.put("/watch/{wid}")
def set_watch(wid: str, enabled: bool, s: Annotated[Store, Depends(session)]):
    w = s.get("watch", wid)
    s.update("watch", wid, {**w["data"], "enabled": enabled})
    s.db.commit()
    return {"enabled": enabled}


@router.delete("/watch/{wid}")
def unwatch(wid: str, s: Annotated[Store, Depends(session)]):
    s.get("watch", wid)
    s.remove("watch", wid)
    s.db.commit()
    return {"deleted": True}


@router.delete("/accounts/{aid}")
def erase(aid: str, s: Annotated[Store, Depends(session)]):
    s.admin()
    s.get("account", aid)
    require(
        not any(
            r["data"]["state"] in ("submitting", "pending", "unknown", "signed")
            for r in s.rows("quote", account=aid)
        ),
        "请先处理签署及合同留存",
    )
    for w in s.db.execute(select_watch(s)).mappings().all():
        if w["data"]["account"] == aid:
            s.remove("watch", w["id"])
    s.remove("account", aid)
    s.add("ledger", {"operation": "erase", "by": s.m.user})
    s.db.commit()
    return {"deleted": True}


class Action(Form):
    task: str
    event: Literal[
        "fit",
        "unfit",
        "consent",
        "refused",
        "positive",
        "inquiry",
        "sample",
        "appointment",
        "todo",
        "done",
        "draft",
        "approve",
        "claim",
        "share",
        "note",
    ]
    note: str = ""
    due: date | None = None
    appointment: datetime | None = None
    draft_id: str = ""


QUESTIONS = {
    "volume": "Could you share the quantities and specifications you need?",
    "sample": "Would a sample for evaluation be helpful?",
    "channel": "Who handles purchasing for this category?",
}


def proposal(row, sku, *, allow_provider=True):
    # The optional model sees controlled features only. It cannot supply copy or recipients.
    choice = "volume" if row["role"] in ("importer", "distributor") else "channel"
    engine = "rules"
    url = os.getenv("BUYER_AI_URL", "")
    if (
        allow_provider
        and url
        and os.getenv("BUYER_AI_KEY")
        and os.getenv("BUYER_AI_MODEL")
    ):
        try:
            response = httpx.post(
                url,
                timeout=6,
                headers={"Authorization": "Bearer " + os.environ["BUYER_AI_KEY"]},
                json={
                    "model": os.environ["BUYER_AI_MODEL"],
                    "max_tokens": 8,
                    "messages": [
                        {
                            "role": "system",
                            "content": "Select one question key only: volume, sample, channel.",
                        },
                        {"role": "user", "content": row["role"] + " " + row["intent"]},
                    ],
                },
            )
            response.raise_for_status()
            key = response.json()["choices"][0]["message"]["content"].strip()
            if key in QUESTIONS:
                choice, engine = key, "model"
        except (
            httpx.HTTPError,
            KeyError,
            ValueError,
            IndexError,
            TypeError,
            AttributeError,
        ):
            pass
    return {
        "text": f"Hello, may I ask about your interest in {sku}? " + QUESTIONS[choice],
        "engine": engine,
    }


@router.post("/accounts/{aid}/activity")
def activity(aid: str, b: Action, s: Annotated[Store, Depends(session)]):
    a = s.get("account", aid)
    t, m, e = match_info(s, aid, b.task)
    record = s.find("opportunity", account=aid)
    op = dict(record["data"]) if record else {"stage": "research"}
    data = dict(m["data"])
    ev = b.event
    if ev in ("claim", "share"):
        require(
            not a["owner"] or a["owner"] == s.m.user or s.m.role == "admin",
            "无权转移",
            403,
        )
        s.update("account", aid, a["data"], owner=s.m.user if ev == "claim" else None)
    elif ev in ("fit", "unfit"):
        data.update(label=ev, reviewed_by=s.m.user)
        data.pop("draft", None)
        s.update("match", m["id"], data)
    elif ev == "refused":
        for key in identifiers(s, a)[2]:
            if not s.find("suppression", id=key):
                s.add("suppression", {"reason": "refused"}, id=key)
        bridge.refuse(s, aid)
        op = {"stage": "refused"}
    elif ev == "done":
        op.update(due=None, next_action="")
    elif ev == "note":
        require(b.note, "请填写备注")
    else:
        require(not blocked(s, a), "拒绝或退订，禁止继续", 403)
        if ev == "consent":
            require(b.note and e["data"]["email"], "需记录邮箱授权依据及对应邮箱")
            op.update(consent=e["data"]["email"], consent_at=now().isoformat())
        elif ev == "draft":
            require(data.get("label") == "fit", "需先人工确认匹配")
            data["draft"] = dict(
                **proposal(
                    e["data"],
                    t["product"]["sku"],
                    allow_provider=not s.db.info.get("studio"),
                ),
                id=digest(now(), m["id"]),
                evidence=e["id"],
                approved=False,
            )
            s.update("match", m["id"], data)
        elif ev == "todo":
            require(b.note and b.due, "请填待办内容和日期")
            op.update(next_action=b.note, due=b.due.isoformat())
        else:
            require(
                op.get("consent") and op["consent"] == e["data"]["email"],
                "尚未确认该邮箱许可",
                403,
            )
            if ev == "approve":
                draft = data.get("draft")
                require(
                    data.get("label") == "fit"
                    and draft
                    and draft["id"] == b.draft_id
                    and not draft["approved"],
                    "请重新检查草稿",
                )
                draft.update(approved=True, approved_by=s.m.user)
                s.update("match", m["id"], data)
            else:
                require(b.note, "请记录真实需求或回复")
                if ev == "appointment":
                    require(
                        b.appointment
                        and b.appointment.tzinfo
                        and b.appointment > now(),
                        "请选择将来的预约时间",
                    )
                    op["appointment"] = b.appointment.isoformat()
                op.update(stage=ev, requirement=b.note)
                if (
                    os.getenv("BUYER_FOLLOWUPS") == "1"
                    and ev in {"sample", "inquiry"}
                    and not op.get("due")
                    and data.get("label") == "fit"
                ):
                    days = 1 if ev == "inquiry" else 3
                    op.update(
                        due=(now().date() + timedelta(days=days)).isoformat(),
                        next_action="核对报价条件"
                        if ev == "inquiry"
                        else "确认样品规格及寄送安排",
                    )
                    s.log(
                        aid,
                        "todo",
                        task=b.task,
                        note=op["next_action"],
                        due=op["due"],
                        rule="followup-v1",
                    )
    if record:
        s.update("opportunity", record["id"], op)
    else:
        s.add("opportunity", op, account=aid)
    s.log(
        aid,
        ev,
        task=b.task,
        note=b.note,
        due=op.get("due"),
        appointment=op.get("appointment"),
        evidence=e["id"],
        draft_id=data.get("draft", {}).get("id"),
    )
    s.db.commit()
    return {"stage": op["stage"]}


class Export(Form):
    ids: list[str] = Field(min_length=1, max_length=500)
    task: str


@router.post("/export")
def export(body: Export, s: Annotated[Store, Depends(session)]):
    s.admin()
    result = []
    for aid in dict.fromkeys(body.ids):
        s.get("account", aid)
        t, m, e = match_info(s, aid, body.task)
        source = s.get("source", e["source"])
        require(source["data"]["exportable"], "来源未授权导出", 403)
        r = e["data"]
        result.append(
            {
                k: r[k]
                for k in (
                    "name",
                    "market",
                    "category",
                    "role",
                    "observed",
                    "source",
                    "url",
                )
            }
            | {
                "sku": t["product"]["sku"],
                "fit": assess(t["product"], r)["fit"],
                "label": m["data"].get("label"),
            }
        )
    s.add(
        "ledger",
        {
            "operation": "export",
            "by": s.m.user,
            "count": len(result),
            "task": body.task,
        },
    )
    s.db.commit()
    return result


class Payment(Form):
    reference: str = Field(min_length=3)
    cents: int = Field(gt=0, le=100000000)


@router.post("/payment")
def payment(b: Payment, s: Annotated[Store, Depends(session)]):
    s.admin()
    key = digest("receipt", b.reference)
    require(not s.find("ledger", id=key), "账单已登记")
    s.add("ledger", dict(operation="payment", by=s.m.user, **b.model_dump()), id=key)
    s.db.commit()
    return {"recorded": True}
