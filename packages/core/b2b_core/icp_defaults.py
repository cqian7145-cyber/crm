"""Default ICP config seeding helper shared across API, Enricher, and Mailer."""

from __future__ import annotations

from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from b2b_core.config import get_settings
from b2b_core.enums import ProviderBillingMode
from b2b_core.models import EnrichmentProvider, ICPConfig

DEFAULT_ICP_NAME = "Default Cross-Border B2B Wholesale ICP"
DEFAULT_PRODUCT_SUMMARY = (
    "Direct factory supplier of commercial solar panels, hybrid inverters, specialty coffee equipment, "
    "and wholesale B2B supply lines with CE/UL certifications, stable 15-25 day lead times, and flexible OEM packaging."
)
DEFAULT_TARGET_INDUSTRIES = (
    "Regional distributors, B2B wholesalers, offline specialty retail chains, commercial installers, "
    "automotive/equipment dealers, and local service providers."
)
DEFAULT_DISQUALIFY_KEYWORDS = (
    "personal blog, news portal, government agency, non-profit charity, student project, "
    "job board, individual freelancer portfolio, affiliate review site"
)
DEFAULT_FAQ_KNOWLEDGE_BASE = """- MOQ: Standard trial order starts at 50 units (mixed SKUs supported for first order); container pricing applies at 500+ units.
- Lead Time: 7-12 business days for stocked SKUs; 18-25 days for custom OEM/private-label orders.
- Samples: Paid evaluation samples ship via DHL/FedEx within 3-5 business days; sample fee is 100% credited on first bulk order.
- Certifications & Warranty: CE, RoHS, and UL-listed variants available; 24-month commercial warranty with spare-part buffer.
- Pricing Policy: Never quote exact unverified unit prices automatically — invite prospect to share target volume or complete the 60s spec form so our sales team sends an exact tiered FOB/DDP quotation."""

DEFAULT_INTENT_KEYWORDS: list[str] = [
    "looking for supplier",
    "wholesale MOQ",
    "private label manufacturer",
    "bulk distributor",
    "OEM factory",
    "request quote",
    "reliable manufacturer",
]
DEFAULT_CALCOM_MIN_MOQ = 100

DEFAULT_TARGET_BUYER_TITLES: list[str] = [
    "Purchasing Manager",
    "Procurement Director",
    "Head of Supply Chain",
    "Buyer",
    "Category Manager",
    "Managing Director",
    "Owner",
]

DEFAULT_ENRICHMENT_PROVIDERS: list[dict] = [
    {
        "provider_key": "website_team_crawl",
        "display_name": "Tier 0 · Website Team & Pattern Crawl (Free)",
        "is_enabled": True,
        "priority": 10,
        "cost_per_lookup_usd": Decimal("0.0000"),
        "billing_mode": ProviderBillingMode.FREE.value,
        "api_key_env_var": None,
        "base_url": None,
        "timeout_sec": 15,
    },
    {
        "provider_key": "hunter",
        "display_name": "Tier 1 · Hunter.io Domain Search (BYOK)",
        "is_enabled": True,
        "priority": 20,
        "cost_per_lookup_usd": Decimal("0.0100"),
        "billing_mode": ProviderBillingMode.PER_REQUEST.value,
        "api_key_env_var": "HUNTER_API_KEY",
        "base_url": "https://api.hunter.io/v2",
        "timeout_sec": 15,
    },
    {
        "provider_key": "apollo",
        "display_name": "Tier 2 · Apollo.io People Match (BYOK)",
        "is_enabled": True,
        "priority": 30,
        "cost_per_lookup_usd": Decimal("0.0250"),
        "billing_mode": ProviderBillingMode.PER_VERIFIED_HIT.value,
        "api_key_env_var": "APOLLO_API_KEY",
        "base_url": "https://api.apollo.io/api/v1",
        "timeout_sec": 15,
    },
    {
        "provider_key": "prospeo",
        "display_name": "Tier 3 · Prospeo Domain Email Finder (BYOK)",
        "is_enabled": True,
        "priority": 40,
        "cost_per_lookup_usd": Decimal("0.0400"),
        "billing_mode": ProviderBillingMode.PER_VERIFIED_HIT.value,
        "api_key_env_var": "PROSPEO_API_KEY",
        "base_url": "https://api.prospeo.io",
        "timeout_sec": 15,
    },
]


def ensure_default_enrichment_providers(db: Session) -> list[EnrichmentProvider]:
    existing = db.execute(select(EnrichmentProvider)).scalars().all()
    existing_keys = {p.provider_key for p in existing}
    added = False
    for spec in DEFAULT_ENRICHMENT_PROVIDERS:
        if spec["provider_key"] not in existing_keys:
            db.add(EnrichmentProvider(**spec))
            added = True
    if added:
        db.commit()
    return list(
        db.execute(
            select(EnrichmentProvider).order_by(
                EnrichmentProvider.cost_per_lookup_usd.asc(),
                EnrichmentProvider.priority.asc(),
            )
        )
        .scalars()
        .all()
    )


def get_or_create_active_icp_config(db: Session) -> ICPConfig:
    cfg = (
        db.execute(
            select(ICPConfig)
            .where(ICPConfig.is_active.is_(True))
            .order_by(ICPConfig.updated_at.desc())
        )
        .scalars()
        .first()
    )
    if cfg is not None:
        return cfg

    settings = get_settings()
    cfg = ICPConfig(
        name=DEFAULT_ICP_NAME,
        is_active=True,
        product_summary=DEFAULT_PRODUCT_SUMMARY,
        target_industries=DEFAULT_TARGET_INDUSTRIES,
        disqualify_keywords=DEFAULT_DISQUALIFY_KEYWORDS,
        min_score=75,
        faq_knowledge_base=DEFAULT_FAQ_KNOWLEDGE_BASE,
        intent_keywords=list(DEFAULT_INTENT_KEYWORDS),
        calcom_booking_url=settings.calcom_booking_url or None,
        calcom_min_moq=settings.calcom_min_moq,
        waterfall_enabled=True,
        waterfall_min_icp_score=80,
        target_buyer_titles=list(DEFAULT_TARGET_BUYER_TITLES),
        waterfall_daily_budget_usd=Decimal("5.00"),
        waterfall_monthly_budget_usd=Decimal("50.00"),
        waterfall_cache_ttl_days=90,
        seller_company_name="Shenzhen SunPeak New Energy Export Co., Ltd.",
        seller_address="Bldg 6, High-Tech Industrial Park, Nanshan District, Shenzhen, Guangdong 518057, China",
        seller_bank_details=(
            "Beneficiary: Shenzhen SunPeak New Energy Export Co., Ltd.\n"
            "Bank: HSBC Hong Kong (SWIFT: HSBCHKHHHKH) · A/C: 848-123456-838\n"
            "Sample Payments: PayPal / Stripe link provided upon confirmation"
        ),
        default_payment_terms_sample="100% Prepaid via PayPal / Stripe / T/T before sample dispatch",
        default_payment_terms_bulk="30% T/T deposit upon PI confirmation, 70% balance before shipment",
        deal_won_webhook_url=None,
    )
    db.add(cfg)
    db.commit()
    db.refresh(cfg)
    return cfg
