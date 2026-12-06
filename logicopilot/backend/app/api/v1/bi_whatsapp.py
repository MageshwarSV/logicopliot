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
  GET  /bi/whatsapp/templates           snapshot templates (all; `allowed` for this customer)
  GET|POST /bi/whatsapp/schedules       a customer's schedules / a new one
  PUT|DELETE /bi/whatsapp/schedules/{id}
  POST /bi/whatsapp/schedules/{id}/preview    build the picture now, send nothing -> render id
  POST /bi/whatsapp/schedules/{id}/send-now   build and send it now to its groups
  GET  /bi/whatsapp/renders/{id}        a picture (preview / sent), for the customer's own screens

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
from app.models.bi_whatsapp import BiDestination, BiRender, BiSchedule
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
        "max_groups": (s.max_groups if s else 10), "max_schedules": (s.max_schedules if s else 10),
        "templates": (s.templates if s else None),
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
    max_groups: int | None = Field(default=None, ge=1, le=200)
    max_schedules: int | None = Field(default=None, ge=1, le=100)
    templates: list[str] | None = None            # allowed snapshot templates; [] or None = all


@router.put("/settings/allowed")
def set_allowed(body: AllowedIn, db: Session = Depends(get_db), scope: TenantScope = Depends(get_tenant_scope),
                user: User = Depends(_admin)) -> dict:
    """The SaaS Admin's switch. Off stops the WhatsApp session; the link is kept, so switching
    back on reconnects without a new scan."""
    if user.role != SUPER_ADMIN:
        raise HTTPException(status_code=403, detail="Only the SaaS Admin can allow WhatsApp reports for a customer.")
    t = _tenant(db, scope, body.tenant_id)
    s = bw.set_allowed(db, t.id, body.allowed)
    for k in ("daily_cap", "max_groups", "max_schedules"):
        if getattr(body, k):
            setattr(s, k, getattr(body, k))
    if body.templates is not None:
        from app.core.bi_snapshots import TEMPLATES

        s.templates = [k for k in body.templates if k in TEMPLATES] or None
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
    if body.ticked and not d.ticked:
        cap = bw.settings_for(db, d.tenant_id).max_groups or 10
        n = db.query(BiDestination).filter(BiDestination.tenant_id == d.tenant_id, BiDestination.ticked.is_(True)).count()
        if n >= cap:
            raise HTTPException(status_code=409, detail=f"At most {cap} groups can receive reports. Untick one first, "
                                                        "or ask the SaaS Admin to raise the limit.")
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


# ======================================================================== Batch 2: schedules

@router.get("/templates")
def list_templates(tenant_id: str | None = None, db: Session = Depends(get_db),
                   scope: TenantScope = Depends(get_tenant_scope), _u: User = Depends(_admin)) -> list[dict]:
    from app.core.bi_snapshots import TEMPLATES, templates_for

    t = _tenant(db, scope, tenant_id)
    ok = set(templates_for(bw.settings_for(db, t.id)))
    return [{"key": k, "name": v["name"], "description": v["description"], "allowed": k in ok} for k, v in TEMPLATES.items()]


def _schedule_out(db: Session, sch: BiSchedule) -> dict:
    from app.core.bi_snapshots import TEMPLATES, cycle

    names = {d.id: d.name for d in db.query(BiDestination).filter(BiDestination.tenant_id == sch.tenant_id)}
    _key, moment = cycle(sch)
    return {"id": sch.id, "template": sch.template, "template_name": TEMPLATES.get(sch.template, {}).get("name", sch.template),
            "title": sch.title, "frequency": sch.frequency, "send_time": sch.send_time, "weekday": sch.weekday,
            "monthday": sch.monthday, "timezone": sch.timezone, "active": sch.active,
            "destination_ids": sch.destination_ids or [],
            "groups": [names.get(i, "(group removed)") for i in (sch.destination_ids or [])],
            "last_run_at": sch.last_run_at, "last_result": sch.last_result, "this_cycle_at": moment.isoformat()}


class ScheduleIn(BaseModel):
    tenant_id: str | None = None
    template: str = "erp_coverage"
    title: str = Field(default="BI Snapshot", max_length=120)
    frequency: str = Field(default="daily", pattern="^(daily|weekly|monthly)$")
    send_time: str = Field(default="09:00", pattern="^([01][0-9]|2[0-3]):[0-5][0-9]$")
    weekday: int | None = Field(default=None, ge=0, le=6)
    monthday: int | None = Field(default=None, ge=1, le=28)
    destination_ids: list[str] = Field(default_factory=list)
    active: bool = True


def _check_schedule(db: Session, t: Tenant, body: ScheduleIn) -> None:
    from app.core.bi_snapshots import templates_for

    if body.template not in templates_for(bw.settings_for(db, t.id)):
        raise HTTPException(status_code=409, detail="This snapshot is not available for your company.")
    if not body.destination_ids:
        raise HTTPException(status_code=422, detail="Choose at least one group.")
    ok = {d.id for d in db.query(BiDestination).filter(BiDestination.tenant_id == t.id, BiDestination.ticked.is_(True))}
    bad = [i for i in body.destination_ids if i not in ok]
    if bad:
        raise HTTPException(status_code=422, detail="Only ticked groups can be chosen.")


