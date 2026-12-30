"""V3.1 BYOK Cost-Ordered Waterfall Decision-Maker Enrichment & Cost Ledger API endpoints."""

from __future__ import annotations

import os
import uuid
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from b2b_core.config import get_settings
from b2b_core.database import get_db
from b2b_core.enums import ProviderBillingMode
from b2b_core.icp_defaults import ensure_default_enrichment_providers
from b2b_core.models import EnrichmentLookupLog, EnrichmentProvider, Lead, LeadContact
from enricher.waterfall.orchestrator import get_enrichment_cost_stats, run_waterfall_for_lead
from api.schemas import (
    BatchWaterfallTriggerIn,
    EnrichmentProviderOut,
    EnrichmentProviderUpdateIn,
    LeadContactOut,
    WaterfallTriggerIn,
)

router = APIRouter(prefix="/api", tags=["waterfall-enrichment"])


def _is_mock_providers() -> bool:
    env_val = os.getenv("MOCK_ENRICH_PROVIDERS")
    if env_val is not None:
        return env_val.strip().lower() in ("true", "1", "yes")
    return get_settings().mock_enrich_providers


def _provider_to_out(prov: EnrichmentProvider) -> EnrichmentProviderOut:
    # Security red line: ONLY report boolean presence of env var — NEVER return secret key values!
    has_key = (
        True
        if prov.billing_mode == ProviderBillingMode.FREE.value
        else bool(prov.api_key_env_var and os.getenv(prov.api_key_env_var))
    )
    return EnrichmentProviderOut(
        id=prov.id,
        provider_key=prov.provider_key,
        display_name=prov.display_name,
        is_enabled=prov.is_enabled,
        priority=prov.priority,
        cost_per_lookup_usd=float(prov.cost_per_lookup_usd),
        billing_mode=prov.billing_mode,
        api_key_env_var=prov.api_key_env_var,
        has_api_key=has_key,
        mock_mode=_is_mock_providers(),
        base_url=prov.base_url,
        timeout_sec=prov.timeout_sec,
        updated_at=prov.updated_at,
    )


@router.get("/enrichment/providers", response_model=list[EnrichmentProviderOut])
def list_enrichment_providers(db: Session = Depends(get_db)):
    providers = ensure_default_enrichment_providers(db)
    return [_provider_to_out(p) for p in providers]


@router.patch("/enrichment/providers/{provider_key}", response_model=EnrichmentProviderOut)
def update_enrichment_provider(
    provider_key: str,
    payload: EnrichmentProviderUpdateIn,
    db: Session = Depends(get_db),
):
    ensure_default_enrichment_providers(db)
    prov = db.execute(
        select(EnrichmentProvider).where(EnrichmentProvider.provider_key == provider_key)
    ).scalar_one_or_none()
    if prov is None:
        raise HTTPException(status_code=404, detail=f"Provider '{provider_key}' not found")

    if payload.display_name is not None:
        prov.display_name = payload.display_name.strip()
    if payload.is_enabled is not None:
        prov.is_enabled = payload.is_enabled
    if payload.priority is not None:
        prov.priority = payload.priority
    if payload.cost_per_lookup_usd is not None:
        prov.cost_per_lookup_usd = Decimal(f"{payload.cost_per_lookup_usd:.4f}")
    if payload.billing_mode is not None:
        if payload.billing_mode not in {m.value for m in ProviderBillingMode}:
            raise HTTPException(status_code=400, detail=f"Invalid billing_mode: {payload.billing_mode}")
        prov.billing_mode = payload.billing_mode
    if payload.base_url is not None:
        prov.base_url = payload.base_url.strip() or None
    if payload.timeout_sec is not None:
        prov.timeout_sec = payload.timeout_sec

    db.commit()
    db.refresh(prov)
    return _provider_to_out(prov)


@router.get("/enrichment/costs")
def get_enrichment_costs(
    days: int = Query(default=30, ge=1, le=365),
    db: Session = Depends(get_db),
):
    return get_enrichment_cost_stats(db, days=days)


@router.post("/leads/{lead_id}/enrich-decision-maker")
def enrich_lead_decision_maker(
    lead_id: uuid.UUID,
    payload: WaterfallTriggerIn | None = None,
    db: Session = Depends(get_db),
):
    lead = db.get(Lead, lead_id)
    if lead is None:
        raise HTTPException(status_code=404, detail="Lead not found")

    body = payload or WaterfallTriggerIn()
    res = run_waterfall_for_lead(
        db=db,
        lead=lead,
        manual_trigger=True,
        override_icp_threshold=body.override_icp_threshold,
        role_group=body.role_group,
    )
    return res.to_dict()


@router.post("/leads/batch-enrich-decision-maker")
def batch_enrich_decision_maker(
    payload: BatchWaterfallTriggerIn,
    db: Session = Depends(get_db),
):
    results: list[dict] = []
    matched_count = 0
    total_spend = 0.0

    for lid in payload.lead_ids:
        lead = db.get(Lead, lid)
        if lead is None:
            results.append(
                {
                    "lead_id": str(lid),
                    "triggered": False,
                    "skip_reason": "lead_not_found",
                    "matched": False,
                    "total_billed_cost_usd": 0.0,
                    "steps": [],
                }
            )
            continue
        res = run_waterfall_for_lead(
            db=db,
            lead=lead,
            manual_trigger=not payload.respect_auto_gate,
            override_icp_threshold=payload.override_icp_threshold,
            role_group=payload.role_group,
        )
        d = res.to_dict()
        results.append(d)
        if res.matched:
            matched_count += 1
        total_spend += res.total_billed_cost_usd

    return {
        "processed": len(results),
        "matched": matched_count,
        "total_billed_cost_usd": round(total_spend, 4),
        "results": results,
    }


@router.get("/leads/{lead_id}/contacts")
def get_lead_contacts_and_trace(lead_id: uuid.UUID, db: Session = Depends(get_db)):
    lead = db.get(Lead, lead_id)
    if lead is None:
        raise HTTPException(status_code=404, detail="Lead not found")

    contacts = (
        db.execute(
            select(LeadContact)
            .where(LeadContact.lead_id == lead_id)
            .order_by(desc(LeadContact.is_primary), desc(LeadContact.created_at))
        )
        .scalars()
        .all()
    )
    logs = (
        db.execute(
            select(EnrichmentLookupLog)
            .where(EnrichmentLookupLog.lead_id == lead_id)
            .order_by(desc(EnrichmentLookupLog.created_at))
            .limit(50)
        )
        .scalars()
        .all()
    )

    return {
        "lead_id": str(lead_id),
        "contacts": [LeadContactOut.model_validate(c).model_dump(mode="json") for c in contacts],
        "lookup_logs": [
            {
                "id": str(lg.id),
                "normalized_domain": lg.normalized_domain,
                "provider_key": lg.provider_key,
                "role_group": lg.role_group,
                "cache_key": lg.cache_key,
                "cache_hit": lg.cache_hit,
                "outcome": lg.outcome,
                "billed_cost_usd": float(lg.billed_cost_usd),
                "returned_email": lg.returned_email,
                "returned_contact_name": lg.returned_contact_name,
                "returned_title": lg.returned_title,
                "raw_summary_json": lg.raw_summary_json,
                "expires_at": lg.expires_at.isoformat() if lg.expires_at else None,
                "created_at": lg.created_at.isoformat() if lg.created_at else None,
            }
            for lg in logs
        ],
    }
