"""Intent signal ingestion, deduplication, scanning, and promotion to Lead."""

from __future__ import annotations

import datetime as dt
import re
import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from b2b_core.enums import (
    IntentLevel,
    IntentSignalStatus,
    IntentSourcePlatform,
    LeadSource,
    LeadStatus,
)
from b2b_core.icp_defaults import get_or_create_active_icp_config
from b2b_core.models import AIEnrichment, IntentSignal, Lead
from intent_radar.rss_scanner import fetch_feed_signals
from intent_radar.scorer import score_intent_signal

VALID_PLATFORMS = {p.value for p in IntentSourcePlatform}


@dataclass
class RawSignalInput:
    source_platform: str
    external_id: str
    source_url: str
    title: str
    raw_text: str
    author_handle: str | None = None
    detected_at: dt.datetime | None = None


def _normalize_platform(value: str | None) -> str:
    upper = (value or "OTHER").strip().upper()
    return upper if upper in VALID_PLATFORMS else IntentSourcePlatform.OTHER.value


def _parse_dt(value: dt.datetime | str | None) -> dt.datetime:
    if isinstance(value, dt.datetime):
        return value if value.tzinfo else value.replace(tzinfo=dt.timezone.utc)
    if isinstance(value, str) and value.strip():
        try:
            parsed = dt.datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=dt.timezone.utc)
        except ValueError:
            pass
    return dt.datetime.now(dt.timezone.utc)


def ingest_intent_signals(db: Session, items: list[RawSignalInput | dict[str, Any]]) -> dict[str, Any]:
    """Deduplicate by (source_platform, external_id), score via AI/Mock, and persist to intent_signals."""
    from b2b_core import policy
    demo=policy.mode(db)[0]=="DEMO"
    if not demo:
        policy.sources(["buyer_intent"])
    cfg = get_or_create_active_icp_config(db)
    keywords = list(cfg.intent_keywords or [])

    inserted_signals: list[IntentSignal] = []
    skipped_duplicates = 0

    for item in items:
        if isinstance(item, RawSignalInput):
            platform = _normalize_platform(item.source_platform)
            ext_id = item.external_id.strip()
            source_url = item.source_url.strip()
            author_handle = item.author_handle.strip() if item.author_handle else None
            title = item.title.strip()
            raw_text = item.raw_text.strip()
            detected_at = _parse_dt(item.detected_at)
        else:
            platform = _normalize_platform(item.get("source_platform"))
            ext_id = str(item.get("external_id") or "").strip()
            source_url = str(item.get("source_url") or "").strip()
            author_handle = str(item.get("author_handle")).strip() if item.get("author_handle") else None
            title = str(item.get("title") or "").strip()
            raw_text = str(item.get("raw_text") or "").strip()
            detected_at = _parse_dt(item.get("detected_at"))

        if not ext_id or not source_url or not title:
            continue

        existing = db.execute(
            select(IntentSignal).where(
                IntentSignal.source_platform == platform,
                IntentSignal.external_id == ext_id,
            )
        ).scalar_one_or_none()
        if existing is not None:
            skipped_duplicates += 1
            continue

        scored = score_intent_signal(
            title=title,
            raw_text=raw_text or title,
            intent_keywords=keywords,
            product_summary=cfg.product_summary,
            target_industries=cfg.target_industries,
        )

        signal = IntentSignal(
            research_origin="SIMULATED" if demo else "LIVE",
            source_platform=platform,
            external_id=ext_id[:255],
            source_url=source_url[:1024],
            author_handle=author_handle[:160] if author_handle else None,
            title=title[:512],
            raw_text=raw_text or title,
            matched_keywords=scored.matched_keywords,
            ai_intent_score=scored.ai_intent_score,
            ai_pain_point=scored.ai_pain_point,
            suggested_angle=scored.suggested_angle,
            status=IntentSignalStatus.NEW.value,
            detected_at=detected_at,
        )
        db.add(signal)
        db.flush()
        inserted_signals.append(signal)

    db.commit()
    for s in inserted_signals:
        db.refresh(s)

    return {
        "received": len(items),
        "inserted": len(inserted_signals),
        "skipped_duplicates": skipped_duplicates,
        "signals": inserted_signals,
    }


def scan_intent_feed(
    db: Session,
    *,
    force_mock: bool | None = None,
    feed_urls: list[str] | None = None,
) -> dict[str, Any]:
    """Poll RSS feeds (or mock dataset) and ingest deduplicated, AI-scored signals."""
    from b2b_core import policy
    from b2b_core.config import get_settings
    if policy.mode(db)[0]=="DEMO":
        force_mock=True
    else:
        policy.sources(["buyer_intent"])
        policy.require(not force_mock and not get_settings().mock_intent_feed,"Real feed required")
    raw_posts = fetch_feed_signals(force_mock=force_mock, feed_urls=feed_urls)
    return ingest_intent_signals(db, raw_posts)


