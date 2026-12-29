"""Cargora ERP extension API (2026-12-07, X0 + X1). Rules: app/core/erp_extension.py.

The extension (logicopilot/erp-extension/), header X-Cargora-Ext-Token (a device token, never a
user session):
  POST /ext/login      email + password -> a device token (the customer must have it switched on)
  GET  /ext/config     what to watch on the ERP pages (Save buttons, job number) for this customer
  POST /ext/observe    a Save seen in the ERP: job number + the job form's fields
  POST /ext/logout     this device's token stops working
  GET  /ext/job        side panel (Cargora AI Job Buddy): the Cargora job open in the ERP - app/core/erp_panel.py
  GET  /ext/job/file   one file of that job
  POST /ext/open-link  "Open in Cargora": a one-time link that opens that job without a second login
  GET  /ext/failed     the jobs the ERP did not take, for this person (their Shipment Types and branches)
  POST /ext/fix-link   a one-time link that opens one of them in the small fix window (/fix/<job id>)
  GET  /ext/failed/fix     one of them: the values to correct in the panel itself - app/core/erp_panel_fix.py
  GET  /ext/failed/page    the document page one of those values comes from, as a picture
  POST /ext/failed/submit  the corrected values: saved, and the job sent to the ERP again
  POST /ext/failed/in-erp  the person looked: it is in the ERP already
  GET  /ext/values, /ext/choices   any value of a job by its name; the entries of a long list
  POST /ext/job/update     a job in the ERP: only the corrected values, in that same job - app/core/erp_cell_update.py
  GET  /ext/approval/preview   the job open in the ERP: client, To / CC, subject for the checklist mail
  POST /ext/approval/send      Send for approval: the checklist PDF (base64) to the client - app/core/checklist_approval.py

SaaS Admin (any customer, ?tenant_id=) / Tenant Admin (own):
  GET  /ext-admin/overview            switch, devices, saves today
  PUT  /ext-admin/enabled             SaaS Admin only: switch the extension on / off for a customer
  POST /ext-admin/devices/{id}/revoke stop one device
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from sqlalchemy import func
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core import erp_extension as ex
from app.core.deps import TenantScope, get_db, get_tenant_scope, require_role, require_write_access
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


class ApprovalSendIn(BaseModel):
    erp_job_no: str = Field(min_length=3, max_length=100)
    to: str = Field(default="", max_length=2000)
    cc: str = Field(default="", max_length=2000)
    remember: bool = False
    filename: str = Field(default="", max_length=200)
    pdf_base64: str = Field(min_length=10, max_length=21_000_000)       # a PDF up to ~15 MB


def _ext_user(db: Session, d: ExtDevice) -> User:
    user = db.get(User, d.user_id)
    if user is None or not user.is_active or user.tenant_id != d.tenant_id:
        raise HTTPException(status_code=401, detail="Sign in to Cargora again in the extension.")
    return user


@router.get("/job")
def ext_job(erp_job_no: str = "", d: ExtDevice = Depends(_device), db: Session = Depends(get_db)) -> dict:
    """The job open in the ERP, for the side panel: its details, when it went into the ERP, the values to
    check and its files. linked = false when Cargora does not know it or this person may not see it."""
    from app.core import erp_panel

    no = ex.find_job_no(erp_job_no, {}, [])
    if not no:
        raise HTTPException(status_code=400, detail="No ERP job number on this screen.")
    return erp_panel.view(db, d.tenant_id, _ext_user(db, d), no)


@router.get("/job/file")
def ext_job_file(erp_job_no: str = "", key: str = "", d: ExtDevice = Depends(_device), db: Session = Depends(get_db)):
    """One file of that job, by the key GET /ext/job gave."""
    from app.core import erp_panel

    return erp_panel.file(db, d.tenant_id, _ext_user(db, d), ex.find_job_no(erp_job_no, {}, []), key)


class OpenLinkIn(BaseModel):
    erp_job_no: str = Field(min_length=3, max_length=100)
    window: bool = False      # True: the job screen for a window of its own (/fix), without the menu


@router.post("/open-link")
def ext_open_link(body: OpenLinkIn, d: ExtDevice = Depends(_device), db: Session = Depends(get_db)) -> dict:
    """"Open in Cargora": a path that opens this job on the website without asking for the login again.
    Works once, within a minute, and only for a job this person may see (GET /auth/open-job)."""
    from app.core import erp_panel

    user = _ext_user(db, d)
    job, _why = erp_panel.job_for_ext(db, d.tenant_id, user, ex.find_job_no(body.erp_job_no, {}, []))
    if job is None:
        raise HTTPException(status_code=404, detail="This job is not in your Cargora job list.")
    return _one_time_link(db, user, job.id, page="fix" if body.window else "jobs")


def _one_time_link(db: Session, user: User, job_id: str, page: str = "jobs") -> dict:
    from app.core.security import create_open_job_token, hash_token
    from app.models.refresh_token import RefreshToken

    raw, jti, expires_at = create_open_job_token(user_id=user.id, job_id=job_id, page=page)
    db.add(RefreshToken(user_id=user.id, jti=jti, token_hash=hash_token(raw), expires_at=expires_at))
    db.commit()
    return {"path": f"/api/v1/auth/open-job?t={raw}"}


@router.get("/failed")
def ext_failed(d: ExtDevice = Depends(_device), db: Session = Depends(get_db)) -> dict:
    """The jobs that did not go into the ERP, for the person signed in to this extension."""
    from app.core import erp_panel

    return erp_panel.failed(db, d.tenant_id, _ext_user(db, d))


class FixLinkIn(BaseModel):
    job_id: str = Field(min_length=3, max_length=36)


@router.post("/fix-link")
def ext_fix_link(body: FixLinkIn, d: ExtDevice = Depends(_device), db: Session = Depends(get_db)) -> dict:
    """A path that opens this job's small fix window, signed in, once - only for a job this person may open."""
    from app.api.v1.jobs import _load_job

    user = _ext_user(db, d)
    job = _load_job(db, body.job_id, TenantScope(tenant_id=d.tenant_id, is_super_admin=False), user)
    return _one_time_link(db, user, job.id, page="fix")


