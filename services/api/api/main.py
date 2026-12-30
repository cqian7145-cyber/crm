"""FastAPI entrypoint for the Cross-Border B2B Outbound & Research Workbench API."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from b2b_core.config import get_settings
from api.routers import (
    accounts,
    campaigns,
    config,
    dashboard,
    esign,
    inbox,
    intent_calcom,
    knowledge,
    leads,
    replies,
    suppression,
    waterfall,
    webhooks,
    whatsapp,
)

settings = get_settings()

app = FastAPI(
    title="Cross-Border B2B Outbound Workbench API",
    version="0.3.2",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list or ["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(dashboard.router)
app.include_router(leads.router)
app.include_router(accounts.router)
app.include_router(suppression.router)
app.include_router(campaigns.router)
app.include_router(inbox.router)
app.include_router(webhooks.router)
app.include_router(config.router)
app.include_router(replies.router)
app.include_router(whatsapp.router)
app.include_router(intent_calcom.router)
app.include_router(knowledge.router)
app.include_router(waterfall.router)
app.include_router(esign.router)


@app.get("/health")
def health():
    return {"status": "ok", "service": "api"}
