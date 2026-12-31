"""Self-learning ERP: what starts the learning run (`erp-learn-shadow`) - on its own at night, or
when a Super Admin presses "Run now" in Skill Studio > Switches.

Runs in ONE process: the ERP server (PROCESS_ROLE=erp), or the single server (all), behind the
singleton lock - the server that has Chromium and the spare read-only ERP login. Every minute:

  * a "Run now" request (an ErpLearningRun kind="shadow", status="requested", written by the
    website) is started at once - even with learning switched off and in the daytime, because a
    person asked for it; the run still uses only the spare read-only login and changes nothing in
    the ERP;
  * otherwise, while learning is ON and inside the learning hours, a run is started when the last
    one started "every_minutes" ago or more (the schedule: Skill Studio > Switches, or the .env defaults).

Each run is its own process (`python -m app.cli erp-learn-shadow`), with a time limit, so a stuck
browser can never hang the app. Its JSON result is kept on the run row for Skill Studio > Night runs.
"""
from __future__ import annotations

import json
import logging
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

logger = logging.getLogger(__name__)

KIND = "shadow"
TICK_SECONDS = 60
RUN_TIMEOUT_SECONDS = 90 * 60
MAX_RESUMES = 2              # queue engine: a run cut off by a restart goes on, at most this often
RESUME_WITHIN = timedelta(hours=6)   # an ERP read cut off by a restart goes on only this long after it began
LOGINS_WAIT_SECONDS = 10 * 60        # after a start of the server: this long for the branch logins to come back
BACKEND_DIR = Path(__file__).resolve().parents[2]
_started = False


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _engine() -> str:
    from app.core import erp_learning_queue as lq

    return "queue" if lq.enabled() else "classic"


def _aware(d: datetime | None) -> datetime | None:
    return d.replace(tzinfo=timezone.utc) if d is not None and d.tzinfo is None else d


def request_run(db, *, limit: int, by: str, stream: str = "") -> dict:
    """Website side of "Run now": write a request for the scheduler. One at a time."""
    from app.models.erp_learning import ErpLearningRun

    busy = (db.query(ErpLearningRun).filter(ErpLearningRun.kind == KIND,
                                            ErpLearningRun.status.in_(("requested", "running"))).first())
    if busy is not None:
        return {"error": f"a learning run is already {busy.status}", "run": run_out(busy)}
    run = ErpLearningRun(kind=KIND, status="requested", counts={},
                         report={"trigger": "manual", "limit": limit, "stream": stream, "by": by,
                                 "requested_at": _now().isoformat(), "engine": _engine()})
    db.add(run)
    db.commit()
    return {"run": run_out(run)}


def run_out(r) -> dict:
    rep = r.report or {}
    return {"id": r.id, "status": r.status, "trigger": rep.get("trigger", ""), "by": rep.get("by", ""),
            "limit": rep.get("limit"), "stream": rep.get("stream", ""), "counts": r.counts or {}, "error": r.error or "",
            "result": rep.get("result"), "progress": rep.get("progress"), "engine": rep.get("engine", "classic"),
            "resumed": rep.get("resumed", 0),
            "requested_at": rep.get("requested_at"),
            "started_at": r.started_at.isoformat() if r.started_at else None,
            "finished_at": r.finished_at.isoformat() if r.finished_at else None}


def current_and_last(db) -> tuple[dict | None, dict | None]:
    from app.models.erp_learning import ErpLearningRun

    q = db.query(ErpLearningRun).filter(ErpLearningRun.kind == KIND)
    cur = q.filter(ErpLearningRun.status.in_(("requested", "running"))).order_by(ErpLearningRun.created_at.desc()).first()
    last = (q.filter(ErpLearningRun.status.in_(("done", "failed", "skipped")))
            .order_by(ErpLearningRun.created_at.desc()).first())
    return (run_out(cur) if cur else None), (run_out(last) if last else None)


