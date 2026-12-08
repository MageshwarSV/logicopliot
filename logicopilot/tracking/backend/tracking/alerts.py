"""Phone alerts (T11): WHAT to tell the operator about a shipment, each alert once.

The host decides WHO gets it (the job's operator) and sends it (operator phone app); this module only
works out the alerts from the tracking data and remembers them (the `alerts` table):

  igm        IGM filed in the last 2 days         "put the IGM no. / date / line in the ERP"
  no_be      inward done, the ERP has no BE yet    late BE filing charges are near
  late_igm   no IGM 3 days after the ETA           ask the shipping line / agent
  attention  tracking stopped by itself            a person should look
  mismatch   the ERP box has a different value     check which one is right
  be_query / be_rejected / be_exam / be_ooc   (T12) from the ERP's ICEGATE messages in the last 2 days:
             customs raised a query (with its text), ICEGATE rejected the BE (with the reason), examination
             ordered, out of charge
  summary    the managers' daily summary (one per customer per India day)

Quiet hours (QUIET_FROM..QUIET_TO, India time): nothing is sent; alerts wait and go out at QUIET_TO.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from tracking import views
from tracking.models import Alert, BeEvent, ErpWriteback, Event, ShipmentContainer
from tracking.readers.base import IST

QUIET_FROM, QUIET_TO = 22, 7          # 10 PM - 7 AM India time
SUMMARY_HOUR = 9                      # managers' daily summary from 9 AM India time
IGM_FRESH = timedelta(days=2)
BE_FRESH = timedelta(days=2)          # BE messages older than this (e.g. the first read) are not announced
BE_ALERTS = {
    "query": ("be_query", "Customs query - {job}", "{text} Reply in the ERP."),
    "rejected": ("be_rejected", "BE rejected - {job}", "ICEGATE: {text}. Correct and file again."),
    "exam": ("be_exam", "Examination ordered - {job}", "Customs ordered an examination of the cargo."),
    "ooc": ("be_ooc", "Out of charge - {job}", "Customs gave out of charge. {text}"),
}         # older IGMs (e.g. on the day alerts are switched on) are not announced
LATE_IGM = timedelta(days=3)
KEEP_DAYS = 90


def _aware(d: datetime | None) -> datetime | None:
    if d is None:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def quiet(now: datetime) -> bool:
    h = now.astimezone(IST).hour
    return h >= QUIET_FROM or h < QUIET_TO


def _job(r: dict) -> str:
    return r["erp_job_no"] or r["hbl_no"] or r["mbl_no"] or "a shipment"


def _day(d: str | None) -> str:
    if not d:
        return ""
    try:
        return datetime.fromisoformat(d).astimezone(IST).strftime("%d-%b-%Y")
    except ValueError:
        return d[:10]


def wanted(s: Session, tenant_id: str, now: datetime) -> list[dict]:
    """Every alert the customer's shipments call for right now (sent or not)."""
    rows = [r for r in views.rows_for(s, tenant_id) if r["status"] == "active"]
    ids = [r["id"] for r in rows]
    fresh: set[str] = set()
    if ids:
        q = (s.query(ShipmentContainer.shipment_id, Event.created_at)
             .join(Event, Event.tracked_container_id == ShipmentContainer.tracked_container_id)
             .filter(ShipmentContainer.shipment_id.in_(ids), Event.event_type == "IGM"))
        fresh = {sid for sid, at in q if _aware(at) and _aware(at) >= now - IGM_FRESH}
    be_events: dict[str, list] = {}
    if ids:
        for ev in s.query(BeEvent).filter(BeEvent.shipment_id.in_(ids), BeEvent.kind.in_(tuple(BE_ALERTS))):
            when = _aware(ev.event_at) or _aware(ev.created_at)          # ICEGATE's own time of the message
            if when and when >= now - BE_FRESH:
                be_events.setdefault(ev.shipment_id, []).append(ev)
    mismatch = {w.shipment_id for w in s.query(ErpWriteback).filter(
        ErpWriteback.tenant_id == tenant_id, ErpWriteback.status == "mismatch")}
    out = []

    def add(r, kind, key, title, body):
        out.append({"kind": kind, "key": key, "shipment_id": r["id"], "erp_job_no": r["erp_job_no"],
                    "cargora_job_id": r.get("cargora_job_id"), "title": title[:120], "body": body})

    for r in rows:
        job = _job(r)
        if r["igm_no"] and r["id"] in fresh:
            line = f", line {r['line_no']}" if r["line_no"] else ""
            add(r, "igm", f"igm:{r['id']}:{r['igm_no']}", f"IGM filed - {job}",
                f"IGM {r['igm_no']} dated {_day(r['igm_date'])}{line}. Put it in the ERP.")
        if r["needs_be"]:
            add(r, "no_be", f"no_be:{r['id']}", f"Arrived, no BE - {job}",
                "Inward is done and the ERP has no Bill of Entry yet. File the BE to avoid late charges.")
        eta = _aware(datetime.fromisoformat(r["eta"])) if r["eta"] else None
        if r["group"] == "igm" and not r["igm_no"] and eta and now > eta + LATE_IGM:
            why = ("There is no MBL and ICEGATE cannot find it by the HBL - add the MBL. Port checks by container "
                   "have started." if not r["mbl_no"] and r["hbl_no"] else "Check with the shipping line.")
            add(r, "late_igm", f"late_igm:{r['id']}", f"No IGM yet - {job}",
                f"ETA was {_day(r['eta'])} and ICEGATE has no IGM. {why}")
        if r["group"] == "attention":
            add(r, "attention", f"attention:{r['id']}", f"Needs a look - {job}",
                "Tracking stopped: the sites gave no answer for a long time. Open it and check.")
        for ev in be_events.get(r["id"], []):
            kind, title, body = BE_ALERTS[ev.kind]
            text = re.sub(r"\s+", " ", ev.text or "").strip()[:180]
            add(r, kind, f"be:{ev.id}", title.format(job=job), body.format(text=text).strip())
        if r["id"] in mismatch:
            add(r, "mismatch", f"mismatch:{r['id']}", f"ERP value differs - {job}",
                "The ERP has a different IGM / inward value from ICEGATE. Check which one is right.")
    return out


