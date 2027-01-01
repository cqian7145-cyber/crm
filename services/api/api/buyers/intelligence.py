"""Authenticated buyer discovery, research, CRM bridge and relationship routes."""

from typing import Annotated

from fastapi import Depends

from . import analysis, bridge, discovery, network
from .connectors import Search
from .quotes import router
from .research import Form
from .router import match_info
from .store import Store, session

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
