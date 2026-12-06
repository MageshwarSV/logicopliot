"""Self-healing level 1 (2026-12-06): the stuck-job watchdog.

Restart recovery (app/core/restart_resume.py) puts interrupted work back at STARTUP. Between
restarts a job can still be left stuck - a worker thread that died, a queue item that was lost -
and somebody had to notice. Every CHECK_SECONDS this looks for such jobs, only for the customers
the Production Support desk switched it on for (Alerts & SLA > Auto-recover stuck jobs):

  Reading documents (status "extracting"), in the process that runs extractions:
    - nothing is reading it (no live progress here) while nothing else is running or waiting
      -> put back on the extraction queue ONCE; the next time -> back to "draft" (re-runnable,
      as a crashed extraction already does) and the desk is alerted.
    - its reading seems frozen (no progress for 2 x the limit) -> the desk is alerted only; a
      second copy is never started, because the first may still be holding the job.

  ERP (GK2 / Final Approve queue, gk2_status preparing_erp / entering_erp), in the ERP process:
    - not running (no live screen) and not on the ERP queue -> queued again ONCE (as a restart
      does); the next time -> "failed" with the reason, so the normal failed-job alert fires.
    - a job that already has its ERP job number is never run again (it is in the ERP) - it is
      marked failed for a person instead.

  ERP entry started from the job screen (status "processing", no live screen): marked failed with
  the reason, exactly as the desk's own "unstick" does - a person starts it again.

"Stuck" = 3 x the SLA minutes of Production Support (reading / ERP). Every action is written to the
Production Support activity log (kind "auto_recover"); the code is never changed and no value is
touched. One process per side acts (Redis lock).
"""
from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timedelta, timezone

logger = logging.getLogger(__name__)

CHECK_SECONDS = 300
SLA_FACTOR = 3
ONCE_WINDOW = timedelta(hours=24)        # a job is put back at most once in this window
KIND = "auto_recover"
_started: set[str] = set()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(d: datetime | None) -> datetime | None:
    return d.replace(tzinfo=timezone.utc) if d is not None and d.tzinfo is None else d


def enabled_tenants(db) -> set[str]:
    from app.core.support_alerts import get_config

    return set(get_config(db).get("auto_recover_tenants") or [])


def limits(db) -> tuple[timedelta, timedelta]:
    """(reading, ERP) stuck limits: SLA_FACTOR x the desk's SLA minutes."""
    from app.core.support_alerts import get_config

    sla = get_config(db)["sla"]
    return (timedelta(minutes=SLA_FACTOR * int(sla.get("extraction", 4))),
            timedelta(minutes=SLA_FACTOR * int(sla.get("erp", 5))))


def _requeued_recently(db, job_id: str, now: datetime) -> bool:
    from app.models.support_activity import SupportActivity

    return db.query(SupportActivity.id).filter(
        SupportActivity.kind == KIND, SupportActivity.job_id == job_id,
        SupportActivity.outcome == "requeued", SupportActivity.created_at >= now - ONCE_WINDOW,
    ).first() is not None


def _alerted_recently(db, job_id: str, now: datetime) -> bool:
    from app.models.support_activity import SupportActivity

    return db.query(SupportActivity.id).filter(
        SupportActivity.kind == KIND, SupportActivity.job_id == job_id,
        SupportActivity.outcome == "hung", SupportActivity.created_at >= now - ONCE_WINDOW,
    ).first() is not None


def _log(db, job, outcome: str, text: str) -> None:
    from app.models.support_activity import SupportActivity

    db.add(SupportActivity(kind=KIND, tenant_id=job.tenant_id, job_id=job.id, outcome=outcome,
                           text=f"{job.reference or job.id}: {text}"[:2000]))


# ---------------------------------------------------------------- reading documents