def _counts(result: dict) -> dict:
    """A few numbers for the run list."""
    if not isinstance(result, dict):
        return {}
    pulls = result.get("pulls") or []
    pulled = sum(1 for p in pulls for j in p.get("jobs", []) if j.get("snapshot"))
    out = {"due": len(result.get("due") or []), "pulled": pulled,
           "compared": (result.get("compared") or {}).get("jobs", 0)}
    sug = result.get("suggested") or {}
    if isinstance(sug.get("created"), int):
        out["suggested"] = sug["created"]
    return out


def progress_writer(run_id: str):
    """For the run's own process: a function that records where the run is (step, job, n of total)
    on its run row, in its own short session - Skill Studio polls it for the live view."""
    from app.db.session import SessionLocal
    from app.models.erp_learning import ErpLearningRun

    def write(p: dict) -> None:
        db = SessionLocal()
        try:
            run = db.get(ErpLearningRun, run_id)
            if run is not None:
                prev = (run.report or {}).get("progress") or {}
                done_jobs = list(prev.get("results") or [])
                if p.get("last"):
                    done_jobs.append(p["last"])
                run.report = {**(run.report or {}), "progress": {**{k: v for k, v in p.items() if k != "last"},
                                                                "results": done_jobs[-50:], "at": _now().isoformat()}}
                db.commit()
        except Exception:  # noqa: BLE001 - progress is for the screen only; the run goes on
            db.rollback()
        finally:
            db.close()
    return write


def _last_json(out: str) -> dict | None:
    """The CLI prints its result as indented JSON last: it starts on a line that is just "{"."""
    lines = out.splitlines()
    for i in range(len(lines) - 1, -1, -1):
        if lines[i].rstrip() == "{":           # top level only: nested ones are indented
            try:
                v = json.loads("\n".join(lines[i:]))
                return v if isinstance(v, dict) else None
            except ValueError:
                return None
    return None


def _execute(run_id: str, *, manual: bool, limit: int | None, stream: str = "") -> None:
    """Run one learning run in its own process and record the outcome on the run row."""
    from app.db.session import SessionLocal
    from app.models.erp_learning import ErpLearningRun

    cmd = [sys.executable, "-m", "app.cli", "erp-learn-shadow"]
    if limit:
        cmd += ["--limit", str(limit)]
    if manual:
        cmd += ["--any-time", "--even-if-off"]
    if stream:
        cmd += ["--stream", stream]
    timeout = max(RUN_TIMEOUT_SECONDS, int(limit or 0) * 180)    # about a minute a job; three to be safe
    if not manual and not limit:
        timeout = max(timeout, _night_timeout())               # a continuous night run may last the night
    status, error, result = "failed", "", None
    try:
        import os

        env = {**os.environ, "CARGORA_LEARNING_RUN_ID": run_id}       # the run reports its progress there
        p = subprocess.run(cmd, cwd=str(BACKEND_DIR), capture_output=True, text=True, timeout=timeout, env=env)
        out = (p.stdout or "").strip()
        result = _last_json(out)
        if p.returncode != 0 or result is None:
            error = ((p.stderr or "") + "\n" + out).strip()[-600:] or f"exit code {p.returncode}"
        elif result.get("skipped"):
            status, error = "skipped", str(result["skipped"])[:300]
        else:
            status = "done"
            errs = [x.get("error") for x in result.get("pulls") or [] if x.get("error")]
            if errs:
                error = "; ".join(errs)[:600]
    except subprocess.TimeoutExpired:
        error = f"stopped after {timeout // 60} minutes"
    except Exception as exc:  # noqa: BLE001 - recorded on the run, never raised into the loop
        error = f"{type(exc).__name__}: {str(exc)[:300]}"
    db = SessionLocal()
    try:
        run = db.get(ErpLearningRun, run_id)
        if run is not None:
            run.status, run.error, run.finished_at = status, error, _now()
            run.counts = _counts(result or {})
            run.report = {**(run.report or {}), "result": result}
            db.commit()
    finally:
        db.close()
    logger.info("ERP learning run %s (%s): %s %s", run_id, "manual" if manual else "night", status, error[:120])


