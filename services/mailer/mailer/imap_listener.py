"""IMAP reply & bounce listener upgraded for V2.0 AI 4-category triage and OOO rescheduling."""

from __future__ import annotations

import datetime as dt
import email
import hashlib
import imaplib
import ssl
import logging
import re
from dataclasses import dataclass
from email.utils import parseaddr

from sqlalchemy import asc, func, select, update
from sqlalchemy.orm import Session

from b2b_core.enums import (
    DraftStatus,
    EmailLogStatus,
    IntentLevel,
    LeadStatus,
    ReplyCategory,
    SuppressionReason,
    WAMessageStatus,
    WAStatus,
)
from b2b_core.icp_defaults import get_or_create_active_icp_config
from b2b_core.models import (
    AIEnrichment,
    EmailLog,
    EmailReply,
    Lead,
    SendingAccount,
    SuppressionEntry,
    WAMessage,
)
from mailer.guards import (
    MAX_OOO_RESCHEDULES,
    add_to_suppression_list,
    align_to_next_sending_window,
    extract_domain,
    record_account_bounce,
)
from mailer.reply_ai import classify_and_draft_reply, clean_reply_body

logger = logging.getLogger(__name__)

BOUNCE_SENDER_KEYWORDS = ("mailer-daemon", "postmaster@", "mail delivery subsystem", "mail-daemon")
BOUNCE_SUBJECT_KEYWORDS = (
    "delivery status notification",
    "undeliverable",
    "returned mail",
    "failure notice",
    "mail delivery failed",
)
EMAIL_IN_BODY_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,16}")


@dataclass
class IncomingEmailEvent:
    from_address: str
    subject: str
    body_text: str
    in_reply_to: str = ""
    references: str = ""
    message_id: str = ""


def cancel_pending_followups_for_lead(db: Session, lead_id, reason: str) -> int:
    """Cross-channel stop: cancel all QUEUED email_logs AND PENDING wa_messages for a lead immediately."""
    now = dt.datetime.now(dt.timezone.utc)
    res = db.execute(
        update(EmailLog)
        .where(
            EmailLog.lead_id == lead_id,
            EmailLog.status == EmailLogStatus.QUEUED.value,
        )
        .values(
            status=EmailLogStatus.CANCELLED.value,
            error_message=reason,
            updated_at=now,
        )
    )
    db.execute(
        update(WAMessage)
        .where(
            WAMessage.lead_id == lead_id,
            WAMessage.status == WAMessageStatus.PENDING.value,
        )
        .values(
            status=WAMessageStatus.CANCELLED.value,
            error_message=reason,
            updated_at=now,
        )
    )
    return int(res.rowcount or 0)


def _is_bounce_message(event: IncomingEmailEvent) -> bool:
    from_lower = event.from_address.lower()
    subj_lower = event.subject.lower()
    return any(k in from_lower for k in BOUNCE_SENDER_KEYWORDS) or any(
        k in subj_lower for k in BOUNCE_SUBJECT_KEYWORDS
    )


def _find_matching_sent_log(db: Session, event: IncomingEmailEvent) -> EmailLog | None:
    # 1. Exact RFC 5322 Message-ID correlation via In-Reply-To / References
    candidate_ids: list[str] = []
    for header in (event.in_reply_to, event.references):
        if header:
            candidate_ids.extend(re.findall(r"<[^>]+>", header))
    for mid in candidate_ids:
        matched = db.execute(select(EmailLog).where(EmailLog.message_id == mid)).scalar_one_or_none()
        if matched is not None:
            return matched

    # 2. Fallback: sender address matches a SENT/REPLIED log's recipient_email
    _, addr = parseaddr(event.from_address)
    sender = addr.strip().lower()
    if sender:
        matched = (
            db.execute(
                select(EmailLog)
                .where(
                    func.lower(EmailLog.recipient_email) == sender,
                    EmailLog.status.in_([EmailLogStatus.SENT.value, EmailLogStatus.REPLIED.value]),
                )
                .order_by(EmailLog.sent_at.desc())
            )
            .scalars()
            .first()
        )
        if matched is not None:
            return matched

    # 3. For bounces, inspect body for the original recipient email
    if _is_bounce_message(event):
        for candidate_email in EMAIL_IN_BODY_RE.findall(event.body_text):
            low = candidate_email.lower()
            matched = (
                db.execute(
                    select(EmailLog)
                    .where(
                        func.lower(EmailLog.recipient_email) == low,
                        EmailLog.status == EmailLogStatus.SENT.value,
                    )
                    .order_by(EmailLog.sent_at.desc())
                )
                .scalars()
                .first()
            )
            if matched is not None:
                return matched
    return None


