"""The operator's To do list on the phone (8 Dec 2026, 4S): jobs Cargora put into the ERP whose checklist
is not sent yet - the operator finishes in Live IMPEX, then swipes "Checklist sent".

  to do      my jobs with an ERP job number, checklist not sent, in the ERP in the last TODO_DAYS
  needs you  my jobs of the last NEEDS_DAYS with no ERP job number that stopped (failed, ERP refused, or
             Auto ERP held them back) - fixed on the website
  sent today my jobs whose checklist was sent today (India time), with Undo

"My" job = assigned to me, else made by me (as app.core.operator_app.owners). A manager / customer
admin sees everyone's, with the owner's name.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.core.operator_app import LEAD_ROLES

TODO_DAYS = 7
NEEDS_DAYS = 3
IST = timezone(timedelta(hours=5, minutes=30))


def erp_no(job) -> str:
    cap = job.erp_captured if isinstance(job.erp_captured, dict) else {}
    v = cap.get("ERP_Job_No")
    v = v.get("value") if isinstance(v, dict) else v
    return str(v or "").strip()


def in_erp_at(job):
    return job.erp_first_submitted_at or job.completed_at or job.erp_submitted_at


def _mine(q, user):
    from app.models.job import Job

    if user.role in LEAD_ROLES:
        return q
    return q.filter(or_(Job.assigned_operator_id == user.id,
                        (Job.assigned_operator_id.is_(None)) & (Job.created_by_id == user.id)))


def _row(db: Session, job, names: dict) -> dict:
    from app.core.job_owner import job_facts
    from app.models.job import JobFieldValue

    f = job_facts(db, job)
    inv = ""
    for fv in db.query(JobFieldValue).filter(JobFieldValue.job_id == job.id, JobFieldValue.row_index.is_(None)).all():
        low = (fv.label_name or "").lower()
        if "invoice" in low and ("no" in low or "number" in low) and (fv.value or "").strip():
            inv = fv.value.strip()
            break
    at = in_erp_at(job)
    owner = job.assigned_operator_id or job.created_by_id
    return {"id": job.id, "reference": job.reference, "erp_job_no": erp_no(job), "client": f["client"],
            "stream": f["stream"], "branch": f["branch"], "invoice_no": inv,
            "in_erp_at": at.isoformat() if at else None,
            "created_at": job.created_at.isoformat() if job.created_at else None,
            "checklist_sent_at": job.checklist_sent_at.isoformat() if job.checklist_sent_at else None,
            "owner": names.get(owner or "", "")}


def _stop_reason(job) -> str | None:
    """Why a job with no ERP number needs a person, or None while it is still on its way."""
    if job.status == "failed":
        return job.erp_reason or "Cargora could not finish this job"
    if job.erp_status == "failed":
        return job.erp_reason or "The ERP refused this job"
    if job.auto_erp_note and not job.auto_erp_submitted and job.status == "extracted":
        return f"Held back for review: {job.auto_erp_note}"[:300]
    return None


def lists(db: Session, user, now: datetime | None = None) -> dict:
    from app.models.job import Job
    from app.models.user import User

    now = now or datetime.now(timezone.utc)
    names = {u.id: (u.full_name or u.email) for u in db.query(User).filter(User.tenant_id == user.tenant_id).all()}
    base = _mine(db.query(Job).filter(Job.tenant_id == user.tenant_id), user)

    todo, needs = [], []
    since = now - timedelta(days=max(TODO_DAYS, NEEDS_DAYS))
    for j in base.filter(Job.checklist_sent_at.is_(None), Job.created_at >= since - timedelta(days=7)) \
            .order_by(Job.created_at).limit(600).all():
        no = erp_no(j)
        at = in_erp_at(j)
        if no and at and at.replace(tzinfo=at.tzinfo or timezone.utc) >= now - timedelta(days=TODO_DAYS):
            todo.append(_row(db, j, names))
        elif not no and j.created_at and j.created_at.replace(tzinfo=j.created_at.tzinfo or timezone.utc) >= now - timedelta(days=NEEDS_DAYS):
            why = _stop_reason(j)
            if why:
                needs.append({**_row(db, j, names), "reason": why})
    todo.sort(key=lambda r: r["in_erp_at"] or "")

    day_start = datetime.combine(now.astimezone(IST).date(), datetime.min.time(), tzinfo=IST)
    sent = [_row(db, j, names) for j in base.filter(Job.checklist_sent_at >= day_start)
            .order_by(Job.checklist_sent_at.desc()).limit(200).all()]
    return {"todo": todo, "needs_you": needs, "sent_today": sent, "sees_all": user.role in LEAD_ROLES}


def mark_sent(db: Session, user, job_id: str, sent: bool) -> dict:
    """Checklist sent (or Undo). Only my own job, or any job of my company for a manager / admin."""
    from app.models.job import Job

    job = _mine(db.query(Job).filter(Job.tenant_id == user.tenant_id, Job.id == job_id), user).first()
    if job is None:
        return {"error": "No such job on your list"}
    if sent:
        if job.checklist_sent_at is None:
            job.checklist_sent_at, job.checklist_sent_by_id = datetime.now(timezone.utc), user.id
    else:
        job.checklist_sent_at, job.checklist_sent_by_id = None, None
    db.commit()
    return {"id": job.id, "checklist_sent_at": job.checklist_sent_at.isoformat() if job.checklist_sent_at else None}
