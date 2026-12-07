"""Tracking API (T1 skeleton). Mounted by the host under its API prefix:

  GET  /tracking/status            set up? switched on for this customer?
  GET  /tracking/settings          the customer's settings (?tenant_id= for platform admins)
  PUT  /tracking/settings/enabled  platform admin only: switch Container tracking on / off for a customer
  GET  /tracking/cfs-codes         CFS name <-> code list
  GET  /tracking/shipments         the customer's shipments (filled from T4 on)
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from tracking import db
from tracking.host import Principal, get as host
from tracking.models import CfsCode, Shipment, TenantSettings


class EnabledIn(BaseModel):
    tenant_id: str
    enabled: bool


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

    @router.get("/shipments")
    def shipments(tenant_id: str | None = None, p: Principal = Depends(who)) -> list[dict]:
        tid = tenant_of(p, tenant_id)
        need_db()
        with db.session() as s:
            rows = (s.query(Shipment).filter(Shipment.tenant_id == tid).order_by(Shipment.created_at.desc())
                    .limit(500).all())
            return [{"id": r.id, "erp_job_no": r.erp_job_no, "bl_no": r.bl_no, "mbl_no": r.mbl_no, "pod_code": r.pod_code,
                     "vessel": r.vessel, "eta": r.eta, "status": r.status, "source": r.source} for r in rows]

    return router
