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
    monkeypatch.setattr("api.buyers.quotes.policy.external", lambda *args: None)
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


def discovery_grants(monkeypatch):
    monkeypatch.setenv("BUYER_DISCOVERY_WORKSPACES", "one")
    monkeypatch.setenv("CRM_KILL_SWITCH", "false")
    monkeypatch.setenv(
        "CRM_SOURCE_GRANTS",
        json.dumps(
            {
                k: dict(reference="test-reference", research=True, until="2099-01-01")
                for k in (
                    "sg_acra",
                    "sg_gebiz",
                    "buyer_ai",
                    "company_website",
                    "serper_places",
                    "google_maps",
                )
            }
        ),
    )


def search(**kw):
    return dict(
        dict(source="sg_acra", market="SG", keyword="nail", product=batch()["product"]),
        **kw,
    )


def test_discovery_permissions_dedup_and_recovery(api, monkeypatch):
    from api.buyers import connectors

    discovery_grants(monkeypatch)
    api("/discovery", search(), user="b", code=403)
    api("/discovery", search(), user="e", code=403)
    api("/discovery", search(market="MY"), code=422)
    records = [
        dict(uen="A1", uen_status_desc="Registered", entity_name="Nail Supply"),
        dict(uen="A2", uen_status_desc="Deregistered", entity_name="Nail Test"),
    ]
    monkeypatch.setattr(connectors, "download", lambda spec, page: records)
    first = api("/discovery", search(daily=True))
    assert first["added"] == 1 and first["filtered"] == 1
    job = api("/discovery")["jobs"][0]
    assert job["next_run"] and not job["running"]
    path = "/discovery/" + job["id"]
    assert api(path + "/run", {})["repeated"] == 1
    assert api()["plan"]["used"] == 1
    assert api()["accounts"][0]["intent"] == "unknown"
    api(
        "/export",
        {"task": first["task"], "ids": [api()["accounts"][0]["id"]]},
        code=403,
    )
    records[0]["reg_street_name"] = "East"
    changed = api(path + "/run", {})
    assert changed["added"] == 0 and changed["observations"] == 1

    def offline(*args):
        raise httpx.ConnectError("no secret in response")

    monkeypatch.setattr(connectors, "download", offline)
    assert "无法连接" in api(path + "/run", {})["error"]
    assert api()["plan"]["used"] == 2
    monkeypatch.setenv("CRM_KILL_SWITCH", "true")
    api(path + "/run", {}, code=403)
    api(path, method="DELETE")
    assert not api("/discovery")["jobs"]


def test_graph_uses_real_edges_not_fit(api, monkeypatch):
    from api.buyers import connectors

    discovery_grants(monkeypatch)
    records = [
        dict(
            agency=k,
            tender_no="T-" + k,
            tender_detail_status="Awarded by Items",
            award_date="2/1/2021",
            tender_description="Supply of furniture",
            supplier_name="Supplier ABC",
            awarded_amt="3400",
        )
        for k in ["First", "Second"]
    ]
    monkeypatch.setattr(connectors, "download", lambda spec, page: records)
    result = api("/discovery", search(source="sg_gebiz", keyword="furniture"))
    task = result["task"]
    a, b = api()["accounts"]
    url = "/accounts/" + a["id"]
    net = url + "/network?task=" + task
    graph = api(net)
    assert len(graph["edges"]) == 2
    assert graph["similar"][0]["id"] == b["id"]
    assert {e["supplier"] for e in graph["edges"]} == {"Supplier ABC"}
    assert all(e["name"] != "Supplier ABC" for e in graph["edges"])
    report = api(url + "/research", {"task": task})
    assert "历史采购" in report["intent"] and report["basis"] == "E1"
    api(net, user="b", code=404)
    action = "/accounts/" + b["id"] + "/activity"
    api(action, dict(task=task, event="claim"))
    assert not api(net, user="e")["similar"]
    api(action, dict(task=task, event="refused"))
    assert not api(net)["similar"] and len(api(net)["edges"]) == 1