def _night_timeout() -> int:
    """Seconds to the end of the learning hours plus 30 minutes for the last jobs and the learn stage."""
    from app.core.erp_learning import learning_window_end
    from app.db.session import SessionLocal

    db = SessionLocal()
    try:
        end = learning_window_end(None, db)
    finally:
        db.close()
    return int((end - _now()).total_seconds()) + 30 * 60 if end else 0


def _execute_register(run_id: str) -> None:
    """One register run (app/core/erp_register_pull.py) in its own process; the outcome on its row."""
    import os

    from app.db.session import SessionLocal
    from app.models.erp_learning import ErpLearningRun

    cmd = [sys.executable, "-m", "app.cli", "erp-register-pull", "--run-id", run_id]
    status, error, result = "failed", "", None
    timeout = 30 * 60
    try:                                       # about 5 minutes a day (7 branches x 2 reports), 30 minutes at least
        from datetime import date as _d

        db0 = SessionLocal()
        try:
            r0 = db0.get(ErpLearningRun, run_id)
            rep0 = (r0.report or {}) if r0 else {}
            days = (_d.fromisoformat(rep0["to"]) - _d.fromisoformat(rep0["from"])).days + 1
            timeout = max(timeout, days * 5 * 60 + 10 * 60)
            from app.core.branch_reads import BRANCH, reads_with

            if reads_with(db0) == BRANCH:              # it also waits for quiet moments between ERP entries
                timeout += 60 * 60
        finally:
            db0.close()
    except Exception:  # noqa: BLE001
        pass
    from app.core.erp_register_pull import stop_requested

    killed = ""
    try:
        import tempfile
        import time as _t

        with tempfile.TemporaryFile("w+") as fo, tempfile.TemporaryFile("w+") as fe:
            p = subprocess.Popen(cmd, cwd=str(BACKEND_DIR), stdout=fo, stderr=fe, text=True, env={**os.environ})
            began, asked = _t.monotonic(), None
            while p.poll() is None:
                _t.sleep(5)
                waited = _t.monotonic() - began
                if waited > timeout:
                    killed = f"stopped after {timeout // 60} minutes - the days read before that are saved"
                elif asked is None and stop_requested(run_id):
                    asked = _t.monotonic()                    # Stop pressed: the robot ends at its next branch
                elif asked is not None and _t.monotonic() - asked > 5 * 60:
                    killed = "stopped (the robot did not end by itself within 5 minutes) - the days read before are saved"
                if killed:
                    p.kill()
                    p.wait()
                    break
            fo.seek(0); fe.seek(0)
            out, err = fo.read().strip(), fe.read()
        result = _last_json(out)
        if killed:
            error = killed
            status = "stopped" if asked is not None else "failed"
        elif p.returncode != 0 or result is None:
            error = (err + "\n" + out).strip()[-600:] or f"exit code {p.returncode}"
        elif result.get("stopped"):
            status, error = "stopped", "stopped by a person - the days read before are saved"
        else:
            status = "done"
    except Exception as exc:  # noqa: BLE001
        error = f"{type(exc).__name__}: {str(exc)[:300]}"
    db = SessionLocal()
    try:
        run = db.get(ErpLearningRun, run_id)
        if run is not None:
            saved = (result or {}).get("saved") or {}
            if status == "stopped" and (run.report or {}).get("stop_by"):
                error = error.replace("a person", run.report["stop_by"])
            run.status, run.error, run.finished_at = status, error, _now()
            run.counts = {**{k: (v or {}).get("read", 0) for k, v in saved.items()},
                          "matched": max([(v or {}).get("matched", 0) for v in saved.values()] or [0])}
            run.report = {**(run.report or {}), "result": result}
            db.commit()
    finally:
        db.close()
    logger.info("ERP register run %s: %s %s", run_id, status, error[:120])