def _derive_company_name(signal: IntentSignal) -> str:
    if signal.author_handle:
        handle = re.sub(r"^u/", "", signal.author_handle.strip(), flags=re.IGNORECASE)
        pretty = re.sub(r"[_\-]+", " ", handle).strip()
        if pretty:
            return pretty.title()[:120]
    return f"{signal.source_platform.title()} Buyer — {signal.title[:60]}".strip()


def promote_signal_to_lead(db: Session, signal_id: uuid.UUID) -> tuple[IntentSignal, Lead]:
    """Promote an IntentSignal into a Lead (lead_source=INTENT_SIGNAL) with pre-populated AIEnrichment context."""
    signal = db.get(IntentSignal, signal_id)
    if signal is None:
        raise ValueError(f"IntentSignal {signal_id} not found")

    if signal.promoted_lead_id is not None:
        existing_lead = db.get(Lead, signal.promoted_lead_id)
        if existing_lead is not None:
            signal.status = IntentSignalStatus.PROMOTED.value
            db.commit()
            db.refresh(signal)
            db.refresh(existing_lead)
            return signal, existing_lead

    cfg = get_or_create_active_icp_config(db)
    company_name = _derive_company_name(signal)
    intent_level = (
        IntentLevel.HIGH_INTENT.value if signal.ai_intent_score >= 70 else IntentLevel.MEDIUM.value
    )
    passed_icp = signal.ai_intent_score >= cfg.min_score

    from b2b_core import policy
    demo=policy.mode(db)[0]=="DEMO"
    if not demo:
        policy.sources(["buyer_intent"])
        policy.require(signal.research_origin=="LIVE","Only live signals can be promoted here")
    lead = Lead(
        is_demo=demo,
        company_name=company_name,
        category=f"Intent Signal ({signal.source_platform})",
        source=f"intent_{signal.source_platform.lower()}",
        lead_source=LeadSource.INTENT_SIGNAL.value,
        status=LeadStatus.ENRICHED.value,
        intent_level=intent_level,
        icp_score=signal.ai_intent_score,
        icp_override=not passed_icp,  # Human intentionally promoted this signal
        notes=(
            f"[Intent Signal: {signal.source_platform}] {signal.title}\n"
            f"Author: {signal.author_handle or 'Unknown'}\n"
            f"Source URL: {signal.source_url}\n"
            f"Pain Point: {signal.ai_pain_point or ''}"
        ),
    )
    db.add(lead)
    db.flush()

    summary_md = (
        f"# Intent Signal Context ({signal.source_platform})\n"
        f"- **Post Title**: {signal.title}\n"
        f"- **Author**: {signal.author_handle or 'N/A'}\n"
        f"- **Source URL**: {signal.source_url}\n"
        f"- **Matched Keywords**: {', '.join(signal.matched_keywords or [])}\n"
        f"- **AI Pain Point**: {signal.ai_pain_point or 'N/A'}\n\n"
        f"## Original Post Excerpt\n{signal.raw_text[:2500]}"
    )

    enrichment = AIEnrichment(
        lead_id=lead.id,
        raw_markdown_summary=summary_md,
        crawled_urls=[signal.source_url],
        company_type=f"Active Buyer ({signal.source_platform})",
        main_products=list(signal.matched_keywords or []),
        icp_score=signal.ai_intent_score,
        icp_passed=True,
        icp_reason=f"Promoted from {signal.source_platform} intent signal (score {signal.ai_intent_score}/100): {signal.ai_pain_point or ''}",
        icp_breakdown={
            "industry_fit": min(40, int(signal.ai_intent_score * 0.4)),
            "business_model_fit": min(35, int(signal.ai_intent_score * 0.35)),
            "scale_signal": min(25, int(signal.ai_intent_score * 0.25)),
            "red_flags": [],
        },
        icebreaker=signal.suggested_angle,
        icebreaker_edited=False,
        llm_model="intent-radar-v2.2",
        raw_llm_json={
            "intent_signal_id": str(signal.id),
            "source_platform": signal.source_platform,
            "source_url": signal.source_url,
            "ai_pain_point": signal.ai_pain_point,
            "suggested_angle": signal.suggested_angle,
        },
    )
    db.add(enrichment)

    signal.status = IntentSignalStatus.PROMOTED.value
    signal.promoted_lead_id = lead.id
    db.commit()
    db.refresh(signal)
    db.refresh(lead)
    return signal, lead
