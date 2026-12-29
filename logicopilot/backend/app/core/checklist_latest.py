"""Skills from Checklists, step 2 (2026-12-12): the robot downloads the LATEST checklist of each job a person
selected in a comparison, and keeps it on the job beside the checklist saved at entry.

  queue()        the comparison's jobs (or one, for Retry) wait in their own queue - the checklist_batch_jobs
                 rows themselves (latest_status = waiting), so a restart loses nothing and a job is never
                 waiting twice.
  start()        one worker thread, in the ERP process (app/main.py, beside the job actions): it takes the
                 oldest waiting job whose branch is IDLE and runs the company's latest checklist script on it.

Rules:
  - ERP entry always comes first. The script runs on the branch's EXISTING login (app/core/branch_sessions.py)
    and takes a tab only through branch_sessions.try_idle_slot: no ERP entry waiting, no priority run waiting,
    and another tab left free for entry. Otherwise the job keeps waiting and the worker looks again later.
  - Its own script (Tenant.checklist_latest_script_id, set by the SaaS Admin): recorded WITHOUT login steps -
    it starts on the branch login's home screen - and it is not a job-screen action, so no existing script or
    button changes.
  - The at-entry checklist is never touched: the download goes to its own folder,
    latest_checklist/<time>/<file>.pdf under the job's ERP files, and is listed on the job as "Checklist (latest)".
  - A PDF that does not carry the job's ERP job number is refused (a wrong file is never kept).
  - One automatic retry; then the row is failed with the reason and can be retried by hand.
  - A run cut off by a restart (running for more than STALE_MINUTES) goes back to waiting.
"""
from __future__ import annotations

import logging
import shutil
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

LATEST_DIR = "latest_checklist"
LATEST_KEY = "Latest checklist"          # erp_captured key prefix; the at-entry finder skips these
MAX_TRIES = 2                            # the first run + one automatic retry
STALE_MINUTES = 10
POLL_SECONDS = 15
_started = False
_start_lock = threading.Lock()


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ------------------------------------------------------------------------------------------------- queue

def queue(db: Session, rows: list) -> int:
    """Put these comparison rows in the queue (skips rows already waiting or running). Returns how many."""
    n = 0
    for r in rows:
        if r.latest_status in ("waiting", "running"):
            continue
        r.latest_status, r.latest_reason, r.latest_tries = "waiting", None, 0
        r.latest_queued_at, r.latest_started_at = _now(), None
        n += 1
    db.commit()
    return n


def waiting_count(db: Session, tenant_id: str) -> int:
    from app.models.checklist_compare import ChecklistBatch, ChecklistBatchJob

    return (db.query(ChecklistBatchJob).join(ChecklistBatch, ChecklistBatch.id == ChecklistBatchJob.batch_id)
            .filter(ChecklistBatch.tenant_id == tenant_id, ChecklistBatchJob.latest_status.in_(["waiting", "running"]))
            .count())


def latest_path(job_id: str, rel: str) -> Path:
    from app.core.config import get_settings

    return Path(get_settings().uploads_dir) / "jobs" / "_erp_captured" / job_id / rel


# ------------------------------------------------------------------------------------------------- worker

def start() -> None:
    """The worker - ERP-role process only (the branch logins and their tab locks live on that server)."""
    global _started
    with _start_lock:
        if _started:
            return
        _started = True
    threading.Thread(target=_loop, name="checklist-latest", daemon=True).start()


def _loop() -> None:
    while True:
        ran = False
        try:
            ran = tick()
        except Exception:  # noqa: BLE001
            logger.exception("checklist download worker: tick failed")
        if not ran:
            time.sleep(POLL_SECONDS)


def recover_stale(db: Session) -> int:
    """Runs a restart cut off go back to waiting (their try is not counted again)."""
    from app.models.checklist_compare import ChecklistBatchJob

    cutoff = _now() - timedelta(minutes=STALE_MINUTES)
    rows = db.query(ChecklistBatchJob).filter(ChecklistBatchJob.latest_status == "running").all()
    n = 0
    for r in rows:
        started = r.latest_started_at
        if started is not None and started.tzinfo is None:
            started = started.replace(tzinfo=timezone.utc)
        if started is None or started < cutoff:
            r.latest_status = "waiting"
            r.latest_tries = max(0, (r.latest_tries or 0) - 1)
            n += 1
    if n:
        db.commit()
    return n


def _fail(db: Session, r, reason: str, *, final: bool = True) -> None:
    r.latest_status = "failed" if final else "waiting"
    r.latest_reason = reason[:1000]
    db.commit()


def _script_for(db: Session, tenant_id: str):
    from app.models.erp_script import ErpScript
    from app.models.tenant import Tenant

    t = db.get(Tenant, tenant_id)
    sid = t.checklist_latest_script_id if t else None
    s = db.get(ErpScript, sid) if sid else None
    if s is None or s.tenant_id != tenant_id:
        return None, "The latest checklist script is not set up for this company yet - ask the Cargora team."
    if s.status != "ready":
        return None, f"The latest checklist script ({s.name}) is not ready - ask the Cargora team."
    return s, ""


