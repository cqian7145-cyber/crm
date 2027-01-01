"""Cold email multi-inbox rotation dispatcher with plain-text sending & dry-run mode."""

from __future__ import annotations

import datetime as dt
import logging
import os
import random
import smtplib
import uuid
from dataclasses import dataclass
from email.message import EmailMessage

from sqlalchemy import asc, desc, func, select
from sqlalchemy.orm import Session

from b2b_core import policy
from b2b_core.config import get_settings
from b2b_core.enums import (
    AccountHealthStatus,
    DraftStatus,
    EmailLogStatus,
    EmailVerificationStatus,
    LeadStatus,
    SequenceStatus,
)
from b2b_core.models import (
    EmailLog,
    EmailReply,
    EmailSequence,
    EmailVerification,
    Lead,
    LeadContact,
    SendingAccount,
)
from mailer.guards import (
    check_domain_7day_cap,
    check_icp_gate,
    is_suppressed,
    is_within_sending_window,
    record_account_send_error,
    rollover_daily_counters_if_needed,
)

logger = logging.getLogger(__name__)


def select_best_recipient_for_lead(
    db: Session,
    lead: Lead,
) -> tuple[EmailVerification | None, LeadContact | None]:
    """V3.1 recipient selector: prioritize verified primary decision-maker contact over generic role mailboxes."""
    valid_evs = (
        db.execute(
            select(EmailVerification).where(
                EmailVerification.lead_id == lead.id,
                EmailVerification.status == EmailVerificationStatus.VALID.value,
                EmailVerification.is_catch_all.is_(False),
                EmailVerification.is_disposable.is_(False),
            )
        )
        .scalars()
        .all()
    )
    if not valid_evs:
        return None, None

    ev_by_id = {ev.id: ev for ev in valid_evs}
    ev_by_email = {ev.email.lower(): ev for ev in valid_evs}

    # 1. Primary decision-maker contact with VALID non-catch-all verification
    contacts = (
        db.execute(
            select(LeadContact)
            .where(LeadContact.lead_id == lead.id)
            .order_by(desc(LeadContact.is_primary), desc(LeadContact.created_at))
        )
        .scalars()
        .all()
    )
    for contact in contacts:
        ev = (
            ev_by_id.get(contact.email_verification_id)
            if contact.email_verification_id
            else ev_by_email.get(contact.email.lower())
        )
        if ev is not None and not ev.is_role_account:
            return ev, contact

    # 2. Any non-role VALID personal email (preferring lead.primary_email if non-role)
    non_role_evs = [ev for ev in valid_evs if not ev.is_role_account]
    if non_role_evs:
        if lead.primary_email:
            for ev in non_role_evs:
                if ev.email.lower() == lead.primary_email.lower():
                    return ev, None
        return non_role_evs[0], None

    # 3. Fallback to lead.primary_email if VALID, else first valid role email
    if lead.primary_email and lead.primary_email.lower() in ev_by_email:
        return ev_by_email[lead.primary_email.lower()], None
    return valid_evs[0], None


@dataclass
class DispatchOutcome:
    log_id: str
    status: str
    detail: str
    sending_account_email: str | None = None
    message_id: str | None = None


def _is_dry_run(dry_run: bool | None = None) -> bool:
    if dry_run is not None:
        return dry_run
    env_val = os.getenv("MAILER_DRY_RUN")
    if env_val is not None:
        return env_val.lower() in ("true", "1", "yes")
    return get_settings().mailer_dry_run


def generate_rfc5322_message_id(sender_email: str) -> str:
    domain = sender_email.split("@", 1)[1] if "@" in sender_email else "outreach.local"
    return f"<{uuid.uuid4().hex}.{int(dt.datetime.now(dt.timezone.utc).timestamp())}@{domain}>"


