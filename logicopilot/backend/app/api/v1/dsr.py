"""DSR - Daily Status Report (app/core/dsr.py). Tenant Admin, their own company only.

  GET  /dsr            the DSR's settings (or the starting settings when none is saved yet), its jobs, last reads
  PUT  /dsr            save the settings (switch, run time, which jobs, sheet rules)
  POST /dsr/read-now   ask the ERP server to read the live jobs from Live IMPEX now (spare login, read only)
  GET  /dsr/excel      the DSR workbook (.xlsx) as it stands now
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core import dsr
from app.core.deps import get_db, require_role
from app.models.user import TENANT_ADMIN, User

router = APIRouter(prefix="/dsr", tags=["dsr"])
_who = require_role(TENANT_ADMIN)


class SheetIn(BaseModel):
    name: str
    importer_contains: list[str] = []
    also_contains: list[str] = []
    not_contains: list[str] = []
    consignee: str = ""
    department: str = ""
    delivery_place: str = ""
    extra: list[str] = []


class ProfileIn(BaseModel):
    name: str
    enabled: bool = False
    run_time: str = "22:00"
    customer: str
    stream: str = "Sea Import"
    branches: list[str] = []
    jobs_from: str | None = None
    cleared_from: str | None = None
    sheets: list[SheetIn] = []
    cleared_sheet: str = "CLEARED"


def _tenant(user: User) -> str:
    if not user.tenant_id:
        raise HTTPException(status_code=400, detail="Your user has no company")
    return user.tenant_id


@router.get("")
def get_dsr(db: Session = Depends(get_db), user: User = Depends(_who)) -> dict:
    tid = _tenant(user)
    p = dsr.get_profile(db, tid)
    if p is None:
        return {"profile": None, "defaults": dsr.default_profile(), "jobs": [], "counts": {}, "runs": []}
    built = dsr.build(db, p)
    jobs = built["jobs"]
    counts = {s["name"]: len(s["rows"]) for s in built["sheets"]}
    live = [j for j in jobs if j["sheet"] != p.cleared_sheet]
    return {"profile": dsr.profile_out(p), "defaults": dsr.default_profile(), "jobs": jobs, "counts": counts,
            "live": len(live), "read": sum(1 for j in live if j["read_at"]),
            "failed": sum(1 for j in live if j["read_error"] and not j["read_at"]), "runs": dsr.runs(db, tid)}


@router.put("")
def save_dsr(body: ProfileIn, db: Session = Depends(get_db), user: User = Depends(_who)) -> dict:
    tid = _tenant(user)
    why = dsr.valid_run_time(body.run_time)
    if why:
        raise HTTPException(status_code=400, detail=why)
    if not body.name.strip() or not body.customer.strip():
        raise HTTPException(status_code=400, detail="Give the DSR a name and the ERP customer.")
    if not body.sheets:
        raise HTTPException(status_code=400, detail="Add at least one sheet.")
    names = [s.name.strip() for s in body.sheets]
    if any(not n for n in names) or len(set(names + [body.cleared_sheet.strip()])) != len(names) + 1:
        raise HTTPException(status_code=400, detail="Every sheet needs its own name (and not the cleared sheet's).")
    data = body.model_dump()
    data["name"], data["customer"] = body.name.strip(), body.customer.strip()
    data["branches"] = [b.strip().upper() for b in body.branches if b.strip()]
    data["sheets"] = [{k: v for k, v in s.items() if v not in ("", [])} | {"name": s["name"].strip()} for s in data["sheets"]]
    try:
        p = dsr.save_profile(db, tid, data, by=user.email or "")
    except ValueError:
        raise HTTPException(status_code=400, detail="Dates must be YYYY-MM-DD.")
    return {"profile": dsr.profile_out(p)}


@router.post("/read-now")
def read_now(db: Session = Depends(get_db), user: User = Depends(_who)) -> dict:
    tid = _tenant(user)
    if dsr.get_profile(db, tid) is None:
        raise HTTPException(status_code=400, detail="Save the DSR settings first.")
    out = dsr.request(db, tenant_id=tid, by=user.email or "")
    if out.get("error"):
        raise HTTPException(status_code=409, detail=out["error"])
    return out


@router.get("/excel")
def excel(db: Session = Depends(get_db), user: User = Depends(_who)) -> Response:
    tid = _tenant(user)
    p = dsr.get_profile(db, tid)
    if p is None:
        raise HTTPException(status_code=404, detail="No DSR set up")
    data = dsr.to_excel(dsr.build(db, p))
    return Response(content=data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{dsr.file_name(p)}"'})
