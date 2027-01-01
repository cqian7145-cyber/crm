"""Background worker running cold email rotation dispatch and IMAP reply polling."""

from __future__ import annotations

import logging
import os
import time

from sqlalchemy import select

from b2b_core.config import get_settings
from b2b_core.database import SessionLocal
from b2b_core.models import SendingAccount
from mailer.dispatcher import run_dispatch_cycle
from mailer.imap_listener import poll_account_imap

logger = logging.getLogger(__name__)


def run_worker_forever() -> None:
    from b2b_core import policy
    policy.validate_startup(operator=False)
    settings = get_settings()
    dispatch_interval = int(os.getenv("MAILER_POLL_INTERVAL_SECONDS") or settings.mailer_poll_interval_seconds)
    imap_interval = int(os.getenv("IMAP_POLL_INTERVAL_SECONDS") or settings.imap_poll_interval_seconds)
    dry_run = (os.getenv("MAILER_DRY_RUN") or str(settings.mailer_dry_run)).lower() in ("true", "1", "yes")

    last_imap_run = 0.0
    logger.info(
        "Mailer worker started (dry_run=%s, dispatch_interval=%ss, imap_interval=%ss)",
        dry_run,
        dispatch_interval,
        imap_interval,
    )

    while True:
        try:
            with SessionLocal() as db:
                outcomes = run_dispatch_cycle(
                    db=db,
                    max_batch=5,
                    dry_run=dry_run,
                    enforce_account_spacing=not dry_run,
                )
                for out in outcomes:
                    logger.info("Dispatch log=%s status=%s detail=%s", out.log_id, out.status, out.detail)

                now_ts = time.monotonic()
                if not dry_run and (now_ts - last_imap_run) >= imap_interval:
                    policy.external(db, "imap")
                    accounts = db.execute(
                        select(SendingAccount).where(SendingAccount.is_active.is_(True))
                    ).scalars().all()
                    for acct in accounts:
                        try:
                            policy.require(acct.imap_use_ssl,"Encrypted IMAP required")
                            poll_account_imap(db, acct)
                        except Exception as exc:  # noqa: BLE001
                            logger.warning("IMAP poll failed: %s", type(exc).__name__)
                    last_imap_run = now_ts
        except Exception as exc:  # noqa: BLE001
            logger.exception("Mailer loop error: %s", exc)

        time.sleep(dispatch_interval)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    run_worker_forever()