def _resolve_incoming_message_id(event: IncomingEmailEvent) -> str:
    raw = (event.message_id or "").strip()
    if raw:
        return raw[:250]
    digest = hashlib.sha256(
        f"{event.from_address}|{event.subject}|{event.in_reply_to}|{event.body_text}".encode("utf-8")
    ).hexdigest()[:24]
    return f"<inbound-{digest}@reply.local>"


def _reschedule_queued_followups_for_ooo(
    db: Session,
    lead: Lead,
    return_date: dt.date | None,
    now_utc: dt.datetime,
) -> tuple[bool, dt.datetime | None, int]:
    """Reschedule QUEUED follow-ups to max(return_date + 1d, now + 3d) aligned to recipient's local weekday 08:30-11:30."""
    if lead.ooo_reschedule_count >= MAX_OOO_RESCHEDULES:
        return False, lead.snooze_until, 0

    min_3d_utc = now_utc + dt.timedelta(days=3)
    if return_date is not None:
        return_plus_1_utc = dt.datetime.combine(
            return_date + dt.timedelta(days=1),
            dt.time(8, 30),
            tzinfo=dt.timezone.utc,
        )
        earliest_utc = max(return_plus_1_utc, min_3d_utc)
    else:
        earliest_utc = min_3d_utc

    aligned_utc = align_to_next_sending_window(lead.timezone, earliest_utc)

    lead.snooze_until = aligned_utc
    lead.ooo_reschedule_count += 1

    queued_logs = db.execute(
        select(EmailLog)
        .where(
            EmailLog.lead_id == lead.id,
            EmailLog.status == EmailLogStatus.QUEUED.value,
        )
        .order_by(asc(EmailLog.step_number), asc(EmailLog.scheduled_at))
    ).scalars().all()

    for idx, qlog in enumerate(queued_logs):
        if idx == 0:
            qlog.scheduled_at = aligned_utc
        else:
            qlog.scheduled_at = align_to_next_sending_window(
                lead.timezone,
                aligned_utc + dt.timedelta(days=3 * idx),
            )

    return True, aligned_utc, len(queued_logs)


