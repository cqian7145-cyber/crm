"""V2.2 Intent Signal Radar & Cal.com Meetings endpoints + Dev booking simulator."""

from __future__ import annotations

import datetime as dt
import json
import os
import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import desc, select
from sqlalchemy.orm import Session, selectinload

from b2b_core.calcom import compute_calcom_signature, verify_calcom_signature
from b2b_core.config import get_settings
from b2b_core.database import get_db
from b2b_core.enums import IntentSignalStatus, MeetingStatus
from b2b_core.models import IntentSignal, Lead, Meeting
from intent_radar.service import promote_signal_to_lead, scan_intent_feed
from api.routers.webhooks import process_calcom_event
from api.schemas import IntentSignalOut, MeetingOut, SimulateCalcomBookingIn

router = APIRouter(tags=["intent-and-calcom"])


def _is_dev_endpoints_enabled() -> bool:
    settings = get_settings()
    env_flag = os.getenv("ENABLE_DEV_ENDPOINTS")
    if env_flag is not None:
        return env_flag.lower() in ("true", "1", "yes")
    return settings.enable_dev_endpoints


def _serialize_meeting(m: Meeting) -> dict[str, Any]:
    lead = m.lead
    return {
        "id": m.id,
        "lead_id": m.lead_id,
        "cal_booking_uid": m.cal_booking_uid,
        "event_type": m.event_type,
        "attendee_name": m.attendee_name,
        "attendee_email": m.attendee_email,
        "attendee_timezone": m.attendee_timezone,
        "start_time": m.start_time,
        "end_time": m.end_time,
        "meeting_url": m.meeting_url,
        "status": m.status,
        "needs_manual_attention": m.needs_manual_attention,
        "cancellation_reason": m.cancellation_reason,
        "created_at": m.created_at,
        "updated_at": m.updated_at,
        "lead_summary": (
            {
                "company_name": lead.company_name,
                "status": lead.status,
                "intent_level": lead.intent_level,
                "lead_source": lead.lead_source,
                "country": lead.country,
                "city": lead.city,
                "timezone": lead.timezone,
                "primary_email": lead.primary_email,
                "phone_e164": lead.phone_e164,
            }
            if lead is not None
            else None
        ),
    }


@router.get("/api/intent-signals", response_model=list[IntentSignalOut])
def list_intent_signals(
    status: str | None = Query(default=None),
    source_platform: str | None = Query(default=None),
    min_score: int | None = Query(default=None, ge=0, le=100),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
):
    from b2b_core import policy
    origin = "SIMULATED" if policy.mode(db)[0]=="DEMO" else "LIVE"
    stmt = select(IntentSignal).where(IntentSignal.research_origin==origin).order_by(desc(IntentSignal.ai_intent_score), desc(IntentSignal.detected_at))
    if status:
        stmt = stmt.where(IntentSignal.status == status.upper())
    if source_platform:
        stmt = stmt.where(IntentSignal.source_platform == source_platform.upper())
    if min_score is not None:
        stmt = stmt.where(IntentSignal.ai_intent_score >= min_score)
    return db.execute(stmt.limit(limit)).scalars().all()


@router.post("/api/intent-signals/scan")
def trigger_intent_signal_scan(
    force_mock: bool | None = Query(default=None),
    db: Session = Depends(get_db),
):
    """Scan configured RSS feeds or deterministic mock posts (when MOCK_INTENT_FEED=true)."""
    result = scan_intent_feed(db, force_mock=force_mock)
    return {
        "received": result["received"],
        "inserted": result["inserted"],
        "skipped_duplicates": result["skipped_duplicates"],
        "signals": [IntentSignalOut.model_validate(s).model_dump(mode="json") for s in result["signals"]],
    }


