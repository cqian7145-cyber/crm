"""Operator authentication and ingress limits, including streaming bodies."""

import os
import secrets

from b2b_core.config import get_settings
from b2b_core.policy import PolicyDenied, enabled, private, validate_startup
from fastapi import Request
from fastapi.responses import JSONResponse
from itsdangerous import BadSignature, URLSafeTimedSerializer
from starlette.datastructures import Headers

COOKIE = "crm_session"
LIMIT = 9 * 1024 * 1024
HOOKS = {
    "typebot": "typebot",
    "evolution": "wa",
    "calcom": "calcom",
    "intent-signals": "intent",
    "docuseal": "docuseal",
}


class BodyLimit:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] in ("GET", "HEAD", "OPTIONS"):
            return await self.app(scope, receive, send)
        headers = Headers(scope=scope)
        length = headers.get("content-length", "0")
        limit = (
            LIMIT if scope["path"].startswith("/api/knowledge/") else 2 * 1024 * 1024
        )
        reject = JSONResponse({"detail": "Body too large"}, 413)
        if not length.isdecimal() or len(length) > 10 or int(length) > limit:
            return await reject(scope, receive, send)
        body = bytearray()
        while True:
            chunk = await receive()
            if chunk["type"] == "http.disconnect":
                return
            body.extend(chunk.get("body", b""))
            if len(body) > limit:
                return await reject(scope, receive, send)
            if not chunk.get("more_body"):
                break
        sent = False

        async def replay():
            nonlocal sent
            if sent:
                return await receive()
            sent = True
            return {"type": "http.request", "body": bytes(body), "more_body": False}

        await self.app(scope, replay, send)


def configure(app):
    validate_startup()

    @app.exception_handler(PolicyDenied)
    async def denied(request, exc):
        return JSONResponse({"detail": str(exc)}, 403)

    @app.middleware("http")
    async def operator(request: Request, call_next):
        path = request.url.path.rstrip("/")
        cfg = get_settings()
        if (
            path == "/health"
            or path.startswith("/api/buyers/")
            or path == "/api/buyers"
            or request.method == "OPTIONS"
        ):
            return await call_next(request)
        if path.startswith("/api/webhooks/"):
            name = HOOKS.get(path.split("/")[-1])
            secret = (
                (
                    os.getenv(name.upper() + "_WEBHOOK_SECRET")
                    or getattr(cfg, name + "_webhook_secret", "")
                )
                if name
                else ""
            )
            if (
                not secret
                or secret.startswith("change_me")
                or (enabled("CRM_PRODUCTION") and not private(secret))
                or "token" in request.query_params
            ):
                return JSONResponse(
                    {"detail": "Webhook disabled or invalid transport"}, 403
                )
            return await call_next(request)
        if path.startswith("/api/dev/") and not (
            enabled("CRM_PRODUCTION") or not cfg.enable_dev_endpoints
        ):
            from b2b_core.database import SessionLocal
            from b2b_core.policy import mode
            with SessionLocal() as db:
                if mode(db)[0]!="DEMO":
                    return JSONResponse({"detail":"DEMO only"},403)
        if path.startswith("/api/dev/") and (
            enabled("CRM_PRODUCTION") or not cfg.enable_dev_endpoints
        ):
            return JSONResponse({"detail": "Disabled"}, 404)
        token = os.getenv("CRM_OPERATOR_TOKEN", "")
        if not private(token):
            return JSONResponse({"detail": "Configure CRM_OPERATOR_TOKEN"}, 503)
        auth = request.headers.get("authorization", "")
        direct = secrets.compare_digest(auth.encode(), ("Bearer " + token).encode())
        signer = URLSafeTimedSerializer(token, salt="crm-operator-v1")
        if not direct:
            try:
                valid = (
                    signer.loads(request.cookies.get(COOKIE, ""), max_age=28800)
                    == "operator"
                )
            except BadSignature:
                valid = False
            if not valid:
                return JSONResponse({"detail": "Sign in required"}, 401)
            if (
                request.method not in ("GET", "HEAD")
                and request.headers.get("origin") not in cfg.cors_origin_list
            ):
                return JSONResponse({"detail": "Invalid origin"}, 403)
        if path == "/api/session":
            response = JSONResponse({"authenticated": request.method != "DELETE"})
            if request.method == "POST" and direct:
                response.set_cookie(
                    COOKIE,
                    signer.dumps("operator"),
                    max_age=28800,
                    httponly=True,
                    secure=enabled("CRM_PRODUCTION"),
                    samesite="strict",
                    path="/api",
                )
            elif request.method == "DELETE":
                response.delete_cookie(COOKIE, path="/api")
            response.headers["Cache-Control"] = "no-store"
            return response
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    app.add_middleware(BodyLimit)
