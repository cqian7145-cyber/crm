"""Sending accounts CRUD and manual PAUSED_ERROR circuit-breaker reset."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from b2b_core.database import get_db
from b2b_core.enums import AccountHealthStatus
from b2b_core.models import SendingAccount
from api.schemas import SendingAccountCreateIn, SendingAccountOut, SendingAccountUpdateIn

router = APIRouter(prefix="/api/sending-accounts", tags=["sending-accounts"])


@router.get("", response_model=list[SendingAccountOut])
def list_sending_accounts(db: Session = Depends(get_db)):
    return db.execute(select(SendingAccount).order_by(SendingAccount.created_at.desc())).scalars().all()


@router.post("", response_model=SendingAccountOut, status_code=201)
def create_sending_account(payload: SendingAccountCreateIn, db: Session = Depends(get_db)):
    existing = db.execute(
        select(SendingAccount).where(SendingAccount.email == payload.email.strip().lower())
    ).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(status_code=409, detail="Sending account email already exists")

    acct = SendingAccount(
        label=payload.label.strip(),
        from_name=payload.from_name.strip(),
        email=payload.email.strip().lower(),
        smtp_host=payload.smtp_host.strip(),
        smtp_port=payload.smtp_port,
        smtp_use_tls=payload.smtp_use_tls,
        smtp_username=payload.smtp_username.strip(),
        smtp_password=payload.smtp_password,
        imap_host=payload.imap_host.strip(),
        imap_port=payload.imap_port,
        imap_use_ssl=payload.imap_use_ssl,
        imap_username=payload.imap_username.strip(),
        imap_password=payload.imap_password,
        daily_limit=payload.daily_limit,
        is_active=payload.is_active,
        health_status=AccountHealthStatus.HEALTHY.value,
    )
    db.add(acct)
    db.commit()
    db.refresh(acct)
    return acct


@router.patch("/{account_id}", response_model=SendingAccountOut)
def update_sending_account(
    account_id: uuid.UUID, payload: SendingAccountUpdateIn, db: Session = Depends(get_db)
):
    acct = db.get(SendingAccount, account_id)
    if acct is None:
        raise HTTPException(status_code=404, detail="Sending account not found")
    if payload.label is not None:
        acct.label = payload.label.strip()
    if payload.from_name is not None:
        acct.from_name = payload.from_name.strip()
    if payload.daily_limit is not None:
        acct.daily_limit = payload.daily_limit
    if payload.health_status is not None:
        acct.health_status = payload.health_status
    if payload.is_active is not None:
        acct.is_active = payload.is_active
    db.commit()
    db.refresh(acct)
    return acct


@router.delete("/{account_id}", status_code=204)
def delete_sending_account(account_id: uuid.UUID, db: Session = Depends(get_db)):
    acct = db.get(SendingAccount, account_id)
    if acct is None:
        raise HTTPException(status_code=404, detail="Sending account not found")
    db.delete(acct)
    db.commit()
    return None


@router.post("/{account_id}/reset-circuit-breaker", response_model=SendingAccountOut)
def reset_circuit_breaker(account_id: uuid.UUID, db: Session = Depends(get_db)):
    acct = db.get(SendingAccount, account_id)
    if acct is None:
        raise HTTPException(status_code=404, detail="Sending account not found")
    acct.health_status = AccountHealthStatus.HEALTHY.value
    acct.consecutive_errors = 0
    acct.bounces_today = 0
    acct.last_error = None
    acct.is_active = True
    db.commit()
    db.refresh(acct)
    return acct
