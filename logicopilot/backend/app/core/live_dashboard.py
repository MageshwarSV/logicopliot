"""The live dashboard (Tenant Admin > Live) and its TV mode: what is happening with the customer's
shipments TODAY, in a broker's words - received, done, what needs attention, where work is waiting,
the busiest clients, this week. India time.

Job states come from the Jobs list's own words (app.api.v1.jobs._outer_status), grouped:

  Missing Documents                      -> attention: waiting for documents
  Failed                                 -> attention: not entered in the ERP
  Possible Duplicate / Duplicate         -> attention: possible duplicate to check
  Document Capture, AI - Processing ...  -> work: being read
  GK1 Review / GK1 Reviewing             -> work: checklist being prepared
  Pending GK2 Approval, IRN ...          -> work: waiting approval
  Ready for Submission, ERP entry ...    -> work: going into the ERP
  AI - ERP Submitted                     -> done

"Open" jobs are those not done, created in the last OPEN_DAYS days. "Arriving soon": an open job
whose ETA is today or tomorrow. Counts are cached per customer for CACHE_SECONDS, so many screens
refreshing never weigh on job processing. The TV payload carries counts only - no client names.
"""
from __future__ import annotations

import threading
import time
from collections import Counter
from datetime import date, datetime, time as dtime, timedelta, timezone

from sqlalchemy import or_
from sqlalchemy.orm import Session

IST = timezone(timedelta(hours=5, minutes=30))
OPEN_DAYS = 30
CACHE_SECONDS = 30
_cache: dict[str, tuple[float, dict]] = {}
_lock = threading.Lock()

GROUPS = {
    "Missing Documents": "waiting_documents",
    "Failed": "not_entered",
    "Possible Duplicate": "duplicates", "Duplicate": "duplicates",
    "Document Capture": "reading", "AI - Processing": "reading", "AI - Re-Extraction": "reading",
    "GK1 Review": "checklist", "GK1 Reviewing": "checklist",
    "Pending GK2 Approval": "approval", "IRN Document Process": "approval",
    "Ready for Submission": "to_erp", "AI - Preparing for ERP": "to_erp", "ERP Entry Process Started": "to_erp",
    "Submitted": "to_erp",
    "AI - ERP Submitted": "done",
}


def _day_bounds(d: date) -> tuple[datetime, datetime]:
    lo = datetime.combine(d, dtime.min, tzinfo=IST).astimezone(timezone.utc)
    return lo, lo + timedelta(days=1)


def _ist_day(dt: datetime | None) -> date | None:
    if dt is None:
        return None
    return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).astimezone(IST).date()


def _entered(job) -> datetime | None:
    """When the job went into the ERP (its first successful entry), or None."""
    if (job.erp_status or "") != "ok":
        return None
    return job.erp_first_submitted_at or job.erp_submitted_at


def build(db: Session, tenant_id: str, now: datetime | None = None) -> dict:
    """The dashboard's numbers for one customer (uncached; see live())."""
    from app.api.v1.jobs import _outer_status
    from app.core import skill_party
    from app.models.job import Job
    from app.models.template_group import TemplateGroup

    now = now or datetime.now(timezone.utc)
    today = now.astimezone(IST).date()
    t_lo, t_hi = _day_bounds(today)
    week_lo, _ = _day_bounds(today - timedelta(days=6))
    open_lo, _ = _day_bounds(today - timedelta(days=OPEN_DAYS))
    stream_of = {g.id: (g.mode or "") for g in db.query(TemplateGroup).filter(TemplateGroup.tenant_id == tenant_id)}

    jobs = db.query(Job).filter(Job.tenant_id == tenant_id, or_(Job.created_at >= open_lo, Job.erp_submitted_at >= week_lo)).all()
    received_today = [j for j in jobs if j.created_at and _ist_day(j.created_at) == today]
    done_today = [j for j in jobs if _ist_day(_entered(j)) == today]

    attention = Counter()
    work = Counter()
    arriving: list = []
    soon = {today.isoformat(), (today + timedelta(days=1)).isoformat()}
    for j in jobs:
        if _entered(j) is not None or j.status == "completed" or j.gk2_status == "submitted":
            continue
        if not j.created_at or j.created_at.replace(tzinfo=j.created_at.tzinfo or timezone.utc) < open_lo:
            continue
        try:
            word = _outer_status(db, j)
        except Exception:  # noqa: BLE001 - one odd job never blanks the dashboard
            continue
        group = GROUPS.get(word, "checklist")
        if group == "done":
            continue
        if group in ("waiting_documents", "not_entered", "duplicates"):
            attention[group] += 1
        else:
            work[group] += 1
        if (j.eta_date or "")[:10] in soon:
            arriving.append(j)
    attention["arriving_soon"] = len(arriving)

    def by_stream(rows) -> dict:
        return dict(Counter(stream_of.get(j.group_id, "") or "Other" for j in rows))

    vals = skill_party.job_values(db, [j.id for j in received_today], None,
                                  extra=tuple(skill_party.labels_for("Air Export")) + tuple(skill_party.labels_for("Air Import")))
    clients = Counter()
    for j in received_today:
        name = skill_party.party_from(vals.get(j.id, {}), stream_of.get(j.group_id, ""))
        if name:
            clients[name] += 1

    week = []
    for i in range(6, -1, -1):
        d = today - timedelta(days=i)
        week.append({"day": d.isoformat(),
                     "received": sum(1 for j in jobs if j.created_at and _ist_day(j.created_at) == d),
                     "done": sum(1 for j in jobs if _ist_day(_entered(j)) == d)})
    branches = Counter()
    for j in done_today:
        no = str(((j.erp_captured or {}).get("ERP_Job_No") or {}).get("value") or "") if isinstance(j.erp_captured, dict) else ""
        branches[no.split("/", 1)[0] if "/" in no else "Other"] += 1
    return {
        "date": today.isoformat(), "updated_at": now.isoformat(),
        "received": len(received_today), "received_by_stream": by_stream(received_today),
        "done": len(done_today), "done_by_stream": by_stream(done_today), "done_by_branch": dict(branches),
        "attention": {k: attention.get(k, 0) for k in ("arriving_soon", "waiting_documents", "not_entered", "duplicates")},
        "work": {k: work.get(k, 0) for k in ("reading", "checklist", "approval", "to_erp")},
        "top_clients": [{"name": n, "jobs": c} for n, c in clients.most_common(5)],
        "week": week,
        "_received_yesterday": week[-2]["received"] if len(week) > 1 else 0,
        "_done_yesterday": week[-2]["done"] if len(week) > 1 else 0,
    }


def live(db: Session, tenant_id: str) -> dict:
    """build(), cached for CACHE_SECONDS per customer."""
    with _lock:
        hit = _cache.get(tenant_id)
        if hit and time.time() - hit[0] < CACHE_SECONDS:
            return hit[1]
    out = build(db, tenant_id)
    out["yesterday"] = {"received": out.pop("_received_yesterday"), "done": out.pop("_done_yesterday")}
    with _lock:
        _cache[tenant_id] = (time.time(), out)
    return out


def for_tv(data: dict) -> dict:
    """The TV's copy: counts only - no client names."""
    return {k: v for k, v in data.items() if k != "top_clients"}


# ------------------------------------------------------------------------------- TV screen links

def new_token() -> str:
    import secrets

    return secrets.token_urlsafe(24)


def token_hash(token: str) -> str:
    import hashlib

    return hashlib.sha256(token.encode()).hexdigest()