def register_tick(db, *, now: datetime | None = None, execute=_execute_register) -> str:
    """The register's turn (never beside a learning run - they share the spare login): a requested
    run first, else a scheduled one that is due. Returns what it did."""
    from app.core import erp_register_pull as reg
    from app.models.erp_learning import ErpLearningRun

    now = now or _now()
    for r in db.query(ErpLearningRun).filter(ErpLearningRun.kind == reg.KIND, ErpLearningRun.status == "running").all():
        began = _aware(r.started_at or r.created_at)
        if began and now - began > timedelta(hours=6):        # far past any time limit: its process is gone
            r.status, r.finished_at = "failed", now
            r.error = "no answer for 6 hours - closed; the days read before are saved"
    db.commit()
    if db.query(ErpLearningRun).filter(ErpLearningRun.kind.in_((KIND, reg.KIND, "quotation", "dsr")),
                                       ErpLearningRun.status == "running").first() is not None:
        return "busy"
    req = db.query(ErpLearningRun).filter(ErpLearningRun.kind == reg.KIND, ErpLearningRun.status == "requested") \
        .order_by(ErpLearningRun.created_at).first()
    if req is None:
        due = reg.due_scheduled(db, now)
        if not due:
            return "idle"
        d = due[0]
        # days read before: never again - except the morning's re-read window (OOC: BE numbers come later)
        skip = (d.get("skip") or []) if d.get("reread") else reg.days_to_skip(db, d["tenant_id"], d["from"], d["to"])
        req = ErpLearningRun(kind=reg.KIND, tenant_id=d["tenant_id"], status="requested", counts={},
                             report={"trigger": "schedule", "slot": d["slot"], "from": d["from"].isoformat(),
                                     "to": d["to"].isoformat(), "skip": skip,
                                     **({"kinds": ["pending"]} if d.get("reread") else {})})
        db.add(req)
        if len(skip) == (d["to"] - d["from"]).days + 1:
            req.status, req.started_at, req.finished_at = "done", now, now
            req.error = "every day was already read - nothing to do"
            db.commit()
            return "register"
    req.status, req.started_at = "running", now
    db.commit()
    execute(req.id)
    return "register"


QUOTATION_TIMEOUT_SECONDS = 2 * 60 * 60


def _execute_quotation(run_id: str) -> None:
    """One OOC quotation read run (app/core/ooc_quotation_read.py) in its own process, with a time limit."""
    import os

    from app.db.session import SessionLocal
    from app.models.erp_learning import ErpLearningRun

    cmd = [sys.executable, "-m", "app.cli", "ooc-quotation-run", "--run-id", run_id]
    status, error, result = "failed", "", None
    try:
        p = subprocess.run(cmd, cwd=str(BACKEND_DIR), capture_output=True, text=True,
                           timeout=QUOTATION_TIMEOUT_SECONDS, env={**os.environ})
        result = _last_json(p.stdout.strip())
        if p.returncode != 0 or result is None:
            error = (p.stderr + "\n" + p.stdout).strip()[-600:] or f"exit code {p.returncode}"
        else:
            status = "done"
    except subprocess.TimeoutExpired:
        error = f"stopped after {QUOTATION_TIMEOUT_SECONDS // 60} minutes - the jobs read before are saved"
    except Exception as exc:  # noqa: BLE001
        error = f"{type(exc).__name__}: {str(exc)[:300]}"
    db = SessionLocal()
    try:
        run = db.get(ErpLearningRun, run_id)
        if run is not None:
            run.status, run.error, run.finished_at = status, error, _now()
            run.counts = {k: v for k, v in (result or {}).items() if isinstance(v, int)}
            db.commit()
    finally:
        db.close()
    logger.info("OOC quotation read %s: %s %s", run_id, status, error[:120])


