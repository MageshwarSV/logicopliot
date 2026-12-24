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
  POST /bi/whatsapp/templates/{key}/preview   one approved snapshot built now, nothing sent
  POST /bi/whatsapp/templates/{key}/send-now  one approved snapshot now, to chosen people (+ a new number)
  GET  /bi/whatsapp/renders/{id}        a picture (preview / sent), for the customer's own screens
  GET|POST /bi/whatsapp/people, PUT|DELETE /people/{id}, POST /people/{id}/send-test
                                        people who get snapshots from the official number (2026-12-23)
  GET|POST /bi/whatsapp/library, PUT /library/{id}, POST /library/{id}/test
                                        SaaS Admin: the Snapshot Library (request -> approved)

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

from app.core import bi_library, bi_people, bi_queue, support_inbox, wa_cloud
from app.core import bi_whatsapp as bw
from app.core.config import get_settings as get_app_settings
from app.core.deps import TenantScope, get_db, get_tenant_scope, require_role
from app.models.bi_whatsapp import BiDestination, BiLibraryItem, BiRender, BiSchedule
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
        "max_people": (s.max_people if s else 20),
        "people": len(bi_people.people(db, t.id)),
        "cloud_ready": wa_cloud.configured(), "cloud_live": bool(get_app_settings().whatsapp_cloud_live),
        "approved": bi_library.approved_keys(db, t.id),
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
    max_people: int | None = Field(default=None, ge=1, le=500)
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
    for k in ("daily_cap", "max_groups", "max_schedules", "max_people"):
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
    """The snapshots approved for this customer (Snapshot Library), with their library name."""
    from app.core.bi_snapshots import TEMPLATES

    t = _tenant(db, scope, tenant_id)
    items = {i.template_key: i for i in db.query(BiLibraryItem).filter(BiLibraryItem.template_key.isnot(None))}
    return [{"key": k, "name": items[k].name if k in items else k,
             "description": (items[k].description if k in items else "") or TEMPLATES[k].get("description", ""),
             "allowed": True}
            for k in bi_library.approved_keys(db, t.id)]


class TemplateNowIn(BaseModel):
    tenant_id: str | None = None
    person_ids: list[str] = Field(default_factory=list)
    new_person: PersonIn | None = None   # a new number, saved as a person first (agreement required)


def _approved(db: Session, scope: TenantScope, tenant_id: str | None, key: str) -> Tenant:
    t = _tenant(db, scope, tenant_id)
    _need_allowed(db, t)
    if key not in bi_library.approved_keys(db, t.id):
        raise HTTPException(status_code=404, detail="This snapshot is not approved for your company.")
    return t


@router.post("/templates/{key}/preview")
def preview_template(key: str, body: TemplateNowIn, db: Session = Depends(get_db),
                     scope: TenantScope = Depends(get_tenant_scope), _u: User = Depends(_admin)) -> dict:
    """Build this snapshot now from today's data - nothing is sent."""
    t = _approved(db, scope, body.tenant_id, key)
    r, _d, label = _build_now(db, t, key, bi_library.item_name(db, key), "preview")
    db.commit()
    if r is None:
        return {"render_id": None, "label": label, "message": f"No data for {label} - nothing would be sent."}
    return {"render_id": r.id, "label": label, "headline": (r.meta or {}).get("headline", "")}


