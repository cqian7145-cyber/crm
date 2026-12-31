"""Helpers for reading/updating the singleton SystemSettings row with decrypted keys."""

from __future__ import annotations

import os
from dataclasses import dataclass

from sqlalchemy.orm import Session

from b2b_core.config import get_settings
from b2b_core.crypto import decrypt_secret, mask_secret
from b2b_core.enums import DiscoveryProviderType, LLMProvider, RuntimeMode
from b2b_core.models import SystemSettings

DEFAULT_LLM_ENDPOINTS: dict[str, tuple[str, str]] = {
    LLMProvider.DEEPSEEK.value: ("https://api.deepseek.com/v1", "deepseek-chat"),
    LLMProvider.GEMINI.value: (
        "https://generativelanguage.googleapis.com/v1beta/openai",
        "gemini-2.5-flash",
    ),
    LLMProvider.OPENAI_COMPATIBLE.value: ("https://api.openai.com/v1", "gpt-4o-mini"),
}


@dataclass
class ResolvedLLMConfig:
    provider: str
    base_url: str
    model: str
    api_key: str
    is_configured: bool
    runtime_mode: str


@dataclass
class ResolvedDiscoveryConfig:
    provider: str
    api_key: str
    is_configured: bool
    runtime_mode: str


def get_or_create_system_settings(db: Session) -> SystemSettings:
    """Return the singleton system_settings row (id=1), creating defaults if missing."""
    row = db.get(SystemSettings, 1)
    if row is not None:
        return row

    env_settings = get_settings()
    row = SystemSettings(
        id=1,
        runtime_mode=RuntimeMode.DEMO.value,
        onboarding_completed=False,
        llm_provider=LLMProvider.DEEPSEEK.value,
        llm_base_url=env_settings.resolved_llm_base_url or "https://api.deepseek.com/v1",
        llm_model=env_settings.llm_model or "deepseek-chat",
        discovery_provider=DiscoveryProviderType.SERPER_PLACES.value,
        default_product_desc=None,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def resolve_llm_config(db: Session | None = None) -> ResolvedLLMConfig:
    """Resolve active LLM config prioritizing DB system_settings and falling back to .env."""
    env_settings = get_settings()
    env_key = (os.getenv("LLM_API_KEY") or env_settings.llm_api_key or "").strip()
    if env_key == "your_llm_api_key_here":
        env_key = ""

    if db is not None:
        row = get_or_create_system_settings(db)
        db_key = (decrypt_secret(row.llm_api_key_enc) or "").strip()
        effective_key = db_key or env_key
        base_url = (row.llm_base_url or env_settings.resolved_llm_base_url).rstrip("/")
        model = (row.llm_model or env_settings.llm_model).strip()
        return ResolvedLLMConfig(
            provider=row.llm_provider,
            base_url=base_url,
            model=model,
            api_key=effective_key,
            is_configured=bool(effective_key),
            runtime_mode=row.runtime_mode,
        )

    base_url = (
        os.getenv("LLM_BASE_URL")
        or os.getenv("LLM_API_BASE")
        or env_settings.resolved_llm_base_url
    ).rstrip("/")
    model = (os.getenv("LLM_MODEL") or env_settings.llm_model).strip()
    return ResolvedLLMConfig(
        provider=LLMProvider.DEEPSEEK.value,
        base_url=base_url,
        model=model,
        api_key=env_key,
        is_configured=bool(env_key),
        runtime_mode=RuntimeMode.DEMO.value,
    )


def resolve_discovery_config(db: Session) -> ResolvedDiscoveryConfig:
    """Resolve active discovery provider & API key (DB prioritized, .env fallback)."""
    env_settings = get_settings()
    row = get_or_create_system_settings(db)
    db_key = (decrypt_secret(row.discovery_api_key_enc) or "").strip()
    provider = row.discovery_provider

    if provider == DiscoveryProviderType.SERPER_PLACES.value:
        effective_key = db_key or (os.getenv("SERPER_API_KEY") or env_settings.serper_api_key or "").strip()
        is_configured = bool(effective_key)
    elif provider == DiscoveryProviderType.GOOGLE_PLACES.value:
        effective_key = (
            db_key
            or (os.getenv("GOOGLE_PLACES_API_KEY") or env_settings.google_places_api_key or "").strip()
        )
        is_configured = bool(effective_key)
    else:
        # Gosom does not require a commercial API key, only a local binary or sidecar URL
        effective_key = db_key
        is_configured = bool(
            (os.getenv("GOSOM_API_URL") or env_settings.gosom_api_url or "").strip()
        )

    return ResolvedDiscoveryConfig(
        provider=provider,
        api_key=effective_key,
        is_configured=is_configured,
        runtime_mode=row.runtime_mode,
    )


def serialize_system_settings(row: SystemSettings) -> dict:
    """Serialize SystemSettings with strictly masked secret previews."""
    env_settings = get_settings()
    db_llm_key = decrypt_secret(row.llm_api_key_enc)
    env_llm_key = (os.getenv("LLM_API_KEY") or env_settings.llm_api_key or "").strip()
    if env_llm_key == "your_llm_api_key_here":
        env_llm_key = ""
    effective_llm_key = db_llm_key or env_llm_key or None

    db_disc_key = decrypt_secret(row.discovery_api_key_enc)
    if row.discovery_provider == DiscoveryProviderType.SERPER_PLACES.value:
        env_disc_key = (os.getenv("SERPER_API_KEY") or env_settings.serper_api_key or "").strip()
    elif row.discovery_provider == DiscoveryProviderType.GOOGLE_PLACES.value:
        env_disc_key = (
            os.getenv("GOOGLE_PLACES_API_KEY") or env_settings.google_places_api_key or ""
        ).strip()
    else:
        env_disc_key = ""
    effective_disc_key = db_disc_key or env_disc_key or None

    return {
        "id": row.id,
        "runtime_mode": row.runtime_mode,
        "onboarding_completed": bool(row.onboarding_completed),
        "llm_provider": row.llm_provider,
        "llm_base_url": row.llm_base_url,
        "llm_model": row.llm_model,
        "llm_api_key_masked": mask_secret(effective_llm_key),
        "llm_is_configured": bool(effective_llm_key),
        "discovery_provider": row.discovery_provider,
        "discovery_api_key_masked": mask_secret(effective_disc_key),
        "discovery_is_configured": (
            True
            if row.discovery_provider == DiscoveryProviderType.GOSOM.value
            and bool(os.getenv("GOSOM_API_URL") or env_settings.gosom_api_url)
            else bool(effective_disc_key)
        ),
        "default_product_desc": row.default_product_desc,
        "updated_at": row.updated_at,
    }
