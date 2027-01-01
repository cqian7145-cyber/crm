"""P0-3 AI Marketing Center (/outreach) router:
- Tab 1: Review & Launch (list DRAFT outreach plans, approve & queue Day 0/3/7 with red-line checks, mark manual sent, skip)
- Tab 2: Active Outreach & Surveys (queue KPIs, account daily quotas, global pause/resume toggle, Typebot high-intent surveys)
"""

from __future__ import annotations

import datetime as dt
import os
import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session, selectinload

from b2b_core.config import get_settings
from b2b_core.database import get_db
from b2b_core.enums import (
    AccountHealthStatus,
    EmailLogStatus,
    EmailVerificationStatus,
    LeadStatus,
    OutreachPlanStatus,
    SequenceStatus,
)
from b2b_core.models import (
    EmailLog,
    EmailSequence,
    EmailVerification,
    Lead,
    OutreachPlan,
    SendingAccount,
    SurveyResponse,
)
from b2b_core.system_settings import get_or_create_system_settings, resolve_typebot_survey_url
from mailer.dispatcher import select_best_recipient_for_lead
from mailer.guards import check_domain_7day_cap, is_suppressed

router = APIRouter(prefix="/api/outreach", tags=["outreach"])


class ApproveQueueIn(BaseModel):
    email_subject: str | None = Field(default=None, min_length=1, max_length=500)
    email_body: str | None = Field(default=None, min_length=1)
    include_survey_link: bool = False
    include_followups: bool = True
    strict_live_only: bool = False


class MarkManualSentIn(BaseModel):
    email_subject: str | None = Field(default=None, min_length=1, max_length=500)
    email_body: str | None = Field(default=None, min_length=1)
    include_survey_link: bool = False


class PauseToggleIn(BaseModel):
    paused: bool | None = None


def _build_survey_link(lead_id: uuid.UUID, db: Session | None = None) -> str:
    if db is not None:
        base = resolve_typebot_survey_url(db)
    else:
        settings = get_settings()
        base = (os.getenv("TYPEBOT_SURVEY_BASE_URL") or settings.typebot_survey_base_url).rstrip("/")
    sep = "&" if "?" in base else "?"
    return f"{base}{sep}lead_id={lead_id}"


