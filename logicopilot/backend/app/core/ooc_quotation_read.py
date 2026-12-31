"""OOC Copy Automation, phase 3: the quotation read robot - fills each import job's ERP quotation name + branch
in the ERP job register from Live IMPEX itself, so an OOC copy can go to the right customer.

Why: the Pending / Completed Jobs reports carry no quotation branch (Live IMPEX is asked to add it; until
then this robot reads it). The report reads never fill or clear these fields - only this robot does.

  Queue      Import jobs of the last WINDOW_DAYS days with a BE number and an empty quotation name or branch,
             whose next try is due. Priority: 0 = an OOC copy is waiting for it; 1 = still before OOC
             (Pending report, Pending for not past OOC); 2 = the rest not past OOC (night only). A job
             already past OOC (Out of charge / Delivery / Docket closed, or in the Completed report) is
             skipped unless a copy waits. It stays queued until both are read: a new job may not have
             them entered yet - after a try without them, again in 2 hours (3 tries), then once a day,
             and not after MAX_TRIES.
  Steps      (app/integrations/erp_quotation_read.quotation_step) the spare read-only login, search the
             job, open it, Entity tab > Customer row > Edit, read Name and the Address drop-down, Cancel,
             the job's own Close. Never Save: only the Edit and Cancel posts pass the guard.
  Other tabs in the same visit, once the quotation is kept: the values a switched-on DSR or the Bond Documents
             pack needs (app/core/job_details.py). A failure there never touches the quotation.
  Runs       on the ERP server's learning scheduler, never beside a register read (they share the spare
             login and the run lock): after each register read, every quotation_every_hours (2) in the
             daytime, at once when an OOC copy waits, and "Read quotation now". DAY_BATCH jobs per run in
             the daytime (opening a job locks it in Live IMPEX for about 30 seconds), NIGHT_BATCH at night.
  Switch     Skill Studio > ERP job register > Quotation read robot, per customer (off by default). Once Live
             IMPEX's report carries the branch, switch it off.
"""
from __future__ import annotations

import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

KIND = "quotation"
WINDOW_DAYS = 30
DAY_BATCH = 20
NIGHT_BATCH = 50
FAST_TRIES = 3              # tries 2 hours apart, then once a day
MAX_TRIES = 10
ON_DEMAND_GAP_MIN = 10      # an OOC copy waiting starts a run at once - at most this often
PAST_OOC = ("OUT OF CHARGE", "DELIVERY", "DOCKET CLOSED", "DELIVERED", "COMPLETED")
FRUITLESS_VISITS = 3         # go_on: so many browsers in a row that read nothing = the login or the ERP, not the jobs


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(d: datetime | None) -> datetime | None:
    return d.replace(tzinfo=timezone.utc) if d is not None and d.tzinfo is None else d


def _ist(now: datetime):
    from zoneinfo import ZoneInfo

    return now.astimezone(ZoneInfo("Asia/Kolkata"))


def is_daytime(now: datetime, sch: dict | None = None) -> bool:
    lo, hi = (sch or {}).get("quotation_day") or [8, 20]
    return int(lo) <= _ist(now).hour < int(hi)


def past_ooc(row) -> bool:
    return (row.report or "") == "completed" or (row.pending_for or row.pending_before or "").strip().upper() in PAST_OOC


def waiting_jobs(db: Session, tenant_id: str) -> set[str]:
    """ERP job numbers an OOC copy is waiting on ("No quotation"), last WINDOW_DAYS days."""
    from app.models.ooc_copies import OocCopy

    since = _now() - timedelta(days=WINDOW_DAYS)
    return {n for (n,) in db.query(OocCopy.erp_job_no).filter(
        OocCopy.tenant_id == tenant_id, OocCopy.copy_kind == "ooc", OocCopy.status == "no_quotation", OocCopy.erp_job_no != "",
        OocCopy.created_at >= since)}


