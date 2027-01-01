"""Async acquisition task orchestration router:
- POST /api/tasks (durable PostgreSQL queue + bounded concurrent research)
- GET  /api/tasks & GET /api/tasks/{task_id}
- GET  /api/tasks/{task_id}/events (Server-Sent Events real-time funnel stream)
- POST /api/tasks/{task_id}/cancel (safe cooperative cancellation)
- POST /api/tasks/{task_id}/retry-failed (retry ONLY failed/pending leads)
- POST /api/tasks/{task_id}/research & POST /api/tasks/{task_id}/generate-plans
"""

from __future__ import annotations

import asyncio
import datetime as dt
import json
import logging
import uuid
from typing import AsyncGenerator

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import desc, select
from sqlalchemy.orm import Session, selectinload

from b2b_core.database import SessionLocal, get_db
from b2b_core.enums import AcquisitionTaskStatus
from b2b_core.models import AcquisitionTask, Lead
from b2b_core.queues import (
    get_redis_client,
    publish_task_event,
    set_task_cancel_flag,
    task_event_channel,
)
from b2b_core.system_settings import get_or_create_system_settings
from api.discovery import normalize_selected_sources
from api.outreach_planner import (
    generate_outreach_plan_for_lead,
    refresh_task_counters,
    research_lead_for_studio,
)
from api.schemas import (
    AcquisitionTaskCreateIn,
    AcquisitionTaskDetailOut,
    AcquisitionTaskOut,
    LeadOut,
)
from api import jobs
from b2b_core.policy import sources as source_grants
from api.task_orchestrator import (
    TERMINAL_TASK_STATUSES,
    default_stage_status,
    serialize_task_event,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/tasks", tags=["tasks"])


@router.post("", response_model=AcquisitionTaskOut, status_code=201)
def create_acquisition_task(
    payload: AcquisitionTaskCreateIn,
    idempotency_key: str | None = Header(default=None, min_length=8, max_length=128),
    db: Session = Depends(get_db),
):
    sys_cfg = get_or_create_system_settings(db)
    is_demo = sys_cfg.runtime_mode == "DEMO"

    from b2b_core import policy
    from sqlalchemy import text

    request_key = policy.key("task", idempotency_key) if idempotency_key else None
    request_hash = policy.key("input", sys_cfg.runtime_mode, payload.model_dump())
    if request_key:
        db.execute(
            text("select pg_advisory_xact_lock(hashtextextended(:k,0))"),
            {"k": request_key},
        )
        previous = db.scalar(
            select(AcquisitionTask).where(AcquisitionTask.request_key == request_key)
        )
        if previous:
            if previous.request_hash != request_hash:
                raise HTTPException(409, "Idempotency-Key reused with different inputs")
            return previous
    sources = normalize_selected_sources(payload.sources)
    if not is_demo:
        from b2b_core import policy
        from b2b_core.system_settings import resolve_web_search_api_key

        if set(sources) & {"yellow_pages", "industry_association", "trade_show"}:
            policy.require(resolve_web_search_api_key(db), "目录来源需要 Web Search")
        if payload.auto_research:
            source_grants(["company_website"])
    task = AcquisitionTask(
        request_key=request_key,
        request_hash=request_hash,
        is_demo=is_demo,
        country_market=payload.country_market.strip(),
        target_industry=payload.target_industry.strip(),
        my_product=payload.my_product.strip(),
        target_count=payload.target_count,
        sources_json=sources,
        status=AcquisitionTaskStatus.PENDING.value,
        current_step="任务已入队，正在启动异步采集流水线...",
        stage_status_json=default_stage_status(),
    )
    task.source_policy = {} if is_demo else source_grants(sources)
    db.add(task)
    if not sys_cfg.default_product_desc:
        sys_cfg.default_product_desc = payload.my_product.strip()
    jobs.enqueue(
        db,
        task,
        auto_research=payload.auto_research,
        auto_generate_plans=payload.auto_generate_plans,
    )
    db.commit()
    set_task_cancel_flag(str(task.id), cancelled=False)
    jobs.start(task.id, payload.sync)
    if payload.sync:
        db.refresh(task)
    return task


@router.get("", response_model=list[AcquisitionTaskOut])
def list_acquisition_tasks(
    is_demo: bool | None = Query(default=None),
    include_demo: bool = Query(default=True),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
):
    stmt = (
        select(AcquisitionTask).order_by(desc(AcquisitionTask.created_at)).limit(limit)
    )
    if is_demo is not None:
        stmt = stmt.where(AcquisitionTask.is_demo.is_(is_demo))
    elif not include_demo:
        stmt = stmt.where(AcquisitionTask.is_demo.is_(False))
    return db.execute(stmt).scalars().all()


@router.get("/{task_id}", response_model=AcquisitionTaskDetailOut)
def get_acquisition_task(task_id: uuid.UUID, db: Session = Depends(get_db)):
    task = db.get(AcquisitionTask, task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="Acquisition task not found")

    leads = (
        db.execute(
            select(Lead)
            .options(
                selectinload(Lead.ai_enrichment),
                selectinload(Lead.outreach_plan),
                selectinload(Lead.email_verifications),
                selectinload(Lead.contacts),
                selectinload(Lead.intent_signals),
            )
            .where(Lead.task_id == task.id)
            .order_by(Lead.icp_score.desc().nullslast(), Lead.created_at.desc())
        )
        .scalars()
        .all()
    )
    out = AcquisitionTaskDetailOut.model_validate(task)
    out.leads = [LeadOut.model_validate(l) for l in leads]
    return out


@router.get("/{task_id}/events")
async def stream_task_events(task_id: uuid.UUID):
    """Server-Sent Events (SSE) endpoint streaming live stage status & funnel telemetry."""
    check_db = SessionLocal()
    try:
        initial_task = check_db.get(AcquisitionTask, task_id)
        if initial_task is None:
            raise HTTPException(status_code=404, detail="Acquisition task not found")
        initial_snapshot = serialize_task_event(initial_task)
    finally:
        check_db.close()

    async def event_generator() -> AsyncGenerator[str, None]:
        yield f"event: progress\ndata: {json.dumps(initial_snapshot, ensure_ascii=False)}\n\n"
        if initial_snapshot["terminal"]:
            yield f"event: done\ndata: {json.dumps(initial_snapshot, ensure_ascii=False)}\n\n"
            return

        redis_client = None
        pubsub = None
        try:
            redis_client = get_redis_client()
            pubsub = redis_client.pubsub(ignore_subscribe_messages=True)
            pubsub.subscribe(task_event_channel(str(task_id)))
        except Exception as exc:  # noqa: BLE001
            logger.debug("SSE Redis subscribe fallback to DB polling: %s", exc)
            pubsub = None

        last_payload_str = json.dumps(initial_snapshot, sort_keys=True)
        elapsed_ticks = 0
        max_ticks = 300  # ~5 minutes safety ceiling

        try:
            while elapsed_ticks < max_ticks:
                elapsed_ticks += 1
                msg = None
                if pubsub is not None:
                    try:
                        msg = await asyncio.to_thread(pubsub.get_message, timeout=1.0)
                    except Exception:  # noqa: BLE001
                        msg = None
                else:
                    await asyncio.sleep(1.0)

                if msg and msg.get("data"):
                    raw_data = str(msg["data"])
                    yield f"event: progress\ndata: {raw_data}\n\n"
                    try:
                        parsed = json.loads(raw_data)
                        if parsed.get("terminal"):
                            yield f"event: done\ndata: {raw_data}\n\n"
                            return
                    except ValueError:
                        pass
                    continue

                # Periodic DB consistency snapshot (also catches updates if Redis event arrived before subscribe)
                poll_db = SessionLocal()
                try:
                    t = poll_db.get(AcquisitionTask, task_id)
                    if t is None:
                        return
                    snap = serialize_task_event(t)
                finally:
                    poll_db.close()

                snap_key = json.dumps(snap, sort_keys=True)
                if snap_key != last_payload_str:
                    last_payload_str = snap_key
                    raw = json.dumps(snap, ensure_ascii=False)
                    yield f"event: progress\ndata: {raw}\n\n"
                    if snap["terminal"]:
                        yield f"event: done\ndata: {raw}\n\n"
                        return
                elif snap["terminal"]:
                    raw = json.dumps(snap, ensure_ascii=False)
                    yield f"event: done\ndata: {raw}\n\n"
                    return
                else:
                    yield ": keepalive\n\n"
        finally:
            if pubsub is not None:
                try:
                    pubsub.close()
                except Exception:  # noqa: BLE001
                    pass
            if redis_client is not None:
                try:
                    redis_client.close()
                except Exception:  # noqa: BLE001
                    pass

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/{task_id}/cancel", response_model=AcquisitionTaskOut)
def cancel_acquisition_task(task_id: uuid.UUID, db: Session = Depends(get_db)):
    """Safely request cancellation of an in-progress acquisition task."""
    task = db.get(AcquisitionTask, task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="Acquisition task not found")

    if task.status in TERMINAL_TASK_STATUSES:
        return task

    task.cancel_requested = True
    set_task_cancel_flag(str(task_id), cancelled=True)

    # Mark cancelled immediately so UI reflects stop without hanging
    stages = dict(task.stage_status_json or default_stage_status())
    for k, v in list(stages.items()):
        if v in ("pending", "in_progress"):
            stages[k] = "cancelled"
    task.stage_status_json = stages
    task.status = AcquisitionTaskStatus.CANCELLED.value
    task.completed_at = dt.datetime.now(dt.timezone.utc)
    task.current_step = (
        "任务已手动取消，已完成企业已保留，可随时点击「重试失败项」继续未完成部分"
    )
    db.commit()
    db.refresh(task)
    publish_task_event(str(task.id), serialize_task_event(task))
    return task


@router.post("/{task_id}/retry-failed", response_model=AcquisitionTaskOut)
def retry_failed_task_leads(
    task_id: uuid.UUID,
    sync: bool = Query(default=False),
    db: Session = Depends(get_db),
):
    """Retry ONLY failed or pending leads in this task without re-running completed leads."""
    task = db.get(AcquisitionTask, task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="Acquisition task not found")

    if task.status in (
        AcquisitionTaskStatus.DISCOVERING.value,
        AcquisitionTaskStatus.RESEARCHING.value,
        AcquisitionTaskStatus.GENERATING_PLANS.value,
    ):
        raise HTTPException(
            status_code=409, detail="任务正在执行中，请等待完成或先取消后再重试。"
        )

    task.cancel_requested = False
    task.completed_at = None
    task.status = "RESEARCHING"
    task.current_step = "已加入重试队列"
    jobs.enqueue(db, task, retry=True)
    db.commit()
    set_task_cancel_flag(str(task_id), cancelled=False)
    jobs.start(task_id, sync)
    db.refresh(task)
    return task


@router.post("/{task_id}/research", response_model=AcquisitionTaskOut)
async def research_task_leads(
    task_id: uuid.UUID,
    only_unresearched: bool = Query(default=False),
    db: Session = Depends(get_db),
):
    task = db.get(AcquisitionTask, task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="Acquisition task not found")

    leads = (
        db.execute(
            select(Lead)
            .options(selectinload(Lead.ai_enrichment))
            .where(Lead.task_id == task.id)
            .order_by(Lead.created_at.asc())
        )
        .scalars()
        .all()
    )
    if only_unresearched:
        leads = [l for l in leads if l.research_status != "COMPLETED"]

    task.status = AcquisitionTaskStatus.RESEARCHING.value
    task.current_step = f"正在批量研究 {len(leads)} 家客户..."
    db.commit()

    for idx, lead in enumerate(leads, start=1):
        try:
            await research_lead_for_studio(
                db,
                lead,
                my_product=task.my_product,
                target_industry=task.target_industry,
                refresh_parent_task=False,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("Task research skipped lead %s: %s", lead.id, exc)
            db.rollback()
            task = db.get(AcquisitionTask, task_id) or task
        task.current_step = f"已完成客户研究与验邮（{idx}/{len(leads)}）"
        db.commit()

    refresh_task_counters(db, task.id)
    task = db.get(AcquisitionTask, task_id) or task
    task.status = (
        AcquisitionTaskStatus.PARTIAL_FAILED.value
        if task.failed_count > 0
        else AcquisitionTaskStatus.COMPLETED.value
    )
    task.completed_at = dt.datetime.now(dt.timezone.utc)
    task.current_step = f"批量研究完成：已研究 {task.researched_count} 家 · 高匹配 {task.qualified_count} 家"
    db.commit()
    db.refresh(task)
    publish_task_event(str(task.id), serialize_task_event(task))
    return task


@router.post("/{task_id}/generate-plans", response_model=AcquisitionTaskOut)
def generate_plans_for_task(
    task_id: uuid.UUID,
    min_score: int = Query(default=0, ge=0, le=100),
    db: Session = Depends(get_db),
):
    task = db.get(AcquisitionTask, task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="Acquisition task not found")

    leads = (
        db.execute(
            select(Lead)
            .where(Lead.task_id == task.id)
            .order_by(Lead.icp_score.desc().nullslast())
        )
        .scalars()
        .all()
    )
    targets = [l for l in leads if (l.icp_score is None or l.icp_score >= min_score)]

    task.status = AcquisitionTaskStatus.GENERATING_PLANS.value
    task.current_step = f"正在批量生成 {len(targets)} 份开发方案..."
    db.commit()

    for lead in targets:
        generate_outreach_plan_for_lead(db, lead, my_product=task.my_product)

    refresh_task_counters(db, task.id)
    task = db.get(AcquisitionTask, task_id) or task
    stages = dict(task.stage_status_json or default_stage_status())
    stages["outreach_plan"] = "done"
    task.stage_status_json = stages
    task.status = (
        AcquisitionTaskStatus.PARTIAL_FAILED.value
        if task.failed_count > 0
        else AcquisitionTaskStatus.COMPLETED.value
    )
    task.completed_at = dt.datetime.now(dt.timezone.utc)
    task.current_step = f"已生成 {task.plans_generated_count} 份开发方案"
    db.commit()
    db.refresh(task)
    publish_task_event(str(task.id), serialize_task_event(task))
    return task
