"""Pre-alerts that announce a BL this customer already sent us, and what to do with them.
Shown on screen as "Duplicate Jobs" (renamed from Duplicate Emails, 2026-11-30).

Held rather than acted on: the mail is kept whole and nothing is read out of it, so the
decision stays with a person. Two ways out -

    Archive         it really was a re-send; it leaves the list, the mail is kept so it can
                    still be processed later from the Archived view
    Process Anyway  it really is a separate shipment; run it exactly as if it had just
                    arrived, through the same pipeline, from the beginning, as a new job

(Delete - the older way out, which also removes the kept mail - is still accepted by the API.)

See app/core/duplicate_bl.py for why this never becomes a job on its own.
"""
import logging
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.deps import get_db, get_tenant_scope, require_role
from app.models.duplicate_email import DuplicateEmail
from app.models.template_group import TemplateGroup
from app.models.user import ADMIN, GK2, MANAGER, OPERATOR, SUPER_ADMIN, TENANT_ADMIN, User

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/duplicate-emails", tags=["duplicate-emails"])


class DuplicateEmailOut(BaseModel):
    id: str
    message_id: str
    sender: str | None = None
    customer: str | None = None
    # The shipment type of the customer this BL already belongs to - what the All / Sea
    # Import tabs filter on. Taken from the original job's template, since this mail was
    # deliberately never classified and has no template of its own.
    mode: str | None = None
    subject: str | None = None
    received_at: datetime | None = None
    bl_number: str
    original_job_id: str | None = None
    original_reference: str | None = None
    original_received_at: datetime | None = None
    status: str
    can_process: bool
    # Read off the ORIGINAL job, like customer and mode - for the ERP Branch and Assigned To
    # filters the Jobs list has. None when that job is gone.
    erp_branch: str | None = None
    assigned_to: str | None = None
    handled_at: datetime | None = None


# Rows the Archived view shows. "deleted" is the older way out; it is shown there too, just
# without Process Anyway (its kept mail is gone).
_ARCHIVED = ("archived", "deleted")


def _plain_subject(subject: str | None) -> str:
    # str.split() also splits on the non-breaking space mail clients put after "Fwd:".
    return " ".join((subject or "").split()).casefold()


def _copies_of_same_mail(db: Session, row: DuplicateEmail,
                         statuses: tuple[str, ...]) -> list[DuplicateEmail]:
    """The OTHER held copies of this very mail: the same customer, the same sender, the same BL
    and the same subject - one pre-alert sent more than once, each copy with its own Message-ID.

    A decision on one copy is a decision on all of them. Found live 2026-11-30 (HAWB 4489294450):
    the sender's mail client sent one forward three times within a second; the first became the
    job, the other two were held here. Process Anyway on one made the new job, and its twin sat on
    the list as if nobody had looked at it - pressing it too would have made a third job.

    A different mail about the same BL (a revised invoice, a new subject) is not a copy and is
    left for its own decision."""
    subject = _plain_subject(row.subject)
    sender = (row.sender or "").strip().lower()
    q = db.query(DuplicateEmail).filter(
        DuplicateEmail.id != row.id,
        DuplicateEmail.bl_number == row.bl_number,
        DuplicateEmail.status.in_(statuses),
    )
    q = (q.filter(DuplicateEmail.tenant_id == row.tenant_id) if row.tenant_id
         else q.filter(DuplicateEmail.tenant_id.is_(None)))
    return [c for c in q.all()
            if (c.sender or "").strip().lower() == sender and _plain_subject(c.subject) == subject]


def _original_extras(db: Session, row: DuplicateEmail, jobs: dict | None = None,
                     rows_by_job: dict | None = None) -> dict:
    """The original job's ERP branch and operator, for the list's filters. `jobs` / `rows_by_job`
    come from _originals (the whole list at once); without them this reads the one job."""
    from app.api.v1.jobs import _erp_branch, _operator_name
    from app.models.job import Job

    if jobs is not None:
        job = jobs.get(row.original_job_id)
    else:
        job = db.get(Job, row.original_job_id) if row.original_job_id else None
    if job is None:
        return {}
    try:
        rows = rows_by_job.get(job.id, []) if rows_by_job is not None else None
        return {"erp_branch": _erp_branch(db, job, rows=rows), "assigned_to": _operator_name(db, job)}
    except Exception:  # noqa: BLE001 - a filter value is never worth failing the list over
        logger.exception("could not read branch / operator for duplicate %s", row.id)
        return {}


