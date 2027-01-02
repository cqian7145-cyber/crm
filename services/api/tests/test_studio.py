"""Same black-box SaaS journey against local SQLite and a disposable RLS database."""

import json
import os
import secrets
from datetime import timedelta

import httpx
import pytest
import sqlalchemy as sa
from api.buyers import cloud, connectors, planner, provision, tenancy
from api.buyers.store import T, now
from b2b_core.database import engine, get_db
from fastapi import Request
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool


@pytest.fixture
def studio(monkeypatch):
    pg = os.getenv("STUDIO_TEST_PG") == "1"
    if pg:
        password = secrets.token_hex(32)
        with engine.begin() as c:
            # Only run in a new disposable database created for this suite.
            assert not sa.inspect(c).has_table("studio_workspace")
            T["account"].metadata.create_all(c)
            tenancy.W.metadata.create_all(c)
            provision.provision(c, password)
        db = sa.create_engine(
            engine.url.set(username="studio_runtime", password=password),
            pool_size=1,
            max_overflow=0,
        )
        with db.connect() as c:
            provision.check(c)
    else:
        db = sa.create_engine(
            "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
        )
        T["account"].metadata.create_all(db)
        tenancy.W.metadata.create_all(db)

    def database():
        with Session(db) as s:
            yield s

    def user(request: Request):
        uid = request.headers["test-user"]
        return uid, uid + "@example.org"

    monkeypatch.setitem(cloud.app.dependency_overrides, get_db, database)
    monkeypatch.setitem(cloud.app.dependency_overrides, tenancy.identity, user)
    monkeypatch.setenv("STUDIO_MODE", "1")
    monkeypatch.setenv("BUYER_DISCOVERY_WORKSPACES", "*")
    monkeypatch.setenv(
        "CRM_SOURCE_GRANTS",
        json.dumps(
            {
                k: dict(research=True, until="2099-01-01", reference="test-license")
                for k in connectors.DATASETS
            }
        ),
    )
    monkeypatch.delenv("CRM_KILL_SWITCH", raising=False)
    client = TestClient(cloud.app)

    def api(path, body=None, *, u="alice", w="", code=200, method=None):
        r = client.request(
            method or ("POST" if body is not None else "GET"),
            "/api/" + path,
            json=body,
            headers={"test-user": u, "X-Workspace": w},
        )
        assert r.status_code == code, (r.status_code, r.text)
        return r.json()

    yield api, db
    client.close()
    db.dispose()


