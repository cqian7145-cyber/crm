"""V2.1 FastAPI WhatsApp endpoints: instances, settings, check-lead, manual queue, draft review, EvolutionAPI webhook & dev simulator."""

from __future__ import annotations

import datetime as dt
import hmac
import os
import uuid
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import desc, select
from sqlalchemy.orm import Session, selectinload

from b2b_core.config import get_settings
from b2b_core.database import get_db
from b2b_core.enums import (
    DraftStatus,
    WADirection,
    WAInstanceStatus,
    WAMessageStatus,
    WATriggerType,
)
from b2b_core.icp_defaults import get_or_create_active_icp_config
from b2b_core.models import AIEnrichment, Lead, WAInstance, WAMessage
from wa_channel.orchestrator import (
    approve_and_send_wa_draft,
    check_and_normalize_lead_wa,
    is_wa_dry_run,
    orchestrate_wa_queue,
    process_inbound_wa_message,
    render_wa_template,
    run_wa_dispatch_cycle,
)
from wa_channel.phone import build_wa_me_link, e164_to_remote_jid, normalize_phone_e164

router = APIRouter(prefix="/api", tags=["whatsapp"])


class WAInstanceCreateIn(BaseModel):
    instance_name: str = Field(..., min_length=1, max_length=128)
    phone_number: str | None = None
    api_base_url: str = "http://evolution-api:8080"
    daily_limit: int = Field(default=20, ge=1, le=100)
    status: str = WAInstanceStatus.CONNECTED.value


class WAInstanceOut(BaseModel):
    id: uuid.UUID
    instance_name: str
    phone_number: str | None = None
    api_base_url: str
    status: str
    daily_limit: int
    sent_today: int
    consecutive_errors: int
    last_error: str | None = None
    last_sent_at: dt.datetime | None = None
    last_health_check_at: dt.datetime | None = None
    created_at: dt.datetime

    model_config = {"from_attributes": True}


class WASettingsUpdateIn(BaseModel):
    wa_fallback_enabled: bool | None = None
    wa_followup_enabled: bool | None = None
    wa_followup_delay_days: int | None = Field(default=None, ge=1, le=30)
    wa_fallback_template: str | None = None
    wa_followup_template: str | None = None


class WAQueueManualIn(BaseModel):
    lead_id: uuid.UUID
    body_text: str | None = None
    enqueue: bool = True


class WADraftUpdateIn(BaseModel):
    draft_body: str | None = None
    discard: bool = False


class WAApproveSendIn(BaseModel):
    draft_body: str | None = None


class SimulateWAReplyIn(BaseModel):
    lead_id: uuid.UUID
    body_text: str = Field(..., min_length=1)
    instance_name: str | None = None
    external_message_id: str | None = None


def _wa_dev_enabled() -> bool:
    settings = get_settings()
    env_dev = os.getenv("ENABLE_DEV_ENDPOINTS")
    env_dry = os.getenv("WA_DRY_RUN")
    dev_flag = env_dev.lower() in ("true", "1", "yes") if env_dev is not None else settings.enable_dev_endpoints
    dry_flag = env_dry.lower() in ("true", "1", "yes") if env_dry is not None else settings.wa_dry_run
    return dev_flag or dry_flag


def _verify_wa_webhook_secret(header_secret: str | None, query_token: str | None) -> None:
    expected = (os.getenv("WA_WEBHOOK_SECRET") or get_settings().wa_webhook_secret or "").strip()
    if not expected:
        return
    provided = (header_secret or query_token or "").strip()
    if not provided or not hmac.compare_digest(provided, expected):
        raise HTTPException(status_code=401, detail="Invalid WA webhook secret")


# --- Instances ---
@router.get("/wa/instances", response_model=list[WAInstanceOut])
def list_wa_instances(db: Session = Depends(get_db)):
    return db.execute(select(WAInstance).order_by(WAInstance.created_at.desc())).scalars().all()


@router.post("/wa/instances", response_model=WAInstanceOut, status_code=201)
def create_wa_instance(payload: WAInstanceCreateIn, db: Session = Depends(get_db)):
    if payload.api_base_url.rstrip("/")!=get_settings().evolution_api_url.rstrip("/"):
        raise HTTPException(400,"Only the configured Evolution endpoint is allowed")
    existing = db.execute(
        select(WAInstance).where(WAInstance.instance_name == payload.instance_name.strip())
    ).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(status_code=409, detail="WA instance_name already exists")

    inst = WAInstance(
        instance_name=payload.instance_name.strip(),
        phone_number=payload.phone_number.strip() if payload.phone_number else None,
        api_base_url=payload.api_base_url.strip(),
        daily_limit=payload.daily_limit,
        status=payload.status,
        last_health_check_at=dt.datetime.now(dt.timezone.utc),
    )
    db.add(inst)
    db.commit()
    db.refresh(inst)
    return inst