def _evaluate_queue_eligibility(
    db: Session,
    lead: Lead,
    *,
    runtime_mode: str,
    has_active_account: bool,
) -> dict[str, Any]:
    """Compute strict red-line eligibility for auto-queueing a lead's outreach plan."""
    evs = lead.email_verifications or []
    chosen_ev, _ = select_best_recipient_for_lead(db, lead)

    if chosen_ev is None or chosen_ev.status != EmailVerificationStatus.VALID.value or chosen_ev.is_catch_all:
        has_catch_all = any(ev.is_catch_all or ev.status == EmailVerificationStatus.RISKY.value for ev in evs)
        has_invalid = any(ev.status == EmailVerificationStatus.INVALID.value for ev in evs)
        if has_catch_all:
            return {
                "can_auto_queue": False,
                "valid_email": None,
                "block_code": "CATCH_ALL_BLOCKED",
                "block_reason": "防封红线拦截：该企业邮箱为全接收风险 (catch_all)，禁止自动入队，请点击「复制并标记为已手动发送」。",
                "is_demo_dry_run": runtime_mode == "DEMO",
            }
        if has_invalid:
            return {
                "can_auto_queue": False,
                "valid_email": None,
                "block_code": "INVALID_EMAIL_BLOCKED",
                "block_reason": "防封红线拦截：该企业邮箱验真未通过（无效/高退信风险），禁止自动入队，请核实后手动发送。",
                "is_demo_dry_run": runtime_mode == "DEMO",
            }
        return {
            "can_auto_queue": False,
            "valid_email": None,
            "block_code": "NO_VALID_EMAIL",
            "block_reason": "防封红线拦截：该企业暂无通过 Go 验邮的有效可用邮箱，请先研究验邮或点击「复制并标记为已手动发送」。",
            "is_demo_dry_run": runtime_mode == "DEMO",
        }

    suppressed, sup_reason = is_suppressed(db, chosen_ev.email)
    if suppressed:
        return {
            "can_auto_queue": False,
            "valid_email": chosen_ev.email,
            "block_code": "SUPPRESSED",
            "block_reason": f"防封红线拦截：收件邮箱 {chosen_ev.email} 位于全局防骚扰黑名单（{sup_reason}）。",
            "is_demo_dry_run": runtime_mode == "DEMO",
        }

    allowed_domain, domain_count = check_domain_7day_cap(
        db, chosen_ev.email, lead_id=lead.id, include_queued=True
    )
    if not allowed_domain:
        return {
            "can_auto_queue": False,
            "valid_email": chosen_ev.email,
            "block_code": "DOMAIN_CAP_REACHED",
            "block_reason": f"防封红线拦截：该域名近 7 天已排期/发送 {domain_count} 封（上限 2 封/域），请改日或手动联系。",
            "is_demo_dry_run": runtime_mode == "DEMO",
        }

    if runtime_mode == "LIVE_DISCOVERY":
        return {
            "can_auto_queue": False,
            "valid_email": chosen_ev.email,
            "block_code": "LIVE_DISCOVERY_LOCKED",
            "block_reason": (
                "当前处于「真实找客户 · 安全模式 (LIVE_DISCOVERY)」，系统已全局锁定自动发信以防误发；"
                "请使用「复制并标记为已手动发送」，或在「集成与设置」通过发件箱体检后切换至 LIVE_FULL。"
            ),
            "is_demo_dry_run": False,
        }

    if runtime_mode in ("LIVE", "LIVE_FULL") and not has_active_account:
        return {
            "can_auto_queue": False,
            "valid_email": chosen_ev.email,
            "block_code": "NO_SENDING_ACCOUNT",
            "block_reason": "LIVE_FULL 模式下尚未配置启用中的发件箱，请先前往「集成与设置」添加发件箱，或点击「复制并标记为已手动发送」。",
            "is_demo_dry_run": False,
        }

    return {
        "can_auto_queue": True,
        "valid_email": chosen_ev.email,
        "block_code": None,
        "block_reason": (
            "DEMO 演示模式：点击入队将写入本地演练发信队列（不对外发送真实邮件）。"
            if runtime_mode == "DEMO"
            else None
        ),
        "is_demo_dry_run": runtime_mode == "DEMO",
    }


def _serialize_plan_review_item(
    db: Session,
    plan: OutreachPlan,
    *,
    runtime_mode: str,
    has_active_account: bool,
) -> dict[str, Any]:
    lead = plan.lead
    ai = lead.ai_enrichment
    eligibility = _evaluate_queue_eligibility(
        db, lead, runtime_mode=runtime_mode, has_active_account=has_active_account
    )
    return {
        "id": str(plan.id),
        "lead_id": str(plan.lead_id),
        "task_id": str(plan.task_id) if plan.task_id else None,
        "email_subject": plan.email_subject,
        "email_body": plan.email_body,
        "recommended_products_json": list(plan.recommended_products_json or []),
        "followup_steps_json": list(plan.followup_steps_json or []),
        "key_talking_points_json": list(plan.key_talking_points_json or []),
        "status": plan.status,
        "created_at": plan.created_at.isoformat(),
        "updated_at": plan.updated_at.isoformat(),
        "survey_link": _build_survey_link(lead.id, db),
        "queue_eligibility": eligibility,
        "lead": {
            "id": str(lead.id),
            "company_name": lead.company_name,
            "country": lead.country,
            "city": lead.city,
            "website_url": lead.website_url,
            "primary_email": lead.primary_email,
            "phone": lead.phone,
            "icp_score": lead.icp_score,
            "customer_type": lead.customer_type,
            "recommended_action": lead.recommended_action,
            "source_detail": lead.source_detail,
            "is_demo": bool(lead.is_demo),
            "status": lead.status,
            "business_summary": (
                (ai.raw_llm_json or {}).get("business_summary") if ai else None
            ),
            "icp_reason": ai.icp_reason if ai else None,
            "main_products": list(ai.main_products or []) if ai else [],
            "email_verifications": [
                {
                    "id": str(ev.id),
                    "email": ev.email,
                    "status": ev.status,
                    "is_catch_all": bool(ev.is_catch_all),
                    "is_disposable": bool(ev.is_disposable),
                    "is_role_account": bool(ev.is_role_account),
                    "smtp_response": ev.smtp_response,
                }
                for ev in (lead.email_verifications or [])
            ],
        },
    }