def _apply(sch: BiSchedule, body: ScheduleIn) -> None:
    from app.core.bi_snapshots import mark_started_cycle

    for k in ("template", "title", "frequency", "send_time", "destination_ids", "active"):
        setattr(sch, k, getattr(body, k))
    sch.weekday = body.weekday if body.frequency == "weekly" else None
    sch.monthday = body.monthday if body.frequency == "monthly" else None
    sch.last_period = ""
    mark_started_cycle(sch)      # a time already passed today starts from the next cycle, not now


@router.get("/schedules")
def list_schedules(tenant_id: str | None = None, db: Session = Depends(get_db),
                   scope: TenantScope = Depends(get_tenant_scope), _u: User = Depends(_admin)) -> list[dict]:
    t = _tenant(db, scope, tenant_id)
    rows = db.query(BiSchedule).filter(BiSchedule.tenant_id == t.id).order_by(BiSchedule.created_at).all()
    return [_schedule_out(db, r) for r in rows]


@router.post("/schedules")
def create_schedule(body: ScheduleIn, db: Session = Depends(get_db), scope: TenantScope = Depends(get_tenant_scope),
                    user: User = Depends(_admin)) -> dict:
    t = _tenant(db, scope, body.tenant_id)
    _need_allowed(db, t)
    cap = bw.settings_for(db, t.id).max_schedules or 10
    if db.query(BiSchedule).filter(BiSchedule.tenant_id == t.id).count() >= cap:
        raise HTTPException(status_code=409, detail=f"At most {cap} schedules. Delete one first, or ask the SaaS Admin to raise the limit.")
    _check_schedule(db, t, body)
    sch = BiSchedule(tenant_id=t.id, created_by_name=user.full_name or user.email)
    _apply(sch, body)
    db.add(sch)
    db.commit()
    return _schedule_out(db, sch)


def _own_schedule(db: Session, scope: TenantScope, schedule_id: str) -> BiSchedule:
    sch = db.get(BiSchedule, schedule_id)
    if sch is None or (scope.tenant_id is not None and sch.tenant_id != scope.tenant_id):
        raise HTTPException(status_code=404, detail="Schedule not found")
    return sch


@router.put("/schedules/{schedule_id}")
def update_schedule(schedule_id: str, body: ScheduleIn, db: Session = Depends(get_db),
                    scope: TenantScope = Depends(get_tenant_scope), _u: User = Depends(_admin)) -> dict:
    sch = _own_schedule(db, scope, schedule_id)
    t = db.get(Tenant, sch.tenant_id)
    _need_allowed(db, t)
    _check_schedule(db, t, body)
    _apply(sch, body)
    db.commit()
    return _schedule_out(db, sch)


@router.delete("/schedules/{schedule_id}")
def delete_schedule(schedule_id: str, db: Session = Depends(get_db), scope: TenantScope = Depends(get_tenant_scope),
                    _u: User = Depends(_admin)) -> dict:
    db.delete(_own_schedule(db, scope, schedule_id))
    db.commit()
    return {"ok": True}


@router.post("/schedules/{schedule_id}/preview")
def preview_schedule(schedule_id: str, db: Session = Depends(get_db), scope: TenantScope = Depends(get_tenant_scope),
                     _u: User = Depends(_admin)) -> dict:
    """Build the picture now from today's data - nothing is sent."""
    from app.core import bi_snapshots

    sch = _own_schedule(db, scope, schedule_id)
    t = db.get(Tenant, sch.tenant_id)
    try:
        r, _d, label = bi_snapshots.build(db, tenant_id=t.id, tenant_name=t.name, template=sch.template,
                                          title=sch.title or "BI Snapshot", frequency=sch.frequency,
                                          run_day=bi_snapshots.local_now(sch.timezone).date(), kind="preview")
    except Exception as exc:  # noqa: BLE001 - e.g. no browser on this server
        raise HTTPException(status_code=503, detail=f"The picture could not be made here: {str(exc)[:200]}") from exc
    db.commit()
    if r is None:
        return {"render_id": None, "label": label, "message": f"No jobs in the ERP for {label} - nothing would be sent."}
    return {"render_id": r.id, "label": label, "headline": (r.meta or {}).get("headline", "")}


@router.post("/schedules/{schedule_id}/send-now")
def send_schedule_now(schedule_id: str, db: Session = Depends(get_db), scope: TenantScope = Depends(get_tenant_scope),
                      user: User = Depends(_admin)) -> dict:
    import time as _t

    sch = _own_schedule(db, scope, schedule_id)
    _need_allowed(db, db.get(Tenant, sch.tenant_id))
    _need_ready()
    if not bi_queue.enqueue_render(sch.id, f"now-{int(_t.time())}", by=user.full_name or user.email):
        raise HTTPException(status_code=503, detail="The WhatsApp worker cannot be reached.")
    return {"queued": True}


@router.get("/renders/{render_id}")
def get_render_for_user(render_id: str, db: Session = Depends(get_db), scope: TenantScope = Depends(get_tenant_scope),
                        _u: User = Depends(_admin)):
    r = db.get(BiRender, render_id)
    if r is None or not r.file_path or (scope.tenant_id is not None and r.tenant_id != scope.tenant_id):
        raise HTTPException(status_code=404, detail="Not found")
    return FileResponse(r.file_path, media_type="image/png")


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
