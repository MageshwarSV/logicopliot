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
