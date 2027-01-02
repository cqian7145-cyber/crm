"""Run as a separate, restricted process. No in-memory queue to lose on restart."""

import logging
import time

import sqlalchemy as sa
from b2b_core.database import SessionLocal, engine

from .planner import work
from .provision import check


def main():
    with engine.connect() as conn:
        check(conn)
    while True:
        with engine.connect() as conn:
            pending = conn.scalars(sa.text("select * from public.studio_due()")).all()
        for workspace in pending:
            try:
                with SessionLocal() as db:
                    work(db, workspace)
            except Exception as exc:
                logging.error("Studio iteration failed: %s", type(exc).__name__)
        time.sleep(1 if pending else 4)


if __name__ == "__main__":
    main()
