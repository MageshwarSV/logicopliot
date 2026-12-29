"""Master Data - Bonded Warehouses: what a customer's bond paperwork repeats every time.

Tenant Admin -> Administration -> Master Data -> Bonded Warehouses. One row per customer AND
warehouse - Foxconn Hon Hai has one at Sriperumbudur (CDL1R019) and another at Devanahalli,
each on its own general bond, and printing one branch's bond number on the other branch's
declaration is exactly what this keying prevents.

Everything here is printed, unchanged, onto the Bond Documents pack: see
app/core/bond_documents.py for what comes from the job instead, and what the operator types.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core import bond_documents as bonds
from app.core import returnable_defaults as rd
from app.core.deps import get_db, require_role
from app.models.bond_profile import BondProfile
from app.models.job import Job, JobFieldValue
from app.models.tenant import Tenant
from app.models.user import TENANT_ADMIN, User

router = APIRouter(prefix="/master-data/bonded-warehouses", tags=["master data"])

MAX_PROFILES = 200


class ProfileIn(BaseModel):
    consignee_key: str = Field(min_length=1, max_length=255)
    warehouse_code: str = Field(default="", max_length=60)
    branch_label: str = Field(default="", max_length=120)
    #: The importer's ERP branch(es) this warehouse is, comma-separated (BoE first copy -> this pack).
    erp_branch: str = Field(default="", max_length=255)
    importer_name: str = Field(default="", max_length=255)
    warehouse_address: str = Field(default="", max_length=2000)
    licence_no: str = Field(default="", max_length=120)
    licence_date: str = Field(default="", max_length=40)
    iec_no: str = Field(default="", max_length=40)
    permission_text: str = Field(default="", max_length=2000)
    bond_no: str = Field(default="", max_length=60)
    bond_date: str = Field(default="", max_length=40)
    bond_section: str = Field(default="59(2)", max_length=20)
    request_section: str = Field(default="65", max_length=10)
    transfer_section: str = Field(default="65", max_length=10)
    bond_year: str = Field(default="", max_length=20)
    cfs_name: str = Field(default="", max_length=120)
    insurance_policy: str = Field(default="", max_length=2000)
    insurance_valid_to: str = Field(default="", max_length=40)
    space_cert_style: str = Field(default="block", max_length=10)
    space_cert_to: str = Field(default="", max_length=2000)
    letterhead_footer: str = Field(default="", max_length=2000)
    cha_name: str = Field(default="", max_length=255)
    letterhead_at_top: bool = False
    is_active: bool = True


FIELDS = tuple(ProfileIn.model_fields.keys())


def _as_json(p: BondProfile) -> dict:
    out = {f: getattr(p, f) for f in FIELDS}
    out["id"] = p.id
    return out


def _customers_seen(db: Session, tenant_id: str) -> list[str]:
    """The consignees this tenant's jobs have carried, folded to one entry per customer.

    Same source and the same folding as the Returnable Packaging screen: the names a job has
    actually carried, not the ERP's 25,000-name party dump.
    """
    rows = (db.query(func.coalesce(func.nullif(JobFieldValue.corrected_value, ""),
                                   JobFieldValue.extracted_value))
            .join(Job, Job.id == JobFieldValue.job_id)
            .filter(Job.tenant_id == tenant_id,
                    JobFieldValue.row_index.is_(None),
                    JobFieldValue.label_name.in_(rd._CONSIGNEE_LABELS))
            .distinct().all())
    by_key: dict[str, str] = {}
    for r in rows:
        name = (r[0] or "").strip()
        if name:
            by_key.setdefault(rd.consignee_match_key(name), name)
    return sorted(by_key.values(), key=str.lower)


class EnabledIn(BaseModel):
    enabled: bool


@router.get("")
def list_profiles(db: Session = Depends(get_db),
                  user: User = Depends(require_role(TENANT_ADMIN))) -> dict:
    profiles = (db.query(BondProfile)
                .filter(BondProfile.tenant_id == user.tenant_id)
                .order_by(BondProfile.consignee_key, BondProfile.branch_label).all())
    return {"enabled": bonds.is_enabled(db, user.tenant_id),
            "profiles": [_as_json(p) for p in profiles],
            "customers": _customers_seen(db, user.tenant_id)}


@router.put("/enabled")
def set_enabled(body: EnabledIn, db: Session = Depends(get_db),
                user: User = Depends(require_role(TENANT_ADMIN))) -> dict:
    """Switch the whole Bond documents pack on or off for this tenant.

    Off hides its button from every job screen AND refuses the pack itself, so a kept link
    cannot go on printing bond paperwork for a customer who has stopped using it.
    """
    tenant = db.get(Tenant, user.tenant_id)
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tenant not found")
    tenant.bond_documents_enabled = body.enabled
    db.commit()
    return {"enabled": tenant.bond_documents_enabled}


@router.post("")
def create_profile(payload: ProfileIn, db: Session = Depends(get_db),
                   user: User = Depends(require_role(TENANT_ADMIN))) -> dict:
    count = db.query(BondProfile).filter(BondProfile.tenant_id == user.tenant_id).count()
    if count >= MAX_PROFILES:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail=f"At most {MAX_PROFILES} bonded warehouses")
    clash = (db.query(BondProfile)
             .filter(BondProfile.tenant_id == user.tenant_id,
                     BondProfile.consignee_key == payload.consignee_key.strip(),
                     BondProfile.warehouse_code == payload.warehouse_code.strip())
             .first())
    if clash is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="That customer already has a warehouse with this code")
    p = BondProfile(tenant_id=user.tenant_id)
    for f in FIELDS:
        value = getattr(payload, f)
        setattr(p, f, value if isinstance(value, bool) else value.strip())
    db.add(p)
    db.commit()
    return _as_json(p)


@router.put("/active-all")
def set_all_active(body: EnabledIn, db: Session = Depends(get_db),
                   user: User = Depends(require_role(TENANT_ADMIN))) -> dict:
    """Switch every one of this tenant's warehouses on, or off, in one go.

    Declared BEFORE /{profile_id} on purpose: FastAPI matches in order, and "active-all" would
    otherwise be read as a profile id and 404.
    """
    rows = db.query(BondProfile).filter(BondProfile.tenant_id == user.tenant_id).all()
    for row in rows:
        row.is_active = body.enabled
    db.commit()
    return {"changed": len(rows), "profiles": [_as_json(r) for r in rows]}


@router.put("/{profile_id}/active")
def set_active(profile_id: str, body: EnabledIn, db: Session = Depends(get_db),
               user: User = Depends(require_role(TENANT_ADMIN))) -> dict:
    """Switch ONE warehouse on or off, without re-sending everything else about it - so a
    toggle cannot quietly overwrite an edit somebody else made while the page was open."""
    p = db.get(BondProfile, profile_id)
    if p is None or p.tenant_id != user.tenant_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    p.is_active = body.enabled
    db.commit()
    return _as_json(p)


@router.put("/{profile_id}")
def update_profile(profile_id: str, payload: ProfileIn, db: Session = Depends(get_db),
                   user: User = Depends(require_role(TENANT_ADMIN))) -> dict:
    p = db.get(BondProfile, profile_id)
    if p is None or p.tenant_id != user.tenant_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    for f in FIELDS:
        if f == "erp_branch" and f not in payload.model_fields_set:
            continue        # a screen that does not send it yet never clears it
        value = getattr(payload, f)
        setattr(p, f, value if isinstance(value, bool) else value.strip())
    db.commit()
    return _as_json(p)


@router.delete("/{profile_id}")
def delete_profile(profile_id: str, db: Session = Depends(get_db),
                   user: User = Depends(require_role(TENANT_ADMIN))) -> dict:
    """Switched OFF, never deleted - a bond number that printed on a filed declaration has to
    stay readable, the same rule the other master-data screens follow."""
    p = db.get(BondProfile, profile_id)
    if p is None or p.tenant_id != user.tenant_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    p.is_active = False
    db.commit()
    return _as_json(p)
