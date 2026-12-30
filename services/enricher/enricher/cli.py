"""CLI entrypoint for testing end-to-end single-URL or lead-ID enrichment."""

from __future__ import annotations

import argparse
import json
import sys
import uuid

from sqlalchemy import select

from b2b_core.database import SessionLocal
from b2b_core.models import Lead
from enricher.pipeline import enrich_lead, upsert_lead_by_url


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m enricher.cli",
        description="Run Crawl4AI -> Email Verifier -> AI Icebreaker -> PostgreSQL persistence for a single URL or Lead ID.",
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--url", help="Target company website URL (creates or updates a lead by website_url)")
    group.add_argument("--lead-id", help="Existing UUID in PostgreSQL `leads` table")
    parser.add_argument("--company", help="Optional company name override when using --url")
    parser.add_argument("--mock-llm", action="store_true", help="Force deterministic mock LLM output")
    parser.add_argument("--no-crawl4ai", action="store_true", help="Use lightweight httpx fallback instead of Chromium")
    args = parser.parse_args(argv)

    with SessionLocal() as db:
        if args.lead_id:
            lead = db.execute(select(Lead).where(Lead.id == uuid.UUID(args.lead_id))).scalar_one_or_none()
            if lead is None:
                print(f"ERROR: lead_id {args.lead_id} not found", file=sys.stderr)
                return 1
        else:
            lead = upsert_lead_by_url(db, args.url, company_name=args.company)

        summary = enrich_lead(
            db=db,
            lead=lead,
            mock_llm=True if args.mock_llm else None,
            prefer_crawl4ai=not args.no_crawl4ai,
        )
        print(json.dumps(summary.to_dict(), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