@router.post("/templates/{key}/send-now")
def send_template_now(key: str, body: TemplateNowIn, db: Session = Depends(get_db),
                      scope: TenantScope = Depends(get_tenant_scope), user: User = Depends(_admin)) -> dict:
    """This snapshot, built once now, to the chosen people - and to a new number, which is saved as a
    person first (the same agreement rule as Add person). Outside any schedule; the Sent log keeps it."""
    t = _approved(db, scope, body.tenant_id, key)
    by = user.full_name or user.email
    chosen = [_own_person(db, scope, pid) for pid in dict.fromkeys(body.person_ids)]
    chosen = [p for p in chosen if p.tenant_id == t.id]
    if body.new_person is not None:
        try:
            chosen.append(bi_people.save_person(
                db, t.id, person=None, name=body.new_person.name, role=body.new_person.role,
                phone=body.new_person.phone, agreed=body.new_person.agreed, active=True, by=by,
                max_people=(bw.settings_for(db, t.id).max_people or 20)))
        except bi_people.PersonError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    if not chosen:
        raise HTTPException(status_code=422, detail="Choose at least one person.")
    cap = bw.settings_for(db, t.id).daily_cap or 50
    if bw.sent_today(db, t.id) + len(chosen) > cap:
        raise HTTPException(status_code=409, detail=f"Today's limit of {cap} WhatsApp messages would be passed.")
    title = bi_library.item_name(db, key)
    r, _d, label = _build_now(db, t, key, title, "snapshot")
    if r is None:
        db.commit()
        raise HTTPException(status_code=409, detail=f"No data for {label} - nothing to send.")
    sent, failed = [], []
    for p in chosen:
        snd = bi_people.send_to_person(db, tenant_name=t.name, render=r, person=p, title=title, kind="snapshot",
                                       dedupe_key=f"now:{r.id}:{p.id}", by=by)
        if snd is not None and snd.status != "failed":
            sent.append(p.name)
        else:
            failed.append({"name": p.name, "error": snd.error if snd else "already sent"})
    db.commit()
    return {"label": label, "sent": sent, "failed": failed}