def quotation_tick(db, *, now: datetime | None = None, execute=_execute_quotation) -> str:
    """The OOC quotation read's turn - after the register's (the same spare login and run lock: never two at
    once): a requested run first ("Read quotation now"), else one that is due (ooc_quotation_read.due)."""
    from app.core import erp_register_pull as reg
    from app.core import ooc_quotation_read as oq
    from app.models.erp_learning import ErpLearningRun

    now = now or _now()
    for r in db.query(ErpLearningRun).filter(ErpLearningRun.kind == oq.KIND, ErpLearningRun.status == "running").all():
        began = _aware(r.started_at or r.created_at)
        if began and now - began > timedelta(seconds=QUOTATION_TIMEOUT_SECONDS + 30 * 60):
            r.status, r.finished_at, r.error = "failed", now, "no answer - closed; the jobs read before are saved"
    db.commit()
    if db.query(ErpLearningRun).filter(ErpLearningRun.kind.in_((KIND, reg.KIND, oq.KIND, "dsr")),
                                       ErpLearningRun.status.in_(("running",))).first() is not None:
        return "busy"
    if db.query(ErpLearningRun).filter(ErpLearningRun.kind == reg.KIND, ErpLearningRun.status == "requested").first():
        return "busy"                                        # a register read asked for goes first
    req = db.query(ErpLearningRun).filter(ErpLearningRun.kind == oq.KIND, ErpLearningRun.status == "requested") \
        .order_by(ErpLearningRun.created_at).first()
    if req is None:
        due = oq.due(db, now)
        if not due:
            return "idle"
        req = ErpLearningRun(kind=oq.KIND, tenant_id=due[0]["tenant_id"], status="requested", counts={},
                             report={"trigger": due[0]["why"]})
        db.add(req)
    req.status, req.started_at = "running", now
    db.commit()
    execute(req.id)
    return "quotation"


DSR_TIMEOUT_SECONDS = 2 * 60 * 60


def _execute_dsr(run_id: str) -> None:
    """One DSR night read (app/core/dsr.py run) in its own process, with a time limit."""
    import os

    from app.db.session import SessionLocal
    from app.models.erp_learning import ErpLearningRun

    cmd = [sys.executable, "-m", "app.cli", "dsr-run", "--run-id", run_id]
    status, error, result = "failed", "", None
    try:
        p = subprocess.run(cmd, cwd=str(BACKEND_DIR), capture_output=True, text=True,
                           timeout=DSR_TIMEOUT_SECONDS, env={**os.environ})
        result = _last_json(p.stdout.strip())
        if p.returncode != 0 or result is None:
            error = (p.stderr + "\n" + p.stdout).strip()[-600:] or f"exit code {p.returncode}"
        elif result.get("error"):
            error = str(result["error"])[:600]
        else:
            status = "done"
    except subprocess.TimeoutExpired:
        error = f"stopped after {DSR_TIMEOUT_SECONDS // 60} minutes - the jobs read before are saved"
    except Exception as exc:  # noqa: BLE001
        error = f"{type(exc).__name__}: {str(exc)[:300]}"
    db = SessionLocal()
    try:
        run = db.get(ErpLearningRun, run_id)
        if run is not None:
            run.status, run.error, run.finished_at = status, error, _now()
            run.counts = {k: v for k, v in (result or {}).items() if isinstance(v, int)}
            db.commit()
    finally:
        db.close()
    logger.info("DSR read %s: %s %s", run_id, status, error[:120])


def dsr_tick(db, *, now: datetime | None = None, execute=_execute_dsr) -> str:
    """The quotation robot's night turn over the open DSR jobs - after the register's and the quotation read's (the same
    logins: never two at once): a requested run first ("Read now"), else one that is due (dsr.due)."""
    from app.core import dsr
    from app.core import erp_register_pull as reg
    from app.models.erp_learning import ErpLearningRun

    now = now or _now()
    for r in db.query(ErpLearningRun).filter(ErpLearningRun.kind == dsr.KIND, ErpLearningRun.status == "running").all():
        began = _aware(r.started_at or r.created_at)
        if began and now - began > timedelta(seconds=DSR_TIMEOUT_SECONDS + 30 * 60):
            r.status, r.finished_at, r.error = "failed", now, "no answer - closed; the jobs read before are saved"
    db.commit()
    if db.query(ErpLearningRun).filter(ErpLearningRun.kind.in_((KIND, reg.KIND, "quotation", dsr.KIND)),
                                       ErpLearningRun.status == "running").first() is not None:
        return "busy"
    if db.query(ErpLearningRun).filter(ErpLearningRun.kind.in_((reg.KIND, "quotation")),
                                       ErpLearningRun.status == "requested").first():
        return "busy"                                        # a register / quotation read asked for goes first
    if dsr.in_maintenance(now):
        return "idle"                                        # Live IMPEX is down: a Read now waits until it is back
    req = db.query(ErpLearningRun).filter(ErpLearningRun.kind == dsr.KIND, ErpLearningRun.status == "requested") \
        .order_by(ErpLearningRun.created_at).first()
    if req is None:
        due = dsr.due(db, now)
        if not due:
            return "idle"
        req = ErpLearningRun(kind=dsr.KIND, tenant_id=due[0]["tenant_id"], status="requested", counts={},
                             report={"trigger": "schedule", "slot": due[0]["slot"]})
        db.add(req)
    req.status, req.started_at = "running", now
    db.commit()
    execute(req.id)
    return "dsr"


