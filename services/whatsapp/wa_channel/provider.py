"""Provider abstraction for EvolutionAPI WhatsApp Gateway with MockWAProvider fallback."""

from __future__ import annotations

import os
import re
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass

import httpx

from b2b_core.config import get_settings
from wa_channel.phone import e164_to_remote_jid


@dataclass
class WACheckResult:
    phone_e164: str
    exists: bool
    remote_jid: str | None
    mocked: bool


@dataclass
class WASendResult:
    external_message_id: str
    remote_jid: str
    mocked: bool


class WAProvider(ABC):
    @abstractmethod
    def check_whatsapp_number(self, instance_name: str, phone_e164: str) -> WACheckResult:
        """Check whether an E.164 phone number is registered on WhatsApp."""

    @abstractmethod
    def send_text_message(
        self,
        instance_name: str,
        phone_e164: str,
        body_text: str,
        api_base_url: str | None = None,
    ) -> WASendResult:
        """Send a plain-text WhatsApp message and return the provider message ID."""

    @abstractmethod
    def get_connection_state(self, instance_name: str, api_base_url: str | None = None) -> str:
        """Return CONNECTED | DISCONNECTED | QR_PENDING."""


class MockWAProvider(WAProvider):
    """Deterministic offline provider (MOCK_WA=true): numbers ending in '00' are NOT_ON_WHATSAPP."""

    def check_whatsapp_number(self, instance_name: str, phone_e164: str) -> WACheckResult:
        digits = re.sub(r"\D+", "", phone_e164)
        exists = not digits.endswith("00")
        return WACheckResult(
            phone_e164=phone_e164,
            exists=exists,
            remote_jid=e164_to_remote_jid(phone_e164) if exists else None,
            mocked=True,
        )

    def send_text_message(
        self,
        instance_name: str,
        phone_e164: str,
        body_text: str,
        api_base_url: str | None = None,
    ) -> WASendResult:
        return WASendResult(
            external_message_id=f"mock-wa-{uuid.uuid4().hex[:14]}",
            remote_jid=e164_to_remote_jid(phone_e164),
            mocked=True,
        )

    def get_connection_state(self, instance_name: str, api_base_url: str | None = None) -> str:
        return "CONNECTED"


class EvolutionProvider(WAProvider):
    """HTTP adapter for EvolutionAPI v2 endpoints (/chat/whatsappNumbers, /message/sendText, /instance/connectionState)."""

    def __init__(self, api_base_url: str | None = None, api_key: str | None = None, timeout: float = 15.0) -> None:
        settings = get_settings()
        self.api_base_url = (api_base_url or os.getenv("EVOLUTION_API_URL") or settings.evolution_api_url).rstrip("/")
        self.api_key = api_key or os.getenv("EVOLUTION_API_KEY") or settings.evolution_api_key
        self.timeout = timeout

    def _headers(self) -> dict[str, str]:
        return {"apikey": self.api_key, "Content-Type": "application/json"}

    def check_whatsapp_number(self, instance_name: str, phone_e164: str) -> WACheckResult:
        digits = re.sub(r"\D+", "", phone_e164)
        url = f"{self.api_base_url}/chat/whatsappNumbers/{instance_name}"
        with httpx.Client(timeout=self.timeout) as client:
            resp = client.post(url, headers=self._headers(), json={"numbers": [digits]})
            resp.raise_for_status()
            data = resp.json()
            first = data[0] if isinstance(data, list) and data else {}
            exists = bool(first.get("exists", False))
            jid = first.get("jid") or (e164_to_remote_jid(phone_e164) if exists else None)
            return WACheckResult(phone_e164=phone_e164, exists=exists, remote_jid=jid, mocked=False)

    def send_text_message(
        self,
        instance_name: str,
        phone_e164: str,
        body_text: str,
        api_base_url: str | None = None,
    ) -> WASendResult:
        base = (api_base_url or self.api_base_url).rstrip("/")
        digits = re.sub(r"\D+", "", phone_e164)
        url = f"{base}/message/sendText/{instance_name}"
        with httpx.Client(timeout=self.timeout) as client:
            resp = client.post(
                url,
                headers=self._headers(),
                json={"number": digits, "text": body_text},
            )
            resp.raise_for_status()
            data = resp.json()
            key = data.get("key") if isinstance(data, dict) else {}
            ext_id = (key or {}).get("id") or data.get("messageId")
            if not ext_id:
                raise ValueError("Provider did not acknowledge message")
            jid = str((key or {}).get("remoteJid") or e164_to_remote_jid(phone_e164))
            return WASendResult(external_message_id=ext_id, remote_jid=jid, mocked=False)

    def get_connection_state(self, instance_name: str, api_base_url: str | None = None) -> str:
        base = (api_base_url or self.api_base_url).rstrip("/")
        url = f"{base}/instance/connectionState/{instance_name}"
        with httpx.Client(timeout=self.timeout) as client:
            resp = client.get(url, headers=self._headers())
            resp.raise_for_status()
            data = resp.json()
            state = str((data.get("instance") or data).get("state") or "").lower()
            if state == "open":
                return "CONNECTED"
            if state in ("connecting", "qr"):
                return "QR_PENDING"
            return "DISCONNECTED"


def get_wa_provider(mock_wa: bool | None = None) -> WAProvider:
    settings = get_settings()
    if mock_wa is not None:
        use_mock = mock_wa
    else:
        env_val = os.getenv("MOCK_WA")
        use_mock = env_val.lower() in ("true", "1", "yes") if env_val is not None else settings.mock_wa
    return MockWAProvider() if use_mock else EvolutionProvider()
