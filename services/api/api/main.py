"""FastAPI entrypoint for the Cross-Border B2B Outbound & Research Workbench API."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from b2b_core.config import get_settings
from api.access import configure
from api.buyers.app import router as buyer_router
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
    outreach,
    replies,
    settings as settings_router,
    suppression,
    tasks,
    waterfall,
    webhooks,
    whatsapp,
)

settings = get_settings()

app = FastAPI(
    title="B2B Lead Studio API",
    version="0.4.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

configure(app)
app.include_router(buyer_router)
app.include_router(settings_router.router)
app.include_router(tasks.router)
app.include_router(outreach.router)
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
