"""Default ICP config seeding helper shared across API, Enricher, and Mailer."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from b2b_core.config import get_settings
from b2b_core.models import ICPConfig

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
    )
    db.add(cfg)
    db.commit()
    db.refresh(cfg)
    return cfg
