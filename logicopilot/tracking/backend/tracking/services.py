"""Adding shipments to tracking. One shipment per customer + ERP job; each IGM line (MBL + HBL) and each
real container is tracked ONCE for everyone (tracked_containers).

Why MBL + HBL and not MBL alone: a consolidation (LCL) has one MBL and many HBLs - 4S's jobs 04084-04087
share MBL SITGSHCEVZ20066 - and ICEGATE gives each HBL its own IGM line (143/1, 143/2 ...). Port and CFS
checks are per physical container all the same (the worker checks a container no. once and gives the
answer to every line in it).
"""
from __future__ import annotations

import re
from datetime import datetime

from sqlalchemy.orm import Session

from tracking.engine import rules
from tracking.models import Event, Shipment, ShipmentContainer, TrackedContainer


def norm_bl(v: str | None) -> str:
    v = re.sub(r"[^A-Z0-9]", "", str(v or "").upper())
    return "" if v in ("NA", "NIL", "NONE", "TBA") else v


def norm_container(v: str | None) -> str:
    c = re.sub(r"[^A-Z0-9]", "", str(v or "").upper())
    return c if re.fullmatch(r"[A-Z]{4}\d{7}", c) else ""


def bl_key(mbl: str | None, hbl: str | None) -> str:
    m, h = norm_bl(mbl), norm_bl(hbl)
    if not m:
        return h
    return m if not h or h == m else f"{m}|{h}"


def _find(s: Session, tenant_id: str, *, erp_job_no: str, cargora_job_id: str | None, key: str) -> Shipment | None:
    q = s.query(Shipment).filter(Shipment.tenant_id == tenant_id)
    if erp_job_no:
        sh = q.filter(Shipment.erp_job_no == erp_job_no).first()
        if sh:
            return sh
    if cargora_job_id:
        sh = q.filter(Shipment.cargora_job_id == cargora_job_id).first()
        if sh and (not erp_job_no or not sh.erp_job_no):
            return sh
    if key:
        for sh in q.filter((Shipment.mbl_no != "") | (Shipment.bl_no != "")).all():
            # the same MBL + HBL is the same shipment - unless both carry DIFFERENT ERP job numbers
            if bl_key(sh.mbl_no, sh.bl_no) == key and not (erp_job_no and sh.erp_job_no and sh.erp_job_no != erp_job_no):
                return sh
    return None


def _copy_line_events(s: Session, src: TrackedContainer, dst: TrackedContainer) -> None:
    """A BL-only line already found on ICEGATE: its IGM / inward also belong to each real container."""
    for e in s.query(Event).filter(Event.tracked_container_id == src.id, Event.event_type.in_(("IGM", "INWARD"))):
        key = f"{dst.id}|" + e.dedupe_key.split("|", 1)[1]
        if not s.query(Event.id).filter(Event.dedupe_key == key).first():
            s.add(Event(tracked_container_id=dst.id, event_type=e.event_type, event_at=e.event_at, igm_no=e.igm_no,
                        igm_date=e.igm_date, line_no=e.line_no, cfs_code=e.cfs_code, terminal=e.terminal,
                        source_site=e.source_site, raw=e.raw, dedupe_key=key))
    s.flush()
    seen = {t for (t,) in s.query(Event.event_type).filter(Event.tracked_container_id == dst.id)}
    dst.stage = rules.stage_for(seen)


def _be_date(v) -> str:
    if not v:
        return ""
    if hasattr(v, "isoformat"):
        return (v.date() if hasattr(v, "date") and callable(v.date) else v).isoformat()[:10]
    from tracking.readers.base import IST, parse_dt

    d = parse_dt(str(v))
    return d.astimezone(IST).date().isoformat() if d else ""


def set_be(s: Session, tenant_id: str, erp_job_no: str, be_no: str, be_date=None, *, commit: bool = True) -> bool:
    """The ERP's Bill of Entry for a job (the ERP is the master: a new value replaces the old one).
    Only for a shipment already tracked - a BE alone never starts tracking. Returns True when changed."""
    be_no = re.sub(r"\.0$", "", str(be_no or "").strip())[:30]
    if not erp_job_no or not be_no:
        return False
    sh = s.query(Shipment).filter(Shipment.tenant_id == tenant_id, Shipment.erp_job_no == erp_job_no).first()
    if sh is None:
        return False
    d = _be_date(be_date) or sh.be_date
    changed = (sh.be_no, sh.be_date) != (be_no, d)
    sh.be_no, sh.be_date = be_no, d
    if commit:
        s.commit()
    return changed


