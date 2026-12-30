"""Deterministic cross-border B2B buyer-intent mock posts for offline development & testing."""

from __future__ import annotations

import datetime as dt
from typing import Any


def get_mock_intent_posts() -> list[dict[str, Any]]:
    """Return 5 realistic cross-border B2B community posts (3 high-intent sourcing + 2 casual/noise)."""
    now = dt.datetime.now(dt.timezone.utc)
    return [
        {
            "source_platform": "REDDIT",
            "external_id": "mock_reddit_solar_tx_001",
            "source_url": "https://www.reddit.com/r/solar/comments/mock_solar_tx_001/looking_for_ul_hybrid_inverter_supplier/",
            "author_handle": "u/lone_star_solar_epc",
            "title": "Looking for supplier of UL-listed 550W commercial solar panels & hybrid inverters (300+ units MOQ)",
            "raw_text": (
                "We run a commercial solar EPC in Austin, Texas and our current local distributor pushed lead times to 9 weeks. "
                "We are looking for a direct reliable manufacturer with UL/CE certs, wholesale MOQ around 300 units for Q1 trial, "
                "and 20-day delivery. Please share catalog or request quote process."
            ),
            "detected_at": (now - dt.timedelta(hours=2)).isoformat(),
        },
        {
            "source_platform": "SUBSCOPE",
            "external_id": "mock_subscope_coffee_de_002",
            "source_url": "https://community.specialtycoffee.eu/t/private-label-espresso-equipment-manufacturer/8821",
            "author_handle": "berlin_roast_group",
            "title": "Seeking private label manufacturer for commercial espresso grinders & wholesale cafe hardware",
            "raw_text": (
                "Expanding our 14-store specialty coffee retail chain in Berlin and Munich. "
                "Need an OEM factory for private label commercial grinders and milk frothers (initial wholesale MOQ 120 units, "
                "custom EU plug & CE mark). Looking to book a quick sourcing call this week."
            ),
            "detected_at": (now - dt.timedelta(hours=5)).isoformat(),
        },
        {
            "source_platform": "FORUM_RSS",
            "external_id": "mock_forum_uk_dist_003",
            "source_url": "https://www.ukwholesale-trade.co.uk/threads/bulk-distributor-workshop-tools-oem.44102/",
            "author_handle": "midlands_equip_ltd",
            "title": "Bulk distributor looking for OEM factory direct pricing on workshop & automotive equipment",
            "raw_text": (
                "Midlands Equipment Ltd supplies 60+ independent garages across the UK. "
                "Our margin is getting squeezed by middlemen—looking for supplier direct FOB/DDP quotes, "
                "mixed SKU trial order 200+ pcs, 24-month warranty and spare parts support."
            ),
            "detected_at": (now - dt.timedelta(hours=9)).isoformat(),
        },
        {
            "source_platform": "REDDIT",
            "external_id": "mock_reddit_hobby_004",
            "source_url": "https://www.reddit.com/r/coffee/comments/mock_hobby_004/my_weekend_home_pour_over_corner/",
            "author_handle": "u/sunday_barista_home",
            "title": "Just updated my personal weekend home pour-over setup — review and photos!",
            "raw_text": (
                "Not buying anything in bulk, just sharing a casual blog post and photos of my single kitchen kettle "
                "and hand grinder I got for my birthday. Hope everyone enjoys their Sunday brew!"
            ),
            "detected_at": (now - dt.timedelta(hours=12)).isoformat(),
        },
        {
            "source_platform": "FORUM_RSS",
            "external_id": "mock_forum_seo_ad_005",
            "source_url": "https://blog.growthhacking-daily.example/posts/10-social-media-tips-2026",
            "author_handle": "growth_promo_bot",
            "title": "Top 10 social media marketing tips and affiliate SEO hacks for your personal blog",
            "raw_text": (
                "Sponsored advertisement: subscribe to our newsletter for free backlink checklists, "
                "affiliate review site templates, and Instagram reels ideas. Zero hardware sourcing here."
            ),
            "detected_at": (now - dt.timedelta(hours=16)).isoformat(),
        },
    ]