@router.get("/failed/fix")
def ext_failed_fix(job_id: str, d: ExtDevice = Depends(_device), db: Session = Depends(get_db)) -> dict:
    """The values of a failed job to correct in the side panel, and where the job stands after it was sent."""
    from app.core import erp_panel_fix

    return erp_panel_fix.view(db, d.tenant_id, _ext_user(db, d), job_id)


@router.get("/failed/page")
def ext_failed_page(job_id: str, document_id: str, page: int = 1, d: ExtDevice = Depends(_device),
                    db: Session = Depends(get_db)):
    """One page of one of the job's documents, as a picture."""
    from app.core import erp_panel_fix

    return erp_panel_fix.page(db, d.tenant_id, _ext_user(db, d), job_id, document_id, page)


class FixValue(BaseModel):
    id: str = Field(min_length=3, max_length=36)
    value: str = Field(default="", max_length=4000)


class FixSubmitIn(BaseModel):
    job_id: str = Field(min_length=3, max_length=36)
    values: list[FixValue] = Field(default=[], max_length=500)
    not_in_erp: bool = False             # the person looked in the ERP: the job is not there


class FixJobIn(BaseModel):
    job_id: str = Field(min_length=3, max_length=36)


@router.post("/failed/submit")
def ext_failed_submit(body: FixSubmitIn, request: Request, d: ExtDevice = Depends(_device),
                      db: Session = Depends(get_db)) -> dict:
    """Save the corrected values and send the job to the ERP again, as the signed-in person. Not for someone
    whose login may only read (the company's Read / Write setting), as on the job screen."""
    from app.core import erp_panel_fix

    user = require_write_access(*WORKERS)(request, _ext_user(db, d), db)
    return erp_panel_fix.submit(db, d.tenant_id, user, body.job_id, {v.id: v.value for v in body.values}, body.not_in_erp)


