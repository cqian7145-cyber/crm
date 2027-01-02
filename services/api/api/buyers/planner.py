"""Bounded product discovery. Every network call has a durable, cancellable lease."""

import re
from datetime import timedelta
from math import ceil
from typing import Annotated, Literal
from uuid import uuid4

import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field

from . import connectors as c
from .industries import rules
from .research import Batch, Form, Product, collect
from .store import Member, Store, T, digest, now, require, session
from .tenancy import D, audit, bind, membership

router = APIRouter(prefix="/api/buyers/plans")
Access = Annotated[Store, Depends(session)]
J, L = D["job"], D["limit"]
TERMS = {
    "美甲灯": "nail",
    "美甲": "nail",
    "照明": "lighting",
    "灯具": "lighting",
    "家具": "furniture",
    "包装": "packaging",
    "储能": "energy storage",
    "光伏": "solar",
    "美容": "beauty",
}
ROLES = {
    "importer": "importer",
    "distributor": "distributor",
    "store": "retailer",
    "hq": "chain",
    "school": "academy",
}


class Plan(Form):
    product: Product
    role: Literal["importer", "distributor", "store", "hq", "school"]
    limit: Literal[10, 20, 50] = 10
    keyword: str = Field(default="", max_length=48, pattern=r"^[A-Za-z0-9 &.+/-]*$")
    places: bool = False
    revision: str = ""
    industry: str = ""


class Start(Plan):
    request_id: str = Field(min_length=8, max_length=64)
    preview: str


def proposal(s, body):
    p = body.product
    require(
        (not p.capacity or not p.moq or p.capacity >= p.moq) and p.markets == ["SG"],
        "请检查产能、起订量及市场（首期支持新加坡）",
        422,
    )
    if body.revision:
        revision = D["revision"]
        item = s.db.scalar(
            sa.select(revision.c.data).where(
                s.scope(revision), revision.c.id == body.revision
            )
        )
        require(item, "商品版本不可见", 404)
        require(
            all(item[k] == v for k, v in p.model_dump().items())
            and item["industry"] == body.industry,
            "商品内容与版本不一致，请重新选择",
        )
    profile = rules(body.industry) if body.industry else {}
    if profile:
        require(body.role in profile["buyers"], "请选择模板支持的渠道", 422)
    word = (
        body.keyword
        or (profile["terms"][0] if profile else "")
        or next((v for k, v in TERMS.items() if k in p.category), p.category)
    )
    require(
        re.fullmatch(r"[A-Za-z0-9 &.+/-]{2,48}", word),
        "请补充英文搜索词，长度 2–48",
        422,
    )
    steps, missing = [], []
    for src in (["serper_places"] if body.places else []) + ["sg_acra", "sg_gebiz"]:
        try:
            ref = c.grant(s.m.workspace, src)
        except HTTPException:
            missing.append(c.NAMES[src])
            continue
        term = (
            word + " " + profile.get("buyers", ROLES)[body.role]
            if src == "serper_places"
            else word
        )
        steps.append(
            dict(source=src, name=c.NAMES[src], keyword=term, grant=digest(ref), page=0)
        )
    if body.limit == 50:
        steps += [dict(x, page=1) for x in steps if x["source"] != "sg_gebiz"]
    plan = s.plan()
    remaining = plan["cap"] - plan["used"]
    return dict(
        steps=steps,
        profile=profile,
        missing=missing,
        remaining=remaining,
        places_calls=sum(x["source"] == "serper_places" for x in steps),
        preview=digest(
            body.model_dump(exclude={"preview", "request_id"}),
            steps,
            remaining,
            profile,
        ),
    )


@router.post("/preview")
def preview(body: Plan, s: Access):
    return proposal(s, body)


def get_job(s, id):
    row = s.db.execute(sa.select(J).where(s.scope(J), J.c.id == id)).mappings().first()
    require(
        row and (row["actor"] == s.m.user or s.m.role == "admin"), "任务不存在", 404
    )
    return row


@router.post("")
def create(body: Start, s: Access):
    id = digest(s.m.user, body.request_id)
    old = s.db.scalar(sa.select(J.c.data).where(s.scope(J), J.c.id == id))
    spec = body.model_dump()
    if old:
        require(old["spec"] == spec, "请求编号已使用")
        return dict(id=id)
    plan = proposal(s, body)
    require(plan["preview"] == body.preview, "权限或额度发生变化，请重新预览")
    require(plan["steps"], "还没有可用的数据来源", 403)
    require(plan["remaining"] >= body.limit, "剩余额度不足", 429)
    require(
        not s.db.scalar(
            sa.select(J.c.id).where(s.scope(J), J.c.state.in_(["queued", "running"]))
        ),
        "请等待当前搜索完成",
    )
    key = now().date().isoformat()
    used = s.db.scalar(sa.select(L.c.used).where(s.scope(L), L.c.id == key))
    require((used or 0) < 10, "已达到每天 10 次任务上限", 429)
    if used is None:
        s.db.execute(L.insert().values(workspace=s.m.workspace, id=key, used=1))
    else:
        s.db.execute(L.update().where(s.scope(L), L.c.id == key).values(used=used + 1))
    data = dict(
        spec=spec,
        profile=plan["profile"],
        steps=plan["steps"],
        results=[],
        seen=[],
        count=0,
        attempt=0,
    )
    s.db.execute(
        J.insert().values(
            workspace=s.m.workspace,
            id=id,
            actor=s.m.user,
            state="queued",
            created=now(),
            due=now(),
            lease="",
            data=data,
        )
    )
    s.db.commit()
    return dict(id=id)


