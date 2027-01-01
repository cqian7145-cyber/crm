"""V2.1 Cross-Channel WhatsApp Orchestrator, Anti-Ban Dispatch Worker & Inbound Webhook State Machine."""

from __future__ import annotations

import datetime as dt
import hashlib
import logging
import os
import random
import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import asc, desc, select
from sqlalchemy.orm import Session, selectinload

from b2b_core import policy
from b2b_core.config import get_settings
from b2b_core.enums import (
    DraftStatus,
    EmailLogStatus,
    EmailVerificationStatus,
    IntentLevel,
    LeadStatus,
    ReplyCategory,
    SuppressionReason,
    WADirection,
    WAInstanceStatus,
    WAMessageStatus,
    WAStatus,
    WATriggerType,
)
from b2b_core.icp_defaults import get_or_create_active_icp_config
from b2b_core.models import (
    AIEnrichment,
    EmailLog,
    Lead,
    WAInstance,
    WAMessage,
)
from mailer.guards import check_icp_gate
from mailer.renderer import build_survey_link
from mailer.reply_ai import classify_and_draft_reply
from wa_channel.guards import (
    cancel_all_channels_pending_for_lead,
    is_phone_or_lead_suppressed,
    is_within_wa_sending_window,
    record_wa_send_error,
    rollover_wa_instance_counters_if_needed,
    suppress_lead_all_channels,
)
from wa_channel.phone import (
    build_wa_me_link,
    e164_to_remote_jid,
    normalize_phone_e164,
    remote_jid_to_e164,
)
from wa_channel.provider import WAProvider, get_wa_provider

logger = logging.getLogger(__name__)

WA_STOP_KEYWORDS = (
    "stop",
    "unsubscribe",
    "opt out",
    "opt-out",
    "别发了",
    "退订",
    "不要再发",
    "remove me",
)


@dataclass
class WADispatchOutcome:
    message_id: str
    status: str
    detail: str
    instance_name: str | None = None
    external_message_id: str | None = None


def is_wa_dry_run(dry_run: bool | None = None) -> bool:
    if dry_run is not None:
        return dry_run
    env_val = os.getenv("WA_DRY_RUN")
    if env_val is not None:
        return env_val.lower() in ("true", "1", "yes")
    return get_settings().wa_dry_run


def compute_wa_random_delay_seconds() -> int:
    settings = get_settings()
    low = int(os.getenv("WA_MIN_DELAY_SECONDS") or settings.wa_min_delay_seconds)
    high = int(os.getenv("WA_MAX_DELAY_SECONDS") or settings.wa_max_delay_seconds)
    return random.randint(min(low, high), max(low, high))


def render_wa_template(
    template: str,
    lead: Lead,
    enrichment: AIEnrichment | None = None,
    email_subject: str | None = None,
) -> str:
    survey_link = build_survey_link(str(lead.id))
    icebreaker = (
        enrichment.icebreaker if enrichment and enrichment.icebreaker else ""
    ) or f"Saw {lead.company_name}'s work and wanted to connect on wholesale supply."
    main_products = (
        ", ".join(enrichment.main_products)
        if enrichment and enrichment.main_products
        else (lead.category or "commercial products")
    )
    replacements = {
        "{{company_name}}": lead.company_name,
        "{{icebreaker}}": icebreaker,
        "{{survey_link}}": survey_link,
        "{{main_products}}": main_products,
        "{{email_subject}}": email_subject
        or f"Wholesale inquiry for {lead.company_name}",
    }
    text = template
    for k, v in replacements.items():
        text = text.replace(k, v)
    return text.strip()