def test_journey(studio, monkeypatch):
    api, db = studio
    api("session", code=404)
    api("buyers/discovery", code=404)
    api("buyers", code=403)
    w = api("studio/workspaces", {"name": "Team"})["workspace"]
    api("studio/workspaces", {"name": "Duplicate"}, code=409)
    other = api("studio/workspaces", {"name": "Other"}, u="bob")["workspace"]
    assert api("studio/me")["workspaces"] == [
        dict(workspace=w, name="Team", role="owner")
    ]
    api("buyers", w=other, code=403)
    code = api("studio/invitations", dict(email="bob@example.org", role="viewer"), w=w)
    api("studio/join", code, u="mallory", code=403)
    api("studio/join", code, u="bob")
    api("studio/join", code, u="bob", code=403)
    api("studio/members", u="bob", w=w, code=403)
    api("buyers/plans", {}, u="bob", w=w, code=403)
    api("buyers", u="bob", w=w)
    api("studio/members/bob", w=w, method="DELETE")
    api("buyers", u="bob", w=w, code=403)
    spec = dict(
        role="distributor",
        limit=10,
        product=dict(
            sku="test",
            category="照明",
            spec="12W",
            moq=5,
            capacity=50,
            currency="USD",
            cents=200,
            markets=["SG"],
        ),
    )
    path = "buyers/plans"
    minimal = dict(
        spec, product=dict(sku="LED", category="照明", currency="SGD", markets=["SG"])
    )
    assert api(path + "/preview", minimal, w=w)["steps"]
    plan = api(path + "/preview", spec, w=w)
    assert plan["steps"][0]["keyword"] == "lighting"
    body = dict(**spec, preview=plan["preview"], request_id="company-run")
    job = api(path, body, w=w)
    assert api(path, body, w=w) == job
    assert not api(path, w=other, u="bob")

    def fetch(spec, page):
        if spec.source == "sg_gebiz":
            raise httpx.ConnectError("offline")
        return [
            dict(entity_name="LIGHTING LAB", uen_status_desc="Registered", uen="UEN123")
        ] * 2

    monkeypatch.setattr(connectors, "download", fetch)
    with Session(db) as s:
        if db.dialect.name == "postgresql":
            assert s.scalars(sa.text("select * from public.studio_due()")).all() == [w]
        planner.work(s, w)
        planner.work(s, w)
    result = api(path, w=w)[0]
    assert result["count"] == 1 and result["state"] == "partial"
    assert not api("buyers", w=other, u="bob")["accounts"]
    a = api("buyers", w=w)["accounts"][0]
    assert a["intent_state"] == "UNKNOWN" and a["completeness"] == 0.2
    account = "buyers/accounts/" + a["id"]
    task = dict(task=a["task"])
    api(account + "?task=" + a["task"], w=other, u="bob", code=404)
    report = api(account + "/research", task, w=w)
    assert "UEN123" in report["facts"][0]["url"] and report["intent_state"] == "UNKNOWN"
    today = now().date()
    record = dict(
        **task,
        excerpt="Buyer requests a sample of SKU test",
        url="https://example.org/request",
        verified=True,
        event="sample",
        observed=str(today),
        expires=str(today),
    )
    api(
        account + "/verify",
        dict(record, observed=str(today + timedelta(days=1))),
        w=w,
        code=422,
    )
    api(account + "/verify", record, w=w)
    assert api(account + "/research", task, w=w)["intent_state"] == "CONFIRMED"
    api(account + "/verify", dict(record, event="withdrawn"), w=w)
    assert api("buyers", w=w)["accounts"][0]["intent_state"] == "WITHDRAWN"
    body.update(
        request_id="cancel-run", preview=api(path + "/preview", spec, w=w)["preview"]
    )
    jid = api(path, body, w=w)["id"]

    def cancel(*args):
        api(path + "/" + jid, w=w, method="DELETE")
        return fetch(*args)

    monkeypatch.setattr(connectors, "download", cancel)
    with Session(db) as s:
        planner.work(s, w)
    assert api(path, w=w)[0]["state"] == "cancelled"
    assert api("buyers", w=w)["plan"]["used"] == 1
    if db.dialect.name == "postgresql":
        with Session(db) as s:
            table = T["account"]
            tenancy.bind(s, "alice", w)
            assert s.scalar(sa.select(table.c.id)) == a["id"]
            s.commit()
            tenancy.bind(s, "bob", other)
            assert not s.scalar(sa.select(table.c.id))
            with pytest.raises(sa.exc.DBAPIError):
                s.execute(
                    table.insert().values(
                        workspace=w,
                        id="invalid",
                        created=now(),
                        identity="bad",
                        data={},
                    )
                )
        with db.connect() as c:
            assert not c.scalar(sa.select(table.c.id))


def test_no_anonymous_or_spoofed_user(monkeypatch):
    client = TestClient(cloud.app)
    client.headers.pop("authorization", None)
    assert client.get("/api/studio/me").status_code == 401
    monkeypatch.setenv("SUPABASE_URL", "https://example.org")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "public")
    monkeypatch.setattr(httpx, "get", lambda *args, **kwargs: httpx.Response(401))
    assert (
        client.get(
            "/api/studio/me", headers={"Authorization": "Bearer " + "a" * 40}
        ).status_code
        == 401
    )


def test_quality_boundaries():
    from api.buyers.quality import claims, status
    from api.buyers.research import assess

    today = now().date()
    row = dict(
        kind="csv",
        market="SG",
        name="Example",
        target_role="distributor",
        role="distributor",
        category="lighting",
        outlets=5,
        spec="12W",
        need=100,
        url="https://example.org",
        registration="ID",
        trade_ref="",
        address="",
        observed=str(today),
        intent="inquiry",
    )
    product = dict(
        category="lighting", markets=["SG"], moq=20, capacity=500, spec="12W"
    )
    score = assess(product, row)
    assert (
        score["fit"] == 100
        and score["completeness"] == 1
        and status(row, {}) == "UNKNOWN"
    )
    assert assess(product, dict(row, role="importer"))["fit"] == 75
    assert status(dict(row, kind="sg_gebiz", trade_ref="award"), {}) == "HISTORICAL"
    assert status(row, {}, now()) == "SIGNAL"
    assert (
        status(
            row,
            {
                "confirmation": {
                    "event": "rfq",
                    "expires": str(today - timedelta(days=1)),
                }
            },
        )
        == "EXPIRED"
    )
    fact = dict(kind="csv", source="官网摘录", text="LED lighting", id="E1")
    assert not claims(product, [], [fact])
    assert (
        "lighting"
        in claims(dict(category="照明"), [], [dict(fact, kind="website")])[0]["text"]
    )