@router.get("/plans")
def list_outreach_review_plans(
    status: str = Query(default="DRAFT"),
    include_demo: bool = Query(default=True),
    limit: int = Query(default=100, ge=1, le=300),
    db: Session = Depends(get_db),
):
    """List outreach plans for Tab 1 Review & Launch sorted by ICP score desc."""
    sys_cfg = get_or_create_system_settings(db)
    has_active_account = (
        db.execute(select(SendingAccount.id).where(SendingAccount.is_active.is_(True)).limit(1)).first()
        is not None
    )

    stmt = (
        select(OutreachPlan)
        .join(Lead, OutreachPlan.lead_id == Lead.id)
        .options(
            selectinload(OutreachPlan.lead).selectinload(Lead.ai_enrichment),
            selectinload(OutreachPlan.lead).selectinload(Lead.email_verifications),
        )
        .order_by(Lead.icp_score.desc().nullslast(), desc(OutreachPlan.created_at))
        .limit(limit)
    )
    if status and status.upper() != "ALL":
        stmt = stmt.where(OutreachPlan.status == status.upper())
    if not include_demo:
        stmt = stmt.where(Lead.is_demo.is_(False))

    plans = db.execute(stmt).scalars().all()
    counts_rows = db.execute(
        select(OutreachPlan.status, func.count(OutreachPlan.id)).group_by(OutreachPlan.status)
    ).all()
    status_counts = {s.value: 0 for s in OutreachPlanStatus}
    for st, cnt in counts_rows:
        status_counts[st] = int(cnt)

    return {
        "runtime_mode": sys_cfg.runtime_mode,
        "outreach_paused": bool(sys_cfg.outreach_paused),
        "has_active_account": has_active_account,
        "status_counts": status_counts,
        "items": [
            _serialize_plan_review_item(
                db,
                plan,
                runtime_mode=sys_cfg.runtime_mode,
                has_active_account=has_active_account,
            )
            for plan in plans
        ],
    }