def _schedule_out(db: Session, sch: BiSchedule) -> dict:
    from app.core.bi_snapshots import cycle

    names = {d.id: d.name for d in db.query(BiDestination).filter(BiDestination.tenant_id == sch.tenant_id)}
    _key, moment = cycle(sch)
    return {"id": sch.id, "template": sch.template, "template_name": bi_library.item_name(db, sch.template),
            "title": sch.title, "frequency": sch.frequency, "send_time": sch.send_time, "weekday": sch.weekday,
            "monthday": sch.monthday, "timezone": sch.timezone, "active": sch.active,
            "destination_ids": sch.destination_ids or [],
            "groups": [names.get(i, "(removed)") for i in (sch.destination_ids or [])],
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
    if body.template not in bi_library.approved_keys(db, t.id):
        raise HTTPException(status_code=409, detail="This snapshot is not approved for your company.")
    if not body.destination_ids:
        raise HTTPException(status_code=422, detail="Choose at least one person.")
    ok = {d.id for d in db.query(BiDestination).filter(BiDestination.tenant_id == t.id, BiDestination.ticked.is_(True))}
    bad = [i for i in body.destination_ids if i not in ok]
    if bad:
        raise HTTPException(status_code=422, detail="Only active people (or ticked groups) can be chosen.")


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
    if not bi_queue.enqueue_render(sch.id, f"now-{int(_t.time())}", by=user.full_name or user.email):
        raise HTTPException(status_code=503, detail="Sending is not set up on this server (no queue).")
    return {"queued": True}


@router.get("/renders/{render_id}")
def get_render_for_user(render_id: str, db: Session = Depends(get_db), scope: TenantScope = Depends(get_tenant_scope),
                        _u: User = Depends(_admin)):
    r = db.get(BiRender, render_id)
    if r is None or not r.file_path or (scope.tenant_id is not None and r.tenant_id != scope.tenant_id):
        raise HTTPException(status_code=404, detail="Not found")
    return FileResponse(r.file_path, media_type="image/png")


# ======================================================================== people (2026-12-23)

class PersonIn(BaseModel):
    tenant_id: str | None = None
    name: str = Field(min_length=1, max_length=255)
    role: str = Field(default="", max_length=60)
    phone: str = Field(min_length=6, max_length=40)
    agreed: bool = False
    active: bool = True


TemplateNowIn.model_rebuild()   # it names PersonIn, defined just above


def _people_out(db: Session, tenant_id: str) -> list[dict]:
    from app.models.bi_whatsapp import BiSend

    rows = bi_people.people(db, tenant_id)
    last: dict[str, BiSend] = {}
    if rows:
        for snd in (db.query(BiSend).filter(BiSend.destination_id.in_([p.id for p in rows]))
                    .order_by(BiSend.created_at.desc()).limit(500).all()):
            last.setdefault(snd.destination_id, snd)
    rec = bi_people.receipts(db, [x.message_id for x in last.values()])
    out = []
    for p in rows:
        snd = last.get(p.id)
        r = rec.get(snd.message_id) if snd else None
        out.append(bi_people.person_out(p, None if snd is None else {
            "status": (r or {}).get("status") or snd.status, "at": (r or {}).get("at") or snd.created_at,
            "error": (r or {}).get("error") or snd.error}))
    return out


@router.get("/people")
def list_people(tenant_id: str | None = None, db: Session = Depends(get_db),
                scope: TenantScope = Depends(get_tenant_scope), _u: User = Depends(_admin)) -> list[dict]:
    return _people_out(db, _tenant(db, scope, tenant_id).id)


def _save_person(db: Session, t: Tenant, person, body: PersonIn, user: User) -> dict:
    _need_allowed(db, t)
    try:
        p = bi_people.save_person(db, t.id, person=person, name=body.name, role=body.role, phone=body.phone,
                                  agreed=body.agreed, active=body.active, by=user.full_name or user.email,
                                  max_people=(bw.settings_for(db, t.id).max_people or 20))
    except bi_people.PersonError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    db.commit()
    return bi_people.person_out(p)


@router.post("/people")
def add_person(body: PersonIn, db: Session = Depends(get_db), scope: TenantScope = Depends(get_tenant_scope),
               user: User = Depends(_admin)) -> dict:
    return _save_person(db, _tenant(db, scope, body.tenant_id), None, body, user)


def _own_person(db: Session, scope: TenantScope, person_id: str) -> BiDestination:
    p = db.get(BiDestination, person_id)
    if p is None or p.kind != bi_people.PERSON or (scope.tenant_id is not None and p.tenant_id != scope.tenant_id):
        raise HTTPException(status_code=404, detail="Person not found")
    return p


@router.put("/people/{person_id}")
def edit_person(person_id: str, body: PersonIn, db: Session = Depends(get_db),
                scope: TenantScope = Depends(get_tenant_scope), user: User = Depends(_admin)) -> dict:
    p = _own_person(db, scope, person_id)
    return _save_person(db, db.get(Tenant, p.tenant_id), p, body, user)


@router.delete("/people/{person_id}")
def remove_person(person_id: str, db: Session = Depends(get_db), scope: TenantScope = Depends(get_tenant_scope),
                  _u: User = Depends(_admin)) -> dict:
    """Removes the person from every schedule too; the Sent log keeps what was sent to them."""
    p = _own_person(db, scope, person_id)
    for sch in db.query(BiSchedule).filter(BiSchedule.tenant_id == p.tenant_id).all():
        if p.id in (sch.destination_ids or []):
            sch.destination_ids = [i for i in sch.destination_ids if i != p.id]
    db.delete(p)
    db.commit()
    return {"ok": True}


class PersonTestIn(BaseModel):
    template: str | None = None


def _build_now(db: Session, t: Tenant, template: str, title: str, kind: str):
    from app.core import bi_snapshots

    try:
        return bi_snapshots.build(db, tenant_id=t.id, tenant_name=t.name, template=template, title=title,
                                  frequency="daily", run_day=bi_snapshots.local_now().date(), kind=kind)
    except Exception as exc:  # noqa: BLE001 - e.g. no browser on this server
        raise HTTPException(status_code=503, detail=f"The picture could not be made here: {str(exc)[:200]}") from exc


@router.post("/people/{person_id}/send-test")
def send_test_to_person(person_id: str, body: PersonTestIn, db: Session = Depends(get_db),
                        scope: TenantScope = Depends(get_tenant_scope), user: User = Depends(_admin)) -> dict:
    """Yesterday's snapshot to this one person, now, from the official number."""
    p = _own_person(db, scope, person_id)
    t = db.get(Tenant, p.tenant_id)
    _need_allowed(db, t)
    keys = bi_library.approved_keys(db, t.id)
    template = body.template or (keys[0] if keys else "")
    if template not in keys:
        raise HTTPException(status_code=409, detail="No snapshot is approved for your company yet.")
    cap = bw.settings_for(db, t.id).daily_cap or 50
    if bw.sent_today(db, t.id) >= cap:
        raise HTTPException(status_code=409, detail=f"Today's limit of {cap} WhatsApp messages is reached.")
    title = bi_library.item_name(db, template)
    r, _d, label = _build_now(db, t, template, title, "test")
    if r is None:
        db.commit()
        raise HTTPException(status_code=409, detail=f"No data for {label} - nothing to send.")
    snd = bi_people.send_to_person(db, tenant_name=t.name, render=r, person=p, title=title, kind="test",
                                   dedupe_key=f"test:{p.id}:{r.id}", by=user.full_name or user.email)
    db.commit()
    if snd is None or snd.status == "failed":
        raise HTTPException(status_code=502, detail=f"Not sent: {snd.error if snd else 'already sent'}")
    return {"ok": True, "label": label}


# ======================================================================== Snapshot Library (SaaS Admin)

def _saas(user: User) -> None:
    if user.role != SUPER_ADMIN:
        raise HTTPException(status_code=403, detail="Only the SaaS Admin manages the Snapshot Library.")


def _library_out(db: Session) -> dict:
    names = {t.id: t.name for t in db.query(Tenant).all()}
    items = db.query(BiLibraryItem).order_by(BiLibraryItem.created_at.desc()).all()
    return {"items": [bi_library.out(i, names) for i in items], "free_templates": bi_library.free_templates(db),
            "statuses": list(bi_library.STATUSES),
            "customers": [{"id": k, "name": v} for k, v in sorted(names.items(), key=lambda x: x[1].lower())]}


@router.get("/library")
def library(db: Session = Depends(get_db), user: User = Depends(_admin)) -> dict:
    _saas(user)
    return _library_out(db)


class LibraryIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = ""
    request: str = ""
    requested_tenant_id: str | None = None
    template_key: str | None = None
    status: str = "requested"
    tenant_ids: list[str] = Field(default_factory=list)
    notes: str = ""


def _library_save(db: Session, it: BiLibraryItem, body: LibraryIn, user: User) -> dict:
    try:
        bi_library.save(db, it, name=body.name, description=body.description, request=body.request,
                        requested_tenant_id=body.requested_tenant_id, template_key=body.template_key,
                        status=body.status, tenant_ids=body.tenant_ids, notes=body.notes,
                        by=user.full_name or user.email)
    except bi_library.LibraryError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    db.add(it)
    db.commit()
    return _library_out(db)


@router.post("/library")
def library_add(body: LibraryIn, db: Session = Depends(get_db), user: User = Depends(_admin)) -> dict:
    _saas(user)
    return _library_save(db, BiLibraryItem(), body, user)


@router.put("/library/{item_id}")
def library_edit(item_id: str, body: LibraryIn, db: Session = Depends(get_db), user: User = Depends(_admin)) -> dict:
    _saas(user)
    it = db.get(BiLibraryItem, item_id)
    if it is None:
        raise HTTPException(status_code=404, detail="Not found")
    return _library_save(db, it, body, user)


class LibraryTestIn(BaseModel):
    tenant_id: str
    phone: str | None = None        # given: also send it to this number (our own, for testing)


@router.post("/library/{item_id}/test")
def library_test(item_id: str, body: LibraryTestIn, db: Session = Depends(get_db),
                 user: User = Depends(_admin)) -> dict:
    """Build the snapshot with this customer's real data (yesterday) -> the picture; with a phone,
    also send it to that number from the official number. Nothing goes to the customer."""
    from app.core import bi_cloud

    _saas(user)
    it = db.get(BiLibraryItem, item_id)
    if it is None or not it.template_key:
        raise HTTPException(status_code=409, detail="Build it first - pick its template.")
    t = db.get(Tenant, body.tenant_id)
    if t is None:
        raise HTTPException(status_code=404, detail="Customer not found")
    r, _d, label = _build_now(db, t, it.template_key, it.name, "test")
    db.commit()
    if r is None:
        return {"render_id": None, "label": label, "message": f"No data for {label} for {t.name}."}
    sent = None
    if body.phone:
        try:
            to = bi_people.normalize_phone(body.phone)
        except bi_people.PersonError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        meta = r.meta or {}
        try:
            msg = wa_cloud.send_image_template(
                db, to=to, template=bi_cloud.template(), language=bi_cloud.LANGUAGE, image_path=r.file_path,
                body_values=bi_cloud.body_values(it.name, t.name, meta.get("label", ""), meta.get("headline", "")),
                tenant_id=t.id, purpose="bi_library_test", dedupe_key=f"libtest:{r.id}:{to}")
        except wa_cloud.WaCloudBlocked as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        db.commit()
        if msg.status == "failed":
            raise HTTPException(status_code=502, detail=f"Not sent: {msg.error_title}")
        sent = bi_people.masked(to)
    return {"render_id": r.id, "label": label, "headline": (r.meta or {}).get("headline", ""), "sent_to": sent}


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
    if tenant_id == support_inbox.INBOX_ID:
        return {"allowed": support_inbox.enabled(), "state": support_inbox.load_session(db)}
    return {"allowed": bw.allowed(db, tenant_id), "state": bw.load_session(db, tenant_id)}


@internal_router.put("/session/{tenant_id}", dependencies=[Depends(_worker)])
def put_session(tenant_id: str, body: SessionIn, db: Session = Depends(get_db)) -> dict:
    if tenant_id == support_inbox.INBOX_ID:
        support_inbox.save_session(db, body.state)
        return {"ok": True}
    bw.save_session(db, tenant_id, body.state)
    return {"ok": True}


@internal_router.delete("/session/{tenant_id}", dependencies=[Depends(_worker)])
def delete_session(tenant_id: str, db: Session = Depends(get_db)) -> dict:
    if tenant_id == support_inbox.INBOX_ID:
        support_inbox.delete_session(db)
        return {"ok": True}
    bw.delete_session(db, tenant_id)
    return {"ok": True}


@internal_router.get("/renders/{render_id}", dependencies=[Depends(_worker)])
def get_render(render_id: str, db: Session = Depends(get_db)):
    r = db.get(BiRender, render_id)
    if r is None or not r.file_path:
        raise HTTPException(status_code=404, detail="Not found")
    return FileResponse(r.file_path, media_type="image/png")


# The support inbox (app/core/support_inbox.py): which groups it may read, and what it read there.
@internal_router.get("/inbox/groups", dependencies=[Depends(_worker)])
def inbox_groups(db: Session = Depends(get_db)) -> dict:
    from app.core import support_reminders

    if not support_inbox.enabled():
        return {"groups": {}, "remind": ""}
    return {"groups": support_inbox.watched(db), "remind": support_reminders.group_jid(db)}


class InboxMessageIn(BaseModel):
    kind: str = "message"                       # message | edit | revoke
    group: str = Field(max_length=128)
    wa_id: str = Field(min_length=1, max_length=128)
    sender: str = ""
    sender_name: str = ""
    from_me: bool = False
    at: float = 0
    text: str = ""
    quoted: str = ""
    quoted_text: str = ""
    photo: str = Field(default="", max_length=21_000_000)       # base64
    photo_type: str = ""


@internal_router.post("/inbox/messages", dependencies=[Depends(_worker)])
def inbox_message(body: InboxMessageIn, db: Session = Depends(get_db)) -> dict:
    return {"result": support_inbox.ingest(db, body.model_dump())}
