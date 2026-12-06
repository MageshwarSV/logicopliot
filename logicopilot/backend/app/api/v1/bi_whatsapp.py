"""WhatsApp BI Snapshots API (2026-12-06, Batch 1). Rules: app/core/bi_whatsapp.py.

Tenant Admin (own customer) / SaaS Admin (any, ?tenant_id=):
  GET  /bi/whatsapp/settings            switch, link status, live state + QR, test mode, today's count
  PUT  /bi/whatsapp/settings/allowed    SaaS Admin only: allow WhatsApp reports for a customer
  POST /bi/whatsapp/connect             start linking (a QR appears in /settings)
  POST /bi/whatsapp/disconnect          unlink the number
  POST /bi/whatsapp/groups/refresh      read the number's groups again
  GET  /bi/whatsapp/groups              the groups (search ?q=), ticked first
  PUT  /bi/whatsapp/groups/{id}         tick / untick one group
  POST /bi/whatsapp/send-test           a test picture to the ticked groups
  GET  /bi/whatsapp/history             the latest sends

The WhatsApp worker (logicopilot/whatsapp-worker/), header X-WA-Worker-Secret - never a user:
  GET|PUT|DELETE /internal/wa/session/{tenant_id}   its encrypted login keys (stored encrypted)
  GET  /internal/wa/renders/{render_id}             the picture to send
"""
from __future__ import annotations

import hmac

from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core import bi_queue
from app.core import bi_whatsapp as bw
from app.core.deps import TenantScope, get_db, get_tenant_scope, require_role
from app.models.bi_whatsapp import BiDestination, BiRender
from app.models.tenant import Tenant
from app.models.user import SUPER_ADMIN, TENANT_ADMIN, User

router = APIRouter(prefix="/bi/whatsapp", tags=["whatsapp reports"])
internal_router = APIRouter(prefix="/internal/wa", tags=["whatsapp worker"])
_admin = require_role(TENANT_ADMIN, SUPER_ADMIN)


def _tenant(db: Session, scope: TenantScope, requested: str | None) -> Tenant:
    tid = scope.tenant_id if not scope.is_super_admin else (requested or scope.tenant_id)
    if not tid:
        raise HTTPException(status_code=422, detail="Choose the customer (tenant_id).")
    t = db.get(Tenant, tid)
    if t is None:
        raise HTTPException(status_code=404, detail="Customer not found")
    return t


def _need_allowed(db: Session, t: Tenant) -> None:
    if not bw.allowed(db, t.id):
        raise HTTPException(status_code=409, detail="WhatsApp reports are not allowed for this customer. "
                                                    "Ask the SaaS Admin to allow it first.")


def _need_ready() -> None:
    ok, why = bi_queue.ready()
    if not ok:
        raise HTTPException(status_code=503, detail=why)


def _settings_out(db: Session, t: Tenant) -> dict:
    s = bw.settings_for(db, t.id)
    ch = bw.channel_for(db, t.id)
    ok, why = bi_queue.ready()
    live = bi_queue.live(t.id) if ok else {}
    return {
        "tenant_id": t.id, "tenant_name": t.name,
        "allowed": bool(s and s.whatsapp_allowed), "daily_cap": (s.daily_cap if s else 50),
        "ready": ok, "not_ready_reason": why,
        "status": ch.status if ch else "off",
        "phone": ch.phone if ch else "", "display_name": ch.display_name if ch else "",
        "linked_at": ch.linked_at if ch else None, "last_connected_at": ch.last_connected_at if ch else None,
        "last_error": ch.last_error if ch else "",
        "live_state": live.get("state", ""), "qr": live.get("qr"),
        "test_mode": bool(bw.test_groups()),
        "sent_today": bw.sent_today(db, t.id), "waiting": bi_queue.waiting(t.id) if ok else 0,
    }


@router.get("/settings")
def get_settings_(tenant_id: str | None = None, db: Session = Depends(get_db),
                  scope: TenantScope = Depends(get_tenant_scope), _u: User = Depends(_admin)) -> dict:
    return _settings_out(db, _tenant(db, scope, tenant_id))


class AllowedIn(BaseModel):
    tenant_id: str
    allowed: bool
    daily_cap: int | None = Field(default=None, ge=1, le=500)


@router.put("/settings/allowed")
def set_allowed(body: AllowedIn, db: Session = Depends(get_db), scope: TenantScope = Depends(get_tenant_scope),
                user: User = Depends(_admin)) -> dict:
    """The SaaS Admin's switch. Off stops the WhatsApp session; the link is kept, so switching
    back on reconnects without a new scan."""
    if user.role != SUPER_ADMIN:
        raise HTTPException(status_code=403, detail="Only the SaaS Admin can allow WhatsApp reports for a customer.")
    t = _tenant(db, scope, body.tenant_id)
    s = bw.set_allowed(db, t.id, body.allowed)
    if body.daily_cap:
        s.daily_cap = body.daily_cap
        db.commit()
    return _settings_out(db, t)


class TenantIn(BaseModel):
    tenant_id: str | None = None


