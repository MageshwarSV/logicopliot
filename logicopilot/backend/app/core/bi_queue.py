"""WhatsApp BI Snapshots - the queues between the backend and the WhatsApp worker (2026-12-06).

Its own Redis keys - never shared with mail, extraction or the ERP queues:

  wa:tenants                 SET   customers whose WhatsApp should be running (backend writes)
  wa:lease:<tenant>          STR   which worker holds that customer's session (worker, 30 s TTL)
  wa:status:<tenant>         HASH  live state from the worker: state, phone, worker, at
  wa:qr:<tenant>             STR   the current QR as a PNG data URL (worker, 60 s TTL)
  wa:cmd:<tenant>            LIST  commands for that session: refresh_groups, logout
  wa:send:<tenant>           LIST  sends waiting, one lane per customer (oldest first)
  wa:sending:<tenant>        LIST  a send the worker has taken (moved back after a crash)
  wa:sent:<send_id>          STR   "already sent" mark (7 days) - a requeued send never goes twice
  wa:events / :processing    LIST  worker -> backend: connected, waiting_qr, groups, logged_out,
                                   sent, delivered, failed, error
  bi:render / :processing    LIST  snapshots to build: {schedule_id, cycle} (Batch 2) - built by the
                                   render loop here (data + browser photo), then queued per group

Durable like the ERP queue: an event stays in wa:events:processing until handled, and is moved
back at startup. Redis is REQUIRED here (the worker is a separate program); without it the
feature reports itself as not set up and nothing else in the app is touched.
"""
from __future__ import annotations

import json
import logging
import threading
import time

logger = logging.getLogger(__name__)

TENANTS = "wa:tenants"
EVENTS = "wa:events"
EVENTS_PROCESSING = "wa:events:processing"
RENDER = "bi:render"
RENDER_PROCESSING = "bi:render:processing"
_POP_TIMEOUT = 5

_client = None
_lock = threading.Lock()
_stop = threading.Event()
_thread: threading.Thread | None = None


def k_status(t: str) -> str: return f"wa:status:{t}"
def k_qr(t: str) -> str: return f"wa:qr:{t}"
def k_cmd(t: str) -> str: return f"wa:cmd:{t}"
def k_send(t: str) -> str: return f"wa:send:{t}"


def client():
    """The Redis client, or None when REDIS_URL is not set / Redis is unreachable."""
    global _client
    if _client is not None:
        return _client
    with _lock:
        if _client is not None:
            return _client
        from app.core.config import get_settings

        url = (get_settings().redis_url or "").strip()
        if not url:
            return None
        try:
            import redis

            c = redis.from_url(url, decode_responses=True, socket_timeout=_POP_TIMEOUT + 10,
                               socket_connect_timeout=5, health_check_interval=30)
            c.ping()
            _client = c
        except Exception:  # noqa: BLE001
            logger.warning("WhatsApp BI: Redis unreachable", exc_info=True)
            return None
    return _client


def set_client(c) -> None:
    """Tests: use this client (e.g. an in-memory fake)."""
    global _client
    _client = c


def ready() -> tuple[bool, str]:
    """(can connect, why not) - Redis and the worker secret must both be set up."""
    from app.core.config import get_settings

    if not (get_settings().whatsapp_worker_secret or "").strip():
        return False, "The WhatsApp worker is not set up on this server (no worker secret)."
    if client() is None:
        return False, "The WhatsApp worker cannot be reached (Redis is not set up)."
    return True, ""


# ------------------------------------------------------------------ backend -> worker

def want(tenant_id: str, on: bool) -> None:
    c = client()
    if c is None:
        return
    (c.sadd if on else c.srem)(TENANTS, tenant_id)


def command(tenant_id: str, cmd: str) -> None:
    c = client()
    if c is not None:
        c.lpush(k_cmd(tenant_id), json.dumps({"cmd": cmd, "at": time.time()}))


def enqueue_send(tenant_id: str, payload: dict) -> bool:
    c = client()
    if c is None:
        return False
    c.lpush(k_send(tenant_id), json.dumps(payload))
    return True


def live(tenant_id: str) -> dict:
    """{"state", "phone", "worker", "at", "qr"} from the worker; {} when nothing is live."""
    c = client()
    if c is None:
        return {}
    try:
        st = c.hgetall(k_status(tenant_id)) or {}
        qr = c.get(k_qr(tenant_id))
    except Exception:  # noqa: BLE001
        return {}
    if qr:
        st["qr"] = qr
    return st


def waiting(tenant_id: str) -> int:
    c = client()
    try:
        return int(c.llen(k_send(tenant_id))) if c is not None else 0
    except Exception:  # noqa: BLE001
        return 0


# ------------------------------------------------------------------ worker -> backend

def requeue_orphans() -> int:
    c = client()
    n = 0
    for src, dst in ((EVENTS_PROCESSING, EVENTS), (RENDER_PROCESSING, RENDER)):
        while c is not None:
            v = c.rpoplpush(src, dst)
            if v is None:
                break
            n += 1
    return n


def enqueue_render(schedule_id: str, cycle_key: str, by: str = "") -> bool:
    c = client()
    if c is None:
        return False
    c.lpush(RENDER, json.dumps({"schedule_id": schedule_id, "cycle": cycle_key, "by": by}))
    return True


