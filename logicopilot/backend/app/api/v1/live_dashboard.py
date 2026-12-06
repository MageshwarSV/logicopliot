"""Live dashboard (Tenant Admin > Live) and its TV screen links.

  GET    /live-dashboard                  today's numbers (a Super Admin passes tenant_id)
  GET    /live-dashboard/screens          the TV screen links
  POST   /live-dashboard/screens          a new link {name} - the link is shown once
  POST   /live-dashboard/screens/{id}/renew   a new link for that screen (the old one stops at once)
  PATCH  /live-dashboard/screens/{id}     {enabled}
  DELETE /live-dashboard/screens/{id}

The TV itself reads GET /public/tv/{token} (app/api/v1/public_site.py): counts only, no login.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core import live_dashboard as ld
from app.core.deps import get_db, require_role
from app.models.dashboard_screen import DashboardScreen
from app.models.tenant import Tenant
from app.models.user import MANAGER, SUPER_ADMIN, TENANT_ADMIN, User

router = APIRouter(prefix="/live-dashboard", tags=["live dashboard"])
_who = require_role(TENANT_ADMIN, SUPER_ADMIN, MANAGER)


def _tenant(db: Session, user: User, tenant_id: str | None) -> str:
    tid = user.tenant_id if user.role in (TENANT_ADMIN, MANAGER) else (tenant_id or "")
    if not tid or db.get(Tenant, tid) is None:
        raise HTTPException(status_code=404, detail="No such customer")
    return tid


@router.get("")
def live(tenant_id: str | None = None, db: Session = Depends(get_db), user: User = Depends(_who)) -> dict:
    return ld.live(db, _tenant(db, user, tenant_id))


class ScreenIn(BaseModel):
    name: str = "Office TV"
    tenant_id: str | None = None


def _out(s: DashboardScreen) -> dict:
    return {"id": s.id, "name": s.name, "enabled": s.enabled, "created_by": s.created_by_name,
            "created_at": s.created_at.isoformat() if s.created_at else None,
            "last_used_at": s.last_used_at.isoformat() if s.last_used_at else None}


def _screen(db: Session, user: User, screen_id: str, tenant_id: str | None) -> DashboardScreen:
    s = db.get(DashboardScreen, screen_id)
    if s is None or s.tenant_id != _tenant(db, user, tenant_id or (s.tenant_id if user.role == SUPER_ADMIN else None)):
        raise HTTPException(status_code=404, detail="No such screen")
    return s


@router.get("/screens")
def screens(tenant_id: str | None = None, db: Session = Depends(get_db), user: User = Depends(_who)) -> dict:
    tid = _tenant(db, user, tenant_id)
    rows = db.query(DashboardScreen).filter(DashboardScreen.tenant_id == tid).order_by(DashboardScreen.created_at).all()
    return {"screens": [_out(s) for s in rows]}


@router.post("/screens")
def add_screen(payload: ScreenIn, db: Session = Depends(get_db), user: User = Depends(_who)) -> dict:
    tid = _tenant(db, user, payload.tenant_id)
    token = ld.new_token()
    s = DashboardScreen(tenant_id=tid, name=(payload.name or "Office TV").strip()[:100], token_hash=ld.token_hash(token),
                        created_by_name=(user.full_name or user.email or "")[:255])
    db.add(s)
    db.commit()
    return {**_out(s), "token": token}


@router.post("/screens/{screen_id}/renew")
def renew_screen(screen_id: str, tenant_id: str | None = None, db: Session = Depends(get_db), user: User = Depends(_who)) -> dict:
    s = _screen(db, user, screen_id, tenant_id)
    token = ld.new_token()
    s.token_hash, s.enabled = ld.token_hash(token), True
    db.commit()
    return {**_out(s), "token": token}


class ScreenPatch(BaseModel):
    enabled: bool


@router.patch("/screens/{screen_id}")
def patch_screen(screen_id: str, payload: ScreenPatch, tenant_id: str | None = None, db: Session = Depends(get_db),
                 user: User = Depends(_who)) -> dict:
    s = _screen(db, user, screen_id, tenant_id)
    s.enabled = payload.enabled
    db.commit()
    return _out(s)


@router.delete("/screens/{screen_id}")
def delete_screen(screen_id: str, tenant_id: str | None = None, db: Session = Depends(get_db), user: User = Depends(_who)) -> dict:
    s = _screen(db, user, screen_id, tenant_id)
    db.delete(s)
    db.commit()
    return {"deleted": True}
