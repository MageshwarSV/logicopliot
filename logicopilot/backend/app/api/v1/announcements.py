"""What's New: announcements of changes to the screens, for every login.

The announcements are files (app/core/announcements.py, docs/announcements/); this API lists the
ones meant for the signed-in person and records what they have seen.
"""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core import announcements as ann
from app.core.deps import get_current_user, get_db
from app.models.announcement_seen import AnnouncementSeen
from app.models.mixins import new_uuid, utcnow
from app.models.tenant import Tenant
from app.models.user import SUPER_ADMIN, User

router = APIRouter(prefix="/announcements", tags=["announcements"])


def _mine(db: Session, user: User) -> list[dict]:
    tenant = db.get(Tenant, user.tenant_id) if user.tenant_id else None
    return ann.for_user(user.role, tenant.name if tenant else None, see_all=user.role == SUPER_ADMIN)


@router.get("")
def list_announcements(db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> dict:
    """The live announcements for this person, newest first, each with seen / used flags."""
    items = _mine(db, user)
    marks = {
        (r.key, r.kind)
        for r in db.query(AnnouncementSeen.key, AnnouncementSeen.kind)
        .filter(AnnouncementSeen.user_id == user.id, AnnouncementSeen.key.in_([a["key"] for a in items] or [""]))
        .all()
    }
    out = []
    for a in items:
        row = {k: a[k] for k in ("key", "title", "subtitle", "icon", "type", "date", "until", "highlight", "link", "image", "body")}
        if user.role == SUPER_ADMIN:
            row["audience"] = {"roles": a["roles"], "customers": a["customers"]}
        row["seen"] = (a["key"], "seen") in marks
        row["used"] = (a["key"], "used") in marks
        out.append(row)
    return {"items": out, "unseen": sum(1 for r in out if not r["seen"])}


class SeenIn(BaseModel):
    keys: list[str]
    kind: Literal["seen", "used"] = "seen"


@router.post("/seen")
def mark_seen(payload: SeenIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> dict:
    """Mark announcements seen (list opened / popup closed) or used (highlighted button clicked)."""
    live = {a["key"] for a in _mine(db, user)}
    keys = [k for k in dict.fromkeys(payload.keys) if k in live]
    if len(payload.keys) and not keys:
        raise HTTPException(status_code=404, detail="No such announcement")
    have = {
        r.key
        for r in db.query(AnnouncementSeen.key)
        .filter(AnnouncementSeen.user_id == user.id, AnnouncementSeen.kind == payload.kind,
                AnnouncementSeen.key.in_(keys or [""]))
        .all()
    }
    for k in keys:
        if k not in have:
            db.add(AnnouncementSeen(id=new_uuid(), user_id=user.id, tenant_id=user.tenant_id, key=k,
                                    kind=payload.kind, at=utcnow()))
    try:
        db.commit()
    except Exception:  # two tabs marking the same one at once - the unique key already holds it
        db.rollback()
    return {"marked": len(keys)}
