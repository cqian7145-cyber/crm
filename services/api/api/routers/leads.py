"""Leads CRUD, Gosom CSV import, enrichment queueing, and inline icebreaker editing."""

from __future__ import annotations

import uuid

import httpx
from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, selectinload

from b2b_core.calcom import build_calcom_booking_url
from b2b_core.config import get_settings
from b2b_core.database import get_db
from b2b_core.enums import LeadStatus
from b2b_core.icp_defaults import get_or_create_active_icp_config
from b2b_core.models import AIEnrichment, EmailVerification, Lead
from b2b_core.queues import QUEUE_ENRICH_LEAD, enqueue_job, get_redis_client
from api.gosom_importer import import_gosom_csv_text
from api.schemas import EnrichTriggerIn, IcebreakerUpdateIn, LeadOut, LeadUpdateIn

router = APIRouter(prefix="/api/leads", tags=["leads"])


def _attach_booking_url(lead: Lead, base_booking_url: str | None) -> LeadOut:
    out = LeadOut.model_validate(lead)
    notes = None
    if lead.ai_enrichment and lead.ai_enrichment.company_type:
        notes = f"Company: {lead.company_name} ({lead.ai_enrichment.company_type})"
    out.calcom_booking_url = build_calcom_booking_url(
        base_booking_url,
        lead_id=lead.id,
        name=lead.company_name,
        email=lead.primary_email,
        notes=notes,
    )
    return out


@router.get("", response_model=list[LeadOut])
def list_leads(
    status: str | None = Query(default=None),
    email_status: str | None = Query(default=None),
    intent_level: str | None = Query(default=None),
    lead_source: str | None = Query(default=None),
    q: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    stmt = (
        select(Lead)
        .options(
            selectinload(Lead.ai_enrichment),
            selectinload(Lead.email_verifications),
            selectinload(Lead.intent_signals),
            selectinload(Lead.contacts),
        )
        .order_by(Lead.created_at.desc())
    )
    if status:
        stmt = stmt.where(Lead.status == status)
    if intent_level:
        stmt = stmt.where(Lead.intent_level == intent_level)
    if lead_source:
        stmt = stmt.where(Lead.lead_source == lead_source)
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                Lead.company_name.ilike(like),
                Lead.website_url.ilike(like),
                Lead.primary_email.ilike(like),
                Lead.country.ilike(like),
                Lead.category.ilike(like),
            )
        )
    if email_status:
        if email_status == "CATCH_ALL":
            stmt = stmt.where(Lead.email_verifications.any(EmailVerification.is_catch_all.is_(True)))
        elif email_status == "UNVERIFIED":
            stmt = stmt.where(~Lead.email_verifications.any())
        else:
            stmt = stmt.where(Lead.email_verifications.any(EmailVerification.status == email_status))

    stmt = stmt.offset(offset).limit(limit)
    leads = db.execute(stmt).scalars().all()
    cfg = get_or_create_active_icp_config(db)
    return [_attach_booking_url(lead, cfg.calcom_booking_url) for lead in leads]


@router.get("/{lead_id}", response_model=LeadOut)
def get_lead(lead_id: uuid.UUID, db: Session = Depends(get_db)):
    lead = db.execute(
        select(Lead)
        .options(
            selectinload(Lead.ai_enrichment),
            selectinload(Lead.email_verifications),
            selectinload(Lead.intent_signals),
            selectinload(Lead.contacts),
        )
        .where(Lead.id == lead_id)
    ).scalar_one_or_none()
    if lead is None:
        raise HTTPException(status_code=404, detail="Lead not found")
    cfg = get_or_create_active_icp_config(db)
    return _attach_booking_url(lead, cfg.calcom_booking_url)


@router.get("/{lead_id}/booking-link")
def get_lead_booking_link(lead_id: uuid.UUID, db: Session = Depends(get_db)):
    lead = db.execute(
        select(Lead).options(selectinload(Lead.ai_enrichment)).where(Lead.id == lead_id)
    ).scalar_one_or_none()
    if lead is None:
        raise HTTPException(status_code=404, detail="Lead not found")
    cfg = get_or_create_active_icp_config(db)
    url = build_calcom_booking_url(
        cfg.calcom_booking_url,
        lead_id=lead.id,
        name=lead.company_name,
        email=lead.primary_email,
        notes=lead.ai_enrichment.company_type if lead.ai_enrichment else None,
    )
    return {"lead_id": str(lead.id), "booking_url": url}


