"""Team-only entrypoint. Deliberately excludes all single-user CRM routes."""

from fastapi import FastAPI

from .quotes import router

app = FastAPI(title="Buyer Studio")
app.include_router(router)


@app.get("/health")
def health():
    return {"status": "ok", "service": "buyers"}