def _needs(db: Session, tenant_id: str, now: datetime):
    from sqlalchemy import or_

    from app.models.erp_job_register import ErpJobRegister as R

    from sqlalchemy.orm import load_only

    since = _ist(now).date() - timedelta(days=WINDOW_DAYS)
    # Only the columns the queue sorts and filters on (about 3,700 rows, read every scheduler minute):
    # the full register rows were ~8 GB of database traffic in two days. A row picked for a read loads
    # the rest of itself when it is used.
    return db.query(R).options(load_only(R.id, R.tenant_id, R.erp_job_no, R.report, R.pending_for, R.pending_before, R.be_sb_date,
                                         R.job_date, R.quotation_next_at, R.quotation_tries)).filter(
        R.tenant_id == tenant_id, R.job_type == "Import", R.be_sb_no != "",
        or_(R.quotation == "", R.quotation_branch == ""), R.quotation_tries < MAX_TRIES,
        or_(R.job_date.is_(None), R.job_date >= since))


def priority(row, waiting: set[str]) -> int | None:
    if row.erp_job_no in waiting:
        return 0
    if past_ooc(row):
        return None
    return 1 if (row.report or "") == "pending" else 2


def _code(job_no: str) -> str:
    return (job_no.split("/")[0] if "/" in job_no else "").strip().upper()


def branch_logins(db: Session, tenant_id: str) -> dict[str, dict] | None:
    """Reads on the branch logins (branch_reads.py): job number code -> login. None = the spare login reads."""
    from app.core import branch_reads as br

    return br.by_code(db, tenant_id) if br.reads_with(db) == br.BRANCH else None


def queue(db: Session, tenant_id: str, now: datetime | None = None, *, daytime: bool | None = None,
          limit: int | None = None) -> list:
    """The jobs to read now, most urgent first. Daytime: only priorities 0-1, DAY_BATCH; night: NIGHT_BATCH."""
    now = now or _now()
    day = is_daytime(now) if daytime is None else daytime
    waiting = waiting_jobs(db, tenant_id)
    logins = branch_logins(db, tenant_id)
    out = []
    for r in _needs(db, tenant_id, now).all():
        if logins is not None and _code(r.erp_job_no) not in logins:
            continue                                         # no branch login lists it: never takes a place
        p = priority(r, waiting)
        if p is None or (day and p > 1):
            continue
        nxt = _aware(r.quotation_next_at)
        if nxt and nxt > now and p > 0:
            continue
        out.append((p, -(r.be_sb_date or r.job_date or date.min).toordinal(), r.erp_job_no, r))
    out.sort(key=lambda x: x[:3])
    n = limit or (DAY_BATCH if day else NIGHT_BATCH)
    return [x[3] for x in out[:n]]


def counts(db: Session, tenant_id: str, now: datetime | None = None) -> dict:
    """For the screen: jobs waiting for a read, by priority, read so far, and given up."""
    from app.models.erp_job_register import ErpJobRegister as R

    now = now or _now()
    waiting = waiting_jobs(db, tenant_id)
    c = {"ooc_waiting": 0, "before_ooc": 0, "other": 0, "skipped_past_ooc": 0}
    for r in _needs(db, tenant_id, now).all():
        p = priority(r, waiting)
        c[{0: "ooc_waiting", 1: "before_ooc", 2: "other", None: "skipped_past_ooc"}[p]] += 1
    c["read"] = db.query(R).filter(R.tenant_id == tenant_id, R.quotation != "", R.quotation_branch != "").count()
    c["gave_up"] = db.query(R).filter(R.tenant_id == tenant_id, R.quotation_tries >= MAX_TRIES,
                                      (R.quotation == "") | (R.quotation_branch == "")).count()
    return c


