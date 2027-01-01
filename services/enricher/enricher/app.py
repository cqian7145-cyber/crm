"""Internal FastAPI HTTP wrapper for Module 2 Enricher."""

from __future__ import annotations

import logging
import secrets
import os
import uuid
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Header
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from b2b_core.database import get_db
from b2b_core.models import Lead
from enricher.pipeline import enrich_lead_async
from b2b_core import policy

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    policy.validate_startup(operator=False)
    yield


app = FastAPI(title="B2B Enricher Service (Crawl4AI + LLM)", version="0.1.0", lifespan=lifespan)


class EnrichRequest(BaseModel):
    lead_id: str | None = None
    url: str | None = None
    company_name: str | None = None
    mock_llm: bool | None = None


@app.get("/health")
def health():
    return {"status": "ok", "service": "enricher"}


@app.post("/v1/enrich")
async def enrich_endpoint(req: EnrichRequest, db: Session = Depends(get_db), x_internal_token: str = Header(default="")):
    key=os.getenv("CRM_INTERNAL_TOKEN","")
    if not policy.private(key) or not secrets.compare_digest(key.encode(),x_internal_token.encode()):
        raise HTTPException(403,"Internal access only")
    if req.lead_id:
        lead = db.execute(select(Lead).where(Lead.id == uuid.UUID(req.lead_id))).scalar_one_or_none()
        if lead is None:
            raise HTTPException(status_code=404, detail="Lead not found")
    else:
        raise HTTPException(400,"Persisted lead_id required")

    summary = await enrich_lead_async(db=db, lead=lead, mock_llm=req.mock_llm)
    return summary.to_dict()
