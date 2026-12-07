"""A site's answer -> events (each once), the container's stage, its next check, ERP write-backs.

- every check is logged (site_checks) for health and alerts;
- error: the container is checked again with backoff (30 min, 1 h, 2 h, 4 h);
- found: new events are recorded once (dedupe key); a terminal seen once is remembered for the next
  checks; ICEGATE's port fills an empty port; an IGM with no ETA known sets the expected arrival;
- every shipment of a container that has an ERP job no. gets ERP write-back rows (IGM no. / date /
  line, inward date) - pending until the write-back step fills the ERP box (only if empty).
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy.orm import Session

from tracking.engine import rules
from tracking.models import ErpWriteback, Event, Shipment, ShipmentContainer, SiteCheck, TrackedContainer
from tracking.readers.base import IST, ReaderResult


def _key(tc_id: str, e) -> str:
    return "|".join([tc_id, e.event_type, e.event_at.isoformat() if e.event_at else "", e.igm_no, e.line_no, e.cfs_code])[:200]


def _writebacks(s: Session, tc: TrackedContainer, e) -> None:
    fields = []
    if e.event_type == "IGM":
        fields = [("igm_no", e.igm_no), ("igm_date", e.igm_date.astimezone(IST).date().isoformat() if e.igm_date else ""),
                  ("line_no", e.line_no)]
    elif e.event_type == "INWARD" and e.event_at:
        fields = [("inward_date", e.event_at.astimezone(IST).date().isoformat())]     # the India date, as the ERP shows it
    if not fields:
        return
    ships = (s.query(Shipment).join(ShipmentContainer, ShipmentContainer.shipment_id == Shipment.id)
             .filter(ShipmentContainer.tracked_container_id == tc.id, Shipment.erp_job_no != "").all())
    for sh in ships:
        for field, value in fields:
            if not value:
                continue
            if s.query(ErpWriteback.id).filter(ErpWriteback.shipment_id == sh.id, ErpWriteback.field == field,
                                               ErpWriteback.value == value).first():
                continue
            s.add(ErpWriteback(tenant_id=sh.tenant_id, shipment_id=sh.id, erp_job_no=sh.erp_job_no, field=field, value=value))


def apply_result(s: Session, tc: TrackedContainer, r: ReaderResult, *, at: datetime, seconds: int = 0) -> int:
    """Apply one site's answer. Returns the number of NEW events. Commits."""
    s.add(SiteCheck(site=r.site, tracked_container_id=tc.id, result=r.status, seconds=seconds, error=r.error or ""))
    tc.last_checked_at = at
    if r.status == "error":
        tc.fail_count += 1
        tc.next_check_at = at + rules.retry_after(tc.fail_count)
        s.commit()
        return 0
    new = 0
    for e in r.events:
        k = _key(tc.id, e)
        if s.query(Event.id).filter(Event.dedupe_key == k).first():
            continue
        s.add(Event(tracked_container_id=tc.id, event_type=e.event_type, event_at=e.event_at, igm_no=e.igm_no,
                    igm_date=e.igm_date, line_no=e.line_no, cfs_code=e.cfs_code, terminal=e.terminal,
                    source_site=r.site, raw=r.raw or None, dedupe_key=k))
        new += 1
        _writebacks(s, tc, e)
        if e.event_type == "IGM" and tc.eta is None and e.igm_date:
            tc.eta, tc.eta_source = e.igm_date, "igm"
    if r.status == "found" and r.site in rules.TERMINALS and any(e.event_type.startswith("PORT") for e in r.events):
        tc.terminal_site = r.site
    if r.found_port and not tc.pod_code:
        tc.pod_code = r.found_port[:10]
    tc.fail_count = 0
    s.flush()
    seen = {t for (t,) in s.query(Event.event_type).filter(Event.tracked_container_id == tc.id)}
    stage = rules.stage_for(seen)
    if stage != tc.stage:
        tc.stage, tc.stage_since = stage, at
    nxt, stage = rules.next_check(tc.stage, at=at, created_at=tc.created_at, eta=tc.eta, stage_since=tc.stage_since)
    tc.stage, tc.next_check_at = stage, nxt
    if stage in ("DONE", "STOPPED"):
        tc.active = False
    s.commit()
    return new