def process_incoming_message(
    db: Session,
    account: SendingAccount,
    event: IncomingEmailEvent,
    mock_llm: bool | None = None,
) -> dict[str, object]:
    """Process a single IMAP message: handle hard bounce OR V2.0 AI 4-category reply state machine."""
    matched_log = _find_matching_sent_log(db, event)
    if matched_log is None:
        return {"action": "ignored", "reason": "no_matching_outbound_log"}

    lead = db.get(Lead, matched_log.lead_id)
    if lead is None:
        return {"action": "ignored", "reason": "lead_not_found"}

    # 1. Hard Bounce (Mailer-Daemon / DSN) — unchanged V1 protection
    if _is_bounce_message(event):
        tripped = record_account_bounce(
            db=db,
            account=account,
            recipient_email=matched_log.recipient_email,
            detail=f"Bounce subject: {event.subject[:200]}",
        )
        matched_log.status = EmailLogStatus.FAILED.value
        matched_log.error_message = f"Hard bounce detected: {event.subject[:200]}"
        cancelled = cancel_pending_followups_for_lead(
            db,
            matched_log.lead_id,
            reason="Auto-cancelled after hard bounce",
        )
        db.commit()
        return {
            "action": "hard_bounce",
            "lead_id": str(matched_log.lead_id),
            "recipient_email": matched_log.recipient_email,
            "cancelled_followups": cancelled,
            "circuit_breaker_tripped": tripped,
        }

    # 2. Deduplicate inbound reply by message_id
    incoming_mid = _resolve_incoming_message_id(event)
    existing_reply = db.execute(
        select(EmailReply).where(EmailReply.message_id == incoming_mid)
    ).scalar_one_or_none()
    if existing_reply is not None:
        return {
            "action": "duplicate_ignored",
            "reply_id": str(existing_reply.id),
            "ai_category": existing_reply.ai_category,
        }

    # 3. Clean reply body & run V2.0 AI 4-category triage + draft generation
    _, parsed_sender = parseaddr(event.from_address)
    sender_email = (parsed_sender or matched_log.recipient_email).strip().lower()
    cleaned_body = clean_reply_body(event.body_text)
    icp_config = get_or_create_active_icp_config(db)
    enrichment = db.execute(
        select(AIEnrichment).where(AIEnrichment.lead_id == lead.id)
    ).scalar_one_or_none()

    triage = classify_and_draft_reply(
        lead=lead,
        enrichment=enrichment,
        subject=event.subject,
        cleaned_body=cleaned_body,
        icp_config=icp_config,
        mock_llm=mock_llm,
        db=db,
    )

    now = dt.datetime.now(dt.timezone.utc)
    cancelled = 0
    rescheduled_count = 0
    snooze_until_iso: str | None = None
    needs_manual_review = False
    ai_summary = triage.ai_summary

    if triage.ai_category == ReplyCategory.UNSUBSCRIBE.value:
        add_to_suppression_list(
            db=db,
            reason=SuppressionReason.UNSUBSCRIBED.value,
            email=sender_email,
            notes=f"Auto-suppressed via AI UNSUBSCRIBE classification ({incoming_mid})",
        )
        dom = extract_domain(sender_email)
        if dom:
            add_to_suppression_list(
                db=db,
                reason=SuppressionReason.UNSUBSCRIBED.value,
                domain=dom,
                notes=f"Auto-suppressed domain via Email UNSUBSCRIBE ({incoming_mid})",
            )
        if lead.phone_e164:
            existing_ph = db.execute(
                select(SuppressionEntry).where(SuppressionEntry.phone_e164 == lead.phone_e164)
            ).scalar_one_or_none()
            if existing_ph is None:
                db.add(
                    SuppressionEntry(
                        phone_e164=lead.phone_e164,
                        reason=SuppressionReason.UNSUBSCRIBED.value,
                        notes=f"Cross-channel phone suppression via Email UNSUBSCRIBE ({incoming_mid})",
                    )
                )
        lead.wa_status = WAStatus.OPTED_OUT.value
        lead.status = LeadStatus.DISQUALIFIED.value
        cancelled = cancel_pending_followups_for_lead(
            db,
            lead.id,
            reason="Auto-cancelled: prospect requested UNSUBSCRIBE",
        )
        action = "unsubscribed"

    elif triage.ai_category == ReplyCategory.OOO.value:
        # Strict V2 rule: OOO must NOT mark lead REPLIED and must NOT cancel sequence!
        rescheduled, aligned_dt, rescheduled_count = _reschedule_queued_followups_for_ooo(
            db=db,
            lead=lead,
            return_date=triage.ooo_return_date,
            now_utc=now,
        )
        if rescheduled and aligned_dt is not None:
            snooze_until_iso = aligned_dt.isoformat()
            ai_summary = (
                f"{triage.ai_summary} Auto-rescheduled to {aligned_dt.date().isoformat()} "
                f"(attempt {lead.ooo_reschedule_count}/{MAX_OOO_RESCHEDULES})."
            )
            action = "ooo_rescheduled"
        else:
            needs_manual_review = True
            ai_summary = (
                f"{triage.ai_summary} Reached max OOO reschedules ({MAX_OOO_RESCHEDULES}/{MAX_OOO_RESCHEDULES}); "
                "stopped auto-rescheduling — requires manual review."
            )
            action = "ooo_max_limit_manual_review"

    elif triage.ai_category == ReplyCategory.INTERESTED.value:
        matched_log.status = EmailLogStatus.REPLIED.value
        matched_log.replied_at = now
        matched_log.reply_snippet = cleaned_body[:500]
        if lead.status != LeadStatus.SURVEYED.value:
            lead.status = LeadStatus.REPLIED.value
        lead.intent_level = IntentLevel.HIGH_INTENT.value
        cancelled = cancel_pending_followups_for_lead(
            db,
            lead.id,
            reason="Auto-cancelled: prospect replied (INTERESTED)",
        )
        action = "replied"

    else:  # OBJECTION
        matched_log.status = EmailLogStatus.REPLIED.value
        matched_log.replied_at = now
        matched_log.reply_snippet = cleaned_body[:500]
        if lead.status != LeadStatus.SURVEYED.value:
            lead.status = LeadStatus.REPLIED.value
        cancelled = cancel_pending_followups_for_lead(
            db,
            lead.id,
            reason="Auto-cancelled: prospect replied (OBJECTION)",
        )
        action = "replied"

    reply_row = EmailReply(
        lead_id=lead.id,
        email_log_id=matched_log.id,
        sending_account_id=account.id,
        message_id=incoming_mid,
        in_reply_to=event.in_reply_to or matched_log.message_id,
        sender_email=sender_email,
        subject=event.subject[:255],
        body_text=cleaned_body,
        received_at=now,
        ai_category=triage.ai_category,
        ai_confidence=triage.ai_confidence,
        ai_summary=ai_summary,
        ooo_return_date=triage.ooo_return_date,
        draft_subject=triage.draft_subject,
        draft_body=triage.draft_body,
        draft_status=triage.draft_status,
        rag_citations=triage.rag_citations,
        pricing_warning=triage.pricing_warning,
    )
    db.add(reply_row)
    db.commit()
    db.refresh(reply_row)

    return {
        "action": action,
        "reply_id": str(reply_row.id),
        "lead_id": str(lead.id),
        "lead_status": lead.status,
        "intent_level": lead.intent_level,
        "email_log_id": str(matched_log.id),
        "ai_category": reply_row.ai_category,
        "ai_confidence": reply_row.ai_confidence,
        "ai_summary": reply_row.ai_summary,
        "draft_status": reply_row.draft_status,
        "draft_body": reply_row.draft_body,
        "rag_citations": reply_row.rag_citations,
        "pricing_warning": reply_row.pricing_warning,
        "ooo_return_date": reply_row.ooo_return_date.isoformat() if reply_row.ooo_return_date else None,
        "ooo_reschedule_count": lead.ooo_reschedule_count,
        "snooze_until": snooze_until_iso,
        "rescheduled_followups": rescheduled_count,
        "needs_manual_review": needs_manual_review,
        "cancelled_followups": cancelled,
    }


