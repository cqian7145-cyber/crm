"""Public SaaS entry point. Never install the operator API in this process."""

import os
from contextlib import asynccontextmanager
from copy import copy
from urllib.parse import urlsplit

from b2b_core import policy
from b2b_core.database import engine
from fastapi import FastAPI

from api.access import BodyLimit

from . import catalog, planner, tenancy
from .intelligence import router
from .provision import check
from .store import session


@asynccontextmanager
async def lifespan(app):
    origin = urlsplit(os.getenv("SUPABASE_URL", ""))
    if (
        not policy.enabled("CRM_PRODUCTION")
        or not policy.enabled("STUDIO_MODE")
        or origin.scheme != "https"
        or not origin.hostname
        or origin.username
        or origin.path not in ("", "/")
        or not os.getenv("SUPABASE_PUBLISHABLE_KEY", "").startswith("sb_publishable_")
        or any(
            os.getenv(k)
            for k in ("BUYER_LEGACY_WORKSPACE", "BUYER_MEMBERS", "CRM_OPERATOR_TOKEN")
        )
    ):
        raise RuntimeError(
            "Invalid Studio auth configuration or legacy credentials present"
        )
    policy.validate_startup(operator=False)
    ready()
    yield


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(BodyLimit)
app.dependency_overrides[session] = tenancy.cloud_session
app.include_router(tenancy.router)
app.include_router(planner.router)
app.include_router(catalog.router)
# Old scheduled searches require a static membership file. Never expose those handlers.
public = copy(router)
public.routes = []
for route in router.routes:
    if "/discovery" not in route.path and not route.path.endswith(("/crm", "/payment")):
        public.routes.append(route)
app.include_router(public)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/ready")
def ready():
    with engine.connect() as conn:
        check(conn)
    return {"status": "ready"}