def pick_active_wa_instance(
    db: Session, min_spacing_seconds: int = 0
) -> WAInstance | None:
    """Select least-recently-used CONNECTED WA instance under daily_limit (default 20)."""
    instances = (
        db.execute(
            select(WAInstance)
            .where(WAInstance.status == WAInstanceStatus.CONNECTED.value)
            .order_by(
                asc(WAInstance.last_sent_at).nulls_first(), asc(WAInstance.sent_today)
            )
        )
        .scalars()
        .all()
    )

    now = dt.datetime.now(dt.timezone.utc)
    today = dt.date.today()

    for inst in instances:
        rollover_wa_instance_counters_if_needed(inst, today=today)
        if inst.sent_today >= inst.daily_limit:
            continue
        if min_spacing_seconds > 0 and inst.last_sent_at is not None:
            if (now - inst.last_sent_at).total_seconds() < min_spacing_seconds:
                continue
        return inst
    return None


def check_and_normalize_lead_wa(
    db: Session,
    lead: Lead,
    provider: WAProvider | None = None,
    instance_name: str | None = None,
) -> dict[str, object]:
    """Normalize lead.phone -> E.164 and verify WhatsApp registration ('先验号、后发信')."""
    e164 = lead.phone_e164 or normalize_phone_e164(
        lead.phone,
        country=lead.country,
        timezone=lead.timezone,
        address=lead.address,
    )
    now = dt.datetime.now(dt.timezone.utc)
    if not e164:
        lead.wa_status = WAStatus.NOT_ON_WHATSAPP.value
        lead.wa_checked_at = now
        db.commit()
        return {
            "lead_id": str(lead.id),
            "phone_e164": None,
            "wa_status": lead.wa_status,
            "exists": False,
            "wa_me_link": None,
            "reason": "unparseable_or_missing_phone",
        }

    lead.phone_e164 = e164
    inst_name = instance_name
    if not inst_name:
        inst = (
            db.execute(select(WAInstance).order_by(WAInstance.created_at.asc()))
            .scalars()
            .first()
        )
        inst_name = inst.instance_name if inst else "default-wa"

    wa_provider = provider or get_wa_provider()
    from wa_channel.provider import EvolutionProvider

    if isinstance(wa_provider, EvolutionProvider):
        policy.external(db, "wa", lead, e164)
        policy.sources(["wa_lookup"])
    check = wa_provider.check_whatsapp_number(inst_name, e164)
    lead.wa_checked_at = now
    if check.exists:
        if lead.wa_status in (WAStatus.UNKNOWN.value, WAStatus.NOT_ON_WHATSAPP.value):
            lead.wa_status = WAStatus.VALID.value
    else:
        lead.wa_status = WAStatus.NOT_ON_WHATSAPP.value

    db.commit()
    db.refresh(lead)

    enrichment = db.execute(
        select(AIEnrichment).where(AIEnrichment.lead_id == lead.id)
    ).scalar_one_or_none()
    icp_cfg = get_or_create_active_icp_config(db)
    prefill = render_wa_template(icp_cfg.wa_fallback_template, lead, enrichment)
    return {
        "lead_id": str(lead.id),
        "phone_e164": lead.phone_e164,
        "wa_status": lead.wa_status,
        "exists": check.exists,
        "mocked": check.mocked,
        "wa_me_link": build_wa_me_link(e164, prefill)
        if check.exists
        else build_wa_me_link(e164),
    }


def _lead_has_valid_non_catchall_email(lead: Lead) -> bool:
    return any(
        ev.status == EmailVerificationStatus.VALID.value
        and not ev.is_catch_all
        and not ev.is_disposable
        for ev in lead.email_verifications
    )


def _lead_already_has_outbound_wa(db: Session, lead_id: uuid.UUID) -> bool:
    existing = db.execute(
        select(WAMessage.id).where(
            WAMessage.lead_id == lead_id,
            WAMessage.direction == WADirection.OUTBOUND.value,
            WAMessage.status.in_(
                [WAMessageStatus.PENDING.value, WAMessageStatus.SENT.value]
            ),
        )
    ).first()
    return existing is not None