def check_extractions(db, *, now: datetime | None = None, requeue=None, progress=None,
                      queue_waiting=None) -> list[str]:
    """One pass over stuck readings. requeue / progress / queue_waiting replace the real
    extraction queue, progress store and Redis queue depth in tests."""
    from app.models.job import Job

    now = now or _now()
    tenants = enabled_tenants(db)
    if not tenants:
        return []
    limit, _ = limits(db)
    if progress is None:
        from app.core import extraction_progress

        progress = extraction_progress.latest
    if queue_waiting is None:
        queue_waiting = _extract_queue_waiting
    if requeue is None:
        requeue = _requeue_extraction
    jobs = [j for j in db.query(Job).filter(Job.status == "extracting", Job.tenant_id.in_(tenants)).all()
            if not (isinstance(j.attachment_notes, dict) and j.attachment_notes.get("lane_extract"))]
    frames = {j.id: progress(j.id) for j in jobs}
    busy = any(f and (now.timestamp() - f["at"]) < limit.total_seconds() for f in frames.values()) or queue_waiting() > 0
    done: list[str] = []
    for j in jobs:
        started = _aware(j.extraction_started_at) or _aware(j.updated_at) or _aware(j.created_at)
        if started is None or now - started < limit:
            continue
        f = frames.get(j.id)
        if f:                                            # a reading is (or was) running here
            idle = now.timestamp() - f["at"]
            if idle >= 2 * limit.total_seconds() and not _alerted_recently(db, j.id, now):
                _log(db, j, "hung", f"reading has shown no progress for {int(idle // 60)} min "
                                    f"(at {f.get('phase')}) - check it; not started again automatically")
                done.append(f"hung {j.reference}")
            continue
        if busy:                                         # it may simply be waiting its turn
            continue
        if not _requeued_recently(db, j.id, now):
            requeue(j)
            _log(db, j, "requeued", "reading was stuck with nothing running - put back on the queue")
            done.append(f"requeued {j.reference}")
        else:
            j.status = "draft"
            _log(db, j, "gave_up", "reading stuck again after being put back once - set back to draft; "
                                   "press Run extraction")
            done.append(f"gave_up {j.reference}")
    db.commit()
    return done


def _extract_queue_waiting() -> int:
    try:
        from app.core import extract_queue

        d = extract_queue.depth()
        return int(d.get("waiting") or 0) + int(d.get("running") or 0) if d.get("enabled") else 0
    except Exception:  # noqa: BLE001
        return 0


def _requeue_extraction(job) -> None:
    from app.api.v1.jobs import _start_extraction_background

    notes = job.attachment_notes if isinstance(job.attachment_notes, dict) else {}
    _start_extraction_background(job.id, only_job_document_id=notes.get("extract_doc") or None,
                                 is_rerun=bool(job.extraction_is_rerun))


# ---------------------------------------------------------------- ERP

def check_erp(db, *, now: datetime | None = None, requeue=None, alive=None, queued=None) -> list[str]:
    """One pass over stuck ERP runs. requeue / alive / queued replace the ERP queue, the live
    screen tracker and the Redis queue contents in tests."""
    from app.models.job import Job

    now = now or _now()
    tenants = enabled_tenants(db)
    if not tenants:
        return []
    _, limit = limits(db)
    if alive is None:
        from app.core import live_runs

        alive = live_runs.is_alive
    if queued is None:
        queued = _erp_queued_ids
    if requeue is None:
        requeue = _requeue_erp
    in_queue = queued()
    done: list[str] = []
    for j in db.query(Job).filter(Job.tenant_id.in_(tenants),
                                  (Job.gk2_status.in_(("preparing_erp", "entering_erp"))) | (Job.status == "processing")).all():
        since = _aware(j.erp_submitted_at) or _aware(j.updated_at) or _aware(j.created_at)
        if since is None or now - since < limit or alive(j.id) or j.id in in_queue:
            continue
        if j.gk2_status in ("preparing_erp", "entering_erp"):
            captured = (j.erp_captured or {}).get("ERP_Job_No")
            has_no = "/" in str((captured.get("value") if isinstance(captured, dict) else captured) or "")
            if not has_no and not _requeued_recently(db, j.id, now):
                j.gk2_status = "preparing_erp"
                requeue(db, j)
                _log(db, j, "requeued", "ERP run was stuck with nothing running - queued again")
                done.append(f"requeued {j.reference}")
                continue
            j.gk2_status = "failed"
            j.erp_failed_at = now
            j.erp_reason = ("Stopped automatically: the ERP run was stuck"
                            + (" and the job already has its ERP job number - check the ERP before running it again."
                               if has_no else " again after being queued once. Check the ERP, then press Retry."))
            _log(db, j, "gave_up", j.erp_reason)
            done.append(f"gave_up {j.reference}")
        else:                                            # job-screen entry, status "processing"
            j.status = "failed"
            j.erp_status = "stopped"
            j.erp_failed_at = now
            j.erp_reason = ("Stopped automatically: the ERP entry was not running any more (most likely the server "
                            "restarted during it). Check the ERP, then start the entry again.")
            _log(db, j, "gave_up", j.erp_reason)
            done.append(f"stopped {j.reference}")
    db.commit()
    return done