def save_result(db: Session, row, got: dict | None, error: str = "", now: datetime | None = None) -> bool:
    """One job's read. Both found: kept, off the queue. Otherwise: tried again later (2 h, then daily)."""
    now = now or _now()
    got = got or {}
    name = " ".join(str(got.get("name") or "").split())[:255]
    branch = " ".join(str(got.get("branch") or "").split())[:255]
    row.quotation_read_at = now
    if got.get("quotation_no"):
        row.quotation_no = str(got["quotation_no"]).strip()[:50]
    if name and branch and not error and not got.get("error"):
        row.quotation, row.quotation_branch = name, branch
        row.quotation_branch_sno = str(got.get("branch_sno") or "").strip()[:20]
        row.quotation_error, row.quotation_next_at = "", None
        return True
    row.quotation_tries = (row.quotation_tries or 0) + 1
    row.quotation_error = (error or got.get("error") or
                           ("no quotation name" if not name else "no quotation branch") + " on the Entity tab yet")[:2000]
    row.quotation_next_at = now + (timedelta(hours=2) if row.quotation_tries < FAST_TRIES else timedelta(days=1))
    return False


# ------------------------------------------------------------------------------------- when it runs

def _last_run(db: Session, tenant_id: str):
    from app.models.erp_learning import ErpLearningRun

    return (db.query(ErpLearningRun).filter(ErpLearningRun.kind == KIND, ErpLearningRun.tenant_id == tenant_id)
            .order_by(ErpLearningRun.created_at.desc()).first())


REGISTER_GAP_MIN = 45       # no new run this close before a register read (it would be blocked behind it)


def near_register_time(sch: dict, now: datetime) -> bool:
    """A scheduled register read starts within REGISTER_GAP_MIN minutes (India time)."""
    if not sch.get("register_on"):
        return False
    ist = _ist(now)
    mins = ist.hour * 60 + ist.minute
    for t in sch.get("register_times") or []:
        at = int(t[:2]) * 60 + int(t[3:5])
        if 0 <= (at - mins) % (24 * 60) < REGISTER_GAP_MIN:
            return True
    return False


def due(db: Session, now: datetime | None = None) -> list[dict]:
    """Customers whose quotation read is due now: {"tenant_id", "why"} - an OOC copy waiting, a register read
    finished since the last quotation run, or quotation_every_hours passed in the daytime. Only with jobs
    in the queue."""
    from app.core.erp_learning import schedule
    from app.core.erp_register_pull import KIND as REG
    from app.models.erp_learning import ErpLearningRun

    now = now or _now()
    sch = schedule(db)
    out = []
    if near_register_time(sch, now):
        return out
    for tid in sch.get("quotation_tenants") or []:
        top = queue(db, tid, now, limit=5)                  # built once: it reads the whole register queue
        if not top:
            continue
        last = _last_run(db, tid)
        last_at = _aware(last.created_at) if last else None
        why = ""
        waiting = waiting_jobs(db, tid)
        if waiting and (last_at is None or now - last_at >= timedelta(minutes=ON_DEMAND_GAP_MIN)):
            if any(priority(r, waiting) == 0 for r in top):
                why = "ooc"
        if not why:
            reg = (db.query(ErpLearningRun).filter(ErpLearningRun.kind == REG, ErpLearningRun.tenant_id == tid,
                                                   ErpLearningRun.status.in_(("done", "stopped")))
                   .order_by(ErpLearningRun.finished_at.desc()).first())
            fin = _aware(reg.finished_at) if reg else None
            if fin and (last_at is None or fin > last_at):
                why = "after_register"
        if not why and is_daytime(now, sch):
            if last_at is None or now - last_at >= timedelta(hours=int(sch.get("quotation_every_hours") or 2)):
                why = "every"
        if why:
            out.append({"tenant_id": tid, "why": why})
    return out


def request(db: Session, *, tenant_id: str, by: str) -> dict:
    """"Read quotation now": a requested run for the ERP server's scheduler (one at a time)."""
    from app.models.erp_learning import ErpLearningRun

    busy = db.query(ErpLearningRun).filter(ErpLearningRun.kind == KIND,
                                           ErpLearningRun.status.in_(("requested", "running"))).first()
    if busy is not None:
        return {"error": f"a quotation read is already {busy.status}"}
    if not queue(db, tenant_id, limit=1, daytime=False):
        return {"error": "No job is waiting for its quotation - nothing to read."}
    run = ErpLearningRun(kind=KIND, tenant_id=tenant_id, status="requested", counts={},
                         report={"trigger": "manual", "by": by})
    db.add(run)
    db.commit()
    return {"run": {"id": run.id, "status": run.status}}


