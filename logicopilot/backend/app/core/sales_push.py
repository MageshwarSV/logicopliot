"""Sales portal phone app notifications (2026-12-05). The portal installs as a phone app (PWA:
frontend/public/sales.webmanifest + sales-sw.js); a team member taps "Turn on notifications" and the
phone's subscription is kept in SalesPushSubscription. Messages go out through app/core/web_push.py.

When we send (each to the one person it concerns, never to the whole team):
  on an event   a meeting booked for you by someone else; a lead given to you by someone else;
                the collecting agent finished the run you started
  on a schedule (loop every 5 minutes, one process sends - like the support alerts)
                09:00 IST morning summary: calls due and late today
                demos you conduct or booked: 09:00 all of today's in one message; 1 hour before each
                a call-back you own is due now
Every message carries the app-icon number = the leads waiting in Focus.
The same messages also reach the Cargora Support phone app (2026-12-21: a sales login sees only Sales
there) through its Expo push (app/core/support_app.send_push) - only to that person's own phones; the
desk's "every support phone" alerts never go to a sales login (support_app._tokens: role support).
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
HOUR_LEAD = timedelta(minutes=62)         # "in 1 hour" (a pass every 5 minutes: 57-62 minutes before)
from app.models.sales import OPEN_STAGES  # noqa: E402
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
    """The app-icon number: this person's open follow-ups due today or late."""
    return calls_due(db, user_id, now)


def calls_due(db: Session, user_id: str, now: datetime | None = None, late_only: bool = False) -> int:
    """Open follow-ups of this person due by the end of today (late_only: due before today)."""
    from app.models.sales import SalesFollowUp

    start, end = _day_bounds(now or datetime.now(timezone.utc))
    return db.query(SalesFollowUp).filter(SalesFollowUp.owner_id == user_id, SalesFollowUp.status == "open",
                                          SalesFollowUp.due_at < (start if late_only else end)).count()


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


def app_users(db: Session, user_ids: list[str] | None = None) -> list[str]:
    """Sales team members (sales role or Super Admin) with the Cargora Support phone app signed in."""
    from app.models.support_app import SupportDevice
    from app.models.user import SALES, SUPER_ADMIN, User

    q = (db.query(SupportDevice.user_id).join(User, User.id == SupportDevice.user_id)
         .filter(User.is_active.is_(True), User.role.in_((SALES, SUPER_ADMIN))))
    if user_ids is not None:
        q = q.filter(SupportDevice.user_id.in_(user_ids))
    return [u for (u,) in q.distinct().all() if u]


def _to_app(db: Session, uid: str, title: str, body: str, url: str) -> int:
    from app.core import support_app

    return support_app.send_push(db, title, body, {"sales_url": url}, user_ids=[uid])


def notify(db: Session, user_ids: list[str], title: str, body: str, url: str = "/sales/", tag: str = "",
           client: httpx.Client | None = None, now: datetime | None = None) -> int:
    """Send to every phone of these people (the web app's and the Support phone app's), each with their
    own icon number. Never raises."""
    from app.models.sales import SalesPushSubscription

    total = 0
    try:
        people = list(dict.fromkeys(u for u in user_ids if u))
        with_app = set(app_users(db, people)) if people else set()
        for uid in people:
            subs = db.query(SalesPushSubscription).filter(SalesPushSubscription.user_id == uid).all()
            if subs:
                msg = {"title": title, "body": body, "url": url, "tag": tag, "badge": badge_for(db, uid, now)}
                total += send_to(db, subs, msg, client)[0]
            if uid in with_app:
                total += _to_app(db, uid, title, body, url)
    except Exception:  # noqa: BLE001 - a push problem must not break what triggered it
        log.exception("sales push failed")
        db.rollback()
    return total


