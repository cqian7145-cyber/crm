"""Redis queue consumer for asynchronous lead enrichment jobs."""

from __future__ import annotations

import json
import logging
import time
import uuid

from sqlalchemy import select

from b2b_core.database import SessionLocal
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
        summary = enrich_lead(db, lead)
        logger.info(
            "Enriched lead_id=%s status=%s primary_email=%s",
            summary.lead_id,
            summary.lead_status,
            summary.primary_email,
        )
        return True


def run_worker_forever(poll_timeout: int = 5) -> None:
    client = get_redis_client()
    logger.info("Enricher worker listening on Redis queue %s", QUEUE_ENRICH_LEAD)
    while True:
        try:
            item = client.blpop(QUEUE_ENRICH_LEAD, timeout=poll_timeout)
            if not item:
                continue
            _, payload = item
            try:
                process_one_job(payload)
            except Exception as exc:  # noqa: BLE001
                logger.exception("Failed enrichment job %s: %s", payload, exc)
                client.rpush(QUEUE_ENRICH_DLQ, json.dumps({"payload": payload, "error": str(exc)}))
        except Exception as exc:  # noqa: BLE001
            logger.error("Redis worker loop error: %s", exc)
            time.sleep(2)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    run_worker_forever()