def _originals(db: Session, rows: list) -> tuple[dict, dict]:
    """The list's original jobs in ONE query, without their large columns, and only the branch
    field of each (18 Dec 2026: the list - polled every 30 s per open tab only to count it -
    loaded every held mail's job in full plus all ~170 of its field values: ~20 Mbit/s from the
    database, part of what used up its monthly bandwidth)."""
    from sqlalchemy.orm import defer

    from app.api.v1.jobs import _LIST_DEFERRED, _branch_field_for
    from app.models.job import Job, JobFieldValue

    ids = list({r.original_job_id for r in rows if r.original_job_id})
    if not ids:
        return {}, {}
    jobs = {j.id: j for j in db.query(Job).options(*(defer(getattr(Job, c)) for c in _LIST_DEFERRED
                                                      if hasattr(Job, c))).filter(Job.id.in_(ids)).all()}
    labels = {f for f in (_branch_field_for(db, j.group_id) for j in jobs.values()) if f}
    rows_by_job: dict = {jid: [] for jid in jobs}
    if labels:
        for fv in (db.query(JobFieldValue).filter(JobFieldValue.job_id.in_(list(jobs)),
                                                  JobFieldValue.row_index.is_(None),
                                                  JobFieldValue.label_name.in_(labels)).all()):
            rows_by_job[fv.job_id].append(fv)
    return jobs, rows_by_job


def _out(row: DuplicateEmail, customer: str | None,
         mode: str | None = None, extras: dict | None = None) -> DuplicateEmailOut:
    return DuplicateEmailOut(
        id=row.id, message_id=row.message_id, sender=row.sender, customer=customer,
        mode=mode, handled_at=row.handled_at, **(extras or {}),
        subject=row.subject, received_at=row.received_at, bl_number=row.bl_number,
        original_job_id=row.original_job_id, original_reference=row.original_reference,
        original_received_at=row.original_received_at, status=row.status,
        # Without the kept message there is nothing to replay, so the button would lie.
        can_process=bool(row.raw_path and Path(row.raw_path).exists()),
    )


def _visible_duplicates(db: Session, scope, user: User):
    """The held pre-alerts THIS user is allowed to see.

    The same gate `_jobs_visible_query` puts on the Jobs list, applied through the one thing
    a held mail has in common with a job: `group_id`, the customer - taken from the original
    job, since this mail was deliberately never classified.

    Without it the screen showed every mode to everyone. An Air Import operator, whose Jobs
    list correctly hides every Sea Import job, still saw Sea Import duplicates here, and the
    sidebar badge counted them - because this table had only ever been filtered by tenant.
    Reported live 2026-11-14 (an Air Import operator looking at a Sea Import pre-alert).

    Reads `user.assigned_modes` and UserTemplateAssignment, the same two sources jobs reads,
    rather than inventing a second rule here that could drift away from them.
    """
    from sqlalchemy import false

    from app.models.job import Job
    from app.models.user_template import UserTemplateAssignment

    q = db.query(DuplicateEmail)
    tenant_id = getattr(scope, "tenant_id", None)
    if tenant_id:
        q = q.filter(DuplicateEmail.tenant_id == tenant_id)

    if user.role == OPERATOR:
        if user.assigned_modes:
            # Mode replaces ownership entirely for a mode-assigned operator, exactly as it
            # does for jobs. A row whose group is gone (SET NULL) drops out with it: there is
            # then no way to say which mode it belonged to, and guessing would be the bug.
            q = q.join(TemplateGroup, DuplicateEmail.group_id == TemplateGroup.id).filter(
                TemplateGroup.mode.in_(user.assigned_modes)
            )
        else:
            assigned = [
                a.group_id
                for a in db.query(UserTemplateAssignment)
                .filter(UserTemplateAssignment.user_id == user.id).all()
            ]
            if assigned:
                q = q.filter(DuplicateEmail.group_id.in_(assigned))
            # Neither modes nor template access: the whole tenant, which is what that same
            # operator already gets for UNOWNED jobs. A held mail belongs to no operator, so
            # there is no ownership rule to put in mode's place.
    elif user.role == GK2:
        # assigned_modes is GK2's real access gate, and none set means NOTHING rather than
        # "unrestricted" - the opposite of the operator branch above, and the same opposite
        # the Jobs list already draws.
        if not user.assigned_modes:
            return q.filter(false())
        q = q.join(TemplateGroup, DuplicateEmail.group_id == TemplateGroup.id).filter(
            TemplateGroup.mode.in_(user.assigned_modes)
        )
        if user.assigned_operator_ids:
            # Second, independent gate: which GK1's work this account may see at all. A held
            # mail has no operator of its own, so it is read off the job the BL already
            # belongs to - and a duplicate whose original job is gone is withheld from a
            # restricted account rather than shown to one that may not be allowed it.
            q = q.join(Job, Job.id == DuplicateEmail.original_job_id).filter(
                Job.assigned_operator_id.in_(user.assigned_operator_ids)
            )
    elif user.role == MANAGER:
        # Only the Manager's assigned templates; none = nothing, as on the Jobs list.
        from app.models.user_template import assigned_group_ids

        q = q.filter(DuplicateEmail.group_id.in_(assigned_group_ids(db, user.id)))
    # ADMIN / TENANT_ADMIN / SUPER_ADMIN: the whole tenant, as on the Jobs list.
    return q


