"""Offline API integration tests. All organizations and outcomes are synthetic."""

import json
from datetime import timedelta

import httpx
import pytest
import sqlalchemy as sa
from api.buyers.app import app
from api.buyers.research import identity
from api.buyers.store import T, now
from b2b_core.database import get_db
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

ROOT = "/api/buyers"
DAY = now().date().isoformat()
HEADER = "name,observed,url,address,role,registration,category,outlets,need,spec,email,intent,trade_ref\n"
ROW = f"Lab,{DAY},https://lab.example,West,importer,SG123,lamp,4,30,UV,team@lab.example,inquiry,T1\n"


def batch(i=1, text=ROW, **kw):
    return dict(
        request_id=f"batch-{i:03}",
        source="Licensed",
        market="SG",
        license_ref="ref-101",
        authorized=True,
        exportable=True,
        content=HEADER + text,
        product={
            "sku": "SKU01",
            "category": "lamp",
            "spec": "UV",
            "moq": 10,
            "capacity": 1000,
            "cents": 1500,
            "currency": "USD",
            "markets": ["SG"],
        },
        cost=100,
        budget=100,
        **kw,
    )


@pytest.fixture
def api(monkeypatch):
    for key in (
        "LEGACY_WORKSPACE",
        "PLANS",
        "EXPANSION",
        "AI_URL",
        "DOCUSEAL_URL",
        "DOCUSEAL_KEY",
    ):
        monkeypatch.delenv("BUYER_" + key, raising=False)
    members = {
        k * 32: {"user": k, "workspace": w, "role": r}
        for k, w, r in [
            ("a", "one", "admin"),
            ("e", "one", "editor"),
            ("v", "one", "viewer"),
            ("b", "two", "admin"),
        ]
    }
    monkeypatch.setenv("BUYER_MEMBERS", json.dumps(members))
    engine = sa.create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )

    @sa.event.listens_for(engine, "connect")
    def fk(conn, _):
        conn.execute("PRAGMA foreign_keys=ON")

    T["account"].metadata.create_all(engine)

    def db():
        with Session(engine) as connection:
            yield connection

    app.dependency_overrides[get_db] = db
    with TestClient(app) as client:

        def call(path="", body=None, user="a", code=200, method=None):
            res = client.request(
                method or ("GET" if body is None else "POST"),
                ROOT + path,
                json=body,
                headers={"Authorization": "Bearer " + user * 32},
            )
            assert res.status_code == code, res.text
            return res.json()

        yield call
    app.dependency_overrides.clear()
    engine.dispose()


def commit(api, b):
    view = api("/import", b)
    return api("/import", dict(**b, preview_hash=view["hash"]))["task"]


def test_preview_idempotency_and_reuse(api):
    b = batch(text=ROW + ROW.replace("West", "East"))
    view = api("/import", b)
    assert view["unique"] == 1 and api()["accounts"] == []
    api("/import", dict(b, cost=0, preview_hash=view["hash"]), code=409)
    task = commit(api, b)
    assert api("/import", dict(b, preview_hash=view["hash"]))["replay"]
    aid = api()["accounts"][0]["id"]
    second = commit(api, batch(2))
    assert task != second and api()["tasks"][0]["reuse"] == 1
    assert api()["plan"]["used"] == 3
    assert len(api(f"/accounts/{aid}?task={task}")["locations"]) == 2
    assert api()["accounts"][0]["fit"] == 100
    assert api()["stats"][0]["p20"] is None


def test_gates(api, monkeypatch):
    api("/import", dict(batch(), authorized=False), code=422)
    api("/import", dict(batch(), budget=1), code=409)
    api("/import", batch(text=ROW * 101), code=429)
    api("/import", batch(kind="trade"), code=403)
    api("/import", batch(kind="legacy"), code=403)
    api("/import", batch(text=ROW.replace("importer", "invented")), code=422)
    monkeypatch.setenv("BUYER_EXPANSION", "1")
    api("/import", batch(kind="trade", text=ROW.replace("importer", "store")), code=422)
    commit(api, dict(batch(kind="trade"), market="HK"))
    assert api()["accounts"][0]["fit"] == 85


def test_roles_and_erasure(api):
    task = commit(api, batch())
    aid = api()["accounts"][0]["id"]
    path = "/accounts/" + aid
    api(user="x", code=401)
    assert api(user="b")["accounts"] == []
    api(path + "?task=" + task, user="b", code=404)
    api(path + "/activity", {"task": task, "event": "claim"}, user="v", code=403)
    api(path + "/activity", {"task": task, "event": "claim"})
    assert not api(user="e")["accounts"]
    api(path + "?task=" + task, user="e", code=404)
    api(path + "/activity", {"task": task, "event": "share"})
    assert api(user="e")["accounts"]
    api("/export", {"task": task, "ids": [aid]}, user="e", code=403)
    assert "email" not in api("/export", {"task": task, "ids": [aid]})[0]
    api(path, method="DELETE")
    api(path + "?task=" + task, code=404)
    assert api()["accounts"] == []


