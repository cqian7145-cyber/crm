"""OpenAI-compatible LLM ICP 0-100 scorer & conditional B2B icebreaker generator."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from typing import Any

from openai import OpenAI

from b2b_core.config import get_settings
from b2b_core.models import ICPConfig

SYSTEM_PROMPT = """You are a senior cross-border B2B ICP qualification analyst and outbound copywriter.
You will receive our ICP configuration (our product summary, target industries, disqualify keywords, and minimum score threshold) along with a prospect's cleaned website Markdown.

Return ONLY a valid JSON object with exact keys:
{
  "company_type": "short classification e.g. Regional Distributor / Offline Retailer / Personal Blog",
  "main_products": ["product 1", "product 2"],
  "icp_score": 85,
  "icp_reason": "One concise sentence explaining why this prospect fits or fails our ICP.",
  "icp_breakdown": {
    "industry_fit": 30,
    "business_model_fit": 30,
    "scale_signal": 25,
    "red_flags": []
  },
  "icebreaker": "One concise (<45 words) personalized B2B opening line ONLY if icp_score >= min_score, else empty string \"\"."
}
Rules:
- icp_score MUST be an integer from 0 to 100.
- industry_fit (0-35) + business_model_fit (0-35) + scale_signal (0-30) should sum approximately to icp_score minus red-flag penalties.
- If icp_score < min_score, set "icebreaker" to "" to save tokens.
- Never wrap JSON in markdown fences."""


HIGH_FIT_KEYWORDS = (
    "auto",
    "automotive",
    "wholesale",
    "distributor",
    "distribution",
    "supplier",
    "solar",
    "inverter",
    "roaster",
    "coffee",
    "pet",
    "boutique",
    "retail",
    "commercial",
    "oem",
    "equipment",
    "dealer",
    "installer",
    "b2b",
)

LOW_FIT_KEYWORDS = (
    "blog",
    "personal",
    "unrelated",
    "journal",
    "diary",
    "charity",
    "non-profit",
    "nonprofit",
    "government",
    "student",
    "freelancer",
    "hobby",
    "affiliate",
    "news portal",
)


@dataclass
class IcebreakerOutput:
    company_type: str
    main_products: list[str]
    icp_score: int
    icp_passed: bool
    icp_reason: str
    icp_breakdown: dict[str, Any]
    icebreaker: str
    llm_model: str
    raw_json: dict[str, Any]


def _extract_json_object(raw_text: str) -> dict[str, Any]:
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end != -1 and end > start:
        cleaned = cleaned[start : end + 1]
    return json.loads(cleaned)


def _normalize_products(raw_products: Any) -> list[str]:
    if isinstance(raw_products, list):
        return [str(p).strip() for p in raw_products if str(p).strip()][:8]
    if isinstance(raw_products, str):
        return [p.strip() for p in re.split(r"[,;|\n]+", raw_products) if p.strip()][:8]
    return []


def _clamp_score(val: Any, fallback: int = 50) -> int:
    try:
        n = int(round(float(val)))
    except (TypeError, ValueError):
        n = fallback
    return max(0, min(100, n))


def _generate_mock_icp_and_icebreaker(
    company_name: str,
    category: str | None,
    markdown: str,
    website_url: str = "",
    min_score: int = 75,
    disqualify_keywords: str = "",
) -> IcebreakerOutput:
    haystack = f"{website_url} {company_name} {category or ''} {markdown}".lower()

    extra_disq = [
        kw.strip().lower()
        for kw in re.split(r"[,;\n]+", disqualify_keywords or "")
        if kw.strip()
    ]
    matched_red_flags = sorted(
        {kw for kw in (*LOW_FIT_KEYWORDS, *extra_disq) if kw and kw in haystack}
    )

    if matched_red_flags:
        score = 35
        passed = score >= min_score
        company_type = "Personal / Non-B2B Site"
        products = ["Unrelated Content"]
        reason = f"Disqualified: matched non-ICP signals ({', '.join(matched_red_flags[:3])})."
        breakdown = {
            "industry_fit": 10,
            "business_model_fit": 10,
            "scale_signal": 15,
            "red_flags": matched_red_flags[:5],
        }
        icebreaker = ""
    else:
        matched_high = [kw for kw in HIGH_FIT_KEYWORDS if kw in haystack]
        if matched_high:
            score = 88 if any(k in haystack for k in ("distributor", "wholesale", "auto", "supplier")) else 84
            if "distributor" in haystack or "wholesale" in haystack or (category and "wholesaler" in category.lower()):
                company_type = "Regional Distributor"
            elif "retail" in haystack or "store" in haystack or "boutique" in haystack:
                company_type = "Offline Retail Store"
            elif "auto" in haystack:
                company_type = "Automotive Parts Dealer"
            else:
                company_type = category or "Commercial B2B Buyer"

            if "solar" in haystack or "inverter" in haystack:
                products = ["Commercial Solar Panels", "Hybrid Inverters", "Energy Storage Kits"]
            elif "pet" in haystack or "boutique" in haystack:
                products = ["Premium Pet Accessories", "Natural Pet Nutrition", "Grooming Supplies"]
            elif "coffee" in haystack or "roaster" in haystack:
                products = ["Specialty Roasted Beans", "Commercial Espresso Supplies", "Wholesale Packaging"]
            elif "auto" in haystack:
                products = ["Aftermarket Auto Parts", "Commercial Fleet Accessories"]
            else:
                products = [category or "Commercial B2B Products", "Wholesale Supply Lines"]

            passed = score >= min_score
            reason = (
                f"Strong B2B ICP fit: {company_type} with clear wholesale/commercial demand ({', '.join(matched_high[:3])})."
            )
            breakdown = {
                "industry_fit": 32,
                "business_model_fit": 31,
                "scale_signal": score - 63,
                "red_flags": [],
            }
            icebreaker = (
                f"Came across {company_name} while researching {company_type.lower()} partners — "
                f"your focus on {products[0]} stood out, especially for steady wholesale replenishment."
                if passed
                else ""
            )
        else:
            score = 60
            passed = score >= min_score
            company_type = category or "General Local Business"
            products = [category or "General Services"]
            reason = "Insufficient B2B wholesale or product-fit signals on website."
            breakdown = {
                "industry_fit": 20,
                "business_model_fit": 20,
                "scale_signal": 20,
                "red_flags": ["weak_b2b_signal"],
            }
            icebreaker = (
                f"Came across {company_name} and wanted to explore potential B2B supply collaboration."
                if passed
                else ""
            )

    raw = {
        "company_type": company_type,
        "main_products": products,
        "icp_score": score,
        "icp_passed": passed,
        "icp_reason": reason,
        "icp_breakdown": breakdown,
        "icebreaker": icebreaker,
    }
    return IcebreakerOutput(
        company_type=company_type,
        main_products=products,
        icp_score=score,
        icp_passed=passed,
        icp_reason=reason,
        icp_breakdown=breakdown,
        icebreaker=icebreaker,
        llm_model="mock-llm",
        raw_json=raw,
    )


def generate_icebreaker(
    company_name: str,
    website_markdown: str,
    category: str | None = None,
    mock_llm: bool | None = None,
    website_url: str = "",
    icp_config: ICPConfig | None = None,
) -> IcebreakerOutput:
    """Score prospect 0-100 against active ICP config and generate icebreaker only if score >= min_score."""
    settings = get_settings()
    env_mock = os.getenv("MOCK_LLM")
    use_mock = (
        mock_llm
        if mock_llm is not None
        else (env_mock.lower() in ("true", "1", "yes") if env_mock is not None else settings.mock_llm)
    )

    min_score = icp_config.min_score if icp_config is not None else 75
    disqualify_kw = icp_config.disqualify_keywords if icp_config is not None else ""

    api_key = os.getenv("LLM_API_KEY") or settings.llm_api_key
    base_url = (os.getenv("LLM_BASE_URL") or os.getenv("LLM_API_BASE") or settings.resolved_llm_base_url).rstrip("/")
    model = os.getenv("LLM_MODEL") or settings.llm_model

    if use_mock or not api_key or api_key == "your_llm_api_key_here":
        return _generate_mock_icp_and_icebreaker(
            company_name=company_name,
            category=category,
            markdown=website_markdown,
            website_url=website_url,
            min_score=min_score,
            disqualify_keywords=disqualify_kw,
        )

    client = OpenAI(api_key=api_key, base_url=base_url)
    icp_block = (
        f"Our Product & Value Prop: {icp_config.product_summary}\n"
        f"Target Industries: {icp_config.target_industries}\n"
        f"Disqualify Keywords: {icp_config.disqualify_keywords}\n"
        f"Minimum Pass Score: {min_score}\n"
        if icp_config is not None
        else f"Minimum Pass Score: {min_score}\n"
    )
    user_prompt = (
        f"{icp_block}\n"
        f"Company Name: {company_name}\n"
        f"Website URL: {website_url}\n"
        f"Category: {category or 'Unknown'}\n"
        f"Website Markdown:\n{website_markdown[:6000]}"
    )

    completion = client.chat.completions.create(
        model=model,
        temperature=0.2,
        response_format={"type": "json_object"},
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
    )
    content = completion.choices[0].message.content or "{}"
    parsed = _extract_json_object(content)

    icp_score = _clamp_score(parsed.get("icp_score"), fallback=50)
    icp_passed = icp_score >= min_score
    company_type = str(parsed.get("company_type") or category or "B2B Prospect").strip()
    main_products = _normalize_products(parsed.get("main_products"))
    icp_reason = str(parsed.get("icp_reason") or "").strip() or (
        "Passed ICP threshold." if icp_passed else f"Scored {icp_score} below threshold {min_score}."
    )
    raw_breakdown = parsed.get("icp_breakdown") if isinstance(parsed.get("icp_breakdown"), dict) else {}
    icp_breakdown = {
        "industry_fit": _clamp_score(raw_breakdown.get("industry_fit"), fallback=min(35, icp_score // 3)),
        "business_model_fit": _clamp_score(raw_breakdown.get("business_model_fit"), fallback=min(35, icp_score // 3)),
        "scale_signal": _clamp_score(raw_breakdown.get("scale_signal"), fallback=min(30, icp_score // 3)),
        "red_flags": list(raw_breakdown.get("red_flags") or []),
    }
    # Token protection: never keep an icebreaker when prospect failed ICP gate
    icebreaker = str(parsed.get("icebreaker") or "").strip() if icp_passed else ""

    return IcebreakerOutput(
        company_type=company_type,
        main_products=main_products,
        icp_score=icp_score,
        icp_passed=icp_passed,
        icp_reason=icp_reason,
        icp_breakdown=icp_breakdown,
        icebreaker=icebreaker,
        llm_model=model,
        raw_json={
            "company_type": company_type,
            "main_products": main_products,
            "icp_score": icp_score,
            "icp_passed": icp_passed,
            "icp_reason": icp_reason,
            "icp_breakdown": icp_breakdown,
            "icebreaker": icebreaker,
        },
    )
