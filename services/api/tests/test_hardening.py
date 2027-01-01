"""Phase 0. Uses the isolated PostgreSQL test database. Never contacts a provider."""

import json
import os
import socket
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from io import BytesIO
from threading import Barrier
from types import SimpleNamespace
from zipfile import ZipFile

import httpx
import pytest
from api import jobs
from api.main import app
from api.upload_guard import LIMIT, validate_file
from b2b_core import policy, public_web
from b2b_core.config import get_settings
from b2b_core.database import SessionLocal
from b2b_core.models import AcquisitionTask, SendingAccount
from b2b_core.phase0_schema import jobs as queue
from b2b_core.phase0_schema import receipts
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import delete, select, text, update


def auth():
    return {"Authorization": "Bearer " + os.environ["CRM_OPERATOR_TOKEN"]}


def test_operator_cookie_and_fail_closed(monkeypatch):
    client = TestClient(app)
    assert client.get("/health").status_code == 200
    assert client.get("/api/settings").status_code == 401
    assert client.get("/openapi.json").status_code == 401
    result = client.post("/api/session", headers=auth())
    assert "HttpOnly" in result.headers["set-cookie"]
    assert client.get("/api/session").json()["authenticated"]
    assert (
        client.delete(
            "/api/session", headers={"Origin": "https://bad.invalid"}
        ).status_code
        == 403
    )
    assert client.delete(
        "/api/session", headers={"Origin": get_settings().cors_origin_list[0]}
    ).is_success
    assert client.get("/api/session").status_code == 401
    monkeypatch.setenv("CRM_OPERATOR_TOKEN", "change_me")
    assert client.get("/api/settings", headers=auth()).status_code == 503
    monkeypatch.setenv("CRM_PRODUCTION", "true")
    with pytest.raises(policy.PolicyDenied):
        policy.validate_startup()


def test_bad_webhook_and_size_limits():
    client = TestClient(app)
    assert client.post("/api/webhooks/typebot?token=x", json={}).status_code == 403
    assert client.post("/api/webhooks/evolution", json={"data": {}}).status_code == 401
    assert (
        client.post(
            "/api/webhooks/evolution", content=b"X" * (2 * 1024 * 1024 + 1)
        ).status_code
        == 413
    )


def test_settings_live_transition_rejected_if_mock_or_disabled(monkeypatch):
    client = TestClient(app)
    monkeypatch.setattr(get_settings(), "mock_llm", True)
    for mode in ["LIVE_FULL", "LIVE_DISCOVERY", "LIVE"]:
        assert (
            client.put(
                "/api/settings", json={"runtime_mode": mode}, headers=auth()
            ).status_code
            == 403
        )
    assert client.get("/api/settings", headers=auth()).json()["runtime_mode"] == "DEMO"
    probe = client.post(
        "/api/settings/test-connection",
        json={"target": "sending_accounts"},
        headers=auth(),
    )
    assert probe.json()["live_ready"] is False


def test_no_plaintext_in_db_or_response():
    pwd = "  " + str(uuid.uuid4()) + "  "
    with SessionLocal() as db:
        row = SendingAccount(
            label="encrypted",
            from_name="test",
            email=f"{uuid.uuid4()}@example.invalid",
            smtp_host="smtp.invalid",
            smtp_username="op",
            smtp_password=pwd,
            imap_host="imap.invalid",
            imap_username="op",
            imap_password=pwd,
        )
        db.add(row)
        db.commit()
        try:
            encrypted = db.execute(
                text(
                    "select smtp_password,imap_password from sending_accounts where id=:id"
                ),
                {"id": row.id},
            ).one()
            assert all(
                x.startswith("mail:v1:") and pwd.strip() not in x for x in encrypted
            )
            assert encrypted[0] != encrypted[1]
            db.refresh(row)
            assert row.smtp_password == row.imap_password == pwd
            result = TestClient(app).get("/api/sending-accounts", headers=auth())
            assert (
                result.is_success
                and pwd.strip() not in result.text
                and "password" not in result.text
            )
        finally:
            db.delete(row)
            db.commit()


