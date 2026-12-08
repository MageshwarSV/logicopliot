"""Checklist for approval - app/core/checklist_approval.py.

  GET  /checklist-approval/settings          the company mailbox, CC, the common mail (Tenant Admin, Manager reads)
  PUT  /checklist-approval/settings          save (Tenant Admin); a blank password keeps the saved one
  POST /checklist-approval/settings/test     {to} - a test mail with sample values
  GET  /checklist-approval/contacts          approval contacts
  POST /checklist-approval/contacts          add / change one {id?, client, branch, stream, to, cc}
  DELETE /checklist-approval/contacts/{id}
  POST /checklist-approval/contacts/upload   Excel / CSV: Client, Branch, Shipment type, To, CC
  GET  /checklist-approval/preview           ?job_id= | ?erp_job_no= - To / CC / subject Send would use
  POST /checklist-approval/send              multipart: job_id | erp_job_no, file (PDF), to?, cc?, remember?
  GET  /checklist-approval/sends             the mails sent
  GET  /checklist-approval/report            ?date_from&date_to - the 10-minute report
"""
from __future__ import annotations

from datetime import date, timedelta

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core import checklist_approval as core
from app.core.deps import get_db, require_role
from app.models.user import MANAGER, OPERATOR, TENANT_ADMIN, User

router = APIRouter(prefix="/checklist-approval", tags=["checklist approval"])
_admin = require_role(TENANT_ADMIN)
_lead = require_role(TENANT_ADMIN, MANAGER)
_sender = require_role(TENANT_ADMIN, MANAGER, OPERATOR)
MAX_PDF = 15 * 1024 * 1024


class SettingsIn(BaseModel):
    enabled: bool | None = None
    from_email: str | None = None
    from_name: str | None = None
    smtp_host: str | None = None
    smtp_port: int | None = None
    imap_host: str | None = None
    imap_port: int | None = None
    username: str | None = None
    password: str | None = None
    cc_default: list[str] | str | None = None
    cc_by_branch: dict[str, list[str] | str] | None = None
    subject_template: str | None = None
    body_template: str | None = None


class TestIn(BaseModel):
    to: str


class ContactIn(BaseModel):
    id: str | None = None
    client: str = ""
    branch: str = ""
    stream: str = ""
    to: list[str] | str = []
    cc: list[str] | str = []


def _bad(e: ValueError):
    raise HTTPException(status_code=400, detail=str(e))


@router.get("/settings")
def get_settings(db: Session = Depends(get_db), user: User = Depends(_lead)) -> dict:
    return core.settings_out(core.get_settings_row(db, user.tenant_id))


@router.put("/settings")
def put_settings(body: SettingsIn, db: Session = Depends(get_db), user: User = Depends(_admin)) -> dict:
    try:
        return core.save_settings(db, user.tenant_id, body.model_dump(exclude_none=True))
    except ValueError as e:
        db.rollback()
        _bad(e)


@router.post("/settings/test")
def test_settings(body: TestIn, db: Session = Depends(get_db), user: User = Depends(_admin)) -> dict:
    try:
        return core.test_mail(db, user.tenant_id, body.to)
    except ValueError as e:
        _bad(e)


@router.get("/contacts")
def list_contacts(db: Session = Depends(get_db), user: User = Depends(_lead)) -> dict:
    from app.models.checklist_approval import ApprovalContact

    rows = db.query(ApprovalContact).filter(ApprovalContact.tenant_id == user.tenant_id).all()
    rows.sort(key=lambda c: (c.client.casefold() or "~", c.branch, c.stream))
    return {"contacts": [core.contact_out(c) for c in rows]}


@router.post("/contacts")
def put_contact(body: ContactIn, db: Session = Depends(get_db), user: User = Depends(_lead)) -> dict:
    try:
        c = core.save_contact(db, user.tenant_id, client=body.client, branch=body.branch, stream=body.stream,
                              to=body.to, cc=body.cc, source="admin", user_id=user.id, contact_id=body.id)
        db.commit()
        return core.contact_out(c)
    except ValueError as e:
        db.rollback()
        _bad(e)


@router.delete("/contacts/{contact_id}")
def delete_contact(contact_id: str, db: Session = Depends(get_db), user: User = Depends(_lead)) -> dict:
    from app.models.checklist_approval import ApprovalContact

    c = db.get(ApprovalContact, contact_id)
    if c is None or c.tenant_id != user.tenant_id:
        raise HTTPException(status_code=404, detail="No such contact")
    db.delete(c)
    db.commit()
    return {"deleted": contact_id}


@router.post("/contacts/upload")
async def upload_contacts(file: UploadFile = File(...), db: Session = Depends(get_db), user: User = Depends(_lead)) -> dict:
    content = await file.read()
    try:
        rows = core.read_contacts_file(content, file.filename or "")
    except ValueError as e:
        _bad(e)
    except Exception:  # noqa: BLE001
        raise HTTPException(status_code=400, detail="Could not read the file - use .xlsx or .csv")
    saved, problems = 0, []
    for i, r in enumerate(rows, start=2):
        try:
            core.save_contact(db, user.tenant_id, client=r["client"], branch=r["branch"], stream=r["stream"],
                              to=r["to"], cc=r["cc"], source="excel", user_id=user.id)
            saved += 1
        except ValueError as e:
            problems.append(f"Row {i}: {e}")
    db.commit()
    return {"saved": saved, "problems": problems[:50]}


@router.get("/preview")
def preview(job_id: str = "", erp_job_no: str = "", db: Session = Depends(get_db), user: User = Depends(_sender)) -> dict:
    if not job_id and not erp_job_no:
        raise HTTPException(status_code=400, detail="Give job_id or erp_job_no")
    return core.preview(db, user.tenant_id, job_id=job_id, erp_job_no=erp_job_no)


@router.post("/send")
async def send(job_id: str = Form(""), erp_job_no: str = Form(""), to: str = Form(""), cc: str = Form(""),
               remember: bool = Form(False), file: UploadFile = File(...), db: Session = Depends(get_db),
               user: User = Depends(_sender)) -> dict:
    pdf = await file.read()
    if len(pdf) > MAX_PDF:
        raise HTTPException(status_code=400, detail="The PDF is larger than 15 MB")
    try:
        return core.send(db, user, job_id=job_id, erp_job_no=erp_job_no, pdf=pdf, filename=file.filename or "",
                         to=to or None, cc=cc or None, remember=remember)
    except ValueError as e:
        _bad(e)


@router.get("/sends")
def list_sends(db: Session = Depends(get_db), user: User = Depends(_lead)) -> dict:
    return {"sends": core.sends(db, user.tenant_id)}


@router.get("/report")
def report(date_from: date | None = None, date_to: date | None = None, db: Session = Depends(get_db),
           user: User = Depends(_lead)) -> dict:
    hi = date_to or date.today()
    lo = date_from or hi - timedelta(days=6)
    if hi < lo:
        raise HTTPException(status_code=400, detail="'From' must be before 'to'")
    if (hi - lo).days > 92:
        raise HTTPException(status_code=400, detail="Show at most 3 months at a time")
    return core.report(db, user.tenant_id, lo, hi)
