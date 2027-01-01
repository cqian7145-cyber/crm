"""V2.0 AI-triaged email replies, human-in-the-loop draft review/send, and dev reply simulator."""

from __future__ import annotations

import datetime as dt
import os
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import desc, select
from sqlalchemy.orm import Session, selectinload

from b2b_core.config import get_settings
from b2b_core.database import get_db
from b2b_core.enums import DraftStatus, EmailLogStatus, ReplyCategory
from b2b_core.icp_defaults import get_or_create_active_icp_config
from b2b_core.models import AIEnrichment, EmailLog, EmailReply, Lead, SendingAccount
from mailer.dispatcher import send_approved_reply_draft
from mailer.imap_listener import IncomingEmailEvent, process_incoming_message
from mailer.reply_ai import classify_and_draft_reply
from api.schemas import ReplyDraftUpdateIn, SimulateReplyIn

router = APIRouter(prefix="/api", tags=["replies"])


def _dev_endpoints_enabled() -> bool:
    settings = get_settings()
    env_dev = os.getenv("ENABLE_DEV_ENDPOINTS")
    env_dry = os.getenv("MAILER_DRY_RUN")
    dev_flag = env_dev.lower() in ("true", "1", "yes") if env_dev is not None else settings.enable_dev_endpoints
    dry_flag = env_dry.lower() in ("true", "1", "yes") if env_dry is not None else settings.mailer_dry_run
    return dev_flag or dry_flag


@router.get("/replies")
def list_replies(
    ai_category: str | None = Query(default=None),
    draft_status: str | None = Query(default=None),
    lead_id: uuid.UUID | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
):
    stmt = (
        select(EmailReply)
        .options(
            selectinload(EmailReply.lead).selectinload(Lead.ai_enrichment),
            selectinload(EmailReply.sending_account),
        )
        .order_by(desc(EmailReply.received_at))
        .limit(limit)
    )
    if ai_category:
        stmt = stmt.where(EmailReply.ai_category == ai_category)
    if draft_status:
        stmt = stmt.where(EmailReply.draft_status == draft_status)
    if lead_id:
        stmt = stmt.where(EmailReply.lead_id == lead_id)

    replies = db.execute(stmt).scalars().all()
    settings = get_settings()
    dry_run = (os.getenv("MAILER_DRY_RUN") or str(settings.mailer_dry_run)).lower() in ("true", "1", "yes")

    return [
        {
            "id": str(r.id),
            "lead_id": str(r.lead_id),
            "email_log_id": str(r.email_log_id) if r.email_log_id else None,
            "sending_account_id": str(r.sending_account_id) if r.sending_account_id else None,
            "sending_account_email": r.sending_account.email if r.sending_account else None,
            "message_id": r.message_id,
            "in_reply_to": r.in_reply_to,
            "sender_email": r.sender_email,
            "subject": r.subject,
            "body_text": r.body_text,
            "received_at": r.received_at.isoformat(),
            "ai_category": r.ai_category,
            "ai_confidence": r.ai_confidence,
            "ai_summary": r.ai_summary,
            "ooo_return_date": r.ooo_return_date.isoformat() if r.ooo_return_date else None,
            "draft_subject": r.draft_subject,
            "draft_body": r.draft_body,
            "draft_status": r.draft_status,
            "reviewed_at": r.reviewed_at.isoformat() if r.reviewed_at else None,
            "rag_citations": list(r.rag_citations or []),
            "pricing_warning": r.pricing_warning,
            "mailer_dry_run": dry_run,
            "lead_summary": {
                "company_name": r.lead.company_name,
                "status": r.lead.status,
                "intent_level": r.lead.intent_level,
                "icp_score": r.lead.icp_score,
                "country": r.lead.country,
                "city": r.lead.city,
                "timezone": r.lead.timezone,
                "website_url": r.lead.website_url,
                "snooze_until": r.lead.snooze_until.isoformat() if r.lead.snooze_until else None,
                "ooo_reschedule_count": r.lead.ooo_reschedule_count,
                "company_type": r.lead.ai_enrichment.company_type if r.lead.ai_enrichment else None,
            }
            if r.lead
            else None,
        }
        for r in replies
    ]


@router.patch("/replies/{reply_id}/draft")
def update_reply_draft(
    reply_id: uuid.UUID,
    payload: ReplyDraftUpdateIn,
    db: Session = Depends(get_db),
):
    reply = db.get(EmailReply, reply_id)
    if reply is None:
        raise HTTPException(status_code=404, detail="Email reply not found")
    if reply.draft_status in {"APPROVED_SENT","SIMULATED","UNKNOWN"}:
        raise HTTPException(status_code=400, detail="Cannot edit a draft that has already been sent")

    if payload.discard:
        reply.draft_status = DraftStatus.DISCARDED.value
        reply.reviewed_at = dt.datetime.now(dt.timezone.utc)
    else:
        if payload.draft_subject is not None:
            reply.draft_subject = payload.draft_subject.strip()
        if payload.draft_body is not None:
            reply.draft_body = payload.draft_body.strip()
        if reply.draft_status == DraftStatus.DISCARDED.value and payload.draft_body:
            reply.draft_status = DraftStatus.PENDING.value

    db.commit()
    db.refresh(reply)
    return {
        "id": str(reply.id),
        "draft_subject": reply.draft_subject,
        "draft_body": reply.draft_body,
        "draft_status": reply.draft_status,
        "reviewed_at": reply.reviewed_at.isoformat() if reply.reviewed_at else None,
    }


