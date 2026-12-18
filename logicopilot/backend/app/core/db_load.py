"""How much each screen reads from the database - per API route, per hour (step 0 of the
bandwidth work, 18 Dec 2026).

The database server's traffic is paid for by the byte (it runs on its own server, reached over
public addresses), and on 15-18 Dec 2026 working hours ran at 180-320 Mbit/s. pg_stat_statements
says WHICH SQL sends the rows but not which screen asked for it - the same "field values of
these jobs" query is run by the Jobs list, the badges and the bell alike. This module counts,
for every request, the rows (and cells = rows x columns) its SELECTs brought back, under the
route that ran them; work outside a request (extraction, the mail poller, the ERP robot) is
counted under "bg:<process role>".

Cheap by design: counting is two integer additions per query in this process; the totals go to
Redis once a minute per process (one small pipelined write), never per query or per request.
Read them with logicopilot/deploy/db-load.py. Nothing here changes what a request does - any
failure is swallowed and counting simply stops.
"""
from __future__ import annotations

import contextvars
import logging
import os
import threading
import time
from collections import Counter
from datetime import datetime, timedelta, timezone

logger = logging.getLogger(__name__)

IST = timezone(timedelta(hours=5, minutes=30))
KEY_PREFIX = "dbload:"
KEEP_SECONDS = 8 * 24 * 3600
FLUSH_EVERY = 60.0

# The request now being served: {"scope": the ASGI scope} - the route is read from it lazily,
# at query time, because the router fills scope["route"] only after the middleware has run.
_REQUEST: contextvars.ContextVar[dict | None] = contextvars.ContextVar("db_load_request", default=None)

_lock = threading.Lock()
_totals: Counter = Counter()
_last_flush = time.monotonic()
_installed = False


def _role() -> str:
    return (os.environ.get("PROCESS_ROLE") or "all").strip().lower() or "all"


def route_label(scope: dict | None) -> str:
    """"GET /api/v1/jobs/{job_id}" - the route's template, so every job id counts as one screen."""
    if not scope:
        return f"bg:{_role()}"
    route = scope.get("route")
    path = getattr(route, "path", None) or scope.get("path") or "?"
    return f"{scope.get('method', '?')} {path}"


def _add(label: str, calls: int = 0, queries: int = 0, rows: int = 0, cells: int = 0) -> None:
    with _lock:
        if calls:
            _totals[(label, "calls")] += calls
        if queries:
            _totals[(label, "queries")] += queries
        if rows:
            _totals[(label, "rows")] += rows
        if cells:
            _totals[(label, "cells")] += cells
    _maybe_flush()


def _after_cursor_execute(conn, cursor, statement, parameters, context, executemany) -> None:
    try:
        if not statement.lstrip()[:6].upper().startswith(("SELECT", "WITH")):
            return
        rows = cursor.rowcount if cursor.rowcount and cursor.rowcount > 0 else 0
        cols = len(cursor.description or ())
        holder = _REQUEST.get()
        _add(route_label(holder.get("scope") if holder else None), queries=1, rows=rows, cells=rows * cols)
    except Exception:  # noqa: BLE001 - counting must never affect a query
        pass


def _redis():
    from app.core.shared_cache import client

    return client()


def _maybe_flush(force: bool = False) -> None:
    global _last_flush
    now = time.monotonic()
    if not force and now - _last_flush < FLUSH_EVERY:
        return
    with _lock:
        if not force and now - _last_flush < FLUSH_EVERY:
            return
        batch = dict(_totals)
        _totals.clear()
        _last_flush = now
    if not batch:
        return
    try:
        r = _redis()
        if r is None:
            return
        key = KEY_PREFIX + datetime.now(IST).strftime("%Y%m%d%H")
        pipe = r.pipeline(transaction=False)
        for (label, what), n in batch.items():
            pipe.hincrby(key, f"{label}|{what}", int(n))
        pipe.expire(key, KEEP_SECONDS)
        pipe.execute()
    except Exception:  # noqa: BLE001
        logger.debug("db load counters not written", exc_info=True)


def install(app) -> None:
    """Count every SELECT, and every request, by route. Called once from create_app."""
    global _installed
    if not _installed:                  # the query counter: once per process
        _installed = True
        from sqlalchemy import event
        from sqlalchemy.engine import Engine

        event.listen(Engine, "after_cursor_execute", _after_cursor_execute)

    @app.middleware("http")
    async def _count_db_load(request, call_next):
        token = _REQUEST.set({"scope": request.scope})
        try:
            return await call_next(request)
        finally:
            try:
                _add(route_label(request.scope), calls=1)
            except Exception:  # noqa: BLE001
                pass
            _REQUEST.reset(token)


def read(hours: int = 4, now: datetime | None = None) -> list[dict]:
    """[{route, calls, queries, rows, cells}] over the last `hours` hours, heaviest (cells) first."""
    r = _redis()
    if r is None:
        return []
    now = (now or datetime.now(IST)).astimezone(IST)
    sums: dict[str, Counter] = {}
    for h in range(hours):
        raw = r.hgetall(KEY_PREFIX + (now - timedelta(hours=h)).strftime("%Y%m%d%H")) or {}
        for field, n in raw.items():
            field = field.decode() if isinstance(field, bytes) else field
            label, _, what = field.rpartition("|")
            sums.setdefault(label, Counter())[what] += int(n)
    out = [{"route": k, **{w: int(v.get(w, 0)) for w in ("calls", "queries", "rows", "cells")}}
           for k, v in sums.items()]
    return sorted(out, key=lambda d: d["cells"], reverse=True)
