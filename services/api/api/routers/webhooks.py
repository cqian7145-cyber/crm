"""Webhooks: Typebot demand-research (with Cal.com CTA), Intent Signals inbound, and Cal.com HMAC-verified bookings."""

from __future__ import annotations

import datetime as dt
import hmac
import json
import logging
import os
import uuid
from typing import Any

from fastapi import APIRouter, Body, Depends, Header, HTTPException, Query, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from b2b_core.calcom import (
    build_calcom_booking_url,
    parse_purchase_volume_units,
    verify_calcom_signature,
)
from b2b_core.config import get_settings
from b2b_core.database import get_db
from b2b_core.enums import IntentLevel, LeadStatus, MeetingStatus
from b2b_core.icp_defaults import get_or_create_active_icp_config
from b2b_core.models import EmailVerification, Lead, Meeting, SurveyResponse
from intent_radar.service import ingest_intent_signals
from mailer.imap_listener import cancel_pending_followups_for_lead
from wa_channel.guards import cancel_all_channels_pending_for_lead
from api.schemas import TypebotWebhookIn

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/webhooks", tags=["webhooks"])


def _verify_webhook_secret(header_secret: str | None, query_token: str | None) -> None:
    expected = (os.getenv("TYPEBOT_WEBHOOK_SECRET") or get_settings().typebot_webhook_secret or "").strip()
    if not expected:
        return
    provided = (header_secret or query_token or "").strip()
    if not provided or not hmac.compare_digest(provided, expected):
        raise HTTPException(status_code=401, detail="Invalid Typebot webhook secret")


def _verify_intent_webhook_secret(header_secret: str | None, query_token: str | None) -> None:
    expected = (os.getenv("INTENT_WEBHOOK_SECRET") or get_settings().intent_webhook_secret or "").strip()
    if not expected:
        return
    provided = (header_secret or query_token or "").strip()
    if not provided or not hmac.compare_digest(provided, expected):
        raise HTTPException(status_code=401, detail="Invalid intent webhook secret")


def _is_dev_endpoints_enabled() -> bool:
    settings = get_settings()
    env_flag = os.getenv("ENABLE_DEV_ENDPOINTS")
    if env_flag is not None:
        return env_flag.lower() in ("true", "1", "yes")
    return settings.enable_dev_endpoints


def _parse_iso_dt(value: str | None, fallback: dt.datetime | None = None) -> dt.datetime:
    if value and isinstance(value, str):
        try:
            parsed = dt.datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=dt.timezone.utc)
        except ValueError:
            pass
    return fallback or dt.datetime.now(dt.timezone.utc)


def _match_lead_for_calcom(db: Session, metadata: dict[str, Any], attendee_email: str) -> Lead | None:
    # 1. Priority: metadata.lead_id
    raw_lead_id = metadata.get("lead_id") or metadata.get("leadId")
    if raw_lead_id:
        try:
            lead_uuid = uuid.UUID(str(raw_lead_id).strip())
            lead = db.get(Lead, lead_uuid)
            if lead is not None:
                return lead
        except (ValueError, TypeError):
            pass

    # 2. Fallback: match attendee_email against Lead.primary_email or EmailVerification.email
    email_low = (attendee_email or "").strip().lower()
    if not email_low:
        return None
    lead = db.execute(select(Lead).where(func.lower(Lead.primary_email) == email_low)).scalars().first()
    if lead is not None:
        return lead

    ev = (
        db.execute(select(EmailVerification).where(func.lower(EmailVerification.email) == email_low))
        .scalars()
        .first()
    )
    if ev is not None:
        return db.get(Lead, ev.lead_id)
    return None


