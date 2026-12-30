"""V3.2 E-Sign Webhook State Machine:
- Idempotency via esign_webhook_events
- One-way funnel progression (SAMPLE_AGREEMENT -> SAMPLE_CONFIRMED, FORMAL_PI -> DEAL_WON)
- Strict no-downgrade rule (DEAL_WON never regresses to SAMPLE_CONFIRMED)
- Auto-cancel pending Email & WA follow-ups on COMPLETED
- Declined never restarts cold email sequences
- Non-blocking outbound deal_won_webhook_url notification
"""

from __future__ import annotations

import datetime as dt
import logging
import threading
import uuid
from decimal import Decimal
from typing import Any

import httpx
from sqlalchemy import inspect, select, update
from sqlalchemy.orm import Session

from b2b_core.enums import (
    ESignDocType,
    ESignDocumentStatus,
    EmailLogStatus,
    IntentLevel,
    LeadStatus,
    WAMessageStatus,
)
from b2b_core.icp_defaults import get_or_create_active_icp_config
from b2b_core.models import ESignDocument, ESignWebhookEvent, EmailLog, Lead
from api.esign.provider import BaseESignProvider, get_esign_provider

logger = logging.getLogger(__name__)


def cancel_pending_outreach_for_lead(db: Session, lead_id: uuid.UUID, reason: str) -> dict[str, int]:
    """Immediately stop all unsent Email and (conditionally) WhatsApp follow-ups for a lead."""
    email_res = db.execute(
        update(EmailLog)
        .where(
            EmailLog.lead_id == lead_id,
            EmailLog.status == EmailLogStatus.QUEUED.value,
        )
        .values(status=EmailLogStatus.CANCELLED.value, error_message=reason)
    )
    cancelled_emails = int(email_res.rowcount or 0)

    cancelled_wa = 0
    try:
        bind = db.get_bind()
        if bind is not None and inspect(bind).has_table("wa_messages"):
            from b2b_core.models import WAMessage

            wa_res = db.execute(
                update(WAMessage)
                .where(
                    WAMessage.lead_id == lead_id,
                    WAMessage.status == WAMessageStatus.PENDING.value,
                )
                .values(status=WAMessageStatus.CANCELLED.value, error_message=reason)
            )
            cancelled_wa = int(wa_res.rowcount or 0)
    except Exception as exc:
        logger.warning("Optional wa_messages cancel skipped: %s", exc)

    return {"cancelled_emails": cancelled_emails, "cancelled_wa": cancelled_wa}


def _fire_deal_won_webhook_async(webhook_url: str, payload: dict[str, Any]) -> None:
    def _worker() -> None:
        try:
            with httpx.Client(timeout=4.0) as client:
                client.post(webhook_url, json=payload)
        except Exception as exc:
            logger.warning("Non-blocking deal_won_webhook_url delivery failed (%s): %s", webhook_url, exc)

    threading.Thread(target=_worker, daemon=True).start()


