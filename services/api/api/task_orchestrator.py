"""Production async task orchestrator for B2B Lead Studio:
- Controlled concurrency via asyncio.Semaphore(5)
- Per-lead fault isolation (single failure never aborts batch)
- Redis + DB cooperative cancellation
- Failed-only retry without double-charging completed leads
- Real-time funnel telemetry broadcast via Redis Pub/Sub for SSE consumers
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
import threading
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from b2b_core.database import SessionLocal
from b2b_core.enums import AcquisitionTaskStatus, DiscoverySourceChannel
from b2b_core.models import AcquisitionTask, Lead
from b2b_core.queues import (
    QUEUE_ACQUISITION_TASK,
    enqueue_job,
    get_redis_client,
    is_task_cancel_flagged,
    publish_task_event,
    set_task_cancel_flag,
)
from api.discovery import (
    DiscoveryProviderError,
    discover_multi_source,
    normalize_selected_sources,
    persist_discovered_businesses,
)
from api.outreach_planner import (
    generate_outreach_plan_for_lead,
    refresh_task_counters,
    research_lead_for_studio,
)

logger = logging.getLogger(__name__)

RESEARCH_CONCURRENCY = 5
PER_LEAD_TIMEOUT_SECONDS = 45.0

TERMINAL_TASK_STATUSES = {
    AcquisitionTaskStatus.COMPLETED.value,
    AcquisitionTaskStatus.PARTIAL_FAILED.value,
    AcquisitionTaskStatus.CANCELLED.value,
    AcquisitionTaskStatus.FAILED.value,
}


def default_stage_status() -> dict[str, str]:
    return {
        "discover": "pending",
        "dedup": "pending",
        "crawl_extract": "pending",
        "verify_email": "pending",
        "ai_score": "pending",
        "outreach_plan": "pending",
    }


def serialize_task_event(task: AcquisitionTask) -> dict[str, Any]:
    return {
        "id": str(task.id),
        "is_demo": bool(task.is_demo),
        "status": task.status,
        "current_step": task.current_step,
        "discovered_count": int(task.discovered_count or 0),
        "deduped_count": int(task.deduped_count or 0),
        "contacts_extracted_count": int(task.contacts_extracted_count or 0),
        "verified_valid_count": int(task.verified_valid_count or 0),
        "risky_or_invalid_count": int(task.risky_or_invalid_count or 0),
        "researched_count": int(task.researched_count or 0),
        "qualified_count": int(task.qualified_count or 0),
        "plans_generated_count": int(task.plans_generated_count or 0),
        "failed_count": int(task.failed_count or 0),
        "cancel_requested": bool(task.cancel_requested),
        "stage_status_json": dict(task.stage_status_json or default_stage_status()),
        "error_message": task.error_message,
        "completed_at": task.completed_at.isoformat() if task.completed_at else None,
        "terminal": task.status in TERMINAL_TASK_STATUSES,
    }


def _set_stages(task: AcquisitionTask, updates: dict[str, str]) -> None:
    current = dict(task.stage_status_json or default_stage_status())
    current.update(updates)
    task.stage_status_json = current


def _is_cancelled(task_id: uuid.UUID) -> bool:
    if is_task_cancel_flagged(str(task_id)):
        return True
    check_db = SessionLocal()
    try:
        task = check_db.get(AcquisitionTask, task_id)
        return bool(task and (task.cancel_requested or task.status == AcquisitionTaskStatus.CANCELLED.value))
    finally:
        check_db.close()


def _emit_task_snapshot(db: Session, task: AcquisitionTask) -> None:
    db.commit()
    db.refresh(task)
    publish_task_event(str(task.id), serialize_task_event(task))


def _mark_cancelled(db: Session, task_id: uuid.UUID) -> AcquisitionTask | None:
    task = db.get(AcquisitionTask, task_id)
    if task is None:
        return None
    refresh_task_counters(db, task_id)
    task = db.get(AcquisitionTask, task_id)
    if task is None:
        return None
    stages = dict(task.stage_status_json or default_stage_status())
    for k, v in list(stages.items()):
        if v in ("pending", "in_progress"):
            stages[k] = "cancelled"
    task.stage_status_json = stages
    task.status = AcquisitionTaskStatus.CANCELLED.value
    task.cancel_requested = True
    task.completed_at = dt.datetime.now(dt.timezone.utc)
    task.current_step = (
        f"任务已安全中止：已发现 {task.discovered_count} 家 · 已研究 {task.researched_count} 家 · "
        f"未完成企业可随时点击「重试失败项」继续"
    )
    _emit_task_snapshot(db, task)
    return task


async def _research_single_lead_isolated(
    *,
    task_id: uuid.UUID,
    lead_id: uuid.UUID,
    my_product: str,
    target_industry: str,
    deep_website_crawl: bool,
    semaphore: asyncio.Semaphore,
    progress_lock: asyncio.Lock,
    total_targets: int,
    completed_counter: list[int],
) -> bool:
    """Research one lead inside an isolated DB session under Semaphore(5) concurrency control."""
    async with semaphore:
        if _is_cancelled(task_id):
            return False

        lead_db = SessionLocal()
        succeeded = False
        try:
            lead = lead_db.get(Lead, lead_id)
            if lead is None:
                return False
            await asyncio.wait_for(
                research_lead_for_studio(
                    lead_db,
                    lead,
                    my_product=my_product,
                    target_industry=target_industry,
                    deep_website_crawl=deep_website_crawl,
                    refresh_parent_task=False,
                ),
                timeout=PER_LEAD_TIMEOUT_SECONDS,
            )
            succeeded = True
        except asyncio.TimeoutError:
            lead_db.rollback()
            lead = lead_db.get(Lead, lead_id)
            if lead is not None:
                lead.research_status = "FAILED"
                lead.research_error = f"研究超时（>{int(PER_LEAD_TIMEOUT_SECONDS)}s）"
                lead_db.commit()
            logger.warning("Lead %s research timed out in task %s", lead_id, task_id)
        except Exception as exc:  # noqa: BLE001
            lead_db.rollback()
            lead = lead_db.get(Lead, lead_id)
            if lead is not None:
                lead.research_status = "FAILED"
                lead.research_error = str(exc)[:500]
                lead_db.commit()
            logger.warning("Lead %s research failed in task %s: %s", lead_id, task_id, exc)
        finally:
            lead_db.close()

        async with progress_lock:
            completed_counter[0] += 1
            upd_db = SessionLocal()
            try:
                task = refresh_task_counters(upd_db, task_id)
                if task is not None and not task.cancel_requested:
                    task.current_step = (
                        f"并发研究与验邮中（{completed_counter[0]}/{total_targets}）· "
                        f"有效邮箱 {task.verified_valid_count} · 高匹配 {task.qualified_count}"
                        + (f" · 失败 {task.failed_count}" if task.failed_count else "")
                    )
                    _emit_task_snapshot(upd_db, task)
            finally:
                upd_db.close()

        return succeeded


async def _generate_plan_isolated(
    *,
    task_id: uuid.UUID,
    lead_id: uuid.UUID,
    my_product: str,
    semaphore: asyncio.Semaphore,
    progress_lock: asyncio.Lock,
    total_targets: int,
    completed_counter: list[int],
) -> bool:
    async with semaphore:
        if _is_cancelled(task_id):
            return False

        plan_db = SessionLocal()
        succeeded = False
        try:
            lead = plan_db.get(Lead, lead_id)
            if lead is None:
                return False
            await asyncio.to_thread(generate_outreach_plan_for_lead, plan_db, lead, my_product=my_product)
            succeeded = True
        except Exception as exc:  # noqa: BLE001
            plan_db.rollback()
            logger.warning("Plan generation failed for lead %s in task %s: %s", lead_id, task_id, exc)
        finally:
            plan_db.close()

        async with progress_lock:
            completed_counter[0] += 1
            upd_db = SessionLocal()
            try:
                task = refresh_task_counters(upd_db, task_id)
                if task is not None and not task.cancel_requested:
                    task.current_step = (
                        f"正在批量生成开发方案（{completed_counter[0]}/{total_targets}）"
                    )
                    _emit_task_snapshot(upd_db, task)
            finally:
                upd_db.close()

        return succeeded


async def run_acquisition_task_async(
    task_id: uuid.UUID,
    *,
    auto_research: bool = True,
    auto_generate_plans: bool = False,
    concurrency: int = RESEARCH_CONCURRENCY,
) -> AcquisitionTask | None:
    """Execute full 6-stage acquisition pipeline asynchronously with Semaphore concurrency & SSE telemetry."""
    db = SessionLocal()
    try:
        task = db.get(AcquisitionTask, task_id)
        if task is None:
            return None

        sources = normalize_selected_sources(task.sources_json)
        task.sources_json = sources
        deep_website_crawl = DiscoverySourceChannel.COMPANY_WEBSITE.value in sources

        # Stage 1: Discovery
        task.status = AcquisitionTaskStatus.DISCOVERING.value
        task.error_message = None
        _set_stages(task, {**default_stage_status(), "discover": "in_progress"})
        task.current_step = f"正在从 {len(sources)} 个数据源发现「{task.country_market} · {task.target_industry}」目标企业..."
        _emit_task_snapshot(db, task)

        if _is_cancelled(task_id):
            return _mark_cancelled(db, task_id)

        businesses, is_demo, channel_warnings = await asyncio.to_thread(
            discover_multi_source,
            db,
            country_market=task.country_market,
            target_industry=task.target_industry,
            my_product=task.my_product,
            target_count=task.target_count,
            sources=sources,
        )
        task = db.get(AcquisitionTask, task_id)
        if task is None:
            return None
        task.is_demo = is_demo

        if _is_cancelled(task_id):
            return _mark_cancelled(db, task_id)

        # Stage 2: Cross-source deduplication & persistence
        _set_stages(task, {"discover": "done", "dedup": "in_progress"})
        task.current_step = f"已拉取 {len(businesses)} 条候选企业，正在跨源去重入库..."
        _emit_task_snapshot(db, task)

        leads, deduped_count = persist_discovered_businesses(
            db,
            task=task,
            businesses=businesses,
            is_demo=is_demo,
        )
        lead_ids = [l.id for l in leads]
        refresh_task_counters(db, task_id)
        task = db.get(AcquisitionTask, task_id)
        if task is None:
            return None
        _set_stages(task, {"dedup": "done"})
        if channel_warnings:
            task.error_message = "部分数据源提示：" + "；".join(channel_warnings)
        task.current_step = (
            f"去重入库完成：入库 {len(leads)} 家（跨源去重过滤 {deduped_count} 家）"
        )
        _emit_task_snapshot(db, task)

        # Stages 3, 4, 5: Website Crawl + Go Email Verification + AI Procurement Fit Scoring
        if auto_research and lead_ids:
            if _is_cancelled(task_id):
                return _mark_cancelled(db, task_id)

            task.status = AcquisitionTaskStatus.RESEARCHING.value
            _set_stages(
                task,
                {
                    "crawl_extract": "in_progress",
                    "verify_email": "in_progress",
                    "ai_score": "in_progress",
                },
            )
            task.current_step = f"正在并发抓取官网、Go 验邮并评分（0/{len(lead_ids)}）..."
            _emit_task_snapshot(db, task)

            semaphore = asyncio.Semaphore(max(1, concurrency))
            progress_lock = asyncio.Lock()
            counter = [0]
            await asyncio.gather(
                *[
                    _research_single_lead_isolated(
                        task_id=task_id,
                        lead_id=lid,
                        my_product=task.my_product,
                        target_industry=task.target_industry,
                        deep_website_crawl=deep_website_crawl,
                        semaphore=semaphore,
                        progress_lock=progress_lock,
                        total_targets=len(lead_ids),
                        completed_counter=counter,
                    )
                    for lid in lead_ids
                ]
            )
            db.commit()
            db.expire_all()

            if _is_cancelled(task_id):
                return _mark_cancelled(db, task_id)

            task = refresh_task_counters(db, task_id)
            if task is None:
                return None
            stage_state = "partial_failed" if task.failed_count > 0 else "done"
            _set_stages(
                task,
                {
                    "crawl_extract": stage_state,
                    "verify_email": stage_state,
                    "ai_score": stage_state,
                },
            )
            _emit_task_snapshot(db, task)
        else:
            _set_stages(
                task,
                {
                    "crawl_extract": "pending",
                    "verify_email": "pending",
                    "ai_score": "pending",
                },
            )
            _emit_task_snapshot(db, task)

        # Stage 6: Generate Outreach Plans
        if auto_generate_plans and lead_ids:
            if _is_cancelled(task_id):
                return _mark_cancelled(db, task_id)

            task = db.get(AcquisitionTask, task_id)
            if task is None:
                return None
            task.status = AcquisitionTaskStatus.GENERATING_PLANS.value
            _set_stages(task, {"outreach_plan": "in_progress"})
            qualified_leads = (
                db.execute(
                    select(Lead)
                    .where(
                        Lead.task_id == task_id,
                        Lead.research_status != "FAILED",
                    )
                    .order_by(Lead.icp_score.desc().nullslast())
                )
                .scalars()
                .all()
            )
            plan_targets = [
                l.id for l in qualified_leads if (l.icp_score is None or l.icp_score >= 65)
            ][: min(len(qualified_leads), 15)]

            task.current_step = f"正在为 {len(plan_targets)} 家高匹配企业并发生成开发方案..."
            _emit_task_snapshot(db, task)

            semaphore = asyncio.Semaphore(max(1, concurrency))
            progress_lock = asyncio.Lock()
            counter = [0]
            await asyncio.gather(
                *[
                    _generate_plan_isolated(
                        task_id=task_id,
                        lead_id=lid,
                        my_product=task.my_product,
                        semaphore=semaphore,
                        progress_lock=progress_lock,
                        total_targets=len(plan_targets),
                        completed_counter=counter,
                    )
                    for lid in plan_targets
                ]
            )
            db.commit()
            db.expire_all()

            if _is_cancelled(task_id):
                return _mark_cancelled(db, task_id)

            task = refresh_task_counters(db, task_id)
            if task is None:
                return None
            _set_stages(task, {"outreach_plan": "done"})
            _emit_task_snapshot(db, task)

        # Finalize status
        task = refresh_task_counters(db, task_id)
        if task is None:
            return None
        if _is_cancelled(task_id):
            return _mark_cancelled(db, task_id)

        task.completed_at = dt.datetime.now(dt.timezone.utc)
        if task.failed_count > 0:
            task.status = AcquisitionTaskStatus.PARTIAL_FAILED.value
            task.current_step = (
                f"部分完成：发现 {task.discovered_count} 家 · 研究成功 {task.researched_count} 家 · "
                f"失败 {task.failed_count} 家（可点击「重试失败项」）"
            )
        else:
            task.status = AcquisitionTaskStatus.COMPLETED.value
            task.current_step = (
                f"任务完成：发现 {task.discovered_count} 家 · 去重 {task.deduped_count} 家 · "
                f"有效邮箱 {task.verified_valid_count} · 高匹配 {task.qualified_count} · 方案 {task.plans_generated_count} 份"
            )
        _emit_task_snapshot(db, task)
        return task

    except DiscoveryProviderError as exc:
        db.rollback()
        task = db.get(AcquisitionTask, task_id)
        if task is not None:
            _set_stages(task, {"discover": "partial_failed"})
            task.status = AcquisitionTaskStatus.FAILED.value
            task.error_message = str(exc)
            task.current_step = "采集源执行失败"
            task.completed_at = dt.datetime.now(dt.timezone.utc)
            _emit_task_snapshot(db, task)
        return task
    except Exception as exc:  # noqa: BLE001
        logger.exception("Acquisition task %s crashed", task_id)
        db.rollback()
        task = db.get(AcquisitionTask, task_id)
        if task is not None:
            task.status = AcquisitionTaskStatus.FAILED.value
            task.error_message = str(exc)
            task.current_step = "任务执行异常"
            task.completed_at = dt.datetime.now(dt.timezone.utc)
            _emit_task_snapshot(db, task)
        return task
    finally:
        db.close()


async def retry_failed_leads_async(
    task_id: uuid.UUID,
    *,
    concurrency: int = RESEARCH_CONCURRENCY,
) -> AcquisitionTask | None:
    """Retry ONLY FAILED or PENDING leads in the task (never re-runs COMPLETED leads)."""
    db = SessionLocal()
    try:
        task = db.get(AcquisitionTask, task_id)
        if task is None:
            return None

        set_task_cancel_flag(str(task_id), cancelled=False)
        task.cancel_requested = False
        task.completed_at = None

        targets = (
            db.execute(
                select(Lead).where(
                    Lead.task_id == task_id,
                    Lead.research_status.in_(["FAILED", "PENDING"]),
                )
            )
            .scalars()
            .all()
        )
        target_ids = [l.id for l in targets]
        if not target_ids:
            task = refresh_task_counters(db, task_id) or task
            task.status = AcquisitionTaskStatus.COMPLETED.value
            task.completed_at = dt.datetime.now(dt.timezone.utc)
            task.current_step = "无失败或待处理企业，全部客户已完成研究。"
            _emit_task_snapshot(db, task)
            return task

        sources = normalize_selected_sources(task.sources_json)
        deep_website_crawl = DiscoverySourceChannel.COMPANY_WEBSITE.value in sources

        task.status = AcquisitionTaskStatus.RESEARCHING.value
        _set_stages(
            task,
            {
                "crawl_extract": "in_progress",
                "verify_email": "in_progress",
                "ai_score": "in_progress",
            },
        )
        task.current_step = f"正在重试 {len(target_ids)} 家失败/未完成企业（已完成的企业自动跳过）..."
        _emit_task_snapshot(db, task)

        semaphore = asyncio.Semaphore(max(1, concurrency))
        progress_lock = asyncio.Lock()
        counter = [0]
        await asyncio.gather(
            *[
                _research_single_lead_isolated(
                    task_id=task_id,
                    lead_id=lid,
                    my_product=task.my_product,
                    target_industry=task.target_industry,
                    deep_website_crawl=deep_website_crawl,
                    semaphore=semaphore,
                    progress_lock=progress_lock,
                    total_targets=len(target_ids),
                    completed_counter=counter,
                )
                for lid in target_ids
            ]
        )

        if _is_cancelled(task_id):
            return _mark_cancelled(db, task_id)

        task = refresh_task_counters(db, task_id)
        if task is None:
            return None
        stage_state = "partial_failed" if task.failed_count > 0 else "done"
        _set_stages(
            task,
            {
                "crawl_extract": stage_state,
                "verify_email": stage_state,
                "ai_score": stage_state,
            },
        )
        task.completed_at = dt.datetime.now(dt.timezone.utc)
        if task.failed_count > 0:
            task.status = AcquisitionTaskStatus.PARTIAL_FAILED.value
            task.current_step = f"重试完成：仍有 {task.failed_count} 家企业研究失败，其余 {task.researched_count} 家已成功"
        else:
            task.status = AcquisitionTaskStatus.COMPLETED.value
            task.current_step = (
                f"重试成功：全部 {task.researched_count} 家企业研究完成 · "
                f"有效邮箱 {task.verified_valid_count} · 高匹配 {task.qualified_count}"
            )
        _emit_task_snapshot(db, task)
        return task
    finally:
        db.close()


def launch_acquisition_task_background(
    task_id: uuid.UUID,
    *,
    auto_research: bool,
    auto_generate_plans: bool,
) -> None:
    """Enqueue job metadata onto Redis and start non-blocking async runner thread."""
    try:
        r = get_redis_client()
        try:
            enqueue_job(
                r,
                QUEUE_ACQUISITION_TASK,
                {
                    "task_id": str(task_id),
                    "auto_research": auto_research,
                    "auto_generate_plans": auto_generate_plans,
                },
            )
        finally:
            r.close()
    except Exception as exc:  # noqa: BLE001
        logger.debug("Redis enqueue_job skipped: %s", exc)

    def _runner() -> None:
        asyncio.run(
            run_acquisition_task_async(
                task_id,
                auto_research=auto_research,
                auto_generate_plans=auto_generate_plans,
            )
        )

    thread = threading.Thread(target=_runner, name=f"acq-task-{str(task_id)[:8]}", daemon=True)
    thread.start()


def launch_retry_failed_background(task_id: uuid.UUID) -> None:
    def _runner() -> None:
        asyncio.run(retry_failed_leads_async(task_id))

    thread = threading.Thread(target=_runner, name=f"acq-retry-{str(task_id)[:8]}", daemon=True)
    thread.start()
