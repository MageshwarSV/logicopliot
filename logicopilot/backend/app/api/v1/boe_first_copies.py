"""Super Admin > BoE first copy -> Bond Documents (app/core/boe_first_copy.py). Rides on OOC Copy Automation's own
mailbox reading; nothing here sends a mail or touches Mail intake.

GET  /ooc-copies/first-copies                       every first copy read: the BE values, the job, what was
                                                    (watch: would be) filled, status and why.
GET  /ooc-copies/first-copies/mailboxes             the OOC mailboxes and whether each reads first copies.
PUT  /ooc-copies/first-copies/mailboxes/{id}        {"mode": "off" | "watch" | "on"} for one mailbox.
POST /ooc-copies/first-copies/{id}/recheck          match one copy again now with the ERP's values.
POST /ooc-copies/first-copies/try                   a first copy tried by hand (its subject; the file only gives the port): match; "apply"
                                                    fills the pack. The PDF itself is not read.
"""
from datetime import datetime

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core import boe_first_copy as bfc
from app.core.deps import get_db, require_role
from app.models.boe_first_copy import FIRST_COPY_MODES, BoeFirstCopy
from app.models.job import Job
from app.models.ooc_copies import OocMailbox
from app.models.tenant import Tenant
from app.models.user import SUPER_ADMIN, User

router = APIRouter(prefix="/ooc-copies/first-copies", tags=["boe first copy"])


def _iso(t: datetime | None) -> str | None:
    return t.isoformat() if t else None


def _row_out(r: BoeFirstCopy) -> dict:
    return {"id": r.id, "tenant_id": r.tenant_id, "mailbox_id": r.mailbox_id, "subject": r.subject,
            "received_at": _iso(r.received_at), "be_no": r.be_no, "be_date": r.be_date, "be_type": r.be_type,
            "port_code": r.port_code, "pdf_name": r.pdf_name, "importer_name": r.importer_name, "read": r.read or {},
            "job_id": r.job_id, "job_reference": r.job_reference, "erp_job_no": r.erp_job_no,
            "matched_by": r.matched_by, "warehouse_code": r.warehouse_code, "status": r.status, "reason": r.reason,
            "filled": r.filled or {}, "kept": r.kept or {}, "mode": r.mode,
            "created_at": _iso(r.created_at), "last_checked_at": _iso(r.last_checked_at)}


@router.get("")
def list_first_copies(mailbox_id: str | None = None, status_: str | None = Query(default=None, alias="status"),
                      limit: int = Query(default=200, ge=1, le=1000), db: Session = Depends(get_db),
                      _: User = Depends(require_role(SUPER_ADMIN))) -> list[dict]:
    q = db.query(BoeFirstCopy)
    if mailbox_id:
        q = q.filter(BoeFirstCopy.mailbox_id == mailbox_id)
    if status_:
        q = q.filter(BoeFirstCopy.status == status_)
    return [_row_out(r) for r in q.order_by(BoeFirstCopy.created_at.desc()).limit(limit).all()]


def _mailbox_out(db: Session, m: OocMailbox) -> dict:
    tenant = db.get(Tenant, m.tenant_id)
    counts = dict(db.query(BoeFirstCopy.status, func.count(BoeFirstCopy.id)).filter(BoeFirstCopy.mailbox_id == m.id)
                  .group_by(BoeFirstCopy.status).all())
    return {"id": m.id, "email": m.email, "name": m.name, "tenant_id": m.tenant_id, "tenant": tenant.name if tenant else "",
            "mode": m.mode, "first_copy_mode": m.first_copy_mode or "off", "last_check_at": _iso(m.last_check_at),
            "counts": counts}


@router.get("/mailboxes")
def list_mailboxes(db: Session = Depends(get_db), _: User = Depends(require_role(SUPER_ADMIN))) -> list[dict]:
    return [_mailbox_out(db, m) for m in db.query(OocMailbox).filter(OocMailbox.copy_kind == "ooc").order_by(OocMailbox.email).all()]


class ModeIn(BaseModel):
    mode: str


@router.put("/mailboxes/{mailbox_id}")
def set_mode(mailbox_id: str, body: ModeIn, db: Session = Depends(get_db),
             user: User = Depends(require_role(SUPER_ADMIN))) -> dict:
    """First copies are read only from mails that arrive after this (where the mailbox's reading has got to);
    the OOC mode (watch / test / on / paused) is not changed."""
    m = db.get(OocMailbox, mailbox_id)
    if m is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Mailbox not found")
    if body.mode not in FIRST_COPY_MODES:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Mode must be off, watch or on")
    m.first_copy_mode = body.mode
    db.commit()
    return _mailbox_out(db, m)


@router.post("/{row_id}/recheck")
def recheck(row_id: str, db: Session = Depends(get_db), _: User = Depends(require_role(SUPER_ADMIN))) -> dict:
    r = db.get(BoeFirstCopy, row_id)
    if r is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    if not r.read:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No BE number was found in this mail.")
    m = db.get(OocMailbox, r.mailbox_id)
    mode = (m.first_copy_mode if m is not None else "watch") or "watch"
    return _row_out(bfc.recheck(db, r, "watch" if mode == "off" else mode))


@router.post("/try")
def try_copy(tenant_id: str = Form(...), file: UploadFile | None = File(default=None), subject: str = Form(default=""),
                  job_ref: str = Form(default=""), apply: bool = Form(default=False),
                  db: Session = Depends(get_db), user: User = Depends(require_role(SUPER_ADMIN))) -> dict:
    """job_ref (a job number or ERP job number) checks only that job instead of looking it up."""
    if db.get(Tenant, tenant_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Customer not found")
    name = (file.filename if file is not None else "") or ""
    if not subject.strip():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Give the mail's subject.")
    job = None
    if job_ref.strip():
        from app.core.erp_extension import cargora_job_for

        ref = job_ref.strip()
        job = (db.query(Job).filter(Job.tenant_id == tenant_id, Job.reference == ref).first()
               or cargora_job_for(db, tenant_id, ref.upper()))
        if job is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"No job {ref} for this customer")
    return bfc.try_copy(db, tenant_id, subject=subject, pdf_name=name, job=job, apply=apply,
                       who=user.full_name or user.email or "")
