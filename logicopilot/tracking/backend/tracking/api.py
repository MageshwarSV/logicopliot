"""Tracking API (T1 skeleton). Mounted by the host under its API prefix:

  GET  /tracking/status            set up? switched on for this customer?
  GET  /tracking/settings          the customer's settings (?tenant_id= for platform admins)
  PUT  /tracking/settings/enabled  platform admin only: switch Container tracking on / off for a customer
  GET  /tracking/cfs-codes         CFS name <-> code list
  GET  /tracking/shipments         the customer's shipments with their containers and stage
  POST /tracking/shipments         a person adds one shipment (BL and / or container numbers)
  POST /tracking/shipments/upload  a person adds an Excel / CSV list
  GET  /tracking/settings/job-fields   the labels read from Cargora jobs / extension saves per field
  PUT  /tracking/settings/job-fields   change them (Tenant Admin / SaaS Admin)
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel

from tracking import db, intake
from tracking.host import Principal, get as host
from tracking.models import CfsCode, Shipment, ShipmentContainer, TenantSettings, TrackedContainer
from tracking.readers.base import parse_dt
from tracking.services import add_shipment


class EnabledIn(BaseModel):
    tenant_id: str
    enabled: bool


class ShipmentIn(BaseModel):
    erp_job_no: str = ""
    mbl_no: str = ""
    hbl_no: str = ""
    containers: list[str] = []
    eta: str = ""
    pod_code: str = ""
    party_name: str = ""


class JobFieldsIn(BaseModel):
    tenant_id: str | None = None
    job_fields: dict[str, list[str]] | None = None        # None = back to the defaults


def build_router() -> APIRouter:
    router = APIRouter(prefix="/tracking", tags=["container tracking"])
    who = host().principal_dependency

    def tenant_of(p: Principal, requested: str | None) -> str:
        tid = (requested or p.tenant_id) if p.is_platform_admin else p.tenant_id
        if not tid:
            raise HTTPException(status_code=422, detail="Choose the customer (tenant_id).")
        return tid

    def need_db():
        ok, why = db.ready()
        if not ok:
            raise HTTPException(status_code=503, detail=why)

    def settings_out(s, tid: str) -> dict:
        ok, why = db.ready()
        return {"tenant_id": tid, "tenant_name": host().tenant_name(tid), "ready": ok, "not_ready_reason": why,
                "enabled": bool(s and s.enabled)}

    @router.get("/status")
    def status(tenant_id: str | None = None, p: Principal = Depends(who)) -> dict:
        tid = tenant_of(p, tenant_id)
        ok, why = db.ready()
        if not ok:
            return settings_out(None, tid)
        with db.session() as s:
            return settings_out(s.get(TenantSettings, tid), tid)

    @router.get("/settings")
    def get_settings(tenant_id: str | None = None, p: Principal = Depends(who)) -> dict:
        if not (p.is_platform_admin or p.can_manage):
            raise HTTPException(status_code=403, detail="Not allowed")
        return status(tenant_id, p)

    @router.put("/settings/enabled")
    def set_enabled(body: EnabledIn, p: Principal = Depends(who)) -> dict:
        if not p.is_platform_admin:
            raise HTTPException(status_code=403, detail="Only the SaaS Admin can switch Container tracking on for a customer.")
        need_db()
        with db.session() as s:
            row = s.get(TenantSettings, body.tenant_id)
            if row is None:
                row = TenantSettings(tenant_id=body.tenant_id)
                s.add(row)
            row.enabled = body.enabled
            s.commit()
            return settings_out(row, body.tenant_id)

    @router.get("/cfs-codes")
    def cfs_codes(p: Principal = Depends(who)) -> list[dict]:
        need_db()
        with db.session() as s:
            rows = s.query(CfsCode).filter(CfsCode.active.is_(True)).order_by(CfsCode.name).all()
            return [{"code": r.code, "name": r.name, "port_code": r.port_code} for r in rows]

    def need_on(s, tid: str):
        row = s.get(TenantSettings, tid)
        if not (row and row.enabled):
            raise HTTPException(status_code=409, detail="Container tracking is not switched on for this customer.")

    def need_manager(p: Principal):
        if not (p.is_platform_admin or p.can_manage):
            raise HTTPException(status_code=403, detail="Not allowed")

    @router.get("/shipments")
    def shipments(tenant_id: str | None = None, p: Principal = Depends(who)) -> list[dict]:
        tid = tenant_of(p, tenant_id)
        need_db()
        with db.session() as s:
            rows = (s.query(Shipment).filter(Shipment.tenant_id == tid).order_by(Shipment.created_at.desc())
                    .limit(500).all())
            links = (s.query(ShipmentContainer.shipment_id, ShipmentContainer.size_type, TrackedContainer)
                     .join(TrackedContainer, TrackedContainer.id == ShipmentContainer.tracked_container_id)
                     .filter(ShipmentContainer.shipment_id.in_([r.id for r in rows] or [""])).all())
            by: dict[str, list] = {}
            for sid, size, tc in links:
                by.setdefault(sid, []).append({"container_no": tc.container_no, "size_type": size, "stage": tc.stage,
                                               "active": tc.active, "next_check_at": tc.next_check_at,
                                               "last_checked_at": tc.last_checked_at, "terminal": tc.terminal_site})
            return [{"id": r.id, "erp_job_no": r.erp_job_no, "hbl_no": r.bl_no, "mbl_no": r.mbl_no,
                     "pod_code": r.pod_code, "party_name": r.party_name, "vessel": r.vessel, "eta": r.eta,
                     "eta_source": r.eta_source, "status": r.status, "source": r.source,
                     "containers": by.get(r.id, [])} for r in rows]

    @router.post("/shipments")
    def add_one(body: ShipmentIn, tenant_id: str | None = None, p: Principal = Depends(who)) -> dict:
        tid = tenant_of(p, tenant_id)
        need_db()
        with db.session() as s:
            need_on(s, tid)
            sh = add_shipment(s, tid, erp_job_no=body.erp_job_no, mbl_no=body.mbl_no, bl_no=body.hbl_no,
                              containers=intake.containers_in(" ".join(body.containers)),
                              eta=parse_dt(body.eta), eta_source="user", pod_code=intake.pod_of(body.pod_code),
                              party_name=body.party_name, source="manual", by=p.name)
            if sh is None:
                raise HTTPException(status_code=422, detail="Give the MBL / HBL or at least one container number.")
            return {"id": sh.id}

    @router.post("/shipments/upload")
    async def upload(tenant_id: str | None = None, file: UploadFile = File(...), p: Principal = Depends(who)) -> dict:
        tid = tenant_of(p, tenant_id)
        need_db()
        data = await file.read()
        if len(data) > 10 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="The file is over 10 MB.")
        with db.session() as s:
            need_on(s, tid)
            try:
                return intake.from_list(s, tid, data, file.filename or "", by=p.name)
            except ValueError as e:
                raise HTTPException(status_code=422, detail=str(e)) from e

    @router.get("/settings/job-fields")
    def get_job_fields(tenant_id: str | None = None, p: Principal = Depends(who)) -> dict:
        need_manager(p)
        tid = tenant_of(p, tenant_id)
        need_db()
        with db.session() as s:
            row = s.get(TenantSettings, tid)
            return {"tenant_id": tid, "job_fields": intake.job_fields(s, tid), "defaults": intake.DEFAULT_JOB_FIELDS,
                    "customised": bool(row and row.job_fields)}

    @router.put("/settings/job-fields")
    def set_job_fields(body: JobFieldsIn, p: Principal = Depends(who)) -> dict:
        need_manager(p)
        tid = tenant_of(p, body.tenant_id)
        need_db()
        unknown = set(body.job_fields or {}) - set(intake.DEFAULT_JOB_FIELDS)
        if unknown:
            raise HTTPException(status_code=422, detail=f"Unknown field(s): {', '.join(sorted(unknown))}")
        with db.session() as s:
            row = s.get(TenantSettings, tid)
            if row is None:
                row = TenantSettings(tenant_id=tid)
                s.add(row)
            row.job_fields = ({k: [x.strip() for x in v if x.strip()] for k, v in body.job_fields.items()}
                              if body.job_fields else None)
            s.commit()
        return get_job_fields(tid, p)

    return router
