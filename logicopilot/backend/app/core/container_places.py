"""Where a Daily Status Report's containers are: port in / out and the CFS (or direct port delivery), from the public
LDB container site by container number. Nothing is written to the ERP.

A job whose papers gave no container number but that has an MBL: ICEGATE's public IGM enquiry gives the IGM and the
containers of that BL (igm_containers), and those are looked up. Before the IGM is filed there is nothing to find.
A job with neither may get one from the customer's mailboxes first (app/core/job_mail_lookup.py).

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
IGM_BATCH, IGM_PASS_S = 8, 300              # ICEGATE is slow (about 25 s a BL): a pass ends by itself
IGM_COLUMNS = COLUMNS | {"container_no", "containers"}
IGM_GIVE_UP = timedelta(days=60)            # after the job's date: no IGM will come under that MBL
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


def trip_days(row, linked: dict | None, ooc: date | None) -> tuple[date | None, date | None]:
    """(first, last) day a container of this job can have come: around the ship's inward date when its IGM is known,
    else from a little before the job until a little after its OOC."""
    i = (linked or {}).get("igm")
    came = (i.inward_date or i.igm_date) if i is not None else None
    if came:
        return came - TRIP_BEFORE_JOB, came + TRIP_BEFORE_JOB
    return (row.job_date - TRIP_BEFORE_JOB if row.job_date else None), (ooc + TRIP_AFTER_OOC if ooc else None)


def fits(c, days: tuple[date | None, date | None]) -> bool:
    """The trip the site shows is this job's: its first known day is one of trip_days()."""
    day = _day(c.port_in_at or c.port_out_at or c.cfs_in_at)
    return day is not None and (days[0] is None or day >= days[0]) and (days[1] is None or day <= days[1])


def settled(c) -> bool:
    """Nothing more to come: it reached the CFS, or left the port for a direct delivery."""
    return c.cfs_in_at is not None or (c.dpd and c.port_out_at is not None)


def _rows(db: Session, tenant_id: str, nos) -> dict:
    from app.models.container_place import ContainerPlace as C

    nos = list(nos)
    return {c.container_no: c for c in db.query(C).filter(C.tenant_id == tenant_id, C.container_no.in_(nos))} if nos else {}


def bl_key(raw) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(raw or "").upper())


def bls(row, detail: dict | None, linked: dict | None) -> tuple[str, str]:
    """(MBL, HBL) of a job: the ERP job's screen, else the job list, else the Cargora job's papers."""
    d, o = detail or {}, linked or {}
    mbl = bl_key(d.get("mbl_no") or row.mbl_no or o.get("mbl"))
    hbl = bl_key(d.get("hbl_no") or row.hbl_no or o.get("hbl"))
    return (mbl if 8 <= len(mbl) <= 40 else ""), ("" if hbl == mbl or len(hbl) > 40 else hbl)


def _igm_rows(db: Session, tenant_id: str, keys) -> dict:
    from app.models.container_place import IgmContainer as I

    mbls = {m for m, _h in keys if m}
    return {(i.mbl_no, i.hbl_no): i for i in
            db.query(I).filter(I.tenant_id == tenant_id, I.mbl_no.in_(mbls))} if mbls else {}


def with_mails(db: Session, tenant_id: str, rows: list, det: dict, linked: dict) -> dict[str, dict]:
    """linked_values(), and for a job without an MBL and a container number those its mails gave; "mail": that row."""
    from app.core.job_mail_lookup import rows_of

    out = dict(linked)
    for no, f in rows_of(db, tenant_id, [r.erp_job_no for r in rows]).items():
        r, o = next(x for x in rows if x.erp_job_no == no), linked.get(no)
        if not (f.mbl or f.containers) or numbers(o) or bls(r, det[no].data if no in det else None, o)[0]:
            continue
        out[no] = {**(o or {}), "mail": f, **({"mbl": f.mbl} if f.mbl else {})}
        if f.containers:
            out[no].update(container_no=list(f.containers), container_type=[])
    return out


def only_checked(linked: dict, places: dict) -> dict[str, dict]:
    """What the DSR may show of it: a mail's MBL that ICEGATE has (or the mail's text calls the MBL), a mail's
    container that came on a trip of that job (or that the IGM names)."""
    out = dict(linked)
    for no, o in linked.items():
        f = o.get("mail")
        if f is None:
            continue
        o = out[no] = dict(o)
        if not f.sure and not o.get("igm"):
            o.pop("mbl", None)
        if not o.get("igm_containers") and no not in places:
            o.pop("container_no", None)
    return out