@pytest.mark.parametrize("channel", ["mail", "wa", "esign", "buyer-sign", "imap"])
@pytest.mark.parametrize(
    "mode,paused", [("LIVE_DISCOVERY", False), ("DEMO", False), ("LIVE_FULL", True)]
)
def test_no_delivery(monkeypatch, channel, mode, paused):
    monkeypatch.setattr(policy, "mode", lambda db: (mode, paused))
    monkeypatch.setenv("CRM_ALLOW_EXTERNAL", "true")
    with pytest.raises(policy.PolicyDenied):
        policy.external(None, channel)


def test_approval_cannot_change_recipient_or_content(monkeypatch):
    lead = SimpleNamespace(id=uuid.uuid4())
    item = dict(
        recipient="a@example.invalid",
        until="2099-12-31",
        reference="test-only",
        approved=policy.key("approved", "hello"),
    )
    monkeypatch.setenv("CRM_CONTACT_GRANTS", json.dumps({str(lead.id): {"wa": item}}))
    policy.contact_grant(lead, "wa", item["recipient"], "hello")
    for address, body in [
        (item["recipient"], "changed"),
        ("b@example.invalid", "hello"),
    ]:
        with pytest.raises(policy.PolicyDenied):
            policy.contact_grant(lead, "wa", address, body)
    monkeypatch.setenv(
        "CRM_SOURCE_GRANTS",
        json.dumps(
            {"csv": {"reference": "x", "research": True, "until": "2000-01-01"}}
        ),
    )
    for name in ["csv", "missing"]:
        with pytest.raises(policy.PolicyDenied):
            policy.sources([name])
    monkeypatch.setenv("CRM_KILL_SWITCH", "true")
    with SessionLocal() as db, pytest.raises(policy.PolicyDenied):
        policy.check_queue(db)


def test_durable_claim_survives_lost_ack():
    key = policy.key("test", uuid.uuid4())
    start = Barrier(2)

    def attempt(_):
        with SessionLocal() as db:
            start.wait(timeout=10)
            try:
                policy.claim(db, key, "test")
                return True
            except policy.PolicyDenied:
                return False

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(attempt, range(2))) == [False, True]
    with SessionLocal() as db:
        assert (
            db.scalar(select(receipts.c.state).where(receipts.c.key == key))
            == "UNKNOWN"
        )
        assert not policy.reserve(db, key, "test")
        db.execute(delete(receipts).where(receipts.c.key == key))
        db.commit()


@pytest.mark.parametrize("cancelled", [True, False])
def test_two_workers_recover_stale_job_once(monkeypatch, cancelled):
    calls = []

    async def run(tid, **opts):
        calls.append(tid)
        return SimpleNamespace(status="COMPLETED", cancel_requested=False)

    monkeypatch.setattr(jobs, "run_acquisition_task_async", run)
    with SessionLocal() as db:
        row = AcquisitionTask(
            country_market="SG",
            my_product="test",
            target_industry="test",
            target_count=1,
            sources_json=["google_maps"],
            is_demo=True,
            status="PENDING",
            cancel_requested=cancelled,
        )
        db.add(row)
        jobs.enqueue(db, row)
        db.execute(
            update(queue)
            .where(queue.c.task_id == row.id)
            .values(
                state="RUNNING", lease_until=datetime.now(UTC) - timedelta(minutes=1)
            )
        )
        db.commit()
        try:
            with ThreadPoolExecutor(2) as pool:
                assert sorted(pool.map(jobs.execute, [row.id, row.id])) == [False, True]
            assert calls == ([] if cancelled else [row.id])
            assert db.scalar(
                select(queue.c.state).where(queue.c.task_id == row.id)
            ) == ("CANCELLED" if cancelled else "DONE")
        finally:
            db.delete(row)
            db.commit()


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1",
        "http://[::1]",
        "https://169.254.169.254/",
        "file:///etc/hosts",
        "https://a:b@example.com",
        "http://localhost:8080",
    ],
)
def test_reject_unsafe_url(url):
    with pytest.raises(ValueError):
        public_web.resolve(url)


def test_redirect_revalidates_and_pins(monkeypatch):
    def lookup(host, *a, **kw):
        return [
            (
                None,
                None,
                None,
                None,
                ("93.184.216.34" if host == "public.test" else "10.0.0.1", 443),
            )
        ]

    monkeypatch.setattr(socket, "getaddrinfo", lookup)
    seen = []

    def send(self, request, **kwargs):
        req = request
        seen.append((req.url.host, req.headers["host"], req.extensions["sni_hostname"]))
        return httpx.Response(
            302, headers={"location": "http://internal.test"}, request=req
        )

    monkeypatch.setattr(httpx.Client, "send", send)
    with pytest.raises(ValueError):
        public_web.get_public("https://public.test")
    assert seen == [("93.184.216.34", "public.test", "public.test")]


