"""SaaS Admin > Platform Settings > Automatic Jobs (Senthil, 31 Dec 2026): everything Cargora does by itself, in one list -
at what time, when it last ran, when it runs next. READ ONLY: a job's time is changed on its own page (`page`).

Times come from where each job itself reads them (its saved setting or its module's constant), never typed again here.
What a job does not write down (a check every few minutes that only acts when needed) shows no last run.
A new automatic job gets its line here."""
from __future__ import annotations

import logging
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import func
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)
IST = ZoneInfo("Asia/Kolkata")
FIXED, OFTEN = "fixed", "often"            # at set times of the day / every few minutes, all day
OK, RUNNING, WAITING, FAILED, LATE, OFF, QUIET = "ok", "running", "waiting", "failed", "late", "off", "quiet"
WORST = (FAILED, LATE, RUNNING, WAITING, OK, QUIET, OFF)
GRACE = timedelta(hours=2)                 # a set time passed this long ago without a run = late
BACKUP_AT = "23:45"                        # the database server's own timer (deploy/backup/cargora-db-backup.sh)
DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(d: datetime | None) -> datetime | None:
    return d.replace(tzinfo=timezone.utc) if d is not None and d.tzinfo is None else d


def _at(day, hm: str) -> datetime:
    return datetime.combine(day, time(int(hm[:2]), int(hm[3:5])), tzinfo=IST)


def slots(times: list[str], now: datetime, days: list[int] | None = None) -> tuple[datetime | None, datetime | None]:
    """(the last set time that has passed, the next one), India time; days: 0 = Monday, None = every day."""
    today = now.astimezone(IST).date()
    all_ = sorted(_at(today + timedelta(days=i), t) for i in range(-7, 8) for t in times
                  if days is None or (today + timedelta(days=i)).weekday() in days)
    return (next((s for s in reversed(all_) if s <= now), None), next((s for s in all_ if s > now), None))


def ampm(hm: str) -> str:
    h, m = int(hm[:2]), hm[3:5]
    return f"{h % 12 or 12}:{m} {'AM' if h < 12 else 'PM'}"


def every(minutes: int) -> str:
    if minutes % 60 == 0:
        return "Every hour" if minutes == 60 else f"Every {minutes // 60} hours"
    return "Every minute" if minutes == 1 else f"Every {minutes} min"


def line(when: str, *, name: str = "", on: bool = True, last: datetime | None = None, due: datetime | None = None,
         nxt: datetime | None = None, status: str = "", note: str = "", now: datetime | None = None,
         late_after: timedelta | None = None) -> dict:
    """One run line. Without a `status`: off, late (its set time passed without a run, or no look for `late_after`),
    else ok; quiet when nothing is written down."""
    now, last = now or _now(), _aware(last)
    if not on:
        status, nxt = OFF, None
    elif not status or status == OK:
        late = (due is not None and now - due > GRACE and last is not None and last < due) or (
            late_after is not None and last is not None and now - last > late_after)
        status = LATE if late else OK if last is not None else QUIET
    return {"name": name, "when": when, "last_at": last, "next_at": nxt, "status": status, "note": (note or "")[:300]}


def job(key: str, name: str, what: str, group: str, page: str, lines: list[dict]) -> dict:
    """One row of the page; several lines (customers, mailboxes) are summed up, the worst status first."""
    live = [x for x in lines if x["status"] != OFF] or lines
    whens = list(dict.fromkeys(x["when"] for x in live))
    lasts, nexts = [x["last_at"] for x in live if x["last_at"]], [x["next_at"] for x in live if x["next_at"]]
    status = min((x["status"] for x in live), key=WORST.index, default=OFF)
    return {"key": key, "name": name, "what": what, "group": group, "page": page,
            "when": ", ".join(whens[:4]) + (f" +{len(whens) - 4}" if len(whens) > 4 else ""),
            "last_at": max(lasts, default=None), "next_at": min(nexts, default=None), "status": status,
            "note": next((x["note"] for x in live if x["status"] == status and x["note"]), ""),
            "lines": lines if len(lines) > 1 or (lines and lines[0]["name"]) else []}


# ------------------------------------------------------------------ the jobs

RUN_STATUS = {"done": OK, "ok": OK, "running": RUNNING, "requested": WAITING, "failed": FAILED, "stopped": OK}


def _names(db: Session) -> dict:
    from app.models.tenant import Tenant

    return dict(db.query(Tenant.id, Tenant.name).all())