def render_one(timeout: int = _POP_TIMEOUT) -> bool:
    """Build one snapshot and queue its sends. False when there was none waiting."""
    c = client()
    if c is None:
        return False
    raw = c.brpoplpush(RENDER, RENDER_PROCESSING, timeout=timeout)
    if raw is None:
        return False
    from app.core import bi_whatsapp
    from app.db.session import SessionLocal

    db = SessionLocal()
    try:
        job = json.loads(raw)
        bi_whatsapp.run_schedule(db, job["schedule_id"], job["cycle"], by=job.get("by") or "")
    except Exception:  # noqa: BLE001
        logger.exception("WhatsApp BI: snapshot could not be built: %s", raw[:300])
        db.rollback()
        try:
            from app.models.bi_whatsapp import BiSchedule

            sch = db.get(BiSchedule, json.loads(raw).get("schedule_id", ""))
            if sch is not None:
                sch.last_result = "Not sent: the snapshot picture could not be made (see the server log)."
                db.commit()
        except Exception:  # noqa: BLE001
            db.rollback()
    finally:
        db.close()
        c.lrem(RENDER_PROCESSING, 1, raw)
    return True


def schedule_tick() -> int:
    """Queue every schedule that is due (each cycle once - last_period is stamped first)."""
    from app.core import bi_snapshots
    from app.db.session import SessionLocal
    from app.models.bi_whatsapp import BiSchedule

    db = SessionLocal()
    n = 0
    try:
        for sch in db.query(BiSchedule).filter(BiSchedule.active.is_(True)).all():
            key = bi_snapshots.is_due(sch)
            if key:
                sch.last_period = key
                db.commit()
                n += int(enqueue_render(sch.id, key))
    finally:
        db.close()
    return n


def process_one(timeout: int = _POP_TIMEOUT) -> bool:
    """Take one event, apply it, drop it. False when there was none."""
    c = client()
    if c is None:
        return False
    raw = c.brpoplpush(EVENTS, EVENTS_PROCESSING, timeout=timeout)
    if raw is None:
        return False
    from app.core import bi_whatsapp, support_inbox
    from app.db.session import SessionLocal

    db = SessionLocal()
    try:
        ev = json.loads(raw)
        # The support inbox is not a customer: its link has its own tables and rules.
        (support_inbox if ev.get("tenant_id") == support_inbox.INBOX_ID else bi_whatsapp).handle_event(db, ev)
    except Exception:  # noqa: BLE001 - one bad event never stops the loop
        logger.exception("WhatsApp BI: event could not be applied: %s", raw[:300])
        db.rollback()
    finally:
        db.close()
        c.lrem(EVENTS_PROCESSING, 1, raw)
    return True


def _loop() -> None:
    requeue_orphans()
    _sync_wanted()
    while not _stop.is_set():
        try:
            process_one()
        except Exception:  # noqa: BLE001
            logger.warning("WhatsApp BI: event loop error", exc_info=True)
            _stop.wait(5)


def _render_loop() -> None:
    last_tick = 0.0
    while not _stop.is_set():
        try:
            if time.time() - last_tick >= 30:
                last_tick = time.time()
                schedule_tick()
            render_one(timeout=5)
        except Exception:  # noqa: BLE001
            logger.warning("WhatsApp BI: render loop error", exc_info=True)
            _stop.wait(5)


def _sync_wanted() -> None:
    """At startup: the set of running customers = customers allowed and linked (or linking)."""
    from app.db.session import SessionLocal
    from app.models.bi_whatsapp import BiChannel, BiSettings

    db = SessionLocal()
    try:
        allowed = {s.tenant_id for s in db.query(BiSettings).filter(BiSettings.whatsapp_allowed.is_(True))}
        for ch in db.query(BiChannel).filter(BiChannel.status.in_(("starting", "waiting_qr", "connected",
                                                                    "reconnecting", "disconnecting"))):
            want(ch.tenant_id, ch.tenant_id in allowed)
    except Exception:  # noqa: BLE001
        logger.warning("WhatsApp BI: could not sync running customers", exc_info=True)
    finally:
        db.close()


def start() -> None:
    """The events loop - one process (PROCESS_ROLE worker, or the single server). Does nothing
    when the feature is not set up on this server."""
    global _thread
    ok, why = ready()
    # Schedules to people go from the official number (Cloud API) and need only Redis; the events
    # loop is for the linked-phone worker alone.
    from app.core import wa_cloud

    cloud = wa_cloud.configured() and client() is not None
    if not ok and not cloud:
        logger.info("WhatsApp BI not started: %s", why)
        return
    if _thread and _thread.is_alive():
        return
    _stop.clear()
    if ok:
        _thread = threading.Thread(target=_loop, name="wa-events", daemon=True)
        _thread.start()
    else:
        _thread = threading.Thread(target=_render_loop, name="bi-render", daemon=True)
        _thread.start()
        logger.info("BI Snapshots: snapshot loop started (official number only)")
        return
    threading.Thread(target=_render_loop, name="bi-render", daemon=True).start()
    logger.info("WhatsApp BI: events + snapshot loops started")
