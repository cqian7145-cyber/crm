"""Standalone background WhatsApp orchestration & dispatch worker."""

from __future__ import annotations

import logging
import os
import time

from b2b_core.database import SessionLocal
from wa_channel.orchestrator import is_wa_dry_run, orchestrate_wa_queue, run_wa_dispatch_cycle

logger = logging.getLogger(__name__)


def run_wa_worker_forever(poll_interval: int = 30) -> None:
    from b2b_core import policy
    policy.validate_startup(operator=False)
    dry_run = is_wa_dry_run()
    logger.info("WhatsApp worker started (dry_run=%s, poll_interval=%ss)", dry_run, poll_interval)
    while True:
        try:
            with SessionLocal() as db:
                orch = orchestrate_wa_queue(db)
                if orch["fallback_queued"] or orch["followup_queued"]:
                    logger.info(
                        "WA Orchestrator queued fallback=%s followup=%s",
                        orch["fallback_queued"],
                        orch["followup_queued"],
                    )
                outcomes = run_wa_dispatch_cycle(
                    db=db,
                    max_batch=3,
                    dry_run=dry_run,
                    enforce_spacing=not dry_run,
                )
                for o in outcomes:
                    logger.info("WA Dispatch msg=%s status=%s detail=%s", o.message_id, o.status, o.detail)
        except policy.PolicyDenied:
            pass
        except Exception as exc:  # noqa: BLE001
            logger.exception("WA worker error: %s", exc)
        time.sleep(int(os.getenv("WA_POLL_INTERVAL_SECONDS") or poll_interval))


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    run_wa_worker_forever()
