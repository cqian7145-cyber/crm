"""Plain-text cold email template renderer supporting {{icebreaker}} and {{survey_link}}."""

from __future__ import annotations

import os
from urllib.parse import urlencode, urlparse, urlunparse, parse_qsl

from b2b_core.config import get_settings
from b2b_core.models import AIEnrichment, EmailSequence, Lead, LeadContact


def build_survey_link(lead_id: str, survey_base_url: str | None = None) -> str:
    base = (
        survey_base_url
        or os.getenv("TYPEBOT_SURVEY_BASE_URL")
        or get_settings().typebot_survey_base_url
    ).strip()
    parsed = urlparse(base)
    params = dict(parse_qsl(parsed.query))
    params["lead_id"] = str(lead_id)
    return urlunparse(parsed._replace(query=urlencode(params)))


def _resolve_contact_first_name(contact: LeadContact | None) -> str:
    if contact is None:
        return "there"
    if contact.first_name and contact.first_name.strip():
        return contact.first_name.strip()
    if contact.full_name and contact.full_name.strip():
        return contact.full_name.strip().split()[0]
    return "there"


def render_template(
    template: str,
    lead: Lead,
    enrichment: AIEnrichment | None = None,
    sequence: EmailSequence | None = None,
    contact: LeadContact | None = None,
) -> str:
    survey_link = build_survey_link(
        str(lead.id),
        sequence.survey_base_url if sequence and sequence.survey_base_url else None,
    )
    icebreaker = (
        (enrichment.icebreaker if enrichment and enrichment.icebreaker else "")
        or f"Came across {lead.company_name} and wanted to connect regarding wholesale supply."
    )
    main_products = (
        ", ".join(enrichment.main_products)
        if enrichment and enrichment.main_products
        else (lead.category or "your product line")
    )
    contact_first_name = _resolve_contact_first_name(contact)
    contact_title = (contact.job_title or "").strip() if contact is not None else ""
    replacements = {
        "{{company_name}}": lead.company_name,
        "{{icebreaker}}": icebreaker,
        "{{survey_link}}": survey_link,
        "{{main_products}}": main_products,
        "{{city}}": lead.city or "",
        "{{country}}": lead.country or "",
        "{{contact_first_name}}": contact_first_name,
        "{{contact_title}}": contact_title,
    }
    rendered = template
    for key, val in replacements.items():
        rendered = rendered.replace(key, val)
    return rendered