def _run(db: Session, kind: str, tenant_id: str) -> dict:
    """The last ERP read of a kind: its start, status and what went wrong."""
    from app.models.erp_learning import ErpLearningRun as R

    q = db.query(R).filter(R.kind == kind, R.tenant_id == tenant_id).order_by(R.created_at.desc())
    r = q.first()
    if r is None:
        return {}
    last = r.started_at
    if last is None:                                       # asked for, not begun: the last one that did
        prev = q.filter(R.started_at.isnot(None)).first()
        last = prev.started_at if prev else None
    status = RUN_STATUS.get(r.status, "")
    return {"last": last, "status": status, "note": r.error if status == FAILED else ""}


def _erp_register(db, now, names):
    from app.core.erp_learning import schedule

    sch = schedule(db)
    times = sch.get("register_times") or []
    due, nxt = slots(times, now)
    when = ", ".join(ampm(t) for t in times)
    lines = [line(when, name=names.get(t, t), on=sch["register_on"], due=due, nxt=nxt, now=now, **_run(db, "register", t))
             for t in sch.get("register_tenants") or []] or [line(when, on=False)]
    return [job("erp_register", "ERP job list read", "Reads the customer's job list in the ERP (new jobs, BE / SB numbers, OOC).",
                FIXED, "/super-admin/erp-register", lines)]


def _erp_quotation(db, now, names):
    from app.core.erp_learning import schedule

    sch = schedule(db)
    a, b = sch["quotation_day"]
    when = f"{every(int(sch['quotation_every_hours']) * 60)}, {ampm(f'{a:02d}:00')} to {ampm(f'{b:02d}:00')}, and after each job list read"
    lines = [line(when, name=names.get(t, t), now=now, **_run(db, "quotation", t)) for t in sch.get("quotation_tenants") or []]
    return [job("erp_quotation", "OOC quotation read", "Reads the quotation name of jobs in the ERP, so an OOC copy finds its customer.",
                FIXED, "/super-admin/ooc-copies", lines or [line(when, on=False)])]


def _dsr(db, now, names):
    from app.core import dsr, dsr_mail
    from app.models.dsr import DsrProfile, DsrSend

    reads, mails, by_tenant = [], [], {}
    for p in db.query(DsrProfile).order_by(DsrProfile.name).all():
        by_tenant.setdefault(p.tenant_id, []).append(p)
        name = f"{p.name} ({names.get(p.tenant_id, '')})"
        good = bool(dsr.RUN_TIME.match(p.send_time or ""))
        days = p.send_days if p.send_days is not None else [0, 1, 2, 3, 4, 5]
        due, nxt = slots([p.send_time], now, days) if good else (None, None)
        s = db.query(DsrSend).filter(DsrSend.profile_id == p.id).order_by(DsrSend.created_at.desc()).first()
        st = {"held": WAITING, "review": WAITING, "failed": FAILED}.get(s.status, "") if s else ""
        when = f"{ampm(p.send_time)}, {'every day' if len(days) == 7 else ' '.join(DAYS[d] for d in sorted(days))}" if good else "No time set"
        mails.append(line(when, name=name, on=good and p.mail_mode in ("review", "auto"), last=(s.sent_at or s.created_at) if s else None,
                          due=due, nxt=nxt, status=st, note=s.reason if s and st else "", now=now))
    for tid, ps in by_tenant.items():
        on = [p.run_time for p in ps if p.enabled and not dsr.valid_run_time(p.run_time)]
        at = min(on) if on else ps[0].run_time
        due, nxt = slots([at], now) if on else (None, None)
        reads.append(line(ampm(at), name=names.get(tid, tid), on=bool(on), due=due, nxt=nxt, now=now, **_run(db, "dsr", tid)))
    return [job("dsr_read", "DSR read in the ERP", "Opens each DSR job in the ERP and reads its status and dates. Never between "
                f"{ampm(dsr.MAINTENANCE[0])} and {ampm(dsr.MAINTENANCE[1])} (ERP maintenance).", FIXED, "", reads or [line("Not set up", on=False)]),
            job("dsr_mail", "DSR mail", f"Sends the Daily Status Report; held up to {dsr_mail.HOLD_HOURS} hours when the ERP values are old.",
                FIXED, "", mails or [line("Not set up", on=False)])]


def _brain(db, now, names):
    from app.core.cargora_brain_pull import nightly
    from app.models.cargora_brain import BrainSetting

    lines = []
    for r in db.query(BrainSetting).all():
        n = nightly(r)
        due, nxt = slots([n["from"]], now)
        lines.append(line(f"{ampm(n['from'])} to {ampm(n['to'])}", name=names.get(r.tenant_id, r.tenant_id), on=n["on"], due=due, nxt=nxt,
                          now=now, **_run(db, "brain", r.tenant_id)))
    return [job("brain", "Cargora Brain download", "Downloads the final Excel of finished jobs, to compare with what Cargora entered.",
                FIXED, "", lines or [line("Not set up", on=False)])]


