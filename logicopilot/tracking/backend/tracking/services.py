"""Adding shipments to tracking (used by the intake in T4: Cargora jobs, the ERP register, the ERP
extension, manual / Excel). One shipment per customer + job / BL; each real container is tracked ONCE
for everyone (tracked_containers by container no. + MBL/BL)."""
from __future__ import annotations

import re
from datetime import datetime

from sqlalchemy.orm import Session

from tracking.engine import rules
from tracking.models import Shipment, ShipmentContainer, TrackedContainer


def norm_bl(v: str | None) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(v or "").upper())


def norm_container(v: str | None) -> str:
    c = re.sub(r"[^A-Z0-9]", "", str(v or "").upper())
    return c if re.fullmatch(r"[A-Z]{4}\d{7}", c) else ""


def add_shipment(s: Session, tenant_id: str, *, bl_no: str = "", mbl_no: str = "", pod_code: str = "",
                 containers: list[tuple[str, str]] | None = None, eta: datetime | None = None, eta_source: str = "",
                 erp_job_no: str = "", cargora_job_id: str | None = None, party_name: str = "", vessel: str = "",
                 voyage: str = "", source: str = "manual", by: str = "", at: datetime | None = None) -> Shipment:
    """Create or update a shipment and its tracked containers. Same customer + same ERP job no. (or the
    same MBL / BL) = the same shipment, never two. A shipment with no container number yet is tracked by
    its BL as far as inward (ICEGATE needs only the BL)."""
    at = at or rules.now()
    bl_key = norm_bl(mbl_no) or norm_bl(bl_no)
    q = s.query(Shipment).filter(Shipment.tenant_id == tenant_id)
    sh = None
    if erp_job_no:
        sh = q.filter(Shipment.erp_job_no == erp_job_no).first()
    if sh is None and bl_key:
        sh = next((x for x in q.filter((Shipment.mbl_no != "") | (Shipment.bl_no != "")).all()
                   if bl_key in (norm_bl(x.mbl_no), norm_bl(x.bl_no))), None)
    if sh is None:
        sh = Shipment(tenant_id=tenant_id, source=source, created_by_name=by)
        s.add(sh)
    for k, v in (("erp_job_no", erp_job_no), ("bl_no", bl_no), ("mbl_no", mbl_no), ("pod_code", pod_code),
                 ("party_name", party_name), ("vessel", vessel), ("voyage", voyage)):
        if v and not getattr(sh, k):
            setattr(sh, k, v.strip())
    if cargora_job_id and not sh.cargora_job_id:
        sh.cargora_job_id = cargora_job_id
    if eta and not sh.eta:
        sh.eta, sh.eta_source = eta, eta_source or "document"
    s.flush()
    wanted = [(norm_container(c), st) for c, st in (containers or [])] or [("", "")]
    wanted = [(c, st) for c, st in wanted if c or len(wanted) == 1]
    for cno, size in wanted:
        tc = s.query(TrackedContainer).filter(TrackedContainer.container_no == cno, TrackedContainer.bl_key == bl_key).first()
        if tc is None:
            tc = TrackedContainer(container_no=cno, bl_key=bl_key, bl_no=bl_no or "", mbl_no=mbl_no or "",
                                  pod_code=pod_code or "", stage="WAIT_IGM", stage_since=at, next_check_at=at)
            s.add(tc)
            s.flush()
        if eta and tc.eta is None:
            tc.eta, tc.eta_source = eta, eta_source or "document"
        if not s.query(ShipmentContainer.id).filter(ShipmentContainer.shipment_id == sh.id,
                                                    ShipmentContainer.tracked_container_id == tc.id).first():
            s.add(ShipmentContainer(tenant_id=tenant_id, shipment_id=sh.id, tracked_container_id=tc.id, size_type=size or ""))
    s.commit()
    return sh