@router.post("/plans/{plan_id}/approve-queue")
def approve_and_queue_plan(
    plan_id: uuid.UUID,
    payload: ApproveQueueIn | None = None,
    db: Session = Depends(get_db),
):
    """Approve an outreach plan and enqueue Day 0 + Day 3/7 email steps with strict red-line checks."""
    body = payload or ApproveQueueIn()
    plan = db.execute(
        select(OutreachPlan)
        .options(
            selectinload(OutreachPlan.lead).selectinload(Lead.email_verifications),
            selectinload(OutreachPlan.lead).selectinload(Lead.ai_enrichment),
        )
        .where(OutreachPlan.id == plan_id)
    ).scalar_one_or_none()
    if plan is None:
        raise HTTPException(status_code=404, detail="Outreach plan not found")

    lead = plan.lead
    sys_cfg = get_or_create_system_settings(db)

    if body.email_subject is not None:
        plan.email_subject = body.email_subject.strip()
    if body.email_body is not None:
        plan.email_body = body.email_body.strip()

    final_body = plan.email_body
    survey_link = _build_survey_link(lead.id)
    if body.include_survey_link and survey_link not in final_body:
        final_body = f"{final_body}\n\nQuick 60-second needs & MOQ form: {survey_link}"
        plan.email_body = final_body

    active_account = (
        db.execute(select(SendingAccount).where(SendingAccount.is_active.is_(True)).limit(1))
        .scalars()
        .first()
    )

    if body.strict_live_only and sys_cfg.runtime_mode == "DEMO":
        db.commit()
        return {
            "queued": False,
            "blocked": True,
            "block_code": "DEMO_MODE_READONLY",
            "message": "当前处于 DEMO 演示只读模式，不允许对外真实发信；请点击「复制并标记为已手动发送」或在集成设置中切换 LIVE。",
            "plan_status": plan.status,
            "queued_email_ids": [],
        }

    eligibility = _evaluate_queue_eligibility(
        db,
        lead,
        runtime_mode=sys_cfg.runtime_mode,
        has_active_account=(active_account is not None),
    )
    if not eligibility["can_auto_queue"]:
        db.commit()
        return {
            "queued": False,
            "blocked": True,
            "block_code": eligibility["block_code"],
            "message": eligibility["block_reason"],
            "plan_status": plan.status,
            "queued_email_ids": [],
        }

    chosen_ev, _ = select_best_recipient_for_lead(db, lead)
    assert chosen_ev is not None

    now = dt.datetime.now(dt.timezone.utc)
    created_logs: list[EmailLog] = []

    # Step 1 (Day 0): First-touch email
    from b2b_core import policy
    policy.require(policy.reserve(db,policy.key("plan",plan.id),"plan","QUEUED"),"该方案已入队，请核对历史记录")
    step1 = EmailLog(
        lead_id=lead.id,
        email_verification_id=chosen_ev.id,
        sending_account_id=active_account.id if active_account else None,
        step_number=1,
        recipient_email=chosen_ev.email,
        subject=plan.email_subject[:255],
        body_text=final_body,
        scheduled_at=now,
        status=EmailLogStatus.QUEUED.value,
    )
    from b2b_core.policy import check_queue
    check_queue(db)
    db.add(step1)
    created_logs.append(step1)

    # Step 2 / 3 (Day 3 / Day 7 email follow-ups if enabled)
    if body.include_followups:
        step_num = 2
        for fstep in (plan.followup_steps_json or []):
            day_offset = int(fstep.get("day_offset") or 0)
            if day_offset <= 0:
                continue
            channel = str(fstep.get("channel") or "Email").lower()
            draft_text = str(fstep.get("message_draft") or "").strip()
            if not draft_text:
                continue
            # Schedule Day 3 (and Day 7 if email-capable) into email_logs sequence
            if "email" in channel or day_offset <= 3:
                f_log = EmailLog(
                    lead_id=lead.id,
                    email_verification_id=chosen_ev.id,
                    sending_account_id=active_account.id if active_account else None,
                    step_number=step_num,
                    recipient_email=chosen_ev.email,
                    subject=f"Re: {plan.email_subject}"[:255],
                    body_text=draft_text,
                    scheduled_at=now + dt.timedelta(days=day_offset),
                    status=EmailLogStatus.QUEUED.value,
                )
                db.add(f_log)
                created_logs.append(f_log)
                step_num += 1

    plan.status = OutreachPlanStatus.QUEUED_OR_SENT.value
    db.commit()
    for lg in created_logs:
        db.refresh(lg)

    mode_note = (
        "（DEMO 演示演练队列，不对外发真实邮件）"
        if sys_cfg.runtime_mode == "DEMO"
        else "（LIVE 真实发信队列）"
    )
    return {
        "queued": True,
        "blocked": False,
        "block_code": None,
        "is_demo_dry_run": sys_cfg.runtime_mode == "DEMO",
        "recipient_email": chosen_ev.email,
        "queued_count": len(created_logs),
        "queued_email_ids": [str(lg.id) for lg in created_logs],
        "plan_status": plan.status,
        "message": f"已通过防封红线校验，共排入 {len(created_logs)} 封序列邮件（收件人：{chosen_ev.email}）{mode_note}。",
    }


