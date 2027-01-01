"""Postgres is the durable queue. Redis is only used for telemetry and cancellation."""

import asyncio
import logging
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

from b2b_core.database import SessionLocal
from b2b_core.models import AcquisitionTask
from b2b_core.phase0_schema import jobs
from b2b_core.policy import enabled, mode, require, sources
from sqlalchemy import or_, select, text, update
from sqlalchemy.dialects.postgresql import insert

from api.task_orchestrator import retry_failed_leads_async, run_acquisition_task_async

pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="crm-task")
logger = logging.getLogger(__name__)


def enqueue(db, task, **payload):
    db.flush()
    stmt = insert(jobs).values(task_id=task.id, payload=payload, state="READY")
    result = db.execute(
        stmt.on_conflict_do_update(
            index_elements=["task_id"],
            set_={
                "payload": payload,
                "state": "READY",
                "attempts": 0,
                "owner": None,
                "lease_until": None,
            },
            where=jobs.c.state.in_(["DONE", "FAILED", "CANCELLED"]),
        ).returning(jobs.c.task_id)
    )
    require(result.scalar_one_or_none() is not None, "Task is already queued")


def start(task_id, sync):
    if sync:
        execute(task_id)
    elif not enabled("CRM_DEDICATED_WORKER"):
        pool.submit(execute, task_id)


def candidates():
    return or_(
        jobs.c.state == "READY",
        (jobs.c.state == "RUNNING") & (jobs.c.lease_until < datetime.now(UTC)),
    )


def execute(task_id=None):
    # A separate transaction pins one advisory lock while per-stage sessions commit.
    # PostgreSQL releases it on process loss. A slow worker never loses its claim to a timer.
    with SessionLocal() as guard, SessionLocal() as db:
        stmt = (
            select(jobs)
            .where(candidates())
            .order_by(jobs.c.created_at)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if task_id:
            stmt = stmt.where(jobs.c.task_id == task_id)
        row = db.execute(stmt).mappings().first()
        if not row:
            return False
        tid = row["task_id"]
        if not guard.scalar(
            text("select pg_try_advisory_xact_lock(hashtextextended(:key,0))"),
            {"key": "task/" + str(tid)},
        ):
            db.execute(
                update(jobs)
                .where(jobs.c.task_id == tid)
                .values(lease_until=datetime.now(UTC) + timedelta(seconds=30))
            )
            db.commit()
            return False
        task = db.get(AcquisitionTask, tid)
        target = update(jobs).where(jobs.c.task_id == tid)
        if not task:
            return False
        if task.cancel_requested or task.status in {
            "CANCELLED",
            "COMPLETED",
            "FAILED",
            "PARTIAL_FAILED",
        }:
            db.execute(
                target.values(
                    state="CANCELLED"
                    if task.cancel_requested
                    else "FAILED"
                    if task.status == "FAILED"
                    else "DONE"
                )
            )
            db.commit()
            return True
        owner = str(uuid.uuid4())
        db.execute(
            target.values(
                state="RUNNING",
                owner=owner,
                attempts=row["attempts"] + 1,
                lease_until=datetime.now(UTC) + timedelta(seconds=90),
            )
        )
        db.commit()
        state = "FAILED"
        try:
            require(row["attempts"] < 3, "Recovery limit reached")
            require(task.is_demo == (mode(db)[0] == "DEMO"), "Runtime mode changed")
            if not task.is_demo:
                require(
                    task.source_policy == sources(task.sources_json),
                    "Source grant changed",
                )
            db.rollback()
            opts = dict(row["payload"])
            retry = opts.pop("retry", False)
            outcome = asyncio.run(
                retry_failed_leads_async(tid)
                if retry
                else run_acquisition_task_async(tid, **opts)
            )
            state = (
                "CANCELLED"
                if not outcome or outcome.cancel_requested
                else "FAILED"
                if outcome.status == "FAILED"
                else "DONE"
            )
        except Exception as exc:
            db.rollback()
            task = db.get(AcquisitionTask, tid)
            if task and not task.cancel_requested:
                task.status = "FAILED"
                task.error_message = (
                    f"任务终止，请核对来源授权和运行模式 ({type(exc).__name__})"
                )
                task.completed_at = datetime.now(UTC)
        db.execute(
            target.where(jobs.c.owner == owner).values(state=state, lease_until=None)
        )
        db.commit()
        return True


def main():
    from b2b_core.policy import validate_startup

    from api.buyers.discovery import tick

    validate_startup()
    while True:
        try:
            ran = execute()
            with SessionLocal() as db:
                searched = tick(db)
            if not ran and not searched:
                time.sleep(1)
        except Exception as exc:
            logger.error("Queue unavailable: %s", type(exc).__name__)
            time.sleep(5)


if __name__ == "__main__":
    main()