def test_ai_grounding_and_freshness(api, monkeypatch):
    from api.buyers import analysis

    discovery_grants(monkeypatch)
    task = commit(api, batch())
    path = "/accounts/" + api()["accounts"][0]["id"]
    body = dict(task=task, website=True, ai=True)
    api(path + "/research", body, user="e", code=403)
    for key, value in dict(
        URL="https://ai.example/chat", KEY="fake", MODEL="test"
    ).items():
        monkeypatch.setenv("BUYER_AI_" + key, value)
    monkeypatch.setattr(
        analysis,
        "get_public",
        lambda url, timeout: httpx.Response(
            200,
            request=httpx.Request("GET", url),
            headers={"content-type": "text/html"},
            text="<script>untrusted</script><p>Lab sells LED lamps in bulk. Email team@lab.example</p>",
        ),
    )
    quotes = ["fabricated", "lamp"]

    def model(url, **kwargs):
        messages = kwargs["json"]["messages"]
        assert "team@" not in str(messages) and "untrusted" not in str(messages)
        content = json.dumps(
            dict(
                findings=[
                    dict(
                        evidence="E1",
                        quote=quotes.pop(0),
                        hypothesis="可能有灯具需求",
                        verify="是否需要灯具？",
                        dimension="采购",
                    )
                ]
            )
        )
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json={"choices": [{"message": {"content": content}}]},
        )

    monkeypatch.setattr(analysis.httpx, "post", model)
    assert api(path + "/research", body)["warnings"]
    report = api(path + "/research", body)
    assert report["engine"] == "test" and not report["warnings"]
    assert api(path + "/research", body) == report
    assert "导入声明" in report["intent"]
    for event in ["consent", "sample"]:
        api(path + "/activity", dict(task=task, event=event, note="confirmed"))
    assert "report" not in api(path + "?task=" + task)["match"]
    assert "近期记录" in api(path + "/research", {"task": task})["intent"]
    api(path + "/activity", dict(task=task, event="refused"))
    api(path + "/research", {"task": task}, code=403)


def test_serper_limits_and_no_fake_fallback(api, monkeypatch):
    from api.buyers import connectors

    discovery_grants(monkeypatch)
    query = search(source="serper_places", limit=1)
    api("/discovery", query, code=403)
    monkeypatch.setenv("SERPER_API_KEY", "local-test")
    monkeypatch.setattr(connectors, "download", lambda spec, page: [])
    assert api("/discovery", query)["added"] == 0 and not api()["accounts"]
    monkeypatch.setattr(
        connectors,
        "download",
        lambda spec, page: [
            dict(
                title="Nails " + name,
                address=name,
                type="salon",
                website="javascript:void(0)",
            )
            for name in ["East", "West"]
        ],
    )
    assert api("/discovery", query)["added"] == 1
    assert api("/discovery", query)["added"] == 1
    assert len(api()["accounts"]) == 2
    a = api()["accounts"][0]
    assert not api("/accounts/" + a["id"] + "?task=" + a["task"])["evidence"]["url"]


