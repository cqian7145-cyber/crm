"""FastAPI HTTP wrapper + background Redis consumer for Module 2 Enricher."""

from __future__ import annotations

import logging
import threading
import uuid
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from b2b_core.database import get_db
from b2b_core.models import Lead
from enricher.pipeline import enrich_lead_async, upsert_lead_by_url
from enricher.worker import run_worker_forever

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    worker_thread = threading.Thread(target=run_worker_forever, daemon=True)
    worker_thread.start()
    logger.info("Background Redis enricher worker thread started")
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
async def enrich_endpoint(req: EnrichRequest, db: Session = Depends(get_db)):
    if req.lead_id:
        lead = db.execute(select(Lead).where(Lead.id == uuid.UUID(req.lead_id))).scalar_one_or_none()
        if lead is None:
            raise HTTPException(status_code=404, detail="Lead not found")
    elif req.url:
        lead = upsert_lead_by_url(db, req.url, company_name=req.company_name)
    else:
        raise HTTPException(status_code=400, detail="Either lead_id or url is required")

    summary = await enrich_lead_async(db=db, lead=lead, mock_llm=req.mock_llm)
    return summary.to_dict()