def collect(s: Session, tenant_id: str, now: datetime) -> list[Alert]:
    """Records the alerts not seen before (status pending) and returns them."""
    have = {k for (k,) in s.query(Alert.key).filter(Alert.tenant_id == tenant_id)}
    new = []
    for a in wanted(s, tenant_id, now):
        if a["key"] in have:
            continue
        have.add(a["key"])
        row = Alert(tenant_id=tenant_id, created_at=now, updated_at=now, **a)
        s.add(row)
        new.append(row)
    s.commit()
    return new


def pending(s: Session, tenant_id: str) -> list[Alert]:
    return (s.query(Alert).filter(Alert.tenant_id == tenant_id, Alert.status == "pending")
            .order_by(Alert.created_at).all())


def mark(s: Session, alert: Alert, status: str, owner_id: str | None, sent_to: int, now: datetime) -> None:
    alert.status, alert.owner_id, alert.sent_to = status, owner_id, sent_to
    alert.sent_at = now if sent_to else None
    s.commit()


def too_old(alert: Alert, now: datetime) -> bool:
    return (_aware(alert.created_at) or now) < now - timedelta(days=1)


def summary(s: Session, tenant_id: str, now: datetime) -> dict:
    """The managers' daily summary: counts + one short text."""
    rows = [r for r in views.rows_for(s, tenant_id) if r["status"] == "active"]
    day_ago = now - timedelta(days=1)
    alerts = s.query(Alert).filter(Alert.tenant_id == tenant_id, Alert.kind != "summary").all()
    recent = [a for a in alerts if _aware(a.created_at) >= day_ago]
    counts = {
        "new_igm": sum(1 for a in recent if a.kind == "igm"),
        "no_be": sum(1 for r in rows if r["needs_be"]),
        "late_igm": sum(1 for r in rows if r["group"] == "igm" and not r["igm_no"] and r["eta"]
                        and now > _aware(datetime.fromisoformat(r["eta"])) + LATE_IGM),
        "attention": sum(1 for r in rows if r["group"] == "attention"),
        "no_owner": sum(1 for a in recent if a.status == "no_owner"),
        "be_query": sum(1 for a in recent if a.kind == "be_query"),
        "be_ooc": sum(1 for a in recent if a.kind == "be_ooc"),
        "tracking": len(rows),
    }
    parts = [f"{counts['new_igm']} new IGM", f"{counts['no_be']} arrived without BE",
             f"{counts['late_igm']} IGM late", f"{counts['attention']} need a look"]
    if counts["be_query"]:
        parts.append(f"{counts['be_query']} customs queries")
    if counts["be_ooc"]:
        parts.append(f"{counts['be_ooc']} out of charge")
    if counts["no_owner"]:
        parts.append(f"{counts['no_owner']} alerts had no operator")
    return {"counts": counts, "title": f"Tracking today - {counts['tracking']} shipments",
            "body": ", ".join(parts) + "."}


def claim_summary(s: Session, tenant_id: str, now: datetime) -> Alert | None:
    """Today's summary row, if it is time (after SUMMARY_HOUR, India) and not yet claimed; else None."""
    local = now.astimezone(IST)
    if local.hour < SUMMARY_HOUR or quiet(now):
        return None
    key = f"summary:{local.date().isoformat()}"
    if s.query(Alert.id).filter(Alert.tenant_id == tenant_id, Alert.key == key).first():
        return None
    sm = summary(s, tenant_id, now)
    row = Alert(tenant_id=tenant_id, key=key, kind="summary", title=sm["title"], body=sm["body"], created_at=now,
                updated_at=now)
    s.add(row)
    s.commit()
    return row


def recent(s: Session, tenant_id: str, owner_ids: set[str] | None = None, limit: int = 30) -> list[dict]:
    """Newest alerts of a customer (owner_ids = only these people's; None = all)."""
    q = s.query(Alert).filter(Alert.tenant_id == tenant_id, Alert.status != "pending")
    if owner_ids is not None:
        q = q.filter(Alert.owner_id.in_(owner_ids or {""}))
    return [{"id": a.id, "kind": a.kind, "title": a.title, "body": a.body, "shipment_id": a.shipment_id or None,
             "erp_job_no": a.erp_job_no, "status": a.status,
             "at": (_aware(a.sent_at) or _aware(a.created_at)).isoformat()}
            for a in q.order_by(Alert.created_at.desc()).limit(limit)]


def prune(s: Session, now: datetime) -> int:
    n = s.query(Alert).filter(Alert.created_at < now - timedelta(days=KEEP_DAYS)).delete()
    s.commit()
    return n
