"""Production Support fixes a customer's job the way its operator would (2026-12-22).

A Support login may make every change on a job that an operator may make - correct a value,
edit the ERP Excel, add a missing document, approve the reviews, submit, retry - on any
customer's job, in any stage. It may NOT delete a job, change who it is assigned to, or print
it in the customer's office (see deps._support_may_fix).

Every such change leaves a trace the customer can see: a line in the job's history
("Production Support - <name>: <what>") and a row in the Support activity list. A corrected
value writes its own, more exact line (old -> new) from the value endpoint itself, so the
generic line below skips it.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

# What each job change is called in the history. None = write nothing here: the endpoint
# writes its own line (value change, Retry ERP, Retry extraction, stage move) or it changes
# nothing a customer would call a change (a ruling check).
_WHAT: list[tuple[str | None, str, str | None]] = [
    (None, r"^/api/v1/job-field-values/", None),
    (None, r"/stage$", None),
    (None, r"/ruling$", None),
    (None, r"/gk2/approve$", None),
    (None, r"/extract$", None),
    (None, r"/field-values/bulk$", "changed values"),
    (None, r"/erp-excel/", "edited the ERP Excel"),
    ("DELETE", r"/documents/[^/]+/(file|pages/\d+)$", "removed a document page"),
    ("DELETE", r"/supporting-documents/[^/]+$", "removed a supporting document"),
    ("DELETE", r"/unclassified-files/[^/]+$", "removed an unclassified file"),
    (None, r"/(upload|smart-upload|supporting-documents|supporting-document-or-reason)$", "added a document"),
    (None, r"/unclassified-", "moved an unclassified page"),
    (None, r"/copy-to/", "moved a document"),
    (None, r"/(documents/[^/]+/approve|documents/approve-all|manual-entry-fields)$", "approved Required Details"),
    (None, r"/(validation/approve|verification-decision)$", "accepted Cross Docs Verification"),
    (None, r"/irn-documents/", "handled the IRN documents"),
    (None, r"/(gk2/submit-for-approval|complete|verify)$", "submitted the job"),
    (None, r"/held/unlock$", "opened a password-protected file"),
    (None, r"/duplicate-decision$", "decided on a duplicate"),
    (None, r"/rerun$", "ran the job again"),
    (None, r"/stop$", "stopped the job"),
    (None, r"/eta$", "changed the ETA"),
    (None, r"/erp-actions/", "ran an ERP action"),
]

# The same person doing the same kind of change on one job again within this window adds no
# new line - ten pages approved one by one are one line, not ten.
_QUIET = timedelta(minutes=10)


def what_for(method: str, path: str) -> str | None:
    for only_method, pattern, what in _WHAT:
        if only_method and only_method != method:
            continue
        if re.search(pattern, path):
            return what
    return "changed the job"


def _who(user) -> str:
    return (getattr(user, "full_name", None) or getattr(user, "email", None) or "Support").strip()


def note(db: Session, job, user, what: str, *, collapse: bool = True) -> None:
    """Add the history line + Support activity row (not committed: they go with the caller's
    own commit, so a change that fails leaves no line). Never raises."""
    try:
        from app.models.job_event import JobEvent
        from app.models.support_activity import SupportActivity

        text = f"Production Support - {_who(user)}: {what}"
        if collapse:
            since = datetime.now(timezone.utc) - _QUIET
            seen = (db.query(JobEvent.id)
                    .filter(JobEvent.job_id == job.id, JobEvent.note == text, JobEvent.created_at >= since)
                    .first())
            if seen is not None:
                return
        # stage stays None: the job's "where is it now" reads the latest event WITH a stage.
        db.add(JobEvent(tenant_id=job.tenant_id, job_id=job.id, status=job.status or "draft",
                        stage=None, note=text))
        db.add(SupportActivity(kind="fixed_job", tenant_id=job.tenant_id, job_id=job.id,
                               user_id=user.id, text=f"{job.reference} - {what}"[:2000]))
    except Exception:  # noqa: BLE001 - a missing history line must not stop the fix itself
        logger.warning("could not record a Support change", exc_info=True)


def note_request(db: Session, request, user) -> None:
    """The generic line for a Support change, from the request alone (see deps)."""
    what = what_for(request.method, request.url.path)
    if what is None:
        return
    job_id = request.path_params.get("job_id")
    if not job_id:
        return
    from app.models.job import Job

    job = db.get(Job, job_id)
    if job is not None:
        note(db, job, user, what)


def _short(v) -> str:
    s = re.sub(r"\s+", " ", str(v or "")).strip()
    return (s[:60] + "...") if len(s) > 60 else s


def note_value(db: Session, job, user, label: str | None, before, after) -> None:
    """A corrected value: "Party: 'MILKY MIST' -> 'MILKY MIST DAIRY FOOD PVT LTD'"."""
    if _short(before) == _short(after) and str(before or "") == str(after or ""):
        return
    note(db, job, user, f"{label or 'value'}: '{_short(before)}' -> '{_short(after)}'", collapse=False)
