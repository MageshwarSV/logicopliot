"""One shipment, one job: the house bill (HBL / HAWB) a customer's recent jobs already carry.

Two checks, both against the HBL numbers this customer's jobs of the last 30 days actually read
off their documents ("HBL No" - the same field the Jobs list shows as BL No):

1. BEFORE a mail becomes a job (email_puller, next to the subject-BL check in duplicate_bl.py):
   any number in the subject that is already a recent job's HBL holds the mail on Duplicate
   Emails - nothing downloaded, nothing OCR'd. duplicate_bl only reads a number that has a label
   in front of it ("HBL NO:", "HAWB:"); real subjects often have none - "PRE-ALERT //
   SEC138542304", "AIR PRE ALERT - HANR0648930", "AWB- 45N0036704 Shipping Notice ..." - so those
   all went through (production, 14-17 Dec 2026: 44 of 473 jobs were a second job for a
   shipment, 8 of them entered in the ERP twice).

2. AFTER extraction (jobs.run_extraction, next to the content-checksum check): the job's own HBL
   matches another job of the same customer -> "possible_duplicate", the same hold and popup the
   checksum check uses (Approve as a separate shipment / Delete / Hold). A held job is never sent
   to the ERP by Auto ERP. This catches the mails whose subject names no number at all.

Only the HOUSE bill counts. A master bill (MAWB / MBL) is shared by many separate shipments.
Never across customers: two customers can quote the same carrier reference.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.duplicate_bl import DUPLICATE_WINDOW_DAYS
from app.core.email_bl import _MASTER, normalise_bl

logger = logging.getLogger(__name__)

# The field that holds the house bill on every template (see jobs._hbl_no).
HOUSE_BILL_KEY = "hbl no"
MIN_LEN = 6                       # shorter numbers collide by chance
MAX_LEN = 25

# Statuses that are not a settled job to be a duplicate OF.
_NOT_AN_ORIGINAL = ("possible_duplicate",)

_WORD = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?")


def _label_key(name: str | None) -> str:
    key = re.sub(r"[^a-z ]+", " ", (name or "").lower()).strip()
    return re.sub(r"\s+", " ", key)


def usable(value: str | None) -> str | None:
    """The normalised house bill, or None when it is too short / has no digit to identify a shipment."""
    key = normalise_bl(value)
    if MIN_LEN <= len(key) <= MAX_LEN and any(c.isdigit() for c in key):
        return key
    return None


def subject_numbers(subject: str | None) -> set[str]:
    """Every number-like word in a subject that could be a house bill. A number right after a
    master-bill label (MAWB / MBL / MB#) is left out."""
    text = " ".join((subject or "").split())
    out: set[str] = set()
    for m in _WORD.finditer(text):
        if _MASTER.search(text[max(0, m.start() - 24): m.start()]):
            continue
        key = usable(m.group())
        if key:
            out.add(key)
    return out


def job_house_bills(db: Session, job_id: str) -> set[str]:
    """The house bills this job read off its documents."""
    from app.models.job import JobFieldValue

    rows = (db.query(JobFieldValue.label_name, JobFieldValue.corrected_value, JobFieldValue.extracted_value)
            .filter(JobFieldValue.job_id == job_id, func.lower(JobFieldValue.label_name).like("%hbl%"))
            .all())
    out: set[str] = set()
    for label, corrected, extracted in rows:
        if _label_key(label) != HOUSE_BILL_KEY:
            continue
        key = usable(corrected if corrected not in (None, "") else extracted)
        if key:
            out.add(key)
    return out


def _jobs_with(db: Session, tenant_id: str, bills: set[str], *, exclude_job_id: str | None = None,
               days: int = DUPLICATE_WINDOW_DAYS, now: datetime | None = None) -> dict[str, set[str]]:
    """{job_id: the bills it shares} - this customer's jobs of the window that carry any of `bills`."""
    from app.models.job import Job, JobFieldValue

    if not bills or not tenant_id:
        return {}
    cutoff = (now or datetime.now(timezone.utc)) - timedelta(days=days)
    q = (db.query(Job.id, JobFieldValue.label_name, JobFieldValue.corrected_value, JobFieldValue.extracted_value)
         .join(JobFieldValue, JobFieldValue.job_id == Job.id)
         .filter(Job.tenant_id == tenant_id, Job.created_at >= cutoff,
                 Job.status.notin_(_NOT_AN_ORIGINAL),
                 func.lower(JobFieldValue.label_name).like("%hbl%")))
    if exclude_job_id:
        q = q.filter(Job.id != exclude_job_id)
    found: dict[str, set[str]] = {}
    for job_id, label, corrected, extracted in q.all():
        if _label_key(label) != HOUSE_BILL_KEY:
            continue
        key = usable(corrected if corrected not in (None, "") else extracted)
        if key and key in bills:
            found.setdefault(job_id, set()).add(key)
    return found


def job_for_subject(db: Session, tenant_id: str | None, subject: str | None):
    """(the earliest recent job of this customer whose HBL is named in the subject, that HBL), or (None, None)."""
    from app.models.job import Job

    numbers = subject_numbers(subject)
    if not tenant_id or not numbers:
        return None, None
    try:
        found = _jobs_with(db, tenant_id, numbers)
    except Exception:  # noqa: BLE001 - never stop the mail over this check
        logger.exception("house-bill subject check failed")
        db.rollback()
        return None, None
    if not found:
        return None, None
    job = (db.query(Job).filter(Job.id.in_(list(found))).order_by(Job.created_at.asc()).first())
    return (job, sorted(found[job.id])[0]) if job is not None else (None, None)


def _untouched(job) -> bool:
    """Nobody has worked on it and it is not in the ERP - safe to put on hold instead."""
    return (job.status == "extracted" and not job.erp_submitted_at and not job.erp_first_submitted_at
            and not job.auto_erp_submitted and not job.review_started_at and not job.completed_at
            and not job.checklist_sent_at and not job.validation_approved)


def same_house_bill(db: Session, job):
    """The job `job` duplicates by house bill, or None. Called at the end of extraction.

    Earlier-made job with the same HBL -> that one is the original. When the only match was made
    LATER (two copies read at the same time, the later one finished first) and nobody has touched
    it yet, the later one is put on hold instead, so the first mail keeps the job either way.
    A job a person already approved as separate (duplicate_of_job_id set) or re-read is skipped.
    """
    from app.models.job import Job

    if job.duplicate_of_job_id or getattr(job, "extraction_is_rerun", False) or job.erp_first_submitted_at:
        return None
    bills = job_house_bills(db, job.id)
    if not bills:
        return None
    found = _jobs_with(db, job.tenant_id, bills, exclude_job_id=job.id)
    if not found:
        return None
    others = db.query(Job).filter(Job.id.in_(list(found))).order_by(Job.created_at.asc()).all()
    created = job.created_at
    earlier = [o for o in others if created is None or o.created_at is None or o.created_at <= created]
    if earlier:
        return earlier[0]
    later = others
    if all(_untouched(o) for o in later):
        for o in later:
            o.status = "possible_duplicate"
            o.duplicate_of_job_id = job.id
            logger.info("job %s: held as a possible duplicate of %s (same house bill %s, read first)",
                        o.reference, job.reference, ", ".join(sorted(found[o.id])))
        db.flush()                  # committed with this job's own result by the caller
        return None
    return later[0]
