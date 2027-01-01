"""V2.1 automated tests: E.164 cleaning, NOT_ON_WHATSAPP filter, EMAIL_FALLBACK/FOLLOWUP routing, WA 3-error circuit breaker, EvolutionAPI webhook, and cross-channel STOP/INTERESTED."""

from __future__ import annotations

import datetime as dt
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from api.main import app
from b2b_core.config import get_settings
from b2b_core.database import SessionLocal
from b2b_core.enums import (
    DraftStatus,
    EmailLogStatus,
    EmailVerificationStatus,
    IntentLevel,
    LeadStatus,
    ReplyCategory,
    SuppressionReason,
    WADirection,
    WAInstanceStatus,
    WAMessageStatus,
    WAStatus,
    WATriggerType,
)
from b2b_core.models import (
    AIEnrichment,
    EmailLog,
    EmailVerification,
    Lead,
    SuppressionEntry,
    WAInstance,
    WAMessage,
)
from wa_channel.guards import is_within_wa_sending_window
from wa_channel.orchestrator import (
    orchestrate_wa_queue,
    send_single_wa_message,
)
from wa_channel.phone import e164_to_remote_jid, normalize_phone_e164
from wa_channel.provider import MockWAProvider, WACheckResult, WAProvider


class FailingSendWAProvider(WAProvider):
    def check_whatsapp_number(self, instance_name: str, phone_e164: str) -> WACheckResult:
        return MockWAProvider().check_whatsapp_number(instance_name, phone_e164)

    def send_text_message(self, instance_name: str, phone_e164: str, body_text: str, api_base_url=None):
        raise RuntimeError("EvolutionAPI 502 Bad Gateway")

    def get_connection_state(self, instance_name: str, api_base_url=None) -> str:
        return "CONNECTED"


@pytest.fixture()
def client():
    return TestClient(app)


@pytest.fixture()
def wa_db():
    db = SessionLocal()
    tracked_leads: list[uuid.UUID] = []
    tracked_instances: list[uuid.UUID] = []
    tracked_suppressions: list[uuid.UUID] = []
    try:
        yield db, tracked_leads, tracked_instances, tracked_suppressions
    finally:
        for sid in tracked_suppressions:
            obj = db.get(SuppressionEntry, sid)
            if obj:
                db.delete(obj)
        for lid in tracked_leads:
            obj = db.get(Lead, lid)
            if obj:
                db.delete(obj)
        for iid in tracked_instances:
            obj = db.get(WAInstance, iid)
            if obj:
                db.delete(obj)
        db.commit()
        db.close()


def _create_instance(db, tracked_instances, name_prefix: str = "wa-test", daily_limit: int = 20):
    inst = WAInstance(
        instance_name=f"{name_prefix}-{uuid.uuid4().hex[:6]}",
        phone_number="+13105559001",
        api_base_url="http://evolution-api:8080",
        status=WAInstanceStatus.CONNECTED.value,
        daily_limit=daily_limit,
    )
    db.add(inst)
    db.commit()
    tracked_instances.append(inst.id)
    return inst


def test_v21_e164_normalization_and_not_on_whatsapp_filtering(client: TestClient, wa_db):
    db, tracked_leads, _, _ = wa_db

    # US local format -> E.164
    assert normalize_phone_e164("(310) 555-0199", country="USA") == "+13105550199"
    assert normalize_phone_e164("089 5550192", country="Germany") == "+49895550192"
    assert normalize_phone_e164("not-a-phone", country="USA") is None

    # Lead with number ending in "00" -> MockWAProvider flags NOT_ON_WHATSAPP
    lead_no_wa = Lead(
        company_name="NoWA Retail LLC",
        country="USA",
        phone="(310) 555-0100",
        icp_score=88,
        status=LeadStatus.ENRICHED.value,
    )
    lead_has_wa = Lead(
        company_name="HasWA Distributors LLC",
        country="USA",
        phone="(310) 555-0199",
        icp_score=88,
        status=LeadStatus.ENRICHED.value,
    )
    db.add_all([lead_no_wa, lead_has_wa])
    db.commit()
    tracked_leads.extend([lead_no_wa.id, lead_has_wa.id])

    r1 = client.post(f"/api/wa/check-lead/{lead_no_wa.id}")
    assert r1.status_code == 200
    assert r1.json()["phone_e164"] == "+13105550100"
    assert r1.json()["wa_status"] == WAStatus.NOT_ON_WHATSAPP.value
    assert r1.json()["exists"] is False

    r2 = client.post(f"/api/wa/check-lead/{lead_has_wa.id}")
    assert r2.status_code == 200
    assert r2.json()["phone_e164"] == "+13105550199"
    assert r2.json()["wa_status"] == WAStatus.VALID.value
    assert r2.json()["exists"] is True
    assert r2.json()["wa_me_link"].startswith("https://wa.me/13105550199")


