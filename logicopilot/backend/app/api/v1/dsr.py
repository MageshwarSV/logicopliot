"""DSR - Daily Status Report (app/core/dsr.py, dsr_mail.py). Tenant Admin, their own company only.

  GET    /dsr                 the company's DSRs, the layouts a new one can start from, the mailboxes, the last reads
  POST   /dsr                 make one
  GET    /dsr/{id}            one DSR: settings, every sheet as it stands now, typed values, counts, mail log
  PUT    /dsr/{id}            save its settings
  DELETE /dsr/{id}            remove it with its typed values (the mail log stays)
  PUT    /dsr/{id}/cell       type one value on one job's row ("" gives it back to what is read)
  GET    /dsr/{id}/excel      the workbook (.xlsx) as it stands now
  POST   /dsr/{id}/read-now   ask the ERP server to read its open jobs now (read only)
  POST   /dsr/{id}/send       send it now; {"hold": why} when the ERP values are old - sent then only with "anyway"
"""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core import dsr, dsr_formats, dsr_mail
from app.core.deps import get_db, require_role
from app.models.user import TENANT_ADMIN, User

router = APIRouter(prefix="/dsr", tags=["dsr"])
_who = require_role(TENANT_ADMIN)


class ColumnIn(BaseModel):
    key: str = Field(min_length=1, max_length=60)
    label: str = Field(min_length=1, max_length=120)
    value: str = ""


class SheetIn(BaseModel):
    name: str
    importer_contains: list[str] = []
    also_contains: list[str] = []
    not_contains: list[str] = []
    consignee: str = ""
    department: str = ""
    delivery_place: str = ""
    extra: list[str] = []
    columns: list[ColumnIn] = []
    every_job: bool = False


class ProfileIn(BaseModel):
    name: str
    enabled: bool = False
    run_time: str = "22:00"
    match_by: Literal["customer", "importer", "quotation"] = "customer"
    customer: str
    stream: str = "Sea Import"
    branches: list[str] = []
    jobs_from: str | None = None
    cleared_from: str | None = None
    format: str = "jusda"
    columns: list[ColumnIn] = []
    cleared_columns: list[ColumnIn] = []
    sheets: list[SheetIn] = []
    cleared_sheet: str = "CLEARED"
    mail_mode: Literal["off", "review", "auto"] = "off"
    mailbox_id: str = ""
    mail_to: str = ""
    mail_cc: str = ""
    send_time: str = "09:00"
    send_days: list[int] = [0, 1, 2, 3, 4, 5]
    mail_subject: str = Field(default="", max_length=300)
    mail_body: str = Field(default="", max_length=5000)
    hold_after_hours: int = Field(default=24, ge=1, le=168)
    mail_search: Literal["off", "free", "ai"] = "off"


class CellIn(BaseModel):
    job: str
    column: str
    value: str = Field(default="", max_length=2000)


class SendIn(BaseModel):
    anyway: bool = False


def _tenant(user: User) -> str:
    if not user.tenant_id:
        raise HTTPException(status_code=400, detail="Your user has no company")
    return user.tenant_id


def _one(db: Session, user: User, profile_id: str):
    p = dsr.get_profile(db, _tenant(user), profile_id)
    if p is None:
        raise HTTPException(status_code=404, detail="DSR not found")
    return p


def _bad(text: str) -> HTTPException:
    return HTTPException(status_code=400, detail=text)


def _columns(cols: list[dict]) -> list[dict]:
    keys = [c["key"].strip() for c in cols]
    if len(set(keys)) != len(keys):
        raise _bad("A column is there twice.")
    return [{"key": c["key"].strip(), "label": c["label"], **({"value": c["value"].strip()} if c["value"].strip() else {})}
            for c in cols]


def _checked(db: Session, tid: str, body: ProfileIn, but: str = "") -> dict:
    """The settings as they are saved, or a 400 / 409 that says what to change."""
    from app.core.ooc_copies import recipients_ok

    why = dsr.valid_run_time(body.run_time)
    if why:
        raise _bad(why)
    if not body.name.strip() or not body.customer.strip():
        raise _bad("Give the DSR a name and the ERP customer.")
    if not [s for s in body.sheets if not s.every_job]:
        raise _bad("Add at least one sheet.")
    if body.format not in dsr_formats.FORMATS:
        raise _bad("Unknown layout.")
    names = [s.name.strip().lower() for s in body.sheets] + ([body.cleared_sheet.strip().lower()] if body.cleared_sheet.strip() else [])
    if any(not n for n in names) or len(set(names)) != len(names):
        raise _bad("Every sheet needs its own name (and not the cleared sheet's).")
    data = body.model_dump()
    data["name"], data["customer"] = body.name.strip(), body.customer.strip()
    data["cleared_sheet"] = body.cleared_sheet.strip()
    data["branches"] = [b.strip().upper() for b in body.branches if b.strip()]
    data["columns"], data["cleared_columns"] = _columns(data["columns"]), _columns(data["cleared_columns"])
    if not data["columns"]:
        data["columns"] = dsr_formats.FORMATS[body.format]["columns"]
    for s in data["sheets"]:
        s["columns"] = _columns(s["columns"])
    data["sheets"] = [{k: v for k, v in s.items() if v not in ("", [], False)} | {"name": s["name"].strip()} for s in data["sheets"]]
    if not dsr.RUN_TIME.match(body.send_time):
        raise _bad("Send time must be HH:MM (24-hour, India time).")
    data["send_days"] = sorted({d for d in body.send_days if 0 <= d <= 6})
    for key, label in (("mail_to", "To"), ("mail_cc", "CC")):
        good, bad = recipients_ok(data[key].replace("\n", ","))
        if bad:
            raise _bad(f"Not an email address in {label}: {', '.join(bad[:3])}")
        data[key] = ", ".join(good)
    if dsr_mail.NEVER in f"{body.mail_subject} {body.mail_body}".lower():
        raise _bad("The customer reads this mail: do not name Cargora in it.")
    if body.mailbox_id and body.mailbox_id not in {m.id for m in dsr_mail.mailboxes(db, tid)}:
        raise _bad("Choose one of your own mailboxes to send from.")
    if body.mail_mode != "off" and not (data["mail_to"] and body.mailbox_id and data["send_days"]):
        raise _bad("To switch the mail on, set To, the mailbox it goes from and at least one day.")
    other = dsr.same_jobs(db, tid, data, but)
    if other:
        raise HTTPException(status_code=409, detail=f'"{other}" is already the DSR of this customer at this branch.')
    return data


