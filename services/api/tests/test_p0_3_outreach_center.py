"""P0-3 tests:
- Outreach Review Queue ordering & approve-queue (Day 0 + Day 3 follow-up + survey link)
- Strict red-line guard blocking catch_all & unverified emails from auto-queue while allowing mark-manual-sent
- Skip / archive review action
- Tab 2 overview (queue stats, account quotas, Typebot surveys) & global pause/resume toggle
- Legacy frontend route redirects verification (zero broken links)
"""

from __future__ import annotations

import pathlib
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from b2b_core.database import SessionLocal
from b2b_core.enums import EmailVerificationStatus, IntentLevel, LeadStatus
from b2b_core.models import (
    EmailLog,
    EmailVerification,
    Lead,
    OutreachPlan,
    SurveyResponse,
    SystemSettings,
)
from api.main import app


@pytest.fixture()
def p03_env():
    db: Session = SessionLocal()
    client = TestClient(app)
    created_lead_ids: list[uuid.UUID] = []

    row = db.get(SystemSettings, 1)
    if row is not None:
        row.runtime_mode = "DEMO"
        row.outreach_paused = False
        db.commit()

    try:
        yield db, client, created_lead_ids
    finally:
        db.rollback()
        if created_lead_ids:
            db.execute(delete(EmailLog).where(EmailLog.lead_id.in_(created_lead_ids)))
            db.execute(delete(SurveyResponse).where(SurveyResponse.lead_id.in_(created_lead_ids)))
            db.execute(delete(OutreachPlan).where(OutreachPlan.lead_id.in_(created_lead_ids)))
            db.execute(delete(EmailVerification).where(EmailVerification.lead_id.in_(created_lead_ids)))
            db.execute(delete(Lead).where(Lead.id.in_(created_lead_ids)))
        row = db.get(SystemSettings, 1)
        if row is not None:
            row.outreach_paused = False
        db.commit()
        db.close()


def _seed_lead_with_plan(
    db: Session,
    *,
    company_name: str,
    icp_score: int,
    email: str | None,
    ev_status: str | None = None,
    is_catch_all: bool = False,
) -> tuple[Lead, OutreachPlan]:
    lead = Lead(
        company_name=company_name,
        country="Singapore",
        city="Orchard",
        primary_email=email,
        icp_score=icp_score,
        customer_type="美甲连锁店",
        recommended_action="提供报价",
        is_demo=True,
        status=LeadStatus.VERIFIED.value if ev_status == "VALID" else LeadStatus.ENRICHED.value,
    )
    db.add(lead)
    db.flush()

    if email and ev_status:
        ev = EmailVerification(
            lead_id=lead.id,
            email=email,
            syntax_valid=True,
            has_mx_records=(ev_status != "INVALID"),
            is_disposable=False,
            is_role_account=False,
            is_catch_all=is_catch_all,
            smtp_reachable=True,
            smtp_deliverable=(ev_status != "INVALID"),
            mocked=True,
            status=ev_status,
        )
        db.add(ev)

    plan = OutreachPlan(
        lead_id=lead.id,
        email_subject=f"Wholesale UV Gel offer for {company_name}",
        email_body=f"Hi {company_name} team,\n\nWe supply export-grade UV Gel Polish.",
        recommended_products_json=[
            {"item_name": "UV Gel Starter Kit", "angle": "High margin", "suggested_moq_or_offer": "MOQ 50"}
        ],
        followup_steps_json=[
            {"day_offset": 0, "channel": "Email", "objective": "首封破冰", "message_draft": "Day 0"},
            {"day_offset": 3, "channel": "Email", "objective": "补充案例与样品", "message_draft": "Day 3 follow-up email"},
            {"day_offset": 7, "channel": "WhatsApp / Phone", "objective": "换通道跟进", "message_draft": "Day 7 WA note"},
        ],
        key_talking_points_json=["Factory direct", "Fast replenishment"],
        status="DRAFT",
    )
    db.add(plan)
    db.commit()
    db.refresh(lead)
    db.refresh(plan)
    return lead, plan


