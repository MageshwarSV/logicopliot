"""Product Master - Super Admin endpoints (phase 1: foundation). See app/models/product_master.py.

Phase 1 only lets Cargora see the duty type list and read / set each company's Shipment Type switch
(Off or Shadow - On is not allowed until the switch phase). No job reads anything from here yet.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core import product_master as pm
from app.core.deps import get_db, require_role
from app.models.product_master import ProductMasterSwitch
from app.models.template_group import TemplateGroup
from app.models.user import SUPER_ADMIN, User

router = APIRouter(prefix="/product-master", tags=["product-master"])


@router.get("/duty-types")
def duty_types(db: Session = Depends(get_db), user: User = Depends(require_role(SUPER_ADMIN))):
    """The global duty type list (the first six are added on first read)."""
    rows = pm.ensure_duty_types(db)
    db.commit()
    return [{"code": d.code, "name": d.name, "description": d.description, "parts": d.parts,
             "sort_order": d.sort_order, "is_active": d.is_active} for d in rows]


@router.get("/switches")
def switches(tenant_id: str, db: Session = Depends(get_db), user: User = Depends(require_role(SUPER_ADMIN))):
    """Every Shipment Type of a company with its switch (no row = off)."""
    groups = db.query(TemplateGroup).filter(TemplateGroup.tenant_id == tenant_id).all()
    modes = {s.group_id: s for s in db.query(ProductMasterSwitch)
             .filter(ProductMasterSwitch.tenant_id == tenant_id).all()}
    out = []
    for g in sorted(groups, key=lambda g: (g.name or "").lower()):
        s = modes.get(g.id)
        out.append({"group_id": g.id, "name": g.name, "mode": s.mode if s else pm.MODE_OFF,
                    "changed_by_name": s.changed_by_name if s else "",
                    "changed_at": s.updated_at if s else None})
    return {"switches": out, "settable_modes": list(pm.SETTABLE_MODES)}


class SwitchIn(BaseModel):
    tenant_id: str
    group_id: str
    mode: str


@router.put("/switches")
def set_switch(body: SwitchIn, db: Session = Depends(get_db), user: User = Depends(require_role(SUPER_ADMIN))):
    g = db.get(TemplateGroup, body.group_id)
    if g is None or g.tenant_id != body.tenant_id:
        raise HTTPException(status_code=404, detail="Shipment Type not found for this company.")
    try:
        row = pm.set_mode(db, body.tenant_id, body.group_id, body.mode,
                          by_name=user.full_name or user.email, by_role=user.role)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    db.commit()
    return {"group_id": row.group_id, "mode": row.mode}