@router.get("")
def jobs(s: Access):
    q = sa.select(J).where(s.scope(J))
    if s.m.role != "admin":
        q = q.where(J.c.actor == s.m.user)
    return [
        dict(
            id=r.id,
            state=r.state,
            created=r.created,
            sku=r.data["spec"]["product"]["sku"],
            revision=r.data["spec"].get("revision", ""),
            industry=r.data.get("profile", {}).get("name", ""),
            count=r.data["count"],
            results=r.data["results"],
            total=len(r.data["steps"]),
        )
        for r in s.db.execute(q.order_by(J.c.created.desc()).limit(30))
    ]


@router.delete("/{id}")
def cancel(id: str, s: Access):
    require(get_job(s, id)["state"] in ("queued", "running"), "任务已结束")
    s.db.execute(
        J.update().where(s.scope(J), J.c.id == id).values(state="cancelled", lease="")
    )
    s.db.commit()
    return dict(ok=True)


def work(db, w):
    bind(db, "worker", w)
    s = Store(db, Member(workspace=w, user="worker", role="viewer"))
    s.lock()
    row = (
        db.execute(
            sa.select(J)
            .where(s.scope(J), J.c.state.in_(["running", "queued"]), J.c.due <= now())
            .order_by(J.c.due)
            .limit(1)
        )
        .mappings()
        .first()
    )
    if not row:
        db.rollback()
        return
    uid, id, data = row["actor"], row["id"], row["data"]
    update = J.update().where(s.scope(J), J.c.id == id)
    if (
        membership(db, w, uid) not in ("owner", "admin", "editor")
        or data["attempt"] >= 2
    ):
        db.execute(update.values(state="failed", lease=""))
        db.commit()
        return
    step = data["steps"][len(data["results"])]
    src = step["source"]
    plan = Start(**data["spec"])
    data["attempt"] += 1
    lease = uuid4().hex
    db.execute(
        update.values(
            state="running", lease=lease, due=now() + timedelta(seconds=90), data=data
        )
    )
    db.commit()
    result = dict(source=step["name"], accepted=0)
    pairs = []
    try:
        ref = c.grant(w, src)
        require(digest(ref) == step["grant"], "来源授权变更")
        spec = c.Search(
            source=src,
            keyword=step["keyword"],
            market="SG",
            product=plan.product,
            # Reserve a share for each remaining source, even when the first one is prolific.
            limit=min(
                30,
                ceil(
                    (plan.limit - data["count"])
                    / (len(data["steps"]) - len(data["results"]))
                ),
            ),
        )
        pairs, stats = c.scan(spec, step["page"], set())
        result.update(scanned=stats["scanned"], filtered=stats["filtered"])
    except Exception:
        result["error"] = "未取得数据，请检查授权、来源可用性或限流"
    bind(db, uid, w)
    s.lock()
    if db.scalar(sa.select(J.c.lease).where(s.scope(J), J.c.id == id)) != lease:
        db.rollback()
        return
    role = membership(db, w, uid)
    if role not in ("admin", "owner", "editor"):
        db.execute(update.values(state="cancelled", lease=""))
        db.commit()
        return
    s = Store(
        db,
        Member(workspace=w, user=uid, role="editor" if role == "editor" else "admin"),
    )
    seen = set(data["seen"])
    if role == "editor":
        a = T["account"]
        seen.update(
            db.scalars(sa.select(a.c.identity).where(s.scope(a), a.c.owner != uid))
        )
    profile = data.get("profile", {})
    fresh = []
    for key, item in pairs:
        searchable = " ".join(
            item.get(k, "") for k in ("name", "category", "description")
        ).casefold()
        if any(t.casefold() in searchable for t in profile.get("exclude", [])):
            result["excluded"] = result.get("excluded", 0) + 1
            continue
        if key not in seen:
            fresh.append(
                (
                    key,
                    dict(
                        item,
                        target_role=plan.role,
                        profile=profile,
                        revision=plan.revision,
                    ),
                )
            )
            seen.add(key)
    if fresh:
        try:
            with db.begin_nested():
                require(c.grant(w, src) == ref, "授权已变更")
                b = Batch(
                    product=plan.product,
                    request_id=digest(id, len(data["results"])),
                    source=step["name"],
                    market="SG",
                    license_ref=ref,
                    authorized=True,
                    cost=0,
                    budget=0,
                )
                prepared = digest(src, ref), fresh
                b.preview_hash = collect(s, b, prepared=prepared, commit=False)["hash"]
                task = collect(s, b, prepared=prepared, commit=False)["task"]
            result.update(task=task, accepted=len(fresh))
            data["seen"].extend(k for k, _ in fresh)
            data["count"] += len(fresh)
        except (HTTPException, ValueError, sa.exc.IntegrityError):
            result["error"] = "授权、额度或数据校验失败，未导入本批"
    data["results"].append(result)
    data["attempt"] = 0
    state = "queued"
    if len(data["results"]) == len(data["steps"]) or data["count"] >= plan.limit:
        errors = sum("error" in r for r in data["results"])
        state = (
            "failed"
            if errors == len(data["results"])
            else "partial"
            if errors
            else "done"
        )
    db.execute(update.values(state=state, due=now(), lease="", data=data))
    audit(db, w, uid, "discovery." + state, id)
    db.commit()