def process_calcom_event(db: Session, body: dict[str, Any]) -> dict[str, Any]:
    """Process a verified Cal.com webhook event (BOOKING_CREATED / BOOKING_RESCHEDULED / BOOKING_CANCELLED)."""
    trigger_event = str(body.get("triggerEvent") or body.get("event") or "").strip().upper()
    payload = body.get("payload") if isinstance(body.get("payload"), dict) else body

    cal_uid = str(payload.get("uid") or payload.get("bookingId") or "").strip()
    if not cal_uid:
        raise HTTPException(status_code=400, detail="Cal.com payload missing booking uid")

    attendees = payload.get("attendees") if isinstance(payload.get("attendees"), list) else []
    primary_attendee = attendees[0] if attendees and isinstance(attendees[0], dict) else {}
    attendee_email = str(primary_attendee.get("email") or payload.get("attendeeEmail") or "").strip().lower()
    if not attendee_email:
        attendee_email = "unknown@calcom.local"
    attendee_name = (primary_attendee.get("name") or payload.get("attendeeName") or "").strip() or None
    attendee_tz = (primary_attendee.get("timeZone") or primary_attendee.get("timezone") or payload.get("timeZone") or "").strip() or None

    metadata = payload.get("metadata") if isinstance(payload.get("metadata"), dict) else {}
    event_type = (payload.get("type") or payload.get("eventTitle") or payload.get("title") or "15min-wholesale")
    start_time = _parse_iso_dt(payload.get("startTime"))
    end_time = _parse_iso_dt(payload.get("endTime"), fallback=start_time + dt.timedelta(minutes=15))

    meeting_url = (
        payload.get("meetingUrl")
        or (payload.get("metadata") or {}).get("videoCallUrl")
        or payload.get("videoCallUrl")
        or None
    )
    if not meeting_url and isinstance(payload.get("location"), str) and payload["location"].startswith("http"):
        meeting_url = payload["location"]

    cancellation_reason = (
        payload.get("cancellationReason")
        or payload.get("reason")
        or None
    )

    meeting = db.execute(select(Meeting).where(Meeting.cal_booking_uid == cal_uid)).scalar_one_or_none()
    lead = db.get(Lead, meeting.lead_id) if (meeting and meeting.lead_id) else _match_lead_for_calcom(db, metadata, attendee_email)

    cancelled_emails = 0
    cancelled_wa = 0

    if trigger_event == "BOOKING_CREATED":
        if meeting is None:
            meeting = Meeting(
                lead_id=lead.id if lead else None,
                cal_booking_uid=cal_uid,
                event_type=str(event_type)[:255] if event_type else None,
                attendee_name=attendee_name,
                attendee_email=attendee_email,
                attendee_timezone=attendee_tz,
                start_time=start_time,
                end_time=end_time,
                meeting_url=str(meeting_url)[:1024] if meeting_url else None,
                status=MeetingStatus.SCHEDULED.value,
                needs_manual_attention=False,
                raw_payload=body,
            )
            db.add(meeting)
        else:
            meeting.lead_id = lead.id if lead else meeting.lead_id
            meeting.start_time = start_time
            meeting.end_time = end_time
            meeting.meeting_url = str(meeting_url)[:1024] if meeting_url else meeting.meeting_url
            meeting.status = MeetingStatus.SCHEDULED.value
            meeting.needs_manual_attention = False
            meeting.raw_payload = body

        if lead is not None:
            lead.status = LeadStatus.MEETING_BOOKED.value
            lead.intent_level = IntentLevel.HIGH_INTENT.value
            stop_counts = cancel_all_channels_pending_for_lead(
                db=db,
                lead_id=lead.id,
                reason="Auto-cancelled: prospect booked Cal.com meeting",
            )
            cancelled_emails = stop_counts["cancelled_emails"]
            cancelled_wa = stop_counts["cancelled_wa"]

    elif trigger_event == "BOOKING_RESCHEDULED":
        if meeting is None:
            meeting = Meeting(
                lead_id=lead.id if lead else None,
                cal_booking_uid=cal_uid,
                event_type=str(event_type)[:255] if event_type else None,
                attendee_name=attendee_name,
                attendee_email=attendee_email,
                attendee_timezone=attendee_tz,
                start_time=start_time,
                end_time=end_time,
                meeting_url=str(meeting_url)[:1024] if meeting_url else None,
                status=MeetingStatus.RESCHEDULED.value,
                needs_manual_attention=False,
                raw_payload=body,
            )
            db.add(meeting)
        else:
            meeting.start_time = start_time
            meeting.end_time = end_time
            if attendee_tz:
                meeting.attendee_timezone = attendee_tz
            if meeting_url:
                meeting.meeting_url = str(meeting_url)[:1024]
            meeting.status = MeetingStatus.RESCHEDULED.value
            meeting.needs_manual_attention = False
            meeting.raw_payload = body

        if lead is not None:
            lead.status = LeadStatus.MEETING_BOOKED.value
            lead.intent_level = IntentLevel.HIGH_INTENT.value

    elif trigger_event == "BOOKING_CANCELLED":
        # RED LINE: Never restart automated cold email/WA sequences on meeting cancellation.
        # Mark meeting CANCELLED + needs_manual_attention=True so a human rep follows up personally.
        if meeting is None:
            meeting = Meeting(
                lead_id=lead.id if lead else None,
                cal_booking_uid=cal_uid,
                event_type=str(event_type)[:255] if event_type else None,
                attendee_name=attendee_name,
                attendee_email=attendee_email,
                attendee_timezone=attendee_tz,
                start_time=start_time,
                end_time=end_time,
                meeting_url=str(meeting_url)[:1024] if meeting_url else None,
                status=MeetingStatus.CANCELLED.value,
                needs_manual_attention=True,
                cancellation_reason=str(cancellation_reason)[:1000] if cancellation_reason else "Attendee cancelled booking",
                raw_payload=body,
            )
            db.add(meeting)
        else:
            meeting.status = MeetingStatus.CANCELLED.value
            meeting.needs_manual_attention = True
            meeting.cancellation_reason = (
                str(cancellation_reason)[:1000] if cancellation_reason else "Attendee cancelled booking"
            )
            meeting.raw_payload = body

        if lead is not None:
            note_line = (
                f"[Manual Attention] Cal.com meeting ({cal_uid}) cancelled"
                + (f": {cancellation_reason}" if cancellation_reason else "")
                + " — automated cold outreach intentionally NOT restarted."
            )
            lead.notes = f"{lead.notes}\n{note_line}".strip() if lead.notes else note_line
            logger.warning("[CALCOM_CANCELLED] Lead %s meeting %s cancelled; manual follow-up required.", lead.id, cal_uid)
    else:
        raise HTTPException(status_code=400, detail=f"Unsupported Cal.com triggerEvent: {trigger_event}")

    db.commit()
    db.refresh(meeting)
    if lead is not None:
        db.refresh(lead)

    return {
        "status": "accepted",
        "trigger_event": trigger_event,
        "meeting_id": str(meeting.id),
        "cal_booking_uid": meeting.cal_booking_uid,
        "meeting_status": meeting.status,
        "needs_manual_attention": meeting.needs_manual_attention,
        "lead_id": str(lead.id) if lead else None,
        "lead_status": lead.status if lead else None,
        "cancelled_emails": cancelled_emails,
        "cancelled_wa": cancelled_wa,
        "restarted_automation": False,
    }


