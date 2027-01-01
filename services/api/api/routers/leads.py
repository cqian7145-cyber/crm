"""Leads CRUD, one-click research, structured outreach plans, Gosom CSV import, and history."""

from __future__ import annotations

import datetime as dt
import logging
import os
import uuid

import httpx
from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from sqlalchemy import desc, or_, select
from sqlalchemy.orm import Session, selectinload

from b2b_core.calcom import build_calcom_booking_url
from b2b_core.config import get_settings
from b2b_core.database import get_db
from b2b_core.enums import (
    EmailLogStatus,
    EmailVerificationStatus,
    LeadStatus,
    OutreachPlanStatus,
)
from b2b_core.icp_defaults import get_or_create_active_icp_config
from b2b_core.models import (
    AIEnrichment,
    ESignDocument,
    EmailLog,
    EmailReply,
    EmailVerification,
    Lead,
    OutreachPlan,
    SendingAccount,
    SurveyResponse,
)
from b2b_core.queues import QUEUE_ENRICH_LEAD, enqueue_job, get_redis_client
from mailer.dispatcher import select_best_recipient_for_lead
from mailer.guards import check_domain_7day_cap, is_suppressed
from api.gosom_importer import import_gosom_csv_text
from api.outreach_planner import (
    generate_outreach_plan_for_lead,
    research_lead_for_studio,
)
from api.schemas import (
    BatchLeadIdsIn,
    EnrichTriggerIn,
    IcebreakerUpdateIn,
    LeadOut,
    LeadResearchIn,
    LeadUpdateIn,
    OutreachPlanGenerateIn,
    OutreachPlanOut,
    OutreachPlanUpdateIn,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/leads", tags=["leads"])


def _lead_eager_options():
    return (
        selectinload(Lead.ai_enrichment),
        selectinload(Lead.outreach_plan),
        selectinload(Lead.email_verifications),
        selectinload(Lead.intent_signals),
        selectinload(Lead.contacts),
    )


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


def _load_lead_or_404(db: Session, lead_id: uuid.UUID) -> Lead:
    lead = db.execute(
        select(Lead).options(*_lead_eager_options()).where(Lead.id == lead_id)
    ).scalar_one_or_none()
    if lead is None:
        raise HTTPException(status_code=404, detail="Lead not found")
    return lead


@router.get("", response_model=list[LeadOut])
def list_leads(
    status: str | None = Query(default=None),
    email_status: str | None = Query(default=None),
    intent_level: str | None = Query(default=None),
    lead_source: str | None = Query(default=None),
    task_id: uuid.UUID | None = Query(default=None),
    is_demo: bool | None = Query(default=None),
    include_demo: bool = Query(default=True),
    min_score: int | None = Query(default=None, ge=0, le=100),
    customer_type: str | None = Query(default=None),
    q: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    stmt = (
        select(Lead)
        .options(*_lead_eager_options())
        .order_by(Lead.created_at.desc())
    )
    if status:
        stmt = stmt.where(Lead.status == status)
    if intent_level:
        stmt = stmt.where(Lead.intent_level == intent_level)
    if lead_source:
        stmt = stmt.where(Lead.lead_source == lead_source)
    if task_id:
        stmt = stmt.where(Lead.task_id == task_id)
    if is_demo is not None:
        stmt = stmt.where(Lead.is_demo.is_(is_demo))
    elif not include_demo:
        stmt = stmt.where(Lead.is_demo.is_(False))
    if min_score is not None:
        stmt = stmt.where(Lead.icp_score >= min_score)
    if customer_type:
        stmt = stmt.where(Lead.customer_type.ilike(f"%{customer_type.strip()}%"))
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                Lead.company_name.ilike(like),
                Lead.website_url.ilike(like),
                Lead.primary_email.ilike(like),
                Lead.country.ilike(like),
                Lead.category.ilike(like),
                Lead.customer_type.ilike(like),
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


@router.post("/batch-research")
async def batch_research_leads(payload: BatchLeadIdsIn, db: Session = Depends(get_db)):
    leads = db.execute(select(Lead).where(Lead.id.in_(payload.lead_ids))).scalars().all()
    if not leads:
        raise HTTPException(status_code=404, detail="No matching leads found")
    researched = 0
    errors: list[dict[str, str]] = []
    for lead in leads:
        try:
            await research_lead_for_studio(
                db,
                lead,
                my_product=payload.my_product,
                target_industry=payload.target_industry,
            )
            researched += 1
        except Exception as exc:  # noqa: BLE001
            logger.warning("Batch research failed for %s: %s", lead.id, exc)
            db.rollback()
            errors.append({"lead_id": str(lead.id), "error": str(exc)})
    return {"requested": len(leads), "researched": researched, "errors": errors}


@router.post("/batch-outreach-plans")
def batch_generate_outreach_plans(payload: BatchLeadIdsIn, db: Session = Depends(get_db)):
    leads = db.execute(select(Lead).where(Lead.id.in_(payload.lead_ids))).scalars().all()
    if not leads:
        raise HTTPException(status_code=404, detail="No matching leads found")
    generated = 0
    errors: list[dict[str, str]] = []
    for lead in leads:
        try:
            generate_outreach_plan_for_lead(db, lead, my_product=payload.my_product)
            generated += 1
        except Exception as exc:  # noqa: BLE001
            logger.warning("Batch outreach plan failed for %s: %s", lead.id, exc)
            db.rollback()
            errors.append({"lead_id": str(lead.id), "error": str(exc)})
    return {"requested": len(leads), "generated": generated, "errors": errors}


@router.get("/{lead_id}", response_model=LeadOut)
def get_lead(lead_id: uuid.UUID, db: Session = Depends(get_db)):
    lead = _load_lead_or_404(db, lead_id)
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
    lead = _load_lead_or_404(db, lead_id)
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


@router.post("/{lead_id}/research", response_model=LeadOut)
async def research_single_lead(
    lead_id: uuid.UUID,
    payload: LeadResearchIn | None = None,
    db: Session = Depends(get_db),
):
    """One-click customer research: crawl website, verify emails via Go verifier, score & classify."""
    lead = _load_lead_or_404(db, lead_id)
    await research_lead_for_studio(
        db,
        lead,
        my_product=payload.my_product if payload else None,
        target_industry=payload.target_industry if payload else None,
    )
    refreshed = _load_lead_or_404(db, lead_id)
    cfg = get_or_create_active_icp_config(db)
    return _attach_booking_url(refreshed, cfg.calcom_booking_url)


@router.get("/{lead_id}/outreach-plan", response_model=OutreachPlanOut | None)
def get_lead_outreach_plan(lead_id: uuid.UUID, db: Session = Depends(get_db)):
    lead = db.get(Lead, lead_id)
    if lead is None:
        raise HTTPException(status_code=404, detail="Lead not found")
    return db.execute(
        select(OutreachPlan).where(OutreachPlan.lead_id == lead_id)
    ).scalar_one_or_none()


@router.post("/{lead_id}/outreach-plan", response_model=OutreachPlanOut)
def create_or_regenerate_outreach_plan(
    lead_id: uuid.UUID,
    payload: OutreachPlanGenerateIn | None = None,
    db: Session = Depends(get_db),
):
    """One-click generate structured outreach plan (personalized email + product strategy + 3-step followups)."""
    lead = _load_lead_or_404(db, lead_id)
    return generate_outreach_plan_for_lead(
        db,
        lead,
        my_product=payload.my_product if payload else None,
    )


@router.patch("/{lead_id}/outreach-plan", response_model=OutreachPlanOut)
def update_lead_outreach_plan(
    lead_id: uuid.UUID,
    payload: OutreachPlanUpdateIn,
    db: Session = Depends(get_db),
):
    plan = db.execute(
        select(OutreachPlan).where(OutreachPlan.lead_id == lead_id)
    ).scalar_one_or_none()
    if plan is None:
        raise HTTPException(status_code=404, detail="Outreach plan not found for this lead")

    if payload.email_subject is not None:
        plan.email_subject = payload.email_subject.strip()
    if payload.email_body is not None:
        plan.email_body = payload.email_body.strip()
    if payload.recommended_products_json is not None:
        plan.recommended_products_json = payload.recommended_products_json
    if payload.followup_steps_json is not None:
        plan.followup_steps_json = payload.followup_steps_json
    if payload.key_talking_points_json is not None:
        plan.key_talking_points_json = payload.key_talking_points_json
    if payload.status is not None:
        if payload.status not in {s.value for s in OutreachPlanStatus}:
            raise HTTPException(status_code=400, detail=f"Invalid outreach plan status: {payload.status}")
        plan.status = payload.status
    else:
        if plan.status == OutreachPlanStatus.DRAFT.value:
            plan.status = OutreachPlanStatus.REVIEWED.value

    db.commit()
    db.refresh(plan)
    return plan


@router.post("/{lead_id}/outreach-plan/push-to-queue")
def push_outreach_plan_to_queue(lead_id: uuid.UUID, db: Session = Depends(get_db)):
    from b2b_core.policy import check_queue
    check_queue(db)
    """Push reviewed outreach plan into the plain-text email dispatch queue (with all red-line guards)."""
    lead = _load_lead_or_404(db, lead_id)
    plan = db.execute(
        select(OutreachPlan).where(OutreachPlan.lead_id == lead_id)
    ).scalar_one_or_none()
    if plan is None:
        raise HTTPException(status_code=404, detail="请先一键生成开发方案，再推入发信队列。")

    active_account = (
        db.execute(
            select(SendingAccount).where(SendingAccount.is_active.is_(True)).limit(1)
        )
        .scalars()
        .first()
    )
    if active_account is None:
        return {
            "queued": False,
            "requires_sending_account": True,
            "message": "当前尚未配置发件箱，您可以先点击「一键复制主题/正文」手动发送，或前往「集成与设置」配置发件箱。",
            "plan_status": plan.status,
        }

    chosen_ev, _ = select_best_recipient_for_lead(db, lead)
    if chosen_ev is None or chosen_ev.status != EmailVerificationStatus.VALID.value or chosen_ev.is_catch_all:
        raise HTTPException(
            status_code=400,
            detail="防封红线拦截：该企业暂无通过 Go 验邮的「有效可用」非 catch-all 邮箱，暂不支持入队自动发信（您仍可手动复制发送）。",
        )

    suppressed, sup_reason = is_suppressed(db, chosen_ev.email)
    if suppressed:
        raise HTTPException(status_code=400, detail=f"该邮箱在全局防骚扰黑名单中（{sup_reason}）。")

    allowed_domain, domain_count = check_domain_7day_cap(
        db, chosen_ev.email, lead_id=lead.id, include_queued=True
    )
    if not allowed_domain:
        raise HTTPException(
            status_code=400,
            detail=f"防封红线拦截：该域名近 7 天内已排期/发送 {domain_count} 封，已达上限（2封/域）。",
        )

    from b2b_core import policy
    policy.require(policy.reserve(db,policy.key("plan",plan.id),"plan","QUEUED"),"该方案已入队，请核对历史记录")
    log = EmailLog(
        lead_id=lead.id,
        email_verification_id=chosen_ev.id,
        sending_account_id=active_account.id,
        step_number=1,
        recipient_email=chosen_ev.email,
        subject=plan.email_subject[:255],
        body_text=plan.email_body,
        scheduled_at=dt.datetime.now(dt.timezone.utc),
        status=EmailLogStatus.QUEUED.value,
    )
    db.add(log)
    plan.status = OutreachPlanStatus.QUEUED_OR_SENT.value
    db.commit()
    db.refresh(log)

    return {
        "queued": True,
        "requires_sending_account": False,
        "email_log_id": str(log.id),
        "recipient_email": log.recipient_email,
        "plan_status": plan.status,
        "message": f"已通过防封红线校验并推入发信队列（收件人：{log.recipient_email}）。",
    }


@router.get("/{lead_id}/history")
def get_lead_history(lead_id: uuid.UUID, db: Session = Depends(get_db)):
    """Return email logs, replies, surveys, and e-sign docs for the lead drawer history tab."""
    lead = db.get(Lead, lead_id)
    if lead is None:
        raise HTTPException(status_code=404, detail="Lead not found")

    email_logs = (
        db.execute(
            select(EmailLog).where(EmailLog.lead_id == lead_id).order_by(desc(EmailLog.created_at)).limit(50)
        )
        .scalars()
        .all()
    )
    replies = (
        db.execute(
            select(EmailReply)
            .where(EmailReply.lead_id == lead_id)
            .order_by(desc(EmailReply.received_at))
            .limit(50)
        )
        .scalars()
        .all()
    )
    surveys = (
        db.execute(
            select(SurveyResponse)
            .where(SurveyResponse.lead_id == lead_id)
            .order_by(desc(SurveyResponse.submitted_at))
            .limit(20)
        )
        .scalars()
        .all()
    )
    esign_docs = (
        db.execute(
            select(ESignDocument)
            .where(ESignDocument.lead_id == lead_id)
            .order_by(desc(ESignDocument.created_at))
            .limit(20)
        )
        .scalars()
        .all()
    )
    return {
        "lead_id": str(lead_id),
        "email_logs": [
            {
                "id": str(l.id),
                "step_number": l.step_number,
                "recipient_email": l.recipient_email,
                "subject": l.subject,
                "body_text": l.body_text,
                "status": l.status,
                "scheduled_at": l.scheduled_at.isoformat(),
                "sent_at": l.sent_at.isoformat() if l.sent_at else None,
                "replied_at": l.replied_at.isoformat() if l.replied_at else None,
                "error_message": l.error_message,
            }
            for l in email_logs
        ],
        "replies": [
            {
                "id": str(r.id),
                "sender_email": r.sender_email,
                "subject": r.subject,
                "body_text": r.body_text,
                "ai_category": r.ai_category,
                "ai_summary": r.ai_summary,
                "draft_status": r.draft_status,
                "received_at": r.received_at.isoformat(),
            }
            for r in replies
        ],
        "surveys": [
            {
                "id": str(s.id),
                "purchase_volume": s.purchase_volume,
                "pain_points": s.pain_points,
                "budget_range": s.budget_range,
                "submitted_at": s.submitted_at.isoformat(),
            }
            for s in surveys
        ],
        "esign_documents": [
            {
                "id": str(d.id),
                "document_number": d.document_number,
                "doc_type": d.doc_type,
                "status": d.status,
                "total_amount": float(d.total_amount),
                "currency": d.currency,
                "signing_url": d.signing_url,
                "created_at": d.created_at.isoformat(),
            }
            for d in esign_docs
        ],
    }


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
    lead = _load_lead_or_404(db, lead_id)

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
    from b2b_core import policy
    demo=policy.mode(db)[0]=="DEMO"
    if not demo:
        policy.sources(["gosom_csv"])
    raw = await file.read(2*1024*1024+1)
    if not (file.filename or "").lower().endswith(".csv") or b"\x00" in raw or len(raw)>2*1024*1024:
        raise HTTPException(415,"Expected CSV under 2 MiB")
    try:
        csv_text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        csv_text = raw.decode("latin-1")
    summary = import_gosom_csv_text(db, csv_text)
    if demo:
        for lid in summary.lead_ids:
            db.get(Lead,uuid.UUID(str(lid))).is_demo=True
        db.commit()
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
                    headers={"X-Internal-Token":os.getenv("CRM_INTERNAL_TOKEN","")},
                    json={"lead_id": str(lead.id)},
                )
                resp.raise_for_status()
                results.append(resp.json())
        return {"mode": "sync", "count": len(results), "results": results}

    r = get_redis_client()
    queued_ids: list[str] = []
    for lead in leads:
        enqueue_job(r, QUEUE_ENRICH_LEAD, {"lead_id": str(lead.id),"job_id":str(uuid.uuid4())})
        queued_ids.append(str(lead.id))
    r.close()
    return {"mode": "async", "queued": len(queued_ids), "lead_ids": queued_ids}
