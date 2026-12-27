"""Cargora Brain's nightly download (Senthil, 26 Dec 2026): the final Excel ("Download Job Data") of every job
Cargora entered that has its BE / SB number and is not downloaded yet, then compared (cargora_brain.refresh).

Switched on per customer on the Cargora Brain - Team page, with its own hours (brain_settings.nightly). Runs on the ERP
server only. Read only, on the branch logins that are already on (branch_reads.py): no login, no logout, and an ERP entry
always goes first. Quotation, job list and DSR reads go first too. No FINAL snapshot is saved: party and quotation learning
read those. What is left at the end of the hours is taken the next night, newest jobs first."""
from __future__ import annotations

import json
import logging
import re
import subprocess
import sys
import threading
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from sqlalchemy import func
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

KIND = "brain"
STREAMS = ("Air Import", "Sea Import", "Air Export", "Sea Export")
MODULES = {"Import": "Customs - IMP", "Export": "Customs - EXP"}     # the ERP module each kind is listed in
HOURS = ("00:30", "01:30")                 # India time, unless the page says otherwise
LOOKBACK_DAYS = 45
VISIT_JOBS = 40                            # one browser visit; the files are compared after each
TRIES = 2                                  # a job that fails twice waits for the next night
STARTS_A_NIGHT = 3                         # a run cut off by a restart is started again
TICK_SECONDS = 60
IST = ZoneInfo("Asia/Kolkata")
_HM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
_started = False


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ------------------------------------------------------------------ setting

def nightly(row) -> dict:
    """{"on", "from", "to"} of a BrainSetting."""
    n = row.nightly or {}
    return {"on": bool(n.get("on")), "from": n.get("from") or HOURS[0], "to": n.get("to") or HOURS[1]}


def wrong_hours(start: str, end: str) -> str:
    if not _HM.match(start or "") or not _HM.match(end or ""):
        return "Write the times as HH:MM."
    return "" if start < end else "The end must be after the start, on the same day."


def window_end(n: dict, now: datetime) -> datetime | None:
    """The end of the hours when `now` is inside them, else None."""
    ist = now.astimezone(IST)
    if not n["on"] or not n["from"] <= ist.strftime("%H:%M") < n["to"]:
        return None
    return ist.replace(hour=int(n["to"][:2]), minute=int(n["to"][3:]), second=0, microsecond=0)


# ------------------------------------------------------------------ what is waiting

def waiting(db: Session, tenant_id: str, code: str = "", today: date | None = None) -> list[dict]:
    """Jobs entered by Cargora, with a BE / SB number, whose final Excel is not on the disk. Newest first."""
    from app.core.cargora_brain import final_files
    from app.core.erp_final_pull import final_folder
    from app.models.erp_job_register import ErpJobRegister as R
    from app.models.job import Job

    today = today or _now().astimezone(IST).date()
    sent = func.coalesce(Job.erp_first_submitted_at, Job.erp_submitted_at)
    q = (db.query(R.erp_job_no, R.job_date, R.branch, R.stream, sent).join(Job, Job.id == R.cargora_job_id)
         .filter(R.tenant_id == tenant_id, Job.tenant_id == tenant_id, R.stream.in_(STREAMS), R.be_sb_no != "",
                 R.job_date >= today - timedelta(days=LOOKBACK_DAYS), Job.gk2_status == "submitted",
                 Job.archived_at.is_(None), sent.isnot(None)))
    if code:
        q = q.filter(R.branch == code)
    have = final_files(final_folder().parent)
    out, seen = [], set()
    for no, made, branch, stream, _ in q.order_by(sent.desc(), R.erp_job_no):
        if no not in have and no not in seen:
            seen.add(no)
            out.append({"job_no": no, "age_days": max((today - made).days, 0), "branch": branch, "stream": stream})
    return out


# ------------------------------------------------------------------ one night