def pick_next_sending_account(
    db: Session, min_spacing_seconds: int = 0, simulation=False
) -> SendingAccount | None:
    """Round-robin least-recently-used healthy sending account under its daily cap."""
    accounts = (
        db.execute(
            select(SendingAccount)
            .where(
                SendingAccount.is_active.is_(True),
                SendingAccount.health_status.in_(
                    [
                        AccountHealthStatus.HEALTHY.value,
                        AccountHealthStatus.WARMING.value,
                    ]
                ),
            )
            .order_by(
                asc(SendingAccount.last_sent_at).nulls_first(),
                asc(SendingAccount.sent_today),
            )
        )
        .scalars()
        .all()
    )

    if simulation:
        from sqlalchemy import func

        last = dict(
            db.execute(
                select(EmailLog.sending_account_id, func.max(EmailLog.simulated_at))
                .where(EmailLog.simulated_at.is_not(None))
                .group_by(EmailLog.sending_account_id)
            ).all()
        )
        accounts.sort(
            key=lambda a: last.get(
                a.id, dt.datetime.min.replace(tzinfo=dt.timezone.utc)
            )
        )
    now = dt.datetime.now(dt.timezone.utc)
    today = dt.date.today()

    for acct in accounts:
        rollover_daily_counters_if_needed(acct, today=today)
        if acct.sent_today >= acct.daily_limit:
            continue
        if min_spacing_seconds > 0 and acct.last_sent_at is not None:
            elapsed = (now - acct.last_sent_at).total_seconds()
            if elapsed < min_spacing_seconds:
                continue
        return acct
    return None


def _send_via_smtp_plaintext(
    account: SendingAccount,
    log: EmailLog,
    message_id: str,
    references_header: str | None = None,
) -> None:
    msg = EmailMessage()
    msg["From"] = f"{account.from_name} <{account.email}>"
    msg["To"] = log.recipient_email
    msg["Subject"] = log.subject
    msg["Message-ID"] = message_id
    if log.in_reply_to_message_id:
        msg["In-Reply-To"] = log.in_reply_to_message_id
        msg["References"] = references_header or log.in_reply_to_message_id
    msg.set_content(log.body_text, subtype="plain", charset="utf-8")

    import ssl

    policy.require(account.smtp_use_tls, "TLS required")
    context = ssl.create_default_context()
    connection = (
        smtplib.SMTP_SSL(account.smtp_host, 465, timeout=15, context=context)
        if account.smtp_port == 465
        else smtplib.SMTP(account.smtp_host, account.smtp_port, timeout=15)
    )
    with connection as server:
        server.ehlo()
        if account.smtp_port != 465:
            server.starttls(context=context)
            server.ehlo()
        server.login(account.smtp_username, account.smtp_password)
        server.send_message(msg)