class DuplicateEmailCount(BaseModel):
    pending: int


@router.get("/count", response_model=DuplicateEmailCount)
def count_duplicate_emails(
    db: Session = Depends(get_db),
    scope=Depends(get_tenant_scope),
    user: User = Depends(require_role(OPERATOR, SUPER_ADMIN, TENANT_ADMIN, ADMIN, GK2,
                                      MANAGER)),
) -> DuplicateEmailCount:
    """How many held mails wait on a decision - the menu's badge. The menu used to fetch the
    whole list (every row, its first job and that job's values) every 30 s on every open screen
    just to count it (18 Dec 2026). One count, shared by everyone who sees the same mails for
    25 s (app/core/shared_cache.py)."""
    from sqlalchemy import func

    from app.api.v1.jobs import COUNTS_SHARED_SECONDS, _visibility_key
    from app.core import shared_cache

    key = shared_cache.key_for("duplicate-emails-count", _visibility_key(scope, user))
    hit = shared_cache.get_json(key)
    if hit is not None:
        return DuplicateEmailCount(**hit)
    n = (_visible_duplicates(db, scope, user).filter(DuplicateEmail.status == "pending")
         .order_by(None).with_entities(func.count(DuplicateEmail.id)).scalar() or 0)
    out = DuplicateEmailCount(pending=int(n))
    shared_cache.set_json(key, out.model_dump(), COUNTS_SHARED_SECONDS)
    return out


@router.get("", response_model=list[DuplicateEmailOut])
def list_duplicate_emails(
    bl: str | None = Query(None, description="filter by BL number, any spelling"),
    view: str = Query("pending", pattern="^(pending|archived)$",
                      description="pending (waiting on a decision) or archived"),
    db: Session = Depends(get_db),
    scope=Depends(get_tenant_scope),
    user: User = Depends(require_role(OPERATOR, SUPER_ADMIN, TENANT_ADMIN, ADMIN, GK2,
                                      MANAGER)),
) -> list[DuplicateEmailOut]:
    """Everything still waiting on a decision (`view=pending`), or what was archived
    (`view=archived`). Handled rows stay in the table either way, so the same message arriving
    again is recognised rather than queued twice; processed ones show in neither view - they
    are jobs now."""
    from app.core.email_bl import normalise_bl

    q = _visible_duplicates(db, scope, user)
    q = q.filter(DuplicateEmail.status == "pending") if view == "pending" \
        else q.filter(DuplicateEmail.status.in_(_ARCHIVED))
    if bl and bl.strip():
        q = q.filter(DuplicateEmail.bl_number.like(f"%{normalise_bl(bl)}%"))
    rows = q.order_by(DuplicateEmail.received_at.desc()).all()

    groups = {g.id: g for g in db.query(TemplateGroup).all()}
    jobs, rows_by_job = _originals(db, rows)
    return [
        _out(r, (groups.get(r.group_id).name if groups.get(r.group_id) else None),
             (groups.get(r.group_id).mode if groups.get(r.group_id) else None),
             _original_extras(db, r, jobs, rows_by_job))
        for r in rows
    ]


@router.post("/{duplicate_id}/archive", response_model=DuplicateEmailOut)
def archive_duplicate_email(
    duplicate_id: str,
    db: Session = Depends(get_db),
    scope=Depends(get_tenant_scope),
    user: User = Depends(require_role(OPERATOR, MANAGER, SUPER_ADMIN, TENANT_ADMIN, ADMIN)),
) -> DuplicateEmailOut:
    """It was a re-send. The row leaves the list but the kept mail stays, so Process Anyway
    still works from the Archived view if it turns out to be a separate shipment after all."""
    row = _visible_duplicates(db, scope, user).filter(
        DuplicateEmail.id == duplicate_id).first()
    if row is None or row.status != "pending":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    now = datetime.now(timezone.utc)
    copies = _copies_of_same_mail(db, row, ("pending",))
    for r in (row, *copies):
        r.status = "archived"
        r.handled_by_id = user.id
        r.handled_at = now
    db.commit()
    logger.info("duplicate %s (BL %s) archived by %s%s", row.id, row.bl_number, user.email,
                f", with {len(copies)} other copy(ies) of the same mail" if copies else "")
    g = db.get(TemplateGroup, row.group_id) if row.group_id else None
    return _out(row, g.name if g else None, g.mode if g else None, _original_extras(db, row))


