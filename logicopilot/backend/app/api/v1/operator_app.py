"""Operator phone app API (Container Tracking T11) - what the Cargora Operator app reads and writes.

Login is the normal /auth/login with token_response=true (Bearer token, as the Support app). Operator
(GK1), manager and customer admin only. An operator sees the shipments of their own jobs (assigned to
them, else made by them - app.core.operator_app.owners); a manager / customer admin sees all.

  GET  /operator/app/home              who I am, tracking on?, counts per stage, my latest alerts
  GET  /operator/app/shipments         my shipments (group=igm|inward|port|cfs|no_be|attention, q=search)
  POST /operator/app/devices           {token, platform} - this phone gets the alerts
  POST /operator/app/devices/remove    {token} - on logout
  GET  /operator/app/todo              To do (in ERP, checklist not sent), Needs you, Sent today
  POST /operator/app/jobs/{id}/checklist-sent     {sent: true|false} - swipe / Undo (also the website)
  GET  /operator/app/my-work           my picks (Shipment Types, branches, clients) + what I can pick
  GET  /operator/app/my-work/clients   clients to pick from (q=search, stream=)
  PUT  /operator/app/my-work           save my picks (operators; app/core/my_work.py)
  GET  /operator/app/team-work         managers: each operator's picks and the gaps nobody follows
  GET  /operator/app/manager           {on}: do I get the managers' screens (app/core/manager_desk.py)
  GET  /operator/app/manager/clearance | pending | track   those screens; managers and customer admins only

Tapping an alert opens the website's /tracking?id=<shipment> - the same screen as on the computer.
"""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core import operator_app as core
from app.core.deps import get_db, require_role
from app.models.operator_app import OperatorDevice
from app.models.user import MANAGER, OPERATOR, TENANT_ADMIN, User

router = APIRouter(prefix="/operator/app", tags=["operator app"])
_app_user = require_role(OPERATOR, MANAGER, TENANT_ADMIN)
GROUPS = ("igm", "inward", "port", "cfs", "no_be", "attention")


def _tracking():
    from app.integrations.tracking_host import _import_tracking

    _import_tracking()
    from tracking import db as tdb

    return tdb if tdb.ready()[0] else None


def _is_lead(user: User) -> bool:
    return user.role in core.LEAD_ROLES


def _mine(db: Session, user: User, rows: list[dict]) -> list[dict]:
    rows = [r for r in rows if r["status"] == "active" and r["group"] != "done"]
    if _is_lead(user):
        return rows
    who = core.owners(db, user.tenant_id, {r["cargora_job_id"] for r in rows if r.get("cargora_job_id")})
    return [r for r in rows if who.get(r.get("cargora_job_id") or "") == user.id]


def _in_group(r: dict, g: str) -> bool:
    return r["needs_be"] if g == "no_be" else r["group"] == g


def _load(db: Session, user: User):
    """(tracking on?, my rows, tracking module) for the caller's customer."""
    tdb = _tracking()
    if tdb is None or not user.tenant_id:
        return False, [], None
    from tracking import views
    from tracking.models import TenantSettings

    with tdb.session() as ts:
        st = ts.get(TenantSettings, user.tenant_id)
        if not (st and st.enabled):
            return False, [], tdb
        rows = views.rows_for(ts, user.tenant_id)
    return True, _mine(db, user, rows), tdb


@router.get("/home")
def home(db: Session = Depends(get_db), user: User = Depends(_app_user)) -> dict:
    on, rows, tdb = _load(db, user)
    out = {"name": user.full_name or user.email, "role": user.role, "sees_all": _is_lead(user),
           "tracking_on": on, "counts": {g: 0 for g in GROUPS}, "total": len(rows), "alerts": []}
    if not on:
        return out
    from tracking import alerts

    out["counts"] = {g: sum(1 for r in rows if _in_group(r, g)) for g in GROUPS}
    with tdb.session() as ts:
        out["alerts"] = alerts.recent(ts, user.tenant_id, None if _is_lead(user) else {user.id})
    return out


@router.get("/shipments")
def shipments(group: str = "", q: str = "", db: Session = Depends(get_db), user: User = Depends(_app_user)) -> dict:
    if group and group not in GROUPS:
        raise HTTPException(status_code=422, detail=f"group must be one of: {', '.join(GROUPS)}")
    on, rows, _ = _load(db, user)
    from tracking import views

    rows = [r for r in rows if (not group or _in_group(r, group)) and views.matches(r, q)] if on else []
    keep = ("id", "erp_job_no", "party_name", "mbl_no", "hbl_no", "eta", "stage", "group", "igm_no", "igm_date",
            "line_no", "be_no", "needs_be", "last_checked_at", "be_status", "erp_status")
    return {"tracking_on": on, "total": len(rows),
            "items": [{**{k: r[k] for k in keep}, "containers": [c["container_no"] for c in r["containers"]]}
                      for r in rows[:200]]}


class DeviceIn(BaseModel):
    token: str
    platform: str = ""


@router.post("/devices")
def register_device(p: DeviceIn, db: Session = Depends(get_db), user: User = Depends(_app_user)) -> dict:
    token = (p.token or "").strip()
    if not token.startswith(("ExponentPushToken[", "ExpoPushToken[")) or len(token) > 200:
        raise HTTPException(status_code=422, detail="Not an Expo push token")
    d = db.query(OperatorDevice).filter(OperatorDevice.push_token == token).first()
    if d is None:
        d = OperatorDevice(push_token=token, user_id=user.id)
        db.add(d)
    d.user_id = user.id
    d.platform = (p.platform or "")[:10]
    d.last_seen_at = datetime.now(timezone.utc)
    db.commit()
    return {"ok": True}


