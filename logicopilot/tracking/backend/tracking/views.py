"""What the screens show (T5): a shipment's overall stage from its containers, the stage groups with their
counts, and one shipment in full (events per container, ERP write-back status)."""
from __future__ import annotations

from datetime import timedelta, timezone

from sqlalchemy.orm import Session

from tracking.engine import rules
from tracking.models import BeEvent, CfsCode, ErpWriteback, Event, Shipment, ShipmentContainer, TrackedContainer

RANK = {"NEW": 0, "WAIT_IGM": 0, "WAIT_INWARD": 1, "WAIT_PORT_IN": 2, "WAIT_PORT_OUT": 3, "WAIT_CFS_IN": 4,
        "WAIT_CFS_OUT": 5, "DONE": 6}
GROUP = {"NEW": "igm", "WAIT_IGM": "igm", "WAIT_INWARD": "inward", "WAIT_PORT_IN": "port", "WAIT_PORT_OUT": "port",
         "WAIT_CFS_IN": "cfs", "WAIT_CFS_OUT": "cfs", "DONE": "done", "STOPPED": "attention"}
GROUPS = ("igm", "inward", "port", "cfs", "done", "attention", "stopped")


def overall(stages: list[str]) -> str:
    """The shipment is as far as its slowest container still moving. All stopped = STOPPED (a person
    should look); stopped next to delivered ones counts as delivered."""
    moving = [x for x in stages if x not in ("STOPPED", "DONE")]
    if moving:
        return min(moving, key=lambda x: RANK.get(x, 0))
    if stages and all(x == "STOPPED" for x in stages):
        return "STOPPED"
    return "DONE" if stages else "WAIT_IGM"


def _iso(d):
    return d.isoformat() if d else None


def rows_for(s: Session, tenant_id: str) -> list[dict]:
    """Every shipment of the customer, one dict each, newest first."""
    ships = s.query(Shipment).filter(Shipment.tenant_id == tenant_id).order_by(Shipment.created_at.desc()).all()
    links = (s.query(ShipmentContainer.shipment_id, ShipmentContainer.size_type, TrackedContainer)
             .join(TrackedContainer, TrackedContainer.id == ShipmentContainer.tracked_container_id)
             .filter(ShipmentContainer.tenant_id == tenant_id).all())
    by: dict[str, list] = {}
    tc_ids = set()
    for sid, size, tc in links:
        by.setdefault(sid, []).append((size, tc))
        tc_ids.add(tc.id)
    igm: dict[str, Event] = {}
    inward: set[str] = set()
    for e in s.query(Event).filter(Event.event_type.in_(("IGM", "INWARD")), Event.tracked_container_id.in_(tc_ids or {""})):
        if e.event_type == "IGM":
            igm.setdefault(e.tracked_container_id, e)
        else:
            inward.add(e.tracked_container_id)
    out = []
    for sh in ships:
        boxes = by.get(sh.id, [])
        stage = overall([tc.stage for _, tc in boxes])
        ev = next((igm[tc.id] for _, tc in boxes if tc.id in igm), None)
        arrived = any(tc.id in inward for _, tc in boxes)
        out.append({
            "id": sh.id, "erp_job_no": sh.erp_job_no, "cargora_job_id": sh.cargora_job_id, "party_name": sh.party_name, "mbl_no": sh.mbl_no,
            "hbl_no": sh.bl_no, "pod_code": sh.pod_code, "vessel": sh.vessel, "source": sh.source,
            "eta": _iso(sh.eta), "eta_source": sh.eta_source, "stage": stage, "status": sh.status,
            "group": "stopped" if sh.status == "stopped" else GROUP.get(stage, "igm"),
            "containers": [{"container_no": tc.container_no, "size_type": size, "stage": tc.stage} for size, tc in boxes
                           if tc.container_no],
            "igm_no": ev.igm_no if ev else "", "igm_date": _iso(ev.igm_date) if ev else None,
            "line_no": ev.line_no if ev else "",
            "last_checked_at": _iso(max((tc.last_checked_at for _, tc in boxes if tc.last_checked_at), default=None)),
            "next_check_at": _iso(min((tc.next_check_at for _, tc in boxes if tc.next_check_at and tc.active), default=None)),
            "created_at": _iso(sh.created_at),
            "be_no": sh.be_no, "be_date": sh.be_date or None,
            # T12: how far the BE is (from the ERP's ICEGATE messages) and the ERP job list's own Status
            "be_status": sh.be_status, "be_status_at": _iso(sh.be_status_at), "erp_status": sh.erp_status,
            # no IGM found while the box is already past it (port fallback), or the IGM is overdue - and why
            "igm_note": _igm_note(sh, stage, ev),
            # inward done and the ERP has no Bill of Entry yet: late BE filing charges are near
            "needs_be": arrived and not sh.be_no and sh.status != "stopped" and stage != "DONE",
        })
    return out