@router.post("/plans/{plan_id}/mark-manual-sent")
def mark_plan_manual_sent(
    plan_id: uuid.UUID,
    payload: MarkManualSentIn | None = None,
    db: Session = Depends(get_db),
):
    """Save edits, mark outreach plan as REVIEWED (manual copy-and-send), and advance lead status."""
    body = payload or MarkManualSentIn()
    plan = db.execute(
        select(OutreachPlan).options(selectinload(OutreachPlan.lead)).where(OutreachPlan.id == plan_id)
    ).scalar_one_or_none()
    if plan is None:
        raise HTTPException(status_code=404, detail="Outreach plan not found")

    if body.email_subject is not None:
        plan.email_subject = body.email_subject.strip()
    if body.email_body is not None:
        plan.email_body = body.email_body.strip()
    if body.include_survey_link:
        survey_link = _build_survey_link(plan.lead_id, db)
        if survey_link not in plan.email_body:
            plan.email_body = f"{plan.email_body}\n\nQuick 60-second needs & MOQ form: {survey_link}"

    plan.status = OutreachPlanStatus.REVIEWED.value
    if plan.lead and plan.lead.status in (
        LeadStatus.SCRAPED.value,
        LeadStatus.ENRICHED.value,
        LeadStatus.VERIFIED.value,
    ):
        plan.lead.status = LeadStatus.CONTACTED.value

    db.commit()
    db.refresh(plan)
    return {
        "id": str(plan.id),
        "lead_id": str(plan.lead_id),
        "status": plan.status,
        "lead_status": plan.lead.status if plan.lead else None,
        "message": "已标记为手动发送（REVIEWED），可继续审核下一条客户方案。",
    }


@router.post("/plans/{plan_id}/skip")
def skip_outreach_plan(plan_id: uuid.UUID, db: Session = Depends(get_db)):
    """Archive/skip an outreach plan so the user can move directly to the next review item."""
    plan = db.get(OutreachPlan, plan_id)
    if plan is None:
        raise HTTPException(status_code=404, detail="Outreach plan not found")
    plan.status = OutreachPlanStatus.SKIPPED.value
    db.commit()
    db.refresh(plan)
    return {
        "id": str(plan.id),
        "lead_id": str(plan.lead_id),
        "status": plan.status,
        "message": "已跳过该客户开发方案，已切换至下一条。",
    }


