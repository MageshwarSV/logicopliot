"""Office printing API (2026-11-29, P1). Rules in app/core/printing.py.

Tenant Admin / Super Admin (the screen comes in P2):
  GET  /printing/agents                       agents, online or not, last seen, printers they see
  POST /printing/agents                       add one -> its one-time pairing code (shown once)
  POST /printing/agents/{id}/pairing-code     a new code (to install it again, e.g. a new PC)
  POST /printing/agents/{id}/revoke           stops that agent at once
  GET|POST /printing/printers, PATCH|DELETE /printing/printers/{id}
  POST /printing/printers/{id}/test           a one-page test print
  GET  /printing/jobs                         the queue (newest first)
  POST /printing/jobs/{id}/cancel | /retry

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

from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core import printing as pr
from app.core.deps import TenantScope, get_db, get_tenant_scope, require_role
from app.models.print_agent import PrintAgent, Printer, PrintJob
from app.models.tenant import Tenant
from app.models.user import SUPER_ADMIN, TENANT_ADMIN, User

router = APIRouter(prefix="/printing", tags=["printing"])
agent_router = APIRouter(prefix="/print-agent", tags=["print agent"])
_admin = require_role(TENANT_ADMIN, SUPER_ADMIN)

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
    agent = PrintAgent(tenant_id=_tenant_for_write(scope, body.tenant_id), name=body.name.strip(),
                       created_by_id=user.id)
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


@router.post("/jobs/{print_job_id}/retry")
def retry_print(print_job_id: str, db: Session = Depends(get_db), scope: TenantScope = Depends(get_tenant_scope),
                _u: User = Depends(_admin)) -> dict:
    pj = _get(db, PrintJob, print_job_id, scope)
    if not pr.retry(pj):
        raise HTTPException(status_code=409, detail="Only a failed print can be retried.")
    db.commit()
    return _job_out(pj)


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
