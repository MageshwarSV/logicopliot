"""Sales > Onboarding - setting up a new customer (app/core/sales_onboarding.py).

For ONE login only: settings.sales_onboarding_owner (roles come later). Everybody else, the Super Admin
included, gets "Not found" from every endpoint except /access, which only says whether to show the menu
item. The ERP password goes in and is stored encrypted; no endpoint ever returns it.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, object_session

from app.core import sales_onboarding as onb, sales_onboarding_erp as erp, sales_onboarding_load as load, sales_onboarding_setup as setup
from app.core.config import get_settings
from app.core.deps import get_db, require_role
from app.core.mail_crypto import encrypt_secret
from app.models.job import Job
from app.models.product_master import ProductImport
from app.models.sales import STREAMS, SalesCustomer, SalesLead
from app.models.sales_onboarding import SalesOnboarding
from app.models.template_group import TemplateGroup
from app.models.tenant import Tenant
from app.models.user import SALES, SUPER_ADMIN, User

LIVE = "This customer is live. Nothing can be changed from Onboarding."
IST = ZoneInfo("Asia/Kolkata")
router = APIRouter(prefix="/sales/onboarding", tags=["sales onboarding"])
_team = require_role(SALES, SUPER_ADMIN)


def is_owner(user: User) -> bool:
    owner = (get_settings().sales_onboarding_owner or "").strip().lower()
    return bool(owner) and (user.email or "").strip().lower() == owner


def _owner(user: User = Depends(_team)) -> User:
    if not is_owner(user):
        raise HTTPException(status_code=404, detail="Not found")
    return user


def _row(db: Session, oid: str) -> SalesOnboarding:
    row = db.get(SalesOnboarding, oid)
    if row is None:
        raise HTTPException(status_code=404, detail="No such onboarding")
    return row


def _open_row(db: Session, oid: str) -> SalesOnboarding:
    """The row for a change - refused while a live customer is picked (look only)."""
    row = _row(db, oid)
    if onb.read_only(db, row):
        raise HTTPException(status_code=409, detail=LIVE)
    return row


def _out(row: SalesOnboarding) -> dict:
    db = object_session(row)
    steps = []
    for s in row.steps or []:
        title, todo = onb.TITLES.get(s["key"], (s["key"], ""))
        steps.append({**s, "title": title, "todo": todo, "can_confirm": s["key"] in onb.CONFIRM_STEPS,
                      "confirmed": (row.confirmed or {}).get(s["key"])})
    needed = [s for s in steps if s["status"] != onb.NOT_NEEDED]
    return {"id": row.id, "lead_id": row.lead_id, "company": row.company, "erp": row.erp, "streams": onb.streams_of(db, row),
            "tenant_id": row.tenant_id, "nda_signed_on": row.nda_signed_on.isoformat() if row.nda_signed_on else None,
            "erp_url": row.erp_url, "erp_username": row.erp_username, "has_password": bool(row.erp_password_encrypted),
            "account_in_use": onb.in_use(db, row.tenant_id), "read_only": onb.read_only(db, row),
            "live_customer": None if row.tenant_id else onb.live_customer_named(db, row.company),
            "erp_branches": row.erp_branches or [], "branch_read": erp.status_of(row),
            "steps": steps, "ready": sum(s["status"] == onb.READY for s in needed), "total": len(needed),
            "checked_at": row.checked_at.isoformat() if row.checked_at else None}


class StartIn(BaseModel):
    lead_id: str


class EditIn(BaseModel):
    erp: str | None = Field(default=None, max_length=100)
    streams: list[str] | None = None
    tenant_id: str | None = None
    nda_signed_on: date | None = None


class LoginIn(BaseModel):
    url: str = Field(min_length=8, max_length=1000)
    username: str = Field(min_length=1, max_length=255)
    password: str = Field(default="", max_length=500)      # blank keeps the saved one


class SetupIn(BaseModel):
    name: str = Field(default="", max_length=200)          # the new account's name; ignored when one is linked
    templates: dict[str, str] = {}                         # shipment type -> the template to copy


class ConfirmIn(BaseModel):
    done: bool
    signed_on: date | None = None          # the NDA only: the day it was signed, asked every time


def _not_future(d: date | None) -> None:
    if d is not None and d > datetime.now(IST).date():
        raise HTTPException(status_code=400, detail="The NDA date cannot be after today.")


@router.get("/access")
def access(user: User = Depends(_team)) -> dict:
    return {"allowed": is_owner(user)}


@router.get("")
def list_all(db: Session = Depends(get_db), _: User = Depends(_owner)) -> dict:
    rows = db.query(SalesOnboarding).order_by(SalesOnboarding.created_at.desc()).all()
    live = {t for (t,) in db.query(Job.tenant_id).distinct()}          # already runs jobs (onb.in_use, for all at once)
    return {"rows": [_out(r) for r in rows],
            "tenants": [{"id": t.id, "name": t.name, "live": t.id in live} for t in db.query(Tenant).order_by(Tenant.name).all()]}


@router.post("")
def start(payload: StartIn, db: Session = Depends(get_db), user: User = Depends(_owner)) -> dict:
    lead = db.get(SalesLead, payload.lead_id)
    if lead is None:
        raise HTTPException(status_code=404, detail="No such lead")
    if db.query(SalesOnboarding.id).filter(SalesOnboarding.lead_id == lead.id).first():
        raise HTTPException(status_code=409, detail=f"{lead.company} is already on this page.")
    c = db.query(SalesCustomer).filter(SalesCustomer.lead_id == lead.id).first()
    streams = (c.streams if c else None) or []
    row = SalesOnboarding(lead_id=lead.id, company=lead.company, erp=(c.erp if c else "") or lead.erp or "",
                          streams=[s for s in streams if s in STREAMS], tenant_id=c.tenant_id if c else None,
                          confirmed={}, steps=[], created_by_name=user.full_name or user.email)
    db.add(row)
    onb.run(db, row)
    db.commit()
    return _out(row)


@router.patch("/{oid}")
def edit(oid: str, payload: EditIn, db: Session = Depends(get_db), _: User = Depends(_owner)) -> dict:
    row = _row(db, oid)
    data = payload.model_dump(exclude_unset=True)
    if set(data) - {"tenant_id"} and (onb.read_only(db, row) or onb.read_only(db, row, data.get("tenant_id"))):
        raise HTTPException(status_code=409, detail=LIVE)
    if "nda_signed_on" in data:
        _not_future(data["nda_signed_on"])
        if data["nda_signed_on"] is None and row.erp_password_encrypted:
            raise HTTPException(status_code=400, detail="Remove the ERP login first: it is kept only under a signed NDA.")
        if data["nda_signed_on"] is None:
            row.confirmed = {k: v for k, v in (row.confirmed or {}).items() if k != "nda"}
        row.nda_signed_on = data["nda_signed_on"]
    if data.get("streams") is not None:
        if any(s not in STREAMS for s in data["streams"]):
            raise HTTPException(status_code=400, detail="Unknown shipment type.")
        row.streams = data["streams"]
    if data.get("erp") is not None:
        row.erp = data["erp"].strip()
    if "tenant_id" in data:
        tid = data["tenant_id"] or None
        if tid and db.get(Tenant, tid) is None:
            raise HTTPException(status_code=404, detail="No such customer account")
        if tid != row.tenant_id:
            # the rest was confirmed for the other account, not for this one
            row.confirmed = {k: v for k, v in (row.confirmed or {}).items() if k == "nda"}
        row.tenant_id = tid
        if tid and not row.streams and not onb.read_only(db, row):      # nothing ticked yet: the types the account already has live
            live = {m for (m,) in db.query(TemplateGroup.mode).filter(TemplateGroup.tenant_id == tid, TemplateGroup.status == "approved")}
            row.streams = [s for s in STREAMS if s in live]
    onb.run(db, row)
    db.commit()
    return _out(row)


@router.put("/{oid}/login")
def save_login(oid: str, payload: LoginIn, db: Session = Depends(get_db), _: User = Depends(_owner)) -> dict:
    row = _open_row(db, oid)
    if row.nda_signed_on is None:
        raise HTTPException(status_code=400, detail="Enter the NDA date first.")
    url = payload.url.strip()
    if not url.lower().startswith("https://"):
        raise HTTPException(status_code=400, detail="The ERP address must start with https://")
    if not payload.password and not row.erp_password_encrypted:
        raise HTTPException(status_code=400, detail="Enter the password.")
    row.erp_url, row.erp_username = url, payload.username.strip()
    row.branch_read = {}                                   # a read with the old login says nothing about this one
    if payload.password:
        row.erp_password_encrypted = encrypt_secret(payload.password)
    onb.run(db, row)
    db.commit()
    return _out(row)


@router.delete("/{oid}/login")
def remove_login(oid: str, db: Session = Depends(get_db), _: User = Depends(_owner)) -> dict:
    row = _open_row(db, oid)
    row.erp_username, row.erp_password_encrypted, row.branch_read = "", None, {}
    onb.run(db, row)
    db.commit()
    return _out(row)


@router.get("/{oid}")
def one(oid: str, db: Session = Depends(get_db), _: User = Depends(_owner)) -> dict:
    return _out(_row(db, oid))


# ---------------------------------------------------------------- stage 1: what a first ERP entry needs

MAX_FILE = 25 * 1024 * 1024


class BranchesIn(BaseModel):
    branches: list[str] = Field(max_length=200)


def _load_row(db: Session, oid: str) -> SalesOnboarding:
    """The row for loading the customer's data: open, under a signed NDA, with an account to load into."""
    row = _open_row(db, oid)
    if row.nda_signed_on is None:
        raise HTTPException(status_code=400, detail="Enter the NDA date first.")
    if row.tenant_id is None:
        raise HTTPException(status_code=409, detail="Create the Cargora account first.")
    return row


