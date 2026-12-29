"""Where a Daily Status Report's containers are: port in / out and the CFS (or direct port delivery), from the public
LDB container site by container number. Nothing is written to the ERP.

Which containers: those the linked Cargora jobs have, of the open jobs (and the ones cleared in the last days) of
  * the switched-on DSRs, and a DSR whose "Read now" was just pressed,
  * that show one of COLUMNS on a sheet.
One container at a time, a small batch per pass; one is asked again every LOOK_AGAIN until its place is known for that
job. A number whose check digit is wrong (misread on the paper) is not asked.

A container travels many times: a trip that does not fit the job's dates is not that job's (fits()).
In the DSR a value typed by the staff wins, then the ERP's own, then this.
"""
from __future__ import annotations

import logging
import re
import threading
import time
from datetime import date, datetime, timedelta, timezone

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

COLUMNS = {"cfs", "cntr_in_out", "cfs_arrival_date"}
LOOK_AGAIN, AFTER_ERROR = timedelta(hours=12), timedelta(hours=1)
BATCH, PASS_EVERY_S, PAUSE_S = 30, 600, 2
CLEARED_DAYS = 10                           # a job cleared this recently is still looked up
TRIP_BEFORE_JOB, TRIP_AFTER_OOC = timedelta(days=30), timedelta(days=10)
READ_NOW = timedelta(hours=1)

# How the DSRs write a CFS (or the SEZ it goes to) -> words in the site's name for it. Any other name stays as the site has it.
SHORT = {"CONTINENTAL": ("CONTINENTAL",), "CHANDRA": ("CHANDRA", "CHANDHRA"), "KAILASH": ("KAILASH",),
         "TRIWAY": ("TRIWAY",), "ALLCARGO": ("ALLCARGO", "ALL CARGO"), "THIRURANI": ("THIRURANI", "THIRU RANI"),
         "ECCT": ("ECCT", "ENNORE CARGO CONTAINER"), "SEZ": ("SPECIAL ECONOMIC ZONE", "SEZC", "SEZ ZONE"), "CALYX": ("CALYX",), "NUMBAL": ("NUMBAL",)}


def valid(raw: str) -> str:
    """"HPCU 526814-1" -> "HPCU5268141"; "" when it is no container number or its check digit is wrong (ISO 6346)."""
    no = re.sub(r"[^A-Z0-9]", "", (raw or "").upper())
    if not re.fullmatch(r"[A-Z]{3}[UJZ]\d{7}", no):
        return ""
    # letters count 10, 12, 13 ... 38: every multiple of 11 is left out
    worth = dict(zip("ABCDEFGHIJKLMNOPQRSTUVWXYZ", (n for n in range(10, 39) if n % 11)))
    total = sum((worth[c] if c.isalpha() else int(c)) * 2 ** i for i, c in enumerate(no[:10]))
    return no if total % 11 % 10 == int(no[10]) else ""


def short_name(name: str) -> str:
    up = " ".join((name or "").upper().split())
    for s, words in SHORT.items():
        if any(w in up for w in words):
            return s
    return re.sub(r",\s*[A-Z ]+$", "", up.split("/", 1)[-1]).strip()


def _day(d: datetime | None) -> date | None:
    from app.core.dsr import _ist

    return _ist(d).date() if d else None


def fits(c, job_date: date | None, ooc: date | None) -> bool:
    """The trip the site shows is this job's: its first known day is not long before the job, nor long after its OOC."""
    day = _day(c.port_in_at or c.port_out_at or c.cfs_in_at)
    if day is None or (job_date and day < job_date - TRIP_BEFORE_JOB):
        return False
    return not (ooc and day > ooc + TRIP_AFTER_OOC)


def settled(c) -> bool:
    """Nothing more to come: it reached the CFS, or left the port for a direct delivery."""
    return c.cfs_in_at is not None or (c.dpd and c.port_out_at is not None)


def _rows(db: Session, tenant_id: str, nos) -> dict:
    from app.models.container_place import ContainerPlace as C

    nos = list(nos)
    return {c.container_no: c for c in db.query(C).filter(C.tenant_id == tenant_id, C.container_no.in_(nos))} if nos else {}


def numbers(linked: dict | None) -> list[str]:
    return list(dict.fromkeys(n for raw in (linked or {}).get("container_no") or [] if (n := valid(raw))))


# ------------------------------------------------------------------------------------- for the report

def values(db: Session, tenant_id: str, rows: list, linked: dict, ooc: dict) -> dict[str, dict]:
    """{ERP job number: {cfs, cfs_arrival_date, cntr_in_out}} - only what the site said about that job's own trip."""
    mine = {r.erp_job_no: numbers(linked.get(r.erp_job_no)) for r in rows}
    seen = _rows(db, tenant_id, {n for ns in mine.values() for n in ns})
    out: dict[str, dict] = {}
    for r in rows:
        got = [seen[n] for n in mine[r.erp_job_no] if n in seen and fits(seen[n], r.job_date, ooc.get(r.erp_job_no))]
        if not got:
            continue
        places = [short_name(c.cfs_name) if c.cfs_name else ("DPD" if c.dpd else "") for c in got]
        arrived = [d for c in got if (d := _day(c.cfs_in_at))]
        out[r.erp_job_no] = {
            "cfs": ", ".join(dict.fromkeys(p for p in places if p)),
            "cfs_arrival_date": max(arrived) if len(arrived) == len(mine[r.erp_job_no]) else None,   # all of them
            "cntr_in_out": ", ".join(dict.fromkeys(in_out(c) for c in got))}
    return out