class DeviceOut(BaseModel):
    token: str


@router.post("/devices/remove")
def remove_device(p: DeviceOut, db: Session = Depends(get_db), user: User = Depends(_app_user)) -> dict:
    db.query(OperatorDevice).filter(OperatorDevice.push_token == p.token,
                                    OperatorDevice.user_id == user.id).delete(synchronize_session=False)
    db.commit()
    return {"ok": True}


class ChecklistIn(BaseModel):
    sent: bool = True


@router.get("/todo")
def todo(db: Session = Depends(get_db), user: User = Depends(_app_user)) -> dict:
    """The phone's To do list - app/core/operator_todo.py."""
    from app.core.operator_todo import lists

    return lists(db, user)


@router.post("/jobs/{job_id}/checklist-sent")
def checklist_sent(job_id: str, body: ChecklistIn, db: Session = Depends(get_db), user: User = Depends(_app_user)) -> dict:
    from app.core.operator_todo import mark_sent

    out = mark_sent(db, user, job_id, body.sent)
    if out.get("error"):
        raise HTTPException(status_code=404, detail=out["error"])
    return out


# ------------------------------------------------------------------ My work (Cargora AI app, 19 Dec 2026)
class MyWorkIn(BaseModel):
    clients: list[str] = []
    branches: list[str] = []
    streams: list[str] = []


def _my_work(db: Session, user: User) -> dict:
    from app.api.v1.job_owners import _branches
    from app.core.my_work import allowed_streams, effective
    from app.core.skill_party import streams

    rule, chosen = effective(user)
    allowed = {m.casefold() for m in allowed_streams(user)}
    options = [x["stream"] for x in streams(db, user.tenant_id) if not allowed or x["stream"].casefold() in allowed]
    return {"chosen": chosen, "can_pick": user.role == OPERATOR, **rule,
            "options": {"streams": options, "branches": _branches(db, user.tenant_id)}}


@router.get("/my-work")
def my_work(db: Session = Depends(get_db), user: User = Depends(_app_user)) -> dict:
    """What I follow. Nothing chosen = the Shipment Types of my login, all branches, all clients.
    A manager / customer admin follows the whole company (can_pick false)."""
    return _my_work(db, user)


@router.get("/my-work/clients")
def my_work_clients(q: str = "", stream: str = "", db: Session = Depends(get_db), user: User = Depends(_app_user)) -> dict:
    from app.api.v1.job_owners import clients

    return clients(stream=stream, q=q, db=db, user=user)


@router.put("/my-work")
def save_my_work(body: MyWorkIn, db: Session = Depends(get_db), user: User = Depends(_app_user)) -> dict:
    """The operator's own picks - no approval (decided 19 Dec 2026). The same rule as Job Owners, so it
    also decides who owns a new job that arrives with no owner. Empty = back to today's access."""
    from app.core.job_owner import clean_rule, is_empty
    from app.core.my_work import allowed_streams

    if user.role != OPERATOR:
        raise HTTPException(status_code=403, detail="Managers follow the whole company - nothing to pick.")
    rule = clean_rule(body.model_dump())
    allowed = {m.casefold() for m in allowed_streams(user)}
    if allowed:
        rule["streams"] = [x for x in rule["streams"] if x.casefold() in allowed]
    user.job_owner_rule = None if is_empty(rule) else rule
    db.commit()
    return _my_work(db, user)


@router.get("/team-work")
def team_work(db: Session = Depends(get_db), user: User = Depends(_app_user)) -> dict:
    """A manager / customer admin: who follows what, and the Shipment Type + branch pairs nobody
    follows (partly = only for some clients). Change someone's picks on the website (Job Owners)."""
    from app.core.my_work import team

    if user.role not in core.LEAD_ROLES:
        raise HTTPException(status_code=403, detail="Only a manager sees the team's work.")
    return team(db, user.tenant_id)


# ------------------------------------------------------------------ the managers' screens (30 Dec 2026)
def _manager(db: Session = Depends(get_db), user: User = Depends(_app_user)) -> User:
    from app.core import manager_desk

    if user.role not in core.LEAD_ROLES or not manager_desk.settings(db, user.tenant_id).get("on"):
        raise HTTPException(status_code=403, detail="These screens are for managers.")
    return user


@router.get("/manager")
def manager_on(db: Session = Depends(get_db), user: User = Depends(_app_user)) -> dict:
    from app.core import manager_desk

    return {"on": user.role in core.LEAD_ROLES and bool(manager_desk.settings(db, user.tenant_id).get("on"))}


@router.get("/manager/clearance")
def manager_clearance(stream: str = "", branch: str = "", db: Session = Depends(get_db), user: User = Depends(_manager)) -> dict:
    from app.core import manager_desk

    return manager_desk.clearance(db, user.tenant_id, stream, branch, manager_desk.view_of(user))


@router.get("/manager/pending")
def manager_pending(stage: str, stream: str = "", branch: str = "", late: bool = True, db: Session = Depends(get_db),
                    user: User = Depends(_manager)) -> dict:
    from app.core import manager_desk

    return manager_desk.pending(db, user.tenant_id, stage, stream, branch, late, manager_desk.view_of(user))


@router.get("/manager/track")
def manager_track(q: str = "", db: Session = Depends(get_db), user: User = Depends(_manager)) -> dict:
    from app.core import manager_desk

    return manager_desk.track(db, user.tenant_id, q, manager_desk.view_of(user))
