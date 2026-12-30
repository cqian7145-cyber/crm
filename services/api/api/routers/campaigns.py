"""Email sequences CRUD, red-line-safe enrollment, start/pause, and dry-run dispatch trigger."""

from __future__ import annotations

import datetime as dt
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from b2b_core.database import get_db
from b2b_core.enums import (
    EmailLogStatus,
    EmailVerificationStatus,
    LeadStatus,
    SequenceStatus,
)
from b2b_core.models import EmailLog, EmailSequence, EmailVerification, Lead
from mailer.dispatcher import compute_random_delay_seconds, run_dispatch_cycle
from mailer.guards import check_domain_7day_cap, check_icp_gate, is_suppressed
from mailer.renderer import render_template
from api.schemas import (
    EmailLogOut,
    SequenceCreateIn,
    SequenceEnrollIn,
    SequenceOut,
    SequenceUpdateIn,
)

router = APIRouter(prefix="/api", tags=["campaigns"])


@router.get("/sequences", response_model=list[SequenceOut])
def list_sequences(db: Session = Depends(get_db)):
    return db.execute(select(EmailSequence).order_by(EmailSequence.created_at.desc())).scalars().all()


@router.post("/sequences", response_model=SequenceOut, status_code=201)
def create_sequence(payload: SequenceCreateIn, db: Session = Depends(get_db)):
    if payload.max_delay_seconds < payload.min_delay_seconds:
        raise HTTPException(status_code=400, detail="max_delay_seconds must be >= min_delay_seconds")
    seq = EmailSequence(
        name=payload.name.strip(),
        description=payload.description,
        status=SequenceStatus.DRAFT.value,
        steps=[s.model_dump() for s in sorted(payload.steps, key=lambda x: x.step_number)],
        min_delay_seconds=payload.min_delay_seconds,
        max_delay_seconds=payload.max_delay_seconds,
        survey_base_url=payload.survey_base_url,
    )
    db.add(seq)
    db.commit()
    db.refresh(seq)
    return seq


@router.patch("/sequences/{sequence_id}", response_model=SequenceOut)
def update_sequence(sequence_id: uuid.UUID, payload: SequenceUpdateIn, db: Session = Depends(get_db)):
    seq = db.get(EmailSequence, sequence_id)
    if seq is None:
        raise HTTPException(status_code=404, detail="Sequence not found")
    if payload.name is not None:
        seq.name = payload.name.strip()
    if payload.description is not None:
        seq.description = payload.description
    if payload.steps is not None:
        seq.steps = [s.model_dump() for s in sorted(payload.steps, key=lambda x: x.step_number)]
    if payload.min_delay_seconds is not None:
        seq.min_delay_seconds = payload.min_delay_seconds
    if payload.max_delay_seconds is not None:
        seq.max_delay_seconds = payload.max_delay_seconds
    if payload.survey_base_url is not None:
        seq.survey_base_url = payload.survey_base_url
    db.commit()
    db.refresh(seq)
    return seq


@router.delete("/sequences/{sequence_id}", status_code=204)
def delete_sequence(sequence_id: uuid.UUID, db: Session = Depends(get_db)):
    seq = db.get(EmailSequence, sequence_id)
    if seq is None:
        raise HTTPException(status_code=404, detail="Sequence not found")
    db.delete(seq)
    db.commit()
    return None


@router.post("/sequences/{sequence_id}/start", response_model=SequenceOut)
def start_sequence(sequence_id: uuid.UUID, db: Session = Depends(get_db)):
    seq = db.get(EmailSequence, sequence_id)
    if seq is None:
        raise HTTPException(status_code=404, detail="Sequence not found")
    seq.status = SequenceStatus.ACTIVE.value
    db.commit()
    db.refresh(seq)
    return seq


@router.post("/sequences/{sequence_id}/pause", response_model=SequenceOut)
def pause_sequence(sequence_id: uuid.UUID, db: Session = Depends(get_db)):
    seq = db.get(EmailSequence, sequence_id)
    if seq is None:
        raise HTTPException(status_code=404, detail="Sequence not found")
    seq.status = SequenceStatus.PAUSED.value
    db.commit()
    db.refresh(seq)
    return seq