def runs(db: Session, tenant_id: str, limit: int = 10) -> list[dict]:
    from app.models.erp_learning import ErpLearningRun

    q = (db.query(ErpLearningRun).filter(ErpLearningRun.kind == KIND, ErpLearningRun.tenant_id == tenant_id)
         .order_by(ErpLearningRun.created_at.desc()).limit(limit))
    return [{"id": r.id, "status": r.status, "error": r.error, "trigger": (r.report or {}).get("trigger", ""),
             "counts": r.counts or {}, "created_at": r.created_at.isoformat() if r.created_at else None,
             "finished_at": r.finished_at.isoformat() if r.finished_at else None} for r in q]


# ------------------------------------------------------------------------------------- one run

def login_branch(job_no: str, sch: dict | None = None) -> str:
    """The Live IMPEX branch whose job list has this job (the job number's first part)."""
    code = (job_no.split("/")[0] if "/" in job_no else "").upper()
    names = {"MAA": "Chennai", "BLR": "Bangalore", "MUM": "Mumbai", "HYD": "Hyderabad"}
    for name, c in ((sch or {}).get("branch_codes") or {}).items():
        names.setdefault(str(c).upper(), str(name).title())
    return names.get(code, "")


def run(db: Session, tenant_id: str, *, now: datetime | None = None, daytime: bool | None = None,
        reader=None) -> dict:
    """Read the queue's jobs: one login per Live IMPEX branch + Air/Sea list. `reader(group, items, on_done)`
    replaces the ERP visit (tests). Returns counts."""
    from app.core.erp_learning import schedule
    from app.integrations.erp_quotation_read import job_mode

    from app.core.branch_reads import NotNow

    now = now or _now()
    sch = schedule(db)
    forgive_login_failures(db, tenant_id)
    logins = branch_logins(db, tenant_id)
    rows = queue(db, tenant_id, now, daytime=daytime)
    groups: dict[tuple[str, str], list] = {}
    out = {"jobs": len(rows), "found": 0, "not_yet": 0, "failed": 0, "no_branch_login": 0}
    for r in rows:
        br = logins[_code(r.erp_job_no)]["branch"] if logins is not None else login_branch(r.erp_job_no, sch)
        if not br:
            save_result(db, r, None, f"no Live IMPEX branch known for {r.erp_job_no.split('/')[0]}", now)
            out["no_branch_login"] += 1
            continue
        groups.setdefault((br, job_mode(r.erp_job_no)), []).append(r)
    db.commit()
    today = _ist(now).date()

    lock = threading.Lock()                        # several branches write their counts and rows

    def one_group(sess: Session, branch: str, mode: str, items: list) -> None:
        kept: set[str] = set()                 # quotations saved in the middle of their visit

        def save(row, got: dict, err: str = "") -> None:
            if save_result(sess, row, got, err):
                out["found"] += 1
            elif err or got.get("error"):
                out["failed"] += 1
            else:
                out["not_yet"] += 1
            sess.commit()

        by_no = {r.erp_job_no: r for r in items}

        def keep(job_no: str, got: dict) -> None:
            with lock:
                save(by_no[job_no], got)
                kept.add(job_no)

        def on_done(row, result: dict) -> None:
            got = (result or {}).get("show_me") or {}
            with lock:
                if row.erp_job_no not in kept:
                    save(row, got, (result or {}).get("error") or "")
                if got.get("details"):
                    _save_details(sess, row, got["details"], out)

        try:
            step = _step(sess, tenant_id, items, keep, lock)
            if reader is None and logins is not None:
                _read_on_branch(sess, logins[_code(items[0].erp_job_no)], mode, items, on_done, today, step=step)
            else:
                (reader or _read_from_erp)(sess, branch, mode, items, on_done, today, **({} if reader else {"step": step}))
        except NotNow as exc:                      # busy or not logged in: the jobs keep their place, no try used
            logger.info("quotation read %s %s: %s", branch, mode, exc)
            with lock:
                sess.rollback()
                out["later"] = out.get("later", 0) + sum(1 for r in items if _aware(r.quotation_read_at) is None
                                                         or _aware(r.quotation_read_at) < now)
        except Exception as exc:  # noqa: BLE001 - one branch never stops the others
            logger.warning("quotation read %s %s failed", branch, mode, exc_info=True)
            with lock:
                sess.rollback()
                for r in items:
                    if r.quotation_read_at is None or _aware(r.quotation_read_at) < now:
                        save_result(sess, r, None, f"{type(exc).__name__}: {str(exc)[:300]}", now)
                        out["failed"] += 1
                sess.commit()

    branches = list(dict.fromkeys(b for b, _m in groups))
    if reader is None and logins is not None and len(branches) > 1:
        # each branch on its own ERP login, at the same time (25 Dec 2026); within one login still one job at a
        # time, because the ERP keeps one job list per login and two searches would mix their jobs
        from app.models.erp_job_register import ErpJobRegister as R

        ids = {k: [r.id for r in v] for k, v in groups.items()}
        db.commit()

        def one_branch(branch: str) -> None:
            with Session(bind=db.get_bind()) as sess:
                for (b, mode), rid in ids.items():
                    if b == branch:
                        with lock:
                            got = {r.id: r for r in sess.query(R).filter(R.id.in_(rid)).all()}
                        one_group(sess, b, mode, [got[i] for i in rid if i in got])

        with ThreadPoolExecutor(max_workers=len(branches), thread_name_prefix="quotation") as pool:
            for f in [pool.submit(one_branch, b) for b in branches]:
                f.result()
        db.expire_all()
    else:
        for (branch, mode), items in groups.items():
            one_group(db, branch, mode, items)
    # the copies waiting on these jobs are matched again by the OOC check (ooc_copies.rematch_due) as soon
    # as it sees this run finished - it runs where the mailboxes are read and sent from
    return out