def send_single_email_log(
    db: Session,
    log: EmailLog,
    dry_run: bool | None = None,
    ignore_timezone_window: bool | None = None,
    enforce_account_spacing: bool = False,
    smtp_sender=None,
) -> DispatchOutcome:
    """Execute all pre-send guards and dispatch a single queued EmailLog."""
    policy.require(log.status == "QUEUED", "Operation no longer pending")
    policy.check_queue(db)
    lead = db.get(Lead, log.lead_id)
    if lead is None:
        log.status = EmailLogStatus.CANCELLED.value
        log.error_message = "Lead missing"
        db.commit()
        return DispatchOutcome(str(log.id), log.status, "lead_missing")

    # Stop immediately if lead already replied, surveyed, booked meeting, signed sample/PI, or disqualified
    if lead.status in (
        LeadStatus.REPLIED.value,
        LeadStatus.SURVEYED.value,
        LeadStatus.MEETING_BOOKED.value,
        LeadStatus.SAMPLE_CONFIRMED.value,
        LeadStatus.DEAL_WON.value,
        LeadStatus.DISQUALIFIED.value,
    ):
        log.status = EmailLogStatus.CANCELLED.value
        log.error_message = f"Auto-cancelled because lead status is {lead.status}"
        db.commit()
        return DispatchOutcome(
            str(log.id), log.status, f"lead_already_{lead.status.lower()}"
        )

    # V2.0 Hard ICP Gate: block LOW_FIT or icp_score < min_score unless icp_override=True
    icp_allowed, icp_reason = check_icp_gate(db, lead)
    if not icp_allowed:
        logger.warning("Skipping send for lead=%s: %s", lead.id, icp_reason)
        log.status = EmailLogStatus.CANCELLED.value
        log.error_message = f"Blocked by V2 ICP gate ({icp_reason})"
        db.commit()
        return DispatchOutcome(str(log.id), log.status, icp_reason)

    # V2.0 OOO Snooze deferral: keep QUEUED if prospect is currently snoozed
    now_utc = dt.datetime.now(dt.timezone.utc)
    if lead.snooze_until is not None and lead.snooze_until > now_utc:
        return DispatchOutcome(
            str(log.id),
            log.status,
            f"deferred:snoozed_until:{lead.snooze_until.isoformat()}",
        )

    # Sequence status check (pause respected)
    sequence = db.get(EmailSequence, log.sequence_id) if log.sequence_id else None
    if sequence is not None and sequence.status != SequenceStatus.ACTIVE.value:
        return DispatchOutcome(
            str(log.id), log.status, f"sequence_not_active:{sequence.status}"
        )

    policy.lock_row(db, log, "QUEUED")
    # Guard 0 (Strict Red Line): Verified & non-catch-all
    # V3.1 Upgrade: if a primary verified decision-maker contact exists and the queued log
    # currently targets a role mailbox (e.g. info@), seamlessly switch to the decision-maker!
    verification = db.get(EmailVerification, log.email_verification_id)
    if verification is None or verification.is_role_account:
        best_ev, best_contact = select_best_recipient_for_lead(db, lead)
        if (
            best_ev is not None
            and best_contact is not None
            and best_ev.id != log.email_verification_id
        ):
            log.email_verification_id = best_ev.id
            log.recipient_email = best_ev.email
            verification = best_ev
            first_name = (best_contact.first_name or "").strip() or (
                best_contact.full_name.strip().split()[0]
                if best_contact.full_name
                else "there"
            )
            title = (best_contact.job_title or "").strip()
            log.subject = log.subject.replace(
                "{{contact_first_name}}", first_name
            ).replace("{{contact_title}}", title)
            log.body_text = log.body_text.replace(
                "{{contact_first_name}}", first_name
            ).replace("{{contact_title}}", title)

    if (
        verification is None
        or verification.status != EmailVerificationStatus.VALID.value
        or verification.is_catch_all
        or verification.is_disposable
    ):
        log.status = EmailLogStatus.CANCELLED.value
        log.error_message = (
            "RED-LINE BLOCK: recipient email is not VALID or is catch-all/disposable"
        )
        db.commit()
        return DispatchOutcome(str(log.id), log.status, "redline_blocked")

    # Guard 1: Global suppression list
    suppressed, sup_reason = is_suppressed(db, log.recipient_email)
    if suppressed:
        log.status = EmailLogStatus.CANCELLED.value
        log.error_message = f"Blocked by suppression_list ({sup_reason})"
        db.commit()
        return DispatchOutcome(str(log.id), log.status, sup_reason or "suppressed")

    # Guard 2: Same-domain 7-day cap (<= 2 distinct leads per domain)
    allowed_domain, domain_count = check_domain_7day_cap(
        db, log.recipient_email, lead_id=lead.id
    )
    if not allowed_domain:
        log.status = EmailLogStatus.CANCELLED.value
        log.error_message = (
            f"Blocked by 7-day domain cap ({domain_count} leads already contacted)"
        )
        db.commit()
        return DispatchOutcome(
            str(log.id), log.status, f"domain_7d_cap_reached:{domain_count}"
        )

    # Guard 3: Timezone-aware local window (Mon-Fri 08:30-11:30)
    in_window, window_reason = is_within_sending_window(
        lead.timezone,
        ignore_window=ignore_timezone_window,
    )
    if not in_window:
        return DispatchOutcome(str(log.id), log.status, f"deferred:{window_reason}")

    # Pick rotated sending account
    min_spacing = (
        (
            sequence.min_delay_seconds
            if sequence
            else get_settings().mailer_min_delay_seconds
        )
        if enforce_account_spacing
        else 0
    )
    account = pick_next_sending_account(
        db,
        min_spacing_seconds=min_spacing,
        simulation=_is_dry_run(dry_run) or _is_dry_run(),
    )
    if account is None:
        return DispatchOutcome(str(log.id), log.status, "no_available_sending_account")

    policy.check_queue(db)
    # Dispatch!
    use_dry_run = _is_dry_run(dry_run) or _is_dry_run(None)
    message_id = generate_rfc5322_message_id(account.email)
    log.sending_account_id = account.id
    if use_dry_run:
        policy.require(policy.mode(db)[0] == "DEMO", "Simulation restricted to DEMO")
        log.status = "SIMULATED"
        log.simulated_at = dt.datetime.now(dt.timezone.utc)
        log.message_id = message_id
        db.commit()
        return DispatchOutcome(
            str(log.id), log.status, "simulation", account.email, message_id
        )
    approve = (
        lead,
        "mail",
        log.recipient_email,
        [log.subject, log.body_text],
        verification,
    )
    policy.allow_delivery(db, *approve)
    operation = policy.key("mail", log.id)
    log.status = "UNKNOWN"
    log.message_id = message_id
    policy.hold_capacity(db, account, min_spacing)
    policy.claim(db, operation, "mail")
    policy.allow_delivery(db, *approve)

    try:
        sender_fn = smtp_sender or _send_via_smtp_plaintext
        sender_fn(account, log, message_id)
        policy.finish(db, operation, "CONFIRMED")
        log.status = EmailLogStatus.SENT.value
        log.sent_at = dt.datetime.now(dt.timezone.utc)
        log.message_id = message_id
        log.error_message = None
        policy.delivered(db, account)

        if lead.status == LeadStatus.VERIFIED.value:
            lead.status = LeadStatus.CONTACTED.value

        db.commit()
        return DispatchOutcome(
            log_id=str(log.id),
            status=EmailLogStatus.SENT.value,
            detail="dry_run_sent" if use_dry_run else "smtp_sent",
            sending_account_email=account.email,
            message_id=message_id,
        )
    except Exception as exc:  # noqa: BLE001
        err_msg = type(exc).__name__
        log.status = "UNKNOWN"
        log.error_message = err_msg[:1000]
        db.refresh(account, with_for_update=True)
        tripped = record_account_send_error(account, err_msg)
        db.commit()
        return DispatchOutcome(
            log_id=str(log.id),
            status="UNKNOWN",
            detail="circuit_breaker_tripped" if tripped else f"send_error:{err_msg}",
            sending_account_email=account.email,
        )