def notify_later(session_factory: sessionmaker, user_ids: list[str], title: str, body: str, url: str = "/sales/",
                 tag: str = "") -> None:
    """For BackgroundTasks: after the reply has gone, in its own session."""
    if not any(user_ids):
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
    from app.models.sales import SalesAppointment, SalesFollowUp, SalesLead, SalesPushSubscription

    now = _aware(now) or datetime.now(timezone.utc)
    web = [u for (u,) in db.query(SalesPushSubscription.user_id).distinct().all() if u] if configured() else []
    users = list(dict.fromkeys(web + app_users(db)))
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
            due = calls_due(db, uid, now)
            late = calls_due(db, uid, now, late_only=True)
            if not due:
                continue          # nothing to say today - claimed, so not asked again
            text = f"{due} follow-up{'s' if due != 1 else ''} due" + (f" ({late} late)" if late else "")
            sent += notify(db, [uid], "Good morning - your day", text + ".", "/sales/", "digest", client, now)

    # 2. Demos, to who conducts one and who booked it (Senthil, 30 Dec 2026): at 09:00 one message with all of
    # today's demos, and an hour before each one
    demos = db.query(SalesAppointment).filter(SalesAppointment.status == "planned", SalesAppointment.at > now,
                                              SalesAppointment.at < max(end, now + HOUR_LEAD)).order_by(SalesAppointment.at).all()
    names = dict(db.query(SalesLead.id, SalesLead.company).filter(SalesLead.id.in_({a.lead_id for a in demos})).all()) if demos else {}
    theirs: dict[str, list] = {}
    for a in demos:
        for uid in dict.fromkeys(u for u in (a.with_id, a.booked_by_id) if u in users):
            theirs.setdefault(uid, []).append(a)

    def line(a, uid: str) -> str:
        where = "online" if a.demo_type == "online" else "at their office"
        return (f"{_hm(_aware(a.at))} {names.get(a.lead_id, 'a lead')} ({where})"
                + (f", by {a.with_name}" if a.with_name and uid != a.with_id else ""))
    for uid, mine in theirs.items():
        today_ = [a for a in mine if _aware(a.at) < end]
        if today_ and now.astimezone(IST).hour >= DIGEST_HOUR and claim(db, f"demos:{uid}:{today}"):
            n = len(today_)
            sent += notify(db, [uid], f"{n} demo{'s' if n != 1 else ''} today", "\n".join(line(a, uid) for a in today_),
                           "/sales/demo", "demos-today", client, now)
        for a in mine:
            at = _aware(a.at)
            if at - now > HOUR_LEAD or not claim(db, f"meet:{a.id}:{uid[:8]}:{at.isoformat()}"):
                continue
            mins = round((at - now).total_seconds() / 60)
            missing = " No meeting link yet." if a.demo_type == "online" and not a.place else ""
            sent += notify(db, [uid], "Demo in 1 hour" if mins > 50 else f"Demo in {mins} minutes",
                           f"{line(a, uid)}. Please be available.{missing}", "/sales/demo", f"meet-{a.id}", client, now)

    # 3. A follow-up you own is due now (within the last check window; older ones are in the summary)
    due = db.query(SalesFollowUp).filter(SalesFollowUp.owner_id.in_(users), SalesFollowUp.status == "open",
                                         SalesFollowUp.due_at <= now,
                                         SalesFollowUp.due_at > now - timedelta(seconds=CHECK_EVERY * 2)).all()
    for f in due:
        at = _aware(f.due_at)
        if not claim(db, f"fu:{f.id}:{at.isoformat()}"):
            continue
        lead = db.get(SalesLead, f.lead_id)
        if lead is None or lead.stage not in OPEN_STAGES:
            continue
        body = lead.company + (f" - {f.note}" if f.note else "")
        sent += notify(db, [f.owner_id], f"{f.kind.title()} due now", body, f"/sales/lead/{lead.id}", f"fu-{f.id}", client, now)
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
    """main.py, website / all-in-one processes. Idempotent; never raises. Runs without web-push keys too:
    the Support phone app's sales logins get the same reminders (check_once finds nobody -> one quick query)."""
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
                if _take_lock():
                    db = SessionLocal()
                    try:
                        check_once(db)
                        from app.core import sales_customer_remind
                        sales_customer_remind.send_due(db)
                    finally:
                        db.close()
            except Exception:  # noqa: BLE001 - notifications must never hurt the app
                log.exception("sales push check failed")
            time.sleep(CHECK_EVERY)

    threading.Thread(target=_loop, daemon=True, name="sales-push").start()
