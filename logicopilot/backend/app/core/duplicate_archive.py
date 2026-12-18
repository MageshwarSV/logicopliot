"""Duplicate jobs: kept out of the job counts, and put away (archived) when their first job is fine.

A duplicate job is one Cargora flagged "possible_duplicate" (the same house bill or the same
contents as another job of the customer - see jobs.run_extraction and app/core/duplicate_hbl.py).
Nothing here decides what IS a duplicate; this module only decides what happens to one.

- Counts: Production Support (Total jobs, pipeline, jobs per day, customers) and Finance (Jobs)
  leave duplicate jobs out and show them on their own (Production Support's Duplicate jobs tile).
  Pages read for a duplicate are not billed - it is Cargora's mistake (app/core/billing.py set_duplicate_pages).
- Archive: when a job is flagged and its first job (duplicate_of_job_id) is fine - it still exists,
  has not failed and is not itself a duplicate - the copy is archived by itself (the Production
  Support setting "Archive duplicate jobs by themselves", on by default). An archived job keeps
  its status and its link, is hidden from the Jobs lists and badges, and can be restored.
  When the first job is missing or failed, the copy stays on the lists for a person to decide.
- Restore: Production Support's Duplicate jobs list, or Approve ("a separate shipment") on the job.
- If a first job is deleted later, its archived copies come back on the lists, so the shipment
  is not left with no job at all (production, 18 Dec 2026: SINA2629639).
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

DUPLICATE = "possible_duplicate"


def is_duplicate(job) -> bool:
    return getattr(job, "status", None) == DUPLICATE


def auto_archive_on(db: Session) -> bool:
    """The Production Support setting (support_config["auto_archive_duplicates"], on by default)."""
    from app.core.support_alerts import get_config

    return bool(get_config(db).get("auto_archive_duplicates", True))


def first_job(db: Session, job):
    """(the job `job` is a copy of, "") when that one is fine; (it or None, why not) otherwise."""
    from app.models.job import Job

    original = db.get(Job, job.duplicate_of_job_id) if job.duplicate_of_job_id else None
    if original is None:
        return None, "its first job no longer exists"
    if original.status == "failed" or original.gk2_status == "failed":
        return original, f"its first job {original.reference} failed"
    if original.status == DUPLICATE:
        return original, f"its first job {original.reference} is itself a possible duplicate"
    return original, ""


def _event(db: Session, job, note: str) -> None:
    from app.models.job_event import JobEvent

    db.add(JobEvent(tenant_id=job.tenant_id, job_id=job.id, status=job.status, note=note[:1000]))


def archive_if_first_job_fine(db: Session, job, *, setting: bool = True) -> bool:
    """Archive a flagged job whose first job is fine. `setting=False` ignores the on/off switch
    (a person pressed "Archive" for the waiting ones). Does not commit."""
    if not is_duplicate(job) or job.archived_at is not None:
        return False
    if setting and not auto_archive_on(db):
        return False
    original, why = first_job(db, job)
    if why:
        return False
    job.archived_at = datetime.now(timezone.utc)
    job.archived_note = f"Copy of {original.reference} - archived because {original.reference} is fine"
    _event(db, job, f"Archived as a duplicate of {original.reference} (restore it from Production Support "
                    "> Duplicate jobs if it is a separate shipment)")
    logger.info("job %s: archived as a duplicate of %s", job.reference, original.reference)
    return True


def archive_copies_of(db: Session, original) -> int:
    """The jobs just flagged as copies of `original` (duplicate_hbl puts a later-made copy on hold
    when the first mail finishes second). Does not commit."""
    from app.models.job import Job

    copies = (db.query(Job).filter(Job.tenant_id == original.tenant_id, Job.duplicate_of_job_id == original.id,
                                   Job.status == DUPLICATE, Job.archived_at.is_(None)).all())
    return sum(1 for c in copies if archive_if_first_job_fine(db, c))


def archive_waiting(db: Session) -> dict:
    """Every flagged job not archived yet: archive the ones whose first job is fine, report the rest."""
    from app.models.job import Job

    archived, left = [], []
    for job in (db.query(Job).filter(Job.status == DUPLICATE, Job.archived_at.is_(None))
                .order_by(Job.created_at).all()):
        if archive_if_first_job_fine(db, job, setting=False):
            archived.append(job.reference)
        else:
            left.append({"reference": job.reference, "why": first_job(db, job)[1] or "not archived"})
    db.commit()
    return {"archived": len(archived), "references": archived, "left": left}


def restore(db: Session, job, who: str) -> None:
    """Back on the lists, still flagged - Approve / Delete / Hold on the job decides. Does not commit."""
    if job.archived_at is None:
        return
    job.archived_at = None
    job.archived_note = None
    _event(db, job, f"Restored from the archive by {who} - back on the Jobs list to decide")


def bring_back_copies_of(db: Session, original) -> int:
    """`original` is being deleted: its archived copies come back on the lists so the shipment
    keeps a job. Called from jobs._delete_job_cascade. Does not commit."""
    from app.models.job import Job

    copies = (db.query(Job).filter(Job.tenant_id == original.tenant_id, Job.duplicate_of_job_id == original.id,
                                   Job.archived_at.isnot(None)).all())
    for c in copies:
        c.archived_at = None
        c.archived_note = None
        _event(db, c, f"Its first job {original.reference} was deleted - back on the Jobs list to decide")
        logger.info("job %s: restored - its first job %s was deleted", c.reference, original.reference)
    return len(copies)
