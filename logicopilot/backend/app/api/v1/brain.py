"""Production Support > Cargora Brain (25 Dec 2026). Support and Super Admin only; reads, and two settings.

  GET  /support/brain/team      everything: what is changed, by field, branch, shipment type, job
  GET  /support/brain/customer  the page to show a customer: no field names, and the accuracy
                                only once the team has switched them on
  GET  /support/brain/job       one job's changed fields
  PUT  /support/brain/settings  one field as the ERP's own / a person's, or the customer page switch
  POST /support/brain/refresh   compare the ERP workbooks already downloaded (no ERP visit)"""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core import cargora_brain as brain
from app.core.deps import get_db, require_role
from app.models.cargora_brain import BrainJobCheck
from app.models.job import Job
from app.models.tenant import Tenant
from app.models.user import SUPER_ADMIN, SUPPORT, User

router = APIRouter(prefix="/support/brain", tags=["support"])
_desk = require_role(SUPER_ADMIN, SUPPORT)
MAX_DAYS = 200


def _tenant(db: Session, tenant_id: str) -> Tenant:
    row = db.get(Tenant, tenant_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Customer not found")
    return row


def _check(date_from: date, date_to: date) -> None:
    if date_to < date_from or (date_to - date_from).days > MAX_DAYS:
        raise HTTPException(status_code=422, detail=f"Choose a period of up to {MAX_DAYS} days.")


@router.get("/customers")
def customers(db: Session = Depends(get_db), _: User = Depends(_desk)) -> list[dict]:
    """Customers with a job in the ERP, the busiest first (the page opens on it)."""
    rows = (db.query(Tenant.id, Tenant.name).join(Job, Job.tenant_id == Tenant.id)
            .filter(Job.gk2_status == "submitted").group_by(Tenant.id, Tenant.name)
            .order_by(func.count(Job.id).desc(), Tenant.name))
    return [{"id": i, "name": n} for i, n in rows]


@router.get("/team")
def team(tenant_id: str, date_from: date, date_to: date, stream: str = "", branch: str = "", importer: str = "",
         db: Session = Depends(get_db), _: User = Depends(_desk)) -> dict:
    tenant = _tenant(db, tenant_id)
    _check(date_from, date_to)
    branches = sorted(b for (b,) in db.query(BrainJobCheck.branch).filter(BrainJobCheck.tenant_id == tenant_id).distinct() if b)
    return {"customer": tenant.name, "show_erp": bool(brain.setting(db, tenant_id).show_erp), "branches": branches,
            "refreshing": brain.refreshing(), "volume": brain.volume(db, tenant_id, date_from, date_to, stream, branch, importer),
            "after": brain.after_erp(db, tenant_id, date_from, date_to, stream, branch, importer)}


@router.get("/customer")
def customer(tenant_id: str, date_from: date, date_to: date, stream: str = "", importer: str = "",
             db: Session = Depends(get_db), _: User = Depends(_desk)) -> dict:
    tenant = _tenant(db, tenant_id)
    _check(date_from, date_to)
    out = {"customer": tenant.name, "volume": brain.volume(db, tenant_id, date_from, date_to, stream, "", importer), "after": None}
    if brain.setting(db, tenant_id).show_erp:
        after = brain.after_erp(db, tenant_id, date_from, date_to, stream, "", importer)
        out["after"] = {k: after[k] for k in ("total", "weeks", "streams")}
        out["after"]["jobs"] = [{k: j[k] for k in ("erp_job_no", "importer", "stream", "values", "changed", "changed_pct")}
                                for j in after["jobs"]]
    return out


@router.get("/job")
def job(tenant_id: str, job_id: str, db: Session = Depends(get_db), _: User = Depends(_desk)) -> list[dict]:
    """The team page: one job's changed fields, Cargora's value and the ERP's."""
    out = brain.job_changes(db, tenant_id, job_id)
    if out is None:
        raise HTTPException(status_code=404, detail="This job is not compared yet")
    return out


class SettingIn(BaseModel):
    tenant_id: str
    field: str | None = None
    erp_own: bool | None = None
    show_erp: bool | None = None


@router.put("/settings")
def save_setting(payload: SettingIn, db: Session = Depends(get_db), user: User = Depends(_desk)) -> dict:
    _tenant(db, payload.tenant_id)
    row = brain.setting(db, payload.tenant_id)
    if payload.field and payload.erp_own is not None:
        row.erp_own = {**(row.erp_own or {}), payload.field[:255]: payload.erp_own}
    if payload.show_erp is not None:
        row.show_erp = payload.show_erp
    row.changed_by = (user.full_name or user.email or "")[:255]
    db.add(row)
    db.commit()
    return {"erp_own": row.erp_own, "show_erp": row.show_erp}


@router.post("/refresh")
def refresh(_: User = Depends(_desk)) -> dict:
    return {"started": brain.start_refresh()}
