"""ERP coverage report - Production Support > ERP Coverage (every customer) and Tenant Admin > ERP
Coverage (the customer's own): jobs in the customer's ERP against the jobs Cargora created, by branch,
shipment type, client and day, and what reached Cargora. Read from the ERP job register, which the
robot fills every morning and midday (Skill Studio > ERP job register).

  GET /coverage            ?tenant_id (support / Super Admin) &date_from &date_to &branch &stream
  GET /coverage/tenants    customers with register data (support / Super Admin)
"""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.deps import get_db, require_role
from app.models.tenant import Tenant
from app.models.user import MANAGER, SUPER_ADMIN, SUPPORT, TENANT_ADMIN, User

router = APIRouter(prefix="/coverage", tags=["erp coverage"])
_who = require_role(SUPPORT, SUPER_ADMIN, TENANT_ADMIN, MANAGER)


@router.get("")
def coverage(tenant_id: str | None = None, date_from: date | None = None, date_to: date | None = None,
             branch: str | None = None, stream: str | None = None,
             db: Session = Depends(get_db), user: User = Depends(_who)) -> dict:
    from app.core import erp_job_register as reg

    tid = user.tenant_id if user.role in (TENANT_ADMIN, MANAGER) else (tenant_id or "")
    if not tid or db.get(Tenant, tid) is None:
        raise HTTPException(status_code=404, detail="No such customer")
    latest = reg.latest_day(db, tid)
    if date_from is None:
        hi = latest or date.today()
        lo = date.fromordinal(hi.toordinal() - 6)                 # the last 7 days with data
    else:
        lo, hi = date_from, date_to or date_from
    if hi < lo:
        raise HTTPException(status_code=400, detail="'From' must be before 'to'.")
    if (hi - lo).days > 92:
        raise HTTPException(status_code=400, detail="Show at most 3 months at a time.")
    return {**reg.coverage(db, tid, lo, hi, branch=(branch or "").strip() or None, stream=(stream or "").strip() or None),
            "latest": latest.isoformat() if latest else None}


@router.get("/tenants")
def tenants(db: Session = Depends(get_db), user: User = Depends(require_role(SUPPORT, SUPER_ADMIN))) -> dict:
    from app.models.erp_job_register import ErpJobRegister

    counts = dict(db.query(ErpJobRegister.tenant_id, func.count(ErpJobRegister.id)).group_by(ErpJobRegister.tenant_id).all())
    rows = db.query(Tenant.id, Tenant.name).order_by(Tenant.name).all()
    return {"tenants": [{"id": t, "name": n, "rows": counts.get(t, 0)} for t, n in rows if counts.get(t)]}