def _values(db: Session, job) -> tuple[dict, list]:
    """The job's own values plus what the entry picked out of the ERP (ERP_Job_No ...) - as job actions do."""
    from app.api.v1.jobs import entry_values_and_rows

    values, rows = entry_values_and_rows(db, job)
    values = dict(values or {})
    for k, item in (job.erp_captured or {}).items():
        if k.startswith("_action:") or k.startswith(LATEST_KEY):
            continue
        v = item.get("value") if isinstance(item, dict) else item
        if v not in (None, "") and not values.get(k):
            values[k] = str(v)
    return values, rows


def tick() -> bool:
    """One pass: recover cut-off runs, then run ONE waiting job whose branch is idle. True = one ran."""
    from app.core import branch_sessions
    from app.db.session import SessionLocal
    from app.models.checklist_compare import ChecklistBatch, ChecklistBatchJob
    from app.models.job import Job

    db = SessionLocal()
    try:
        recover_stale(db)
        rows = (db.query(ChecklistBatchJob, ChecklistBatch.tenant_id)
                .join(ChecklistBatch, ChecklistBatch.id == ChecklistBatchJob.batch_id)
                .filter(ChecklistBatchJob.latest_status == "waiting")
                .order_by(ChecklistBatchJob.latest_queued_at).limit(200).all())
        busy_branches: set[str] = set()
        for r, tenant_id in rows:
            job = db.get(Job, r.job_id)
            if job is None:
                _fail(db, r, "The job no longer exists.")
                continue
            script, why = _script_for(db, tenant_id)
            if script is None:
                _fail(db, r, why)
                continue
            values, line_rows = _values(db, job)
            bs = branch_sessions.branch_for_job(db, script, values)
            if bs is None:
                _fail(db, r, f"The latest checklist script ({script.name}) has no branch field, so it cannot run on "
                             "the branch logins - ask the Cargora team.")
                continue
            if bs.get("missing"):
                _fail(db, r, bs["missing"])
                continue
            if bs["id"] in busy_branches:
                continue
            slot = branch_sessions.try_idle_slot(bs["id"], bs.get("max_tabs") or 1, whole=bool(bs.get("shared")))
            if slot is None:
                busy_branches.add(bs["id"])        # busy with ERP entry - look again next pass
                continue
            try:
                claimed = (db.query(ChecklistBatchJob)
                           .filter(ChecklistBatchJob.id == r.id, ChecklistBatchJob.latest_status == "waiting")
                           .update({"latest_status": "running", "latest_started_at": _now(),
                                    "latest_tries": (r.latest_tries or 0) + 1}, synchronize_session=False))
                db.commit()
                if not claimed:
                    continue
                db.refresh(r)
                run_one(db, r, job, script, bs, values, line_rows)
            except Exception:  # noqa: BLE001 - e.g. the comparison was deleted while its job ran
                logger.exception("checklist download: row %s could not be finished", r.id)
                db.rollback()
            finally:
                branch_sessions.drop_slot(slot)
            return True
        return False
    finally:
        db.close()


def run_one(db: Session, r, job, script, bs: dict, values: dict, line_rows: list) -> None:
    """Run the script on the branch login (the caller holds the tab), check the PDF and keep it."""
    from app.core import branch_sessions
    from app.core.browser import play_steps
    from app.core.checklist_compare import match_job_no, pdf_text

    tmp = latest_path(job.id, f"_tmp_{uuid.uuid4().hex[:10]}")
    tmp.mkdir(parents=True, exist_ok=True)
    try:
        try:
            result = branch_sessions.run_when_live(bs, lambda sess: play_steps(
                script.url, None, list(script.steps or []), values, headless=True, rows=line_rows,
                downloads_dir=tmp, checkpoint_index=script.checkpoint_index, branch_session=sess,
                ai_scope="marked", keep_end_screenshot=False)) or {}
        except Exception as exc:  # noqa: BLE001
            logger.exception("checklist download: job %s failed", job.id)
            result = {"status": "failed", "reason": f"Could not run: {exc}"}
        pdfs = sorted(tmp.rglob("*.pdf"), key=lambda p: p.stat().st_mtime)
        if result.get("status") != "ok" or not pdfs:
            reason = (str(result.get("reason") or result.get("error") or "The ERP run failed.")
                      if result.get("status") != "ok" else "The run finished but brought back no checklist PDF.")
            _fail(db, r, reason, final=(r.latest_tries or 0) >= MAX_TRIES)
            return
        pdf = pdfs[-1]
        try:
            text = pdf_text(pdf)
        except Exception:  # noqa: BLE001
            text = ""
        if match_job_no(text, pdf.name, {"job": r.erp_job_no}) != "job":
            _fail(db, r, f"The downloaded checklist does not carry this job's number ({r.erp_job_no}) - not kept.",
                  final=(r.latest_tries or 0) >= MAX_TRIES)
            return
        stamp = _now().strftime("%Y%m%d_%H%M%S")
        rel = f"{LATEST_DIR}/{stamp}/{pdf.name}"
        dest = latest_path(job.id, rel)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(pdf), str(dest))
        db.refresh(job)
        cap = dict(job.erp_captured or {})
        cap[f"{LATEST_KEY} {stamp}"] = {
            "label": "Checklist (latest)", "value": "", "kind": "document", "file": rel, "usage": "both",
            "description": f"Latest Live IMPEX checklist, downloaded for a checklist comparison ({stamp[:8]})",
            "at": _now().isoformat()}
        job.erp_captured = cap
        r.latest_status, r.latest_reason, r.latest_file, r.latest_at = "done", None, rel, _now()
        db.commit()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
