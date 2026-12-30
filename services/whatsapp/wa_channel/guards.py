"""WhatsApp anti-ban guards, weekday 09:00-18:00 window, instance circuit breaker, and cross-channel stop/suppression."""

from __future__ import annotations

import datetime as dt
import logging
import os
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from b2b_core.config import get_settings
from b2b_core.enums import (
    EmailLogStatus,
    SuppressionReason,
    WAInstanceStatus,
    WAMessageStatus,
    WAStatus,
)
from b2b_core.models import (
    EmailLog,
    Lead,
    SuppressionEntry,
    WAInstance,
    WAMessage,
)
from mailer.guards import add_to_suppression_list, extract_domain

logger = logging.getLogger(__name__)

WA_CONSECUTIVE_ERROR_THRESHOLD = 3


def is_within_wa_sending_window(
    timezone_name: str | None,
    now_utc: dt.datetime | None = None,
    ignore_window: bool | None = None,
) -> tuple[bool, str]:
    """Enforce WhatsApp sending strictly during recipient local weekday 09:00 - 18:00."""
    env_flag = os.getenv("IGNORE_TIMEZONE_WINDOW")
    should_ignore = (
        ignore_window
        if ignore_window is not None
        else (
            env_flag.lower() in ("true", "1", "yes")
            if env_flag is not None
            else get_settings().ignore_timezone_window
        )
    )
    if should_ignore:
        return True, "window_ignored"

    tz_name = (timezone_name or "UTC").strip() or "UTC"
    try:
        tz = ZoneInfo(tz_name)
    except ZoneInfoNotFoundError:
        tz = ZoneInfo("UTC")
        tz_name = "UTC"

    ref_utc = now_utc or dt.datetime.now(dt.timezone.utc)
    if ref_utc.tzinfo is None:
        ref_utc = ref_utc.replace(tzinfo=dt.timezone.utc)
    local_dt = ref_utc.astimezone(tz)

    is_weekday = local_dt.weekday() < 5
    in_hours = dt.time(9, 0) <= local_dt.time() <= dt.time(18, 0)
    if is_weekday and in_hours:
        return True, f"in_wa_window:{tz_name}:{local_dt.strftime('%a %H:%M')}"
    return False, f"outside_wa_window:{tz_name}:{local_dt.strftime('%a %H:%M')}"


def is_phone_or_lead_suppressed(db: Session, lead: Lead, phone_e164: str | None = None) -> tuple[bool, str | None]:
    """Check suppression_list across email, domain, AND E.164 phone."""
    conditions = []
    target_phone = phone_e164 or lead.phone_e164
    if target_phone:
        conditions.append(SuppressionEntry.phone_e164 == target_phone)
    if lead.primary_email:
        email_low = lead.primary_email.strip().lower()
        conditions.append(func.lower(SuppressionEntry.email) == email_low)
        conditions.append(func.lower(SuppressionEntry.domain) == extract_domain(email_low))
    if not conditions:
        return False, None

    entry = db.execute(select(SuppressionEntry).where(or_(*conditions))).scalars().first()
    if entry is None:
        return False, None
    return True, f"suppressed:{entry.reason}"


def add_phone_to_suppression_list(
    db: Session,
    phone_e164: str,
    reason: str = SuppressionReason.UNSUBSCRIBED.value,
    notes: str | None = None,
) -> SuppressionEntry:
    existing = db.execute(
        select(SuppressionEntry).where(SuppressionEntry.phone_e164 == phone_e164)
    ).scalar_one_or_none()
    if existing is not None:
        return existing
    entry = SuppressionEntry(phone_e164=phone_e164, reason=reason, notes=notes)
    db.add(entry)
    db.flush()
    return entry


def suppress_lead_all_channels(
    db: Session,
    lead: Lead,
    reason: str = SuppressionReason.UNSUBSCRIBED.value,
    notes: str | None = None,
    extra_email: str | None = None,
    extra_phone_e164: str | None = None,
) -> dict[str, list[str]]:
    """Cross-channel unsubscribe/DNC: write lead's email, domain, AND E.164 phone to suppression_list."""
    added: dict[str, list[str]] = {"emails": [], "domains": [], "phones": []}

    emails = {
        e.strip().lower()
        for e in (lead.primary_email, extra_email)
        if e and "@" in e
    }
    for em in emails:
        add_to_suppression_list(db, reason=reason, email=em, notes=notes)
        added["emails"].append(em)
        dom = extract_domain(em)
        if dom:
            add_to_suppression_list(db, reason=reason, domain=dom, notes=notes)
            added["domains"].append(dom)

    phones = {p.strip() for p in (lead.phone_e164, extra_phone_e164) if p and p.strip()}
    for ph in phones:
        add_phone_to_suppression_list(db, phone_e164=ph, reason=reason, notes=notes)
        added["phones"].append(ph)

    lead.wa_status = WAStatus.OPTED_OUT.value
    return added


def cancel_pending_wa_messages_for_lead(db: Session, lead_id, reason: str) -> int:
    res = db.execute(
        update(WAMessage)
        .where(
            WAMessage.lead_id == lead_id,
            WAMessage.status == WAMessageStatus.PENDING.value,
        )
        .values(
            status=WAMessageStatus.CANCELLED.value,
            error_message=reason,
            updated_at=dt.datetime.now(dt.timezone.utc),
        )
    )
    return int(res.rowcount or 0)


def cancel_all_channels_pending_for_lead(db: Session, lead_id, reason: str) -> dict[str, int]:
    """Cross-channel stop: cancel all QUEUED email_logs AND all PENDING wa_messages for a lead."""
    email_res = db.execute(
        update(EmailLog)
        .where(
            EmailLog.lead_id == lead_id,
            EmailLog.status == EmailLogStatus.QUEUED.value,
        )
        .values(
            status=EmailLogStatus.CANCELLED.value,
            error_message=reason,
            updated_at=dt.datetime.now(dt.timezone.utc),
        )
    )
    wa_cancelled = cancel_pending_wa_messages_for_lead(db, lead_id, reason)
    return {
        "cancelled_emails": int(email_res.rowcount or 0),
        "cancelled_wa": wa_cancelled,
    }


def rollover_wa_instance_counters_if_needed(instance: WAInstance, today: dt.date | None = None) -> None:
    current_day = today or dt.date.today()
    if instance.daily_counter_reset_date != current_day:
        instance.sent_today = 0
        instance.daily_counter_reset_date = current_day


def record_wa_send_success(instance: WAInstance) -> None:
    rollover_wa_instance_counters_if_needed(instance)
    instance.sent_today += 1
    instance.consecutive_errors = 0
    instance.last_sent_at = dt.datetime.now(dt.timezone.utc)
    instance.last_error = None


def record_wa_send_error(instance: WAInstance, error_message: str, disconnected: bool = False) -> bool:
    """Increment consecutive_errors; trip PAUSED_ERROR at >= 3 consecutive errors or DISCONNECTED state."""
    rollover_wa_instance_counters_if_needed(instance)
    instance.consecutive_errors += 1
    instance.last_error = error_message[:1000]
    if disconnected or instance.consecutive_errors >= WA_CONSECUTIVE_ERROR_THRESHOLD:
        instance.status = WAInstanceStatus.PAUSED_ERROR.value
        logger.error(
            "[WA_CIRCUIT_BREAKER] Instance %s tripped -> PAUSED_ERROR (consecutive_errors=%s, disconnected=%s): %s",
            instance.instance_name,
            instance.consecutive_errors,
            disconnected,
            error_message,
        )
        return True
    return False