@router.post("/api/intent-signals/{signal_id}/promote")
def promote_intent_signal(signal_id: uuid.UUID, db: Session = Depends(get_db)):
    """Promote an intent signal into an INTENT_SIGNAL Lead with pre-filled AIEnrichment context."""
    try:
        signal, lead = promote_signal_to_lead(db, signal_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {
        "signal_id": str(signal.id),
        "signal_status": signal.status,
        "lead_id": str(lead.id),
        "lead_company_name": lead.company_name,
        "lead_source": lead.lead_source,
        "lead_status": lead.status,
        "intent_level": lead.intent_level,
    }


@router.post("/api/intent-signals/{signal_id}/ignore", response_model=IntentSignalOut)
def ignore_intent_signal(signal_id: uuid.UUID, db: Session = Depends(get_db)):
    signal = db.get(IntentSignal, signal_id)
    if signal is None:
        raise HTTPException(status_code=404, detail="IntentSignal not found")
    signal.status = IntentSignalStatus.IGNORED.value
    db.commit()
    db.refresh(signal)
    return signal


@router.get("/api/meetings", response_model=list[MeetingOut])
def list_meetings(
    status: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
):
    stmt = select(Meeting).options(selectinload(Meeting.lead)).order_by(desc(Meeting.start_time))
    if status:
        stmt = stmt.where(Meeting.status == status.upper())
    rows = db.execute(stmt.limit(limit)).scalars().all()
    return [_serialize_meeting(m) for m in rows]


@router.post("/api/dev/simulate-calcom-booking")
def simulate_calcom_booking(payload: SimulateCalcomBookingIn, db: Session = Depends(get_db)):
    """Dev helper: build & HMAC-SHA256-sign a real Cal.com webhook payload and run it through the Cal.com handler."""
    if not _is_dev_endpoints_enabled():
        raise HTTPException(status_code=403, detail="Dev endpoints are disabled (ENABLE_DEV_ENDPOINTS=false)")

    lead = db.get(Lead, payload.lead_id) if payload.lead_id else None
    if payload.lead_id and lead is None:
        raise HTTPException(status_code=404, detail="Lead not found")

    now = dt.datetime.now(dt.timezone.utc)
    start_dt = payload.start_time or (now + dt.timedelta(days=2)).replace(hour=15, minute=0, second=0, microsecond=0)
    end_dt = payload.end_time or (start_dt + dt.timedelta(minutes=15))
    uid = payload.cal_booking_uid or f"cal_sim_{uuid.uuid4().hex[:10]}"

    attendee_email = payload.attendee_email or (lead.primary_email if lead and lead.primary_email else "buyer@example-distributor.com")
    attendee_name = payload.attendee_name or (lead.company_name if lead else "Overseas Buyer")
    attendee_tz = payload.attendee_timezone or (lead.timezone if lead and lead.timezone else "America/New_York")

    calcom_body: dict[str, Any] = {
        "triggerEvent": payload.event,
        "createdAt": now.isoformat(),
        "payload": {
            "uid": uid,
            "type": "15min-wholesale",
            "title": "15-Min B2B Wholesale Sourcing Call",
            "startTime": start_dt.isoformat(),
            "endTime": end_dt.isoformat(),
            "meetingUrl": payload.meeting_url,
            "cancellationReason": payload.cancellation_reason,
            "attendees": [
                {
                    "name": attendee_name,
                    "email": attendee_email,
                    "timeZone": attendee_tz,
                }
            ],
            "metadata": {"lead_id": str(lead.id)} if lead else {},
        },
    }

    secret = (os.getenv("CALCOM_WEBHOOK_SECRET") or get_settings().calcom_webhook_secret or "").strip()
    raw_bytes = json.dumps(calcom_body).encode("utf-8")
    signature = compute_calcom_signature(raw_bytes, secret) if secret else ""
    signature_verified = verify_calcom_signature(raw_bytes, signature, secret) if secret else False

    result = process_calcom_event(db, calcom_body)
    result["simulated_signature_verified"] = signature_verified
    return result