def _others_reading(db: Session) -> bool:
    from app.models.erp_learning import ErpLearningRun as Run

    return db.query(Run.id).filter(Run.kind.in_(("register", "quotation", "dsr")),
                                   Run.status.in_(("requested", "running"))).first() is not None


def run(tenant_id: str, end: datetime, *, new_session=None, sleep=time.sleep, clock=_now) -> dict:
    """Branch by branch until nothing is left or the hours end. Never raises for one branch's trouble."""
    from app.core import branch_reads as br
    from app.core import cargora_brain as brain
    from app.core import erp_final_pull as fp

    if new_session is None:
        from app.db.session import SessionLocal as new_session
    out = {"saved": 0, "failed": 0, "left": 0, "compared": 0, "notes": []}
    with new_session() as db:
        logins = br.by_code(db, tenant_id)

    for code, bs in logins.items():
        with new_session() as db:
            jobs = waiting(db, tenant_id, code)
        for stream in ("Sea Import", "Air Import", "Sea Export", "Air Export"):
            mode, kind = stream.split()                    # the job list's Mode filter, and its module
            todo = [j for j in jobs if j["stream"] == stream]
            tries: dict[str, int] = {}
            empty = 0
            while todo and empty < 3 and clock() < end:
                with new_session() as db:
                    busy = _others_reading(db)
                turn = br.Turn(bs, alone=True)
                if busy or not turn.take(lambda: clock() >= end):
                    sleep(10)
                    continue
                state = {"n": 0, "bad": 0, "saved": 0}

                def next_job():
                    if not todo or state["bad"] >= 2 or state["n"] >= VISIT_JOBS or clock() >= end:
                        return None
                    if state["n"]:
                        with new_session() as s:
                            if _others_reading(s):
                                return None
                        if not turn.again(lambda: clock() >= end):
                            return None
                    state["n"] += 1
                    return todo.pop(0)

                def job_done(item, got):
                    no = item["job_no"]
                    if not got.get("error") and (got.get("download") or {}).get("saved"):
                        state["saved"] += 1
                        state["bad"] = 0
                        return
                    state["bad"] += 1
                    tries[no] = tries.get(no, 0) + 1
                    if tries[no] < TRIES:
                        todo.append(item)
                    else:
                        out["failed"] += 1
                        out["notes"].append(f"{no}: {str(got.get('error') or 'no file')[:120]}")

                error = ""
                try:
                    with new_session() as db:
                        rep = fp.run_final_pull(db, next_job=next_job, on_job_done=job_done, mode=mode, module=MODULES[kind], discover=False,
                                                branch_session=br.live(bs), save_final=False)
                    error = rep.get("error") or ""
                except Exception as exc:  # noqa: BLE001 - the login is not live, the ERP does not answer: tried again
                    error = f"{type(exc).__name__}: {exc}"
                finally:
                    turn.release()
                if "SESSION_LOST" in error:
                    br.lost(bs)
                out["saved"] += state["saved"]
                if state["saved"]:
                    empty = 0
                    with new_session() as db:
                        out["compared"] += brain.refresh(db)["compared"]
                else:
                    empty += 1
                    if error:
                        out["notes"].append(f"{code} {stream}: {error[:160]}")
                    sleep(60)
    with new_session() as db:
        out["left"] = sum(1 for j in waiting(db, tenant_id) if j["branch"] in logins)
    out["notes"] = out["notes"][-10:]
    return out


# ------------------------------------------------------------------ when it runs

def _of_night(db: Session, tenant_id: str, slot: str) -> list:
    from app.models.erp_learning import ErpLearningRun as Run

    rows = db.query(Run).filter(Run.kind == KIND, Run.tenant_id == tenant_id).order_by(Run.created_at.desc()).limit(10)
    return [r for r in rows if (r.report or {}).get("slot") == slot]