@router.post("/wa/instances/{instance_id}/reset-breaker", response_model=WAInstanceOut)
def reset_wa_instance_breaker(instance_id: uuid.UUID, db: Session = Depends(get_db)):
    inst = db.get(WAInstance, instance_id)
    if inst is None:
        raise HTTPException(status_code=404, detail="WA instance not found")
    inst.status = WAInstanceStatus.CONNECTED.value
    inst.consecutive_errors = 0
    inst.last_error = None
    inst.last_health_check_at = dt.datetime.now(dt.timezone.utc)
    db.commit()
    db.refresh(inst)
    return inst


@router.delete("/wa/instances/{instance_id}", status_code=204)
def delete_wa_instance(instance_id: uuid.UUID, db: Session = Depends(get_db)):
    inst = db.get(WAInstance, instance_id)
    if inst is None:
        raise HTTPException(status_code=404, detail="WA instance not found")
    db.delete(inst)
    db.commit()
    return None


# --- Cross-channel Strategy Settings ---
@router.get("/wa/settings")
def get_wa_settings(db: Session = Depends(get_db)):
    cfg = get_or_create_active_icp_config(db)
    return {
        "wa_fallback_enabled": cfg.wa_fallback_enabled,
        "wa_followup_enabled": cfg.wa_followup_enabled,
        "wa_followup_delay_days": cfg.wa_followup_delay_days,
        "wa_fallback_template": cfg.wa_fallback_template,
        "wa_followup_template": cfg.wa_followup_template,
        "wa_dry_run": is_wa_dry_run(),
        "mock_wa": (os.getenv("MOCK_WA") or str(get_settings().mock_wa)).lower() in ("true", "1", "yes"),
    }


@router.put("/wa/settings")
def update_wa_settings(payload: WASettingsUpdateIn, db: Session = Depends(get_db)):
    cfg = get_or_create_active_icp_config(db)
    if payload.wa_fallback_enabled is not None:
        cfg.wa_fallback_enabled = payload.wa_fallback_enabled
    if payload.wa_followup_enabled is not None:
        cfg.wa_followup_enabled = payload.wa_followup_enabled
    if payload.wa_followup_delay_days is not None:
        cfg.wa_followup_delay_days = payload.wa_followup_delay_days
    if payload.wa_fallback_template is not None:
        cfg.wa_fallback_template = payload.wa_fallback_template.strip()
    if payload.wa_followup_template is not None:
        cfg.wa_followup_template = payload.wa_followup_template.strip()
    db.commit()
    db.refresh(cfg)
    return get_wa_settings(db)


# --- Lead Check & Manual Queue / wa.me Link ---
@router.post("/wa/check-lead/{lead_id}")
def check_lead_whatsapp(lead_id: uuid.UUID, db: Session = Depends(get_db)):
    lead = db.get(Lead, lead_id)
    if lead is None:
        raise HTTPException(status_code=404, detail="Lead not found")
    return check_and_normalize_lead_wa(db, lead)


@router.post("/wa/queue-manual")
def queue_manual_wa(payload: WAQueueManualIn, db: Session = Depends(get_db)):
    from b2b_core.policy import check_queue
    check_queue(db)
    lead = db.execute(
        select(Lead).options(selectinload(Lead.ai_enrichment)).where(Lead.id == payload.lead_id)
    ).scalar_one_or_none()
    if lead is None:
        raise HTTPException(status_code=404, detail="Lead not found")

    e164 = lead.phone_e164 or normalize_phone_e164(
        lead.phone,
        country=lead.country,
        timezone=lead.timezone,
        address=lead.address,
    )
    if not e164:
        raise HTTPException(status_code=400, detail="Lead has no valid E.164 phone number")
    lead.phone_e164 = e164

    icp_cfg = get_or_create_active_icp_config(db)
    body = (
        payload.body_text.strip()
        if payload.body_text and payload.body_text.strip()
        else render_wa_template(icp_cfg.wa_fallback_template, lead, lead.ai_enrichment)
    )
    wa_me_link = build_wa_me_link(e164, body)

    queued_id = None
    if payload.enqueue:
        from b2b_core import policy
        policy.require(policy.reserve(db,policy.key("manual-wa",lead.id,e164,body),"manual-wa","QUEUED"),"消息已入队")
        msg = WAMessage(
            lead_id=lead.id,
            direction=WADirection.OUTBOUND.value,
            trigger_type=WATriggerType.MANUAL.value,
            remote_jid=e164_to_remote_jid(e164),
            body_text=body,
            status=WAMessageStatus.PENDING.value,
            scheduled_at=dt.datetime.now(dt.timezone.utc),
        )
        db.add(msg)
        db.commit()
        db.refresh(msg)
        queued_id = str(msg.id)
    else:
        db.commit()

    return {
        "lead_id": str(lead.id),
        "phone_e164": e164,
        "body_text": body,
        "wa_me_link": wa_me_link,
        "wa_message_id": queued_id,
    }


