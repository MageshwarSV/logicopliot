"""Is tracking working? (T7, the pilot): each site's answers in the last hours, the worker keeping up,
and per customer where the shipments came from, where they are and what reached the ERP.
Read-only - for the SaaS Admin's panel, the customer's page status and tools/pilot.py."""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import func
from sqlalchemy.orm import Session

from tracking import views
from tracking.engine import rules
from tracking.models import ErpWriteback, Shipment, ShipmentContainer, SiteCheck, TrackedContainer

SITES = ("icegate", "ldb", "dpw", "citpl", "adani_kattupalli", "adani_ennore")
BEHIND = timedelta(hours=2)          # a check due longer ago than this = the worker is not keeping up
KEEP_CHECKS_DAYS = 90


def _aware(d):
    return d if d is None or d.tzinfo else d.replace(tzinfo=rules.timezone.utc)


def sites(s: Session, hours: int = 24) -> list[dict]:
    since = rules.now() - timedelta(hours=hours)
    out = []
    for site in SITES:
        rows = (s.query(SiteCheck.result, func.count(), func.avg(SiteCheck.seconds))
                .filter(SiteCheck.site == site, SiteCheck.created_at >= since).group_by(SiteCheck.result).all())
        n = {r: c for r, c, _ in rows}
        total = sum(n.values())
        secs = [(a or 0) * c for _, c, a in rows]
        last_err = (s.query(SiteCheck).filter(SiteCheck.site == site, SiteCheck.result == "error")
                    .order_by(SiteCheck.created_at.desc()).first())
        last_ok = (s.query(func.max(SiteCheck.created_at))
                   .filter(SiteCheck.site == site, SiteCheck.result != "error").scalar())
        errors = n.get("error", 0)
        state = "idle" if total == 0 else "down" if errors == total and total >= 3 else "slow" if errors * 4 > total else "ok"
        out.append({"site": site, "checks": total, "found": n.get("found", 0), "not_yet": n.get("not_yet", 0),
                    "errors": errors, "avg_seconds": round(sum(secs) / total) if total else 0, "state": state,
                    "last_ok_at": _aware(last_ok).isoformat() if last_ok else None,
                    "last_error": (last_err.error or "")[:200] if last_err else "",
                    "last_error_at": _aware(last_err.created_at).isoformat() if last_err else None})
    return out


def worker(s: Session) -> dict:
    now = rules.now()
    last = s.query(func.max(SiteCheck.created_at)).scalar()
    overdue = (s.query(func.count(TrackedContainer.id))
               .filter(TrackedContainer.active.is_(True), TrackedContainer.next_check_at < now - BEHIND).scalar())
    active = s.query(func.count(TrackedContainer.id)).filter(TrackedContainer.active.is_(True)).scalar()
    return {"last_check_at": _aware(last).isoformat() if last else None, "active": active or 0, "overdue": overdue or 0}


def customer(s: Session, tenant_id: str) -> dict:
    rows = views.rows_for(s, tenant_id)
    by_source: dict[str, int] = {}
    for r in rows:
        by_source[r["source"]] = by_source.get(r["source"], 0) + 1
    wb = dict(s.query(ErpWriteback.status, func.count()).filter(ErpWriteback.tenant_id == tenant_id)
              .group_by(ErpWriteback.status).all())
    no_box = (s.query(func.count(ShipmentContainer.id)).join(TrackedContainer, TrackedContainer.id == ShipmentContainer.tracked_container_id)
              .filter(ShipmentContainer.tenant_id == tenant_id, TrackedContainer.container_no == "",
                      TrackedContainer.active.is_(True)).scalar())
    no_job = s.query(func.count(Shipment.id)).filter(Shipment.tenant_id == tenant_id, Shipment.erp_job_no == "").scalar()
    return {"shipments": len(rows), "by_source": by_source, "no_be": sum(1 for r in rows if r["needs_be"]),
            "by_group": {g: sum(1 for r in rows if r["group"] == g) for g in views.GROUPS},
            "writebacks": wb, "without_container_no": no_box or 0, "without_erp_job_no": no_job or 0}


def prune(s: Session) -> int:
    """Site checks older than KEEP_CHECKS_DAYS and phone alerts older than alerts.KEEP_DAYS go (events and
    write-backs are kept)."""
    from tracking import alerts

    n = s.query(SiteCheck).filter(SiteCheck.created_at < rules.now() - timedelta(days=KEEP_CHECKS_DAYS)).delete()
    s.commit()
    return n + alerts.prune(s, rules.now())
