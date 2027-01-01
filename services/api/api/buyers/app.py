"""Team-only entrypoint. Deliberately excludes all single-user CRM routes."""

from fastapi import FastAPI
from api.access import BodyLimit
from b2b_core.policy import validate_startup

from .intelligence import router

app = FastAPI(title="Buyer Studio")
validate_startup()
app.add_middleware(BodyLimit)
app.include_router(router)


@app.get("/health")
def health():
    return {"status": "ok", "service": "buyers"}