@router.post("/typebot")
def receive_typebot_webhook(
    payload: TypebotWebhookIn,
    x_webhook_secret: str | None = Header(default=None, alias="X-Webhook-Secret"),
    token: str | None = Query(default=None),
    db: Session = Depends(get_db),
):
    _verify_webhook_secret(x_webhook_secret, token)
    from b2b_core import policy
    if not policy.reserve(db,policy.key("typebot",payload.result_id or payload.model_dump(mode="json")),"typebot","ACCEPTED"):
        return {"status":"duplicate"}

    lead = db.get(Lead, payload.lead_id)
    if lead is None:
        raise HTTPException(status_code=404, detail=f"Lead {payload.lead_id} not found")

    # Idempotency check if Typebot retries the same result_id
    existing = None
    if payload.result_id:
        existing = db.execute(
            select(SurveyResponse).where(SurveyResponse.typebot_result_id == payload.result_id)
        ).scalar_one_or_none()

    answers = dict(payload.answers or {})
    purchase_volume = payload.purchase_volume or answers.get("purchase_volume") or answers.get("volume")
    pain_points = payload.pain_points or answers.get("pain_points") or answers.get("pain_point")
    budget_range = payload.budget_range or answers.get("budget_range") or answers.get("budget")

    if existing is None:
        survey = SurveyResponse(
            lead_id=lead.id,
            typebot_result_id=payload.result_id,
            purchase_volume=str(purchase_volume) if purchase_volume is not None else None,
            pain_points=str(pain_points) if pain_points is not None else None,
            budget_range=str(budget_range) if budget_range is not None else None,
            raw_answers=answers or {
                "purchase_volume": purchase_volume,
                "pain_points": pain_points,
                "budget_range": budget_range,
            },
        )
        db.add(survey)
    else:
        survey = existing

    lead.status = LeadStatus.SURVEYED.value
    lead.intent_level = IntentLevel.HIGH_INTENT.value

    cancelled_followups = cancel_pending_followups_for_lead(
        db=db,
        lead_id=lead.id,
        reason="Auto-cancelled: lead completed Typebot demand survey",
    )

    # V2.2: Compute Cal.com booking CTA & pre-filled booking URL based on MOQ threshold
    cfg = get_or_create_active_icp_config(db)
    min_moq = cfg.calcom_min_moq if cfg.calcom_min_moq is not None else get_settings().calcom_min_moq
    parsed_volume = parse_purchase_volume_units(purchase_volume)

    notes_parts = []
    if purchase_volume:
        notes_parts.append(f"Volume: {purchase_volume}")
    if budget_range:
        notes_parts.append(f"Budget: {budget_range}")
    if pain_points:
        notes_parts.append(f"Pain: {str(pain_points)[:180]}")

    booking_url = build_calcom_booking_url(
        cfg.calcom_booking_url,
        lead_id=lead.id,
        name=lead.company_name,
        email=lead.primary_email,
        notes=" | ".join(notes_parts) if notes_parts else None,
    )

    if booking_url:
        if min_moq and min_moq > 0:
            show_booking_cta = (parsed_volume is not None and parsed_volume >= min_moq)
        else:
            show_booking_cta = True
    else:
        show_booking_cta = False

    db.commit()
    db.refresh(survey)

    return {
        "status": "accepted",
        "survey_response_id": str(survey.id),
        "lead_id": str(lead.id),
        "lead_status": lead.status,
        "intent_level": lead.intent_level,
        "cancelled_followups": cancelled_followups,
        "show_booking_cta": show_booking_cta,
        "booking_url": booking_url if show_booking_cta else None,
        "calcom_booking_url": booking_url,
        "parsed_purchase_volume": parsed_volume,
        "calcom_min_moq": min_moq,
    }