def tick(db, *, now: datetime | None = None, execute=_execute) -> str:
    """One look: start a requested run, or a night run when one is due. Returns what it did."""
    from app.core.erp_learning import due_customers, in_erp_visiting_hours, learning_enabled, schedule
    from app.models.erp_learning import ErpLearningRun

    now = now or _now()
    q = db.query(ErpLearningRun).filter(ErpLearningRun.kind == KIND)
    if q.filter(ErpLearningRun.status == "running").first() is not None:
        return "busy"
    req = q.filter(ErpLearningRun.status == "requested").order_by(ErpLearningRun.created_at).first()
    if req is not None:
        req.status, req.started_at = "running", now
        db.commit()
        rep = req.report or {}
        manual = rep.get("trigger", "manual") != "night"      # a night run here was resumed after a restart
        limit = int(rep["limit"]) if rep.get("limit") else (1 if manual else None)
        execute(req.id, manual=manual, limit=limit, stream=str(rep.get("stream") or ""))
        return "manual" if manual else "resumed"
    if not learning_enabled(db) or not in_erp_visiting_hours(now, db):
        return "idle"
    tonight = due_customers(db, now)           # L4: daily customers, and the weekly ones on their night
    if not tonight:
        return "idle"
    last = next((r for r in q.order_by(ErpLearningRun.created_at.desc()).limit(50).all()
                 if (r.report or {}).get("trigger") == "night"), None)
    every = timedelta(minutes=schedule(db)["every_minutes"])
    if last is not None and _aware(last.started_at or last.created_at) > now - every:
        return "idle"
    run = ErpLearningRun(kind=KIND, status="running", started_at=now, counts={}, report={"trigger": "night", "engine": _engine(), "customers": tonight})
    db.add(run)
    db.commit()
    execute(run.id, manual=False, limit=None)
    return "night"


def _go_on(r) -> bool:
    """Ask again for a read a restart cut off, so that it goes on with what it had not read yet. False: it stays closed -
    a person had pressed Stop, it was cut off MAX_RESUMES times already, or it began over RESUME_WITHIN ago."""
    rep = dict(r.report or {})
    began = _aware(r.started_at or r.created_at)
    first = datetime.fromisoformat(rep["first_started"]) if rep.get("first_started") else began
    if rep.get("stop_requested") or int(rep.get("resumed") or 0) >= MAX_RESUMES or first is None \
            or _now() - first > RESUME_WITHIN:
        return False
    rep["resumed"], rep["first_started"] = int(rep.get("resumed") or 0) + 1, first.isoformat()
    if r.kind == "register":                     # the days it finished (every report it was to read) are not read again
        from app.core.erp_register_pull import REPORTS

        done = rep.get("days_done") or {}
        days = set.intersection(*(set(done.get(k) or []) for k in (rep.get("kinds") or REPORTS)))
        rep["skip"] = sorted(set(rep.get("skip") or []) | days)
    r.report, r.status, r.error = rep, "requested", ""
    return True