@router.post("/replies/{reply_id}/regenerate-draft")
def regenerate_reply_draft(reply_id: uuid.UUID, db: Session = Depends(get_db)):
    """Regenerate an INTERESTED/OBJECTION reply draft using the latest Knowledge Base & Tiered Pricing."""
    reply = db.get(EmailReply, reply_id)
    if reply is None:
        raise HTTPException(status_code=404, detail="Email reply not found")
    if reply.draft_status in {"APPROVED_SENT","SIMULATED","UNKNOWN"}:
        raise HTTPException(status_code=400, detail="Cannot regenerate a draft that has already been sent")
    if reply.ai_category not in (ReplyCategory.INTERESTED.value, ReplyCategory.OBJECTION.value):
        raise HTTPException(
            status_code=400,
            detail=f"Draft regeneration only applies to INTERESTED/OBJECTION replies (got {reply.ai_category})",
        )

    lead = db.get(Lead, reply.lead_id)
    if lead is None:
        raise HTTPException(status_code=404, detail="Associated lead not found")

    icp_config = get_or_create_active_icp_config(db)
    enrichment = db.execute(select(AIEnrichment).where(AIEnrichment.lead_id == lead.id)).scalar_one_or_none()

    triage = classify_and_draft_reply(
        lead=lead,
        enrichment=enrichment,
        subject=reply.subject,
        cleaned_body=reply.body_text,
        icp_config=icp_config,
        db=db,
    )

    reply.draft_subject = triage.draft_subject or reply.draft_subject
    reply.draft_body = triage.draft_body
    reply.draft_status = DraftStatus.PENDING.value if triage.draft_body else DraftStatus.NOT_NEEDED.value
    reply.rag_citations = triage.rag_citations
    reply.pricing_warning = triage.pricing_warning
    reply.ai_summary = triage.ai_summary

    db.commit()
    db.refresh(reply)
    return {
        "id": str(reply.id),
        "ai_category": reply.ai_category,
        "ai_summary": reply.ai_summary,
        "draft_subject": reply.draft_subject,
        "draft_body": reply.draft_body,
        "draft_status": reply.draft_status,
        "rag_citations": list(reply.rag_citations or []),
        "pricing_warning": reply.pricing_warning,
    }


@router.post("/replies/{reply_id}/approve-send")
def approve_and_send_reply_draft(
    reply_id: uuid.UUID,
    dry_run: bool | None = Query(default=None),
    db: Session = Depends(get_db),
):
    reply = db.get(EmailReply, reply_id)
    if reply is None:
        raise HTTPException(status_code=404, detail="Email reply not found")
    try:
        return send_approved_reply_draft(db=db, reply=reply, dry_run=dry_run)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/dev/simulate-reply")
def simulate_incoming_reply(payload: SimulateReplyIn, db: Session = Depends(get_db)):
    """Dev/Dry-run helper to inject a realistic prospect reply directly into Module B's AI state machine."""
    if not _dev_endpoints_enabled():
        raise HTTPException(
            status_code=403,
            detail="Dev simulate-reply endpoint disabled (set ENABLE_DEV_ENDPOINTS=true or MAILER_DRY_RUN=true)",
        )

    lead = db.get(Lead, payload.lead_id)
    if lead is None:
        raise HTTPException(status_code=404, detail="Lead not found")

    sent_log = (
        db.execute(
            select(EmailLog)
            .where(
                EmailLog.lead_id == lead.id,
                EmailLog.status.in_([EmailLogStatus.SENT.value, EmailLogStatus.REPLIED.value]),
            )
            .order_by(desc(EmailLog.sent_at))
        )
        .scalars()
        .first()
    )
    if sent_log is None:
        raise HTTPException(
            status_code=400,
            detail="Lead has no SENT outbound email_log to reply to (dispatch at least one email first)",
        )

    account = db.get(SendingAccount, sent_log.sending_account_id) if sent_log.sending_account_id else None
    if account is None:
        account = db.execute(select(SendingAccount)).scalars().first()
    if account is None:
        raise HTTPException(status_code=400, detail="No sending_account exists for reply simulation")

    event = IncomingEmailEvent(
        from_address=payload.sender_email or sent_log.recipient_email,
        subject=payload.subject or f"Re: {sent_log.subject}",
        body_text=payload.body_text,
        in_reply_to=sent_log.message_id or "",
        references=sent_log.message_id or "",
        message_id=payload.message_id or f"<sim-{uuid.uuid4().hex[:12]}@prospect.example.com>",
    )
    return process_incoming_message(db=db, account=account, event=event)
