"""V2.0 ICP configuration and FAQ knowledge base management endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from b2b_core.database import get_db
from b2b_core.icp_defaults import get_or_create_active_icp_config
from api.schemas import ICPConfigOut, ICPConfigUpdateIn

router = APIRouter(prefix="/api/config", tags=["config"])


@router.get("/icp", response_model=ICPConfigOut)
def get_icp_config(db: Session = Depends(get_db)):
    return get_or_create_active_icp_config(db)


@router.put("/icp", response_model=ICPConfigOut)
def update_icp_config(payload: ICPConfigUpdateIn, db: Session = Depends(get_db)):
    cfg = get_or_create_active_icp_config(db)
    if payload.name is not None:
        cfg.name = payload.name.strip()
    if payload.product_summary is not None:
        cfg.product_summary = payload.product_summary.strip()
    if payload.target_industries is not None:
        cfg.target_industries = payload.target_industries.strip()
    if payload.disqualify_keywords is not None:
        cfg.disqualify_keywords = payload.disqualify_keywords.strip()
    if payload.min_score is not None:
        cfg.min_score = payload.min_score
    if payload.faq_knowledge_base is not None:
        cfg.faq_knowledge_base = payload.faq_knowledge_base.strip()
    if payload.intent_keywords is not None:
        cfg.intent_keywords = [kw.strip() for kw in payload.intent_keywords if kw and kw.strip()]
    if payload.calcom_booking_url is not None:
        cfg.calcom_booking_url = payload.calcom_booking_url.strip() or None
    if payload.calcom_min_moq is not None:
        cfg.calcom_min_moq = payload.calcom_min_moq
    db.commit()
    db.refresh(cfg)
    return cfg