def process_esign_webhook(
    db: Session,
    payload: dict[str, Any],
    *,
    provider: BaseESignProvider | None = None,
) -> dict[str, Any]:
    """Idempotent state machine for DocuSeal / Mock e-sign webhooks."""
    active_provider = provider or get_esign_provider()
    event = active_provider.parse_webhook(payload)

    # 1. Idempotency check via esign_webhook_events
    existing_evt = db.execute(
        select(ESignWebhookEvent).where(ESignWebhookEvent.event_key == event.event_key)
    ).scalar_one_or_none()
    if existing_evt is not None:
        return {
            "status": "duplicate_ignored",
            "event_key": event.event_key,
            "event_type": event.event_type,
            "external_submission_id": event.external_submission_id,
        }

    # Record event before mutating state
    evt_row = ESignWebhookEvent(
        provider=event.provider,
        event_key=event.event_key,
        event_type=event.event_type,
        external_submission_id=event.external_submission_id,
        payload_json=payload,
    )
    db.add(evt_row)
    db.flush()

    doc = db.execute(
        select(ESignDocument).where(
            ESignDocument.external_submission_id == event.external_submission_id
        )
    ).scalar_one_or_none()
    if doc is None:
        db.commit()
        return {
            "status": "ignored_unknown_submission",
            "event_key": event.event_key,
            "external_submission_id": event.external_submission_id,
        }

    now = dt.datetime.now(dt.timezone.utc)
    doc.raw_webhook_payload = payload
    lead = db.get(Lead, doc.lead_id)
    cancelled_outreach = {"cancelled_emails": 0, "cancelled_wa": 0}
    deal_webhook_dispatched = False

    if event.event_type == "form.viewed":
        if doc.status == ESignDocumentStatus.SENT.value:
            doc.status = ESignDocumentStatus.VIEWED.value
            doc.viewed_at = now

    elif event.event_type == "form.completed":
        already_completed = doc.status == ESignDocumentStatus.COMPLETED.value
        doc.status = ESignDocumentStatus.COMPLETED.value
        doc.completed_at = doc.completed_at or now
        if event.signed_pdf_url:
            doc.signed_pdf_url = event.signed_pdf_url
        if event.audit_log_url:
            doc.audit_log_url = event.audit_log_url

        if lead is not None and not already_completed:
            lead.intent_level = IntentLevel.HIGH_INTENT.value
            prev_val = Decimal(str(lead.deal_value_usd or Decimal("0.00")))
            doc_val = Decimal(str(doc.total_amount or Decimal("0.00")))
            lead.deal_value_usd = (prev_val + doc_val).quantize(Decimal("0.01"))
            lead.deal_currency = doc.currency or "USD"

            if doc.doc_type == ESignDocType.FORMAL_PI.value:
                lead.status = LeadStatus.DEAL_WON.value
                lead.won_at = lead.won_at or now
            else:
                # RED LINE: Never downgrade an existing DEAL_WON lead back to SAMPLE_CONFIRMED!
                if lead.status != LeadStatus.DEAL_WON.value:
                    lead.status = LeadStatus.SAMPLE_CONFIRMED.value

            cancelled_outreach = cancel_pending_outreach_for_lead(
                db,
                lead.id,
                reason=f"Auto-cancelled: {doc.doc_type} {doc.document_number} signed (COMPLETED)",
            )

            icp_cfg = get_or_create_active_icp_config(db)
            if icp_cfg.deal_won_webhook_url and icp_cfg.deal_won_webhook_url.strip():
                _fire_deal_won_webhook_async(
                    icp_cfg.deal_won_webhook_url.strip(),
                    {
                        "event": "DEAL_SIGNED",
                        "lead_id": str(lead.id),
                        "lead_status": lead.status,
                        "buyer_company": doc.buyer_company,
                        "document_number": doc.document_number,
                        "doc_type": doc.doc_type,
                        "currency": doc.currency,
                        "total_amount": f"{doc.total_amount:.2f}",
                        "line_items": doc.line_items_json,
                        "signed_pdf_url": doc.signed_pdf_url,
                        "completed_at": doc.completed_at.isoformat() if doc.completed_at else now.isoformat(),
                    },
                )
                deal_webhook_dispatched = True

    elif event.event_type == "form.declined":
        # RED LINE: Record decline reason for human attention; NEVER restart cold outreach!
        if doc.status != ESignDocumentStatus.COMPLETED.value:
            doc.status = ESignDocumentStatus.DECLINED.value
            doc.declined_at = now
            doc.decline_reason = event.decline_reason or "Declined by buyer"

    elif event.event_type == "submission.expired":
        if doc.status in (ESignDocumentStatus.SENT.value, ESignDocumentStatus.VIEWED.value):
            doc.status = ESignDocumentStatus.EXPIRED.value

    db.commit()
    db.refresh(doc)
    if lead is not None:
        db.refresh(lead)

    return {
        "status": "processed",
        "event_key": event.event_key,
        "event_type": event.event_type,
        "document_id": str(doc.id),
        "document_number": doc.document_number,
        "document_status": doc.status,
        "lead_id": str(doc.lead_id),
        "lead_status": lead.status if lead else None,
        "lead_deal_value_usd": float(lead.deal_value_usd) if (lead and lead.deal_value_usd is not None) else None,
        "cancelled_outreach": cancelled_outreach,
        "deal_webhook_dispatched": deal_webhook_dispatched,
    }