def compute_random_delay_seconds(sequence: EmailSequence | None = None) -> int:
    settings = get_settings()
    low = sequence.min_delay_seconds if sequence else settings.mailer_min_delay_seconds
    high = sequence.max_delay_seconds if sequence else settings.mailer_max_delay_seconds
    return random.randint(min(low, high), max(low, high))


def run_dispatch_cycle(
    db: Session,
    max_batch: int = 10,
    dry_run: bool | None = None,
    ignore_timezone_window: bool | None = None,
    enforce_account_spacing: bool = False,
) -> list[DispatchOutcome]:
    """Process due QUEUED email_logs in scheduled_at order using inbox rotation."""
    now = dt.datetime.now(dt.timezone.utc)
    due_logs = (
        db.execute(
            select(EmailLog)
            .where(
                EmailLog.status == EmailLogStatus.QUEUED.value,
                EmailLog.scheduled_at <= now,
            )
            .order_by(asc(EmailLog.scheduled_at))
            .limit(max_batch)
        )
        .scalars()
        .all()
    )

    outcomes: list[DispatchOutcome] = []
    for log in due_logs:
        try:
            outcome = send_single_email_log(
                db=db,
                log=log,
                dry_run=dry_run,
                ignore_timezone_window=ignore_timezone_window,
                enforce_account_spacing=enforce_account_spacing,
            )
        except policy.PolicyDenied:
            db.rollback()
            continue
        outcomes.append(outcome)
    return outcomes