def _read(file: UploadFile) -> bytes:
    data = file.file.read(MAX_FILE + 1)
    if len(data) > MAX_FILE:
        raise HTTPException(status_code=413, detail="That file is too big (25 MB at most).")
    return data


def _done(db: Session, row: SalesOnboarding, result: dict) -> dict:
    db.flush()
    onb.run(db, row)
    db.commit()
    return {"onboarding": _out(row), "result": result}


@router.post("/{oid}/branches/read")
def read_branches(oid: str, db: Session = Depends(get_db), _: User = Depends(_owner)) -> dict:
    """Ask the ERP server to read the branch list with this customer's own login (read only)."""
    row = _open_row(db, oid)
    if row.nda_signed_on is None or not (row.erp_url and row.erp_username and row.erp_password_encrypted):
        raise HTTPException(status_code=400, detail="Save the ERP login first.")
    if erp.status_of(row).get("status") not in erp.BUSY:
        erp.request(row)
        db.commit()
    return _out(row)


@router.put("/{oid}/branches")
def type_branches(oid: str, payload: BranchesIn, db: Session = Depends(get_db), _: User = Depends(_owner)) -> dict:
    row = _open_row(db, oid)
    load.put_branches(db, row, erp.clean(payload.branches))
    row.branch_read = {}
    db.flush()
    onb.run(db, row)
    db.commit()
    return _out(row)