def _step(sess: Session, tenant_id: str, items: list, keep, lock):
    """The visit's step: the quotation, then the other tabs of the jobs that need them. Choosing those jobs must
    never stop the quotation read."""
    from app.core import job_details
    from app.integrations.erp_quotation_read import quotation_step

    kinds: dict = {}
    try:
        with lock:
            kinds = job_details.wanted(sess, tenant_id, items)
    except Exception:  # noqa: BLE001
        logger.warning("job details: the jobs to read could not be chosen", exc_info=True)
        with lock:
            sess.rollback()
    return job_details.visit(quotation_step(live=True, fast=True), kinds, keep)


def _save_details(sess: Session, row, got: dict, out: dict) -> None:
    from app.core import job_details

    tid, no = row.tenant_id, row.erp_job_no
    try:
        ok = job_details.save(sess, tid, no, got)
        out["details" if ok else "details_failed"] = out.get("details" if ok else "details_failed", 0) + 1
    except Exception:  # noqa: BLE001 - the quotation is saved already
        logger.warning("job details of %s not saved", no, exc_info=True)
        sess.rollback()


def forgive_login_failures(db: Session, tenant_id: str) -> int:
    """A try that failed only because the robot could not log in says nothing about the job: it does not count."""
    from app.models.erp_job_register import ErpJobRegister as R

    n = db.query(R).filter(R.tenant_id == tenant_id, R.quotation_error.like("%Login failed%")).update(
        {R.quotation_tries: 0, R.quotation_next_at: None, R.quotation_error: ""}, synchronize_session=False)
    db.commit()
    return n