def _save(db: Session, tid: str, body: ProfileIn, user: User, p=None) -> dict:
    data = _checked(db, tid, body, p.id if p is not None else "")
    try:
        p = dsr.save_profile(db, tid, data, by=user.email or "", p=p)
    except ValueError:
        db.rollback()
        raise _bad("Dates must be YYYY-MM-DD.")
    return {"profile": dsr.profile_out(p)}


@router.get("")
def list_dsrs(db: Session = Depends(get_db), user: User = Depends(_who)) -> dict:
    tid = _tenant(user)
    return {"profiles": [dsr.profile_out(p) for p in dsr.profiles(db, tid)],
            "formats": [{"key": k, "label": f["label"], "start": dsr_formats.start(k)} for k, f in dsr_formats.FORMATS.items()],
            "sources": dsr_formats.SOURCES, "mail_defaults": {"subject": dsr_mail.SUBJECT, "body": dsr_mail.BODY},
            "mailboxes": [{"id": m.id, "email": m.email} for m in dsr_mail.mailboxes(db, tid)], "runs": dsr.runs(db, tid)}


@router.post("")
def make_dsr(body: ProfileIn, db: Session = Depends(get_db), user: User = Depends(_who)) -> dict:
    return _save(db, _tenant(user), body, user)


@router.get("/{profile_id}")
def get_dsr(profile_id: str, db: Session = Depends(get_db), user: User = Depends(_who)) -> dict:
    p = _one(db, user, profile_id)
    built = dsr.build(db, p)
    live = [j for j in built["jobs"] if not j["cleared"]]
    return {"profile": dsr.profile_out(p), "sheets": built["sheets"], "typed": built["typed"], "jobs": built["jobs"],
            "editable": sorted(dsr.editable_keys(p)), "live": len(live), "cleared": len(built["jobs"]) - len(live),
            "read": sum(1 for j in live if j["read_at"]), "failed": sum(1 for j in live if j["read_error"]),
            "mail_log": dsr_mail.log(db, p), "mail_not_ready": dsr_mail.not_ready(db, p)}


@router.put("/{profile_id}")
def save_dsr(profile_id: str, body: ProfileIn, db: Session = Depends(get_db), user: User = Depends(_who)) -> dict:
    return _save(db, _tenant(user), body, user, _one(db, user, profile_id))


@router.delete("/{profile_id}")
def delete_dsr(profile_id: str, db: Session = Depends(get_db), user: User = Depends(_who)) -> dict:
    dsr.delete_profile(db, _one(db, user, profile_id))
    return {"ok": True}


@router.put("/{profile_id}/cell")
def type_cell(profile_id: str, body: CellIn, db: Session = Depends(get_db), user: User = Depends(_who)) -> dict:
    p = _one(db, user, profile_id)
    if body.column not in dsr.editable_keys(p):
        raise _bad("This column cannot be typed in.")
    if not dsr.scope_rows(db, p, nos=[body.job]):
        raise HTTPException(status_code=404, detail="This job is not on this DSR.")
    dsr.type_cell(db, p, body.job, body.column, body.value, by=user.full_name or user.email or "")
    return {"ok": True}


@router.post("/{profile_id}/read-now")
def read_now(profile_id: str, db: Session = Depends(get_db), user: User = Depends(_who)) -> dict:
    p = _one(db, user, profile_id)
    out = dsr.request(db, tenant_id=p.tenant_id, by=user.email or "", profile_id=p.id)
    if out.get("error"):
        raise HTTPException(status_code=409, detail=out["error"])
    return out


@router.post("/{profile_id}/send")
def send(profile_id: str, body: SendIn, db: Session = Depends(get_db), user: User = Depends(_who)) -> dict:
    out = dsr_mail.send_now(db, _one(db, user, profile_id), by=user.full_name or user.email or "", anyway=body.anyway)
    if out.get("error"):
        raise _bad(out["error"])
    if out.get("hold"):
        return {"status": "", "hold": out["hold"]}
    return {"status": out["row"].status, "reason": out["row"].reason, "hold": ""}


@router.get("/{profile_id}/excel")
def excel(profile_id: str, db: Session = Depends(get_db), user: User = Depends(_who)) -> Response:
    from urllib.parse import quote

    p = _one(db, user, profile_id)
    name = dsr.file_name(p)
    plain = name.encode("ascii", "replace").decode().replace("?", "_").replace('"', "")
    return Response(content=dsr.to_excel(dsr.build(db, p), dsr_mail.company_name(db, p.tenant_id)),
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f"attachment; filename=\"{plain}\"; filename*=UTF-8''{quote(name)}"})
