"""Office printing API (2026-11-29, P1). Rules in app/core/printing.py.

Tenant Admin / Super Admin (Tenant Admin > Printers, Super Admin > Tenants > Printing):
  GET  /printing/settings?tenant_id=          the customer's switches
  PUT  /printing/settings/allowed             SaaS Admin only: allow office printing for a customer
  PUT  /printing/settings                     automatic printing on/off, cover sheet on/off
  GET  /printing/agents                       agents, online or not, last seen, printers they see
  POST /printing/agents                       add one -> its one-time pairing code (shown once)
  POST /printing/agents/{id}/pairing-code     a new code (to install it again, e.g. a new PC)
  POST /printing/agents/{id}/revoke           stops that agent at once
  GET|POST /printing/printers, PATCH|DELETE /printing/printers/{id}
  POST /printing/printers/{id}/test           a one-page test print
  GET  /printing/jobs                         the queue (newest first)
  POST /printing/jobs/{id}/cancel | /retry   (Retry also for Production Support)
  GET  /printing/overview                     agents online/offline, today's counts, failed prints
                                              (Support / Super Admin: every customer)

Per-user settings (Tenant Admin / Super Admin; "unassigned" = the company's Unassigned row):
  GET  /printing/people                       every operator / GK2 + Unassigned, with their settings
  PUT  /printing/people/{user_id|unassigned}  one person's settings
  POST /printing/people/bulk                  the same change for many people at once

Job users (Print pages dialog):
  GET  /printing/available?job_id=            the printers this job can be sent to
  POST /printing/send-job/{job_id}            the PDF built in Print pages -> an office printer

The print agent (logicopilot/print-agent/), authenticated by its own token in the
X-Print-Agent-Token header - never a user login:
  POST /print-agent/pair                      one-time code -> token
  POST /print-agent/heartbeat                 every minute: version, printers it sees
  GET  /print-agent/next?wait=20              waits up to `wait` s for the next job (long poll)
  GET  /print-agent/jobs/{id}/file            the PDF (only while this agent holds the job)
  POST /print-agent/jobs/{id}/result          printed / failed (+ retryable)
  GET  /print-agent/update                    the latest agent program, for self-update
"""
from __future__ import annotations

import re
import time
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core import printing as pr
from app.core.deps import TenantScope, get_db, get_tenant_scope, require_role
from app.models.print_agent import PrintAgent, Printer, PrintJob, PrintProfile
from app.models.tenant import Tenant
from app.models.user import ADMIN, GK2, MANAGER, OPERATOR, SUPER_ADMIN, SUPPORT, TENANT_ADMIN, User

router = APIRouter(prefix="/printing", tags=["printing"])
agent_router = APIRouter(prefix="/print-agent", tags=["print agent"])
_admin = require_role(TENANT_ADMIN, SUPER_ADMIN)
_watch = require_role(TENANT_ADMIN, SUPER_ADMIN, SUPPORT)       # monitoring + Retry (Production Support)
_job_reader = require_role(OPERATOR, GK2, TENANT_ADMIN, SUPER_ADMIN, ADMIN, MANAGER)
_job_sender = require_role(OPERATOR, GK2, TENANT_ADMIN, SUPER_ADMIN, ADMIN, MANAGER)
MAX_SEND_BYTES = 150 * 1024 * 1024

AGENT_FILE = Path(__file__).resolve().parents[4] / "print-agent" / "cargora_print_agent.py"


def _tenant_for_write(scope: TenantScope, requested: str | None) -> str:
    tid = scope.tenant_id if not scope.is_super_admin else (requested or scope.tenant_id)
    if not tid:
        raise HTTPException(status_code=422, detail="Choose the customer (tenant_id).")
    return tid


def _scoped(db: Session, model, scope: TenantScope):
    q = db.query(model)
    if scope.tenant_id is not None:
        q = q.filter(model.tenant_id == scope.tenant_id)
    return q


def _get(db: Session, model, obj_id: str, scope: TenantScope):
    obj = _scoped(db, model, scope).filter(model.id == obj_id).first()
    if obj is None:
        raise HTTPException(status_code=404, detail="Not found")
    return obj