def with_igm(db: Session, tenant_id: str, rows: list, det: dict, linked: dict, mails: bool = True) -> dict[str, dict]:
    """linked_values(), and for a job without a container number the ones of its IGM; "igm": the IGM row."""
    if mails:
        linked = with_mails(db, tenant_id, rows, det, linked)
    keys = {r.erp_job_no: bls(r, det[r.erp_job_no].data if r.erp_job_no in det else None, linked.get(r.erp_job_no))
            for r in rows}
    seen = _igm_rows(db, tenant_id, keys.values())
    out = dict(linked)
    for no, key in keys.items():
        i = seen.get(key)
        if i is None or not i.igm_no:
            continue
        o = out[no] = {**(linked.get(no) or {}), "igm": i}
        if i.containers and (o.get("mail") or not numbers(o)):       # a mail's container is only a lead
            o["container_no"], o["container_type"], o["igm_containers"] = list(i.containers), [], True
    return out


def numbers(linked: dict | None) -> list[str]:
    return list(dict.fromkeys(n for raw in (linked or {}).get("container_no") or [] if (n := valid(raw))))


# ------------------------------------------------------------------------------------- for the report

def values(db: Session, tenant_id: str, rows: list, linked: dict, ooc: dict) -> dict[str, dict]:
    """{ERP job number: {cfs, cfs_arrival_date, cntr_in_out}} - only what the site said about that job's own trip."""
    mine = {r.erp_job_no: numbers(linked.get(r.erp_job_no)) for r in rows}
    seen = _rows(db, tenant_id, {n for ns in mine.values() for n in ns})
    out: dict[str, dict] = {}
    for r in rows:
        days = trip_days(r, linked.get(r.erp_job_no), ooc.get(r.erp_job_no))
        got = [seen[n] for n in mine[r.erp_job_no] if n in seen and fits(seen[n], days)]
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

def _profiles(db: Session, now: datetime, columns=frozenset(COLUMNS)) -> list:
    from app.core import dsr
    from app.models.dsr import DsrProfile
    from app.models.erp_learning import ErpLearningRun as Run

    asked = {(r.report or {}).get("profile_id") for r in
             db.query(Run).filter(Run.kind == dsr.KIND, Run.created_at >= now - READ_NOW).all()}
    return [p for p in db.query(DsrProfile).all()
            if (p.enabled or p.id in asked) and (p.mail_search != "off" or columns & dsr.editable_keys(p))]


def _open_rows(db: Session, p, now: datetime, mails: bool = True) -> tuple[list, dict, dict, dict]:
    """(rows, details, linked values with the IGM's, OOC dates) of the DSR's open and just cleared jobs."""
    from app.core import dsr

    rows = dsr.scope_rows(db, p)
    det = dsr.details(db, p.tenant_id, [r.erp_job_no for r in rows])
    ooc = dsr.all_ooc_dates(db, p.tenant_id, rows, det)
    since = dsr._ist(now).date() - timedelta(days=CLEARED_DAYS)
    rows = [r for r in rows if not dsr.is_cleared(r, o := ooc.get(r.erp_job_no)) or (o and o >= since)]
    return rows, det, with_igm(db, p.tenant_id, rows, det, dsr.linked_values(db, p.tenant_id, rows), mails), ooc


def igm_due(db: Session, now: datetime | None = None) -> list[tuple[str, str, str, str]]:
    """(tenant, MBL, HBL, port code) to ask ICEGATE for now, the one looked at longest ago first: jobs without a
    container number whose IGM is not known yet."""
    from app.core import dsr

    now = now or dsr._now()
    want: dict[tuple, datetime] = {}
    never = datetime.min.replace(tzinfo=timezone.utc)
    for p in _profiles(db, now, IGM_COLUMNS):
        rows, det, linked, _ooc = _open_rows(db, p, now)
        keys = {r.erp_job_no: bls(r, det[r.erp_job_no].data if r.erp_job_no in det else None, linked.get(r.erp_job_no))
                for r in rows}
        seen = _igm_rows(db, p.tenant_id, keys.values())
        for r in rows:
            mbl, hbl = keys[r.erp_job_no]
            i = seen.get((mbl, hbl))
            at = dsr._aware(i.looked_at) if i else None
            o = linked.get(r.erp_job_no) or {}
            if (not mbl or (numbers(o) and (not o.get("mail") or o.get("igm_containers")))
                    or (r.job_date and dsr._ist(now).date() - r.job_date > IGM_GIVE_UP)
                    or (at and now - at < (AFTER_ERROR if i.error else LOOK_AGAIN))):
                continue
            want[(p.tenant_id, mbl, hbl, dsr.port_code(r.dest_port))] = at or never
    return sorted(want, key=lambda k: (want[k], k))


def due(db: Session, now: datetime | None = None) -> list[tuple[str, str]]:
    """(tenant, container number) to ask now, the one looked at longest ago first."""
    from app.core import dsr

    now = now or dsr._now()
    want: dict[tuple[str, str], datetime] = {}
    never = datetime.min.replace(tzinfo=timezone.utc)
    for p in _profiles(db, now):
        rows, _det, linked, ooc = _open_rows(db, p, now)
        shows = bool(COLUMNS & dsr.editable_keys(p))     # else only the containers its mails gave, to check them
        mine = {r.erp_job_no: numbers(o) if (o := linked.get(r.erp_job_no) or {}) and (shows or o.get("mail")) else []
                for r in rows}
        seen = _rows(db, p.tenant_id, {n for ns in mine.values() for n in ns})
        for r in rows:
            days = trip_days(r, linked.get(r.erp_job_no), ooc.get(r.erp_job_no))
            for n in mine[r.erp_job_no]:
                c = seen.get(n)
                at = dsr._aware(c.looked_at) if c else None
                if at and (now - at < (AFTER_ERROR if c.error else LOOK_AGAIN)
                           or (settled(c) and fits(c, days))):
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


