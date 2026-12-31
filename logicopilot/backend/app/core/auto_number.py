"""Give a job the next number of its series (app/models/auto_number.py).

WHEN   at the end of an extraction - not for a possible duplicate, so a copy uses up no number - and when an
       operator changes the field the series goes by (Branch).
WHAT   the job-level field only. A value a person typed always stays; one read from the document stays too, unless
       the series says otherwise.
ONCE   a job has one number per series, however often it is read again. The series row is locked while the number is
       taken, so two jobs finishing together cannot get the same one, and a number already given is skipped even if
       somebody sets the next number back.
A template with no switched-on series is left alone, and a failure here never stops an extraction or a save.
"""
from __future__ import annotations

import logging

from sqlalchemy.orm import Session

from app.models.auto_number import AutoNumberIssue, AutoNumberSeries
from app.models.job import Job, JobFieldValue

logger = logging.getLogger(__name__)

SOURCE = "auto_number"


def _same(a: str | None, b: str | None) -> bool:
    return " ".join((a or "").split()).casefold() == " ".join((b or "").split()).casefold()


def written(series: AutoNumberSeries, number: int) -> str:
    """The number as it goes into the field: 139 -> 00139 with a width of 5."""
    return f"{series.prefix or ''}{number:0{max(0, series.pad_width or 0)}d}"


def _job_values(db: Session, job: Job, label: str) -> list[JobFieldValue]:
    return (db.query(JobFieldValue)
            .filter(JobFieldValue.job_id == job.id, JobFieldValue.label_name == label,
                    JobFieldValue.row_index.is_(None))
            .order_by(JobFieldValue.set_index, JobFieldValue.id).all())


def _applies(db: Session, job: Job, s: AutoNumberSeries) -> bool:
    return not s.by_label or any(_same(v.value, s.by_value) for v in _job_values(db, job, s.by_label))


def _take(db: Session, job: Job, s: AutoNumberSeries) -> AutoNumberIssue:
    """This job's number of the series: the one it already has, or the next one."""
    def mine() -> AutoNumberIssue | None:
        return db.query(AutoNumberIssue).filter_by(series_id=s.id, job_id=job.id).first()

    got = mine()
    if got is not None:
        return got
    locked = (db.query(AutoNumberSeries).filter(AutoNumberSeries.id == s.id)
              .populate_existing().with_for_update().one())
    got = mine()                      # given while this one waited for the lock
    if got is not None:
        return got
    number = locked.next_no
    while db.query(AutoNumberIssue.id).filter_by(series_id=s.id, number=number).first():
        number += 1
    got = AutoNumberIssue(series_id=s.id, job_id=job.id, number=number, text=written(locked, number))
    db.add(got)
    locked.next_no = number + 1
    db.flush()
    return got


def apply(db: Session, job: Job) -> int:
    """Fill the job's fields that have a switched-on series. How many were filled or emptied. No commit."""
    series = (db.query(AutoNumberSeries)
              .filter(AutoNumberSeries.group_id == job.group_id, AutoNumberSeries.is_active.is_(True))
              .order_by(AutoNumberSeries.created_at, AutoNumberSeries.id).all())
    changed = 0
    for label in dict.fromkeys(s.field_label for s in series):
        boxes = _job_values(db, job, label)
        if not boxes:
            continue
        box = boxes[0]
        if (box.corrected_value or "").strip():
            continue                  # a person typed it
        own = box.value_source == SOURCE       # put there by this module, e.g. for the branch chosen before
        s = next((x for x in series if x.field_label == label and _applies(db, job, x)), None)
        if s is None:
            if own:
                box.extracted_value, box.value_source, box.source_note = "", None, None
                changed += 1
            continue
        if s.only_when_empty and (box.extracted_value or "").strip() and not own:
            continue
        issue = _take(db, job, s)
        if box.value == issue.text and own:
            continue
        box.extracted_value, box.corrected_value = issue.text, None
        box.value_source = SOURCE
        box.source_note = "Next number of the series" + (f" for {s.by_label} {s.by_value}" if s.by_label else "")
        changed += 1
        logger.info("job %s: %s = %s (auto number)", job.reference, label, issue.text)
    if changed:
        db.flush()
    return changed


def safe_apply(db: Session, job: Job, changed_label: str | None = None) -> int:
    """apply() that can never break its caller. `changed_label`: after an operator's edit, only when a series goes
    by that field."""
    try:
        q = db.query(AutoNumberSeries.id).filter(AutoNumberSeries.group_id == job.group_id,
                                                 AutoNumberSeries.is_active.is_(True))
        if changed_label is not None:
            q = q.filter(AutoNumberSeries.by_label == changed_label)
        if q.first() is None:
            return 0
        db.flush()                    # the caller's own writes stay outside the savepoint
        with db.begin_nested():
            return apply(db, job)
    except Exception:  # noqa: BLE001 - the operator can still type the number
        logger.exception("job %s: auto number failed", job.reference)
        return 0
