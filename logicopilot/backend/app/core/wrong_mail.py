"""Production Support's "Wrong mail" button on a job (28 Dec 2026).

A person sees that the mail behind a job was never a pre-alert. The job is put away (archived, its
pages not billed) and, when the mail came through Mail intake, similar mails are stopped at the
customer mailbox it came from: an entry on that mailbox's ignore list - some subject words and the
sender's domain together, so neither a word nor a sender is blocked on its own.

Which words: phrases of the mail's own subject are tried against the mailbox's log of the last 30
days. A phrase that would have stopped a mail that became a real job is never suggested and
never accepted (`real_jobs`), so one click cannot cost a real shipment."""
from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

TEST_DAYS = 30
NOT_BILLED = "not_a_prealert"
_PREFIX = re.compile(r"^\s*(?:(?:RE|FW|FWD)\s*:\s*)+", re.I)
# Words that say nothing about what a mail is, or that real pre-alerts carry.
_WEAK = {"THE", "AND", "FOR", "OF", "TO", "NO", "FROM", "WITH", "ON", "IN", "BY", "INV", "HBL", "MBL",
         "HAWB", "MAWB", "AWB", "BL", "SEA", "AIR", "PRE", "ALERT", "PVT", "LTD", "PRIVATE", "LIMITED"}


def mail_of(db: Session, job):
    """The mail this job was made from (EmailSeen), or None."""
    from app.models.email_seen import EmailSeen

    return (db.query(EmailSeen).filter(EmailSeen.job_id == job.id)
            .order_by(EmailSeen.created_at.asc()).first())


def intake_row(db: Session, job, seen):
    """The Mail intake log row that sent this mail to Cargora, or None (forwarded by a person)."""
    from app.models.mail_intake import MailIntakeLog

    if seen is None:
        return None
    ids = {seen.message_id}
    split = re.match(r"^<(.+)\.[A-Z0-9]+@cargora-split>$", seen.message_id or "", re.I)
    if split:                                       # one shipment of a pre-alert that was split
        ids.add(f"<{split.group(1)}>")
    rows = (db.query(MailIntakeLog).filter(MailIntakeLog.tenant_id == job.tenant_id,
                                           MailIntakeLog.message_id.in_(ids)).all())
    rows.sort(key=lambda r: (r.decision != "forwarded", r.created_at))
    return rows[0] if rows else None


def domain_of(sender: str | None) -> str:
    m = re.search(r"@([A-Za-z0-9.\-]+)", sender or "")
    return f"@{m.group(1).lower()}" if m else ""


def phrases(subject: str | None) -> list[str]:
    """Runs of 2-4 plain words of the subject, longest first - never a number, a reference or a run
    of weak words only. Never one word alone: "PHARMA" from a customer's own domain is far too wide."""
    text = _PREFIX.sub("", " ".join((subject or "").split())).upper()
    out: list[str] = []
    for part in re.findall(r"[A-Z]+(?: [A-Z]+)*(?![A-Z0-9])", re.sub(r"[A-Z]*\d[A-Z0-9\-/]*", " | ", text)):
        words = part.split()
        for size in (4, 3, 2):
            for i in range(len(words) - size + 1):
                run = words[i:i + size]
                strong = [w for w in run if w not in _WEAK and len(w) >= 3]
                if not strong or run[0] in _WEAK or run[-1] in _WEAK:
                    continue
                phrase = " ".join(run)
                if phrase not in out:
                    out.append(phrase)
    return out


def log_with_jobs(db: Session, source_id: str, days: int = TEST_DAYS) -> list[tuple]:
    """[(log row, its job or None)] of the mailbox's last days."""
    from app.models.email_seen import EmailSeen
    from app.models.job import Job
    from app.models.mail_intake import MailIntakeLog

    since = datetime.now(timezone.utc) - timedelta(days=days)
    return (db.query(MailIntakeLog, Job)
            .outerjoin(EmailSeen, EmailSeen.message_id == MailIntakeLog.message_id)
            .outerjoin(Job, Job.id == EmailSeen.job_id)
            .filter(MailIntakeLog.source_id == source_id, MailIntakeLog.created_at >= since)
            .order_by(MailIntakeLog.created_at.desc()).all())