def _read_on_branch(db: Session, bs: dict, mode: str, rows: list, on_done, today: date, *, turn=None,
                    step=None, stop=None, go_on: bool = False) -> None:
    """One group on its branch login (branch_reads.py): no login, no logout, one job at a time, and an ERP entry
    that has come goes first. Jobs not reached stay in the queue.
    go_on (the DSR read, 30 Dec 2026): a job whose window closes takes the browser with it and the next job fails too.
    So the rest is read in a fresh browser on the same saved session; only FRUITLESS_VISITS in a row without one job
    read end the group. Off (the quotation read): two errors in a row end it, as before."""
    from app.core import branch_reads as br
    from app.core.erp_final_pull import run_final_pull
    from app.integrations.erp_quotation_read import quotation_step

    todo = list(rows)
    by_no = {r.erp_job_no: r for r in todo}
    turn = turn or br.Turn(bs, alone=True)             # the ERP has one job list per login: nobody else searches it
    state = {"first": True, "errors": 0, "read": 0, "ended": False, "closed": False}

    def next_job():
        if state["errors"] >= 2 or state["closed"]:    # two in a row: the session, not the jobs
            return None
        if not todo or (stop is not None and stop()) or (not state["first"] and not turn.again()):
            state["ended"] = True
            return None
        state["first"] = False
        r = todo.pop(0)
        age = (today - r.job_date).days if r.job_date else 30
        return {"job_no": r.erp_job_no, "age_days": max(age, 0)}

    def job_done(item: dict, jr: dict) -> None:
        err = (jr or {}).get("error") or ""
        state["errors"] = state["errors"] + 1 if err else 0
        state["read"] += 0 if err else 1
        state["closed"] = go_on and "has been closed" in err
        on_done(by_no[item["job_no"]], jr)

    if not turn.take():
        raise turn.busy()
    fruitless = 0
    try:
        while True:
            rep = run_final_pull(db, next_job=next_job, mode=mode,
                                 show_me=step or quotation_step(live=True, fast=True), on_job_done=job_done,
                                 discover=False, accept_portal_prompt=False, end_other_session=False,
                                 branch_session=br.live(bs))
            dead = "SESSION_LOST" in (rep.get("error") or "")
            fruitless = 0 if state["read"] else fruitless + 1
            if not go_on or dead or state["ended"] or not todo or not rep.get("jobs") or fruitless >= FRUITLESS_VISITS:
                break
            logger.info("%s %s: the read goes on in a fresh browser, %d job(s) left", bs["branch"], mode, len(todo))
            if not turn.again():                       # an ERP entry has come and stays: the rest is read next time
                break
            state.update(first=True, errors=0, read=0, closed=False)
    finally:
        turn.release()
    if dead or (fruitless >= FRUITLESS_VISITS if go_on else state["errors"] >= 2):
        br.lost(bs)
    if rep.get("error") and not rep.get("jobs"):
        raise br.NotNow(rep["error"])


def _read_from_erp(db: Session, branch: str, mode: str, rows: list, on_done, today: date, *, step=None,
                   stop=None) -> None:
    from app.core.erp_final_pull import run_final_pull
    from app.integrations.erp_quotation_read import quotation_step

    todo = list(rows)
    by_no = {r.erp_job_no: r for r in todo}

    def next_job():
        if not todo or (stop is not None and stop()):
            return None
        r = todo.pop(0)
        age = (today - r.job_date).days if r.job_date else 30
        return {"job_no": r.erp_job_no, "age_days": max(age, 0)}

    # discover=False: a queue of known jobs (the default True is the one-job explorer - it refused the
    # queue on production, 16 Dec 2026); the spare login is Cargora's own, so its old session (a run cut
    # off by a restart) is ended, as the register and learning robots do
    rep = run_final_pull(db, next_job=next_job, mode=mode, branch=branch,
                         show_me=step or quotation_step(live=True, fast=True),
                         on_job_done=lambda item, jr: on_done(by_no[item["job_no"]], jr),
                         discover=False, accept_portal_prompt=True, end_other_session=True)
    if rep.get("error") and not rep.get("jobs"):
        raise RuntimeError(rep["error"])