def test_postgres_crm_bridge_and_recurring_lease(monkeypatch):
    """Use an isolated workspace and remove its rows even if assertions fail."""
    import os
    import uuid

    if not os.getenv("DATABASE_URL"):
        pytest.skip("Requires an isolated migrated PostgreSQL database")
    from api.buyers import connectors, discovery
    from b2b_core.database import SessionLocal
    from b2b_core.models import AcquisitionTask, Lead
    from b2b_core.policy import sources

    discovery_grants(monkeypatch)
    workspace = "test_" + uuid.uuid4().hex
    token = uuid.uuid4().hex
    monkeypatch.setenv(
        "BUYER_MEMBERS",
        json.dumps({token: dict(user="local", role="admin", workspace=workspace)}),
    )
    monkeypatch.setenv("BUYER_LEGACY_WORKSPACE", workspace)
    monkeypatch.setenv("BUYER_DISCOVERY_WORKSPACES", workspace)
    calls = []

    def page(spec, index):
        calls.append(index)
        return [dict(uen="A1", uen_status_desc="Registered", entity_name="Nail Test")]

    monkeypatch.setattr(connectors, "download", page)
    tid = uuid.uuid4()
    lid = uuid.uuid4()
    with SessionLocal() as db:
        try:
            db.add(
                AcquisitionTask(
                    id=tid,
                    country_market="Singapore",
                    target_industry="salon",
                    my_product="test",
                    status="COMPLETED",
                    is_demo=False,
                    sources_json=["google_maps"],
                    source_policy=sources(["google_maps"]),
                )
            )
            db.flush()
            db.add(
                Lead(
                    id=lid,
                    company_name="CRM test",
                    task_id=tid,
                    is_demo=False,
                    research_origin="LIVE",
                    notes="keep",
                )
            )
            db.add(
                Lead(
                    company_name="excluded",
                    task_id=tid,
                    is_demo=False,
                    research_origin="UNVERIFIED",
                )
            )
            db.commit()
            with TestClient(
                app, headers={"Authorization": "Bearer " + token}
            ) as client:

                def call(path="", body=None):
                    res = client.request(
                        "POST" if body else "GET", ROOT + path, json=body
                    )
                    assert res.status_code == 200, res.text
                    return res.json()

                assert str(tid) in {item["id"] for item in call("/discovery")["legacy"]}
                body = dict(
                    batch(kind="legacy", legacy_task=str(tid)), exportable=False
                )
                preview = call("/import", body)
                assert preview["total"] == 1
                task = call("/import", dict(body, preview_hash=preview["hash"]))["task"]
                path = "/accounts/" + call()["accounts"][0]["id"]
                assert call(path + "?task=" + task)["crm"][0]["id"] == str(lid)
                for _ in range(2):
                    call(path + "/crm", dict(task=task))
                call(path + "/activity", dict(task=task, event="refused"))
                lead = db.get(Lead, lid)
                assert (
                    lead.status == "DISQUALIFIED"
                    and lead.notes.startswith("keep")
                    and lead.notes.count("[Buyer Studio") == 1
                )
                assert call("/discovery", search(daily=True))["added"] == 1
                table = T["search"]

                def expire():
                    db.execute(
                        table.update()
                        .where(table.c.workspace == workspace)
                        .values(next_run=now() - timedelta(minutes=2), lease="lost")
                    )
                    db.commit()

                expire()
                assert discovery.tick(db, workspace=workspace)
                assert not discovery.tick(db, workspace=workspace) and calls == [0, 0]
                expire()
                monkeypatch.setenv("CRM_SOURCE_GRANTS", "{}")
                assert discovery.tick(db, workspace=workspace)
                assert calls == [0, 0]
                assert call("/discovery")["jobs"][0]["runs"][0]["error"]
                assert not call("/discovery")["legacy"]
        finally:
            db.rollback()
            for table in reversed(T["account"].metadata.sorted_tables):
                db.execute(table.delete().where(table.c.workspace == workspace))
            db.execute(sa.delete(Lead).where(Lead.task_id == tid))
            db.execute(sa.delete(AcquisitionTask).where(AcquisitionTask.id == tid))
            db.commit()


def test_supplement_keeps_source_separate(api):
    task = commit(api, batch())
    a = api()["accounts"][0]
    path = "/accounts/" + a["id"]
    body = dict(
        task=task,
        authorized=True,
        url="https://company.example",
        email="team@company.example",
        reference="test-reference",
    )
    api(path + "/supplement", body, user="v", code=403)
    api(path + "/supplement", body, user="b", code=404)
    new = api(path + "/supplement", body)["task"]
    assert new != task and api(path + "/supplement", body)["replay"]
    assert len(api()["accounts"]) == 1
    detail = api(path + "?task=" + new)
    assert len(detail["observations"]) == 2 and not detail["opportunity"].get("consent")
    assert api(path + "?task=" + task)["evidence"]["email"] == "team@lab.example"
    api("/export", dict(task=new, ids=[a["id"]]), code=403)
    api(path + "/activity", dict(task=new, event="refused"))
    api(path + "/supplement", body, code=403)


def test_buyer_pilot_setup_never_replaces_grants_or_tokens(
    tmp_path, monkeypatch, capsys
):
    from pathlib import Path
    import runpy

    init = runpy.run_path(
        str(Path(__file__).resolve().parents[3] / "scripts" / "phase0_setup.py")
    )["initialize"]
    for key in ["CRM_SOURCE_GRANTS", "BUYER_MEMBERS", "BUYER_DISCOVERY_WORKSPACES"]:
        monkeypatch.delenv(key, raising=False)
    (tmp_path / ".env.example").write_text(
        "CRM_SOURCE_GRANTS='{}'\nBUYER_MEMBERS=\nKEEP=ok\n"
    )
    init(tmp_path, buyer_sg=True)
    data = (tmp_path / ".env").read_text()
    env = dict(line.split("=", 1) for line in data.splitlines())
    token = next(iter(json.loads(env["BUYER_MEMBERS"].strip("'"))))
    assert len(token) >= 32 and token not in capsys.readouterr().out
    assert set(json.loads(env["CRM_SOURCE_GRANTS"].strip("'"))) == {
        "sg_gebiz",
        "sg_acra",
    }
    assert env["KEEP"] == "ok"
    with pytest.raises(SystemExit):
        init(tmp_path, buyer_sg=True)
    init(tmp_path)
    assert (tmp_path / ".env").read_text() == data