def add_shipment(s: Session, tenant_id: str, *, bl_no: str = "", mbl_no: str = "", pod_code: str = "",
                 containers: list[tuple[str, str]] | None = None, eta: datetime | None = None, eta_source: str = "",
                 erp_job_no: str = "", cargora_job_id: str | None = None, party_name: str = "", vessel: str = "",
                 voyage: str = "", source: str = "manual", by: str = "", at: datetime | None = None,
                 commit: bool = True, be_no: str = "", be_date=None) -> Shipment | None:
    """Create or update a shipment and its tracked lines / containers. bl_no = the HBL (house), mbl_no =
    the master. Returns None when there is nothing to track by (no BL and no container no.).
    A shipment with no container number yet is tracked by its BL as far as inward; when its containers
    arrive later (from the BL, the extension, a person) the BL-only line becomes the first container."""
    at = at or rules.now()
    erp_job_no = (erp_job_no or "").strip()
    key = bl_key(mbl_no, bl_no)
    wanted = []
    for c, st in containers or []:
        c = norm_container(c)
        if c and c not in [w for w, _ in wanted]:
            wanted.append((c, st or ""))
    if not key and not wanted:
        return None
    sh = _find(s, tenant_id, erp_job_no=erp_job_no, cargora_job_id=cargora_job_id, key=key)
    if sh is None:
        sh = Shipment(tenant_id=tenant_id, source=source, created_by_name=by)
        s.add(sh)
    for k, v in (("erp_job_no", erp_job_no), ("bl_no", bl_no), ("mbl_no", mbl_no), ("pod_code", pod_code),
                 ("party_name", party_name), ("vessel", vessel), ("voyage", voyage)):
        v = (v or "").strip()
        if v and not getattr(sh, k):
            setattr(sh, k, v[:{"party_name": 255, "vessel": 120, "pod_code": 10, "voyage": 40}.get(k, 80)])
    if cargora_job_id and not sh.cargora_job_id:
        sh.cargora_job_id = cargora_job_id
    if eta and not sh.eta:
        sh.eta, sh.eta_source = eta, eta_source or "document"
    be_no = re.sub(r"\.0$", "", str(be_no or "").strip())[:30]
    if be_no:
        sh.be_no, sh.be_date = be_no, _be_date(be_date) or sh.be_date
    s.flush()
    key = bl_key(sh.mbl_no, sh.bl_no) or key
    linked = (s.query(TrackedContainer).join(ShipmentContainer, ShipmentContainer.tracked_container_id == TrackedContainer.id)
              .filter(ShipmentContainer.shipment_id == sh.id).all())
    bl_only = next((t for t in linked if not t.container_no), None)
    items = wanted or ([] if any(t.bl_key == key for t in linked) else [("", "")])
    for cno, size in items:
        tc = s.query(TrackedContainer).filter(TrackedContainer.container_no == cno, TrackedContainer.bl_key == key).first()
        if tc is None and cno and bl_only is not None and bl_only.bl_key == key:
            tc, bl_only = bl_only, None              # the BL-only line becomes this container (keeps its events)
            tc.container_no = cno
            if tc.stage == "STOPPED":
                tc.active, tc.next_check_at = True, at
        elif tc is None:
            tc = TrackedContainer(container_no=cno, bl_key=key, stage="WAIT_IGM", stage_since=at, next_check_at=at)
            s.add(tc)
            s.flush()
            src = next((t for t in linked if t.bl_key == key and t.id != tc.id), None)
            if cno and src is not None:
                _copy_line_events(s, src, tc)
        for k, v in (("bl_no", sh.bl_no), ("mbl_no", sh.mbl_no), ("pod_code", sh.pod_code), ("vessel", sh.vessel),
                     ("voyage", sh.voyage)):
            if v and not getattr(tc, k):
                setattr(tc, k, v)
        if eta and tc.eta is None:
            tc.eta, tc.eta_source = eta, eta_source or "document"
        link = s.query(ShipmentContainer).filter(ShipmentContainer.shipment_id == sh.id,
                                                  ShipmentContainer.tracked_container_id == tc.id).first()
        if link is None:
            s.add(ShipmentContainer(tenant_id=tenant_id, shipment_id=sh.id, tracked_container_id=tc.id, size_type=size))
        elif size and not link.size_type:
            link.size_type = size
        s.flush()
        linked = list({t.id: t for t in linked + [tc]}.values())
    if commit:
        s.commit()
    return sh