def orchestrate_wa_queue(
    db: Session,
    provider: WAProvider | None = None,
    now_utc: dt.datetime | None = None,
) -> dict[str, object]:
    """Run Rule A (EMAIL_FALLBACK) and Rule B (EMAIL_FOLLOWUP) to populate pending wa_messages."""
    policy.check_queue(db)
    icp_cfg = get_or_create_active_icp_config(db)
    now = now_utc or dt.datetime.now(dt.timezone.utc)
    wa_provider = provider or get_wa_provider()

    fallback_queued: list[str] = []
    followup_queued: list[str] = []
    skipped: list[dict[str, str]] = []
    offset_seconds = 0

    leads = (
        db.execute(
            select(Lead)
            .options(
                selectinload(Lead.email_verifications),
                selectinload(Lead.ai_enrichment),
                selectinload(Lead.email_logs),
            )
            .where(
                Lead.status.notin_(
                    [
                        LeadStatus.REPLIED.value,
                        LeadStatus.SURVEYED.value,
                        LeadStatus.DISQUALIFIED.value,
                        LeadStatus.LOW_FIT.value,
                    ]
                )
            )
        )
        .scalars()
        .all()
    )

    for lead in leads:
        if not lead.phone and not lead.phone_e164:
            continue
        if lead.wa_status in (
            WAStatus.NOT_ON_WHATSAPP.value,
            WAStatus.OPTED_OUT.value,
            WAStatus.REPLIED.value,
        ):
            continue
        if _lead_already_has_outbound_wa(db, lead.id):
            continue

        # ICP hard gate applies identically across channels
        icp_ok, icp_reason = check_icp_gate(db, lead)
        if not icp_ok:
            skipped.append({"lead_id": str(lead.id), "reason": icp_reason})
            continue

        # Ensure E.164 normalized before checking suppression
        if not lead.phone_e164 and lead.phone:
            lead.phone_e164 = normalize_phone_e164(
                lead.phone,
                country=lead.country,
                timezone=lead.timezone,
                address=lead.address,
            )
            db.flush()
        if not lead.phone_e164:
            skipped.append({"lead_id": str(lead.id), "reason": "invalid_phone"})
            continue

        suppressed, sup_reason = is_phone_or_lead_suppressed(db, lead, lead.phone_e164)
        if suppressed:
            skipped.append(
                {"lead_id": str(lead.id), "reason": sup_reason or "suppressed"}
            )
            continue

        has_valid_email = _lead_has_valid_non_catchall_email(lead)

        # Rule A: Missing / invalid / catch-all-only email -> EMAIL_FALLBACK
        if icp_cfg.wa_fallback_enabled and not has_valid_email:
            if lead.wa_status == WAStatus.UNKNOWN.value:
                chk = check_and_normalize_lead_wa(db, lead, provider=wa_provider)
                if not chk["exists"]:
                    skipped.append(
                        {"lead_id": str(lead.id), "reason": "not_on_whatsapp"}
                    )
                    continue

            body = render_wa_template(
                icp_cfg.wa_fallback_template, lead, lead.ai_enrichment
            )
            msg = WAMessage(
                lead_id=lead.id,
                direction=WADirection.OUTBOUND.value,
                trigger_type=WATriggerType.EMAIL_FALLBACK.value,
                remote_jid=e164_to_remote_jid(lead.phone_e164),
                body_text=body,
                status=WAMessageStatus.PENDING.value,
                scheduled_at=now + dt.timedelta(seconds=offset_seconds),
            )
            db.add(msg)
            db.flush()
            fallback_queued.append(str(msg.id))
            offset_seconds += compute_wa_random_delay_seconds()
            continue

        # Rule B: Step 1 email SENT >= N days ago, still CONTACTED, not snoozed -> EMAIL_FOLLOWUP
        if icp_cfg.wa_followup_enabled and lead.status == LeadStatus.CONTACTED.value:
            if lead.snooze_until is not None and lead.snooze_until > now:
                skipped.append({"lead_id": str(lead.id), "reason": "snoozed_ooo"})
                continue

            cutoff = now - dt.timedelta(days=icp_cfg.wa_followup_delay_days)
            step1_sent = [
                el
                for el in lead.email_logs
                if el.step_number == 1
                and el.status == EmailLogStatus.SENT.value
                and el.sent_at is not None
                and el.sent_at <= cutoff
            ]
            if not step1_sent:
                continue

            if lead.wa_status == WAStatus.UNKNOWN.value:
                chk = check_and_normalize_lead_wa(db, lead, provider=wa_provider)
                if not chk["exists"]:
                    skipped.append(
                        {"lead_id": str(lead.id), "reason": "not_on_whatsapp"}
                    )
                    continue

            latest_step1 = sorted(step1_sent, key=lambda x: x.sent_at, reverse=True)[0]
            body = render_wa_template(
                icp_cfg.wa_followup_template,
                lead,
                lead.ai_enrichment,
                email_subject=latest_step1.subject,
            )
            msg = WAMessage(
                lead_id=lead.id,
                direction=WADirection.OUTBOUND.value,
                trigger_type=WATriggerType.EMAIL_FOLLOWUP.value,
                remote_jid=e164_to_remote_jid(lead.phone_e164),
                body_text=body,
                status=WAMessageStatus.PENDING.value,
                scheduled_at=now + dt.timedelta(seconds=offset_seconds),
            )
            db.add(msg)
            db.flush()
            followup_queued.append(str(msg.id))
            offset_seconds += compute_wa_random_delay_seconds()

    db.commit()
    return {
        "fallback_queued": len(fallback_queued),
        "followup_queued": len(followup_queued),
        "fallback_message_ids": fallback_queued,
        "followup_message_ids": followup_queued,
        "skipped": skipped,
    }


