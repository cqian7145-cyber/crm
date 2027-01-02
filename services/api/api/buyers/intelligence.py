"""Authenticated buyer discovery, research, CRM bridge and relationship routes."""

from typing import Annotated, Literal

from fastapi import Depends
from pydantic import Field

from . import analysis, bridge, discovery, network, quality
from .connectors import Search
from .quotes import router
from .research import Batch, Form, Observation, collect, domain
from .router import blocked, match_info
from .store import Store, digest, now, require, session

Workspace = Annotated[Store, Depends(session)]


@router.get("/discovery")
def searches(s: Workspace):
    s.admin()
    return {
        "sources": discovery.status(s),
        "legacy": bridge.tasks(s),
        "jobs": [
            dict(
                id=r["id"],
                spec=r["data"]["spec"],
                runs=r["data"]["runs"],
                running=bool(r["lease"]),
                next_run=r["next_run"],
            )
            for r in reversed(s.rows("search"))
        ],
    }


@router.post("/discovery")
def discover(spec: Search, s: Workspace):
    return discovery.start(s, spec)


@router.post("/discovery/{sid}/run")
def rerun(sid: str, s: Workspace):
    return discovery.execute(s, sid)


@router.delete("/discovery/{sid}")
def cancel(sid: str, s: Workspace):
    s.admin()
    s.get("search", sid)
    s.remove("search", sid)
    s.db.commit()
    return {"removed": True}


@router.get("/accounts/{aid}/network")
def relationships(aid: str, task: str, s: Workspace):
    return network.graph(s, aid, task)


@router.post("/accounts/{aid}/research")
def research(aid: str, body: analysis.Request, s: Workspace):
    return analysis.analyze(s, aid, body)


@router.post("/accounts/{aid}/verify")
def verify(aid: str, body: quality.Confirmation, s: Workspace):
    return quality.confirm(s, aid, body)


class Sync(Form):
    task: str


@router.post("/accounts/{aid}/crm")
def sync(aid: str, body: Sync, s: Workspace):
    s.admin()
    s.get("account", aid)
    _, m, _ = match_info(s, aid, body.task)
    op = s.find("opportunity", account=aid)
    data = op["data"] if op else {}
    return bridge.sync(
        s,
        aid,
        body.task,
        m["data"].get("label", "待核实"),
        data.get("stage", "research"),
        data.get("due"),
    )


class Supplement(Form):
    task: str
    authorized: Literal[True]
    reference: str = Field(min_length=3)
    url: str = Field(min_length=8)
    email: str = Field(default="", pattern=r"^$|^[^\s@]+@[^\s@]+\.[^\s@]+$")
    category: str = ""
    role: Literal["importer", "distributor", "hq", "school", "store", "unknown"] = (
        "unknown"
    )


@router.post("/accounts/{aid}/supplement")
def supplement(aid: str, body: Supplement, s: Workspace):
    """A new, non-exportable observation keeps the original source and approvals intact."""
    a = s.get("account", aid)
    t, _, e = match_info(s, aid, body.task)
    require(not blocked(s, a), "已拒绝或禁止跟进", 403)
    require(
        domain(body.url) and "\\u0000" not in body.model_dump_json(),
        "请检查网址和输入字符",
        422,
    )
    market = a["data"]["market"]
    obs = Observation(
        name=a["data"]["name"],
        observed=now().date(),
        url=body.url,
        email=body.email,
        category=body.category,
        role=body.role,
    )
    row = dict(
        **obs.model_dump(mode="json"),
        market=market,
        source="人工核实",
        kind="supplement",
        origin=e["id"],
        target_role=e["data"].get("target_role"),
        profile=e["data"].get("profile", {}),
        revision=e["data"].get("revision", ""),
    )
    batch = Batch(
        request_id=digest("supplement", aid, body.model_dump(), row["observed"]),
        source=row["source"],
        market=market,
        license_ref=body.reference,
        product=t["product"],
        authorized=True,
        cost=0,
        budget=0,
    )
    prepared = digest("supplement", body.reference), [(a["identity"], row)]
    preview = collect(s, batch, prepared=prepared, commit=False)
    if preview.get("replay"):
        return preview
    batch.preview_hash = preview["hash"]
    return collect(s, batch, prepared=prepared)
