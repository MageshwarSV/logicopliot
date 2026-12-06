"""Portal menu colours: every signed-in user reads them (their sidebar needs its colour); only the
SaaS Admin changes them (Platform Settings > Design System). See app/core/portal_themes.py."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core import portal_themes as pt
from app.core.deps import get_current_user, get_db, require_role
from app.core.system_settings import get_system_settings
from app.models.user import SUPER_ADMIN, User

router = APIRouter(prefix="/portal-themes", tags=["portal themes"])


class ThemesIn(BaseModel):
    themes: dict[str, str]


def _out(db: Session) -> dict:
    row = get_system_settings(db)
    return {"themes": pt.resolve(row.portal_themes), "defaults": pt.DEFAULTS,
            "portals": pt.PORTALS, "palette": pt.PALETTE}


@router.get("")
def read_themes(db: Session = Depends(get_db), _: User = Depends(get_current_user)) -> dict:
    return _out(db)


@router.put("")
def save_themes(body: ThemesIn, db: Session = Depends(get_db),
                _: User = Depends(require_role(SUPER_ADMIN))) -> dict:
    try:
        changes = pt.clean(body.themes)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    row = get_system_settings(db)
    row.portal_themes = {**(row.portal_themes or {}), **changes}
    db.add(row)
    db.commit()
    return _out(db)