@router.post("/sequences/{sequence_id}/enroll")
def enroll_leads_in_sequence(
    sequence_id: uuid.UUID,
    payload: SequenceEnrollIn | None = None,
    db: Session = Depends(get_db),
):
    """Enqueue multi-step plain-text emails for VALID non-catch-all leads only."""
    seq = db.get(EmailSequence, sequence_id)
    if seq is None:
        raise HTTPException(status_code=404, detail="Sequence not found")
    if not seq.steps:
        raise HTTPException(status_code=400, detail="Sequence has no steps configured")

    stmt = (
        select(Lead)
        .options(selectinload(Lead.ai_enrichment), selectinload(Lead.email_verifications))
        .where(Lead.status == LeadStatus.VERIFIED.value)
    )
    if payload and payload.lead_ids:
        stmt = stmt.where(Lead.id.in_(payload.lead_ids))

    leads = db.execute(stmt).scalars().all()
    now = dt.datetime.now(dt.timezone.utc)
    enrolled_leads = 0
    queued_emails = 0
    skipped: list[dict[str, str]] = []

    offset_seconds = 0
    for lead in leads:
        icp_allowed, icp_reason = check_icp_gate(db, lead)
        if not icp_allowed:
            skipped.append({"lead_id": str(lead.id), "reason": icp_reason})
            continue

        valid_evs = [
            ev
            for ev in lead.email_verifications
            if ev.status == EmailVerificationStatus.VALID.value
            and not ev.is_catch_all
            and not ev.is_disposable
        ]
        if not valid_evs:
            skipped.append({"lead_id": str(lead.id), "reason": "no_valid_non_catchall_email"})
            continue

        # Prefer primary_email if valid, else non-role valid email
        chosen_ev = next(
            (ev for ev in valid_evs if lead.primary_email and ev.email.lower() == lead.primary_email.lower()),
            None,
        )
        if chosen_ev is None:
            non_role = [ev for ev in valid_evs if not ev.is_role_account]
            chosen_ev = non_role[0] if non_role else valid_evs[0]

        suppressed, sup_reason = is_suppressed(db, chosen_ev.email)
        if suppressed:
            skipped.append({"lead_id": str(lead.id), "reason": sup_reason or "suppressed"})
            continue

        allowed_domain, domain_count = check_domain_7day_cap(
            db, chosen_ev.email, lead_id=lead.id, include_queued=True
        )
        if not allowed_domain:
            skipped.append(
                {"lead_id": str(lead.id), "reason": f"domain_7d_cap_reached:{domain_count}"}
            )
            continue

        # Avoid duplicate enrollment in same sequence
        already_queued = db.execute(
            select(EmailLog.id).where(
                EmailLog.lead_id == lead.id,
                EmailLog.sequence_id == seq.id,
                EmailLog.status.in_([EmailLogStatus.QUEUED.value, EmailLogStatus.SENT.value]),
            )
        ).first()
        if already_queued is not None:
            skipped.append({"lead_id": str(lead.id), "reason": "already_enrolled"})
            continue

        for idx, step in enumerate(seq.steps):
            delay_days = int(step.get("delay_days", 0))
            if idx == 0:
                scheduled_at = now + dt.timedelta(seconds=offset_seconds)
            else:
                scheduled_at = now + dt.timedelta(days=delay_days, seconds=offset_seconds)

            subject = render_template(step["subject_template"], lead, lead.ai_enrichment, seq)
            body = render_template(step["body_template"], lead, lead.ai_enrichment, seq)
            log = EmailLog(
                lead_id=lead.id,
                email_verification_id=chosen_ev.id,
                sequence_id=seq.id,
                step_number=int(step.get("step_number", idx + 1)),
                recipient_email=chosen_ev.email,
                subject=subject,
                body_text=body,
                scheduled_at=scheduled_at,
                status=EmailLogStatus.QUEUED.value,
            )
            db.add(log)
            queued_emails += 1

        enrolled_leads += 1
        offset_seconds += compute_random_delay_seconds(seq)

    db.commit()
    return {
        "sequence_id": str(seq.id),
        "enrolled_leads": enrolled_leads,
        "queued_emails": queued_emails,
        "skipped": skipped,
    }


@router.post("/mailer/dispatch-now")
def dispatch_now(
    max_batch: int = Query(default=10, ge=1, le=50),
    dry_run: bool | None = Query(default=None),
    ignore_timezone_window: bool | None = Query(default=None),
    db: Session = Depends(get_db),
):
    """Trigger one dispatch cycle on demand (handy for smoke tests and manual Dry-run demos)."""
    outcomes = run_dispatch_cycle(
        db=db,
        max_batch=max_batch,
        dry_run=dry_run,
        ignore_timezone_window=ignore_timezone_window,
        enforce_account_spacing=False,
    )
    return {"processed": len(outcomes), "outcomes": [o.__dict__ for o in outcomes]}


@router.get("/email-logs", response_model=list[EmailLogOut])
def list_email_logs(
    lead_id: uuid.UUID | None = Query(default=None),
    status: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
):
    stmt = select(EmailLog).order_by(EmailLog.created_at.desc()).limit(limit)
    if lead_id:
        stmt = stmt.where(EmailLog.lead_id == lead_id)
    if status:
        stmt = stmt.where(EmailLog.status == status)
    return db.execute(stmt).scalars().all()
