"""Redis queue consumer for asynchronous lead enrichment jobs."""

from __future__ import annotations

import json
import logging
import time
import uuid

from sqlalchemy import select, text

from b2b_core.database import SessionLocal
from b2b_core import policy
from b2b_core.models import Lead
from b2b_core.queues import QUEUE_ENRICH_DLQ, QUEUE_ENRICH_LEAD, get_redis_client
from enricher.pipeline import enrich_lead

logger = logging.getLogger(__name__)


def process_one_job(raw_payload: str) -> bool:
    data = json.loads(raw_payload)
    lead_id = uuid.UUID(str(data["lead_id"]))
    with SessionLocal() as db:
        lead = db.execute(select(Lead).where(Lead.id == lead_id)).scalar_one_or_none()
        if lead is None:
            logger.warning("Enrich job skipped: lead_id=%s not found", lead_id)
            return False
        job_id = data.get("job_id")
        if job_id and not policy.reserve(
            db, policy.key("enrich", job_id), "enrichment", "DONE"
        ):
            return True
        # The pipeline commits the receipt with the result.
        enrich_lead(db, lead)
        db.commit()
        logger.info("Enriched lead_id=%s", lead.id)
        return True


def consume(client, poll_timeout):
    pending = QUEUE_ENRICH_LEAD + ":processing"
    # Only one legacy consumer may recover the in-flight list at a time.
    with SessionLocal() as guard:
        if not guard.scalar(
            text(
                "select pg_try_advisory_xact_lock(hashtextextended('legacy-enrich',0))"
            )
        ):
            time.sleep(1)
            return
        payload = client.lindex(pending, 0) or client.blmove(
            QUEUE_ENRICH_LEAD, pending, poll_timeout, "LEFT", "RIGHT"
        )
        if payload is None:
            return
        failure = None
        try:
            if not process_one_job(payload):
                failure = "Lead missing"
        except Exception as exc:
            failure = type(exc).__name__
        with client.pipeline() as pipe:
            if failure:
                pipe.rpush(
                    QUEUE_ENRICH_DLQ, json.dumps({"payload": payload, "error": failure})
                )
            pipe.lrem(pending, 1, payload)
            pipe.execute()


def run_worker_forever(poll_timeout: int = 5) -> None:
    policy.validate_startup(operator=False)
    client = get_redis_client()
    while True:
        try:
            consume(client, poll_timeout)
        except Exception as exc:
            logger.error("Enrichment queue unavailable: %s", type(exc).__name__)
            time.sleep(2)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    run_worker_forever()