@router.post("/intent-signals")
def receive_intent_signals_webhook(
    payload: Any = Body(...),
    x_webhook_secret: str | None = Header(default=None, alias="X-Webhook-Secret"),
    token: str | None = Query(default=None),
    db: Session = Depends(get_db),
):
    """Generic inbound webhook for subscope, n8n, Apify, or custom scrapers pushing single or batch signals."""
    _verify_intent_webhook_secret(x_webhook_secret, token)

    if isinstance(payload, list):
        items = payload
    elif isinstance(payload, dict) and isinstance(payload.get("signals"), list):
        items = payload["signals"]
    elif isinstance(payload, dict):
        items = [payload]
    else:
        raise HTTPException(status_code=400, detail="Expected signal object, array, or {'signals': [...]}")

    result = ingest_intent_signals(db, items)
    return {
        "status": "accepted",
        "received": result["received"],
        "inserted": result["inserted"],
        "skipped_duplicates": result["skipped_duplicates"],
        "signal_ids": [str(s.id) for s in result["signals"]],
    }


@router.post("/calcom")
async def receive_calcom_webhook(
    request: Request,
    x_cal_signature_256: str | None = Header(default=None, alias="x-cal-signature-256"),
    db: Session = Depends(get_db),
):
    """Receive Cal.com booking lifecycle webhooks verified with HMAC-SHA256 (`x-cal-signature-256`)."""
    raw_body = await request.body()
    secret = (os.getenv("CALCOM_WEBHOOK_SECRET") or get_settings().calcom_webhook_secret or "").strip()

    if secret:
        if not verify_calcom_signature(raw_body, x_cal_signature_256, secret):
            raise HTTPException(status_code=401, detail="Invalid Cal.com HMAC-SHA256 signature")
    elif not _is_dev_endpoints_enabled():
        raise HTTPException(status_code=401, detail="CALCOM_WEBHOOK_SECRET is not configured")
    else:
        logger.warning("[CALCOM_WEBHOOK] Running unsigned in dev mode because CALCOM_WEBHOOK_SECRET is empty.")

    try:
        body = json.loads(raw_body.decode("utf-8"))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid JSON payload: {exc}") from exc

    from b2b_core import policy
    if not policy.reserve(db,policy.key("calcom",body),"calcom","ACCEPTED"):
        return {"status":"duplicate"}
    return process_calcom_event(db, body)