def keep_igm(db: Session, tenant_id: str, mbl: str, hbl: str, result, now: datetime | None = None) -> None:
    """ICEGATE's answer for one BL. A failed look changes nothing but the error."""
    from app.core.dsr import _now
    from app.models.container_place import IgmContainer

    i = _igm_rows(db, tenant_id, [(mbl, hbl)]).get((mbl, hbl))
    if i is None:
        i = IgmContainer(tenant_id=tenant_id, mbl_no=mbl, hbl_no=hbl, containers=[], tries=0)
        db.add(i)
    i.looked_at = now or _now()
    if result.status == "error":
        i.error, i.tries = (result.error or "ICEGATE could not be read")[:500], (i.tries or 0) + 1
    else:
        i.error, i.tries = "", 0
        ev = {e.event_type: e for e in result.events}
        if "IGM" in ev:
            i.igm_no, i.igm_date = (ev["IGM"].igm_no or "")[:20], _day(ev["IGM"].igm_date)
            i.inward_date = _day(ev["INWARD"].event_at) if "INWARD" in ev else None
            i.containers = [n for raw in result.raw.get("containers") or [] if (n := valid(raw))]
    db.commit()


ICD = {"INWFD"}                             # Bangalore's inland depot: the IGM is filed at the sea port, Chennai


def _igm_site():
    """(look(MBL, HBL, port code) -> ReaderResult, close())."""
    from app.integrations.tracking_host import _import_tracking

    _import_tracking()
    from tracking.readers import icegate

    ctx_of, close = _browser()

    def look(mbl: str, hbl: str, port: str):
        ctx = ctx_of()
        try:
            return icegate.read(ctx, mbl=mbl, hbl=hbl or None, container_no=mbl, pod="" if port[:5] in ICD else port)
        finally:
            ctx.close()

    return look, close


def _browser():
    """(a new page context, close()): one browser for the pass."""
    from playwright.sync_api import sync_playwright

    from app.integrations.tracking_host import _import_tracking

    _import_tracking()
    from tracking.readers.terminals import UA

    pw = sync_playwright().start()
    try:
        browser = pw.chromium.launch(headless=True, args=["--no-sandbox"])
    except Exception:
        pw.stop()
        raise

    def close() -> None:
        try:
            browser.close()
        finally:
            pw.stop()

    return (lambda: browser.new_context(user_agent=UA, ignore_https_errors=True, viewport={"width": 1366, "height": 900})), close


def _site():
    """(look(container number) -> ReaderResult, close())."""
    from app.integrations.tracking_host import _import_tracking

    _import_tracking()
    from tracking.readers import ldb

    ctx_of, close = _browser()

    def look(no: str):
        ctx = ctx_of()
        try:
            return ldb.read(ctx, container_no=no)
        finally:
            ctx.close()

    return look, close


def igm_tick(db: Session, *, site=_igm_site, pause: float = PAUSE_S) -> dict:
    """One pass over ICEGATE, before the containers are looked up. Two failures in a row: it is down, later again."""
    todo = igm_due(db)[:IGM_BATCH]
    db.commit()
    if not todo:
        return {}
    out, bad, ends = {"bls": 0, "igm": 0, "with_containers": 0, "failed": 0}, 0, time.monotonic() + IGM_PASS_S
    look, close = site()
    try:
        for tenant_id, mbl, hbl, port in todo:
            r = look(mbl, hbl, port)
            keep_igm(db, tenant_id, mbl, hbl, r)
            out["bls"] += 1
            out["igm"] += r.status == "found"
            out["with_containers"] += bool(r.status == "found" and r.raw.get("containers"))
            out["failed"] += r.status == "error"
            bad = bad + 1 if r.status == "error" else 0
            if bad >= 2 or time.monotonic() > ends:
                break
            time.sleep(pause)
    finally:
        close()
    return out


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
        from app.core import job_mail_lookup
        from app.db.session import SessionLocal

        time.sleep(90)
        while True:
            for name, step in (("job mails", job_mail_lookup.tick), ("IGM containers", igm_tick), ("container places", tick)):
                db = SessionLocal()
                try:
                    got = step(db)
                    if got:
                        logger.info("%s: %s", name, got)
                except Exception:  # noqa: BLE001 - never stop the loop
                    logger.exception("%s check failed", name)
                finally:
                    db.close()
            time.sleep(PASS_EVERY_S)

    threading.Thread(target=_loop, daemon=True, name="container-places").start()
    _started = True
    return True