def _ai_cost(db, now, names):
    from app.core import api_cost
    from app.models.api_cost import ApiCostRun as R

    lines = []
    for kind, label, at in (("reconcile", "Last days read again", api_cost.RECONCILE_AT), ("daily", "The day's cost", api_cost.DAILY_AT),
                            ("balance", "Credit left", None)):
        r = db.query(R).filter(R.kind == kind).order_by(R.started_at.desc()).first()
        due, nxt = slots([f"{at:%H:%M}"], now) if at else (None, None)
        lines.append(line(ampm(f"{at:%H:%M}") if at else every(60), name=label, on=r is not None, last=r.started_at if r else None, due=due,
                          nxt=nxt, now=now, status=RUN_STATUS.get(r.status, "") if r else "", note=(r.error or "") if r else "",
                          late_after=None if at else timedelta(hours=3)))
    return [job("ai_cost", "AI cost", "Reads the real AI cost of the day from OpenAI.", FIXED, "/super-admin/api-cost", lines)]


def _bi(db, now, names):
    from app.core.bi_snapshots import cycle
    from app.models.bi_whatsapp import BiSchedule

    lines = []
    for s in db.query(BiSchedule).order_by(BiSchedule.send_time).all():
        moment = cycle(s, now)[1]
        if s.frequency == "weekly":
            when, step = f"{DAYS[s.weekday or 0]} {ampm(s.send_time)}", timedelta(days=7)
        elif s.frequency == "monthly":
            when, step = f"Day {s.monthday or 1} of the month, {ampm(s.send_time)}", timedelta(days=28)
        else:
            when, step = ampm(s.send_time), timedelta(days=1)
        nxt = moment if moment > now else cycle(s, moment + step + timedelta(days=4 if s.frequency == "monthly" else 0))[1]
        lines.append(line(when, name=f"{s.title or s.template} ({names.get(s.tenant_id, '')})", on=s.active, last=s.last_run_at,
                          due=moment if moment <= now else None, nxt=nxt, now=now))
    return [job("bi", "WhatsApp BI Snapshots", "Sends the report pictures to the customers' WhatsApp groups.", FIXED,
                "/super-admin/bi-snapshots", lines or [line("No schedule", on=False)])]


def _phones(db, now, names):
    from app.core import operator_todo, sales_push

    nine, todo = f"{sales_push.DIGEST_HOUR:02d}:00", [f"{h:02d}:00" for h in operator_todo.REMIND_HOURS]
    return [job("sales_push", "Sales reminders", "The day's demos and follow-ups to the Sales team, and a reminder an hour before each demo.",
                FIXED, "", [line(f"{ampm(nine)}, and an hour before a demo", nxt=slots([nine], now)[1], now=now)]),
            job("todo_push", "Operator To do reminders", "Phone message to operators about checklists not sent yet.", FIXED, "",
                [line(", ".join(ampm(t) for t in todo), nxt=slots(todo, now)[1], now=now)])]


def _backup(db, now, names):
    import json

    from app.core.erp_redis_queue import _redis

    due, nxt = slots([BACKUP_AT], now)
    last, status, note = None, "", ""
    client = _redis()
    recs = [json.loads(client.get(k) or "{}") for k in client.scan_iter(match="cargora:backup:*", count=50)] if client else []
    rec = max(recs, key=lambda r: r.get("at") or "", default=None)
    if rec and rec.get("at"):
        last, status, note = datetime.fromisoformat(rec["at"]), OK if rec.get("status") == "ok" else FAILED, rec.get("detail") or ""
    return [job("backup", "Database backup", "A copy of the whole database, kept outside the server.", FIXED, "",
                [line(ampm(BACKUP_AT), last=last, due=due, nxt=nxt, status=status, note=note if status == FAILED else "", now=now)])]