def test_document_type_traversal_and_size():
    buf = BytesIO()
    with ZipFile(buf, "w") as z:
        for name in ("[Content_Types].xml", "xl/workbook.xml", "../file"):
            z.writestr(name, "")
    for name, data in [
        ("x.xlsx", buf.getvalue()),
        ("x.pdf", b"exe"),
        ("../x.pdf", b"%PDF-%%EOF"),
        ("x.pdf", b"a" * (LIMIT + 1)),
    ]:
        with pytest.raises(HTTPException):
            validate_file(name, data)


def test_repeated_task_request_and_conflict(monkeypatch):
    monkeypatch.setenv("CRM_DEDICATED_WORKER", "true")
    client = TestClient(app)
    headers = dict(auth(), **{"Idempotency-Key": str(uuid.uuid4())})
    body = dict(
        my_product="sample",
        country_market="SG",
        target_industry="retail",
        target_count=1,
    )
    first = client.post("/api/tasks", headers=headers, json=body)
    assert first.status_code == 201
    tid = uuid.UUID(first.json()["id"])
    try:
        assert client.post("/api/tasks", headers=headers, json=body).json()[
            "id"
        ] == str(tid)
        body["target_count"] = 2
        assert client.post("/api/tasks", headers=headers, json=body).status_code == 409
    finally:
        with SessionLocal() as db:
            db.execute(delete(AcquisitionTask).where(AcquisitionTask.id == tid))
            db.commit()


def test_resume_100_after_process_loss(monkeypatch):
    from b2b_core.models import Lead
    from api.task_orchestrator import default_stage_status

    calls = []

    async def research(db, lead, **kwargs):
        calls.append(lead.id)
        lead.research_status = "COMPLETED"
        db.commit()

    monkeypatch.setattr("api.task_orchestrator.research_lead_for_studio", research)
    with SessionLocal() as db:
        row = AcquisitionTask(
            country_market="SG",
            my_product="sample",
            target_industry="retail",
            target_count=100,
            sources_json=["google_maps"],
            is_demo=True,
            status="RESEARCHING",
            stage_status_json=default_stage_status(),
        )
        db.add(row)
        jobs.enqueue(db, row, auto_research=True, auto_generate_plans=False)
        leads = [
            Lead(
                company_name=f"Fixture {idx}",
                task_id=row.id,
                is_demo=True,
                research_status="COMPLETED" if idx < 80 else "PENDING",
            )
            for idx in range(100)
        ]
        db.add_all(leads)
        db.execute(
            update(queue)
            .where(queue.c.task_id == row.id)
            .values(
                state="RUNNING",
                attempts=1,
                lease_until=datetime.now(UTC) - timedelta(minutes=1),
            )
        )
        db.commit()
        try:
            assert jobs.execute(row.id)
            db.refresh(row)
            assert row.status == "COMPLETED", row.error_message
            assert len(calls) == 20 and set(calls) == {lead.id for lead in leads[80:]}
            assert row.researched_count == 100
            assert jobs.execute(row.id) is False
        finally:
            db.execute(delete(Lead).where(Lead.task_id == row.id))
            db.delete(row)
            db.commit()


def test_one_remaining_mail_slot(monkeypatch):
    with SessionLocal() as db:
        account = SendingAccount(
            label="cap",
            from_name="test",
            email=f"{uuid.uuid4()}@example.invalid",
            smtp_host="smtp.invalid",
            smtp_username="op",
            smtp_password="x",
            daily_limit=1,
            imap_host="imap.invalid",
            imap_username="op",
            imap_password="x",
        )
        db.add(account)
        db.commit()
        start = Barrier(2)

        def use(_):
            with SessionLocal() as other:
                candidate = other.get(SendingAccount, account.id)
                start.wait(timeout=10)
                try:
                    policy.hold_capacity(other, candidate)
                    other.commit()
                    return True
                except policy.PolicyDenied:
                    return False

        try:
            with ThreadPoolExecutor(2) as pool:
                assert sorted(pool.map(use, range(2))) == [False, True]
            db.refresh(account)
            assert account.sent_today == 1
        finally:
            db.delete(account)
            db.commit()