def send_single_wa_message(
    db: Session,
    msg: WAMessage,
    dry_run: bool | None = None,
    ignore_timezone_window: bool | None = None,
    enforce_spacing: bool = False,
    provider: WAProvider | None = None,
) -> WADispatchOutcome:
    """Execute all anti-ban guards and send one PENDING outbound WA message."""
    policy.require(msg.status == "PENDING", "Operation no longer pending")
    policy.check_queue(db)
    lead = db.get(Lead, msg.lead_id)
    if lead is None:
        msg.status = WAMessageStatus.CANCELLED.value
        msg.error_message = "Lead missing"
        db.commit()
        return WADispatchOutcome(str(msg.id), msg.status, "lead_missing")

    # Stop if lead already replied, surveyed, or disqualified
    if lead.status in (
        LeadStatus.REPLIED.value,
        LeadStatus.SURVEYED.value,
        LeadStatus.DISQUALIFIED.value,
    ):
        msg.status = WAMessageStatus.CANCELLED.value
        msg.error_message = f"Auto-cancelled: lead status is {lead.status}"
        db.commit()
        return WADispatchOutcome(
            str(msg.id), msg.status, f"lead_already_{lead.status.lower()}"
        )

    # ICP hard gate
    icp_ok, icp_reason = check_icp_gate(db, lead)
    if not icp_ok:
        msg.status = WAMessageStatus.CANCELLED.value
        msg.error_message = f"Blocked by ICP gate ({icp_reason})"
        db.commit()
        return WADispatchOutcome(str(msg.id), msg.status, icp_reason)

    # Cross-channel suppression check (email + domain + E.164 phone)
    target_phone = lead.phone_e164 or remote_jid_to_e164(msg.remote_jid)
    suppressed, sup_reason = is_phone_or_lead_suppressed(db, lead, target_phone)
    if suppressed:
        msg.status = WAMessageStatus.CANCELLED.value
        msg.error_message = f"Blocked by suppression_list ({sup_reason})"
        db.commit()
        return WADispatchOutcome(str(msg.id), msg.status, sup_reason or "suppressed")

    # OOO snooze check
    now = dt.datetime.now(dt.timezone.utc)
    if lead.snooze_until is not None and lead.snooze_until > now:
        return WADispatchOutcome(
            str(msg.id),
            msg.status,
            f"deferred:snoozed_until:{lead.snooze_until.isoformat()}",
        )

    # Verify registration before first outbound ("先验号、后发信")
    wa_provider = provider or get_wa_provider()
    if lead.wa_status == WAStatus.UNKNOWN.value:
        chk = check_and_normalize_lead_wa(db, lead, provider=wa_provider)
        if not chk["exists"]:
            msg.status = WAMessageStatus.CANCELLED.value
            msg.error_message = "Recipient phone is NOT_ON_WHATSAPP"
            db.commit()
            return WADispatchOutcome(str(msg.id), msg.status, "not_on_whatsapp")
    elif lead.wa_status in (WAStatus.NOT_ON_WHATSAPP.value, WAStatus.OPTED_OUT.value):
        msg.status = WAMessageStatus.CANCELLED.value
        msg.error_message = f"Blocked because wa_status={lead.wa_status}"
        db.commit()
        return WADispatchOutcome(
            str(msg.id), msg.status, f"blocked:{lead.wa_status.lower()}"
        )

    # Recipient local weekday 09:00-18:00 window
    in_window, win_reason = is_within_wa_sending_window(
        lead.timezone, now_utc=now, ignore_window=ignore_timezone_window
    )
    if not in_window:
        return WADispatchOutcome(str(msg.id), msg.status, f"deferred:{win_reason}")

    # Pick CONNECTED WA instance under daily_limit
    min_spacing = get_settings().wa_min_delay_seconds if enforce_spacing else 0
    instance = pick_active_wa_instance(db, min_spacing_seconds=min_spacing)
    if instance is None:
        return WADispatchOutcome(str(msg.id), msg.status, "no_available_wa_instance")

    policy.lock_row(db, msg, "PENDING")
    policy.check_queue(db)
    use_dry_run = (
        is_wa_dry_run(dry_run) or is_wa_dry_run(None) or get_settings().mock_wa
    )
    msg.wa_instance_id = instance.id
    db.flush()

    if use_dry_run:
        policy.require(policy.mode(db)[0] == "DEMO", "Simulation restricted to DEMO")
        msg.status = "SIMULATED"
        db.commit()
        return WADispatchOutcome(str(msg.id), msg.status, "simulation")
    approve = (lead, "wa", target_phone, msg.body_text)
    policy.allow_delivery(db, *approve)
    operation = policy.key("wa", msg.id)
    msg.status = "UNKNOWN"
    policy.hold_capacity(db, instance, min_spacing)
    policy.claim(db, operation, "wa")
    policy.allow_delivery(db, *approve)
    try:
        res = wa_provider.send_text_message(
            instance_name=instance.instance_name,
            phone_e164=target_phone,
            body_text=msg.body_text,
            api_base_url=instance.api_base_url,
        )
        policy.require(not res.mocked, "Unexpected simulated provider")
        ext_id = res.external_message_id
        policy.finish(db, operation, "CONFIRMED")
        msg.status = WAMessageStatus.SENT.value
        msg.sent_at = dt.datetime.now(dt.timezone.utc)
        msg.external_message_id = ext_id
        msg.error_message = None
        policy.delivered(db, instance)

        lead.wa_status = WAStatus.CONTACTED.value
        if lead.status in (
            LeadStatus.SCRAPED.value,
            LeadStatus.ENRICHED.value,
            LeadStatus.VERIFIED.value,
        ):
            lead.status = LeadStatus.CONTACTED.value

        db.commit()
        return WADispatchOutcome(
            message_id=str(msg.id),
            status=WAMessageStatus.SENT.value,
            detail="wa_dry_run_sent" if use_dry_run else "wa_sent",
            instance_name=instance.instance_name,
            external_message_id=ext_id,
        )
    except Exception as exc:  # noqa: BLE001
        err_str = type(exc).__name__
        disconnected = "disconnect" in err_str.lower() or "closed" in err_str.lower()
        msg.status = "UNKNOWN"
        msg.error_message = err_str[:1000]
        db.refresh(instance, with_for_update=True)
        tripped = record_wa_send_error(instance, err_str, disconnected=disconnected)
        db.commit()
        return WADispatchOutcome(
            message_id=str(msg.id),
            status="UNKNOWN",
            detail="wa_circuit_breaker_tripped"
            if tripped
            else f"wa_send_error:{err_str}",
            instance_name=instance.instance_name,
        )


