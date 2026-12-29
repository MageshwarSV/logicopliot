"""The Bond Documents pack for one job, and the values the operator types onto it.

GET  /jobs/{id}/bond-pack   everything the three forms need - see core/bond_documents.py
PUT  /jobs/{id}/bond-pack   the handful of values that exist nowhere else, kept on the job

Same shape as the E-Docket's own save (Job.edocket_state): the screen saves as it is edited,
so a reprint weeks later produces the same paper.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core import bond_documents as bonds
from app.core.deps import TenantScope, get_db, get_tenant_scope, require_role, require_write_access
from app.models.user import ADMIN, GK2, MANAGER, OPERATOR, SUPER_ADMIN, TENANT_ADMIN, User

router = APIRouter(tags=["bond documents"])

MAX_STATE_BYTES = 50_000


class BondState(BaseModel):
    state: dict


def _require_enabled(db: Session, tenant_id: str) -> None:
    """A switched-off feature refuses the pack, not just its button - otherwise a kept link
    would go on printing bond paperwork after the customer stopped using it."""
    if not bonds.is_enabled(db, tenant_id):
        raise HTTPException(
            status_code=404,
            detail="Bond documents are switched off. A Tenant Admin can turn them on in "
                   "Master Data - Bonded Warehouses.")


@router.get("/jobs/{job_id}/bond-pack")
def get_bond_pack(
    job_id: str,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_role(OPERATOR, SUPER_ADMIN, TENANT_ADMIN, ADMIN, GK2, MANAGER)),
) -> dict:
    from app.api.v1.jobs import _load_job

    job = _load_job(db, job_id, scope, user)
    _require_enabled(db, job.tenant_id)
    return bonds.pack_for_job(db, job)


@router.put("/jobs/{job_id}/bond-pack")
def save_bond_pack(
    job_id: str,
    body: BondState,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_write_access(OPERATOR, MANAGER, TENANT_ADMIN, SUPER_ADMIN, ADMIN, GK2)),
) -> dict:
    from app.api.v1.jobs import _load_job

    job = _load_job(db, job_id, scope, user)
    _require_enabled(db, job.tenant_id)
    # Only the fields the pack actually uses are kept. A screen that one day sends more would
    # otherwise quietly grow the job row with whatever it felt like storing.
    state = {k: str(body.state.get(k) or "")[:500] for k in bonds.TYPED_FIELDS}
    if len(json.dumps(state)) > MAX_STATE_BYTES:
        raise HTTPException(status_code=400, detail="Too much to save on this job")
    old = job.bond_state or {}
    job.bond_state = {
        "state": state,
        "saved_at": datetime.now(timezone.utc).isoformat(),
        "saved_by": user.full_name or user.email,
        # what ICEGATE's first copy filled (app/core/boe_first_copy.py) - kept so a later copy can tell
        # its own values from what a person typed
        **({"first_copy": old["first_copy"]} if old.get("first_copy") else {}),
    }
    db.add(job)
    db.commit()
    # Billing: the first save of a job's pack is one use - 3 pages (Note for Order, FORM, Space
    # Certificate). Re-saves and reprints never count again (addon_usage is unique per job).
    from app.core.billing import record_addon_use
    from app.models.addon_usage import BOND_PACK, BOND_PACK_PAGES

    record_addon_use(db, tenant_id=job.tenant_id, kind=BOND_PACK, ref=job.id, quantity=BOND_PACK_PAGES)
    return bonds.pack_for_job(db, job)