def test_v21_wa_window_enforces_weekday_0900_to_1800():
    # Wednesday 2026-12-30 16:00 UTC == 10:00 America/Chicago (inside 09:00-18:00)
    ok, _ = is_within_wa_sending_window(
        "America/Chicago",
        now_utc=dt.datetime(2026, 12, 30, 16, 0, tzinfo=dt.timezone.utc),
        ignore_window=False,
    )
    assert ok is True

    # Wednesday 2026-12-30 02:00 UTC == Tuesday 20:00 America/Chicago (outside window)
    ok2, _ = is_within_wa_sending_window(
        "America/Chicago",
        now_utc=dt.datetime(2026, 12, 30, 2, 0, tzinfo=dt.timezone.utc),
        ignore_window=False,
    )
    assert ok2 is False

    # Sunday 2027-01-03 18:00 UTC == Sunday 12:00 America/Chicago (weekend -> blocked)
    ok3, _ = is_within_wa_sending_window(
        "America/Chicago",
        now_utc=dt.datetime(2027, 1, 3, 18, 0, tzinfo=dt.timezone.utc),
        ignore_window=False,
    )
    assert ok3 is False


def test_v21_rule_a_catchall_email_fallback_and_rule_b_3day_followup(wa_db):
    db, tracked_leads, _, _ = wa_db
    suffix = uuid.uuid4().hex[:6]

    # Rule A lead: ICP 88, ONLY catch_all RISKY email, valid WA phone -> EMAIL_FALLBACK
    lead_fallback = Lead(
        company_name=f"CatchAll Fallback Co {suffix}",
        country="USA",
        phone=f"+1310555{int(uuid.uuid4().int % 8900) + 1001}",
        timezone="America/Chicago",
        icp_score=88,
        status=LeadStatus.ENRICHED.value,
    )
    # Ensure phone does not end in 00
    if lead_fallback.phone.endswith("00"):
        lead_fallback.phone = lead_fallback.phone[:-2] + "42"
    db.add(lead_fallback)
    db.flush()
    tracked_leads.append(lead_fallback.id)

    db.add(
        EmailVerification(
            lead_id=lead_fallback.id,
            email=f"catchall@{suffix}.example.com",
            syntax_valid=True,
            has_mx_records=True,
            is_catch_all=True,
            status=EmailVerificationStatus.RISKY.value,
        )
    )
    db.add(
        AIEnrichment(
            lead_id=lead_fallback.id,
            icp_score=88,
            icp_passed=True,
            icebreaker="Loved your Austin solar showroom.",
        )
    )

    # Rule B lead: ICP 88, VALID email, Step 1 SENT 4 days ago, still CONTACTED -> EMAIL_FOLLOWUP
    lead_followup = Lead(
        company_name=f"NoReply Followup Co {suffix}",
        country="USA",
        phone=f"+1415555{int(uuid.uuid4().int % 8900) + 1001}",
        timezone="America/Los_Angeles",
        icp_score=88,
        status=LeadStatus.CONTACTED.value,
        primary_email=f"buyer@{suffix}-fu.example.com",
    )
    if lead_followup.phone.endswith("00"):
        lead_followup.phone = lead_followup.phone[:-2] + "43"
    db.add(lead_followup)
    db.flush()
    tracked_leads.append(lead_followup.id)

    ev_fu = EmailVerification(
        lead_id=lead_followup.id,
        email=lead_followup.primary_email,
        syntax_valid=True,
        has_mx_records=True,
        is_catch_all=False,
        is_disposable=False,
        smtp_reachable=True,
        smtp_deliverable=True,
        mocked=True,
        status=EmailVerificationStatus.VALID.value,
    )
    db.add(ev_fu)
    db.flush()

    four_days_ago = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=4)
    db.add(
        EmailLog(
            lead_id=lead_followup.id,
            email_verification_id=ev_fu.id,
            step_number=1,
            recipient_email=ev_fu.email,
            subject="Solar Inverter FOB Pricing Inquiry",
            body_text="Step 1 body",
            scheduled_at=four_days_ago,
            sent_at=four_days_ago,
            status=EmailLogStatus.SENT.value,
            message_id=f"<fu-{suffix}@sub.example.com>",
        )
    )
    db.commit()

    res = orchestrate_wa_queue(db, provider=MockWAProvider())
    assert res["fallback_queued"] >= 1
    assert res["followup_queued"] >= 1

    fb_msg = db.execute(
        select(WAMessage).where(
            WAMessage.lead_id == lead_fallback.id,
            WAMessage.trigger_type == WATriggerType.EMAIL_FALLBACK.value,
        )
    ).scalar_one()
    assert fb_msg.status == WAMessageStatus.PENDING.value
    assert "Loved your Austin solar showroom" in fb_msg.body_text

    fu_msg = db.execute(
        select(WAMessage).where(
            WAMessage.lead_id == lead_followup.id,
            WAMessage.trigger_type == WATriggerType.EMAIL_FOLLOWUP.value,
        )
    ).scalar_one()
    assert fu_msg.status == WAMessageStatus.PENDING.value
    assert "Solar Inverter FOB Pricing Inquiry" in fu_msg.body_text