def run_wa_dispatch_cycle(
    db: Session,
    max_batch: int = 10,
    dry_run: bool | None = None,
    ignore_timezone_window: bool | None = None,
    enforce_spacing: bool = False,
    provider: WAProvider | None = None,
) -> list[WADispatchOutcome]:
    now = dt.datetime.now(dt.timezone.utc)
    due = (
        db.execute(
            select(WAMessage)
            .where(
                WAMessage.direction == WADirection.OUTBOUND.value,
                WAMessage.status == WAMessageStatus.PENDING.value,
                WAMessage.scheduled_at <= now,
            )
            .order_by(asc(WAMessage.scheduled_at))
            .limit(max_batch)
        )
        .scalars()
        .all()
    )

    results = []
    for msg in due:
        try:
            results.append(
                send_single_wa_message(
                    db, msg, dry_run, ignore_timezone_window, enforce_spacing, provider
                )
            )
        except policy.PolicyDenied:
            db.rollback()
    return results


def _make_wa_reply_draft(raw_draft: str | None) -> str | None:
    """Keep WhatsApp drafts punchy and chat-friendly (<= 600 chars)."""
    if not raw_draft:
        return None
    cleaned = raw_draft.strip()
    return cleaned[:600]


def process_inbound_wa_message(
    db: Session,
    remote_jid: str,
    body_text: str,
    external_message_id: str | None = None,
    instance_name: str | None = None,
    from_me: bool = False,
    mock_llm: bool | None = None,
) -> dict[str, object]:
    """Process an inbound EvolutionAPI webhook message with V2.0 AI 4-classification and cross-channel stop."""
    if from_me:
        return {"action": "ignored", "reason": "from_me_self_message"}
    if "@g.us" in (remote_jid or ""):
        return {"action": "ignored", "reason": "group_chat_ignored"}

    phone_e164 = remote_jid_to_e164(remote_jid)
    if not phone_e164:
        return {"action": "ignored", "reason": "invalid_remote_jid"}

    ext_id = (external_message_id or "").strip()
    if not ext_id:
        digest = hashlib.sha256(
            f"{remote_jid}|{body_text}".encode("utf-8")
        ).hexdigest()[:20]
        ext_id = f"wa-in-{digest}"

    existing = db.execute(
        select(WAMessage).where(WAMessage.external_message_id == ext_id)
    ).scalar_one_or_none()
    if existing is not None:
        return {
            "action": "duplicate_ignored",
            "wa_message_id": str(existing.id),
            "ai_category": existing.ai_category,
        }

    lead = (
        db.execute(select(Lead).where(Lead.phone_e164 == phone_e164)).scalars().first()
    )
    if lead is None:
        return {"action": "ignored", "reason": f"no_lead_matched_phone:{phone_e164}"}

    inst = None
    if instance_name:
        inst = db.execute(
            select(WAInstance).where(WAInstance.instance_name == instance_name)
        ).scalar_one_or_none()
    if inst is None:
        inst = (
            db.execute(select(WAInstance).order_by(WAInstance.created_at.asc()))
            .scalars()
            .first()
        )

    # Reuse V2.0 AI 4-category classifier (also normalize explicit WA STOP keywords -> UNSUBSCRIBE)
    body_clean = body_text.strip()
    icp_cfg = get_or_create_active_icp_config(db)
    enrichment = db.execute(
        select(AIEnrichment).where(AIEnrichment.lead_id == lead.id)
    ).scalar_one_or_none()

    if any(
        body_clean.lower() == kw or kw in body_clean.lower() for kw in WA_STOP_KEYWORDS
    ):
        ai_category = ReplyCategory.UNSUBSCRIBE.value
        ai_confidence = 0.99
        ai_summary = "Prospect replied with opt-out/STOP keyword on WhatsApp; suppressed across all channels."
        draft_body = None
        draft_status = DraftStatus.NOT_NEEDED.value
        rag_citations: list[dict[str, Any]] = []
        pricing_warning: str | None = None
    else:
        triage = classify_and_draft_reply(
            lead=lead,
            enrichment=enrichment,
            subject=f"WhatsApp reply from {lead.company_name}",
            cleaned_body=body_clean,
            icp_config=icp_cfg,
            mock_llm=mock_llm,
            db=db,
        )
        ai_category = triage.ai_category
        ai_confidence = triage.ai_confidence
        ai_summary = triage.ai_summary
        draft_body = _make_wa_reply_draft(triage.draft_body)
        draft_status = triage.draft_status
        rag_citations = triage.rag_citations
        pricing_warning = triage.pricing_warning

    cancelled = {"cancelled_emails": 0, "cancelled_wa": 0}
    suppressed_targets: dict[str, list[str]] = {
        "emails": [],
        "domains": [],
        "phones": [],
    }

    if ai_category == ReplyCategory.UNSUBSCRIBE.value:
        suppressed_targets = suppress_lead_all_channels(
            db=db,
            lead=lead,
            reason=SuppressionReason.UNSUBSCRIBED.value,
            notes=f"Auto-suppressed via WhatsApp reply ({ext_id})",
            extra_phone_e164=phone_e164,
        )
        lead.status = LeadStatus.DISQUALIFIED.value
        cancelled = cancel_all_channels_pending_for_lead(
            db, lead.id, reason="Auto-cancelled: WhatsApp UNSUBSCRIBE"
        )
        action = "unsubscribed_all_channels"

    elif ai_category == ReplyCategory.OOO.value:
        # OOO does NOT cancel sequences and does NOT mark REPLIED
        action = "ooo_noted"

    elif ai_category == ReplyCategory.INTERESTED.value:
        if lead.status != LeadStatus.SURVEYED.value:
            lead.status = LeadStatus.REPLIED.value
        lead.wa_status = WAStatus.REPLIED.value
        lead.intent_level = IntentLevel.HIGH_INTENT.value
        cancelled = cancel_all_channels_pending_for_lead(
            db,
            lead.id,
            reason="Auto-cancelled: prospect replied INTERESTED on WhatsApp",
        )
        action = "wa_replied_interested"

    else:  # OBJECTION
        if lead.status != LeadStatus.SURVEYED.value:
            lead.status = LeadStatus.REPLIED.value
        lead.wa_status = WAStatus.REPLIED.value
        cancelled = cancel_all_channels_pending_for_lead(
            db, lead.id, reason="Auto-cancelled: prospect replied OBJECTION on WhatsApp"
        )
        action = "wa_replied_objection"

    now = dt.datetime.now(dt.timezone.utc)
    inbound_row = WAMessage(
        lead_id=lead.id,
        wa_instance_id=inst.id if inst else None,
        direction=WADirection.INBOUND.value,
        trigger_type=WATriggerType.INBOUND_REPLY.value,
        remote_jid=remote_jid,
        body_text=body_clean,
        status=WAMessageStatus.RECEIVED.value,
        scheduled_at=now,
        sent_at=now,
        external_message_id=ext_id,
        ai_category=ai_category,
        ai_confidence=ai_confidence,
        ai_summary=ai_summary,
        draft_body=draft_body,
        draft_status=draft_status,
        rag_citations=rag_citations,
        pricing_warning=pricing_warning,
    )
    db.add(inbound_row)
    db.commit()
    db.refresh(inbound_row)

    return {
        "action": action,
        "wa_message_id": str(inbound_row.id),
        "lead_id": str(lead.id),
        "lead_status": lead.status,
        "wa_status": lead.wa_status,
        "intent_level": lead.intent_level,
        "ai_category": inbound_row.ai_category,
        "ai_confidence": inbound_row.ai_confidence,
        "ai_summary": inbound_row.ai_summary,
        "draft_status": inbound_row.draft_status,
        "draft_body": inbound_row.draft_body,
        "cancelled_emails": cancelled["cancelled_emails"],
        "cancelled_wa": cancelled["cancelled_wa"],
        "suppressed": suppressed_targets,
    }


