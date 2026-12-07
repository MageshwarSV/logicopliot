"""Cargora ERP extension API (2026-12-07, X0 + X1). Rules: app/core/erp_extension.py.

The extension (logicopilot/erp-extension/), header X-Cargora-Ext-Token (a device token, never a
user session):
  POST /ext/login      email + password -> a device token (the customer must have it switched on)
  GET  /ext/config     what to watch on the ERP pages (Save buttons, job number) for this customer
  POST /ext/observe    a Save seen in the ERP: job number + the job form's fields
  POST /ext/logout     this device's token stops working

SaaS Admin (any customer, ?tenant_id=) / Tenant Admin (own):
  GET  /ext-admin/overview            switch, devices, saves today
  PUT  /ext-admin/enabled             SaaS Admin only: switch the extension on / off for a customer
  POST /ext-admin/devices/{id}/revoke stop one device
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy import func
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core import erp_extension as ex
from app.core.deps import TenantScope, get_db, get_tenant_scope, require_role
from app.core.security import verify_password
from app.models.erp_extension import ExtDevice
from app.models.tenant import Tenant
from app.models.user import GK2, MANAGER, OPERATOR, SUPER_ADMIN, TENANT_ADMIN, User

router = APIRouter(prefix="/ext", tags=["erp extension"])
admin_router = APIRouter(prefix="/ext-admin", tags=["erp extension admin"])
_admin = require_role(TENANT_ADMIN, SUPER_ADMIN)
WORKERS = (OPERATOR, GK2, TENANT_ADMIN, MANAGER)


def _device(x_cargora_ext_token: str = Header(default=""), db: Session = Depends(get_db)) -> ExtDevice:
    d = ex.device_for(db, x_cargora_ext_token)
    if d is None:
        raise HTTPException(status_code=401, detail="Sign in to Cargora again in the extension.")
    return d


class LoginIn(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=1, max_length=255)
    label: str = Field(default="", max_length=120)
    version: str = Field(default="", max_length=20)


@router.post("/login")
def ext_login(body: LoginIn, db: Session = Depends(get_db)) -> dict:
    user = db.query(User).filter(func.lower(User.email) == body.email.strip().lower()).first()
    if user is None or not verify_password(body.password, user.hashed_password) or not user.is_active:
        raise HTTPException(status_code=401, detail="Wrong email or password.")
    if user.role not in WORKERS or not user.tenant_id:
        raise HTTPException(status_code=403, detail="Only a company's users can use the ERP extension.")
    if user.tenant is not None and not user.tenant.is_active:
        raise HTTPException(status_code=403, detail="Your company's account is not active.")
    if not ex.enabled(db, user.tenant_id):
        raise HTTPException(status_code=403, detail="The Cargora ERP extension is not switched on for your company yet.")
    d, token = ex.new_device(db, user, body.label or "Chrome", body.version)
    return {"token": token, "device_id": d.id, "user": d.user_name}


@router.get("/config")
def ext_config(d: ExtDevice = Depends(_device), db: Session = Depends(get_db)) -> dict:
    return ex.config(db, d)


class ObserveIn(BaseModel):
    event: str = Field(default="save", pattern="^(save)$")
    erp_job_no: str | None = Field(default=None, max_length=100)
    page: str = Field(default="", max_length=300)
    fields: dict = Field(default_factory=dict)


@router.post("/observe")
def ext_observe(body: ObserveIn, d: ExtDevice = Depends(_device), db: Session = Depends(get_db)) -> dict:
    return ex.observe(db, d, event=body.event, erp_job_no=body.erp_job_no, page=body.page, fields=body.fields)


class FillResultItem(BaseModel):
    id: str = Field(max_length=36)
    outcome: str = Field(pattern="^(filled|same|different|missing)$")
    existing: str = Field(default="", max_length=200)


class FillResultIn(BaseModel):
    results: list[FillResultItem] = Field(default_factory=list, max_length=50)


@router.get("/tracking/offer")
def ext_tracking_offer(erp_job_no: str = "", d: ExtDevice = Depends(_device), db: Session = Depends(get_db)) -> dict:
    """Container Tracking values still to fill for the job open in the ERP (IGM no. / date / line,
    inward date), with the ERP boxes they go into. Empty when tracking is off for the company."""
    from app.integrations.tracking_host import fill_offer

    no = ex.find_job_no(erp_job_no, {}, [])
    try:
        return {"erp_job_no": no, "items": fill_offer(db, d.tenant_id, no)}
    except Exception:  # noqa: BLE001 - the ERP page must never wait on tracking
        return {"erp_job_no": no, "items": []}


@router.post("/tracking/result")
def ext_tracking_result(body: FillResultIn, d: ExtDevice = Depends(_device)) -> dict:
    """What the extension did with each value: filled (empty box) / same / different (not changed) / missing."""
    from app.integrations.tracking_host import fill_result

    return fill_result(d.tenant_id, [r.model_dump() for r in body.results], d.user_name)


@router.post("/logout")
def ext_logout(d: ExtDevice = Depends(_device), db: Session = Depends(get_db)) -> dict:
    d.revoked = True
    db.commit()
    return {"ok": True}


# ======================================================================== admin

def _tenant(db: Session, scope: TenantScope, requested: str | None) -> Tenant:
    tid = scope.tenant_id if not scope.is_super_admin else (requested or scope.tenant_id)
    t = db.get(Tenant, tid or "")
    if t is None:
        raise HTTPException(status_code=404, detail="Customer not found")
    return t


@admin_router.get("/overview")
def ext_overview(tenant_id: str | None = None, db: Session = Depends(get_db),
                 scope: TenantScope = Depends(get_tenant_scope), _u: User = Depends(_admin)) -> dict:
    t = _tenant(db, scope, tenant_id)
    return {"tenant_id": t.id, "tenant_name": t.name, **ex.overview(db, t.id)}


class EnabledIn(BaseModel):
    tenant_id: str
    enabled: bool


@admin_router.put("/enabled")
def ext_set_enabled(body: EnabledIn, db: Session = Depends(get_db), scope: TenantScope = Depends(get_tenant_scope),
                    user: User = Depends(_admin)) -> dict:
    if user.role != SUPER_ADMIN:
        raise HTTPException(status_code=403, detail="Only the SaaS Admin can switch the ERP extension on for a customer.")
    t = _tenant(db, scope, body.tenant_id)
    ex.set_enabled(db, t.id, body.enabled)
    return {"tenant_id": t.id, "tenant_name": t.name, **ex.overview(db, t.id)}


@admin_router.post("/devices/{device_id}/revoke")
def ext_revoke(device_id: str, db: Session = Depends(get_db), scope: TenantScope = Depends(get_tenant_scope),
               _u: User = Depends(_admin)) -> dict:
    d = db.get(ExtDevice, device_id)
    if d is None or (scope.tenant_id is not None and d.tenant_id != scope.tenant_id):
        raise HTTPException(status_code=404, detail="Device not found")
    d.revoked = True
    db.commit()
    return {"ok": True}