@router.post("/{oid}/parties")
def upload_parties(oid: str, file: UploadFile = File(...), db: Session = Depends(get_db), _: User = Depends(_owner)) -> dict:
    row = _load_row(db, oid)
    return _done(db, row, load.load_parties(db, row, _read(file), file.filename or ""))


@router.post("/{oid}/job-report")
def upload_job_report(oid: str, file: UploadFile = File(...), db: Session = Depends(get_db), _: User = Depends(_owner)) -> dict:
    row = _load_row(db, oid)
    return _done(db, row, load.load_job_report(db, row, _read(file), file.filename or ""))


@router.post("/{oid}/codes")
def fill_codes(oid: str, db: Session = Depends(get_db), _: User = Depends(_owner)) -> dict:
    row = _load_row(db, oid)
    return _done(db, row, load.fill_codes(db, row))


def _import_of(db: Session, row: SalesOnboarding, iid: str) -> ProductImport:
    imp = db.get(ProductImport, iid)
    if imp is None or imp.tenant_id != row.tenant_id:
        raise HTTPException(status_code=404, detail="No such upload")
    return imp


def _import_out(imp: ProductImport) -> dict:
    from app.core import product_import as pi

    names = dict(pi.FIELDS)
    return {"id": imp.id, "file_name": imp.file_name, "status": imp.status, "counts": imp.counts or {}, "error": imp.error,
            "columns": [{"field": names.get(k, k), "heading": h} for k, h in (imp.mapping or {}).items()]}


