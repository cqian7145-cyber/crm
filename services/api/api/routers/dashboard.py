"""Dashboard funnel metrics, V2.0 ICP pass rate, reply breakdown, pending drafts, and circuit-breaker alerts."""

from __future__ import annotations

import os

from fastapi import APIRouter, Depends
from sqlalchemy import distinct, func, select
from sqlalchemy.orm import Session

from b2b_core.config import get_settings
from b2b_core.database import get_db
from b2b_core.enums import (
    AccountHealthStatus,
    DraftStatus,
    EmailLogStatus,
    EmailVerificationStatus,
    IntentSignalStatus,
    LeadStatus,
    MeetingStatus,
    ReplyCategory,
)
from b2b_core.models import (
    AIEnrichment,
    EmailLog,
    EmailReply,
    EmailVerification,
    IntentSignal,
    Lead,
    Meeting,
    SendingAccount,
    SurveyResponse,
)

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])


@router.get("/stats")
def get_dashboard_stats(db: Session = Depends(get_db)):
    from b2b_core.policy import mode
    demo=mode(db)[0]=="DEMO"
    scope=Lead.is_demo.is_(True) if demo else Lead.is_demo.is_(False) & (Lead.research_origin=="LIVE")
    visible=select(Lead.id).where(scope)
    status_rows = db.execute(
        select(Lead.status, func.count(Lead.id)).where(scope).group_by(Lead.status)
    ).all()
    funnel_counts = {s.value: 0 for s in LeadStatus}
    for st, cnt in status_rows:
        funnel_counts[st] = int(cnt)

    total_leads = sum(funnel_counts.values())
    low_fit_count = funnel_counts[LeadStatus.LOW_FIT.value]

    scored_total = int(
        db.execute(
            select(func.count(AIEnrichment.id)).where(AIEnrichment.lead_id.in_(visible),AIEnrichment.icp_score.is_not(None))
        ).scalar_one()
        or 0
    )
    scored_passed = int(
        db.execute(
            select(func.count(AIEnrichment.id)).where(AIEnrichment.lead_id.in_(visible),AIEnrichment.icp_passed.is_(True))
        ).scalar_one()
        or 0
    )
    icp_pass_rate = round((scored_passed / scored_total) * 100, 1) if scored_total > 0 else 0.0

    valid_verified_emails = int(
        db.execute(
            select(func.count(distinct(EmailVerification.lead_id))).where(
                EmailVerification.lead_id.in_(visible),
                EmailVerification.mocked.is_(False) if not demo else True,
                EmailVerification.status == EmailVerificationStatus.VALID.value,
                EmailVerification.is_catch_all.is_(False),
            )
        ).scalar_one()
        or 0
    )

    email_status_rows = db.execute(
        select(EmailLog.status, func.count(EmailLog.id)).where(EmailLog.lead_id.in_(visible)).group_by(EmailLog.status)
    ).all()
    email_counts = {s.value: 0 for s in EmailLogStatus}
    for st, cnt in email_status_rows:
        email_counts[st] = int(cnt)

    sent_total = email_counts[EmailLogStatus.SENT.value] + email_counts[EmailLogStatus.REPLIED.value]
    attempted_total = sent_total + email_counts[EmailLogStatus.FAILED.value]
    delivery_rate = round((sent_total / attempted_total) * 100, 1) if attempted_total > 0 else 0.0
    reply_rate = round((email_counts[EmailLogStatus.REPLIED.value] / sent_total) * 100, 1) if sent_total > 0 else 0.0

    surveyed_leads = int(
        db.execute(select(func.count(distinct(SurveyResponse.lead_id))).where(SurveyResponse.lead_id.in_(visible))).scalar_one() or 0
    )
    contacted_base = max(
        funnel_counts[LeadStatus.CONTACTED.value]
        + funnel_counts[LeadStatus.REPLIED.value]
        + funnel_counts[LeadStatus.SURVEYED.value]
        + funnel_counts[LeadStatus.MEETING_BOOKED.value],
        1 if surveyed_leads > 0 else 0,
    )
    survey_response_rate = round((surveyed_leads / contacted_base) * 100, 1) if contacted_base > 0 else 0.0

    # V2.0 AI Replies breakdown & pending human-review drafts
    reply_cat_rows = db.execute(
        select(EmailReply.ai_category, func.count(EmailReply.id)).where(EmailReply.lead_id.in_(visible)).group_by(EmailReply.ai_category)
    ).all()
    replies_by_category = {c.value: 0 for c in ReplyCategory}
    for cat, cnt in reply_cat_rows:
        replies_by_category[cat] = int(cnt)

    pending_drafts_count = int(
        db.execute(
            select(func.count(EmailReply.id)).where(
                EmailReply.lead_id.in_(visible),
                EmailReply.draft_status == DraftStatus.PENDING.value
            )
        ).scalar_one()
        or 0
    )

    # V2.2 Intent Signals & Cal.com Meetings KPIs
    high_intent_signals_new_count = int(
        db.execute(
            select(func.count(IntentSignal.id)).where(
                IntentSignal.research_origin == ("SIMULATED" if demo else "LIVE"),
                IntentSignal.status == IntentSignalStatus.NEW.value,
                IntentSignal.ai_intent_score >= 50,
            )
        ).scalar_one()
        or 0
    )
    total_new_signals_count = int(
        db.execute(
            select(func.count(IntentSignal.id)).where(
                IntentSignal.research_origin == ("SIMULATED" if demo else "LIVE"),
                IntentSignal.status == IntentSignalStatus.NEW.value,
            )
        ).scalar_one()
        or 0
    )
    meetings_booked_count = int(
        db.execute(
            select(func.count(Meeting.id)).where(
                Meeting.lead_id.in_(visible),
                Meeting.status.in_([MeetingStatus.SCHEDULED.value, MeetingStatus.RESCHEDULED.value])
            )
        ).scalar_one()
        or 0
    )
    meetings_cancelled_attention_count = int(
        db.execute(
            select(func.count(Meeting.id)).where(
                Meeting.lead_id.in_(visible),
                Meeting.status == MeetingStatus.CANCELLED.value,
                Meeting.needs_manual_attention.is_(True),
            )
        ).scalar_one()
        or 0
    )

    paused_accounts = db.execute(
        select(SendingAccount).where(SendingAccount.health_status == AccountHealthStatus.PAUSED_ERROR.value)
    ).scalars().all()

    # V3.1 Waterfall Decision-Maker Enrichment Cost & Cache KPIs
    from enricher.waterfall.orchestrator import get_enrichment_cost_stats
    from b2b_core.enums import ESignDocumentStatus
    from b2b_core.models import ESignDocument

    wf_costs = get_enrichment_cost_stats(db, days=30)

    # V3.2 E-Sign & Deal Closing KPIs
    sample_confirmed_count = funnel_counts.get(LeadStatus.SAMPLE_CONFIRMED.value, 0)
    deal_won_count = funnel_counts.get(LeadStatus.DEAL_WON.value, 0)
    pending_signatures_count = int(
        db.execute(
            select(func.count(ESignDocument.id)).where(ESignDocument.lead_id.in_(visible), ESignDocument.provider!="mock" if not demo else True,
                ESignDocument.status.in_(
                    [ESignDocumentStatus.SENT.value, ESignDocumentStatus.VIEWED.value]
                )
            )
        ).scalar_one()
        or 0
    )
    declined_signatures_count = int(
        db.execute(
            select(func.count(ESignDocument.id)).where(ESignDocument.lead_id.in_(visible), ESignDocument.provider!="mock" if not demo else True,
                ESignDocument.status == ESignDocumentStatus.DECLINED.value
            )
        ).scalar_one()
        or 0
    )
    signed_deal_value_usd = float(
        db.execute(
            select(func.coalesce(func.sum(ESignDocument.total_amount), 0)).where(ESignDocument.lead_id.in_(visible), ESignDocument.provider!="mock" if not demo else True,
                ESignDocument.status == ESignDocumentStatus.COMPLETED.value
            )
        ).scalar_one()
        or 0
    )

    settings = get_settings()
    mailer_dry_run = (os.getenv("MAILER_DRY_RUN") or str(settings.mailer_dry_run)).lower() in ("true", "1", "yes")

    return {
        "total_leads": total_leads,
        "valid_verified_leads": valid_verified_emails,
        "low_fit_count": low_fit_count,
        "icp_scored_count": scored_total,
        "icp_pass_rate": icp_pass_rate,
        "replies_by_category": replies_by_category,
        "pending_drafts_count": pending_drafts_count,
        "high_intent_signals_new_count": high_intent_signals_new_count,
        "total_new_signals_count": total_new_signals_count,
        "meetings_booked_count": meetings_booked_count,
        "meetings_cancelled_attention_count": meetings_cancelled_attention_count,
        "sample_confirmed_count": sample_confirmed_count,
        "deal_won_count": deal_won_count,
        "pending_signatures_count": pending_signatures_count,
        "declined_signatures_count": declined_signatures_count,
        "signed_deal_value_usd": round(signed_deal_value_usd, 2),
        "waterfall_today_spend_usd": wf_costs["today_spend_usd"],
        "waterfall_month_spend_usd": wf_costs["month_spend_usd"],
        "waterfall_daily_budget_usd": wf_costs["daily_budget_usd"],
        "waterfall_monthly_budget_usd": wf_costs["monthly_budget_usd"],
        "waterfall_cache_hits_saved": wf_costs["total_cache_hits_saved"],
        "waterfall_cache_savings_usd": wf_costs["total_cache_savings_usd"],
        "waterfall_verified_contacts": wf_costs["total_verified_hits"],
        "waterfall_cpa_usd": wf_costs["overall_cost_per_verified_contact_usd"],
        "mailer_dry_run": mailer_dry_run,
        "funnel_counts": funnel_counts,
        "email_counts": email_counts,
        "emails_sent": sent_total,
        "delivery_rate": delivery_rate,
        "reply_rate": reply_rate,
        "survey_responses_count": surveyed_leads,
        "survey_response_rate": survey_response_rate,
        "circuit_breaker_alerts_count": len(paused_accounts),
        "paused_error_accounts": [
            {
                "id": str(a.id),
                "label": a.label,
                "email": a.email,
                "consecutive_errors": a.consecutive_errors,
                "bounces_today": a.bounces_today,
                "last_error": a.last_error,
            }
            for a in paused_accounts
        ],
    }
