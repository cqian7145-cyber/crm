"""P0-2 tests:
- Non-blocking async task execution, 6-stage state transitions & SSE /events stream
- Per-lead fault isolation (single failure never aborts batch) & failed-only retry
- Cooperative task cancellation via POST /api/tasks/{id}/cancel
- Unified 6-source discovery (WebDirectoryDiscoveryProvider + BuyerIntent + cross-source dedup)
- Exact funnel counter reconciliation
"""

from __future__ import annotations

import time
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from b2b_core.database import SessionLocal
from b2b_core.enums import EmailVerificationStatus
from b2b_core.models import (
    AcquisitionTask,
    IntentSignal,
    Lead,
    OutreachPlan,
    SystemSettings,
)
from enricher.verifier_client import EmailVerifierClient, VerificationResult
from api.discovery import (
    DiscoveryProviderError,
    WebDirectoryDiscoveryProvider,
    extract_companies_from_directory_markdown,
)
from api.main import app


class DeterministicVerifier(EmailVerifierClient):
    def __init__(self) -> None:
        super().__init__("http://fake-verifier:8081")

    def verify_batch(self, emails: list[str]) -> list[VerificationResult]:
        out: list[VerificationResult] = []
        for raw in emails:
            email = raw.strip().lower()
            is_catch_all = "catchall" in email
            is_invalid = email.startswith("bounce@") or "invalid" in email
            if is_invalid:
                status = EmailVerificationStatus.INVALID.value
                deliverable = False
            elif is_catch_all:
                status = EmailVerificationStatus.RISKY.value
                deliverable = True
            else:
                status = EmailVerificationStatus.VALID.value
                deliverable = True
            out.append(
                VerificationResult(
                    email=email,
                    syntax_valid=True,
                    has_mx_records=not is_invalid,
                    mx_records=[] if is_invalid else ["mx1.example.com"],
                    is_disposable=False,
                    is_role_account=email.startswith(("info@", "sales@")),
                    is_catch_all=is_catch_all,
                    smtp_reachable=True,
                    smtp_deliverable=deliverable,
                    smtp_response="250 OK" if deliverable else "550 User unknown",
                    mocked=True,
                    status=status,
                )
            )
        return out


@pytest.fixture()
def p02_env(monkeypatch):
    monkeypatch.setenv("MOCK_LLM", "true")
    monkeypatch.setattr(
        "enricher.pipeline.EmailVerifierClient",
        lambda *args, **kwargs: DeterministicVerifier(),
    )

    db: Session = SessionLocal()
    client = TestClient(app)
    created_task_ids: list[uuid.UUID] = []

    row = db.get(SystemSettings, 1)
    if row is not None:
        row.runtime_mode = "DEMO"
        row.llm_api_key_enc = None
        row.discovery_api_key_enc = None
        db.commit()

    try:
        yield db, client, created_task_ids
    finally:
        db.rollback()
        if created_task_ids:
            lead_ids = (
                db.execute(select(Lead.id).where(Lead.task_id.in_(created_task_ids)))
                .scalars()
                .all()
            )
            if lead_ids:
                db.execute(
                    delete(IntentSignal).where(IntentSignal.promoted_lead_id.in_(lead_ids))
                )
                db.execute(delete(OutreachPlan).where(OutreachPlan.lead_id.in_(lead_ids)))
                db.execute(delete(Lead).where(Lead.id.in_(lead_ids)))
            db.execute(delete(AcquisitionTask).where(AcquisitionTask.id.in_(created_task_ids)))
        db.commit()
        db.close()


