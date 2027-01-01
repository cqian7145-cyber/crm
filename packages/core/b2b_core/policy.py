"""Fail-closed controls shared by the API and dispatch workers."""

import hashlib
import json
import os
from datetime import UTC, date, datetime

from sqlalchemy import func, or_, select, update
from sqlalchemy.dialects.postgresql import insert

from b2b_core.config import get_settings
from b2b_core.models import SuppressionEntry, SystemSettings
from b2b_core.phase0_schema import receipts


class PolicyDenied(ValueError):
    pass


def require(condition, detail):
    if not condition:
        raise PolicyDenied(detail)


def enabled(name):
    return os.getenv(name, "").lower() in {"1", "true", "yes"}


def private(key):
    return bool(
        key
        and len(key) >= 32
        and not key.startswith(("change_me", "b2b-lead-studio-default", "your_"))
    )


def validate_startup(*, operator=True):
    if not enabled("CRM_PRODUCTION"):
        return
    cfg = get_settings()
    require(private(cfg.app_secret_key), "APP_SECRET_KEY required")
    if operator:
        require(private(os.getenv("CRM_OPERATOR_TOKEN")), "CRM_OPERATOR_TOKEN required")
    require(
        not cfg.enable_dev_endpoints and "dev_password" not in cfg.database_url,
        "Disable development endpoints and default credentials",
    )
    require(
        cfg.cors_origin_list
        and all(o.startswith("https://") for o in cfg.cors_origin_list),
        "Production requires HTTPS origins",
    )


def mode(db):
    return db.execute(
        select(SystemSettings.runtime_mode, SystemSettings.outreach_paused).where(
            SystemSettings.id == 1
        )
    ).first() or ("DEMO", False)


def readiness(target):
    if target == "DEMO":
        return
    require(target in ("LIVE_DISCOVERY", "LIVE_FULL"), "Use an explicit runtime mode")
    require(private(get_settings().app_secret_key), "Configure APP_SECRET_KEY first")
    if target == "LIVE_FULL":
        require(
            enabled("CRM_ALLOW_EXTERNAL") and not enabled("CRM_KILL_SWITCH"),
            "External operations disabled",
        )
        require(
            not get_settings().enable_dev_endpoints,
            "Disable developer endpoints before live delivery",
        )


def sources(names):
    try:
        registry = json.loads(os.getenv("CRM_SOURCE_GRANTS") or "{}")
        result = {}
        for name in names:
            grant = registry[name]
            require(
                grant["research"] is True
                and grant["reference"].strip()
                and date.fromisoformat(grant["until"]) >= datetime.now(UTC).date(),
                "Source permission expired",
            )
            result[name] = {k: grant[k] for k in ("reference", "until", "research")}
        require(result, "No permitted source")
        return result
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise PolicyDenied("Missing or invalid source grant") from exc


def check_queue(db):
    current, paused = mode(db)
    require(
        current in ("DEMO", "LIVE_FULL")
        and not paused
        and not enabled("CRM_KILL_SWITCH"),
        "Dispatch paused or research-only",
    )
    readiness(current)


