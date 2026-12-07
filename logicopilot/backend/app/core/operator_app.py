"""Operator phone app (Container Tracking T11) - who gets a tracking alert, and sending it.

The tracking module works out WHAT to say (tracking/alerts.py, each alert once). Here:
  owner      the Cargora job's assigned operator, else the person who made the job. A shipment with no
             Cargora job behind it (made by hand in the ERP) has no owner: it shows in the managers'
             daily summary instead.
  send       to the owner's registered phones (operator_devices) through Expo push. Only the alert's
             short text and the shipment id go out.
  summary    once a day after 9 AM India time, to the customer's managers / customer admins.
  quiet      10 PM - 7 AM India time nothing is sent; alerts wait and go at 7 AM.
  no phone   the owner has no phone registered: the alert is kept (status no_phone) and shows in the app.
  retry      Expo not answering: tried again every round for a day, then status failed.

run_once() is one round for every customer with tracking on; start_loop() runs it every LOOP_S in the
worker process (singleton, see main.py). Never raises.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)
LOOP_S = 300
APP_ROLES = ("operator", "manager", "tenant_admin")
LEAD_ROLES = ("manager", "tenant_admin")


def owners(db: Session, tenant_id: str, job_ids: set[str]) -> dict[str, str]:
    """Cargora job id -> the user who should get its alerts (active, same customer)."""
    from app.models.job import Job
    from app.models.user import User

    ids = {j for j in job_ids if j}
    if not ids:
        return {}
    rows = db.query(Job.id, Job.assigned_operator_id, Job.created_by_id).filter(
        Job.tenant_id == tenant_id, Job.id.in_(ids)).all()
    want = {jid: (a or c) for jid, a, c in rows if (a or c)}
    ok = {u for (u,) in db.query(User.id).filter(User.id.in_(set(want.values()) or {""}), User.tenant_id == tenant_id,
                                                 User.is_active.is_(True))}
    return {jid: uid for jid, uid in want.items() if uid in ok}


def leads(db: Session, tenant_id: str) -> list[str]:
    from app.models.user import User

    return [u for (u,) in db.query(User.id).filter(User.tenant_id == tenant_id, User.is_active.is_(True),
                                                    User.role.in_(LEAD_ROLES))]


def tokens(db: Session, user_ids: list[str]) -> list[str]:
    from app.models.operator_app import OperatorDevice

    if not user_ids:
        return []
    return [t for (t,) in db.query(OperatorDevice.push_token).filter(OperatorDevice.user_id.in_(user_ids))]


def push(db: Session, toks: list[str], title: str, body: str, data: dict | None = None) -> int:
    """How many phones took it. Phones Expo says are gone are forgotten."""
    from app.core.support_app import _post
    from app.models.operator_app import OperatorDevice

    sent, gone = 0, []
    for i in range(0, len(toks), 100):
        batch = toks[i:i + 100]
        msgs = [{"to": t, "title": title[:100], "body": body[:240], "data": data or {},
                 "sound": "default", "priority": "high", "channelId": "alerts"} for t in batch]
        try:
            for tok, ticket in zip(batch, _post(msgs)):
                if ticket.get("status") == "ok":
                    sent += 1
                elif (ticket.get("details") or {}).get("error") == "DeviceNotRegistered":
                    gone.append(tok)
        except Exception as exc:  # noqa: BLE001 - alerts must never hurt the app
            logger.warning("operator push failed: %s", exc)
    if gone:
        db.query(OperatorDevice).filter(OperatorDevice.push_token.in_(gone)).delete(synchronize_session=False)
        db.commit()
    return sent


def run_tenant(db: Session, ts, tenant_id: str, now: datetime) -> dict:
    from tracking import alerts

    out = {"sent": 0, "no_owner": 0, "no_phone": 0, "summary": 0}
    alerts.collect(ts, tenant_id, now)
    if alerts.quiet(now):
        return out
    todo = alerts.pending(ts, tenant_id)
    who = owners(db, tenant_id, {a.cargora_job_id for a in todo if a.cargora_job_id})
    for a in todo:
        uid = who.get(a.cargora_job_id or "")
        if not uid:
            alerts.mark(ts, a, "no_owner", None, 0, now)
            out["no_owner"] += 1
            continue
        toks = tokens(db, [uid])
        if not toks:
            alerts.mark(ts, a, "no_phone", uid, 0, now)
            out["no_phone"] += 1
            continue
        n = push(db, toks, a.title, a.body, {"kind": a.kind, "shipment_id": a.shipment_id,
                                             "url": f"/tracking?id={a.shipment_id}"})
        if n:
            alerts.mark(ts, a, "sent", uid, n, now)
            out["sent"] += 1
        elif alerts.too_old(a, now):           # Expo kept refusing for a day: give up on this one
            alerts.mark(ts, a, "failed", uid, 0, now)
    sm = alerts.claim_summary(ts, tenant_id, now)
    if sm is not None:
        n = push(db, tokens(db, leads(db, tenant_id)), sm.title, sm.body, {"kind": "summary", "url": "/tracking"})
        alerts.mark(ts, sm, "sent" if n else "no_phone", None, n, now)
        out["summary"] = n
    return out


def run_once(now: datetime | None = None) -> dict:
    """Every customer with tracking on. Returns {tenant_id: counts}."""
    from app.db.session import SessionLocal
    from app.integrations.tracking_host import _import_tracking

    _import_tracking()
    from tracking import db as tdb
    from tracking.models import TenantSettings

    if not tdb.ready()[0]:
        return {}
    now = now or datetime.now(timezone.utc)
    done = {}
    with tdb.session() as ts:
        for (tid,) in ts.query(TenantSettings.tenant_id).filter(TenantSettings.enabled.is_(True)).all():
            try:
                with SessionLocal() as db:
                    done[tid] = run_tenant(db, ts, tid, now)
            except Exception:  # noqa: BLE001 - one customer must not stop the others
                ts.rollback()
                logger.exception("operator alerts failed for %s", tid)
    return done


def start_loop() -> None:
    import threading
    import time

    def _loop() -> None:
        time.sleep(90)
        while True:
            try:
                got = run_once()
                if any(v["sent"] or v["summary"] for v in got.values()):
                    logger.info("operator alerts: %s", got)
            except Exception:  # noqa: BLE001 - the loop must survive anything
                logger.exception("operator alerts loop failed")
            time.sleep(LOOP_S)

    threading.Thread(target=_loop, daemon=True, name="operator-alerts").start()