def _fail_interrupted(db) -> None:
    """A restart killed the run that was going. Queue engine: the run goes on - its jobs are still
    on the learning queue (put back first), it is requested again and resumes where it stopped (at
    most MAX_RESUMES times). Otherwise: say so, so a new one can start. A pull left "running" by the
    killed process is closed too (it showed as running for ever)."""
    from app.models.erp_learning import ErpLearningRun

    resumed = False
    for r in db.query(ErpLearningRun).filter(ErpLearningRun.kind == KIND, ErpLearningRun.status == "running").all():
        rep = dict(r.report or {})
        if rep.get("engine") == "queue" and int(rep.get("resumed") or 0) < MAX_RESUMES:
            rep["resumed"] = int(rep.get("resumed") or 0) + 1
            rep["progress"] = {**(rep.get("progress") or {}), "step": "resuming"}
            r.report, r.status = rep, "requested"
            resumed = True
            continue
        r.status, r.error, r.finished_at = "failed", "interrupted by a restart of the server", _now()
    for r in db.query(ErpLearningRun).filter(ErpLearningRun.kind == "pull", ErpLearningRun.status == "running").all():
        r.status, r.error, r.finished_at = "failed", "interrupted by a restart of the server", _now()
    # The ERP register, OOC quotation and DSR reads (31 Dec 2026): asked for again, so the next tick reads what is left -
    # a deploy at 01:31 had ended the night's DSR read until a person pressed Read now. (Left "running" they blocked
    # every later run, 6 and 16 Dec 2026.)
    for r in db.query(ErpLearningRun).filter(ErpLearningRun.kind.in_(("register", "quotation", "dsr")),
                                             ErpLearningRun.status == "running").all():
        if _go_on(r):
            logger.info("%s read %s: cut off by a restart - it goes on by itself", r.kind, r.id)
            continue
        r.status, r.finished_at = "failed", _now()
        r.error = "stopped by a restart of the server - what was read before it is saved"
    db.commit()
    try:
        from app.core import erp_learning_queue as lq

        if resumed or lq.enabled():
            lq.requeue_orphans()
    except Exception:  # noqa: BLE001 - the run then re-plans what it misses
        logger.warning("learning queue: could not put interrupted jobs back", exc_info=True)


def _logins_coming_back(db, waited: float) -> bool:
    """Just after a start of the server the branch logins need a moment to come back (31 Dec 2026: a read begun 5
    seconds after a deploy failed, they were live 20 seconds later). True = wait: one is not live yet, and the
    server started less than LOGINS_WAIT_SECONDS ago (`waited` seconds)."""
    if waited >= LOGINS_WAIT_SECONDS:
        return False
    from app.core.branch_reads import BRANCH, reads_with
    from app.core.branch_sessions import live_state
    from app.models.erp_branch_session import ErpBranchSession as B

    if reads_with(db) != BRANCH:
        return False
    return any(live_state(i)[0] is None for (i,) in db.query(B.id).filter(B.enabled.is_(True)).all())


def start() -> None:
    """Start the loop (once per process): the ERP job register's runs. Called only where runs('learning') and
    the singleton hold."""
    global _started
    if _started or "pytest" in sys.modules:     # the test app must never start a real ERP visit
        return
    _started = True

    def _loop() -> None:
        from app.db.session import SessionLocal

        db = SessionLocal()
        try:
            _fail_interrupted(db)
        except Exception:  # noqa: BLE001
            db.rollback()
            logger.exception("ERP learning scheduler: could not tidy interrupted runs")
        finally:
            db.close()
        began, ready = time.monotonic(), False
        while True:
            db = SessionLocal()
            try:
                if not ready and _logins_coming_back(db, time.monotonic() - began):
                    time.sleep(10)
                    continue                                  # `finally` closes the session
                ready = True
                # The ERP job register only. Learning from the ERP (tick) was removed on 13 Dec 2026 - skills
                # are learnt from the checklist comparisons - so no learning run starts here any more, night or
                # requested. tick() stays for its tests and the old runs' history.
                if register_tick(db) in ("idle", "busy"):
                    if quotation_tick(db) in ("idle", "busy"):   # OOC quotation read: only when no register read starts
                        dsr_tick(db)                   # DSR night read: only when neither starts
            except Exception:  # noqa: BLE001 - the loop must keep going
                db.rollback()
                logger.exception("ERP learning scheduler tick failed")
            finally:
                db.close()
            time.sleep(TICK_SECONDS)

    threading.Thread(target=_loop, name="erp-learning-scheduler", daemon=True).start()
    logger.info("ERP learning scheduler started (checks every %ss)", TICK_SECONDS)
