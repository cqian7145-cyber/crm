"""Redis queue names and helper factory shared across API, Enricher, and Mailer."""

import json
from typing import Any

import redis

from b2b_core.config import get_settings

QUEUE_ENRICH_LEAD = "b2b:queue:enrich_lead"
QUEUE_ENRICH_DLQ = "b2b:queue:enrich_lead:dlq"
KEY_MAILER_LOCK_PREFIX = "b2b:lock:sending_account:"
KEY_IMAP_LOCK = "b2b:lock:imap_poller"


def get_redis_client(redis_url: str | None = None) -> redis.Redis:
    url = redis_url or get_settings().redis_url
    return redis.Redis.from_url(url, decode_responses=True)


def enqueue_job(client: redis.Redis, queue_name: str, payload: dict[str, Any]) -> int:
    """Push a JSON-encoded job onto the right end of a Redis list queue."""
    return int(client.rpush(queue_name, json.dumps(payload)))
