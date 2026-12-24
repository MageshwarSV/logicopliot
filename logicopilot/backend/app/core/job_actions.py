"""Job actions: an ERP script run on a FINISHED job from a button on its screen.

An ERP script with an action label (ErpScript.action_label, e.g. "Get checklist") and the
templates it is offered on (action_template_ids) is not an entry script. It runs on a job that
is already in the ERP, with the job's own field values plus everything the entry picked out of
the ERP (ERP_Job_No ...) as values - so it can open that job in the ERP by its number and fetch
something from it, like the import checklist PDF. Files it downloads are kept with the job's
other ERP files and show on the job screen. It never changes the job's own fields.

The run is in the background; its state is kept on the job under "_action:<script id>"
(usage "internal", so the job screen's "Picked from the ERP" list does not show it).
"""
from __future__ import annotations

import logging
import threading
from datetime import datetime, timezone
from pathlib import Path

logger = logging.getLogger(__name__)

QUEUE_KEY = "jobaction:queue"
WORKERS = 2
# A "running" state older than this is a run a restart cut off - the button may be pressed again.
STALE_SECONDS = 15 * 60
_RUNNING: set[tuple[str, str]] = set()
_LOCK = threading.Lock()
_pool = None


def state_key(script_id: str) -> str:
    return f"_action:{script_id}"


def actions_for(db, job) -> list:
    """The ready action scripts offered on this job's template."""
    from app.models.erp_script import ErpScript

    return [s for s in db.query(ErpScript).filter(ErpScript.tenant_id == job.tenant_id,
                                                  ErpScript.status == "ready").all()
            if (s.action_label or "").strip() and job.group_id in (s.action_template_ids or [])]


def sends_excel(script) -> bool:
    """An action with an upload step sends the job's ERP Excel again - into the ERP job the
    entry already made (a resubmit), not a new one. Its button stays, to be pressed again after
    the next correction, and its files show beside it."""
    return any((s or {}).get("action") == "upload" for s in (script.steps or []))


def _set_state(db, job, script_id: str, state: str, note: str = "") -> None:
    cap = dict(job.erp_captured or {})
    cap[state_key(script_id)] = {
        "label": state_key(script_id), "value": state, "kind": "value", "description": note[:500],
        "file": None, "usage": "internal", "at": datetime.now(timezone.utc).isoformat(),
    }
    job.erp_captured = cap
    db.commit()


def is_running(job, script_id: str) -> bool:
    """The action is queued or running on this job (and not a leftover from a restart)."""
    st = (job.erp_captured or {}).get(state_key(script_id))
    if not isinstance(st, dict) or st.get("value") != "running":
        return False
    try:
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(st.get("at"))).total_seconds()
    except Exception:  # noqa: BLE001
        return False
    return age < STALE_SECONDS


def _redis():
    try:
        from app.core.erp_redis_queue import _redis as shared

        return shared()
    except Exception:  # noqa: BLE001
        return None


def enqueue(job_id: str, script_id: str) -> None:
    """Queued for the ERP server's workers (the branch logins live there); without Redis (a
    one-server setup) it runs in this process."""
    client = _redis()
    if client is not None:
        try:
            client.lpush(QUEUE_KEY, f"{job_id}|{script_id}")
            return
        except Exception:  # noqa: BLE001
            logger.warning("job action queue: Redis push failed - running in-process", exc_info=True)
    global _pool
    if _pool is None:
        from concurrent.futures import ThreadPoolExecutor

        _pool = ThreadPoolExecutor(max_workers=WORKERS, thread_name_prefix="jobaction")
    _pool.submit(_run_once, job_id, script_id)


def start() -> None:
    """The workers - ERP-role process only (app/main.py, beside the Ex-Bond queue)."""
    if _redis() is None:
        return
    for k in range(WORKERS):
        threading.Thread(target=_worker, args=(f"jobaction-{k + 1}",), daemon=True).start()


def _worker(name: str) -> None:
    import time

    client = _redis()
    while True:
        try:
            got = client.brpop(QUEUE_KEY, timeout=5)
        except Exception:  # noqa: BLE001
            logger.warning("job action worker %s: queue read failed", name, exc_info=True)
            time.sleep(5)
            client = _redis()
            continue
        if not got:
            continue
        raw = got[1].decode() if isinstance(got[1], bytes) else str(got[1])
        job_id, _, script_id = raw.partition("|")
        _run_once(job_id, script_id)


def _run_once(job_id: str, script_id: str) -> None:
    key = (job_id, script_id)
    with _LOCK:
        if key in _RUNNING:
            return
        _RUNNING.add(key)
    try:
        _run(job_id, script_id)
    finally:
        with _LOCK:
            _RUNNING.discard(key)


