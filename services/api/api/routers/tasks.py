"""End-to-end acquisition task orchestration router (POST /api/tasks, progress tracking, batch research & plans)."""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from sqlalchemy import desc, select
from sqlalchemy.orm import Session, selectinload

from b2b_core.database import SessionLocal, get_db
from b2b_core.enums import AcquisitionTaskStatus
from b2b_core.models import AcquisitionTask, Lead
from b2b_core.system_settings import get_or_create_system_settings
from api.discovery import (
    DiscoveryProviderError,
    get_discovery_provider,
    persist_discovered_businesses,
)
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

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/tasks", tags=["tasks"])


def _execute_task_pipeline(
    db: Session,
    task_id: uuid.UUID,
    *,
    auto_research: bool,
    auto_generate_plans: bool,
) -> AcquisitionTask:
    task = db.get(AcquisitionTask, task_id)
    if task is None:
        raise ValueError(f"AcquisitionTask {task_id} not found")

    try:
        task.status = AcquisitionTaskStatus.DISCOVERING.value
        task.current_step = f"正在从目标市场「{task.country_market}」发现潜在企业..."
        task.error_message = None
        db.commit()

        provider, is_demo = get_discovery_provider(db)
        task.is_demo = is_demo
        businesses = provider.discover(
            country_market=task.country_market,
            target_industry=task.target_industry,
            my_product=task.my_product,
            target_count=task.target_count,
        )
        leads, skipped_dupes = persist_discovered_businesses(
            db,
            task=task,
            businesses=businesses,
            is_demo=is_demo,
        )
        task.current_step = (
            f"已发现并去重入库 {len(leads)} 家企业"
            + (f"（跳过重复 {skipped_dupes} 家）" if skipped_dupes else "")
        )
        db.commit()

        if auto_research and leads:
            task.status = AcquisitionTaskStatus.RESEARCHING.value
            task.current_step = f"正在分析官网、验证邮箱并计算采购匹配度（0/{len(leads)}）..."
            db.commit()

            for idx, lead in enumerate(leads, start=1):
                try:
                    asyncio.run(
                        research_lead_for_studio(
                            db,
                            lead,
                            my_product=task.my_product,
                            target_industry=task.target_industry,
                        )
                    )
                except Exception as exc:  # noqa: BLE001
                    logger.warning("Research failed for lead %s in task %s: %s", lead.id, task.id, exc)
                    db.rollback()
                    task = db.get(AcquisitionTask, task_id) or task
                task.current_step = f"已完成官网分析与验邮评分（{idx}/{len(leads)}）"
                db.commit()
            refresh_task_counters(db, task.id)

        if auto_generate_plans and leads:
            task = db.get(AcquisitionTask, task_id) or task
            task.status = AcquisitionTaskStatus.GENERATING_PLANS.value
            # Generate plans for top qualified leads (or up to 10 in auto mode to keep response snappy)
            task_leads = (
                db.execute(
                    select(Lead)
                    .options(selectinload(Lead.ai_enrichment))
                    .where(Lead.task_id == task.id)
                    .order_by(Lead.icp_score.desc().nullslast())
                )
                .scalars()
                .all()
            )
            targets = [
                l for l in task_leads if (l.icp_score is None or l.icp_score >= 65)
            ][: min(len(task_leads), 10)]
            task.current_step = f"正在为 {len(targets)} 家高匹配企业生成个性化开发方案..."
            db.commit()

            for idx, lead in enumerate(targets, start=1):
                try:
                    generate_outreach_plan_for_lead(db, lead, my_product=task.my_product)
                except Exception as exc:  # noqa: BLE001
                    logger.warning("Outreach plan failed for lead %s: %s", lead.id, exc)
                    db.rollback()
                    task = db.get(AcquisitionTask, task_id) or task
                task.current_step = f"已生成开发方案（{idx}/{len(targets)}）"
                db.commit()
            refresh_task_counters(db, task.id)

        task = db.get(AcquisitionTask, task_id) or task
        task.status = AcquisitionTaskStatus.COMPLETED.value
        task.completed_at = dt.datetime.now(dt.timezone.utc)
        task.current_step = (
            f"任务完成：发现 {task.discovered_count} 家 · 已研究 {task.researched_count} 家 · "
            f"高匹配 {task.qualified_count} 家 · 方案 {task.plans_generated_count} 份"
        )
        db.commit()
        db.refresh(task)
        return task

    except DiscoveryProviderError as exc:
        db.rollback()
        task = db.get(AcquisitionTask, task_id)
        if task is not None:
            task.status = AcquisitionTaskStatus.FAILED.value
            task.error_message = str(exc)
            task.current_step = "采集源执行失败"
            task.completed_at = dt.datetime.now(dt.timezone.utc)
            db.commit()
            db.refresh(task)
        return task  # type: ignore[return-value]
    except Exception as exc:  # noqa: BLE001
        logger.exception("Acquisition task %s crashed", task_id)
        db.rollback()
        task = db.get(AcquisitionTask, task_id)
        if task is not None:
            task.status = AcquisitionTaskStatus.FAILED.value
            task.error_message = str(exc)
            task.current_step = "任务执行异常"
            task.completed_at = dt.datetime.now(dt.timezone.utc)
            db.commit()
            db.refresh(task)
        return task  # type: ignore[return-value]


