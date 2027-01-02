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
    api("buyers/catalog/products", {}, u="bob", w=w, code=403)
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

    catalog_flow(api, db, w, other, monkeypatch)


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


def catalog_flow(api, db, w, other, monkeypatch):
    from api.buyers import understanding

    root = "buyers/catalog"

    def call(path="", body=None, **kw):
        return api(root + path, body, w=w, **kw)

    result = call()
    assert set(result["templates"]) == {"craft", "wood", "toy", "home", "industrial"}
    assert all(sum(v["weights"].values()) == 100 for v in result["templates"].values())
    supplier = dict(
        name="花溪样本",
        location="贵阳",
        kind="工坊",
        category="刺绣",
        capacity=300,
        days=10,
    )
    call("/suppliers", dict(supplier, verified=True), code=422)
    vendor = call("/suppliers", supplier)
    asset = dict(
        name="sample.png",
        base64="iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=",
    )
    image = call("/assets", asset)["id"]
    assert image == call("/assets", asset)["id"]
    assert call("/assets/" + image)["base64"] == asset["base64"]
    api(root + "/assets/" + image, u="bob", w=other, code=404)
    call("/assets", dict(name="test", base64="YWJj"), code=422)
    item = dict(
        name="刺绣收纳包",
        sku="GY-1",
        category="文创",
        industry="craft",
        currency="CNY",
        markets=["SG"],
        suppliers=[vendor["id"]],
        assets=[image],
    )
    api(root + "/products", item, w=other, u="bob", code=422)
    api(root + "/products", dict(item, assets=[]), w=other, u="bob", code=404)
    call("/understand", dict(image=image, external=True), code=422)
    local = call("/understand", dict(text="苗绣收纳包"))
    assert local["draft"]["industry"] == "craft"
    for text, industry, term in [
        ("贵州蜡染包", "craft", "batik bag"),
        ("木雕工艺品", "wood", "wood carving"),
        ("木质雕刻工艺玩具", "toy", "wooden toys"),
        ("轻工收纳用品", "home", "storage organizer"),
        ("五金配件", "industrial", "hardware"),
    ]:
        draft = call("/understand", dict(text=text))["draft"]
        assert draft["industry"] == industry and draft["keywords"] == [term]
    call("/products", dict(item, keywords=["无效搜索词"]), code=422)
    assert call("/understand", dict(image=image, external=True, authorized=True))[
        "warnings"
    ]
    grants = json.loads(os.environ["CRM_SOURCE_GRANTS"])
    for name in ("product_ai", "product_page"):
        grants[name] = dict(research=True, reference="test", until="2099-01-01")
    monkeypatch.setenv("CRM_SOURCE_GRANTS", json.dumps(grants))
    monkeypatch.setenv("PRODUCT_AI_URL", "https://example.org/test")
    monkeypatch.setenv("PRODUCT_AI_MODEL", "vision")
    monkeypatch.setenv("BUYER_AI_KEY", "other-provider")
    monkeypatch.delenv("PRODUCT_AI_KEY", raising=False)
    with monkeypatch.context() as ctx:
        ctx.setattr(
            httpx, "post", lambda *a, **kw: pytest.fail("partial config must not send")
        )
        assert call("/understand", dict(image=image, external=True, authorized=True))[
            "warnings"
        ]
    monkeypatch.setenv("PRODUCT_AI_KEY", "mock")
    calls = []

    def infer(url, **opts):
        calls.append(opts["json"])
        assert "data:image/png;base64," in str(opts["json"])
        assert "花溪样本" not in str(opts["json"])
        draft = dict(
            name="刺绣收纳包",
            english="embroidered pouch",
            industry="craft",
            category="文创",
            keywords=["pouch"],
            uses=["礼品"],
        )
        if len(calls) > 1:
            draft["price"] = 500
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json={"choices": [{"message": {"content": json.dumps(draft)}}]},
        )

    monkeypatch.setattr(httpx, "post", infer)
    body = dict(image=image, external=True, authorized=True)
    ai = call("/understand", body)
    assert ai["engine"] == "vision" and not ai["warnings"]
    assert call("/understand", body)["cached"] and len(calls) == 1
    assert call("/understand", dict(body, text="different"))["warnings"]
    monkeypatch.setattr(understanding, "website", lambda url: "苗绣收纳包")
    assert (
        call("/understand", dict(url="https://example.org/item", authorized=True))[
            "draft"
        ]["industry"]
        == "craft"
    )
    call("/products", dict(item, suggestion=ai["id"]), code=422)
    product = call("/products", dict(item, suggestion=ai["id"], confirmed=True))
    call("/assets/" + image, method="DELETE", code=409)
    call("/products", dict(item, sku="gy-1"), code=409)
    saved = dict(item, version=1, sku="GY-2")
    url = "/products/" + product["id"]
    call(url, saved, method="PUT")
    call(url, saved, method="PUT", code=409)
    call(
        "/suppliers/" + vendor["id"],
        dict(supplier, capacity=600, version=1),
        method="PUT",
    )
    history = call(url + "/history")
    assert len(history) == 2 and history[-1]["snapshots"][0]["capacity"] == 300
    assert history[-1]["confirmed_by"] == "alice"
    assert history[-1]["original"]["draft"] == ai["draft"]
    assert history[0]["original"] is None
    api(root + url + "/history", w=other, u="bob", code=404)
    assert not api(root, w=other, u="bob")["products"]
    csv = "sku,name,category,supplier,industry\nB2,刺绣包,文创,花溪样本,craft"
    pre = call("/import", dict(content=csv))
    call("/import", dict(content=csv + "\nB3,X,Y,,", preview=pre["preview"]), code=409)
    assert len(call()["products"]) == 1
    call("/import", dict(content=csv, preview=pre["preview"]))
    assert len(call()["products"]) == 2
    search = dict(
        product={k: product[k] for k in planner.Product.model_fields},
        role="distributor",
        industry="craft",
        revision=product["revision"],
    )
    plans = "buyers/plans"
    api(plans + "/preview", search, u="bob", w=other, code=404)
    api(plans + "/preview", dict(search, industry="toy"), w=w, code=409)
    api(plans + "/preview", dict(search, role="school"), w=w, code=422)
    preview = api(plans + "/preview", search, w=w)
    assert preview["steps"][0]["keyword"] == "embroidered pouch"
    api(plans, dict(search, preview=preview["preview"], request_id="p1-version"), w=w)

    def rows(spec, page):
        if spec.source == "sg_gebiz":
            return []
        return [
            dict(
                entity_name="EMBROIDERED POUCH " + suffix,
                uen_status_desc="Registered",
                uen=suffix,
            )
            for suffix in ("Example", "Sewing Class")
        ]

    monkeypatch.setattr(connectors, "download", rows)
    with Session(db) as s:
        planner.work(s, w)
        planner.work(s, w)
    job = api(plans, w=w)[0]
    assert (
        job["count"] == 1
        and job["results"][0]["excluded"] == 1
        and job["sku"] == "GY-1"
    )
    assert api("buyers", w=w)["tasks"][0]["revision"] == product["revision"]
    if db.dialect.name == "postgresql":
        with Session(db) as s:
            tenancy.bind(s, "bob", other)
            for k in (
                "supplier",
                "product",
                "revision",
                "asset",
                "supply",
                "suggestion",
            ):
                assert not s.scalar(sa.select(tenancy.D[k].c.id))


@pytest.mark.parametrize("key", ["craft", "wood", "toy", "home", "industrial"])
def test_profile_scoring_requires_observations(key):
    from api.buyers.industries import rules
    from api.buyers.research import Observation, assess

    profile = rules(key)
    product = dict(category="其他品类", spec="A", markets=["SG"], moq=20, capacity=50)
    row = Observation(name="Example", observed=now().date()).model_dump(mode="json")
    row.update(kind="sg_acra", market="SG", profile=profile, target_role="distributor")
    initial = assess(product, row)
    assert initial["points"]["角色"] == initial["points"]["品类"] == 0
    observed = dict(
        row,
        category=profile["terms"][0],
        role="distributor",
        outlets=4,
        spec="A",
        need=30,
        registration="001",
        url="https://example.org/",
    )
    matched = assess(product, observed)
    assert matched["points"] == profile["weights"] and matched["fit"] == 100
    assert matched["intent"] == initial["intent"] == "unknown"
    assert matched["rubric"] == profile["version"]
    assert assess(product, dict(observed, need=60))["points"]["规格与起订量"] == 0
