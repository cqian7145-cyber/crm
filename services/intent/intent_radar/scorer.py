"""AI buyer-intent scorer (0-100) with deterministic MOCK_LLM support."""

from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass
from typing import Any

import httpx

from b2b_core.config import get_settings

logger = logging.getLogger(__name__)

POSITIVE_BUYING_TERMS = (
    "looking for supplier",
    "looking for a direct",
    "need supplier",
    "reliable manufacturer",
    "private label",
    "oem factory",
    "wholesale",
    "moq",
    "distributor",
    "request quote",
    "rfq",
    "fob",
    "ddp",
    "bulk",
    "units",
    "lead time",
    "catalog",
    "sourcing call",
    "trial order",
)

NEGATIVE_NOISE_TERMS = (
    "personal blog",
    "home pour-over",
    "not buying",
    "casual blog",
    "weekend home",
    "sponsored advertisement",
    "seo hacks",
    "backlink",
    "affiliate review",
    "instagram reels",
    "zero hardware sourcing",
    "social media marketing tips",
)


@dataclass
class IntentScoreResult:
    ai_intent_score: int
    matched_keywords: list[str]
    ai_pain_point: str
    suggested_angle: str


def match_intent_keywords(title: str, raw_text: str, keywords: list[str]) -> list[str]:
    haystack = f"{title}\n{raw_text}".lower()
    matched: list[str] = []
    for kw in keywords:
        clean = kw.strip()
        if clean and clean.lower() in haystack and clean not in matched:
            matched.append(clean)
    return matched


def _deterministic_score(
    *,
    title: str,
    raw_text: str,
    intent_keywords: list[str],
    product_summary: str,
) -> IntentScoreResult:
    matched = match_intent_keywords(title, raw_text, intent_keywords)
    haystack = f"{title}\n{raw_text}".lower()

    neg_hits = [t for t in NEGATIVE_NOISE_TERMS if t in haystack]
    pos_hits = [t for t in POSITIVE_BUYING_TERMS if t in haystack]

    if neg_hits and len(pos_hits) <= 1:
        score = max(8, 22 - len(neg_hits) * 3)
        return IntentScoreResult(
            ai_intent_score=score,
            matched_keywords=matched,
            ai_pain_point="Low commercial sourcing intent — appears to be casual discussion, personal hobby, or promotional content.",
            suggested_angle="Skip outreach unless manual review confirms active B2B procurement.",
        )

    base = 35
    score = base + min(30, len(matched) * 14) + min(30, len(pos_hits) * 6)
    if re.search(r"\b(\d{2,4}\+?)\s*(units|pcs|pieces|sets)\b", haystack):
        score += 8
    score = max(0, min(98, score))

    # Extract concise pain point & tailored B2B opening angle
    if "lead time" in haystack or "weeks" in haystack:
        pain = "Experiencing slow distributor lead times and seeking a faster factory-direct supply partner."
    elif "private label" in haystack or "oem" in haystack:
        pain = "Needs OEM/private-label manufacturing with compliance certifications and flexible trial MOQ."
    elif "margin" in haystack or "middlemen" in haystack or "fob" in haystack or "ddp" in haystack:
        pain = "Looking to cut out middlemen for direct factory wholesale pricing, warranty, and spare-part support."
    elif score >= 50:
        pain = f"Actively evaluating B2B suppliers ({', '.join(matched[:3] or pos_hits[:3])})."
    else:
        pain = "Weak or ambiguous procurement signal; no clear bulk buying requirement detected."

    angle = (
        f"Saw your post regarding '{title[:72]}' — we are a direct factory supplier "
        f"({product_summary[:110].rstrip('.')}) with flexible 50-unit mixed-SKU trial orders and 15-25 day delivery. "
        "Happy to share our wholesale spec sheet or jump on a 15-min sourcing call."
        if score >= 50
        else "Low priority signal — monitor only; do not prioritize for cold outreach."
    )

    return IntentScoreResult(
        ai_intent_score=score,
        matched_keywords=matched,
        ai_pain_point=pain,
        suggested_angle=angle,
    )


def score_intent_signal(
    *,
    title: str,
    raw_text: str,
    intent_keywords: list[str],
    product_summary: str,
    target_industries: str = "",
) -> IntentScoreResult:
    """Score a community post 0-100 for active B2B buying intent using LLM or deterministic mock."""
    settings = get_settings()
    env_mock = os.getenv("MOCK_LLM")
    use_mock = env_mock.lower() in ("true", "1", "yes") if env_mock is not None else settings.mock_llm
    api_key = (os.getenv("LLM_API_KEY") or settings.llm_api_key or "").strip()

    if use_mock or not api_key or api_key == "your_llm_api_key_here":
        return _deterministic_score(
            title=title,
            raw_text=raw_text,
            intent_keywords=intent_keywords,
            product_summary=product_summary,
        )

    matched = match_intent_keywords(title, raw_text, intent_keywords)
    system_prompt = (
        "You are a senior cross-border B2B sourcing analyst. Evaluate whether the community post represents "
        "a genuine B2B buyer actively looking for suppliers/manufacturers/wholesalers matching our product offering. "
        "Return strict JSON: "
        '{"ai_intent_score": <int 0-100>, "ai_pain_point": "<1-2 sentence buyer pain point>", '
        '"suggested_angle": "<concise 2-sentence outreach opener referencing their post>"}'
    )
    user_prompt = (
        f"Our product summary: {product_summary}\n"
        f"Target industries: {target_industries}\n"
        f"Tracked intent keywords: {', '.join(intent_keywords)}\n"
        f"Matched keywords: {', '.join(matched)}\n\n"
        f"Post title: {title}\n"
        f"Post body:\n{raw_text[:2500]}"
    )

    try:
        with httpx.Client(timeout=25.0) as client:
            resp = client.post(
                f"{settings.resolved_llm_base_url}/chat/completions",
                headers={"Authorization": f"Bearer {api_key}"},
                json={
                    "model": os.getenv("LLM_MODEL") or settings.llm_model,
                    "temperature": 0.2,
                    "response_format": {"type": "json_object"},
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                },
            )
            resp.raise_for_status()
            content = resp.json()["choices"][0]["message"]["content"]
            parsed: dict[str, Any] = json.loads(content)
            score = max(0, min(100, int(parsed.get("ai_intent_score", 0))))
            return IntentScoreResult(
                ai_intent_score=score,
                matched_keywords=matched,
                ai_pain_point=str(parsed.get("ai_pain_point") or "").strip()[:1000],
                suggested_angle=str(parsed.get("suggested_angle") or "").strip()[:1500],
            )
    except Exception as exc:
        logger.warning("LLM intent scoring failed (%s); falling back to deterministic scorer.", exc)
        return _deterministic_score(
            title=title,
            raw_text=raw_text,
            intent_keywords=intent_keywords,
            product_summary=product_summary,
        )