@router.delete("/{duplicate_id}", response_model=DuplicateEmailOut)
def delete_duplicate_email(
    duplicate_id: str,
    db: Session = Depends(get_db),
    scope=Depends(get_tenant_scope),
    user: User = Depends(require_role(OPERATOR, MANAGER, SUPER_ADMIN, TENANT_ADMIN, ADMIN)),
) -> DuplicateEmailOut:
    """It really was a re-send. The row stays (so the same message arriving again is still
    recognised) but the kept copy of the mail goes - it is a full copy with every
    attachment, and nothing refers to it once this decision is made."""
    from app.core.duplicate_bl import discard_raw

    # Through the gate, not db.get: hiding a row from the LIST never stopped anyone acting on
    # it by a known id, which is the same gap _load_job closes for jobs.
    row = _visible_duplicates(db, scope, user).filter(
        DuplicateEmail.id == duplicate_id).first()
    if row is None or row.status != "pending":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    discard_raw(row)
    row.raw_path = None
    row.status = "deleted"
    row.handled_by_id = user.id
    row.handled_at = datetime.now(timezone.utc)
    db.commit()
    logger.info("duplicate %s (BL %s) deleted by %s", row.id, row.bl_number, user.email)
    g = db.get(TemplateGroup, row.group_id) if row.group_id else None
    return _out(row, g.name if g else None, g.mode if g else None)


@router.post("/{duplicate_id}/process", response_model=DuplicateEmailOut)
def process_duplicate_email(
    duplicate_id: str,
    db: Session = Depends(get_db),
    scope=Depends(get_tenant_scope),
    user: User = Depends(require_role(OPERATOR, MANAGER, SUPER_ADMIN, TENANT_ADMIN, ADMIN)),
) -> DuplicateEmailOut:
    """It really is a separate shipment. Run the kept message through the ORDINARY pipeline -
    the same classification, the same extraction, the same everything a mail that had never
    looked like a duplicate would get.

    Deliberately replays the real pipeline rather than reimplementing it: that is the one
    place this product decides what a message means, and a second copy of that decision
    would drift from it. `reexamine=True` is what lets the message be reopened and what
    tells the duplicate check to stand aside - a person has already judged this one.
    """
    from app.core.custom_page_filter import get_active_custom_filter_texts
    from app.core.duplicate_bl import discard_raw
    from app.core.email_puller import _mailbox_setup, _process_one_message
    from app.core.config import get_settings
    from app.core.system_settings import get_extraction_engine

    row = _visible_duplicates(db, scope, user).filter(
        DuplicateEmail.id == duplicate_id).first()
    # An archived one can still be processed - archiving keeps the mail for exactly this.
    if row is None or row.status not in ("pending", "archived"):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    if not row.raw_path or not Path(row.raw_path).exists():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The copy of this email is no longer on disk, so it cannot be processed. "
                   "Ask the sender to forward it again.",
        )

    ctx, early = _mailbox_setup(db, row.tenant_id, row.group_id)
    if ctx is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(early or {}).get("note") or "No customer is configured for this email.",
        )

    extraction_engine = get_extraction_engine(db)
    vision_engine_model = get_settings().vision_engine_model
    custom_filter_texts = get_active_custom_filter_texts(db)
    result = _process_one_message(
        db, b"0", Path(row.raw_path).read_bytes(), ctx,
        None, None, None,
        extraction_engine, vision_engine_model, custom_filter_texts,
        reexamine=True,
    ) or {}

    job_id = result.get("job_id")
    if not job_id:
        # Nothing was created - the mail had no usable documents, or no customer could be
        # identified. Leave it pending: the operator can look at why and try again or delete
        # it, which is better than quietly marking it done with nothing to show.
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=result.get("reason") or "No job could be created from this email.",
        )

    # The other copies of this same mail are now this job too - pending or archived alike, so
    # neither list offers Process Anyway on them again.
    now = datetime.now(timezone.utc)
    copies = _copies_of_same_mail(db, row, ("pending", "archived"))
    for r in (row, *copies):
        r.status = "processed"
        r.processed_job_id = job_id
        r.handled_by_id = user.id
        r.handled_at = now
        discard_raw(r)
        r.raw_path = None
    db.commit()
    logger.info("duplicate %s (BL %s) processed into job %s by %s%s",
                row.id, row.bl_number, job_id, user.email,
                f", with {len(copies)} other copy(ies) of the same mail" if copies else "")
    g = db.get(TemplateGroup, row.group_id) if row.group_id else None
    return _out(row, g.name if g else None, g.mode if g else None)