def approve_and_send_wa_draft(
    db: Session,
    inbound_msg: WAMessage,
    edited_body: str | None = None,
    dry_run: bool | None = None,
    provider: WAProvider | None = None,
) -> dict[str, object]:
    """Human-in-the-loop approval to send a WhatsApp reply draft."""
    policy.lock_row(db, inbound_msg, "PENDING", "draft_status")
    policy.check_queue(db)
    if inbound_msg.direction != WADirection.INBOUND.value:
        raise ValueError("Target wa_message is not an inbound reply")
    if inbound_msg.draft_status != DraftStatus.PENDING.value:
        raise ValueError(f"WA draft is not PENDING (status={inbound_msg.draft_status})")

    final_body = (
        edited_body if edited_body is not None else inbound_msg.draft_body or ""
    ).strip()
    if not final_body:
        raise ValueError("WA reply draft body cannot be empty")

    instance = (
        db.get(WAInstance, inbound_msg.wa_instance_id)
        if inbound_msg.wa_instance_id
        else None
    )
    if instance is None or instance.status != WAInstanceStatus.CONNECTED.value:
        instance = pick_active_wa_instance(db)
    if instance is None:
        raise ValueError("No CONNECTED WAInstance available to send reply")

    phone_e164 = remote_jid_to_e164(inbound_msg.remote_jid)
    if not phone_e164:
        lead = db.get(Lead, inbound_msg.lead_id)
        phone_e164 = lead.phone_e164 if lead else None
    if not phone_e164:
        raise ValueError("Could not resolve recipient phone_e164")

    use_dry_run = (
        is_wa_dry_run(dry_run) or is_wa_dry_run(None) or get_settings().mock_wa
    )
    now = dt.datetime.now(dt.timezone.utc)
    if use_dry_run:
        policy.require(policy.mode(db)[0] == "DEMO", "Simulation restricted to DEMO")
        ext_id = f"dry-wa-reply-{uuid.uuid4().hex[:12]}"
    else:
        wa_provider = provider or get_wa_provider()
        approval = (db.get(Lead, inbound_msg.lead_id), "wa", phone_e164, final_body)
        policy.allow_delivery(db, *approval)
        operation = policy.key("wa-reply", inbound_msg.id)
        inbound_msg.draft_status = "UNKNOWN"
        policy.hold_capacity(db, instance)
        policy.claim(db, operation, "wa-reply")
        policy.allow_delivery(db, *approval)
        res = wa_provider.send_text_message(
            instance_name=instance.instance_name,
            phone_e164=phone_e164,
            body_text=final_body,
            api_base_url=instance.api_base_url,
        )
        policy.require(not res.mocked, "Simulated reply")
        policy.finish(db, operation, "CONFIRMED")
        ext_id = res.external_message_id

    outbound = WAMessage(
        lead_id=inbound_msg.lead_id,
        wa_instance_id=instance.id,
        direction=WADirection.OUTBOUND.value,
        trigger_type=WATriggerType.MANUAL.value,
        remote_jid=inbound_msg.remote_jid,
        body_text=final_body,
        status="SIMULATED" if use_dry_run else "SENT",
        scheduled_at=now,
        sent_at=None if use_dry_run else now,
        external_message_id=ext_id,
        draft_status=DraftStatus.NOT_NEEDED.value,
    )
    db.add(outbound)
    if not use_dry_run:
        policy.delivered(db, instance)

    inbound_msg.draft_body = final_body
    inbound_msg.draft_status = (
        "SIMULATED" if use_dry_run else DraftStatus.APPROVED_SENT.value
    )
    inbound_msg.reviewed_at = now
    db.commit()
    db.refresh(outbound)
    db.refresh(inbound_msg)

    return {
        "inbound_message_id": str(inbound_msg.id),
        "outbound_message_id": str(outbound.id),
        "draft_status": inbound_msg.draft_status,
        "instance_name": instance.instance_name,
        "external_message_id": ext_id,
        "dry_run": use_dry_run,
    }