def _erp_queued_ids() -> set[str]:
    try:
        from app.core.restart_resume import _already_in_redis

        return _already_in_redis()
    except Exception:  # noqa: BLE001
        return set()


def _requeue_erp(db, job) -> None:
    from app.core.erp_redis_queue import enqueue
    from app.core.system_settings import get_erp_script_workers
    from app.models.template_group import TemplateGroup

    db.commit()                                          # the run only acts on "preparing_erp"
    grp = db.get(TemplateGroup, job.group_id) if job.group_id else None
    enqueue(job.id, is_excel_entry=grp is not None and (grp.entry_mode or "fields") == "excel",
            desired_workers=get_erp_script_workers(db))


# ---------------------------------------------------------------- loop

def _lock(name: str) -> bool:
    """One process per side acts. Without Redis (one server) this process does."""
    try:
        from app.core.erp_redis_queue import _redis

        client = _redis()
        if client is None:
            return True
        return bool(client.set(f"cargora:watchdog:{name}", "1", nx=True, ex=CHECK_SECONDS - 30))
    except Exception:  # noqa: BLE001
        return True


def run_once(kinds: tuple[str, ...]) -> list[str]:
    from app.db.session import SessionLocal

    out: list[str] = []
    for name, fn in (("extraction", check_extractions), ("ERP", check_erp)):
        if name not in kinds or not _lock(name):
            continue
        db = SessionLocal()
        try:
            out += fn(db)
        except Exception:  # noqa: BLE001 - one side failing must not stop the other
            logger.exception("stuck watchdog: %s pass failed", name)
            db.rollback()
        finally:
            db.close()
    if "ERP" in kinds and _lock("retry"):
        # Self-healing level 2: code every ERP failure, then retry the temporary ones.
        from app.core import failure_codes

        db = SessionLocal()
        try:
            failure_codes.code_failed_jobs(db)
            out += failure_codes.retry_temporary(db)
            # Self-healing level 3: corrections people made to refused jobs -> suggested fixes.
            from app.core import value_fixes

            made = value_fixes.learn(db)
            from app.core import quotation_skill

            made += quotation_skill.suggest(db)
            if made:
                out.append(f"{made} value fix(es) suggested")
        except Exception:  # noqa: BLE001
            logger.exception("failure codes / auto retry pass failed")
            db.rollback()
        finally:
            db.close()
    if out:
        logger.warning("stuck watchdog: %s", "; ".join(out))
    return out


def start(kinds: tuple[str, ...]) -> None:
    """main.py, in the process that owns background work (after restart recovery). Idempotent."""
    key = ",".join(sorted(kinds))
    if key in _started:
        return
    _started.add(key)

    def loop() -> None:
        while True:
            time.sleep(CHECK_SECONDS)
            try:
                run_once(kinds)
            except Exception:  # noqa: BLE001
                logger.exception("stuck watchdog pass failed")

    threading.Thread(target=loop, name="stuck-watchdog", daemon=True).start()