def _extract_plain_body(msg: email.message.Message) -> str:
    if msg.is_multipart():
        for part in msg.walk():
            if part.get_content_type() == "text/plain" and "attachment" not in str(
                part.get("Content-Disposition") or ""
            ):
                payload = part.get_payload(decode=True)
                if payload:
                    return payload.decode(part.get_content_charset() or "utf-8", errors="replace")
        return ""
    payload = msg.get_payload(decode=True)
    if not payload:
        return ""
    return payload.decode(msg.get_content_charset() or "utf-8", errors="replace")


def poll_account_imap(db: Session, account: SendingAccount) -> list[dict[str, object]]:
    """Connect to an account's IMAP inbox, scan UNSEEN messages, and process replies/bounces."""
    events_handled: list[dict[str, object]] = []
    client = (
        imaplib.IMAP4_SSL(account.imap_host, account.imap_port,ssl_context=ssl.create_default_context(),timeout=20)
        if account.imap_use_ssl
        else imaplib.IMAP4(account.imap_host, account.imap_port)
    )
    try:
        client.login(account.imap_username, account.imap_password)
        client.select("INBOX")
        status, data = client.search(None, "UNSEEN")
        if status == "OK" and data and data[0]:
            for num in data[0].split():
                fetch_status, msg_data = client.fetch(num, "(RFC822)")
                if fetch_status != "OK" or not msg_data or not isinstance(msg_data[0], tuple):
                    continue
                parsed = email.message_from_bytes(msg_data[0][1])
                ev = IncomingEmailEvent(
                    from_address=str(parsed.get("From") or ""),
                    subject=str(parsed.get("Subject") or ""),
                    body_text=_extract_plain_body(parsed),
                    in_reply_to=str(parsed.get("In-Reply-To") or ""),
                    references=str(parsed.get("References") or ""),
                    message_id=str(parsed.get("Message-ID") or ""),
                )
                result = process_incoming_message(db, account, ev)
                events_handled.append(result)
        account.last_imap_sync_at = dt.datetime.now(dt.timezone.utc)
        db.commit()
    finally:
        try:
            client.logout()
        except Exception:  # noqa: BLE001
            pass
    return events_handled
