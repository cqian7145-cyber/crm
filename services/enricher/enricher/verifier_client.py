"""HTTP client for Module 3 Go email-verifier microservice with strict red-line enforcement."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import httpx

from b2b_core.enums import EmailVerificationStatus


@dataclass
class VerificationResult:
    email: str
    syntax_valid: bool
    has_mx_records: bool
    mx_records: list[str]
    is_disposable: bool
    is_role_account: bool
    is_catch_all: bool
    smtp_reachable: bool
    smtp_deliverable: bool
    smtp_response: str
    mocked: bool
    status: str


def enforce_redline_status(payload: dict[str, Any]) -> str:
    """Defense-in-depth status guard mirroring Go verifier & PostgreSQL CHECK constraint.

    NEVER classify catch-all or disposable addresses as VALID.
    """
    syntax_valid = bool(payload.get("syntax_valid", False))
    has_mx = bool(payload.get("has_mx_records", False))
    is_disposable = bool(payload.get("is_disposable", False))
    is_catch_all = bool(payload.get("is_catch_all", False))
    smtp_reachable = bool(payload.get("smtp_reachable", False))
    smtp_deliverable = bool(payload.get("smtp_deliverable", False))

    if not syntax_valid or is_disposable or not has_mx:
        return EmailVerificationStatus.INVALID.value
    if is_catch_all or not smtp_reachable:
        return EmailVerificationStatus.RISKY.value
    if not smtp_deliverable:
        return EmailVerificationStatus.INVALID.value
    return EmailVerificationStatus.VALID.value


def parse_verification_result(payload: dict[str, Any]) -> VerificationResult:
    status = enforce_redline_status(payload)
    return VerificationResult(
        email=str(payload["email"]).strip().lower(),
        syntax_valid=bool(payload.get("syntax_valid", False)),
        has_mx_records=bool(payload.get("has_mx_records", False)),
        mx_records=list(payload.get("mx_records") or []),
        is_disposable=bool(payload.get("is_disposable", False)),
        is_role_account=bool(payload.get("is_role_account", False)),
        is_catch_all=bool(payload.get("is_catch_all", False)),
        smtp_reachable=bool(payload.get("smtp_reachable", False)),
        smtp_deliverable=bool(payload.get("smtp_deliverable", False)),
        smtp_response=str(payload.get("smtp_response") or ""),
        mocked=bool(payload.get("mocked", False)),
        status=status,
    )


class EmailVerifierClient:
    def __init__(self, base_url: str, timeout_seconds: float = 15.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds

    def verify_batch(self, emails: list[str]) -> list[VerificationResult]:
        if not emails:
            return []
        with httpx.Client(timeout=self.timeout_seconds) as client:
            resp = client.post(
                f"{self.base_url}/v1/verify/batch",
                json={"emails": emails},
            )
            resp.raise_for_status()
            data = resp.json()
            return [parse_verification_result(item) for item in data.get("results", [])]

    def verify_single(self, email: str) -> VerificationResult:
        with httpx.Client(timeout=self.timeout_seconds) as client:
            resp = client.post(
                f"{self.base_url}/v1/verify",
                json={"email": email},
            )
            resp.raise_for_status()
            return parse_verification_result(resp.json())
