"""High-intent survey & email replies inbox endpoint."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, selectinload

from b2b_core.database import get_db
from b2b_core.enums import EmailLogStatus, IntentLevel, LeadStatus
from b2b_core.models import Lead

router = APIRouter(prefix="/api/inbox", tags=["inbox"])


@router.get("")
def get_high_intent_inbox(db: Session = Depends(get_db)):
    leads = (
        db.execute(
            select(Lead)
            .options(
                selectinload(Lead.survey_responses),
                selectinload(Lead.email_logs),
                selectinload(Lead.ai_enrichment),
            )
            .where(
                or_(
                    Lead.intent_level == IntentLevel.HIGH_INTENT.value,
                    Lead.status.in_([LeadStatus.SURVEYED.value, LeadStatus.REPLIED.value]),
                )
            )
            .order_by(Lead.updated_at.desc())
        )
        .scalars()
        .all()
    )

    items = []
    for lead in leads:
        replied_logs = [
            {
                "id": str(log.id),
                "subject": log.subject,
                "recipient_email": log.recipient_email,
                "reply_snippet": log.reply_snippet,
                "replied_at": log.replied_at.isoformat() if log.replied_at else None,
            }
            for log in lead.email_logs
            if log.status == EmailLogStatus.REPLIED.value
        ]
        surveys = [
            {
                "id": str(s.id),
                "typebot_result_id": s.typebot_result_id,
                "purchase_volume": s.purchase_volume,
                "pain_points": s.pain_points,
                "budget_range": s.budget_range,
                "raw_answers": s.raw_answers,
                "submitted_at": s.submitted_at.isoformat() if s.submitted_at else None,
            }
            for s in sorted(lead.survey_responses, key=lambda x: x.submitted_at, reverse=True)
        ]
        items.append(
            {
                "lead_id": str(lead.id),
                "company_name": lead.company_name,
                "category": lead.category,
                "country": lead.country,
                "city": lead.city,
                "primary_email": lead.primary_email,
                "phone": lead.phone,
                "website_url": lead.website_url,
                "status": lead.status,
                "intent_level": lead.intent_level,
                "company_type": lead.ai_enrichment.company_type if lead.ai_enrichment else None,
                "main_products": lead.ai_enrichment.main_products if lead.ai_enrichment else [],
                "surveys": surveys,
                "replies": replied_logs,
                "updated_at": lead.updated_at.isoformat(),
            }
        )
    return items