@router.post("/{oid}/products")
def upload_products(oid: str, file: UploadFile = File(...), db: Session = Depends(get_db), user: User = Depends(_owner)) -> dict:
    """The Item Report: kept, its columns recognised, and counted. Nothing is loaded until /apply."""
    from app.api.v1.product_master import PreviewIn, new_upload, run_preview

    row = _load_row(db, oid)
    imp = new_upload(db, row.tenant_id, file, user.full_name or user.email)
    run_preview(db, imp, PreviewIn(mapping=imp.mapping or {}))
    return _import_out(imp)


@router.get("/{oid}/products/{iid}")
def product_upload(oid: str, iid: str, db: Session = Depends(get_db), _: User = Depends(_owner)) -> dict:
    return _import_out(_import_of(db, _row(db, oid), iid))


@router.post("/{oid}/products/{iid}/apply")
def apply_products(oid: str, iid: str, db: Session = Depends(get_db), user: User = Depends(_owner)) -> dict:
    from app.api.v1.product_master import run_apply

    imp = _import_of(db, _load_row(db, oid), iid)
    run_apply(db, imp, user.full_name or user.email)
    return _import_out(imp)


@router.get("/{oid}/setup")
def setup_choices(oid: str, db: Session = Depends(get_db), _: User = Depends(_owner)) -> dict:
    return {"sources": setup.sources(db, _row(db, oid))}


@router.post("/{oid}/setup")
def run_setup(oid: str, payload: SetupIn, db: Session = Depends(get_db), user: User = Depends(_owner)) -> dict:
    """Create the Cargora account (when none is linked) and copy the templates, as drafts."""
    row = _open_row(db, oid)
    setup.set_up(db, row, payload.name, payload.templates, user)
    row = _row(db, oid)
    onb.run(db, row)
    db.commit()
    return _out(row)


@router.put("/{oid}/confirm/{key}")
def confirm(oid: str, key: str, payload: ConfirmIn, db: Session = Depends(get_db), user: User = Depends(_owner)) -> dict:
    row = _open_row(db, oid)
    if key not in onb.CONFIRM_STEPS:
        raise HTTPException(status_code=400, detail="This step is checked by the system.")
    if key == "nda":
        if payload.done:
            if payload.signed_on is None:
                raise HTTPException(status_code=400, detail="Enter the date the NDA was signed.")
            _not_future(payload.signed_on)
            row.nda_signed_on = payload.signed_on
        elif row.erp_password_encrypted:
            raise HTTPException(status_code=400, detail="Remove the ERP login first: it is kept only under a signed NDA.")
        else:
            row.nda_signed_on = None
    done = dict(row.confirmed or {})
    if payload.done:
        done[key] = {"at": datetime.now(timezone.utc).isoformat(), "by": user.full_name or user.email}
    else:
        done.pop(key, None)
    row.confirmed = done
    onb.run(db, row)
    db.commit()
    return _out(row)


@router.post("/{oid}/check")
def run_check(oid: str, db: Session = Depends(get_db), _: User = Depends(_owner)) -> dict:
    row = _row(db, oid)
    onb.run(db, row)
    db.commit()
    return _out(row)