@router.patch("/{lead_id}", response_model=LeadOut)
def update_lead(lead_id: uuid.UUID, payload: LeadUpdateIn, db: Session = Depends(get_db)):
    lead = db.execute(
        select(Lead)
        .options(
            selectinload(Lead.ai_enrichment),
            selectinload(Lead.email_verifications),
            selectinload(Lead.intent_signals),
            selectinload(Lead.contacts),
        )
        .where(Lead.id == lead_id)
    ).scalar_one_or_none()
    if lead is None:
        raise HTTPException(status_code=404, detail="Lead not found")
    if payload.status is not None:
        if payload.status not in {s.value for s in LeadStatus}:
            raise HTTPException(status_code=400, detail=f"Invalid lead status: {payload.status}")
        lead.status = payload.status
    if payload.intent_level is not None:
        lead.intent_level = payload.intent_level
    if payload.notes is not None:
        lead.notes = payload.notes
    db.commit()
    db.refresh(lead)
    cfg = get_or_create_active_icp_config(db)
    return _attach_booking_url(lead, cfg.calcom_booking_url)


@router.patch("/{lead_id}/icebreaker")
def update_icebreaker(lead_id: uuid.UUID, payload: IcebreakerUpdateIn, db: Session = Depends(get_db)):
    lead = db.get(Lead, lead_id)
    if lead is None:
        raise HTTPException(status_code=404, detail="Lead not found")
    enrichment = db.execute(
        select(AIEnrichment).where(AIEnrichment.lead_id == lead_id)
    ).scalar_one_or_none()
    if enrichment is None:
        enrichment = AIEnrichment(lead_id=lead_id, icebreaker=payload.icebreaker, icebreaker_edited=True)
        db.add(enrichment)
    else:
        enrichment.icebreaker = payload.icebreaker.strip()
        enrichment.icebreaker_edited = True
    db.commit()
    db.refresh(enrichment)
    return {
        "lead_id": str(lead_id),
        "icebreaker": enrichment.icebreaker,
        "icebreaker_edited": enrichment.icebreaker_edited,
    }


@router.post("/{lead_id}/override-icp", response_model=LeadOut)
def override_lead_icp(lead_id: uuid.UUID, db: Session = Depends(get_db)):
    """Manually override ICP rejection so a LOW_FIT lead can proceed to verification/sending."""
    lead = db.execute(
        select(Lead)
        .options(
            selectinload(Lead.ai_enrichment),
            selectinload(Lead.email_verifications),
            selectinload(Lead.intent_signals),
        )
        .where(Lead.id == lead_id)
    ).scalar_one_or_none()
    if lead is None:
        raise HTTPException(status_code=404, detail="Lead not found")

    lead.icp_override = True
    if lead.status == LeadStatus.LOW_FIT.value:
        has_valid_email = any(
            ev.status == "VALID" and not ev.is_catch_all and not ev.is_disposable
            for ev in lead.email_verifications
        )
        lead.status = LeadStatus.VERIFIED.value if has_valid_email else LeadStatus.ENRICHED.value

    if lead.ai_enrichment is not None:
        lead.ai_enrichment.icp_passed = True

    db.commit()
    db.refresh(lead)
    cfg = get_or_create_active_icp_config(db)
    return _attach_booking_url(lead, cfg.calcom_booking_url)


@router.post("/import-gosom")
async def import_gosom_csv(file: UploadFile = File(...), db: Session = Depends(get_db)):
    raw = await file.read()
    try:
        csv_text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        csv_text = raw.decode("latin-1")
    summary = import_gosom_csv_text(db, csv_text)
    return {
        "total_rows": summary.total_rows,
        "imported": summary.imported,
        "skipped_duplicates": summary.skipped_duplicates,
        "lead_ids": summary.lead_ids,
    }


@router.post("/enrich")
def trigger_enrichment(payload: EnrichTriggerIn, db: Session = Depends(get_db)):
    leads = db.execute(select(Lead).where(Lead.id.in_(payload.lead_ids))).scalars().all()
    if not leads:
        raise HTTPException(status_code=404, detail="No matching leads found")

    if payload.sync:
        settings = get_settings()
        results = []
        with httpx.Client(timeout=60.0) as client:
            for lead in leads:
                resp = client.post(
                    f"{settings.enricher_url.rstrip('/')}/v1/enrich",
                    json={"lead_id": str(lead.id)},
                )
                resp.raise_for_status()
                results.append(resp.json())
        return {"mode": "sync", "count": len(results), "results": results}

    r = get_redis_client()
    queued_ids: list[str] = []
    for lead in leads:
        enqueue_job(r, QUEUE_ENRICH_LEAD, {"lead_id": str(lead.id)})
        queued_ids.append(str(lead.id))
    r.close()
    return {"mode": "async", "queued": len(queued_ids), "lead_ids": queued_ids}
