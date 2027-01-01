"""ESignProvider abstraction (DocuSealProvider, MockESignProvider, extensible for Documenso)."""

from __future__ import annotations

import hashlib
import json
import os
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any

import httpx

from b2b_core.config import get_settings
from b2b_core.enums import ESignProviderName


@dataclass
class ESignSubmissionResult:
    provider: str
    external_submission_id: str
    signing_url: str
    raw_response: dict[str, Any]


@dataclass
class NormalizedESignEvent:
    provider: str
    event_key: str
    event_type: str  # form.viewed | form.completed | form.declined | submission.expired
    external_submission_id: str
    signed_pdf_url: str | None = None
    audit_log_url: str | None = None
    decline_reason: str | None = None
    raw_payload: dict[str, Any] | None = None


class BaseESignProvider(ABC):
    provider_name: str = ESignProviderName.MOCK.value

    @abstractmethod
    def create_submission_from_html(
        self,
        *,
        document_number: str,
        title: str,
        html_content: str,
        buyer_name: str,
        buyer_email: str,
        metadata: dict[str, Any] | None = None,
    ) -> ESignSubmissionResult:
        raise NotImplementedError

    @abstractmethod
    def void_submission(self, external_submission_id: str) -> bool:
        raise NotImplementedError

    @abstractmethod
    def parse_webhook(self, payload: dict[str, Any]) -> NormalizedESignEvent:
        raise NotImplementedError


def _extract_docuseal_event(provider_name: str, payload: dict[str, Any]) -> NormalizedESignEvent:
    event_type = str(payload.get("event_type") or payload.get("event") or "").strip().lower()
    data = payload.get("data") if isinstance(payload.get("data"), dict) else payload

    ext_id = str(
        data.get("submission_id")
        or (data.get("submission") or {}).get("id")
        or data.get("external_submission_id")
        or data.get("id")
        or ""
    ).strip()

    # Signed PDF URL extraction (DocuSeal sends data.documents[0].url or data.submission.combined_document_url)
    signed_pdf_url = data.get("signed_pdf_url") or (data.get("submission") or {}).get("combined_document_url")
    if not signed_pdf_url and isinstance(data.get("documents"), list) and data["documents"]:
        first_doc = data["documents"][0]
        if isinstance(first_doc, dict):
            signed_pdf_url = first_doc.get("url")

    audit_log_url = data.get("audit_log_url") or (data.get("submission") or {}).get("audit_log_url")
    decline_reason = (
        data.get("decline_reason")
        or data.get("declined_reason")
        or data.get("reason")
        or None
    )

    explicit_key = payload.get("event_key") or payload.get("event_id") or payload.get("id")
    if explicit_key:
        event_key = f"{provider_name}:{explicit_key}"
    else:
        ts = str(payload.get("timestamp") or data.get("completed_at") or data.get("declined_at") or data.get("opened_at") or "")
        if ts:
            event_key = f"{provider_name}:{event_type}:{ext_id}:{ts}"
        else:
            digest = hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:16]
            event_key = f"{provider_name}:{event_type}:{ext_id}:{digest}"

    return NormalizedESignEvent(
        provider=provider_name,
        event_key=event_key,
        event_type=event_type,
        external_submission_id=ext_id,
        signed_pdf_url=str(signed_pdf_url) if signed_pdf_url else None,
        audit_log_url=str(audit_log_url) if audit_log_url else None,
        decline_reason=str(decline_reason) if decline_reason else None,
        raw_payload=payload,
    )