def test_v21_wa_3_consecutive_errors_trips_paused_error_and_api_reset(client: TestClient, wa_db, monkeypatch):
    monkeypatch.setattr("wa_channel.orchestrator.is_wa_dry_run",lambda *_:False)
    monkeypatch.setattr(get_settings(),"mock_wa",False)
    monkeypatch.setattr("wa_channel.orchestrator.policy.allow_delivery", lambda *_:None)
    db, tracked_leads, tracked_instances, _ = wa_db
    inst = _create_instance(db, tracked_instances, "wa-breaker")
    failing_provider = FailingSendWAProvider()

    for i in range(3):
        phone = f"+121255501{i + 11}"
        lead = Lead(
            company_name=f"Breaker Target {i}",
            phone=phone,
            phone_e164=phone,
            wa_status=WAStatus.VALID.value,
            icp_score=85,
            status=LeadStatus.VERIFIED.value,
        )
        db.add(lead)
        db.flush()
        tracked_leads.append(lead.id)

        msg = WAMessage(
            lead_id=lead.id,
            direction=WADirection.OUTBOUND.value,
            trigger_type=WATriggerType.MANUAL.value,
            remote_jid=e164_to_remote_jid(phone),
            body_text="Test WA send",
            status=WAMessageStatus.PENDING.value,
            scheduled_at=dt.datetime.now(dt.timezone.utc) - dt.timedelta(seconds=5),
        )
        db.add(msg)
        db.commit()

        send_single_wa_message(
            db=db,
            msg=msg,
            dry_run=False,
            ignore_timezone_window=True,
            provider=failing_provider,
        )
        assert msg.status == "UNKNOWN" and msg.sent_at is None

    db.refresh(inst)
    assert inst.consecutive_errors == 3
    assert inst.status == WAInstanceStatus.PAUSED_ERROR.value

    reset = client.post(f"/api/wa/instances/{inst.id}/reset-breaker")
    assert reset.status_code == 200
    assert reset.json()["status"] == WAInstanceStatus.CONNECTED.value
    assert reset.json()["consecutive_errors"] == 0


