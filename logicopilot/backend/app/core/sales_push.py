"""Sales portal phone app notifications (2026-12-05). The portal installs as a phone app (PWA:
frontend/public/sales.webmanifest + sales-sw.js); a team member taps "Turn on notifications" and the
phone's subscription is kept in SalesPushSubscription. Messages go out through app/core/web_push.py.

When we send (each to the one person it concerns, never to the whole team):
  on an event   a meeting booked for you by someone else; a lead given to you by someone else;
                the collecting agent finished the run you started
  on a schedule (loop every 5 minutes, one process sends - like the support alerts)
                09:00 IST morning summary: your meetings, calls due and late today
                30 minutes before a meeting you go to
                a call-back you own is due now
Every message carries the app-icon number = the leads waiting in Focus.
A push problem never breaks the request or the loop that triggered it."""
from __future__ import annotations

import fcntl
import hashlib
import logging
import os
import threading
import time
from datetime import datetime, time as dtime, timedelta, timezone
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.core import web_push
from app.core.config import get_settings

log = logging.getLogger(__name__)
IST = ZoneInfo("Asia/Kolkata")
CHECK_EVERY = 300
DIGEST_HOUR = 9
MEETING_LEAD = timedelta(minutes=30)
OPEN_STAGES = ("new", "called", "qualified", "appointment", "demo", "pilot")
LOCK_KEY = "sales_push:lock"


def configured() -> bool:
    st = get_settings()
    return bool(st.sales_push_vapid_public and st.sales_push_vapid_private)


def endpoint_hash(endpoint: str) -> str:
    return hashlib.sha256(endpoint.encode()).hexdigest()


def _aware(d: datetime | None) -> datetime | None:
    return None if d is None else (d if d.tzinfo else d.replace(tzinfo=timezone.utc))


def _day_bounds(now: datetime) -> tuple[datetime, datetime]:
    start = datetime.combine(now.astimezone(IST).date(), dtime.min, tzinfo=IST)
    return start.astimezone(timezone.utc), (start + timedelta(days=1)).astimezone(timezone.utc)


def badge_for(db: Session, user_id: str, now: datetime | None = None) -> int:
    """The app-icon number: the leads waiting in the phone's Focus (app/core/sales_goal.py queue)."""
    from app.core import sales_goal

    return len(sales_goal.queue(db, now))


def calls_due(db: Session, user_id: str, now: datetime | None = None) -> int:
    """Calls due for this person today, late ones included (the morning summary)."""
    from app.models.sales import SalesLead

    _, end = _day_bounds(now or datetime.now(timezone.utc))
    return db.query(SalesLead).filter(SalesLead.owner_id == user_id, SalesLead.stage.in_(OPEN_STAGES),
                                      SalesLead.do_not_call.is_(False), SalesLead.next_action_at.isnot(None),
                                      SalesLead.next_action_at < end).count()


def new_client() -> httpx.Client:
    """The HTTP client for push services (tests swap it)."""
    return httpx.Client()


def send_to(db: Session, subs: list, message: dict, client: httpx.Client | None = None) -> tuple[int, int]:
    """Send one message to these subscriptions. Gone ones (404 / 410) are deleted. Returns (sent, failed)."""
    if not subs or not configured():
        return 0, 0
    st = get_settings()
    own = client is None
    client = client or new_client()
    sent = failed = 0
    try:
        for s in subs:
            try:
                code = web_push.send(client, s.endpoint, s.p256dh, s.auth, message, public_b64=st.sales_push_vapid_public,
                                     private_b64=st.sales_push_vapid_private, subject=st.sales_push_subject)
            except (httpx.HTTPError, ValueError) as e:
                log.warning("sales push to %s failed: %s", s.id, e)
                code = 0
            if 200 <= code < 300:
                sent += 1
                s.fail_count, s.last_ok_at = 0, datetime.now(timezone.utc)
            else:
                failed += 1
                if code in (404, 410) or s.fail_count >= 20:
                    db.delete(s)
                else:
                    s.fail_count += 1
        db.commit()
    finally:
        if own:
            client.close()
    return sent, failed


def notify(db: Session, user_ids: list[str], title: str, body: str, url: str = "/sales/", tag: str = "",
           client: httpx.Client | None = None, now: datetime | None = None) -> int:
    """Send to every phone of these people, each with their own icon number. Never raises."""
    from app.models.sales import SalesPushSubscription

    total = 0
    try:
        for uid in dict.fromkeys(u for u in user_ids if u):
            subs = db.query(SalesPushSubscription).filter(SalesPushSubscription.user_id == uid).all()
            if subs:
                msg = {"title": title, "body": body, "url": url, "tag": tag, "badge": badge_for(db, uid, now)}
                total += send_to(db, subs, msg, client)[0]
    except Exception:  # noqa: BLE001 - a push problem must not break what triggered it
        log.exception("sales push failed")
        db.rollback()
    return total


def notify_later(session_factory: sessionmaker, user_ids: list[str], title: str, body: str, url: str = "/sales/",
                 tag: str = "") -> None:
    """For BackgroundTasks: after the reply has gone, in its own session."""
    if not configured() or not any(user_ids):
        return
    db = session_factory()
    try:
        notify(db, user_ids, title, body, url, tag)
    finally:
        db.close()


def claim(db: Session, key: str) -> bool:
    """True the first time a scheduled message is claimed (the mark is written first)."""
    from app.models.sales import SalesPushLog

    db.add(SalesPushLog(ref_key=key[:200]))
    try:
        db.commit()
        return True
    except IntegrityError:
        db.rollback()
        return False