@router.get("/overview")
def get_outreach_overview(
    limit: int = Query(default=80, ge=1, le=200),
    db: Session = Depends(get_db),
):
    """Tab 2 overview: queue status counts, sending account daily quotas, pause flag, and Typebot surveys."""
    sys_cfg = get_or_create_system_settings(db)

    demo=sys_cfg.runtime_mode=="DEMO"
    visible=select(Lead.id).where(Lead.is_demo.is_(True) if demo else Lead.is_demo.is_(False) & (Lead.research_origin=="LIVE"))
    # Queue counts
    log_rows = db.execute(
        select(EmailLog.status, func.count(EmailLog.id)).where(EmailLog.lead_id.in_(visible)).group_by(EmailLog.status)
    ).all()
    counts = {s.value: 0 for s in EmailLogStatus}
    for st, cnt in log_rows:
        counts[st] = int(cnt)

    accounts = db.execute(
        select(SendingAccount).order_by(SendingAccount.created_at.desc())
    ).scalars().all()
    paused_error_count = sum(
        1 for a in accounts if a.health_status == AccountHealthStatus.PAUSED_ERROR.value
    )

    recent_logs = (
        db.execute(
            select(EmailLog)
            .where(EmailLog.lead_id.in_(visible))
            .options(selectinload(EmailLog.lead))
            .order_by(desc(EmailLog.created_at))
            .limit(limit)
        )
        .scalars()
        .all()
    )

    # Typebot high-intent survey responses
    surveys = (
        db.execute(
            select(SurveyResponse)
            .where(SurveyResponse.lead_id.in_(visible))
            .options(selectinload(SurveyResponse.lead))
            .order_by(desc(SurveyResponse.submitted_at))
            .limit(50)
        )
        .scalars()
        .all()
    )

    return {
        "runtime_mode": sys_cfg.runtime_mode,
        "outreach_paused": bool(sys_cfg.outreach_paused),
        "queue_stats": {
            "queued": counts[EmailLogStatus.QUEUED.value],
            "sending": counts[EmailLogStatus.SENDING.value],
            "sent": counts[EmailLogStatus.SENT.value],
            "replied": counts[EmailLogStatus.REPLIED.value],
            "failed": counts[EmailLogStatus.FAILED.value],
            "cancelled": counts[EmailLogStatus.CANCELLED.value],
            "paused_accounts": paused_error_count,
            "simulated": counts["SIMULATED"],
            "unknown": counts["UNKNOWN"],
        },
        "sending_accounts": [
            {
                "id": str(a.id),
                "label": a.label,
                "from_name": a.from_name,
                "email": a.email,
                "daily_limit": a.daily_limit,
                "sent_today": a.sent_today,
                "bounces_today": a.bounces_today,
                "consecutive_errors": a.consecutive_errors,
                "health_status": a.health_status,
                "last_error": a.last_error,
                "is_active": a.is_active,
            }
            for a in accounts
        ],
        "recent_email_logs": [
            {
                "id": str(lg.id),
                "lead_id": str(lg.lead_id),
                "company_name": lg.lead.company_name if lg.lead else None,
                "step_number": lg.step_number,
                "recipient_email": lg.recipient_email,
                "subject": lg.subject,
                "status": lg.status,
                "scheduled_at": lg.scheduled_at.isoformat(),
                "message_id": lg.message_id,
                "sent_at": lg.sent_at.isoformat() if lg.sent_at else None,
                "simulated_at": lg.simulated_at.isoformat() if lg.simulated_at else None,
                "error_message": lg.error_message,
            }
            for lg in recent_logs
        ],
        "high_intent_surveys": [
            {
                "id": str(s.id),
                "lead_id": str(s.lead_id),
                "company_name": s.lead.company_name if s.lead else "Unknown Company",
                "country": s.lead.country if s.lead else None,
                "city": s.lead.city if s.lead else None,
                "primary_email": s.lead.primary_email if s.lead else None,
                "icp_score": s.lead.icp_score if s.lead else None,
                "customer_type": s.lead.customer_type if s.lead else None,
                "lead_status": s.lead.status if s.lead else None,
                "purchase_volume": s.purchase_volume,
                "budget_range": s.budget_range,
                "pain_points": s.pain_points,
                "submitted_at": s.submitted_at.isoformat(),
            }
            for s in surveys
        ],
    }


@router.post("/pause-toggle")
def toggle_outreach_pause(
    payload: PauseToggleIn | None = None,
    db: Session = Depends(get_db),
):
    """Master switch to pause or resume all automated outreach dispatch."""
    sys_cfg = get_or_create_system_settings(db)
    next_paused = (
        payload.paused
        if (payload is not None and payload.paused is not None)
        else (not bool(sys_cfg.outreach_paused))
    )
    sys_cfg.outreach_paused = next_paused

    # Global pause never changes a user's sequence state.
    db.commit()
    db.refresh(sys_cfg)
    return {
        "outreach_paused": bool(sys_cfg.outreach_paused),
        "message": (
            "已全局暂停自动发信队列，所有待发邮件暂不外发。"
            if sys_cfg.outreach_paused
            else "已恢复自动发信队列调度。"
        ),
    }
@router.post("/email-logs/{log_id}/revoke")
def revoke_pending_email(log_id: uuid.UUID, db: Session = Depends(get_db)):
    from b2b_core import policy

    log = db.get(EmailLog, log_id, with_for_update=True)
    if log is None:
        raise HTTPException(404, "Email not found")
    if log.status != "QUEUED":
        raise HTTPException(409, "Only queued mail can be revoked")
    log.status = "CANCELLED"
    log.error_message = "Revoked by operator"
    policy.reserve(db, policy.key("revoke",log.id),"revoke","CANCELLED")
    db.commit()
    return {"status":log.status}