def test_v21_wa_stop_suppresses_email_domain_phone_and_cancels_email_queue(client: TestClient, wa_db):
    db, tracked_leads, tracked_instances, tracked_suppressions = wa_db
    inst = _create_instance(db, tracked_instances, "wa-unsub")
    suffix = uuid.uuid4().hex[:6]
    phone = f"+1650555{int(uuid.uuid4().int % 8900) + 1001}"
    if phone.endswith("00"):
        phone = phone[:-2] + "55"
    email = f"buyer@{suffix}-stop.example.com"
    domain = f"{suffix}-stop.example.com"

    lead = Lead(
        company_name="WA Stop Corp",
        phone=phone,
        phone_e164=phone,
        wa_status=WAStatus.CONTACTED.value,
        primary_email=email,
        icp_score=88,
        status=LeadStatus.CONTACTED.value,
    )
    db.add(lead)
    db.flush()
    tracked_leads.append(lead.id)

    ev = EmailVerification(
        lead_id=lead.id,
        email=email,
        syntax_valid=True,
        has_mx_records=True,
        is_catch_all=False,
        smtp_reachable=True,
        smtp_deliverable=True,
        mocked=True,
        status=EmailVerificationStatus.VALID.value,
    )
    db.add(ev)
    db.flush()

    queued_email = EmailLog(
        lead_id=lead.id,
        email_verification_id=ev.id,
        step_number=2,
        recipient_email=email,
        subject="Step 2 Followup",
        body_text="Followup",
        scheduled_at=dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=2),
        status=EmailLogStatus.QUEUED.value,
    )
    pending_wa = WAMessage(
        lead_id=lead.id,
        direction=WADirection.OUTBOUND.value,
        trigger_type=WATriggerType.EMAIL_FOLLOWUP.value,
        remote_jid=e164_to_remote_jid(phone),
        body_text="Pending WA",
        status=WAMessageStatus.PENDING.value,
    )
    db.add_all([queued_email, pending_wa])
    db.commit()

    secret = get_settings().wa_webhook_secret

    # Verify EvolutionAPI webhook ignores fromMe=true and @g.us group chats
    ign_self = client.post(
        "/api/webhooks/evolution",
        json={"instance": inst.instance_name, "data": {"key": {"fromMe": True, "remoteJid": e164_to_remote_jid(phone)}, "message": {"conversation": "STOP"}}},
        headers={"X-Webhook-Secret": secret},
    )
    assert ign_self.status_code == 200 and ign_self.json()["action"] == "ignored"

    ign_group = client.post(
        "/api/webhooks/evolution",
        json={"instance": inst.instance_name, "data": {"key": {"fromMe": False, "remoteJid": "123456@g.us"}, "message": {"conversation": "STOP"}}},
        headers={"X-Webhook-Secret": secret},
    )
    assert ign_group.status_code == 200 and ign_group.json()["action"] == "ignored"

    # Real prospect STOP reply via EvolutionAPI webhook
    wh = client.post(
        "/api/webhooks/evolution",
        json={
            "instance": inst.instance_name,
            "data": {
                "key": {
                    "id": f"evo-stop-{suffix}",
                    "fromMe": False,
                    "remoteJid": e164_to_remote_jid(phone),
                },
                "message": {"conversation": "STOP, please do not message us again"},
            },
        },
        headers={"X-Webhook-Secret": secret},
    )
    assert wh.status_code == 200, wh.text
    res = wh.json()
    assert res["ai_category"] == ReplyCategory.UNSUBSCRIBE.value
    assert res["lead_status"] == LeadStatus.DISQUALIFIED.value
    assert res["wa_status"] == WAStatus.OPTED_OUT.value
    assert res["cancelled_emails"] == 1
    assert res["cancelled_wa"] == 1

    db.expire_all()
    assert db.get(EmailLog, queued_email.id).status == EmailLogStatus.CANCELLED.value
    assert db.get(WAMessage, pending_wa.id).status == WAMessageStatus.CANCELLED.value

    sup_email = db.execute(select(SuppressionEntry).where(SuppressionEntry.email == email)).scalar_one_or_none()
    sup_domain = db.execute(select(SuppressionEntry).where(SuppressionEntry.domain == domain)).scalar_one_or_none()
    sup_phone = db.execute(select(SuppressionEntry).where(SuppressionEntry.phone_e164 == phone)).scalar_one_or_none()
    assert sup_email is not None and sup_email.reason == SuppressionReason.UNSUBSCRIBED.value
    assert sup_domain is not None and sup_domain.reason == SuppressionReason.UNSUBSCRIBED.value
    assert sup_phone is not None and sup_phone.reason == SuppressionReason.UNSUBSCRIBED.value
    tracked_suppressions.extend([sup_email.id, sup_domain.id, sup_phone.id])