def external(db, channel, lead=None, recipient="", verification=None):
    current, paused = mode(db)
    require(
        current == "LIVE_FULL" and not paused,
        "LIVE_FULL required and outreach must be active",
    )
    readiness(current)
    cfg = get_settings()
    if channel == "mail":
        require(
            not cfg.mailer_dry_run
            and not cfg.mock_smtp_check
            and verification is not None
            and not verification.mocked
            and verification.status == "VALID"
            and not verification.is_catch_all
            and not verification.is_disposable
            and verification.lead_id == lead.id
            and verification.email.lower() == recipient.lower(),
            "Real matching verification required",
        )
    elif channel == "wa":
        require(
            not cfg.wa_dry_run and not cfg.mock_wa and private(cfg.evolution_api_key),
            "Real WA provider required",
        )
    elif channel == "esign":
        require(not cfg.mock_esign and cfg.docuseal_api_key, "Signing disabled")
    if lead is not None:
        require(
            not lead.is_demo and lead.research_origin == "LIVE",
            "Unverified or simulated lead",
        )
        require(lead.task_id, "Task provenance missing")
        from b2b_core.models import AcquisitionTask

        task = db.get(AcquisitionTask, lead.task_id, populate_existing=True)
        require(
            task
            and not task.is_demo
            and task.source_policy
            and sources(task.sources_json) == task.source_policy,
            "Source permission changed",
        )
        require(
            lead.wa_status != "OPTED_OUT" and lead.status != "DISQUALIFIED",
            "Contact suppressed",
        )
    if recipient:
        address = recipient.strip().lower()
        domain = address.partition("@")[2]
        require(
            not db.scalar(
                select(SuppressionEntry.id)
                .where(
                    or_(
                        func.lower(SuppressionEntry.email) == address,
                        SuppressionEntry.phone_e164 == address,
                        func.lower(SuppressionEntry.domain) == domain,
                    )
                )
                .limit(1)
            ),
            "Contact suppressed",
        )


def key(kind, *parts):
    raw = json.dumps(parts, sort_keys=True, default=str).encode()
    return kind + ":" + hashlib.sha256(raw).hexdigest()


def reserve(db, identity, kind, state="UNKNOWN"):
    # The receipt belongs to the same transaction as the protected transition.
    return (
        db.scalar(
            insert(receipts)
            .values(key=identity, kind=kind, state=state)
            .on_conflict_do_nothing()
            .returning(receipts.c.key)
        )
        is not None
    )


def finish(db, identity, state):
    db.execute(update(receipts).where(receipts.c.key == identity).values(state=state))


def claim(db, identity, channel):
    # Commit before I/O. A lost ACK or crash must never trigger an automatic second send.
    require(
        reserve(db, identity, channel),
        "Operation already submitted or awaiting reconciliation",
    )
    db.commit()


def contact_grant(lead, channel, recipient, content):
    """Operator-managed, expiring evidence and approval bound to exact content."""
    try:
        item = json.loads(os.getenv("CRM_CONTACT_GRANTS") or "{}")[str(lead.id)][
            channel
        ]
        require(
            item["recipient"].strip().lower() == recipient.strip().lower()
            and item["reference"].strip()
            and date.fromisoformat(item["until"]) >= datetime.now(UTC).date()
            and item["approved"] == key("approved", content),
            "Review or consent missing",
        )
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise PolicyDenied("Missing or expired contact approval") from exc


def lock_row(db, row, expected, field="status"):
    db.refresh(row, with_for_update=True)
    require(getattr(row, field) == expected, "Operation no longer pending")


def allow_delivery(db, lead, channel, to, content, verification=None):
    db.refresh(lead)
    if verification is not None:
        db.refresh(verification)
    external(db, channel, lead, to, verification)
    contact_grant(lead, channel, to, content)


def hold_capacity(db, account, spacing=0):
    """Reserve before I/O. Count unknown deliveries conservatively until the day rolls."""
    db.refresh(account, with_for_update=True)
    if hasattr(account, "health_status"):
        require(
            account.is_active and account.health_status in {"HEALTHY", "WARMING"},
            "Mailbox unavailable",
        )
    else:
        require(account.status == "CONNECTED", "WA instance unavailable")
    if account.daily_counter_reset_date != date.today():
        account.daily_counter_reset_date = date.today()
        account.sent_today = 0
        if hasattr(account, "bounces_today"):
            account.bounces_today = 0
    now = datetime.now(UTC)
    require(account.sent_today < account.daily_limit, "Daily capacity exhausted")
    require(
        not spacing
        or not account.last_sent_at
        or (now - account.last_sent_at).total_seconds() >= spacing,
        "Spacing limit",
    )
    account.sent_today += 1
    account.last_sent_at = now


def delivered(db, account):
    db.refresh(account, with_for_update=True)
    account.consecutive_errors = 0
    account.last_error = None