@router.post("/connect")
def connect(body: TenantIn, db: Session = Depends(get_db), scope: TenantScope = Depends(get_tenant_scope),
            _u: User = Depends(_admin)) -> dict:
    t = _tenant(db, scope, body.tenant_id)
    _need_allowed(db, t)
    _need_ready()
    bw.connect(db, t.id)
    return _settings_out(db, t)


@router.post("/disconnect")
def disconnect(body: TenantIn, db: Session = Depends(get_db), scope: TenantScope = Depends(get_tenant_scope),
               _u: User = Depends(_admin)) -> dict:
    t = _tenant(db, scope, body.tenant_id)
    bw.disconnect(db, t.id)
    return _settings_out(db, t)


@router.post("/groups/refresh")
def refresh_groups(body: TenantIn, db: Session = Depends(get_db), scope: TenantScope = Depends(get_tenant_scope),
                   _u: User = Depends(_admin)) -> dict:
    t = _tenant(db, scope, body.tenant_id)
    _need_allowed(db, t)
    _need_ready()
    bi_queue.command(t.id, "refresh_groups")
    return {"ok": True}


def _group_out(d: BiDestination) -> dict:
    return {"id": d.id, "name": d.name, "participants": d.participants, "ticked": d.ticked,
            "present": d.present, "last_synced_at": d.last_synced_at}


@router.get("/groups")
def list_groups(tenant_id: str | None = None, q: str = "", db: Session = Depends(get_db),
                scope: TenantScope = Depends(get_tenant_scope), _u: User = Depends(_admin)) -> list[dict]:
    t = _tenant(db, scope, tenant_id)
    query = db.query(BiDestination).filter(BiDestination.tenant_id == t.id)
    if q.strip():
        query = query.filter(BiDestination.name.ilike(f"%{q.strip()}%"))
    rows = query.all()
    rows.sort(key=lambda d: (not d.ticked, not d.present, d.name.lower()))
    return [_group_out(d) for d in rows]


class TickIn(BaseModel):
    ticked: bool


@router.put("/groups/{destination_id}")
def tick_group(destination_id: str, body: TickIn, db: Session = Depends(get_db),
               scope: TenantScope = Depends(get_tenant_scope), _u: User = Depends(_admin)) -> dict:
    d = db.get(BiDestination, destination_id)
    if d is None or (scope.tenant_id is not None and d.tenant_id != scope.tenant_id):
        raise HTTPException(status_code=404, detail="Group not found")
    _need_allowed(db, db.get(Tenant, d.tenant_id))
    d.ticked = body.ticked
    db.commit()
    return _group_out(d)


class SendTestIn(BaseModel):
    tenant_id: str | None = None
    destination_ids: list[str] | None = None


@router.post("/send-test")
def send_test(body: SendTestIn, db: Session = Depends(get_db), scope: TenantScope = Depends(get_tenant_scope),
              user: User = Depends(_admin)) -> dict:
    t = _tenant(db, scope, body.tenant_id)
    _need_ready()
    try:
        sends = bw.send_test(db, t.id, t.name, body.destination_ids, user.full_name or user.email)
    except bw.SendRefused as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"queued": len(sends)}


@router.get("/history")
def history(tenant_id: str | None = None, db: Session = Depends(get_db),
            scope: TenantScope = Depends(get_tenant_scope), _u: User = Depends(_admin)) -> list[dict]:
    return bw.history(db, _tenant(db, scope, tenant_id).id)


# ======================================================================== the worker

def _worker(x_wa_worker_secret: str = Header(default="")) -> None:
    from app.core.config import get_settings

    secret = (get_settings().whatsapp_worker_secret or "").strip()
    if not secret or not hmac.compare_digest(secret, x_wa_worker_secret or ""):
        raise HTTPException(status_code=401, detail="Not allowed")


class SessionIn(BaseModel):
    state: str = Field(min_length=2, max_length=20_000_000)


@internal_router.get("/session/{tenant_id}", dependencies=[Depends(_worker)])
def get_session(tenant_id: str, db: Session = Depends(get_db)) -> dict:
    return {"allowed": bw.allowed(db, tenant_id), "state": bw.load_session(db, tenant_id)}


@internal_router.put("/session/{tenant_id}", dependencies=[Depends(_worker)])
def put_session(tenant_id: str, body: SessionIn, db: Session = Depends(get_db)) -> dict:
    bw.save_session(db, tenant_id, body.state)
    return {"ok": True}


@internal_router.delete("/session/{tenant_id}", dependencies=[Depends(_worker)])
def delete_session(tenant_id: str, db: Session = Depends(get_db)) -> dict:
    bw.delete_session(db, tenant_id)
    return {"ok": True}


@internal_router.get("/renders/{render_id}", dependencies=[Depends(_worker)])
def get_render(render_id: str, db: Session = Depends(get_db)):
    r = db.get(BiRender, render_id)
    if r is None or not r.file_path:
        raise HTTPException(status_code=404, detail="Not found")
    return FileResponse(r.file_path, media_type="image/png")
