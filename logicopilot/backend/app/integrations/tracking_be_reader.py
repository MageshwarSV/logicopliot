"""Container Tracking T12 - Bill of Entry status from the ERP (Live IMPEX), read on a schedule.

At SLOTS (India time: 9, 11, 13, 15, 17, 19 and 21 o'clock) for each customer with tracking AND "BE status
from the ERP" switched on (tracking settings be_reader): the spare read-only login opens two LIST screens -
the Import Job list (its Status column per job) and ICEGATE Communicator (every job's ICEGATE messages since
yesterday - a week back on the first read) - and the tracking module records them (tracking/be_status.py); the operator alerts loop then tells the
job's operator about a customs query, a rejected BE, an examination order or out of charge.

Never opens a job (opening one locks it in Live IMPEX), never types into a job, never saves; never a branch
login, so ERP submissions are never touched; the same one-run lock as the learning run, which runs at night
from 22:00 - the last slot is 21:00. Only ONE server may run it (the spare user has one session): the
server's own switch TRACKING_BE_READER=1 in .env, off by default.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

logger = logging.getLogger(__name__)
SLOTS = (9, 11, 13, 15, 17, 19, 21)
LOOP_S = 300
RETRY_AFTER = timedelta(minutes=15)       # a slot that failed (ERP busy / login) is tried again after this


def slot_due(cfg: dict, now: datetime):
    """The slot (its start) to read now, or None: the latest slot of today that has started and has no run
    since it started; a failed try waits RETRY_AFTER."""
    from tracking.readers.base import IST

    local = now.astimezone(IST)
    started = [h for h in SLOTS if h <= local.hour]
    if not started:
        return None
    start = local.replace(hour=started[-1], minute=0, second=0, microsecond=0)
    last_run = _dt(cfg.get("last_run"))
    if last_run and last_run >= start:
        return None
    last_try = _dt(cfg.get("last_try"))
    if last_try and last_try >= start and now - last_try < RETRY_AFTER:
        return None
    return start


def _dt(v):
    if not v:
        return None
    try:
        d = datetime.fromisoformat(v)
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


FIRST_DAYS = 7                            # the first read goes back a week; every later one yesterday + today
NEXT_DAYS = 1


def read_erp(branch: str, days: int = NEXT_DAYS) -> dict:
    """One login: the Import Job list and ICEGATE Communicator from `days` ago to today, every row ("Show: All").
    (The Import Job list keeps its own date range: the date filter is set only where a box shows today's date.)"""
    from app.integrations.tracking_erp_lists import look_lists

    rep = look_lists(["Import Job", "ICEGATE Communicator"], branch=branch, end_other_session=True, from_days=days,
                     show_all=True)
    screens = {sc["screen"]: sc for sc in rep.get("screens", [])}
    return {"jobs": (screens.get("Import Job") or {}).get("tables") or [],
            "icegate": (screens.get("ICEGATE Communicator") or {}).get("tables") or [],
            "error": rep.get("error") or "", "login": rep.get("login", ""),
            "seconds": sum(sc.get("seconds") or 0 for sc in screens.values())}


def apply(ts, tenant_id: str, got: dict, now: datetime) -> dict:
    """The lists read -> the tracking module. Returns what it did."""
    from tracking import be_status

    rows = [r for t in got.get("icegate") or [] for r in t]
    msgs = be_status.parse_rows(rows)
    new = be_status.record(ts, tenant_id, msgs, commit=False)
    jrows = [r for t in got.get("jobs") or [] for r in t]
    changed = be_status.record_status(ts, tenant_id, be_status.job_statuses(jrows), commit=False)
    ts.commit()
    return {"messages": len(msgs), "new_events": len(new), "status_changed": changed}


def run_once(now: datetime | None = None, *, read=read_erp, force: bool = False) -> dict:
    """Every customer whose slot is due (force = now, whatever the slot). Returns {tenant_id: result}."""
    from app.integrations.tracking_host import _import_tracking

    _import_tracking()
    from tracking import be_status, config as tconfig, db as tdb

    if tdb.engine() is None:                   # a command run on its own (not inside the app): connect here
        from app.core.config import get_settings

        tconfig.configure(get_settings().tracking_database_url)
    ok, why = tdb.ready()
    if not ok:
        logger.warning("tracking BE reader: %s", why)
        return {"_": why} if force else {}
    now = now or datetime.now(timezone.utc)
    done = {}
    with tdb.session() as ts:
        on = be_status.tenants_on(ts)
        if force and not on:
            return {"_": "No customer has both Container tracking and \"BE status from the ERP\" switched on."}
        for tid, cfg in on:
            if not force and slot_due(cfg, now) is None:
                continue
            be_status.set_settings(ts, tid, last_try=now.isoformat())
            try:
                got = read(cfg.get("branch") or "Chennai", FIRST_DAYS if not cfg.get("last_run") else NEXT_DAYS)
                if got.get("error"):
                    raise RuntimeError(got["error"])
                res = apply(ts, tid, got, now)
                res["seconds"] = got.get("seconds")
                be_status.set_settings(ts, tid, last_run=now.isoformat(), last_result=res)
            except Exception as exc:  # noqa: BLE001 - one customer / one failed read must not stop the loop
                ts.rollback()
                res = {"error": f"{type(exc).__name__}: {str(exc)[:200]}"}
                be_status.set_settings(ts, tid, last_result=res)
                logger.warning("tracking BE reader failed for %s: %s", tid, res["error"])
            done[tid] = res
    return done


def start_loop() -> None:
    import threading
    import time

    def _loop() -> None:
        time.sleep(120)
        while True:
            try:
                got = run_once()
                if got:
                    logger.info("tracking BE reader: %s", got)
            except Exception:  # noqa: BLE001 - the loop must survive anything
                logger.exception("tracking BE reader loop failed")
            time.sleep(LOOP_S)

    threading.Thread(target=_loop, daemon=True, name="tracking-be-reader").start()
