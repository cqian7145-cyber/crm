"""Global suppression_list (email / domain blacklist) CRUD."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from b2b_core.database import get_db
from b2b_core.enums import SuppressionReason
from b2b_core.models import SuppressionEntry
from mailer.guards import add_to_suppression_list
from wa_channel.guards import add_phone_to_suppression_list
from api.schemas import SuppressionCreateIn, SuppressionOut

router = APIRouter(prefix="/api/suppression-list", tags=["suppression-list"])


@router.get("", response_model=list[SuppressionOut])
def list_suppression_entries(db: Session = Depends(get_db)):
    return db.execute(select(SuppressionEntry).order_by(SuppressionEntry.created_at.desc())).scalars().all()


@router.post("", response_model=SuppressionOut, status_code=201)
def create_suppression_entry(payload: SuppressionCreateIn, db: Session = Depends(get_db)):
    email = payload.email.strip().lower() if payload.email and payload.email.strip() else None
    domain = payload.domain.strip().lower() if payload.domain and payload.domain.strip() else None
    phone_e164 = payload.phone_e164.strip() if payload.phone_e164 and payload.phone_e164.strip() else None
    if not email and not domain and not phone_e164:
        raise HTTPException(status_code=400, detail="Either email, domain, or phone_e164 must be provided")
    if payload.reason not in {r.value for r in SuppressionReason}:
        raise HTTPException(status_code=400, detail=f"Invalid suppression reason: {payload.reason}")

    if phone_e164 and not email and not domain:
        entry = add_phone_to_suppression_list(
            db=db,
            phone_e164=phone_e164,
            reason=payload.reason,
            notes=payload.notes,
        )
    else:
        entry = add_to_suppression_list(
            db=db,
            reason=payload.reason,
            email=email,
            domain=domain,
            notes=payload.notes,
        )
    db.commit()
    db.refresh(entry)
    return entry


@router.delete("/{entry_id}", status_code=204)
def delete_suppression_entry(entry_id: uuid.UUID, db: Session = Depends(get_db)):
    entry = db.get(SuppressionEntry, entry_id)
    if entry is None:
        raise HTTPException(status_code=404, detail="Suppression entry not found")
    db.delete(entry)
    db.commit()
    return None
