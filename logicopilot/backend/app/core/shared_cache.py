"""Small answers shared by every web worker and every user for a few seconds (Redis).

Bandwidth work, 18 Dec 2026: every open screen asked the same questions every 15-30 s - the
Jobs badges, the held-mail count - and each worker worked each one out again from the database.
With 18 people on the system that was 18 identical computations every 30 s. An answer stored
here is computed once per customer (per visibility) and read by everyone until it expires.

Never a correctness dependency: no Redis, a slow Redis or any error simply computes the answer
the old way. Short timeouts, a separate connection from the queues' (whose reads block for
seconds on purpose).
"""
from __future__ import annotations

import hashlib
import json
import logging
import threading
import time

logger = logging.getLogger(__name__)

_client = None
_checked_at = 0.0
_RETRY_AFTER = 60.0
_lock = threading.Lock()


def client():
    """The cache's Redis client, or None (not configured / unreachable - retried after a minute)."""
    global _client, _checked_at
    if _client is not None:
        return _client
    now = time.monotonic()
    with _lock:
        if _client is not None or (_checked_at and now - _checked_at < _RETRY_AFTER):
            return _client
        _checked_at = now
        try:
            from app.core.config import get_settings

            url = (getattr(get_settings(), "redis_url", "") or "").strip()
            if not url:
                return None
            import redis

            c = redis.from_url(url, decode_responses=True, socket_connect_timeout=1, socket_timeout=1)
            c.ping()
            _client = c
        except Exception:  # noqa: BLE001
            logger.info("shared cache: Redis not reachable - answers are computed per request")
            _client = None
    return _client


def key_for(*parts) -> str:
    raw = json.dumps(parts, sort_keys=True, default=str)
    return "sc:" + hashlib.sha1(raw.encode()).hexdigest()


def get_json(key: str):
    c = client()
    if c is None:
        return None
    try:
        raw = c.get(key)
        return json.loads(raw) if raw else None
    except Exception:  # noqa: BLE001
        return None


def set_json(key: str, value, ttl: int) -> None:
    c = client()
    if c is None:
        return
    try:
        c.set(key, json.dumps(value, default=str), ex=max(1, int(ttl)))
    except Exception:  # noqa: BLE001
        pass


def remember(key: str, ttl: int, compute):
    """The stored answer for `key`, or compute() - stored for `ttl` seconds for everyone."""
    hit = get_json(key)
    if hit is not None:
        return hit
    value = compute()
    set_json(key, value, ttl)
    return value