def _igm_note(sh: Shipment, stage: str, ev) -> str:
    """Why there is no IGM yet, when it matters: the box is at the port / CFS without one, or it is overdue."""
    if ev is not None or sh.status != "active":
        return ""
    past = stage in ("WAIT_PORT_IN", "WAIT_PORT_OUT", "WAIT_CFS_IN", "WAIT_CFS_OUT", "DONE")
    eta = sh.eta if sh.eta is None or sh.eta.tzinfo else sh.eta.replace(tzinfo=timezone.utc)
    overdue = stage in ("WAIT_IGM", "NEW") and eta is not None and rules.now() > eta + timedelta(days=rules.PORT_FALLBACK_DAYS)
    if not (past or overdue):
        return ""
    if not sh.mbl_no and sh.bl_no:
        return "IGM not found by the HBL - add the MBL"
    if not sh.mbl_no and not sh.bl_no:
        return "No BL - IGM cannot be looked up"
    return "IGM not found on ICEGATE yet"


def matches(row: dict, q: str) -> bool:
    q = q.strip().upper().replace(" ", "")
    if not q:
        return True
    hay = [row["erp_job_no"], row["mbl_no"], row["hbl_no"], row["party_name"], row["igm_no"], row["be_no"]] + \
          [c["container_no"] for c in row["containers"]]
    return any(q in str(x or "").upper().replace(" ", "") for x in hay)


def detail(s: Session, sh: Shipment) -> dict:
    cfs = {c.code: c.name for c in s.query(CfsCode)}
    boxes = (s.query(ShipmentContainer.size_type, TrackedContainer)
             .join(TrackedContainer, TrackedContainer.id == ShipmentContainer.tracked_container_id)
             .filter(ShipmentContainer.shipment_id == sh.id).all())
    containers = []
    for size, tc in boxes:
        events = (s.query(Event).filter(Event.tracked_container_id == tc.id).all())
        events.sort(key=lambda e: (rules.ORDER.index(e.event_type) if e.event_type in rules.ORDER else 99,
                                   e.event_at.isoformat() if e.event_at else ""))
        containers.append({
            "container_no": tc.container_no, "size_type": size, "stage": tc.stage, "active": tc.active,
            "terminal": tc.terminal_site, "last_checked_at": _iso(tc.last_checked_at),
            "next_check_at": _iso(tc.next_check_at) if tc.active else None, "fail_count": tc.fail_count,
            "events": [{"type": e.event_type, "at": _iso(e.event_at), "igm_no": e.igm_no, "line_no": e.line_no,
                        "cfs_code": e.cfs_code, "cfs_name": cfs.get(e.cfs_code, ""), "terminal": e.terminal,
                        "site": e.source_site} for e in events],
        })
    wbs = s.query(ErpWriteback).filter(ErpWriteback.shipment_id == sh.id).order_by(ErpWriteback.created_at).all()
    rows = [r for r in rows_for(s, sh.tenant_id) if r["id"] == sh.id]
    bes = (s.query(BeEvent).filter(BeEvent.shipment_id == sh.id)
           .order_by(BeEvent.event_at.desc().nullslast(), BeEvent.created_at.desc()).limit(50).all())
    return {**(rows[0] if rows else {}), "containers": containers,
            "writebacks": [{"field": w.field, "value": w.value, "status": w.status} for w in wbs],
            "be_events": [{"kind": e.kind, "at": _iso(e.event_at), "transaction": e.transaction, "text": e.text,
                           "error_code": e.error_code} for e in bes]}