def _run_task_in_background(
    task_id: uuid.UUID,
    auto_research: bool,
    auto_generate_plans: bool,
) -> None:
    db = SessionLocal()
    try:
        _execute_task_pipeline(
            db,
            task_id,
            auto_research=auto_research,
            auto_generate_plans=auto_generate_plans,
        )
    finally:
        db.close()


@router.post("", response_model=AcquisitionTaskOut, status_code=201)
def create_acquisition_task(
    payload: AcquisitionTaskCreateIn,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
):
    sys_cfg = get_or_create_system_settings(db)
    is_demo = sys_cfg.runtime_mode == "DEMO"

    sources = [s.strip() for s in (payload.sources or ["google_maps", "website_crawl"]) if s and s.strip()]
    task = AcquisitionTask(
        is_demo=is_demo,
        country_market=payload.country_market.strip(),
        target_industry=payload.target_industry.strip(),
        my_product=payload.my_product.strip(),
        target_count=payload.target_count,
        sources_json=sources,
        status=AcquisitionTaskStatus.DISCOVERING.value,
        current_step="任务已创建，正在启动目标企业采集...",
    )
    db.add(task)
    # Remember default product description for convenience if unset
    if not sys_cfg.default_product_desc:
        sys_cfg.default_product_desc = payload.my_product.strip()
    db.commit()
    db.refresh(task)

    if payload.sync:
        return _execute_task_pipeline(
            db,
            task.id,
            auto_research=payload.auto_research,
            auto_generate_plans=payload.auto_generate_plans,
        )

    background_tasks.add_task(
        _run_task_in_background,
        task.id,
        payload.auto_research,
        payload.auto_generate_plans,
    )
    return task


@router.get("", response_model=list[AcquisitionTaskOut])
def list_acquisition_tasks(
    is_demo: bool | None = Query(default=None),
    include_demo: bool = Query(default=True),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
):
    stmt = select(AcquisitionTask).order_by(desc(AcquisitionTask.created_at)).limit(limit)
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
        leads = [l for l in leads if l.ai_enrichment is None]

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
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("Task research skipped lead %s: %s", lead.id, exc)
            db.rollback()
            task = db.get(AcquisitionTask, task_id) or task
        task.current_step = f"已完成客户研究与验邮（{idx}/{len(leads)}）"
        db.commit()

    refresh_task_counters(db, task.id)
    task = db.get(AcquisitionTask, task_id) or task
    task.status = AcquisitionTaskStatus.COMPLETED.value
    task.completed_at = dt.datetime.now(dt.timezone.utc)
    task.current_step = f"批量研究完成：已研究 {task.researched_count} 家 · 高匹配 {task.qualified_count} 家"
    db.commit()
    db.refresh(task)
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
    task.status = AcquisitionTaskStatus.COMPLETED.value
    task.completed_at = dt.datetime.now(dt.timezone.utc)
    task.current_step = f"已生成 {task.plans_generated_count} 份开发方案"
    db.commit()
    db.refresh(task)
    return task