def test_v21_wa_interested_cancels_email_queue_generates_draft_and_approves_dry_run(client: TestClient, wa_db):
    db, tracked_leads, tracked_instances, _ = wa_db
    inst = _create_instance(db, tracked_instances, "wa-int")
    suffix = uuid.uuid4().hex[:6]
    phone = f"+1312555{int(uuid.uuid4().int % 8900) + 1001}"
    if phone.endswith("00"):
        phone = phone[:-2] + "77"
    email = f"buyer@{suffix}-int.example.com"

    lead = Lead(
        company_name="WA Interested Distributors",
        phone=phone,
        phone_e164=phone,
        wa_status=WAStatus.CONTACTED.value,
        primary_email=email,
        icp_score=90,
        status=LeadStatus.CONTACTED.value,
    )
    db.add(lead)
    db.flush()
    tracked_leads.append(lead.id)

    ev = EmailVerification(
        lead_id=lead.id,
        email=email,
        syntax_valid=True,
        has_mx_records=True,
        is_catch_all=False,
        smtp_reachable=True,
        smtp_deliverable=True,
        mocked=True,
        status=EmailVerificationStatus.VALID.value,
    )
    db.add(ev)
    db.flush()

    queued_email = EmailLog(
        lead_id=lead.id,
        email_verification_id=ev.id,
        step_number=2,
        recipient_email=email,
        subject="Step 2 Followup",
        body_text="Followup",
        scheduled_at=dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=2),
        status=EmailLogStatus.QUEUED.value,
    )
    db.add(queued_email)
    db.commit()

    # Simulate INTERESTED WhatsApp reply
    sim = client.post(
        "/api/dev/simulate-wa-reply",
        json={
            "lead_id": str(lead.id),
            "instance_name": inst.instance_name,
            "body_text": "Hey! Yes very interested, please send your wholesale catalog and MOQ!",
        },
    )
    assert sim.status_code == 200, sim.text
    res = sim.json()
    assert res["ai_category"] == ReplyCategory.INTERESTED.value
    assert res["lead_status"] == LeadStatus.REPLIED.value
    assert res["wa_status"] == WAStatus.REPLIED.value
    assert res["intent_level"] == IntentLevel.HIGH_INTENT.value
    assert res["cancelled_emails"] == 1
    assert res["draft_status"] == DraftStatus.PENDING.value
    assert res["draft_body"]

    db.expire_all()
    assert db.get(EmailLog, queued_email.id).status == EmailLogStatus.CANCELLED.value

    # Human approves & sends WA reply draft (Dry-run)
    approved = client.post(
        f"/api/wa/messages/{res['wa_message_id']}/approve-send?dry_run=true",
        json={"draft_body": "Great! Here is our 2027 wholesale catalog & 50-unit trial MOQ guide."},
    )
    assert approved.status_code == 200, approved.text
    app_data = approved.json()
    assert app_data["draft_status"] == "SIMULATED"
    assert app_data["dry_run"] is True

    # Manual wa.me fallback endpoint
    manual = client.post("/api/wa/queue-manual", json={"lead_id": str(lead.id), "enqueue": False})
    assert manual.status_code == 200
    assert manual.json()["wa_me_link"].startswith("https://wa.me/")