def test_outreach_review_approve_queue_redline_manual_and_skip(p03_env):
    db, client, created_lead_ids = p03_env

    lead_valid, plan_valid = _seed_lead_with_plan(
        db,
        company_name="Valid Chain Pte Ltd",
        icp_score=92,
        email=f"buyer-{uuid.uuid4().hex[:6]}@validchain.sg.example.com",
        ev_status=EmailVerificationStatus.VALID.value,
        is_catch_all=False,
    )
    lead_catchall, plan_catchall = _seed_lead_with_plan(
        db,
        company_name="CatchAll Salon Group",
        icp_score=86,
        email=f"catchall-{uuid.uuid4().hex[:6]}@catchall.salon.sg.example.com",
        ev_status=EmailVerificationStatus.RISKY.value,
        is_catch_all=True,
    )
    lead_skip, plan_skip = _seed_lead_with_plan(
        db,
        company_name="Skip Boutique Studio",
        icp_score=74,
        email=None,
        ev_status=None,
    )
    created_lead_ids.extend([lead_valid.id, lead_catchall.id, lead_skip.id])

    # 1. GET /api/outreach/plans returns DRAFT plans ordered by icp_score DESC with eligibility info
    list_res = client.get("/api/outreach/plans", params={"status": "DRAFT"})
    assert list_res.status_code == 200
    items = list_res.json()["items"]
    seeded = [i for i in items if i["id"] in {str(plan_valid.id), str(plan_catchall.id), str(plan_skip.id)}]
    assert [s["lead"]["company_name"] for s in seeded] == [
        "Valid Chain Pte Ltd",
        "CatchAll Salon Group",
        "Skip Boutique Studio",
    ]
    assert seeded[0]["queue_eligibility"]["can_auto_queue"] is True
    assert seeded[1]["queue_eligibility"]["can_auto_queue"] is False
    assert seeded[1]["queue_eligibility"]["block_code"] == "CATCH_ALL_BLOCKED"
    assert seeded[2]["queue_eligibility"]["can_auto_queue"] is False
    assert seeded[2]["queue_eligibility"]["block_code"] == "NO_VALID_EMAIL"

    # 2. Approve & Queue valid lead with survey link + follow-ups -> writes Day 0 + Day 3 into email_logs
    q_res = client.post(
        f"/api/outreach/plans/{plan_valid.id}/approve-queue",
        json={"include_survey_link": True, "include_followups": True},
    )
    assert q_res.status_code == 200
    q_body = q_res.json()
    assert q_body["queued"] is True
    assert q_body["blocked"] is False
    assert q_body["queued_count"] == 2  # Day 0 + Day 3 Email step
    assert q_body["plan_status"] == "QUEUED_OR_SENT"

    logs = db.execute(select(EmailLog).where(EmailLog.lead_id == lead_valid.id)).scalars().all()
    assert len(logs) == 2
    assert any("lead_id=" in lg.body_text for lg in logs)
    duplicate=client.post(f"/api/outreach/plans/{plan_valid.id}/approve-queue",json={})
    assert duplicate.status_code==403
    assert len(db.scalars(select(EmailLog).where(EmailLog.lead_id==lead_valid.id)).all())==2
    url=f"/api/outreach/email-logs/{logs[0].id}/revoke"
    assert client.post(url).json()["status"]=="CANCELLED"
    assert client.post(url).status_code==409

    # 3. Catch-all lead MUST be blocked from auto-queue (0 rows in email_logs, no 500),
    #    but CAN be marked as manually sent!
    block_res = client.post(f"/api/outreach/plans/{plan_catchall.id}/approve-queue", json={})
    assert block_res.status_code == 200
    assert block_res.json()["queued"] is False
    assert block_res.json()["blocked"] is True
    assert block_res.json()["block_code"] == "CATCH_ALL_BLOCKED"
    assert db.execute(select(EmailLog).where(EmailLog.lead_id == lead_catchall.id)).scalars().all() == []

    manual_res = client.post(
        f"/api/outreach/plans/{plan_catchall.id}/mark-manual-sent",
        json={"email_subject": "Manual Edited Subject"},
    )
    assert manual_res.status_code == 200
    assert manual_res.json()["status"] == "REVIEWED"
    assert manual_res.json()["lead_status"] == LeadStatus.CONTACTED.value

    # 4. Skip lead -> sets status SKIPPED cleanly
    skip_res = client.post(f"/api/outreach/plans/{plan_skip.id}/skip")
    assert skip_res.status_code == 200
    assert skip_res.json()["status"] == "SKIPPED"


def test_outreach_overview_surveys_and_pause_toggle(p03_env):
    db, client, created_lead_ids = p03_env

    lead, _ = _seed_lead_with_plan(
        db,
        company_name="Surveyed High Intent Buyer",
        icp_score=95,
        email=f"proc-{uuid.uuid4().hex[:6]}@highintent.sg.example.com",
        ev_status=EmailVerificationStatus.VALID.value,
    )
    lead.intent_level = IntentLevel.HIGH_INTENT.value
    lead.status = LeadStatus.SURVEYED.value
    created_lead_ids.append(lead.id)

    survey = SurveyResponse(
        lead_id=lead.id,
        typebot_result_id=f"tb-p03-{uuid.uuid4().hex[:6]}",
        purchase_volume="500 bottles / month",
        budget_range="$8,000 - $15,000",
        pain_points="Need HEMA-free certified formula with 7-day Singapore delivery",
        raw_answers={"moq": 500},
    )
    db.add(survey)
    db.commit()

    ov = client.get("/api/outreach/overview")
    assert ov.status_code == 200
    body = ov.json()
    assert body["outreach_paused"] is False
    assert any(
        s["company_name"] == "Surveyed High Intent Buyer" and s["purchase_volume"] == "500 bottles / month"
        for s in body["high_intent_surveys"]
    )

    # Toggle global pause ON then OFF
    p1 = client.post("/api/outreach/pause-toggle", json={"paused": True})
    assert p1.status_code == 200
    assert p1.json()["outreach_paused"] is True

    p2 = client.post("/api/outreach/pause-toggle", json={"paused": False})
    assert p2.status_code == 200
    assert p2.json()["outreach_paused"] is False


def test_legacy_frontend_routes_redirect_cleanly():
    web_app_dir = pathlib.Path(__file__).resolve().parents[3] / "apps" / "web" / "src" / "app"
    expected_redirects = {
        "campaigns/page.tsx": "/outreach?tab=active",
        "inbox/page.tsx": "/outreach?tab=replies",
        "signals/page.tsx": "/discover?section=radar",
        "knowledge/page.tsx": "/settings?section=knowledge",
        "deals/page.tsx": "/leads",
    }
    for rel_path, target in expected_redirects.items():
        file_path = web_app_dir / rel_path
        assert file_path.exists(), f"Missing redirect route {rel_path}"
        content = file_path.read_text(encoding="utf-8")
        assert "redirect(" in content and target in content, (
            f"{rel_path} should redirect cleanly to {target}"
        )