class DocuSealProvider(BaseESignProvider):
    """Live DocuSeal REST API provider (HTML-to-PDF dynamic submission, send_email=false)."""

    provider_name = ESignProviderName.DOCUSEAL.value

    def __init__(self, api_url: str, api_key: str, timeout_sec: float = 20.0) -> None:
        self.api_url = api_url.rstrip("/")
        self.api_key = api_key
        self.timeout_sec = timeout_sec

    def create_submission_from_html(
        self,
        *,
        document_number: str,
        title: str,
        html_content: str,
        buyer_name: str,
        buyer_email: str,
        metadata: dict[str, Any] | None = None,
    ) -> ESignSubmissionResult:
        endpoint = f"{self.api_url}/api/submissions/html"
        headers = {
            "X-Auth-Token": self.api_key,
            "Content-Type": "application/json",
        }
        body = {
            "name": f"{title} ({document_number})",
            "send_email": False,  # Always send via our own warmed inbox thread!
            "documents": [
                {
                    "name": f"{document_number}.pdf",
                    "html": html_content,
                }
            ],
            "submitters": [
                {
                    "name": buyer_name,
                    "email": buyer_email,
                    "role": "Buyer",
                    "external_id": document_number,
                    "metadata": metadata or {},
                }
            ],
        }
        with httpx.Client(timeout=self.timeout_sec) as client:
            resp = client.post(endpoint, headers=headers, json=body)
            resp.raise_for_status()
            data = resp.json()

        # DocuSeal returns either a list of submitters or an object containing submitters
        first_submitter = data[0] if isinstance(data, list) and data else (
            (data.get("submitters") or [{}])[0] if isinstance(data, dict) else {}
        )
        sub_id = str(
            first_submitter.get("submission_id")
            or (data.get("id") if isinstance(data, dict) else None)
            or first_submitter.get("id")
            or f"ds_{uuid.uuid4().hex[:12]}"
        )
        signing_url = str(
            first_submitter.get("embed_src")
            or first_submitter.get("url")
            or f"{self.api_url}/s/{first_submitter.get('slug', sub_id)}"
        )
        return ESignSubmissionResult(
            provider=self.provider_name,
            external_submission_id=sub_id,
            signing_url=signing_url,
            raw_response={"response": data},
        )

    def void_submission(self, external_submission_id: str) -> bool:
        endpoint = f"{self.api_url}/api/submissions/{external_submission_id}"
        headers = {"X-Auth-Token": self.api_key}
        try:
            with httpx.Client(timeout=self.timeout_sec) as client:
                resp = client.delete(endpoint, headers=headers)
                return resp.status_code < 400
        except httpx.HTTPError:
            return False

    def parse_webhook(self, payload: dict[str, Any]) -> NormalizedESignEvent:
        return _extract_docuseal_event(self.provider_name, payload)


class MockESignProvider(BaseESignProvider):
    """Offline deterministic e-sign provider for local dev, CI, and smoke tests (MOCK_ESIGN=true)."""

    provider_name = ESignProviderName.MOCK.value

    def __init__(self, public_base_url: str | None = None) -> None:
        settings = get_settings()
        self.public_base_url = (
            public_base_url
            or os.getenv("ESIGN_PUBLIC_BASE_URL")
            or settings.esign_public_base_url
            or "http://localhost:3000"
        ).rstrip("/")

    def create_submission_from_html(
        self,
        *,
        document_number: str,
        title: str,
        html_content: str,
        buyer_name: str,
        buyer_email: str,
        metadata: dict[str, Any] | None = None,
    ) -> ESignSubmissionResult:
        sub_id = f"mock_sub_{document_number.lower().replace('-', '_')}_{uuid.uuid4().hex[:6]}"
        signing_url = f"{self.public_base_url}/deals?mock_sign={document_number}"
        return ESignSubmissionResult(
            provider=self.provider_name,
            external_submission_id=sub_id,
            signing_url=signing_url,
            raw_response={"mock": True, "document_number": document_number, "buyer_email": buyer_email},
        )

    def void_submission(self, external_submission_id: str) -> bool:
        return True

    def parse_webhook(self, payload: dict[str, Any]) -> NormalizedESignEvent:
        return _extract_docuseal_event(self.provider_name, payload)


def is_mock_esign() -> bool:
    env_val = os.getenv("MOCK_ESIGN")
    if env_val is not None:
        return env_val.strip().lower() in ("true", "1", "yes")
    return get_settings().mock_esign


def get_esign_provider(force_mock: bool | None = None) -> BaseESignProvider:
    use_mock = is_mock_esign() if force_mock is None else force_mock
    settings = get_settings()
    if use_mock:
        return MockESignProvider()
    api_url = os.getenv("DOCUSEAL_API_URL") or settings.docuseal_api_url
    api_key = os.getenv("DOCUSEAL_API_KEY") or settings.docuseal_api_key
    if not api_key:
        raise ValueError("DocuSeal credentials missing")
    return DocuSealProvider(api_url=api_url, api_key=api_key)
