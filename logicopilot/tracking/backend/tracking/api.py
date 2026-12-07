"""Tracking API (T1 skeleton). Mounted by the host under its API prefix:

  GET  /tracking/status            set up? switched on for this customer?
  GET  /tracking/settings          the customer's settings (?tenant_id= for platform admins)
  PUT  /tracking/settings/enabled  platform admin only: switch Container tracking on / off for a customer
  GET  /tracking/cfs-codes         CFS name <-> code list
  GET  /tracking/shipments         the customer's shipments: ?group= igm|inward|port|cfs|done|attention|stopped
                                   or no_be (inward done, no Bill of Entry in the ERP yet),
                                   ?q= job / BL / container / IGM no., page + page_size; counts per group
  GET  /tracking/shipments/{id}    one shipment: containers, events, ERP write-backs
  POST /tracking/shipments/{id}/check   check again now (also restarts a stopped one)
  POST /tracking/shipments/{id}/stop    stop tracking it
  POST /tracking/shipments         a person adds one shipment (BL and / or container numbers)
  POST /tracking/shipments/upload  a person adds an Excel / CSV list
  GET  /tracking/settings/job-fields   the labels read from Cargora jobs / extension saves per field
  PUT  /tracking/settings/job-fields   change them (Tenant Admin / SaaS Admin)
  GET  /tracking/health            sites' last 24 h, worker keeping up, this customer's numbers
  GET  /tracking/settings/writeback    which ERP box each found value goes into + the ERP date format
  PUT  /tracking/settings/writeback    change them (Tenant Admin / SaaS Admin)
  GET  /tracking/settings/be-reader    BE status from the ERP (T12): on?, branch, last run, last result
  PUT  /tracking/settings/be-reader    switch it / change the branch (SaaS Admin only)
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel

from tracking import be_status, db, health, intake, views, writeback
from tracking.engine import rules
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


class WritebackIn(BaseModel):
    tenant_id: str | None = None
    targets: dict[str, list[str]] | None = None          # None = back to the defaults
    date_format: str = ""


class BeReaderIn(BaseModel):
    tenant_id: str
    on: bool
    branch: str = "Chennai"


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
    def shipments(tenant_id: str | None = None, group: str = "", q: str = "", page: int = 1, page_size: int = 50,
                  p: Principal = Depends(who)) -> dict:
        tid = tenant_of(p, tenant_id)
        need_db()
        page, page_size = max(page, 1), min(max(page_size, 1), 200)
        with db.session() as s:
            rows = [r for r in views.rows_for(s, tid) if views.matches(r, q)]
        counts = {g: sum(1 for r in rows if r["group"] == g) for g in views.GROUPS}
        counts["no_be"] = sum(1 for r in rows if r["needs_be"])
        if group == "no_be":
            rows = [r for r in rows if r["needs_be"]]
        elif group:
            rows = [r for r in rows if r["group"] == group]
        return {"total": len(rows), "all": sum(counts[g] for g in views.GROUPS), "counts": counts,
                "rows": rows[(page - 1) * page_size: page * page_size]}

    def own(s, tid: str, sid: str) -> Shipment:
        sh = s.get(Shipment, sid)
        if sh is None or sh.tenant_id != tid:
            raise HTTPException(status_code=404, detail="Shipment not found")
        return sh

    def boxes(s, sid: str) -> list[TrackedContainer]:
        return (s.query(TrackedContainer).join(ShipmentContainer, ShipmentContainer.tracked_container_id == TrackedContainer.id)
                .filter(ShipmentContainer.shipment_id == sid).all())

    @router.get("/shipments/{sid}")
    def shipment(sid: str, tenant_id: str | None = None, p: Principal = Depends(who)) -> dict:
        tid = tenant_of(p, tenant_id)
        need_db()
        with db.session() as s:
            return views.detail(s, own(s, tid, sid))

    @router.post("/shipments/{sid}/check")
    def check_now(sid: str, tenant_id: str | None = None, p: Principal = Depends(who)) -> dict:
        tid = tenant_of(p, tenant_id)
        need_db()
        with db.session() as s:
            need_on(s, tid)
            sh = own(s, tid, sid)
            now = rules.now()
            for tc in boxes(s, sid):
                if tc.stage == "DONE":
                    continue
                if tc.stage == "STOPPED":           # a person asks again: back to where its events say it is
                    seen = {t for (t,) in s.query(views.Event.event_type).filter(views.Event.tracked_container_id == tc.id)}
                    tc.stage, tc.stage_since, tc.created_at = rules.stage_for(seen), now, now
                tc.active, tc.next_check_at, tc.fail_count = True, now, 0
            sh.status = "active"
            s.commit()
            return views.detail(s, sh)

    @router.post("/shipments/{sid}/stop")
    def stop(sid: str, tenant_id: str | None = None, p: Principal = Depends(who)) -> dict:
        if not (p.is_platform_admin or p.can_manage or p.is_lead):
            raise HTTPException(status_code=403, detail="Only a Tenant Admin or Manager can stop tracking.")
        tid = tenant_of(p, tenant_id)
        need_db()
        with db.session() as s:
            sh = own(s, tid, sid)
            sh.status = "stopped"
            for tc in boxes(s, sid):
                others = (s.query(Shipment.id).join(ShipmentContainer, ShipmentContainer.shipment_id == Shipment.id)
                          .filter(ShipmentContainer.tracked_container_id == tc.id, Shipment.id != sid,
                                  Shipment.status == "active").first())
                if not others and tc.stage not in ("DONE",):    # still wanted by another customer / job: keep checking
                    tc.active, tc.stage, tc.next_check_at = False, "STOPPED", None
            s.commit()
            return views.detail(s, sh)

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
        if not (p.is_platform_admin or p.can_manage or p.is_lead):
            raise HTTPException(status_code=403, detail="Only a Tenant Admin or Manager can upload a list.")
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

    @router.get("/health")
    def get_health(tenant_id: str | None = None, p: Principal = Depends(who)) -> dict:
        tid = tenant_of(p, tenant_id)
        need_db()
        with db.session() as s:
            out = {"sites": health.sites(s), "worker": health.worker(s)}
            if p.is_platform_admin or p.can_manage:
                out["customer"] = health.customer(s, tid)
            return out

    @router.get("/settings/writeback")
    def get_writeback(tenant_id: str | None = None, p: Principal = Depends(who)) -> dict:
        need_manager(p)
        tid = tenant_of(p, tenant_id)
        need_db()
        with db.session() as s:
            row = s.get(TenantSettings, tid)
            return {"tenant_id": tid, **writeback.settings(s, tid), "defaults": writeback.DEFAULTS,
                    "customised": bool(row and row.writeback)}

    @router.put("/settings/writeback")
    def set_writeback(body: WritebackIn, p: Principal = Depends(who)) -> dict:
        need_manager(p)
        tid = tenant_of(p, body.tenant_id)
        need_db()
        unknown = set(body.targets or {}) - set(writeback.DEFAULTS["targets"])
        if unknown:
            raise HTTPException(status_code=422, detail=f"Unknown field(s): {', '.join(sorted(unknown))}")
        fmt = body.date_format.strip()
        if fmt and "%" not in fmt:
            raise HTTPException(status_code=422, detail="Date format like %d-%b-%Y (26-Nov-2026) or %d/%m/%Y (26/11/2026).")
        with db.session() as s:
            row = s.get(TenantSettings, tid)
            if row is None:
                row = TenantSettings(tenant_id=tid)
                s.add(row)
            clean = {k: [x.strip() for x in v if x.strip()] for k, v in (body.targets or {}).items()}
            row.writeback = {"targets": clean, "date_format": fmt} if (clean or fmt) else None
            s.commit()
        return get_writeback(tid, p)

    @router.get("/settings/be-reader")
    def get_be_reader(tenant_id: str | None = None, p: Principal = Depends(who)) -> dict:
        need_manager(p)
        tid = tenant_of(p, tenant_id)
        need_db()
        with db.session() as s:
            return {"tenant_id": tid, **be_status.settings(s, tid)}

    @router.put("/settings/be-reader")
    def set_be_reader(body: BeReaderIn, p: Principal = Depends(who)) -> dict:
        if not p.is_platform_admin:
            raise HTTPException(status_code=403, detail="Only the SaaS Admin can switch BE status from the ERP.")
        branch = body.branch.strip()
        if not branch:
            raise HTTPException(status_code=422, detail="Give the ERP branch (e.g. Chennai).")
        need_db()
        with db.session() as s:
            return {"tenant_id": body.tenant_id, **be_status.set_settings(s, body.tenant_id, on=body.on, branch=branch[:40])}

    return router