@router.post("/wa/orchestrate")
def trigger_wa_orchestration(db: Session = Depends(get_db)):
    from b2b_core.policy import check_queue
    check_queue(db)
    return orchestrate_wa_queue(db)


@router.post("/wa/dispatch-now")
def trigger_wa_dispatch_now(
    max_batch: int = Query(default=10, ge=1, le=50),
    dry_run: bool | None = Query(default=None),
    ignore_timezone_window: bool | None = Query(default=None),
    db: Session = Depends(get_db),
):
    from b2b_core import policy
    policy.check_queue(db)
    live=policy.mode(db)[0]=="LIVE_FULL"
    policy.require(not live or not dry_run,"Simulations are restricted to DEMO")
    outcomes = run_wa_dispatch_cycle(
        db=db,
        max_batch=max_batch,
        dry_run=dry_run,
        ignore_timezone_window=False if live else ignore_timezone_window,
        enforce_spacing=live,
    )
    return {"processed": len(outcomes), "outcomes": [o.__dict__ for o in outcomes]}


# --- Messages & Draft Review ---
@router.get("/wa/messages")
def list_wa_messages(
    direction: str | None = Query(default=None),
    status: str | None = Query(default=None),
    ai_category: str | None = Query(default=None),
    draft_status: str | None = Query(default=None),
    lead_id: uuid.UUID | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
):
    stmt = (
        select(WAMessage)
        .options(selectinload(WAMessage.lead), selectinload(WAMessage.wa_instance))
        .order_by(desc(WAMessage.created_at))
        .limit(limit)
    )
    if direction:
        stmt = stmt.where(WAMessage.direction == direction)
    if status:
        stmt = stmt.where(WAMessage.status == status)
    if ai_category:
        stmt = stmt.where(WAMessage.ai_category == ai_category)
    if draft_status:
        stmt = stmt.where(WAMessage.draft_status == draft_status)
    if lead_id:
        stmt = stmt.where(WAMessage.lead_id == lead_id)

    rows = db.execute(stmt).scalars().all()
    dry_run = is_wa_dry_run()
    return [
        {
            "id": str(m.id),
            "lead_id": str(m.lead_id),
            "wa_instance_id": str(m.wa_instance_id) if m.wa_instance_id else None,
            "instance_name": m.wa_instance.instance_name if m.wa_instance else None,
            "direction": m.direction,
            "trigger_type": m.trigger_type,
            "remote_jid": m.remote_jid,
            "body_text": m.body_text,
            "status": m.status,
            "scheduled_at": m.scheduled_at.isoformat(),
            "sent_at": m.sent_at.isoformat() if m.sent_at else None,
            "external_message_id": m.external_message_id,
            "ai_category": m.ai_category,
            "ai_confidence": m.ai_confidence,
            "ai_summary": m.ai_summary,
            "draft_body": m.draft_body,
            "draft_status": m.draft_status,
            "reviewed_at": m.reviewed_at.isoformat() if m.reviewed_at else None,
            "rag_citations": list(m.rag_citations or []),
            "pricing_warning": m.pricing_warning,
            "error_message": m.error_message,
            "created_at": m.created_at.isoformat(),
            "wa_dry_run": dry_run,
            "lead_summary": {
                "company_name": m.lead.company_name,
                "status": m.lead.status,
                "wa_status": m.lead.wa_status,
                "intent_level": m.lead.intent_level,
                "phone_e164": m.lead.phone_e164,
                "primary_email": m.lead.primary_email,
                "country": m.lead.country,
                "city": m.lead.city,
            }
            if m.lead
            else None,
        }
        for m in rows
    ]