def in_out(c) -> str:
    """"02-12-26/03-12-26/ CFS 03-12-26": port in / port out / CFS in, as the DSR writes it."""
    d = [x.strftime("%d-%m-%y") if (x := _day(v)) else "" for v in (c.port_in_at, c.port_out_at, c.cfs_in_at)]
    return f"{d[0]}/{d[1]}" + (f"/ CFS {d[2]}" if d[2] else "")


# ------------------------------------------------------------------------------------- the looks

def _profiles(db: Session, now: datetime) -> list:
    from app.core import dsr
    from app.models.dsr import DsrProfile
    from app.models.erp_learning import ErpLearningRun as Run

    asked = {(r.report or {}).get("profile_id") for r in
             db.query(Run).filter(Run.kind == dsr.KIND, Run.created_at >= now - READ_NOW).all()}
    return [p for p in db.query(DsrProfile).all()
            if (p.enabled or p.id in asked) and COLUMNS & dsr.editable_keys(p)]


def due(db: Session, now: datetime | None = None) -> list[tuple[str, str]]:
    """(tenant, container number) to ask now, the one looked at longest ago first."""
    from app.core import dsr

    now = now or dsr._now()
    want: dict[tuple[str, str], datetime] = {}
    never = datetime.min.replace(tzinfo=timezone.utc)
    for p in _profiles(db, now):
        rows = dsr.scope_rows(db, p)
        ooc = dsr.all_ooc_dates(db, p.tenant_id, rows, dsr.details(db, p.tenant_id, [r.erp_job_no for r in rows]))
        since = dsr._ist(now).date() - timedelta(days=CLEARED_DAYS)
        rows = [r for r in rows if not dsr.is_cleared(r, o := ooc.get(r.erp_job_no)) or (o and o >= since)]
        linked = dsr.linked_values(db, p.tenant_id, rows)
        mine = {r.erp_job_no: numbers(linked.get(r.erp_job_no)) for r in rows}
        seen = _rows(db, p.tenant_id, {n for ns in mine.values() for n in ns})
        for r in rows:
            for n in mine[r.erp_job_no]:
                c = seen.get(n)
                at = dsr._aware(c.looked_at) if c else None
                if at and (now - at < (AFTER_ERROR if c.error else LOOK_AGAIN)
                           or (settled(c) and fits(c, r.job_date, ooc.get(r.erp_job_no)))):
                    continue
                want[(p.tenant_id, n)] = at or never
    return sorted(want, key=lambda k: (want[k], k))


def keep(db: Session, tenant_id: str, no: str, result, now: datetime | None = None) -> None:
    """One look's answer (tracking ReaderResult). A failed look changes nothing but the error."""
    from app.core.dsr import _now
    from app.models.container_place import ContainerPlace

    c = _rows(db, tenant_id, [no]).get(no)
    if c is None:
        c = ContainerPlace(tenant_id=tenant_id, container_no=no, tries=0)
        db.add(c)
    c.looked_at = now or _now()
    if result.status == "error":
        c.error, c.tries = (result.error or "the site could not be read")[:500], (c.tries or 0) + 1
    else:
        c.error, c.tries = "", 0
        if result.status == "found":
            ev = {e.event_type: e for e in result.events}
            c.port_in_at, c.port_out_at, c.cfs_in_at = (ev[k].event_at if k in ev else None
                                                        for k in ("PORT_IN", "PORT_OUT", "CFS_IN"))
            c.cfs_name = (ev["CFS_IN"].terminal if "CFS_IN" in ev else result.raw.get("next_cfs", ""))[:255]
            c.dpd = bool(result.raw.get("dpd")) and not c.cfs_name
    db.commit()


def _site():
    """(look(number) -> ReaderResult, close()): one browser for the pass."""
    from playwright.sync_api import sync_playwright

    from app.integrations.tracking_host import _import_tracking

    _import_tracking()
    from tracking.readers import ldb
    from tracking.readers.terminals import UA

    pw = sync_playwright().start()
    try:
        browser = pw.chromium.launch(headless=True, args=["--no-sandbox"])
    except Exception:
        pw.stop()
        raise

    def look(no: str):
        ctx = browser.new_context(user_agent=UA, viewport={"width": 1366, "height": 900})
        try:
            return ldb.read(ctx, container_no=no)
        finally:
            ctx.close()

    def close() -> None:
        try:
            browser.close()
        finally:
            pw.stop()

    return look, close


def tick(db: Session, *, site=_site, pause: float = PAUSE_S) -> dict:
    """One pass. Three failures in a row: the site is down, the rest waits for a later pass."""
    todo = due(db)[:BATCH]
    db.commit()                                # no transaction is held open while the site is read
    if not todo:
        return {}
    out, bad = {"looked": 0, "found": 0, "failed": 0}, 0
    look, close = site()
    try:
        for tenant_id, no in todo:
            r = look(no)
            keep(db, tenant_id, no, r)
            out["looked"] += 1
            out["found"] += r.status == "found"
            out["failed"] += r.status == "error"
            bad = bad + 1 if r.status == "error" else 0
            if bad >= 3:
                break
            time.sleep(pause)
    finally:
        close()
    return out


_started = False


def start_scheduler() -> bool:
    """In the mail process (beside the DSR mails), once: its own thread."""
    global _started
    from app.core.config import get_settings

    if _started or get_settings().mail_intake_minutes <= 0:
        return False

    def _loop() -> None:
        from app.db.session import SessionLocal

        time.sleep(90)
        while True:
            db = SessionLocal()
            try:
                got = tick(db)
                if got:
                    logger.info("container places: %s", got)
            except Exception:  # noqa: BLE001 - never stop the loop
                logger.exception("container places check failed")
            finally:
                db.close()
            time.sleep(PASS_EVERY_S)

    threading.Thread(target=_loop, daemon=True, name="container-places").start()
    _started = True
    return True