def due(db: Session, now: datetime | None = None) -> list[dict]:
    from app.models.cargora_brain import BrainSetting

    now = now or _now()
    slot, out = now.astimezone(IST).date().isoformat(), []
    for row in db.query(BrainSetting).all():
        end = window_end(nightly(row), now)
        if end is None:
            continue
        had = _of_night(db, row.tenant_id, slot)
        if len(had) < STARTS_A_NIGHT and all(r.status == "failed" for r in had):
            out.append({"tenant_id": row.tenant_id, "slot": slot, "end": end})
    return out


def last_run(db: Session, tenant_id: str) -> dict | None:
    from app.models.erp_learning import ErpLearningRun as Run

    r = db.query(Run).filter(Run.kind == KIND, Run.tenant_id == tenant_id).order_by(Run.created_at.desc()).first()
    return r and {"status": r.status, "started_at": r.started_at and r.started_at.isoformat(), "error": r.error or "",
                  **{k: (r.counts or {}).get(k, 0) for k in ("saved", "failed", "left")}}


def _execute(run_id: str, seconds: float) -> None:
    """The night's work in its own process, so a stuck browser never holds the app."""
    from app.core.erp_learning_scheduler import BACKEND_DIR, _last_json
    from app.db.session import SessionLocal
    from app.models.erp_learning import ErpLearningRun

    status, error, result = "failed", "", None
    try:
        p = subprocess.run([sys.executable, "-m", "app.cli", "brain-pull", "--run-id", run_id], cwd=str(BACKEND_DIR),
                           capture_output=True, text=True, timeout=max(seconds, 0) + 15 * 60)
        result = _last_json((p.stdout or "").strip())
        if p.returncode or result is None:
            error = f"{p.stderr}\n{p.stdout}".strip()[-600:] or f"exit code {p.returncode}"
        else:
            status, error = "done", "; ".join(result.get("notes") or [])[:600]
    except subprocess.TimeoutExpired:
        error = "stopped: it did not end with its hours - the files downloaded before that are kept"
    except Exception as exc:  # noqa: BLE001
        error = f"{type(exc).__name__}: {str(exc)[:300]}"
    with SessionLocal() as db:
        row = db.get(ErpLearningRun, run_id)
        if row is not None:
            row.status, row.error, row.finished_at = status, error, _now()
            row.counts = {k: v for k, v in (result or {}).items() if isinstance(v, int)}
            db.commit()
    logger.info("cargora brain night download: %s %s %s", status, json.dumps(result or {})[:300], error[:120])


def tick(db: Session, now: datetime | None = None, execute=_execute) -> int:
    from app.models.erp_learning import ErpLearningRun

    now, n = now or _now(), 0
    for d in due(db, now):
        row = ErpLearningRun(kind=KIND, tenant_id=d["tenant_id"], status="running", started_at=now, counts={},
                             report={"trigger": "schedule", "slot": d["slot"], "end": d["end"].isoformat()})
        db.add(row)
        db.commit()
        execute(row.id, (d["end"] - now).total_seconds())
        n += 1
    return n


def close_interrupted(db: Session) -> None:
    """A restart of the server ended the run that was going: it starts again inside the same hours."""
    from app.models.erp_learning import ErpLearningRun

    for r in db.query(ErpLearningRun).filter(ErpLearningRun.kind == KIND, ErpLearningRun.status == "running").all():
        r.status, r.finished_at, r.error = "failed", _now(), "stopped by a restart of the server"
    db.commit()


def start() -> None:
    """The loop, once, on the ERP server."""
    global _started
    if _started or "pytest" in sys.modules:
        return
    _started = True

    def loop() -> None:
        from app.db.session import SessionLocal

        first = True
        while True:
            try:
                with SessionLocal() as db:
                    if first:
                        close_interrupted(db)
                        first = False
                    tick(db)
            except Exception:  # noqa: BLE001 - the next tick tries again
                logger.exception("cargora brain night download")
            time.sleep(TICK_SECONDS)

    threading.Thread(target=loop, daemon=True, name="cargora-brain-night").start()