@router.post("/failed/in-erp")
def ext_failed_in_erp(body: FixJobIn, request: Request, d: ExtDevice = Depends(_device), db: Session = Depends(get_db)) -> dict:
    """The person looked in the ERP: this failed job is there. It leaves the failed list and is not sent again."""
    from app.core import erp_panel_fix

    user = require_write_access(*WORKERS)(request, _ext_user(db, d), db)
    return erp_panel_fix.in_erp(db, d.tenant_id, user, body.job_id)


@router.get("/values")
def ext_values(job_id: str, q: str = "", d: ExtDevice = Depends(_device), db: Session = Depends(get_db)) -> dict:
    """Any value of the job, found by its name, to correct in the side panel."""
    from app.core import erp_panel_fix

    return erp_panel_fix.values(db, d.tenant_id, _ext_user(db, d), job_id, q)


@router.get("/choices")
def ext_choices(job_id: str, id: str, q: str = "", d: ExtDevice = Depends(_device), db: Session = Depends(get_db)) -> dict:
    """The entries of a long list (a party, a port) that match what is typed."""
    from app.core import erp_panel_fix

    return erp_panel_fix.choices(db, d.tenant_id, _ext_user(db, d), job_id, id, q)


@router.post("/job/update")
def ext_job_update(body: FixSubmitIn, request: Request, d: ExtDevice = Depends(_device), db: Session = Depends(get_db)) -> dict:
    """Correct a job that is in the ERP: only these values change, in that same ERP job."""
    from app.core import erp_panel_fix

    user = require_write_access(*WORKERS)(request, _ext_user(db, d), db)
    return erp_panel_fix.update(db, d.tenant_id, user, body.job_id, {v.id: v.value for v in body.values})


@router.get("/job/update")
def ext_job_update_state(job_id: str, d: ExtDevice = Depends(_device), db: Session = Depends(get_db)) -> dict:
    from app.core import erp_panel_fix

    return erp_panel_fix.update_state(db, d.tenant_id, _ext_user(db, d), job_id)


@router.get("/approval/preview")
def ext_approval_preview(erp_job_no: str = "", d: ExtDevice = Depends(_device), db: Session = Depends(get_db)) -> dict:
    """What Send for approval would do for the job open in the ERP: its client, To (the saved contact),
    CC, the subject; needs_contact when no contact fits; ready = sending is switched on."""
    from app.core import checklist_approval as ca

    no = ex.find_job_no(erp_job_no, {}, [])
    if not no:
        raise HTTPException(status_code=400, detail="No ERP job number on this screen.")
    _ext_user(db, d)
    job = ex.cargora_job_for(db, d.tenant_id, no)       # found by the database, not by reading every job
    return ca.preview(db, d.tenant_id, job_id=job.id if job else "", erp_job_no=no)


@router.post("/approval/send")
def ext_approval_send(body: ApprovalSendIn, d: ExtDevice = Depends(_device), db: Session = Depends(get_db)) -> dict:
    """Send the checklist for approval from the ERP page, as the signed-in user."""
    import base64
    import binascii

    from app.core import checklist_approval as ca

    user = _ext_user(db, d)
    try:
        pdf = base64.b64decode(body.pdf_base64.split(",", 1)[-1], validate=False)
    except (binascii.Error, ValueError):
        raise HTTPException(status_code=400, detail="The checklist file could not be read.")
    try:
        return ca.send(db, user, erp_job_no=ex.find_job_no(body.erp_job_no, {}, []) or body.erp_job_no, pdf=pdf,
                       filename=body.filename, to=body.to or None, cc=body.cc or None, remember=body.remember)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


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