def test_watch_and_cost(api):
    w = api("/watch", {"keyword": "lab"})["id"]
    task = commit(api, dict(batch(), exportable=False))
    aid = api()["accounts"][0]["id"]
    api("/export", {"ids": [aid], "task": task}, code=403)
    commit(api, dict(batch(2), exportable=False))
    assert len(api()["alerts"]) == 1
    api(f"/watch/{w}?enabled=false", method="PUT")
    commit(api, batch(3, ROW.replace("Lab", "Lab HQ")))
    assert len(api()["alerts"]) == 1
    api("/watch/" + w, method="DELETE")
    assert not api()["alerts"] and api()["plan"]["cost"] == 300
    api("/payment", {"reference": "r01", "cents": 200})
    api("/payment", {"reference": "r01", "cents": 200}, code=409)


def test_approval_and_refusal(api):
    task = commit(api, batch())
    p = "/accounts/" + api()["accounts"][0]["id"]

    def act(event, code=200, **kw):
        return api(p + "/activity", dict(task=task, event=event, **kw), code=code)

    act("draft", 409)
    act("fit")
    act("draft")
    did = api(p + "?task=" + task)["match"]["draft"]["id"]
    act("approve", 403, draft_id=did)
    act("consent", note="test evidence")
    act("approve", 409, draft_id="stale")
    act("approve", draft_id=did)
    act("sample", note="trial")
    act("todo", note="check", due=DAY)
    assert api()["due"]
    act("refused")
    act("draft", 403)
    assert not api()["due"]
    api(p, method="DELETE")
    commit(api, batch(2))
    aid = api()["accounts"][0]["id"]
    assert api("/accounts/" + aid + "?task=" + api()["tasks"][0]["id"])["blocked"]


def test_quote_and_ambiguous_submission(api, monkeypatch):
    task = commit(api, batch())
    p = "/accounts/" + api()["accounts"][0]["id"]
    for event in ("fit", "consent"):
        api(p + "/activity", {"task": task, "event": event, "note": "test"})
    data = {
        "task": task,
        "quantity": 30,
        "shipping": 200,
        "term": "FOB",
        "port": "Ningbo",
        "seller": "<Lab>",
        "valid_until": (now().date() + timedelta(days=5)).isoformat(),
        "terms": "Net 30",
    }
    api(p + "/quotes", dict(data, quantity=1), code=409)
    q1 = api(p + "/quotes", data)
    q = api(p + "/quotes", data)
    api(
        p + "/quotes/" + q1["id"],
        {"action": "approve", "number": q1["number"]},
        code=409,
    )
    route = p + "/quotes/" + q["id"]
    api(route, {"action": "approve", "number": q["number"]})
    assert "&lt;Lab&gt;" in api(route)["html"] and "452.00" in api(route)["html"]
    submit = {"action": "submit", "number": q["number"]}
    api(route, submit, code=503)
    monkeypatch.setattr("api.buyers.quotes.policy.external",lambda *args: None)
    monkeypatch.setenv("BUYER_DOCUSEAL_URL", "https://test.invalid")
    monkeypatch.setenv("BUYER_DOCUSEAL_KEY", "test")

    def timeout(*args, **kwargs):
        raise httpx.ReadTimeout("test")

    monkeypatch.setattr(
        "api.buyers.quotes.DocuSealProvider.create_submission_from_html", timeout
    )
    assert api(route, submit)["state"] == "unknown"
    api(route, submit, code=409)

    def fake(*args, **kwargs):
        return httpx.Response(
            200,
            request=httpx.Request("GET", "https://test.invalid"),
            json={
                "id": 42,
                "status": "completed",
                "submitters": [
                    {"external_id": q["number"], "email": "team@lab.example"}
                ],
            },
        )

    monkeypatch.setattr(httpx, "get", fake)
    assert (
        api(route, {"action": "sync", "number": q["number"], "submission_id": "42"})[
            "state"
        ]
        == "signed"
    )


def test_synthetic_matching_pairs():
    for i in range(100):
        row = {
            "name": f"Studio {i}",
            "address": "Mall",
            "registration": "",
            "url": "https://chain.example",
            "email": "",
        }
        other = dict(row, address=" mall " if i % 2 else "Other mall")
        assert (identity("SG", row, "s") == identity("SG", other, "s")) == bool(i % 2)


def test_p20_feedback_and_workflow(api, monkeypatch):
    rows = "".join(ROW.replace("SG123", f"SG{i}") for i in range(20))
    task = commit(api, batch(text=rows))
    items = api()["accounts"]
    for i, a in enumerate(items):
        path = "/accounts/" + a["id"] + "/activity"
        api(path, {"task": task, "event": "fit" if i < 15 else "unfit"})
    assert api()["stats"][0]["p20"] == 0.75
    assert api()["calibration"][0]["precision"] == 0.75
    path = "/accounts/" + items[0]["id"]
    monkeypatch.setenv("BUYER_FOLLOWUPS", "1")
    for event in ["consent", "inquiry", "sample"]:
        api(path + "/activity", {"task": task, "event": event, "note": "test"})
    info = api(path + "?task=" + task)
    assert info["opportunity"]["next_action"] == "核对报价条件"
    assert len([e for e in info["history"] if e["event"] == "todo"]) == 1


def test_localized_market_and_privileges(api, monkeypatch):
    api("/import", batch(), user="e", code=403)
    monkeypatch.setenv("BUYER_EXPANSION", "1")
    b = batch(text=ROW.replace("lamp", "風筒"))
    b["product"].update(category="hair dryer", markets=["HK"])
    b["market"] = "HK"
    commit(api, b)
    assert api()["accounts"][0]["points"]["品类"] == 30