def test_async_nonblocking_multi_source_task_sse_and_funnel_accuracy(p02_env):
    db, client, created_task_ids = p02_env

    # Launch truly asynchronous multi-source task with all 6 sources
    res = client.post(
        "/api/tasks",
        json={
            "country_market": "Singapore",
            "target_industry": "Nail Salon & Beauty Supply",
            "my_product": "UV Gel Polish OEM/Wholesale",
            "target_count": 12,
            "sources": [
                "google_maps",
                "company_website",
                "yellow_pages",
                "industry_association",
                "trade_show",
                "buyer_intent",
            ],
            "auto_research": True,
            "auto_generate_plans": True,
            "sync": False,
        },
    )
    assert res.status_code == 201
    initial = res.json()
    task_id = uuid.UUID(initial["id"])
    created_task_ids.append(task_id)

    # Poll until async worker completes (max 15s)
    deadline = time.time() + 15.0
    final_detail = None
    while time.time() < deadline:
        detail = client.get(f"/api/tasks/{task_id}").json()
        if detail["status"] in ("COMPLETED", "PARTIAL_FAILED", "FAILED", "CANCELLED"):
            final_detail = detail
            break
        time.sleep(0.25)

    assert final_detail is not None
    assert final_detail["status"] == "COMPLETED"
    assert final_detail["discovered_count"] == len(final_detail["leads"])
    assert final_detail["discovered_count"] >= 10
    # Cross-source deduplication filtered overlapping domains across channels
    assert final_detail["deduped_count"] >= 1

    # Verify all 6 stages marked done
    stages = final_detail["stage_status_json"]
    for key in ("discover", "dedup", "crawl_extract", "verify_email", "ai_score", "outreach_plan"):
        assert stages.get(key) == "done", f"Stage {key} expected done, got {stages}"

    # Verify multi-source channels represented in output leads
    channels_seen = {l["source_channel"] for l in final_detail["leads"]}
    assert "google_maps" in channels_seen
    assert "trade_show" in channels_seen
    assert "yellow_pages" in channels_seen
    assert "buyer_intent" in channels_seen

    # Verify buyer_intent leads linked to intent_signals table
    intent_leads = [l for l in final_detail["leads"] if l["source_channel"] == "buyer_intent"]
    assert len(intent_leads) >= 1
    assert any(len(l["intent_signals"]) >= 1 for l in intent_leads)

    # Reconcile funnel counters strictly against actual lead records
    leads = final_detail["leads"]
    expected_contacts = sum(
        1 for l in leads if l["email_verifications"] or l["primary_email"] or l["phone"]
    )
    expected_valid = sum(
        1
        for l in leads
        if any(
            ev["status"] == "VALID" and not ev["is_catch_all"] and not ev["is_disposable"]
            for ev in l["email_verifications"]
        )
    )
    expected_risky_invalid = sum(
        1
        for l in leads
        if not any(
            ev["status"] == "VALID" and not ev["is_catch_all"] and not ev["is_disposable"]
            for ev in l["email_verifications"]
        )
        and any(
            ev["is_catch_all"] or ev["status"] in ("RISKY", "INVALID")
            for ev in l["email_verifications"]
        )
    )
    expected_plans = sum(1 for l in leads if l["outreach_plan"] is not None)

    assert final_detail["contacts_extracted_count"] == expected_contacts
    assert final_detail["verified_valid_count"] == expected_valid
    assert final_detail["risky_or_invalid_count"] == expected_risky_invalid
    assert final_detail["plans_generated_count"] == expected_plans
    assert final_detail["verified_valid_count"] >= 5
    assert final_detail["risky_or_invalid_count"] >= 1
    assert final_detail["plans_generated_count"] >= 5

    # Verify SSE /events endpoint streams valid snapshot + done event cleanly
    with client.stream("GET", f"/api/tasks/{task_id}/events") as sse_resp:
        assert sse_resp.status_code == 200
        assert "text/event-stream" in sse_resp.headers["content-type"]
        body = "".join(sse_resp.iter_text())
        assert "event: progress" in body
        assert "event: done" in body
        assert f'"discovered_count": {final_detail["discovered_count"]}' in body


def test_single_lead_failure_isolation_and_failed_only_retry(p02_env, monkeypatch):
    db, client, created_task_ids = p02_env

    from api import task_orchestrator

    original_research = task_orchestrator.research_lead_for_studio
    fail_once_company: dict[str, str | None] = {"target": None}
    invoked_lead_ids: list[uuid.UUID] = []

    async def flaky_research(lead_db, lead, **kwargs):
        invoked_lead_ids.append(lead.id)
        if fail_once_company["target"] is None:
            fail_once_company["target"] = lead.company_name
        if lead.company_name == fail_once_company["target"]:
            raise RuntimeError("Simulated website crawl timeout for 1 company")
        return await original_research(lead_db, lead, **kwargs)

    monkeypatch.setattr(task_orchestrator, "research_lead_for_studio", flaky_research)

    res = client.post(
        "/api/tasks",
        json={
            "country_market": "Singapore",
            "target_industry": "Nail Salon",
            "my_product": "UV Gel Polish Wholesale",
            "target_count": 6,
            "sources": ["google_maps", "company_website"],
            "auto_research": True,
            "auto_generate_plans": False,
            "sync": True,
        },
    )
    assert res.status_code == 201
    task_data = res.json()
    task_id = uuid.UUID(task_data["id"])
    created_task_ids.append(task_id)

    # Single failure must NOT abort the rest of the batch!
    assert task_data["status"] == "PARTIAL_FAILED"
    assert task_data["discovered_count"] == 6
    assert task_data["researched_count"] == 5
    assert task_data["failed_count"] == 1
    assert task_data["stage_status_json"]["crawl_extract"] == "partial_failed"

    detail = client.get(f"/api/tasks/{task_id}").json()
    failed_leads = [l for l in detail["leads"] if l["research_status"] == "FAILED"]
    completed_leads = [l for l in detail["leads"] if l["research_status"] == "COMPLETED"]
    assert len(failed_leads) == 1
    assert len(completed_leads) == 5
    assert failed_leads[0]["research_origin"] == "FAILED"
    assert failed_leads[0]["research_error"] == "RuntimeError"  # no raw upstream payload returned

    # Now restore healthy research and call retry-failed: ONLY the 1 failed lead should run!
    retry_invoked: list[uuid.UUID] = []

    async def tracked_healthy_research(lead_db, lead, **kwargs):
        retry_invoked.append(lead.id)
        return await original_research(lead_db, lead, **kwargs)

    monkeypatch.setattr(task_orchestrator, "research_lead_for_studio", tracked_healthy_research)

    retry_res = client.post(f"/api/tasks/{task_id}/retry-failed", params={"sync": "true"})
    assert retry_res.status_code == 200
    retried = retry_res.json()
    assert retried["status"] == "COMPLETED"
    assert retried["failed_count"] == 0
    assert retried["researched_count"] == 6
    # Confirmed: zero re-executions of already-completed leads!
    assert retry_invoked == [uuid.UUID(failed_leads[0]["id"])]


