"""Symmetric secret encryption and masking helpers for system_settings API keys."""

from __future__ import annotations

import base64
import hashlib
import os

from cryptography.fernet import Fernet, InvalidToken

from b2b_core.config import get_settings


def _build_fernet() -> Fernet:
    seed = os.getenv("APP_SECRET_KEY") or get_settings().app_secret_key
    digest = hashlib.sha256(seed.encode("utf-8")).digest()
    key = base64.urlsafe_b64encode(digest)
    return Fernet(key)


def encrypt_secret(plaintext: str | None) -> str | None:
    """Encrypt an API key for storage in PostgreSQL; returns None for empty strings."""
    cleaned = (plaintext or "").strip()
    if not cleaned:
        return None
    token = _build_fernet().encrypt(cleaned.encode("utf-8")).decode("utf-8")
    return f"enc:v1:{token}"


def decrypt_secret(ciphertext: str | None) -> str | None:
    """Decrypt an encrypted API key; returns None if empty or unreadable."""
    raw = (ciphertext or "").strip()
    if not raw:
        return None
    if raw.startswith("enc:v1:"):
        token = raw[len("enc:v1:") :]
        try:
            return _build_fernet().decrypt(token.encode("utf-8")).decode("utf-8")
        except InvalidToken:
            return None
    return raw


def mask_secret(plaintext: str | None) -> str | None:
    """Return a safe masked preview like `sk-****1234` without leaking the secret."""
    cleaned = (plaintext or "").strip()
    if not cleaned:
        return None
    if len(cleaned) <= 4:
        return "****"
    if len(cleaned) <= 8:
        return f"{cleaned[:2]}****{cleaned[-2:]}"
    prefix = cleaned[:3] if cleaned[:3].isalpha() or "-" in cleaned[:4] else cleaned[:2]
    return f"{prefix}****{cleaned[-4:]}"