def send_approved_reply_draft(
    db: Session,
    reply: EmailReply,
    dry_run: bool | None = None,
    smtp_sender=None,
) -> dict[str, object]:
    """Send a human-approved AI reply draft strictly reusing original sending_account & threading headers."""
    policy.lock_row(db, reply, "PENDING", "draft_status")
    policy.check_queue(db)
    if reply.draft_status != DraftStatus.PENDING.value:
        raise ValueError(
            f"Reply draft is not PENDING (current status: {reply.draft_status})"
        )
    if not reply.draft_body or not reply.draft_body.strip():
        raise ValueError("Reply draft_body cannot be empty")

    account = (
        db.get(SendingAccount, reply.sending_account_id)
        if reply.sending_account_id
        else None
    )
    if account is None and reply.email_log_id:
        orig_log = db.get(EmailLog, reply.email_log_id)
        if orig_log and orig_log.sending_account_id:
            account = db.get(SendingAccount, orig_log.sending_account_id)
    if account is None:
        raise ValueError("Original sending_account not found for this reply thread")

    # Resolve valid verification for recipient (required by PostgreSQL red-line trigger on email_logs)
    verification = None
    if reply.email_log_id:
        orig_log = db.get(EmailLog, reply.email_log_id)
        if orig_log:
            verification = db.get(EmailVerification, orig_log.email_verification_id)
    if verification is None:
        verification = (
            db.execute(
                select(EmailVerification).where(
                    EmailVerification.lead_id == reply.lead_id,
                    EmailVerification.status == EmailVerificationStatus.VALID.value,
                    EmailVerification.is_catch_all.is_(False),
                )
            )
            .scalars()
            .first()
        )
    if verification is None:
        raise ValueError("No VALID non-catch-all EmailVerification found for recipient")

    use_dry_run = _is_dry_run(dry_run) or _is_dry_run(None)
    now = dt.datetime.now(dt.timezone.utc)
    new_message_id = generate_rfc5322_message_id(account.email)
    in_reply_to = reply.message_id
    references_parts = [p for p in [reply.in_reply_to, reply.message_id] if p]
    references_header = " ".join(references_parts)

    log = EmailLog(
        lead_id=reply.lead_id,
        email_verification_id=verification.id,
        sequence_id=None,
        sending_account_id=account.id,
        step_number=99,  # Human-approved reply
        recipient_email=verification.email,
        subject=(reply.draft_subject or f"Re: {reply.subject}").strip(),
        body_text=reply.draft_body.strip(),
        scheduled_at=now,
        status=EmailLogStatus.SENDING.value,
        in_reply_to_message_id=in_reply_to,
    )
    db.add(log)
    db.flush()

    if use_dry_run:
        policy.require(policy.mode(db)[0] == "DEMO", "Simulation restricted to DEMO")
        log.status = reply.draft_status = "SIMULATED"
        log.simulated_at = now
    else:
        lead = db.get(Lead, reply.lead_id)
        approval = (
            lead,
            "mail",
            log.recipient_email,
            [log.subject, log.body_text],
            verification,
        )
        policy.allow_delivery(db, *approval)
        operation = policy.key("reply", reply.id)
        log.status = reply.draft_status = "UNKNOWN"
        log.message_id = new_message_id
        policy.hold_capacity(db, account)
        policy.claim(db, operation, "reply")
        policy.allow_delivery(db, *approval)
        sender_fn = smtp_sender or _send_via_smtp_plaintext
        sender_fn(account, log, new_message_id, references_header)
        policy.finish(db, operation, "CONFIRMED")
        log.status = "SENT"
        log.sent_at = now
        policy.delivered(db, account)
        reply.draft_status = DraftStatus.APPROVED_SENT.value
    log.message_id = new_message_id
    reply.reviewed_at = now
    db.commit()
    db.refresh(log)
    db.refresh(reply)

    return {
        "reply_id": str(reply.id),
        "draft_status": reply.draft_status,
        "email_log_id": str(log.id),
        "sending_account_email": account.email,
        "message_id": new_message_id,
        "in_reply_to": in_reply_to,
        "references": references_header,
        "dry_run": use_dry_run,
    }
