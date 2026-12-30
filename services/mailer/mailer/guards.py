"""Three production anti-failure guards: suppression/domain cap, timezone window, and circuit breaker."""

from __future__ import annotations

import datetime as dt
import logging
import os
import uuid
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
from sqlalchemy import distinct, func, or_, select
from sqlalchemy.orm import Session

from b2b_core.config import get_settings
from b2b_core.enums import AccountHealthStatus, EmailLogStatus, LeadStatus, SuppressionReason
from b2b_core.icp_defaults import get_or_create_active_icp_config
from b2b_core.models import EmailLog, Lead, SendingAccount, SuppressionEntry

logger = logging.getLogger(__name__)

MAX_DOMAIN_CONTACTS_7D = 2
CONSECUTIVE_ERROR_THRESHOLD = 3
BOUNCE_RATE_THRESHOLD = 0.03
MAX_OOO_RESCHEDULES = 2


def check_icp_gate(db: Session, lead: Lead) -> tuple[bool, str]:
    """V2.0 hard ICP gate: block LOW_FIT or icp_score < min_score unless icp_override=True."""
    if lead.icp_override:
        return True, "icp_overridden"
    if lead.status == LeadStatus.LOW_FIT.value:
        return False, f"icp_low_fit_blocked:score={lead.icp_score}"
    if lead.icp_score is not None:
        min_score = get_or_create_active_icp_config(db).min_score
        if lead.icp_score < min_score:
            return False, f"icp_score_below_min:{lead.icp_score}<{min_score}"
    return True, "icp_passed"


def align_to_next_sending_window(
    timezone_name: str | None,
    earliest_utc: dt.datetime,
) -> dt.datetime:
    """Shift a UTC datetime forward to the earliest weekday 08:30-11:30 slot in recipient's local timezone."""
    tz_name = (timezone_name or "UTC").strip() or "UTC"
    try:
        tz = ZoneInfo(tz_name)
    except ZoneInfoNotFoundError:
        tz = ZoneInfo("UTC")

    ref_utc = earliest_utc if earliest_utc.tzinfo is not None else earliest_utc.replace(tzinfo=dt.timezone.utc)
    local_dt = ref_utc.astimezone(tz)

    for _ in range(14):
        if local_dt.weekday() < 5:
            t = local_dt.time()
            if t < dt.time(8, 30):
                aligned_local = local_dt.replace(hour=9, minute=0, second=0, microsecond=0)
                return aligned_local.astimezone(dt.timezone.utc)
            if dt.time(8, 30) <= t <= dt.time(11, 30):
                return local_dt.astimezone(dt.timezone.utc)
        # Advance to next calendar day at 09:00 local time
        next_day = local_dt.date() + dt.timedelta(days=1)
        local_dt = dt.datetime.combine(next_day, dt.time(9, 0), tzinfo=tz)

    return ref_utc


def extract_domain(email: str) -> str:
    cleaned = email.strip().lower()
    return cleaned.split("@", 1)[1] if "@" in cleaned else cleaned


def is_suppressed(db: Session, email: str) -> tuple[bool, str | None]:
    """Check whether an email address or its domain exists in `suppression_list`."""
    email_lower = email.strip().lower()
    domain_lower = extract_domain(email_lower)

    entry = db.execute(
        select(SuppressionEntry).where(
            or_(
                func.lower(SuppressionEntry.email) == email_lower,
                func.lower(SuppressionEntry.domain) == domain_lower,
            )
        )
    ).scalars().first()
    if entry is None:
        return False, None
    return True, f"suppressed:{entry.reason}"


def add_to_suppression_list(
    db: Session,
    reason: str,
    email: str | None = None,
    domain: str | None = None,
    notes: str | None = None,
) -> SuppressionEntry:
    """Idempotently add an email or domain to global suppression_list."""
    norm_email = email.strip().lower() if email else None
    norm_domain = domain.strip().lower() if domain else None

    existing = None
    if norm_email:
        existing = db.execute(
            select(SuppressionEntry).where(func.lower(SuppressionEntry.email) == norm_email)
        ).scalar_one_or_none()
    elif norm_domain:
        existing = db.execute(
            select(SuppressionEntry).where(func.lower(SuppressionEntry.domain) == norm_domain)
        ).scalar_one_or_none()

    if existing is not None:
        return existing

    entry = SuppressionEntry(
        email=norm_email,
        domain=norm_domain,
        reason=reason,
        notes=notes,
    )
    db.add(entry)
    db.flush()
    return entry


