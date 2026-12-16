"""ERP job register (Super Admin > ERP & Integrations > ERP Job Register), Super Admin only.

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


@router.post("/read")
def read_from_erp(payload: dict, db: Session = Depends(get_db), user: User = Depends(_admin)) -> dict:
    """"Read from Live IMPEX": the ERP server's robot reads both reports for these days (a run request)."""
    from app.core import erp_register_pull as pull

    tid = str(payload.get("tenant_id") or "")
    if db.get(Tenant, tid) is None:
        raise HTTPException(status_code=404, detail="No such customer")
    try:
        lo = date.fromisoformat(str(payload.get("date_from")))
        hi = date.fromisoformat(str(payload.get("date_to") or payload.get("date_from")))
    except ValueError:
        raise HTTPException(status_code=400, detail="Dates must be YYYY-MM-DD") from None
    if hi < lo or (hi - lo).days > 31:
        raise HTTPException(status_code=400, detail="Give a range of at most 31 days, 'from' before 'to'.")
    out = pull.request(db, tenant_id=tid, date_from=lo, date_to=hi, by=user.full_name or user.email,
                       again=bool(payload.get("again")))
    if out.get("error"):
        raise HTTPException(status_code=409, detail=out["error"])
    return out


@router.post("/runs/{run_id}/stop")
def stop_run(run_id: str, db: Session = Depends(get_db), user: User = Depends(_admin)) -> dict:
    """Stop button: cancel a waiting run, or ask a running one to end at its next branch (days read are kept)."""
    from app.core import erp_register_pull as pull

    out = pull.stop(db, run_id, by=user.full_name or user.email)
    if out.get("error"):
        raise HTTPException(status_code=409, detail=out["error"])
    return out


@router.get("/runs")
def register_runs(tenant_id: str, db: Session = Depends(get_db), _u: User = Depends(_admin)) -> dict:
    """The robot's last runs for this customer, and whether the daily schedule reads it."""
    from app.core import erp_register_pull as pull
    from app.core.erp_learning import schedule

    sch = schedule(db)
    return {"runs": pull.runs(db, tenant_id), "scheduled": bool(sch.get("register_on")) and tenant_id in sch.get("register_tenants", []),
            "hours": sch.get("register_hours", [6, 13]), "times": sch.get("register_times", [])}


@router.put("/schedule")
def register_schedule(payload: dict, db: Session = Depends(get_db), user: User = Depends(_admin)) -> dict:
    """Read this customer every day at the register times (India time; 06:00 / 13:30 / 20:00 unless
    changed), or stop."""
    from app.core.erp_learning import REGISTER_TIMES, schedule
    from app.core.system_settings import get_system_settings

    tid = str(payload.get("tenant_id") or "")
    if db.get(Tenant, tid) is None:
        raise HTTPException(status_code=404, detail="No such customer")
    ss = get_system_settings(db)
    sch = dict(ss.erp_learning_schedule) if isinstance(ss.erp_learning_schedule, dict) else {}
    tenants = [t for t in sch.get("register_tenants", []) if t != tid] + ([tid] if payload.get("on") else [])
    sch["register_tenants"], sch["register_on"] = tenants, bool(tenants)
    sch.setdefault("register_hours", [6, 13])
    sch.setdefault("register_times", list(REGISTER_TIMES))
    ss.erp_learning_schedule = sch
    db.commit()
    return {"scheduled": tid in tenants, "hours": sch["register_hours"], "times": schedule(db)["register_times"]}


# ---------------------------------------------------------------- OOC quotation read robot (per customer)

@router.get("/quotation-read")
def quotation_read_state(tenant_id: str, db: Session = Depends(get_db), _u: User = Depends(_admin)) -> dict:
    """The quotation read robot for this customer: on or off, its queue (by priority), and its last runs."""
    from app.core import ooc_quotation_read as oq
    from app.core.erp_learning import schedule

    sch = schedule(db)
    return {"on": tenant_id in (sch.get("quotation_tenants") or []),
            "every_hours": sch.get("quotation_every_hours", 2), "queue": oq.counts(db, tenant_id),
            "runs": oq.runs(db, tenant_id), "day_batch": oq.DAY_BATCH, "night_batch": oq.NIGHT_BATCH}


@router.put("/quotation-read")
def quotation_read_switch(payload: dict, db: Session = Depends(get_db), user: User = Depends(_admin)) -> dict:
    """Switch the quotation read robot on or off for this customer. Off: no new run starts (one already
    running finishes its batch); waiting OOC copies stay waiting."""
    from app.core.system_settings import get_system_settings

    tid = str(payload.get("tenant_id") or "")
    if db.get(Tenant, tid) is None:
        raise HTTPException(status_code=404, detail="No such customer")
    ss = get_system_settings(db)
    sch = dict(ss.erp_learning_schedule) if isinstance(ss.erp_learning_schedule, dict) else {}
    tenants = [t for t in sch.get("quotation_tenants", []) if t != tid] + ([tid] if payload.get("on") else [])
    sch["quotation_tenants"] = tenants
    ss.erp_learning_schedule = sch
    db.commit()
    return {"on": tid in tenants}


@router.post("/quotation-read/run")
def quotation_read_now(payload: dict, db: Session = Depends(get_db), user: User = Depends(_admin)) -> dict:
    """"Read quotation now": a run at the ERP server's next turn (after any register read)."""
    from app.core import ooc_quotation_read as oq

    tid = str(payload.get("tenant_id") or "")
    if db.get(Tenant, tid) is None:
        raise HTTPException(status_code=404, detail="No such customer")
    out = oq.request(db, tenant_id=tid, by=user.full_name or user.email)
    if out.get("error"):
        raise HTTPException(status_code=409, detail=out["error"])
    return out
