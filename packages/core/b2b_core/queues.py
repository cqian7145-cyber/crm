"""Redis queue names, pub/sub SSE channels, and cancellation flag helpers shared across services."""

from __future__ import annotations

import json
import logging
from typing import Any

import redis

from b2b_core.config import get_settings

logger = logging.getLogger(__name__)

QUEUE_ENRICH_LEAD = "b2b:queue:enrich_lead"
QUEUE_ENRICH_DLQ = "b2b:queue:enrich_lead:dlq"
QUEUE_ACQUISITION_TASK = "b2b:queue:acquisition_task"
CHANNEL_TASK_EVENTS_PREFIX = "b2b:events:task:"
KEY_TASK_CANCEL_PREFIX = "b2b:cancel:task:"
KEY_MAILER_LOCK_PREFIX = "b2b:lock:sending_account:"
KEY_IMAP_LOCK = "b2b:lock:imap_poller"


def get_redis_client(redis_url: str | None = None) -> redis.Redis:
    url = redis_url or get_settings().redis_url
    return redis.Redis.from_url(url, decode_responses=True)


def enqueue_job(client: redis.Redis, queue_name: str, payload: dict[str, Any]) -> int:
    """Push a JSON-encoded job onto the right end of a Redis list queue."""
    return int(client.rpush(queue_name, json.dumps(payload)))


def task_event_channel(task_id: str) -> str:
    return f"{CHANNEL_TASK_EVENTS_PREFIX}{task_id}"


def task_cancel_key(task_id: str) -> str:
    return f"{KEY_TASK_CANCEL_PREFIX}{task_id}"


def publish_task_event(task_id: str, payload: dict[str, Any], redis_url: str | None = None) -> None:
    """Best-effort publish of a task progress snapshot to Redis Pub/Sub for SSE listeners."""
    try:
        client = get_redis_client(redis_url)
        try:
            client.publish(task_event_channel(str(task_id)), json.dumps(payload, default=str))
        finally:
            client.close()
    except Exception as exc:  # noqa: BLE001
        logger.debug("Redis publish_task_event skipped for %s: %s", task_id, exc)


def set_task_cancel_flag(task_id: str, cancelled: bool = True, redis_url: str | None = None) -> None:
    """Set or clear a fast Redis cancellation flag (TTL 1h) for an active acquisition task."""
    try:
        client = get_redis_client(redis_url)
        try:
            key = task_cancel_key(str(task_id))
            if cancelled:
                client.setex(key, 3600, "1")
            else:
                client.delete(key)
        finally:
            client.close()
    except Exception as exc:  # noqa: BLE001
        logger.debug("Redis set_task_cancel_flag skipped for %s: %s", task_id, exc)


def is_task_cancel_flagged(task_id: str, redis_url: str | None = None) -> bool:
    """Return True if Redis cancel flag is set for this task."""
    try:
        client = get_redis_client(redis_url)
        try:
            return client.get(task_cancel_key(str(task_id))) == "1"
        finally:
            client.close()
    except Exception:  # noqa: BLE001
        return False
