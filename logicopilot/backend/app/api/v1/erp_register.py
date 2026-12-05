"""ERP job register (Skill Studio > ERP job register), Super Admin only.

  POST /erp-register/upload    a Live IMPEX Pending Jobs / Completed Jobs report export -> the register
  GET  /erp-register/summary   jobs in the ERP vs created by Cargora, by shipment type and branch, the gap
  GET  /erp-register/tenants   customers that have register rows (the page's customer picker)

Nothing here reaches the ERP; see app/core/erp_job_register.py.
"""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.deps import get_db, require_role
from app.models.tenant import Tenant
from app.models.user import SUPER_ADMIN, User

router = APIRouter(prefix="/erp-register", tags=["erp job register"])
_admin = require_role(SUPER_ADMIN)
MAX_BYTES = 20 * 1024 * 1024


@router.post("/upload")
async def upload(tenant_id: str = Form(...), report: str = Form(""), file: UploadFile = File(...),
                 db: Session = Depends(get_db), user: User = Depends(_admin)) -> dict:
    """One export of the ERP's Pending Jobs or Completed Jobs report (any date range, every branch)."""
    from app.core import erp_job_register as reg

    if db.get(Tenant, tenant_id) is None:
        raise HTTPException(status_code=404, detail="No such customer")
    data = await file.read()
    if len(data) > MAX_BYTES:
        raise HTTPException(status_code=413, detail="The file is over 20 MB.")
    kind = report if report in ("pending", "completed") else \
        "completed" if "complet" in (file.filename or "").lower() else "pending" if "pend" in (file.filename or "").lower() else ""
    try:
        rows = reg.read_report(data, file.filename or "")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    if not rows:
        raise HTTPException(status_code=400, detail="No job rows found in this file.")
    out = reg.save_rows(db, tenant_id, rows, report=kind, source="excel")
    days = sorted({r["job_date"] for r in rows if r["job_date"]})
    return {**out, "report": kind, "from": days[0].isoformat() if days else None,
            "to": days[-1].isoformat() if days else None}


@router.get("/summary")
def summary(tenant_id: str, date_from: date | None = None, date_to: date | None = None,
            db: Session = Depends(get_db), _u: User = Depends(_admin)) -> dict:
    from app.core import erp_job_register as reg

    if db.get(Tenant, tenant_id) is None:
        raise HTTPException(status_code=404, detail="No such customer")
    lo, hi = reg.default_range(db, tenant_id)
    lo, hi = date_from or lo, date_to or date_from or hi
    if hi < lo:
        raise HTTPException(status_code=400, detail="'From' must be before 'to'.")
    return {**reg.summary(db, tenant_id, lo, hi), "latest": (reg.latest_day(db, tenant_id) or lo).isoformat()}


@router.get("/tenants")
def tenants(db: Session = Depends(get_db), _u: User = Depends(_admin)) -> dict:
    from app.models.erp_job_register import ErpJobRegister

    counts = dict(db.query(ErpJobRegister.tenant_id, func.count(ErpJobRegister.id)).group_by(ErpJobRegister.tenant_id).all())
    rows = db.query(Tenant.id, Tenant.name).order_by(Tenant.name).all()
    return {"tenants": [{"id": t, "name": n, "rows": counts.get(t, 0)} for t, n in rows]}