def count_domain_contacts_last_7_days(
    db: Session,
    email: str,
    exclude_lead_id: uuid.UUID | None = None,
    include_queued: bool = False,
) -> int:
    """Count distinct leads contacted at the same recipient domain in the last 7 days."""
    domain = extract_domain(email)
    cutoff = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=7)
    statuses = [EmailLogStatus.SENT.value, EmailLogStatus.REPLIED.value, EmailLogStatus.SENDING.value]
    if include_queued:
        statuses.append(EmailLogStatus.QUEUED.value)

    stmt = select(func.count(distinct(EmailLog.lead_id))).where(
        EmailLog.status.in_(statuses),
        func.lower(EmailLog.recipient_email).like(f"%@{domain}"),
        or_(EmailLog.sent_at >= cutoff, EmailLog.created_at >= cutoff),
    )
    if exclude_lead_id is not None:
        stmt = stmt.where(EmailLog.lead_id != exclude_lead_id)
    return int(db.execute(stmt).scalar_one() or 0)


def check_domain_7day_cap(
    db: Session,
    email: str,
    lead_id: uuid.UUID,
    include_queued: bool = False,
) -> tuple[bool, int]:
    """Return (allowed, current_count). Enforces <= 2 distinct people per domain in 7 days."""
    current = count_domain_contacts_last_7_days(
        db,
        email=email,
        exclude_lead_id=lead_id,
        include_queued=include_queued,
    )
    return current < MAX_DOMAIN_CONTACTS_7D, current


def is_within_sending_window(
    timezone_name: str | None,
    now_utc: dt.datetime | None = None,
    ignore_window: bool | None = None,
) -> tuple[bool, str]:
    """Enforce sending strictly during recipient local weekday 08:30 - 11:30."""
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

    is_weekday = local_dt.weekday() < 5  # Mon=0 .. Fri=4
    local_time = local_dt.time()
    in_hours = dt.time(8, 30) <= local_time <= dt.time(11, 30)

    if is_weekday and in_hours:
        return True, f"in_window:{tz_name}:{local_dt.strftime('%a %H:%M')}"
    return False, f"outside_window:{tz_name}:{local_dt.strftime('%a %H:%M')}"


def rollover_daily_counters_if_needed(account: SendingAccount, today: dt.date | None = None) -> None:
    current_day = today or dt.date.today()
    if account.daily_counter_reset_date != current_day:
        account.sent_today = 0
        account.bounces_today = 0
        account.daily_counter_reset_date = current_day


def _emit_circuit_breaker_alert(account: SendingAccount, reason: str) -> None:
    logger.error(
        "[CIRCUIT_BREAKER] Sending account %s (%s) tripped -> PAUSED_ERROR: %s",
        account.email,
        account.id,
        reason,
    )
    webhook_url = (os.getenv("ALERT_WEBHOOK_URL") or get_settings().alert_webhook_url).strip()
    if not webhook_url:
        return
    try:
        httpx.post(
            webhook_url,
            json={
                "event": "sending_account_circuit_breaker",
                "account_id": str(account.id),
                "account_email": account.email,
                "health_status": account.health_status,
                "consecutive_errors": account.consecutive_errors,
                "bounces_today": account.bounces_today,
                "sent_today": account.sent_today,
                "reason": reason,
            },
            timeout=5.0,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("Alert webhook delivery failed: %s", exc)


def record_account_send_success(account: SendingAccount) -> None:
    rollover_daily_counters_if_needed(account)
    account.sent_today += 1
    account.consecutive_errors = 0
    account.last_sent_at = dt.datetime.now(dt.timezone.utc)
    account.last_error = None


def record_account_send_error(account: SendingAccount, error_message: str) -> bool:
    """Increment consecutive_errors; trip circuit breaker at >= 3 consecutive errors."""
    rollover_daily_counters_if_needed(account)
    account.consecutive_errors += 1
    account.last_error = error_message[:1000]
    if account.consecutive_errors >= CONSECUTIVE_ERROR_THRESHOLD:
        account.health_status = AccountHealthStatus.PAUSED_ERROR.value
        _emit_circuit_breaker_alert(
            account,
            f"consecutive_errors={account.consecutive_errors} (threshold={CONSECUTIVE_ERROR_THRESHOLD}): {error_message}",
        )
        return True
    return False


def record_account_bounce(db: Session, account: SendingAccount, recipient_email: str, detail: str = "") -> bool:
    """Increment bounces_today, suppress bounced address, and trip breaker if bounce rate > 3%."""
    rollover_daily_counters_if_needed(account)
    account.bounces_today += 1
    add_to_suppression_list(
        db,
        reason=SuppressionReason.HARD_BOUNCE.value,
        email=recipient_email,
        notes=detail or f"Hard bounce detected on {account.email}",
    )
    denominator = max(account.sent_today, 1)
    bounce_rate = account.bounces_today / denominator
    if bounce_rate > BOUNCE_RATE_THRESHOLD:
        reason = f"bounce_rate={bounce_rate:.1%} ({account.bounces_today}/{account.sent_today}) exceeded 3% threshold"
        account.health_status = AccountHealthStatus.PAUSED_ERROR.value
        account.last_error = reason
        _emit_circuit_breaker_alert(account, reason)
        return True
    return False