def _agent_out(a: PrintAgent) -> dict:
    return {"id": a.id, "tenant_id": a.tenant_id, "name": a.name, "paired": a.paired_at is not None,
            "online": pr.agent_online(a), "revoked": a.revoked_at is not None,
            "last_seen_at": a.last_seen_at, "version": a.version, "platform": a.platform,
            "printers_seen": a.printers_seen or [],
            "pairing_pending": a.pairing_code_hash is not None}


def _printer_out(p: Printer) -> dict:
    return {k: getattr(p, k) for k in ("id", "tenant_id", "agent_id", "name", "location", "device", "copies",
                                       "duplex", "tray", "staple", "active")}


def _job_out(j: PrintJob) -> dict:
    return {k: getattr(j, k) for k in ("id", "tenant_id", "printer_id", "job_id", "kind", "status", "title",
                                       "pages", "copies", "attempts", "error", "possibly_duplicate",
                                       "created_at", "printed_at", "expires_at")}


# ======================================================================== admin

def _tenant_or_404(db: Session, scope: TenantScope, tenant_id: str | None) -> Tenant:
    tid = _tenant_for_write(scope, tenant_id)
    tenant = db.get(Tenant, tid)
    if tenant is None:
        raise HTTPException(status_code=404, detail="Customer not found")
    return tenant


def _require_allowed(tenant: Tenant | None) -> None:
    if tenant is None or not tenant.print_allowed:
        raise HTTPException(status_code=409, detail="Office printing is not allowed for this customer. Ask the SaaS Admin to allow it first.")


def _settings_out(t: Tenant) -> dict:
    return {"tenant_id": t.id, "tenant_name": t.name, "allowed": bool(t.print_allowed),
            "auto_print_enabled": bool(t.auto_print_enabled), "cover_sheet": bool(t.print_cover_sheet)}


@router.get("/settings")
def get_print_settings(tenant_id: str | None = None, db: Session = Depends(get_db),
                       scope: TenantScope = Depends(get_tenant_scope), _u: User = Depends(_admin)) -> dict:
    return _settings_out(_tenant_or_404(db, scope, tenant_id))


class AllowedIn(BaseModel):
    tenant_id: str
    allowed: bool


@router.put("/settings/allowed")
def set_print_allowed(body: AllowedIn, db: Session = Depends(get_db), scope: TenantScope = Depends(get_tenant_scope),
                      user: User = Depends(_admin)) -> dict:
    """The SaaS Admin's switch. Off: nothing is printed for this customer (waiting prints are
    cancelled); agents and printers are kept, so turning it back on restores them."""
    if user.role != SUPER_ADMIN:
        raise HTTPException(status_code=403, detail="Only the SaaS Admin can allow office printing for a customer.")
    tenant = _tenant_or_404(db, scope, body.tenant_id)
    tenant.print_allowed = body.allowed
    cancelled = 0
    if not body.allowed:
        for j in db.query(PrintJob).filter(PrintJob.tenant_id == tenant.id, PrintJob.status.in_(("queued", "printing"))):
            cancelled += int(pr.cancel(j))
    db.commit()
    return {**_settings_out(tenant), "cancelled": cancelled}


class SettingsIn(BaseModel):
    tenant_id: str | None = None
    auto_print_enabled: bool | None = None
    cover_sheet: bool | None = None


@router.put("/settings")
def set_print_settings(body: SettingsIn, db: Session = Depends(get_db), scope: TenantScope = Depends(get_tenant_scope),
                       _u: User = Depends(_admin)) -> dict:
    tenant = _tenant_or_404(db, scope, body.tenant_id)
    _require_allowed(tenant)
    cancelled = 0
    if body.auto_print_enabled is not None:
        if body.auto_print_enabled and not tenant.auto_print_enabled:
            # From now on only: jobs that reached their print moment earlier never print.
            tenant.auto_print_enabled_at = datetime.now(timezone.utc)
        tenant.auto_print_enabled = body.auto_print_enabled
        if not body.auto_print_enabled:   # automatic prints still waiting are dropped; hand-sent ones stay
            for j in db.query(PrintJob).filter(PrintJob.tenant_id == tenant.id,
                                               PrintJob.status.in_(("queued", "preparing")),
                                               PrintJob.kind.in_(("ready_for_review", "after_erp"))):
                cancelled += int(pr.cancel(j))
    if body.cover_sheet is not None:
        tenant.print_cover_sheet = body.cover_sheet
    db.commit()
    return {**_settings_out(tenant), "cancelled": cancelled}


class AgentIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    tenant_id: str | None = None


@router.get("/agents")
def list_agents(db: Session = Depends(get_db), scope: TenantScope = Depends(get_tenant_scope),
                _u: User = Depends(_admin)) -> dict:
    return {"items": [_agent_out(a) for a in _scoped(db, PrintAgent, scope).order_by(PrintAgent.created_at)]}


@router.post("/agents")
def add_agent(body: AgentIn, db: Session = Depends(get_db), scope: TenantScope = Depends(get_tenant_scope),
              user: User = Depends(_admin)) -> dict:
    """The code is shown ONCE (only its hash is kept) and works for 30 minutes."""
    tenant = _tenant_or_404(db, scope, body.tenant_id)
    _require_allowed(tenant)
    agent = PrintAgent(tenant_id=tenant.id, name=body.name.strip(), created_by_id=user.id)
    code = pr.set_pairing_code(agent)
    db.add(agent)
    db.commit()
    return {"agent": _agent_out(agent), "pairing_code": code, "valid_minutes": int(pr.PAIRING_VALID.total_seconds() // 60)}


@router.post("/agents/{agent_id}/pairing-code")
def new_pairing_code(agent_id: str, db: Session = Depends(get_db), scope: TenantScope = Depends(get_tenant_scope),
                     _u: User = Depends(_admin)) -> dict:
    agent = _get(db, PrintAgent, agent_id, scope)
    if agent.revoked_at is not None:
        raise HTTPException(status_code=409, detail="This agent is revoked - add a new one.")
    code = pr.set_pairing_code(agent)
    db.commit()
    return {"pairing_code": code, "valid_minutes": int(pr.PAIRING_VALID.total_seconds() // 60)}


@router.post("/agents/{agent_id}/revoke")
def revoke_agent(agent_id: str, db: Session = Depends(get_db), scope: TenantScope = Depends(get_tenant_scope),
                 _u: User = Depends(_admin)) -> dict:
    agent = _get(db, PrintAgent, agent_id, scope)
    agent.revoked_at = datetime.now(timezone.utc)
    agent.token_hash = None
    agent.pairing_code_hash = None
    db.commit()
    return _agent_out(agent)


class PrinterIn(BaseModel):
    agent_id: str
    name: str = Field(min_length=1, max_length=120)
    location: str = Field(default="", max_length=120)
    device: str = Field(min_length=1, max_length=255)
    copies: int = Field(default=1, ge=1, le=10)
    duplex: bool = False
    tray: str = Field(default="", max_length=60)
    staple: bool = False
    active: bool = True


class PrinterPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    location: str | None = Field(default=None, max_length=120)
    device: str | None = Field(default=None, min_length=1, max_length=255)
    copies: int | None = Field(default=None, ge=1, le=10)
    duplex: bool | None = None
    tray: str | None = Field(default=None, max_length=60)
    staple: bool | None = None
    active: bool | None = None


@router.get("/printers")
def list_printers(db: Session = Depends(get_db), scope: TenantScope = Depends(get_tenant_scope),
                  _u: User = Depends(_admin)) -> dict:
    return {"items": [_printer_out(p) for p in _scoped(db, Printer, scope).order_by(Printer.name)]}


@router.post("/printers")
def add_printer(body: PrinterIn, db: Session = Depends(get_db), scope: TenantScope = Depends(get_tenant_scope),
                _u: User = Depends(_admin)) -> dict:
    agent = _get(db, PrintAgent, body.agent_id, scope)
    _require_allowed(db.get(Tenant, agent.tenant_id))
    p = Printer(tenant_id=agent.tenant_id, **body.model_dump())
    db.add(p)
    db.commit()
    return _printer_out(p)


@router.patch("/printers/{printer_id}")
def edit_printer(printer_id: str, body: PrinterPatch, db: Session = Depends(get_db),
                 scope: TenantScope = Depends(get_tenant_scope), _u: User = Depends(_admin)) -> dict:
    p = _get(db, Printer, printer_id, scope)
    for k, v in body.model_dump(exclude_unset=True).items():
        if v is not None:
            setattr(p, k, v)
    db.commit()
    return _printer_out(p)


@router.delete("/printers/{printer_id}")
def remove_printer(printer_id: str, db: Session = Depends(get_db), scope: TenantScope = Depends(get_tenant_scope),
                   _u: User = Depends(_admin)) -> dict:
    """Turned off rather than deleted, so its print history stays readable; waiting prints are cancelled."""
    p = _get(db, Printer, printer_id, scope)
    p.active = False
    cancelled = sum(1 for j in db.query(PrintJob).filter(PrintJob.printer_id == p.id,
                                                          PrintJob.status.in_(("queued", "printing"))) if pr.cancel(j))
    db.commit()
    return {"printer": _printer_out(p), "cancelled": cancelled}


@router.post("/printers/{printer_id}/test")
def test_print(printer_id: str, db: Session = Depends(get_db), scope: TenantScope = Depends(get_tenant_scope),
               user: User = Depends(_admin)) -> dict:
    p = _get(db, Printer, printer_id, scope)
    agent = db.get(PrintAgent, p.agent_id)
    tenant = db.get(Tenant, p.tenant_id)
    _require_allowed(tenant)
    if not p.active:
        raise HTTPException(status_code=409, detail="This printer is turned off.")
    pj = pr.queue_pdf(db, p, pr.test_page_pdf(p, agent, tenant.name if tenant else ""), kind="test",
                      title=f"Test print - {p.name}", pages=1, requested_by_id=user.id, copies=1)
    db.commit()
    return {"print_job": _job_out(pj), "agent_online": pr.agent_online(agent)}


@router.get("/jobs")
def list_print_jobs(status: str | None = None, limit: int = 100, db: Session = Depends(get_db),
                    scope: TenantScope = Depends(get_tenant_scope), _u: User = Depends(_admin)) -> dict:
    q = _scoped(db, PrintJob, scope)
    if status:
        q = q.filter(PrintJob.status == status)
    return {"items": [_job_out(j) for j in q.order_by(PrintJob.created_at.desc()).limit(max(1, min(limit, 500)))]}


@router.post("/jobs/{print_job_id}/cancel")
def cancel_print(print_job_id: str, db: Session = Depends(get_db), scope: TenantScope = Depends(get_tenant_scope),
                 _u: User = Depends(_admin)) -> dict:
    pj = _get(db, PrintJob, print_job_id, scope)
    if not pr.cancel(pj):
        raise HTTPException(status_code=409, detail="This print is already finished.")
    db.commit()
    return _job_out(pj)


@router.get("/overview")
def printing_overview(db: Session = Depends(get_db), scope: TenantScope = Depends(get_tenant_scope),
                      _u: User = Depends(_watch)) -> dict:
    return pr.overview(db, scope.tenant_id)


@router.post("/jobs/{print_job_id}/retry")
def retry_print(print_job_id: str, db: Session = Depends(get_db), scope: TenantScope = Depends(get_tenant_scope),
                _u: User = Depends(_watch)) -> dict:
    pj = _get(db, PrintJob, print_job_id, scope)
    if pj.status == "failed" and not pj.file_path and pj.kind in ("ready_for_review", "after_erp") and pj.job_id:
        pj.status, pj.attempts, pj.error, pj.not_before = "preparing", 0, None, None   # built again
    elif not pr.retry(pj):
        raise HTTPException(status_code=409, detail="Only a failed print can be retried.")
    if _u.role == SUPPORT:
        from app.models.support_activity import SupportActivity

        db.add(SupportActivity(kind="retry", text=f"Retried print: {pj.title}"[:4000], tenant_id=pj.tenant_id,
                               job_id=pj.job_id, user_id=_u.id))
    db.commit()
    return _job_out(pj)


# ======================================================================== per-user settings (P3)

UNASSIGNED = "unassigned"


def _people_users(db: Session, tenant_id: str) -> list[User]:
    return (db.query(User).filter(User.tenant_id == tenant_id, User.role.in_((OPERATOR, GK2)))
            .order_by(User.is_active.desc(), User.full_name).all())


def _person_out(key: str, name: str, email: str, role: str, active: bool, pp: PrintProfile | None) -> dict:
    return {"key": key, "name": name, "email": email, "role": role, "active": active, **pr.profile_dict(pp)}


@router.get("/people")
def list_people(tenant_id: str | None = None, db: Session = Depends(get_db),
                scope: TenantScope = Depends(get_tenant_scope), _u: User = Depends(_admin)) -> dict:
    tenant = _tenant_or_404(db, scope, tenant_id)
    profiles = {pp.user_id: pp for pp in db.query(PrintProfile).filter(PrintProfile.tenant_id == tenant.id)}
    rows = [_person_out(UNASSIGNED, "Unassigned", "", "unassigned", True, profiles.get(None))]
    rows += [_person_out(u.id, u.full_name, u.email, u.role, bool(u.is_active), profiles.get(u.id))
             for u in _people_users(db, tenant.id)]
    return {"allowed": bool(tenant.print_allowed), "auto_print_enabled": bool(tenant.auto_print_enabled), "rows": rows}


class ProfileIn(BaseModel):
    tenant_id: str | None = None
    auto_print: bool | None = None
    print_when: str | None = None
    printer_id: str | None = None
    desk: str | None = Field(default=None, max_length=120)
    copies: int | None = None
    hours_from: str | None = None
    hours_to: str | None = None


def _person_user_id(db: Session, tenant_id: str, key: str) -> str | None:
    if key == UNASSIGNED:
        return None
    u = db.get(User, key)
    if u is None or u.tenant_id != tenant_id or u.role not in (OPERATOR, GK2):
        raise HTTPException(status_code=404, detail="User not found")
    return u.id


@router.put("/people/{key}")
def save_person(key: str, body: ProfileIn, db: Session = Depends(get_db),
                scope: TenantScope = Depends(get_tenant_scope), _u: User = Depends(_admin)) -> dict:
    tenant = _tenant_or_404(db, scope, body.tenant_id)
    _require_allowed(tenant)
    uid = _person_user_id(db, tenant.id, key)
    try:
        pp = pr.save_profile(db, tenant.id, uid, body.model_dump(exclude_unset=True, exclude={"tenant_id"}))
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(e)) from None
    db.commit()
    return {"key": key, **pr.profile_dict(pp)}


class BulkIn(BaseModel):
    tenant_id: str | None = None
    keys: list[str] = Field(min_length=1, max_length=1000)
    auto_print: bool | None = None
    print_when: str | None = None
    printer_id: str | None = None


@router.post("/people/bulk")
def save_people_bulk(body: BulkIn, db: Session = Depends(get_db),
                     scope: TenantScope = Depends(get_tenant_scope), _u: User = Depends(_admin)) -> dict:
    """All or nothing: one bad row (e.g. auto print on with no printer) saves none of them."""
    tenant = _tenant_or_404(db, scope, body.tenant_id)
    _require_allowed(tenant)
    changes = body.model_dump(exclude_unset=True, exclude={"tenant_id", "keys"})
    if not changes:
        raise HTTPException(status_code=422, detail="Nothing to change.")
    names = {u.id: u.full_name for u in _people_users(db, tenant.id)}
    for key in dict.fromkeys(body.keys):
        uid = _person_user_id(db, tenant.id, key)
        try:
            pr.save_profile(db, tenant.id, uid, changes)
        except ValueError as e:
            db.rollback()
            who = "Unassigned" if uid is None else names.get(uid, "a user")
            raise HTTPException(status_code=422, detail=f"{who}: {e}") from None
    db.commit()
    return {"saved": len(set(body.keys))}


# ======================================================================== job users (Print pages)

def _job_tenant(db: Session, job_id: str, scope: TenantScope, user: User):
    from app.api.v1.jobs import _load_job

    job = _load_job(db, job_id, scope, user)
    return job, db.get(Tenant, job.tenant_id)


@router.get("/available")
def available_printers(job_id: str, db: Session = Depends(get_db), scope: TenantScope = Depends(get_tenant_scope),
                       user: User = Depends(_job_reader)) -> dict:
    """Shown in Print pages: the office printers this job can go to (empty when printing is not
    allowed for the customer, so the button stays hidden)."""
    _job, tenant = _job_tenant(db, job_id, scope, user)
    if tenant is None or not tenant.print_allowed:
        return {"allowed": False, "printers": [], "can_send": False}
    agents = {a.id: a for a in db.query(PrintAgent).filter(PrintAgent.tenant_id == tenant.id)}
    printers = []
    printers_by_id = {p.id: p.name for p in db.query(Printer).filter(Printer.tenant_id == tenant.id)}
    for p in db.query(Printer).filter(Printer.tenant_id == tenant.id, Printer.active.is_(True)).order_by(Printer.name):
        a = agents.get(p.agent_id)
        if a is None or a.revoked_at is not None:
            continue
        printers.append({"id": p.id, "name": p.name, "location": p.location, "online": pr.agent_online(a)})
    last_auto = (db.query(PrintJob).filter(PrintJob.job_id == _job.id, PrintJob.kind.in_(("ready_for_review", "after_erp")))
                 .order_by(PrintJob.created_at.desc()).first())
    mine = pr.get_profile(db, tenant.id, user.id) if user.tenant_id == tenant.id else None
    return {"allowed": True, "printers": printers, "can_send": user.role != MANAGER,
            "cover_sheet": bool(tenant.print_cover_sheet),
            "my_setting": ({**pr.profile_dict(mine), "auto_print_enabled": bool(tenant.auto_print_enabled)}
                           if mine is not None else None),
            "auto_print": ({"status": last_auto.status, "kind": last_auto.kind, "printer": printers_by_id.get(last_auto.printer_id, ""),
                            "created_at": last_auto.created_at, "printed_at": last_auto.printed_at, "error": last_auto.error}
                           if last_auto else None)}


@router.post("/send-job/{job_id}")
async def send_job_to_printer(job_id: str, printer_id: str = Form(...), file: UploadFile = File(...),
                              db: Session = Depends(get_db), scope: TenantScope = Depends(get_tenant_scope),
                              user: User = Depends(_job_sender)) -> dict:
    """Print pages -> "Send to office printer": the exact PDF the dialog built (E-Docket first,
    then the ticked pages), with the cover sheet in front when the customer has it on."""
    from app.api.v1.jobs import _customer_name, _erp_branch, _hbl_no, _operator_name, _shipment_mode

    job, tenant = _job_tenant(db, job_id, scope, user)
    _require_allowed(tenant)
    printer = db.query(Printer).filter(Printer.id == printer_id, Printer.tenant_id == job.tenant_id).first()
    if printer is None or not printer.active:
        raise HTTPException(status_code=404, detail="That printer is not available.")
    pdf = await file.read(MAX_SEND_BYTES + 1)
    if len(pdf) > MAX_SEND_BYTES:
        raise HTTPException(status_code=413, detail="The PDF is too large to send (150 MB at most).")
    pages = pr.pdf_page_count(pdf)
    if not pdf.startswith(b"%PDF") or pages == 0:
        raise HTTPException(status_code=422, detail="That is not a readable PDF.")
    if tenant.print_cover_sheet:
        owner_profile = pr.profile_for_job(db, job)
        cover = pr.cover_sheet_pdf(assigned=_operator_name(db, job), desk=owner_profile.desk if owner_profile else "",
                                   job_reference=job.reference,
                                   hbl=_hbl_no(db, job), mode=_shipment_mode(db, job),
                                   customer=_customer_name(db, job), branch=_erp_branch(db, job),
                                   pages=pages, kind="manual", sent_by=user.full_name)
        pdf = pr.prepend(cover, pdf)
        pages += 1
    pj = pr.queue_pdf(db, printer, pdf, kind="manual", title=f"{job.reference} · sent by {user.full_name}",
                      pages=pages, job_id=job.id, requested_by_id=user.id)
    agent = db.get(PrintAgent, printer.agent_id)
    db.commit()
    return {"print_job": _job_out(pj), "printer": printer.name,
            "agent_online": bool(agent and pr.agent_online(agent))}


# ======================================================================== the agent

def _agent(db: Session = Depends(get_db), x_print_agent_token: str | None = Header(default=None)) -> PrintAgent:
    agent = pr.agent_for_token(db, x_print_agent_token)
    if agent is None:
        raise HTTPException(status_code=401, detail="Unknown or revoked print agent")
    agent.last_seen_at = datetime.now(timezone.utc)
    return agent


class PairIn(BaseModel):
    code: str = Field(min_length=6, max_length=20)
    platform: str = Field(default="", max_length=40)
    version: str = Field(default="", max_length=20)


@agent_router.post("/pair")
def pair(body: PairIn, db: Session = Depends(get_db)) -> dict:
    res = pr.pair_agent(db, body.code, platform=body.platform, version=body.version)
    if res is None:
        time.sleep(1)  # slows guessing; 8 characters from 31 already make it impractical
        raise HTTPException(status_code=400, detail="That pairing code is wrong, used or expired. Ask for a new one.")
    agent, token = res
    db.commit()
    return {"token": token, "agent_id": agent.id, "name": agent.name}


class HeartbeatIn(BaseModel):
    version: str = Field(default="", max_length=20)
    platform: str = Field(default="", max_length=40)
    printers: list[dict] = Field(default_factory=list)


def latest_agent_version() -> str:
    try:
        m = re.search(r'^VERSION\s*=\s*"([^"]+)"', AGENT_FILE.read_text(encoding="utf-8"), re.M)
        return m.group(1) if m else ""
    except OSError:
        return ""


@agent_router.post("/heartbeat")
def heartbeat(body: HeartbeatIn, agent: PrintAgent = Depends(_agent), db: Session = Depends(get_db)) -> dict:
    agent.version = body.version[:20]
    agent.platform = body.platform[:40]
    agent.printers_seen = [{"name": str(p.get("name", ""))[:120], "status": str(p.get("status", ""))[:60]}
                           for p in body.printers[:50]]
    db.commit()
    return {"ok": True, "latest_version": latest_agent_version(), "name": agent.name}


@agent_router.get("/next")
def next_job(wait: int = 20, agent: PrintAgent = Depends(_agent), db: Session = Depends(get_db)):
    """Long poll: answers as soon as a job is ready, or with 204 after `wait` seconds."""
    deadline = time.monotonic() + max(0, min(wait, 25))
    db.commit()  # keep last_seen_at
    while True:
        pj = pr.claim_next(db, agent)
        if pj is not None:
            printer = db.get(Printer, pj.printer_id)
            db.commit()
            return {"id": pj.id, "title": pj.title, "kind": pj.kind, "pages": pj.pages, "copies": pj.copies,
                    "possibly_duplicate": pj.possibly_duplicate,
                    "printer": {"name": printer.name, "device": printer.device, "duplex": printer.duplex,
                                "tray": printer.tray, "staple": printer.staple}}
        db.commit()
        if time.monotonic() >= deadline:
            return Response(status_code=204)
        time.sleep(1)


def _held(db: Session, agent: PrintAgent, print_job_id: str) -> PrintJob:
    pj = db.get(PrintJob, print_job_id)
    if pj is None or pj.claimed_by_agent_id != agent.id or pj.status != "printing":
        raise HTTPException(status_code=404, detail="This print is not held by this agent")
    return pj


@agent_router.get("/jobs/{print_job_id}/file")
def job_file(print_job_id: str, agent: PrintAgent = Depends(_agent), db: Session = Depends(get_db)):
    pj = _held(db, agent, print_job_id)
    if not pj.file_path or not Path(pj.file_path).exists():
        pr.report_result(db, agent, pj, ok=False, error="The PDF is missing on the server.", retryable=False)
        db.commit()
        raise HTTPException(status_code=410, detail="The PDF is missing")
    data = Path(pj.file_path).read_bytes()
    pr.mark_downloaded(pj)
    db.commit()
    return Response(content=data, media_type="application/pdf")


class ResultIn(BaseModel):
    ok: bool
    error: str = Field(default="", max_length=1000)
    retryable: bool = True


@agent_router.post("/jobs/{print_job_id}/result")
def job_result(print_job_id: str, body: ResultIn, agent: PrintAgent = Depends(_agent),
               db: Session = Depends(get_db)) -> dict:
    pj = _held(db, agent, print_job_id)
    pr.report_result(db, agent, pj, ok=body.ok, error=body.error, retryable=body.retryable)
    db.commit()
    return {"status": pj.status}


@agent_router.get("/update")
def agent_update(_a: PrintAgent = Depends(_agent)):
    """The current agent program. The agent compares VERSION and replaces itself."""
    try:
        data = AGENT_FILE.read_bytes()
    except OSError:
        raise HTTPException(status_code=404, detail="No agent program on this server") from None
    return Response(content=data, media_type="text/x-python",
                    headers={"X-Agent-Version": latest_agent_version()})