def _hm(d: datetime) -> str:
    return d.astimezone(IST).strftime("%I:%M %p").lstrip("0")


def check_once(db: Session, now: datetime | None = None, client: httpx.Client | None = None) -> int:
    """One pass of the schedule. Only people with a phone subscribed are considered - nothing is marked
    sent for someone who could not receive it. Each message is claimed (SalesPushLog) before it is sent,
    so two processes or a restart never send it twice. Returns how many notifications went out."""
    from app.models.sales import SalesAppointment, SalesLead, SalesPushSubscription

    if not configured():
        return 0
    now = _aware(now) or datetime.now(timezone.utc)
    users = [u for (u,) in db.query(SalesPushSubscription.user_id).distinct().all() if u]
    if not users:
        return 0
    start, end = _day_bounds(now)
    today = now.astimezone(IST).date().isoformat()
    sent = 0

    # 1. 09:00 IST morning summary (any pass from 09:00 to the end of the day, once per day)
    if now.astimezone(IST).hour >= DIGEST_HOUR:
        for uid in users:
            if not claim(db, f"digest:{uid}:{today}"):
                continue
            meets = db.query(SalesAppointment).filter(SalesAppointment.with_id == uid,
                                                      SalesAppointment.status == "planned",
                                                      SalesAppointment.at >= start, SalesAppointment.at < end).count()
            due = calls_due(db, uid, now)
            late = db.query(SalesLead).filter(SalesLead.owner_id == uid, SalesLead.stage.in_(OPEN_STAGES),
                                              SalesLead.do_not_call.is_(False), SalesLead.next_action_at.isnot(None),
                                              SalesLead.next_action_at < start).count()
            if not meets and not due:
                continue          # nothing to say today - claimed, so not asked again
            parts = []
            if meets:
                parts.append(f"{meets} meeting{'s' if meets != 1 else ''}")
            if due:
                parts.append(f"{due} call{'s' if due != 1 else ''} to make" + (f" ({late} late)" if late else ""))
            try:
                from app.core import sales_goal

                g = sales_goal.get_goal(db)
                goal_line = f" Goal: {sales_goal.won_in_goal(db, g)} of {g.target} customers."
            except Exception:  # noqa: BLE001
                goal_line = ""
            sent += notify(db, [uid], "Good morning - your day", ", ".join(parts) + "." + goal_line, "/sales/", "digest", client, now)

    # 2. 30 minutes before a meeting you go to
    soon = db.query(SalesAppointment).filter(SalesAppointment.with_id.in_(users), SalesAppointment.status == "planned",
                                             SalesAppointment.at > now, SalesAppointment.at <= now + MEETING_LEAD).all()
    for a in soon:
        at = _aware(a.at)
        if not claim(db, f"meet:{a.id}:{at.isoformat()}"):
            continue
        lead = db.get(SalesLead, a.lead_id)
        name = lead.company if lead else "a lead"
        body = f"{_hm(at)} with {name}" + (f" - {a.place}" if a.place else "")
        sent += notify(db, [a.with_id], "Meeting in 30 minutes", body, f"/sales/lead/{a.lead_id}", f"meet-{a.id}", client, now)

    # 3. A call-back you own is due now (within the last check window; older ones are in the summary)
    due = db.query(SalesLead).filter(SalesLead.owner_id.in_(users), SalesLead.stage.in_(OPEN_STAGES),
                                     SalesLead.do_not_call.is_(False), SalesLead.next_action_at.isnot(None),
                                     SalesLead.next_action_at <= now,
                                     SalesLead.next_action_at > now - timedelta(seconds=CHECK_EVERY * 2)).all()
    for lead in due:
        at = _aware(lead.next_action_at)
        if not claim(db, f"due:{lead.id}:{at.isoformat()}"):
            continue
        body = lead.company + (f" - {lead.next_action_note}" if lead.next_action_note else "")
        sent += notify(db, [lead.owner_id], "Call back now", body, f"/sales/lead/{lead.id}", f"due-{lead.id}", client, now)
    return sent


# ---------------------------------------------------------------- loop

_guard = threading.Lock()
_started = False
_lock_file = None


def _take_lock() -> bool:
    """One process sends. Redis lock first; a local file lock without Redis."""
    global _lock_file
    try:
        from app.core.erp_redis_queue import _redis

        r = _redis()
        if r is not None:
            return bool(r.set(LOCK_KEY, f"{os.getpid()}", nx=True, ex=CHECK_EVERY - 30))
    except Exception:  # noqa: BLE001
        pass
    try:
        if _lock_file is None:
            _lock_file = open(os.path.join(get_settings().uploads_dir or ".", ".sales_push.lock"), "a")
        fcntl.flock(_lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


def start_loop() -> None:
    """main.py, website / all-in-one processes. Idempotent; never raises. Does nothing without keys."""
    global _started
    from app.core.process_role import role

    with _guard:
        if _started or role() not in ("all", "web"):
            return
        _started = True

    def _loop() -> None:
        from app.db.session import SessionLocal

        time.sleep(60)
        while True:
            try:
                if configured() and _take_lock():
                    db = SessionLocal()
                    try:
                        check_once(db)
                    finally:
                        db.close()
            except Exception:  # noqa: BLE001 - notifications must never hurt the app
                log.exception("sales push check failed")
            time.sleep(CHECK_EVERY)

    threading.Thread(target=_loop, daemon=True, name="sales-push").start()