def test_task_cancellation_marks_cancelled_safely(p02_env, monkeypatch):
    db, client, created_task_ids = p02_env

    # Create a task without auto_research first, then set it in-progress and cancel it cleanly
    res = client.post(
        "/api/tasks",
        json={
            "country_market": "USA",
            "target_industry": "Solar Distributor",
            "my_product": "Hybrid Solar Inverters",
            "target_count": 5,
            "sources": ["google_maps"],
            "auto_research": False,
            "auto_generate_plans": False,
            "sync": True,
        },
    )
    assert res.status_code == 201
    task_id = uuid.UUID(res.json()["id"])
    created_task_ids.append(task_id)

    # Simulate an active in-progress state in DB and cancel via endpoint
    task_row = db.get(AcquisitionTask, task_id)
    assert task_row is not None
    task_row.status = "RESEARCHING"
    task_row.stage_status_json = {
        "discover": "done",
        "dedup": "done",
        "crawl_extract": "in_progress",
        "verify_email": "in_progress",
        "ai_score": "pending",
        "outreach_plan": "pending",
    }
    db.commit()

    cancel_res = client.post(f"/api/tasks/{task_id}/cancel")
    assert cancel_res.status_code == 200
    cancelled = cancel_res.json()
    assert cancelled["status"] == "CANCELLED"
    assert cancelled["cancel_requested"] is True
    assert cancelled["stage_status_json"]["discover"] == "done"
    assert cancelled["stage_status_json"]["crawl_extract"] == "cancelled"
    assert cancelled["stage_status_json"]["ai_score"] == "cancelled"


def test_web_directory_extraction_and_live_missing_key_guard():
    sample_md = """
    # BeautyAsia Singapore 2026 Exhibitor Directory
    - [Orchid Nail Supply Pte Ltd](https://orchidnailsupply.sg.example.com) - Booth A12
    - [Marina Gel Cosmetics](https://marinagel.sg.example.com) - Booth B08
    - [Follow us on Facebook](https://facebook.com/beautyasia)
    """
    extracted = extract_companies_from_directory_markdown(
        markdown=sample_md,
        page_title="BeautyAsia Singapore 2026",
        source_url="https://beautyasia.example.org/exhibitors",
        channel="trade_show",
        country_market="Singapore",
        target_industry="Nail Salon & Beauty Supply",
    )
    assert len(extracted) == 2
    assert extracted[0].company_name == "Orchid Nail Supply Pte Ltd"
    assert extracted[0].source_channel == "trade_show"
    assert extracted[0].source_detail == "展会名录 · BeautyAsia Singapore 2026"
    assert extracted[1].website_url == "https://marinagel.sg.example.com"

    # Missing search API key in LIVE mode must raise clear actionable error
    provider = WebDirectoryDiscoveryProvider(channel="trade_show", search_api_key="")
    with pytest.raises(DiscoveryProviderError) as exc_info:
        provider.discover(
            country_market="Singapore",
            target_industry="Nail Salon",
            my_product="UV Gel",
            target_count=10,
        )
    assert "Serper 搜索 API Key" in str(exc_info.value)