def _mailboxes(db, now, names):
    from app.core.config import get_settings
    from app.core.email_puller import get_last_cycle_status
    from app.models.mail_intake import MailIntakeSource
    from app.models.ooc_copies import OocMailbox
    from app.models.portal_intake import PortalSource

    st = get_settings()

    def look(label, on, minutes, last, error=""):
        return line(every(minutes) if minutes else "Every few minutes", name=label, on=on, last=last, now=now, note=error or "",
                    status=FAILED if error else "", late_after=timedelta(minutes=max(15, 3 * (minutes or 5))))

    c = get_last_cycle_status(db) or {}
    puller = look("", bool(c), st.email_poll_minutes, datetime.fromisoformat(c["finished_at"]) if c.get("finished_at") else None,
                  f"{c['mailboxes_failed']} of {c.get('mailboxes_total', 0)} mailboxes could not be read" if c.get("mailboxes_failed") else "")
    intake = [look(s.name or s.email, s.mode != "paused", s.check_every_minutes or st.mail_intake_minutes, s.last_check_at, s.last_error)
              for s in db.query(MailIntakeSource).order_by(MailIntakeSource.email).all()]
    ooc = [look(f"{s.name or s.email} ({s.copy_kind.upper()})", s.mode != "paused", s.check_every_minutes, s.last_check_at, s.last_error)
           for s in db.query(OocMailbox).order_by(OocMailbox.email).all()]
    portal = [look(s.name, s.status == "live", s.check_every_minutes, s.last_check_at, s.last_error)
              for s in db.query(PortalSource).order_by(PortalSource.name).all()]
    none = [line("Not set up", on=False)]
    return [job("email_puller", "Email Puller", "Reads Cargora's own mailboxes and makes the jobs.", OFTEN, "/super-admin/email-puller", [puller]),
            job("mail_intake", "Mail Intake", "Looks in the customers' own mailboxes for pre-alerts and forwards them to Cargora.", OFTEN,
                "/super-admin/mail-intake", intake or none),
            job("ooc", "OOC / LEO copies", "Takes ICEGATE's OOC and LEO copies and sends them to the customer.", OFTEN,
                "/super-admin/ooc-copies", ooc or none),
            job("portal", "Customer portals", "Takes pre-alerts a customer puts on its own web portal.", OFTEN, "/super-admin/mail-intake", portal or none)]


def _watchers(db, now, names):
    from app.core import container_places, operator_todo, stuck_watchdog, support_alerts
    from app.core.config import get_settings
    from app.models.container_place import ContainerPlace, IgmContainer
    from app.models.erp_branch_session import ErpBranchSession

    looked = [d for d in (_aware(db.query(func.max(m.looked_at)).scalar()) for m in (ContainerPlace, IgmContainer)) if d]
    logins = [line("All day", name=b.branch, on=b.enabled, last=b.last_check_at, now=now, late_after=timedelta(minutes=30), **(
                  {} if b.status == "live" else {"status": FAILED if b.status == "error" else WAITING, "note": f"{b.branch}: {b.status_note or b.status}"}))
              for b in db.query(ErpBranchSession).order_by(ErpBranchSession.branch).all()]
    tracking = bool(get_settings().tracking_database_url)
    guarded = len(stuck_watchdog.enabled_tenants(db))
    return [job("branch_logins", "ERP branch logins", "Keeps each branch's ERP login open, so an entry starts at once.", OFTEN,
                "/super-admin/erp-scripts", logins or [line("Not set up", on=False)]),
            job("containers", "Container places", "Looks up where the DSR jobs' containers are: port, CFS, IGM.", OFTEN, "",
                [line(every(container_places.PASS_EVERY_S // 60), last=max(looked, default=None), now=now)]),
            job("tracking", "Container Tracking", "Brings new jobs and BE status into Container Tracking and alerts the operator's phone.",
                OFTEN, "", [line("Every 5 to 10 min", on=tracking, now=now)]),
            job("stuck", "Stuck job watch", "Puts a job that stopped half way back in its queue.", OFTEN, "",
                [line(every(stuck_watchdog.CHECK_SECONDS // 60), on=guarded > 0, now=now)]),
            job("alerts", "Support alerts", "Mails the support team about a failed job, a silent mailbox or low AI credit.", OFTEN, "",
                [line(every(support_alerts.CHECK_EVERY // 60), now=now)]),
            job("manager_mail", "Alert mails to managers", "Mails a customer's managers what waits for their team: copies not sent, "
                "documents not attached.", OFTEN, "", [line(every(support_alerts.CHECK_EVERY // 60), now=now, on=any(
                    c["mode"] != "off" for c in support_alerts.get_config(db)["manager_mail"].values()))]),
            job("job_push", "New job messages to phones", "Tells operators which jobs reached the ERP or stopped.", OFTEN, "",
                [line(every(operator_todo.PUSH_EVERY_S // 60), now=now)])]


PARTS = (_erp_register, _dsr, _brain, _ai_cost, _bi, _phones, _backup, _erp_quotation, _mailboxes, _watchers)


def all_jobs(db: Session, now: datetime | None = None) -> dict:
    """{"now", "jobs"}: the ones at a set time first, by the next run. One part that cannot be read never hides the rest."""
    now = now or _now()
    names, jobs, unread = _names(db), [], []
    for part in PARTS:
        try:
            jobs += part(db, now, names)
        except Exception:  # noqa: BLE001
            db.rollback()
            logger.exception("automatic jobs: %s could not be read", part.__name__)
            unread.append(part.__name__.strip("_").replace("_", " "))
    far = now + timedelta(days=999)
    jobs.sort(key=lambda j: (j["group"] != FIXED, j["status"] == OFF, j["next_at"] or far))
    return {"now": now, "jobs": jobs, "unread": unread}