@router.patch("/wa/messages/{message_id}/draft")
def update_wa_message_draft(
    message_id: uuid.UUID,
    payload: WADraftUpdateIn,
    db: Session = Depends(get_db),
):
    msg = db.get(WAMessage, message_id)
    if msg is None:
        raise HTTPException(status_code=404, detail="WA message not found")
    if msg.draft_status in {"APPROVED_SENT","SIMULATED","UNKNOWN"}:
        raise HTTPException(status_code=400, detail="WA draft already approved and sent")
    if payload.discard:
        msg.draft_status = DraftStatus.DISCARDED.value
        msg.reviewed_at = dt.datetime.now(dt.timezone.utc)
    elif payload.draft_body is not None:
        msg.draft_body = payload.draft_body.strip()
    db.commit()
    db.refresh(msg)
    return {
        "id": str(msg.id),
        "draft_body": msg.draft_body,
        "draft_status": msg.draft_status,
        "reviewed_at": msg.reviewed_at.isoformat() if msg.reviewed_at else None,
    }


@router.post("/wa/messages/{message_id}/approve-send")
def approve_send_wa_message(
    message_id: uuid.UUID,
    payload: WAApproveSendIn | None = None,
    dry_run: bool | None = Query(default=None),
    db: Session = Depends(get_db),
):
    msg = db.get(WAMessage, message_id)
    if msg is None:
        raise HTTPException(status_code=404, detail="WA message not found")
    try:
        return approve_and_send_wa_draft(
            db=db,
            inbound_msg=msg,
            edited_body=payload.draft_body if payload else None,
            dry_run=dry_run,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# --- EvolutionAPI Webhook & Dev Simulator ---
def _extract_evolution_text(message_obj: dict[str, Any]) -> str:
    if not isinstance(message_obj, dict):
        return ""
    if isinstance(message_obj.get("conversation"), str):
        return message_obj["conversation"]
    ext = message_obj.get("extendedTextMessage")
    if isinstance(ext, dict) and isinstance(ext.get("text"), str):
        return ext["text"]
    return ""


@router.post("/webhooks/evolution")
def receive_evolution_webhook(
    payload: dict[str, Any],
    x_webhook_secret: str | None = Header(default=None, alias="X-Webhook-Secret"),
    token: str | None = Query(default=None),
    db: Session = Depends(get_db),
):
    _verify_wa_webhook_secret(x_webhook_secret, token)
    from b2b_core import policy
    event=payload.get("data") or payload
    mid=event["key"].get("id") if isinstance(event,dict) and isinstance(event.get("key"),dict) else None
    if not policy.reserve(db,policy.key("evolution",payload.get("instance"),mid or payload),"evolution","ACCEPTED"):
        return {"action":"duplicate"}

    data = payload.get("data") if isinstance(payload.get("data"), dict) else payload
    key = data.get("key") if isinstance(data.get("key"), dict) else {}
    from_me = bool(key.get("fromMe", payload.get("fromMe", False)))
    remote_jid = str(key.get("remoteJid") or data.get("remoteJid") or payload.get("remoteJid") or "")
    ext_id = str(key.get("id") or data.get("id") or "") or None
    instance_name = str(payload.get("instance") or data.get("instance") or "") or None

    body_text = _extract_evolution_text(data.get("message") or {}) or str(
        data.get("text") or payload.get("body_text") or ""
    )
    if not body_text and not from_me and "@g.us" not in remote_jid:
        return {"action": "ignored", "reason": "empty_text_payload"}

    return process_inbound_wa_message(
        db=db,
        remote_jid=remote_jid,
        body_text=body_text,
        external_message_id=ext_id,
        instance_name=instance_name,
        from_me=from_me,
    )


@router.post("/dev/simulate-wa-reply")
def simulate_wa_reply(payload: SimulateWAReplyIn, db: Session = Depends(get_db)):
    if not _wa_dev_enabled():
        raise HTTPException(
            status_code=403,
            detail="Dev simulate-wa-reply disabled (set ENABLE_DEV_ENDPOINTS=true or WA_DRY_RUN=true)",
        )
    lead = db.get(Lead, payload.lead_id)
    if lead is None:
        raise HTTPException(status_code=404, detail="Lead not found")

    e164 = lead.phone_e164 or normalize_phone_e164(
        lead.phone,
        country=lead.country,
        timezone=lead.timezone,
        address=lead.address,
    )
    if not e164:
        raise HTTPException(status_code=400, detail="Lead has no valid phone_e164 for WA simulation")
    if not lead.phone_e164:
        lead.phone_e164 = e164
        db.commit()

    return process_inbound_wa_message(
        db=db,
        remote_jid=e164_to_remote_jid(e164),
        body_text=payload.body_text,
        external_message_id=payload.external_message_id or f"sim-wa-{uuid.uuid4().hex[:12]}",
        instance_name=payload.instance_name,
        from_me=False,
    )
