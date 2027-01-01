"""Centralized environment settings for all Python services."""

from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str = (
        "postgresql+psycopg://b2b_crm:b2b_crm_dev_password@127.0.0.1:5432/b2b_crm"
    )
    redis_url: str = "redis://127.0.0.1:6379/0"

    email_verifier_url: str = "http://127.0.0.1:8081"
    enricher_url: str = "http://127.0.0.1:8001"

    llm_base_url: str | None = None
    llm_api_base: str = "https://api.deepseek.com/v1"
    llm_api_key: str = ""
    llm_model: str = "deepseek-chat"
    mock_llm: bool = True
    mock_smtp_check: bool = True
    skip_verify_on_low_fit: bool = True
    enable_dev_endpoints: bool = False
    crawl_timeout_seconds: int = 25
    crawl_max_markdown_chars: int = 8000

    typebot_webhook_secret: str = "change_me_typebot_secret"
    typebot_survey_base_url: str = "https://survey.example.com/b2b-needs"

    mailer_dry_run: bool = True
    ignore_timezone_window: bool = False
    mailer_min_delay_seconds: int = 180
    mailer_max_delay_seconds: int = 480
    mailer_default_daily_limit: int = 40
    mailer_poll_interval_seconds: int = 15
    imap_poll_interval_seconds: int = 60
    alert_webhook_url: str = ""

    # V2.1 WhatsApp (EvolutionAPI) settings
    mock_wa: bool = True
    wa_dry_run: bool = True
    evolution_api_url: str = "http://evolution-api:8080"
    evolution_api_key: str = "change_me_evolution_key"
    wa_webhook_secret: str = "change_me_wa_webhook_secret"
    wa_min_delay_seconds: int = 90
    wa_max_delay_seconds: int = 240
    wa_default_daily_limit: int = 20

    # V2.2 Intent Signal Radar & Cal.com Meeting Booking Loop
    mock_intent_feed: bool = True
    intent_webhook_secret: str = "change_me_intent_secret"
    intent_rss_feeds: str = ""
    calcom_booking_url: str = "https://cal.com/b2b-export-team/15min-wholesale"
    calcom_webhook_secret: str = "change_me_calcom_secret"
    calcom_min_moq: int = 100

    # V3.0 Docling + pgvector Knowledge Base & RAG Quoting
    embedding_base_url: str | None = None
    embedding_api_key: str = ""
    embedding_model: str = "text-embedding-3-small"
    embedding_dim: int = 1536
    mock_embedding: bool = True
    docling_parser_mode: str = "auto"  # auto | docling | lightweight
    docling_enable_ocr: bool = False
    knowledge_upload_dir: str = "./data/knowledge"

    # V3.1 BYOK Cost-Ordered Waterfall Decision-Maker Enrichment
    mock_enrich_providers: bool = True
    hunter_api_key: str = ""
    apollo_api_key: str = ""
    prospeo_api_key: str = ""
    custom_byok_api_key: str = ""

    # V3.2 DocuSeal E-Sign & Deal Closing Loop
    mock_esign: bool = True
    docuseal_api_url: str = "http://localhost:3001"
    docuseal_api_key: str = ""
    docuseal_webhook_secret: str = "change_me_docuseal_secret"
    esign_public_base_url: str = "http://localhost:3000"

    # P0 B2B Lead Studio (settings encryption & discovery providers)
    app_secret_key: str = "b2b-lead-studio-default-fernet-seed-change-in-prod"
    serper_api_key: str = ""
    google_places_api_key: str = ""
    gosom_bin_path: str = "google-maps-scraper"
    gosom_api_url: str = ""

    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"

    @property
    def resolved_embedding_base_url(self) -> str:
        return (self.embedding_base_url or self.resolved_llm_base_url).rstrip("/")

    @property
    def resolved_llm_base_url(self) -> str:
        return (self.llm_base_url or self.llm_api_base).rstrip("/")

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