def _run(job_id: str, script_id: str) -> None:
    from app.api.v1.jobs import entry_values_and_rows
    from app.core import branch_sessions
    from app.core.browser import play_steps
    from app.core.config import get_settings
    from app.core.erp_session import script_slot
    from app.db.session import SessionLocal
    from app.models.erp_script import ErpScript
    from app.models.job import Job

    db = SessionLocal()
    try:
        job, script = db.get(Job, job_id), db.get(ErpScript, script_id)
        if job is None or script is None:
            return
        values, rows = entry_values_and_rows(db, job)
        values = dict(values or {})
        # What the entry read out of the ERP is what an action needs most (ERP_Job_No).
        for k, item in (job.erp_captured or {}).items():
            if k.startswith("_action:"):
                continue
            v = item.get("value") if isinstance(item, dict) else item
            if v not in (None, "") and not values.get(k):
                values[k] = str(v)
        dl_dir = Path(get_settings().uploads_dir) / "jobs" / "_erp_captured" / job.id
        dl_dir.mkdir(parents=True, exist_ok=True)
        steps = list(script.steps or [])
        # A resubmit's upload step gets the same files the entry's does: the job's documents and
        # its ERP Excel, built from the job as it stands now (or the operator's edited copy).
        uploads = None
        if sends_excel(script):
            from app.api.v1.jobs import ExcelBuildFailed, entry_uploads

            out_dir = dl_dir / "resubmit"
            out_dir.mkdir(parents=True, exist_ok=True)
            try:
                uploads = entry_uploads(db, job, values, rows, out_dir)
            except ExcelBuildFailed as exc:
                _set_state(db, job, script_id, "failed", f"The ERP Excel could not be built: {exc}")
                return
            if "excel_import" not in uploads:
                _set_state(db, job, script_id, "failed",
                           "This job's template does not send an ERP Excel - nothing to resubmit.")
                return
            logger.info("job action %s on job %s: resubmitting %s into ERP job %s", script.action_label,
                        job.reference, Path(uploads["excel_import"]).name, values.get("ERP_Job_No"))
        branch = branch_sessions.branch_for_job(db, script, values)
        if branch is not None and branch.get("missing"):
            _set_state(db, job, script_id, "failed", branch["missing"])
            return
        if branch is not None:
            result = branch_sessions.play_on_branch(branch, lambda sess: play_steps(
                script.url, None, steps, values, headless=True, rows=rows, downloads_dir=dl_dir,
                uploads=uploads, checkpoint_index=script.checkpoint_index, branch_session=sess, ai_scope="marked",
                keep_end_screenshot=False))
        else:
            login = ({"username": script.login_username, "password": script.login_password}
                     if script.has_login else None)
            with script_slot(script.id, shared_login=False):
                result = play_steps(script.url, login, steps, values, headless=True, rows=rows,
                                    downloads_dir=dl_dir, uploads=uploads, ai_scope="marked",
                                    keep_end_screenshot=False)
        result = result or {}
        job = db.get(Job, job_id)
        db.refresh(job)
        cap = dict(job.erp_captured or {})
        kept = []
        for k, item in (result.get("captured") or {}).items():
            # Only what this action produced is added - never the entry's own job number or
            # its end screenshot.
            if k in ("ERP_Job_No", "erp_success_screenshot") or not isinstance(item, dict):
                continue
            if item.get("file") or item.get("value"):
                cap[k] = item
                kept.append(item.get("file") or k)
        job.erp_captured = cap
        db.commit()
        if result.get("status") == "ok" and uploads is not None:
            _set_state(db, job, script_id, "done",
                       f"Resubmitted into ERP job {values.get('ERP_Job_No', '')}"
                       + (". Saved: " + ", ".join(kept) if kept else ""))
        elif result.get("status") == "ok" and kept:
            _set_state(db, job, script_id, "done", "Saved: " + ", ".join(kept))
        elif result.get("status") == "ok":
            _set_state(db, job, script_id, "failed", "The run finished but brought back no file.")
        else:
            _set_state(db, job, script_id, "failed",
                       str(result.get("reason") or result.get("error") or "The ERP run failed."))
    except Exception as exc:  # noqa: BLE001
        logger.exception("job action %s on job %s failed", script_id, job_id)
        try:
            db.rollback()
            job = db.get(Job, job_id)
            if job is not None:
                _set_state(db, job, script_id, "failed", f"Could not run: {exc}")
        except Exception:  # noqa: BLE001
            pass
    finally:
        db.close()
