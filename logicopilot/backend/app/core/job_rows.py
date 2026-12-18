"""Each job's Jobs-list row, worked out once per change instead of on every refresh (step 2 of the
bandwidth work, 18 Dec 2026).

A Jobs-list row (stage, outer status, customer, BL no, branch, operator, missing documents) is
derived from the job's field values, documents and events - hundreds of rows per job. Every open
screen re-derived every visible job every 15-30 s, which was most of the database server's
traffic. Here a job's derived row is kept in this web worker's memory, keyed by:

  * the job's own updated_at (any change to the job row itself), and
  * the job's VERSION - a counter in Redis bumped after every committed change to any row that
    belongs to the job (anything with a job_id: field values, documents, events, unclassified
    pages ...) or to the job row itself, by any process on any server (the listeners below are
    installed in every process: web, extraction, mail, ERP).

A row is reused only while both are unchanged, so a change is visible on the next refresh. Bumps
happen after commit; a reader that raced a change caches under the OLD version and is replaced
on the next refresh. A template change (checks, documents, fields) moves one shared counter that
is part of every row's key. Anything else outside the job (a user's name) is covered by MAX_AGE:
no cached row is older than that. No Redis = no cache (computed every time, as before).
"""
from __future__ import annotations

import logging
import threading
import time
from collections import OrderedDict

from sqlalchemy import event, select
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

VERSION_PREFIX = "jv:"
VERSION_TTL = 3 * 24 * 3600
MAX_AGE = 3600.0                # seconds: a user's renamed name, another job's renumber show within the hour
MAX_ENTRIES = 15000             # per web worker (~2-3 KB a row)
EPOCH_KEY = VERSION_PREFIX + "epoch"

# A change to any of these (a template's checks, documents, fields, Shipment Type) can change
# every row at once: it moves one shared counter that is part of every row's key.
_TEMPLATE_TABLES = {"template_groups", "template_documents", "cross_doc_links", "field_marks",
                    "custom_fields"}

# Rows with a job_id that do not change what the Jobs list shows - bumping for them would only
# throw cached rows away. Everything else with a job_id counts (safe default for new tables).
_IGNORED = {"billable_page_events", "job_deletions", "erp_run_frames"}

_lock = threading.Lock()
_rows: "OrderedDict[tuple[str, str], tuple[tuple, float, object]]" = OrderedDict()
_installed = False


# ---- versions ----------------------------------------------------------------------------------

def _redis():
    from app.core.shared_cache import client

    return client()


def versions(job_ids: list[str]) -> dict[str, int] | None:
    """{job_id: version} for these jobs (plus "" = the template epoch), or None when Redis
    cannot say (then nothing is reused)."""
    if not job_ids:
        return {}
    r = _redis()
    if r is None:
        return None
    try:
        vals = r.mget([EPOCH_KEY] + [VERSION_PREFIX + j for j in job_ids])
        out = {j: int(v or 0) for j, v in zip(job_ids, vals[1:])}
        out[""] = int(vals[0] or 0)
        return out
    except Exception:  # noqa: BLE001
        return None


def bump(job_ids, templates: bool = False) -> None:
    ids = {j for j in job_ids if j}
    if not ids and not templates:
        return
    r = _redis()
    if r is None:
        return
    try:
        pipe = r.pipeline(transaction=False)
        for j in ids:
            pipe.incr(VERSION_PREFIX + j)
            pipe.expire(VERSION_PREFIX + j, VERSION_TTL)
        if templates:
            pipe.incr(EPOCH_KEY)
        pipe.execute()
    except Exception:  # noqa: BLE001
        logger.debug("job row versions not bumped", exc_info=True)


# ---- the cache ---------------------------------------------------------------------------------

def _key(job, vers: dict[str, int]) -> tuple:
    stamp = job.updated_at.isoformat() if getattr(job, "updated_at", None) else ""
    return (vers.get(job.id, 0), vers.get("", 0), stamp)


def lookup(kind: str, jobs, vers: dict[str, int] | None) -> dict:
    """{job_id: cached value} for the jobs whose cached `kind` value is still current."""
    if vers is None:
        return {}
    now = time.monotonic()
    out = {}
    with _lock:
        for j in jobs:
            hit = _rows.get((kind, j.id))
            if hit is not None and hit[0] == _key(j, vers) and now - hit[1] < MAX_AGE:
                out[j.id] = hit[2]
    return out


def store(kind: str, job, vers: dict[str, int] | None, value) -> None:
    if vers is None:
        return
    with _lock:
        _rows[(kind, job.id)] = (_key(job, vers), time.monotonic(), value)
        _rows.move_to_end((kind, job.id))
        while len(_rows) > MAX_ENTRIES:
            _rows.popitem(last=False)


def clear() -> None:
    with _lock:
        _rows.clear()


# ---- what changed: every process, every session ------------------------------------------------

def _job_id_of(obj) -> str | None:
    table = getattr(getattr(obj, "__table__", None), "name", None)
    if table == "jobs":
        return getattr(obj, "id", None)
    if table in _IGNORED:
        return None
    return getattr(obj, "job_id", None) if hasattr(obj, "job_id") else None


def _pending(session) -> set:
    return session.info.setdefault("job_rows_changed", set())


def _after_flush(session, flush_context) -> None:
    try:
        changed = _pending(session)
        for obj in (*session.new, *session.dirty, *session.deleted):
            jid = _job_id_of(obj)
            if jid:
                changed.add(jid)
            elif getattr(getattr(obj, "__table__", None), "name", None) in _TEMPLATE_TABLES:
                session.info["job_rows_templates"] = True
    except Exception:  # noqa: BLE001
        pass


def _bulk_statement(orm_state) -> None:
    """query(...).update()/.delete() and update()/delete() statements skip the flush - find the
    jobs they touch with the same WHERE, before they run."""
    try:
        if not (orm_state.is_update or orm_state.is_delete):
            return
        stmt = orm_state.statement
        table = getattr(stmt, "table", None)
        name = getattr(table, "name", None)
        if name is None or name in _IGNORED:
            return
        if name in _TEMPLATE_TABLES:
            orm_state.session.info["job_rows_templates"] = True
            return
        col = table.c.get("id") if name == "jobs" else table.c.get("job_id")
        if col is None:
            return
        where = stmt.whereclause
        q = select(col).distinct()
        if where is not None:
            q = q.where(where)
        ids = {row[0] for row in orm_state.session.connection().execute(q)}
        _pending(orm_state.session).update(i for i in ids if i)
    except Exception:  # noqa: BLE001 - never stop the statement itself; MAX_AGE covers a miss
        logger.debug("job rows: could not read the jobs a bulk statement touches", exc_info=True)


def _after_commit(session) -> None:
    changed = session.info.pop("job_rows_changed", None)
    templates = session.info.pop("job_rows_templates", False)
    if changed or templates:
        bump(changed or (), templates=templates)


def _after_rollback(session) -> None:
    session.info.pop("job_rows_changed", None)
    session.info.pop("job_rows_templates", None)


def install() -> None:
    """Listen on every Session in this process. Idempotent; called at import of app.db.session."""
    global _installed
    if _installed:
        return
    _installed = True
    event.listen(Session, "after_flush", _after_flush)
    event.listen(Session, "do_orm_execute", _bulk_statement)
    event.listen(Session, "after_commit", _after_commit)
    event.listen(Session, "after_rollback", _after_rollback)