def went_in(job) -> bool:
    """The job became a real shipment: sent to the ERP, already there, or finished."""
    return bool(job is not None and (job.erp_first_submitted_at or job.completed_at
                                     or job.erp_status in ("ok", "already_submitted")))


def real_jobs(db: Session, jobs: list) -> set[str]:
    """Ids of the jobs that are real shipments: in the ERP, or holding every mandatory document
    (still to be entered) - and not put away or a copy of another job."""
    from app.models.job import JobDocument
    from app.models.template_document import TemplateDocument

    live = {j.id: j for j in jobs if j is not None}
    real = {i for i, j in live.items() if went_in(j)}
    rest = {i: j for i, j in live.items() if i not in real and j.archived_at is None
            and j.status != "possible_duplicate"}
    if not rest:
        return real
    needed: dict[str, set[str]] = {}
    for gid, did in (db.query(TemplateDocument.group_id, TemplateDocument.id)
                     .filter(TemplateDocument.group_id.in_({j.group_id for j in rest.values()}),
                             TemplateDocument.is_required.is_(True)).all()):
        needed.setdefault(gid, set()).add(did)
    have: dict[str, set[str]] = {}
    for jid, did in (db.query(JobDocument.job_id, JobDocument.template_document_id)
                     .filter(JobDocument.job_id.in_(list(rest)), JobDocument.file_path.isnot(None)).all()):
        have.setdefault(jid, set()).add(did)
    return real | {i for i, j in rest.items() if have.get(i) and needed.get(j.group_id, set()) <= have[i]}


def test_entry(rows: list[tuple], entry: str, real: set[str], but_job_id: str | None = None) -> dict:
    """What this ignore entry would have stopped: mails, how many were sent on, and the real jobs."""
    from app.core.mail_intake import ignored

    out = {"entry": entry, "days": TEST_DAYS, "would_stop": 0, "sent_on": 0, "real_jobs": [], "examples": []}
    for row, job in rows:
        if not ignored([entry], row.sender, row.subject):
            continue
        out["would_stop"] += 1
        if row.decision == "forwarded":
            out["sent_on"] += 1
        item = {"subject": row.subject[:160], "reference": job.reference if job is not None else ""}
        if job is not None and job.id in real and job.id != but_job_id:
            out["real_jobs"].append(item)
        elif len(out["examples"]) < 8:
            out["examples"].append(item)
    return out


def suggest(rows: list[tuple], real: set[str], sender: str, subject: str, but_job_id: str | None = None) -> dict | None:
    """The best safe entry for this mail: stops no real job, then stops the most of what was sent
    on, then the longest phrase. None when every phrase would also have stopped a real job."""
    domain = domain_of(sender)
    if not domain:
        return None
    best, best_key = None, None
    own = [(r, j) for r, j in rows if domain in (r.sender or "").lower()]
    for phrase in phrases(subject)[:60]:
        t = test_entry(own, f"{phrase} + {domain}", real, but_job_id)
        if t["real_jobs"]:
            continue
        key = (t["sent_on"], len(phrase.split()), len(phrase))
        if best_key is None or key > best_key:
            best, best_key = t, key
    return best


def put_away(db: Session, job, by: str) -> int:
    """Archive the job as a wrong mail and take its pages off the bill. Does not commit."""
    from app.core import api_cost
    from app.models.billable_page_event import BillablePageEvent
    from app.models.job_event import JobEvent

    job.archived_at = datetime.now(timezone.utc)
    job.archived_note = f"Wrong mail, not a pre-alert - marked by {by}"[:255]
    db.add(JobEvent(tenant_id=job.tenant_id, job_id=job.id, status=job.status,
                    note=f"{by} marked the mail as wrong (not a pre-alert) - job archived, pages not billed"))
    q = db.query(BillablePageEvent).filter(BillablePageEvent.job_id == job.id,
                                           BillablePageEvent.not_billed.is_(None))
    days = {at for (at,) in q.with_entities(BillablePageEvent.created_at).all()}
    n = q.update({BillablePageEvent.not_billed: NOT_BILLED}, synchronize_session=False)
    if n:
        api_cost.refresh_pages(db, {api_cost.utc_day(at) for at in days})
    return n
