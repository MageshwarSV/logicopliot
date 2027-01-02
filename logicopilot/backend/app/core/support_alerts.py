"""Production Support S5 - alerts by email (WhatsApp left out by request, 2026-11-27).

Every CHECK_EVERY seconds ONE process (a Redis lock, or a file lock without Redis - the
website runs several workers) looks for:

  - a health box that is down (a server not reporting, ERP logins all down, AI unavailable,
    disk nearly full) - support_health.components();
  - a stuck queue (queue_status warnings);
  - new failed jobs since the last check;
  - extractions running past the SLA;
  - an OOC copy that did not go to its customer, or an OOC mailbox that cannot be read;
  - the OpenAI credit running out, or one day's cost far above the usual (app/core/ai_balance.py);
  - a mail that Mail intake could not copy, or a mailbox it is stuck on;
  - a customer portal (Mail intake > Portals) that asks for its login again, or is not read.

Each alert is written to the support activity log (kind "alert", shown on the support screen)
and emailed to the addresses saved on Application Health, through the SMTP_* settings in
.env. The same alert (alert_key) is not repeated within REPEAT_AFTER. Without SMTP settings
the alert is still logged - only the email is skipped. Support phones registered in the
support app get a push notification too (app/core/support_app.send_push).
"""
from __future__ import annotations

import fcntl
import hashlib
import logging
import os
import re
import smtplib
import ssl
import threading
import time
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

CHECK_EVERY = 300
REPEAT_AFTER = timedelta(minutes=60)
LOCK_KEY = "support:alerts:lock"

# OOC copies (25 Dec 2026): a customer without an email address is told once a day, a copy once.
OOC_WINDOW = timedelta(days=3)          # older copies are left alone
OOC_WAIT = timedelta(hours=4)           # time for the ERP job list and the quotation read to catch up
OOC_SILENT = timedelta(minutes=30)      # a mailbox not checked for this long
OOC_LIST = 12                           # names in one alert; the rest come with the next check
OOC_WHY = {"no_job": "no ERP job with this BE yet", "no_pdf": "the mail has no PDF",
           "no_quotation": "its quotation is not read from the ERP yet",
           "no_chain": "no mail conversation of this job was found", "pick_chain": "more than one mail conversation fits - pick one",
           "would_send": "ready, but waits for a person to press Send"}
PORTAL_SILENT = timedelta(minutes=30)   # a logged-in portal not looked at for this long
MAIL_WINDOW = timedelta(hours=24)       # mails passed over in this time are told, once each
MAIL_STUCK = timedelta(minutes=30)      # a mailbox whose every check failed for this long
_failing_since: dict[str, datetime] = {}
NO_CREDIT = re.compile(r"no credits remaining|credit_balance_exhausted|insufficient_quota", re.I)
REPEAT_BY_KIND = {"ai_low:": timedelta(days=1), "ai_spend:": timedelta(days=1), "portal:": timedelta(hours=4), "mail_error:": MAIL_WINDOW + timedelta(days=1), "mail_stuck:": timedelta(hours=4), "ooc_email:": timedelta(days=1), "ooc_copy:": OOC_WINDOW + timedelta(days=1)}

DEFAULT_SLA = {"email_to_ai": 2, "extraction": 4, "queue_wait": 3, "erp": 5}

_started = False
_guard = threading.Lock()


# ---------------------------------------------------------------- settings

def get_config(db: Session) -> dict:
    from app.core import manager_alerts
    from app.core.system_settings import get_system_settings

    raw = get_system_settings(db).support_config or {}
    sla = {**DEFAULT_SLA, **{k: v for k, v in (raw.get("sla") or {}).items() if k in DEFAULT_SLA}}
    return {"sla": sla, "alert_emails": list(raw.get("alert_emails") or []),
            # Self-healing level 1 (app/core/stuck_watchdog.py): the customers it acts for.
            "auto_recover_tenants": list(raw.get("auto_recover_tenants") or []),
            # Self-healing level 2 (app/core/failure_codes.py): customers whose temporary ERP
            # failures are retried by themselves.
            "auto_retry_tenants": list(raw.get("auto_retry_tenants") or []),
            # Duplicate jobs whose first job is fine are archived by themselves
            # (app/core/duplicate_archive.py). On unless switched off.
            "auto_archive_duplicates": bool(raw.get("auto_archive_duplicates", True)),
            # Customers whose mail-made jobs without an invoice / waybill / packing list are archived
            # instead of waiting under Missing Documents (app/core/missing_docs_archive.py).
            "archive_missing_docs_tenants": list(raw.get("archive_missing_docs_tenants") or []),
            # Alert mails to a customer's own managers (app/core/manager_alerts.py), per customer. Off unless set.
            "manager_mail": manager_alerts.clean(raw.get("manager_mail")),
            # OpenAI credit (app/core/ai_balance.py): warn when it lasts less than this many days, and when one
            # day costs more than this (None = twice the usual day).
            "ai_low_days": int(raw.get("ai_low_days") or 1), "ai_day_limit_usd": raw.get("ai_day_limit_usd") or None}


def set_config(db: Session, sla: dict | None, alert_emails: list[str] | None,
               auto_recover_tenants: list[str] | None = None,
               auto_retry_tenants: list[str] | None = None,
               auto_archive_duplicates: bool | None = None, ai_credit: dict | None = None,
               archive_missing_docs_tenants: list[str] | None = None, manager_mail: dict | None = None) -> dict:
    from app.core import manager_alerts
    from app.core.system_settings import get_system_settings

    row = get_system_settings(db)
    cur = get_config(db)
    if sla is not None:
        cur["sla"] = {k: max(1, int(sla.get(k, cur["sla"][k]))) for k in DEFAULT_SLA}
    if alert_emails is not None:
        cur["alert_emails"] = sorted({e.strip().lower() for e in alert_emails if e and "@" in e})[:20]
    if auto_recover_tenants is not None:
        cur["auto_recover_tenants"] = sorted({t for t in auto_recover_tenants if t})
    if auto_retry_tenants is not None:
        cur["auto_retry_tenants"] = sorted({t for t in auto_retry_tenants if t})
    if auto_archive_duplicates is not None:
        cur["auto_archive_duplicates"] = bool(auto_archive_duplicates)
    if archive_missing_docs_tenants is not None:
        cur["archive_missing_docs_tenants"] = sorted({t for t in archive_missing_docs_tenants if t})
    if manager_mail is not None:
        cur["manager_mail"] = manager_alerts.clean(manager_mail)
    if ai_credit is not None:
        cur["ai_low_days"], cur["ai_day_limit_usd"] = ai_credit["low_days"], ai_credit["day_limit_usd"]
    row.support_config = cur
    db.commit()
    return cur


def email_configured() -> bool:
    from app.core.config import get_settings

    s = get_settings()
    return bool(s.smtp_host and (s.smtp_from or s.smtp_user))


def send_email(to: list[str], subject: str, body: str) -> None:
    """Raises on failure, so the caller can say why."""
    from app.core.config import get_settings

    s = get_settings()
    if not email_configured():
        raise RuntimeError("Email is not set up on the server (SMTP_HOST / SMTP_USER / SMTP_PASSWORD in .env)")
    if not to:
        raise RuntimeError("No alert email addresses saved")
    msg = EmailMessage()
    msg["From"] = s.smtp_from or s.smtp_user
    msg["To"] = ", ".join(to)
    msg["Subject"] = subject
    msg.set_content(body)
    if int(s.smtp_port) == 465:
        with smtplib.SMTP_SSL(s.smtp_host, 465, context=ssl.create_default_context(), timeout=20) as smtp:
            if s.smtp_user:
                smtp.login(s.smtp_user, s.smtp_password)
            smtp.send_message(msg)
    else:
        with smtplib.SMTP(s.smtp_host, int(s.smtp_port), timeout=20) as smtp:
            smtp.starttls(context=ssl.create_default_context())
            if s.smtp_user:
                smtp.login(s.smtp_user, s.smtp_password)
            smtp.send_message(msg)


# ---------------------------------------------------------------- checks

def _recent(db: Session, key: str) -> bool:
    from app.models.support_activity import SupportActivity

    after = next((v for k, v in REPEAT_BY_KIND.items() if key.startswith(k)), REPEAT_AFTER)
    since = datetime.now(timezone.utc) - after
    return db.query(SupportActivity).filter(SupportActivity.alert_key == key,
                                            SupportActivity.created_at >= since).first() is not None


def find_alerts(db: Session, since: datetime) -> list[tuple[str, str]]:
    """[(alert_key, text)] for what is wrong right now."""
    from app.core.support_health import DOWN, components
    from app.models.job import Job

    out: list[tuple[str, str]] = []
    health = components(db)
    for b in health["components"]:
        if b["status"] == DOWN and b["key"] not in ("printing", "whatsapp"):   # those raise their own (below)
            text = f"{b['label']} is DOWN - {b['detail']}"
            if b["key"] == "ai" and NO_CREDIT.search(b["detail"]):
                text = ("OpenAI credit is finished, so no mail is read and no job is made. Top up on OpenAI "
                        "(API Cost & Usage > Top up); the waiting mails are then read by themselves.")
            out.append((f"down:{b['key']}", text))
    for q in health.get("queues") or []:
        if q.get("stale"):
            out.append((f"queue:{q['name']}", f"{q['label']} queue: the oldest item has waited "
                                              f"{(q.get('oldest_wait_seconds') or 0) // 60} min"))
    new_failed = (db.query(Job).filter(Job.erp_failed_at.isnot(None), Job.erp_failed_at >= since,
                                       (Job.gk2_status == "failed") | (Job.status == "failed")).all())
    if new_failed:
        refs = ", ".join(j.reference for j in new_failed[:10])
        key = "failed:" + ",".join(sorted(j.reference for j in new_failed))
        out.append((key[:120], f"{len(new_failed)} new failed job(s): {refs}"))
    out += _printing_alerts(db, since)
    out += _whatsapp_alerts(db, since)
    try:
        out += _ooc_alerts(db)
    except Exception:  # noqa: BLE001 - the other alerts still go out
        db.rollback()
        logger.exception("OOC alert check failed")
    try:
        out += _portal_alerts(db)
    except Exception:  # noqa: BLE001 - the other alerts still go out
        db.rollback()
        logger.exception("portal alert check failed")
    try:
        out += _mail_alerts(db)
    except Exception:  # noqa: BLE001 - the other alerts still go out
        db.rollback()
        logger.exception("mail intake alert check failed")
    try:
        from app.core import ai_balance

        out += ai_balance.alerts(db)
    except Exception:  # noqa: BLE001
        db.rollback()
        logger.exception("OpenAI credit alert check failed")
    # Self-healing level 1: stuck jobs the watchdog could not fix by itself need a person.
    from app.models.support_activity import SupportActivity

    need = (db.query(SupportActivity).filter(SupportActivity.kind == "auto_recover",
                                             SupportActivity.outcome.in_(("gave_up", "hung")),
                                             SupportActivity.created_at >= since).all())
    if need:
        refs = ", ".join(a.text.split(":")[0] for a in need[:10])
        out.append(("stuck:" + ",".join(sorted(a.job_id or "" for a in need))[:110],
                    f"{len(need)} stuck job(s) need a person (auto-recover could not fix): {refs}"))
    sla = get_config(db)["sla"]
    from app.api.v1.support import _issues

    slow = [i for i in _issues(db) if i["kind"] in ("extraction_slow", "erp_slow")]
    if slow:
        refs = ", ".join(i["reference"] for i in slow[:10])
        out.append(("slow:" + ",".join(sorted(i["reference"] for i in slow))[:100],
                    f"{len(slow)} job(s) past the SLA (extraction {sla['extraction']} min / ERP {sla['erp']} min): {refs}"))
    return out


def _printing_alerts(db: Session, since: datetime) -> list[tuple[str, str]]:
    """Office printing: a print agent with printers silent past AGENT_ALERT_AFTER during office
    hours (one alert per agent), and prints that failed after their retries."""
    from app.core.printing import overview
    from app.models.print_agent import PrintJob
    from app.models.tenant import Tenant

    if db.query(Tenant).filter(Tenant.print_allowed.is_(True)).first() is None:
        return []
    out: list[tuple[str, str]] = []
    ov = overview(db)
    if ov["office_hours"]:
        for a in ov["agents"]:
            if a["problem"]:
                mins = a["offline_minutes"]
                out.append((f"print_agent:{a['id']}", f"Print agent '{a['name']}' ({a['tenant_name']}) is offline"
                            + (f" for {mins} min" if mins else "") + f" - its {a['printers']} printer(s) get nothing."))
    failed = (db.query(PrintJob).filter(PrintJob.status == "failed", PrintJob.updated_at >= since)
              .order_by(PrintJob.updated_at).all())
    if failed:
        what = "; ".join(f"{j.title.split(' · ')[0]} ({(j.error or 'failed')[:60]})" for j in failed[:5])
        out.append(("print_failed:" + ",".join(sorted(j.id[:8] for j in failed))[:100],
                    f"{len(failed)} print(s) failed after retries: {what}"))
    return out


def _whatsapp_alerts(db: Session, since: datetime) -> list[tuple[str, str]]:
    """WhatsApp BI Snapshots: a customer's WhatsApp logged out / not running (one alert each), and
    sends that failed after their retries."""
    from app.core.bi_whatsapp import support_overview
    from app.models.bi_whatsapp import BiSend

    ov = support_overview(db)
    if ov is None:
        return []
    out: list[tuple[str, str]] = []
    for c in ov["customers"]:
        if c["problem"]:
            why = {"logged_out": "was logged out from the phone - the Tenant Admin must scan the QR again",
                   "reconnecting": "keeps reconnecting"}.get(c["status"], "is not running on any WhatsApp worker")
            out.append((f"wa:{c['tenant_id']}:{c['status']}", f"WhatsApp reports for {c['tenant_name']}: the WhatsApp {why}."))
    failed = db.query(BiSend).filter(BiSend.status == "failed", BiSend.updated_at >= since).all()
    if failed:
        out.append(("wa_failed:" + ",".join(sorted(f.id[:8] for f in failed))[:100],
                    f"{len(failed)} WhatsApp report(s) failed after retries: " + "; ".join(f.error[:60] for f in failed[:3])))
    return out


def _portal_alerts(db: Session, now: datetime | None = None) -> list[tuple[str, str]]:
    """A customer portal that was read before and now needs a person to log in, or is logged in but not read.
    The key carries the last look, so the next logout is told at once and the same one every 4 hours."""
    from app.core.mail_intake import is_on
    from app.core.portal_intake import IST, active_routes
    from app.models.portal_intake import PortalSource
    from app.models.tenant import Tenant

    if not is_on(db):
        return []
    now = now or datetime.now(timezone.utc)
    out: list[tuple[str, str]] = []
    for src in db.query(PortalSource).all():
        last = src.last_check_at
        if last is None or not active_routes(db, src):
            continue                       # never read yet, or nothing to take from it
        last = last.replace(tzinfo=timezone.utc) if last.tzinfo is None else last
        tenant = db.get(Tenant, src.tenant_id)
        who = f"Portal '{src.name}' ({tenant.name if tenant else 'customer'})"
        at = last.astimezone(IST).strftime("%d %b, %I:%M %p")
        if src.status == "login_needed":
            out.append((f"portal:{src.id}:{last:%Y%m%d%H%M}", f"{who} is logged out since {at}, so its new pre-alerts do not come "
                                                             "in. Open Mail intake > Portals and press Log in."))
        elif src.status == "live" and now - last > max(PORTAL_SILENT, timedelta(minutes=3 * src.check_every_minutes)):
            out.append((f"portal:{src.id}:{last:%Y%m%d%H%M}", f"{who} was not read since {at}, so its new pre-alerts do not come in."))
    return out


def _mail_alerts(db: Session, now: datetime | None = None) -> list[tuple[str, str]]:
    """Mail intake: a mail it passed over (too large for the Cargora mailbox ...), told once; and a mailbox whose
    checks have all failed for half an hour, so nothing behind the failing mail comes in."""
    from app.core.mail_intake import is_on
    from app.models.mail_intake import MailIntakeLog, MailIntakeSource

    if not is_on(db):
        return []
    now = now or datetime.now(timezone.utc)
    out: list[tuple[str, str]] = []
    rows = (db.query(MailIntakeLog, MailIntakeSource.email).join(MailIntakeSource, MailIntakeSource.id == MailIntakeLog.source_id)
            .filter(MailIntakeLog.decision == "error", MailIntakeLog.created_at >= now - MAIL_WINDOW)
            .order_by(MailIntakeLog.created_at).limit(20).all())
    for row, email in rows:
        why = "it is too large for the Cargora mailbox" if "too large" in row.reason else "it could not be read or copied, tried 3 times"
        out.append((f"mail_error:{row.id}", f"A mail in {email} was not copied to Cargora: {why}. '{row.subject[:90]}' from {row.sender}. "
                                            "Make this job by hand (Document Capture). The mails after it come in as usual."))
    failing = {s.id: s for s in db.query(MailIntakeSource).filter(MailIntakeSource.mode == "on", MailIntakeSource.last_error.isnot(None),
                                                                  MailIntakeSource.last_error != "")}
    for sid in [k for k in _failing_since if k not in failing]:
        del _failing_since[sid]
    for sid, s in failing.items():
        if now - _failing_since.setdefault(sid, now) >= MAIL_STUCK:
            out.append((f"mail_stuck:{sid}", f"Mailbox {s.email} is stuck: no new mail comes in from it. {s.last_error[:160]}"))
    return out


def _told(db: Session, prefix: str, now: datetime) -> str:
    """The texts of this kind of alert already raised within its repeat time."""
    from app.models.support_activity import SupportActivity

    return "\n".join(t for (t,) in db.query(SupportActivity.text).filter(
        SupportActivity.kind == "alert", SupportActivity.alert_key.like(prefix + "%"),
        SupportActivity.created_at >= now - REPEAT_BY_KIND[prefix]))


def _ooc_key(prefix: str, mailbox_id: str, names: list[str]) -> str:
    return prefix + hashlib.sha1("|".join([mailbox_id, *sorted(names)]).encode()).hexdigest()[:24]


def _ooc_alerts(db: Session, now: datetime | None = None) -> list[tuple[str, str]]:
    """OOC copies that did not reach the customer, for mailboxes that are On: only copies the mailbox should
    send by itself (received since its "Live from") in the last OOC_WINDOW. Reads only; sends nothing."""
    from app.models.ooc_copies import OocCopy, OocMailbox
    from app.models.tenant import Tenant

    now = now or datetime.now(timezone.utc)
    aware = lambda d: d.replace(tzinfo=timezone.utc) if d is not None and d.tzinfo is None else d  # noqa: E731
    out: list[tuple[str, str]] = []
    for mb in db.query(OocMailbox).filter(OocMailbox.mode == "on").all():
        tenant = db.get(Tenant, mb.tenant_id)
        who = tenant.name if tenant else "customer"
        name = mb.name or mb.email
        kind, number = ("LEO", "SB") if mb.copy_kind == "leo" else ("OOC", "BE")
        last = aware(mb.last_check_at)
        silent = max(OOC_SILENT, timedelta(minutes=3 * max(1, mb.check_every_minutes or 1)))
        if (mb.last_error or "").strip():
            out.append((f"ooc_box:{mb.id}", f"{kind} mailbox '{name}' ({who}) cannot be read, so no {kind} copy goes out: "
                                            f"{mb.last_error.strip()[:200]}"))
        elif last is not None and now - last > silent:
            out.append((f"ooc_box:{mb.id}", f"{kind} mailbox '{name}' ({who}) was not checked for "
                                            f"{int((now - last).total_seconds() // 60)} min, so no {kind} copy goes out."))
        live = aware(mb.live_from)
        if live is None:
            continue
        rows = (db.query(OocCopy).filter(OocCopy.mailbox_id == mb.id, OocCopy.received_at >= max(live, now - OOC_WINDOW),
                                         OocCopy.status.in_(("no_email", "error", "two_jobs", "no_pdf", "no_job",
                                                             "no_quotation", "would_send", "no_chain", "pick_chain")))
                .order_by(OocCopy.received_at).all())
        # One alert for all customers without an address and one for the other copies, each naming only
        # what was not told yet - so nobody gets twenty alerts, and nothing is told again every hour.
        no_email: dict[str, list[str]] = {}
        held: dict[str, str] = {}
        for c in rows:
            be = c.be_no or "-"
            if c.status == "no_email":
                name_ = (c.quotation or "Customer not known") + (f" ({c.quotation_branch})" if c.quotation_branch else "")
                bes = no_email.setdefault(name_, [])
                if be not in bes:
                    bes.append(be)
            elif c.status not in ("no_job", "no_quotation", "would_send") or now - aware(c.received_at) >= OOC_WAIT:
                job = f", ERP job {c.erp_job_no}" if c.erp_job_no else ""
                held[f"{number} {be}{job}:"] = OOC_WHY.get(c.status) or (c.reason or "").strip()[:160] or c.status
        told = _told(db, "ooc_email:", now)
        new = [(n, b) for n, b in no_email.items() if f"- {n}:" not in told][:OOC_LIST]
        if new:
            out.append((_ooc_key("ooc_email:", mb.id, [n for n, _ in new]),
                        f"{kind} copies not sent ({who}): no active email address for {len(new)} customer(s). Add it on "
                        "OOC / LEO Copy Forwarding.\n" + "\n".join(
                            f"- {n}: {number} {', '.join(b[:4])}{' and more' if len(b) > 4 else ''}" for n, b in new)))
        told = _told(db, "ooc_copy:", now)
        late = [(k, w) for k, w in held.items() if f"- {k}" not in told][:OOC_LIST]
        if late:
            out.append((_ooc_key("ooc_copy:", mb.id, [k for k, _ in late]),
                        f"{len(late)} {kind} copies not sent ({who}):\n" + "\n".join(f"- {k} {w}" for k, w in late)))
    return out


GROUP_AGAIN = timedelta(hours=24)       # a mailbox still down is told in our group once a day


def _tell_group(db: Session, now: datetime | None = None) -> int:
    """An OOC / LEO mailbox that is On and cannot be read, in our own WhatsApp group: when it fails, once a day while
    it stays down, and once when it works again. Each message is noted on the support screen."""
    from app.core import support_reminders
    from app.models.ooc_copies import OocMailbox
    from app.models.support_activity import SupportActivity as A
    from app.models.tenant import Tenant

    now = now or datetime.now(timezone.utc)

    def last(key: str):
        r = db.query(A.created_at).filter(A.alert_key == key).order_by(A.created_at.desc()).first()
        return (r[0] if r[0].tzinfo else r[0].replace(tzinfo=timezone.utc)) if r else None

    sent = 0
    for mb in db.query(OocMailbox).filter(OocMailbox.mode == "on").all():
        down, up = f"group:ooc_box:{mb.id}", f"group:ooc_ok:{mb.id}"
        told, ok = last(down), last(up)
        kind = "LEO" if mb.copy_kind == "leo" else "OOC"
        who = getattr(db.get(Tenant, mb.tenant_id), "name", "") or "customer"
        if (mb.last_error or "").strip():
            if told and now - told < GROUP_AGAIN and not (ok and ok > told):
                continue
            login = re.search(r"AUTHENTICATIONFAILED|invalid credentials|login", mb.last_error, re.I)
            key = down
            text = (f"*{kind} mailbox is not working*\n{who}: {mb.email}\n"
                    + ("Login failed. Please check its app password." if login else mb.last_error.strip()[:200])
                    + f"\nNew {kind} copies do not go to customers until this is fixed.")
        elif told and not (ok and ok > told):
            key, text = up, f"*{kind} mailbox works again*\n{who}: {mb.email}"
        else:
            continue
        if support_reminders.say(db, text):
            db.add(A(kind="alert", text=f"Told our WhatsApp group: {text}"[:2000], alert_key=key))
            db.commit()
            sent += 1
    return sent


def check_once(db: Session, since: datetime) -> list[str]:
    """Raise and email what is new. Returns the alert texts raised."""
    from app.models.support_activity import SupportActivity

    raised: list[tuple[str, str]] = []
    for key, txt in find_alerts(db, since):
        if _recent(db, key):
            continue
        db.add(SupportActivity(kind="alert", text=txt[:2000], alert_key=key[:120]))
        raised.append((key, txt))
    db.commit()
    if raised:
        _push(db, raised)
        to = get_config(db)["alert_emails"]
        if to and email_configured():
            body = "\n\n".join(t for _k, t in raised)
            body += "\n\nOpen Production Support in Cargora to investigate."
            try:
                send_email(to, f"Cargora alert: {raised[0][1][:80]}", body)
            except Exception as exc:  # noqa: BLE001 - the alert stays logged on screen
                logger.warning("support alert email failed: %s", exc)
    try:
        _tell_group(db)
    except Exception:  # noqa: BLE001 - WhatsApp never holds up the other alerts
        db.rollback()
        logger.exception("support alert: our WhatsApp group could not be told")
    try:
        from app.core import manager_alerts

        manager_alerts.run(db)
    except Exception:  # noqa: BLE001 - the customers' managers never hold up our own alerts
        db.rollback()
        logger.exception("manager alert mails failed")
    return [t for _k, t in raised]


def _push(db: Session, raised: list[tuple[str, str]]) -> None:
    """The support phone app (2026-11-28): one notification per alert. A single new failed
    job carries its id, so tapping the notification opens that job."""
    from app.core.support_app import send_push
    from app.models.job import Job

    for key, txt in raised[:5]:
        data: dict = {"alert_key": key}
        if key.startswith("failed:") and "," not in key:
            job = db.query(Job).filter(Job.reference == key.split(":", 1)[1]).first()
            if job is not None:
                data["job_id"] = job.id
        title = ("Job failed" if key.startswith("failed:") else "Job delayed" if key.startswith("slow:")
                 else "Print agent offline" if key.startswith("print_agent:") else "Print failed" if key.startswith("print_failed:")
                 else "OpenAI credit finished" if txt.startswith("OpenAI credit is finished")
                 else "OpenAI credit is low" if key.startswith("ai_low:") else "OpenAI cost is high today" if key.startswith("ai_spend:")
                 else "Mail not copied" if key.startswith("mail_error:") else "Mailbox is stuck" if key.startswith("mail_stuck:")
                 else "Portal login needed" if key.startswith("portal:") and "logged out" in txt
                 else "Portal not read" if key.startswith("portal:")
                 else (txt[:3] if txt[:3] == "LEO" else "OOC") + " mailbox not read" if key.startswith("ooc_box:")
                 else "OOC / LEO copy not sent" if key.startswith("ooc_")
                 else "Queue stuck" if key.startswith("queue:") else "Cargora is DOWN" if key.startswith("down:")
                 else "Cargora alert")
        try:
            send_push(db, title, txt, data)
        except Exception as exc:  # noqa: BLE001
            logger.warning("support push failed: %s", exc)


# ---------------------------------------------------------------- loop

def _take_lock() -> bool:
    """One process sends. Redis lock first; a local file lock without Redis."""
    try:
        from app.core.erp_redis_queue import _redis

        client = _redis()
        if client is not None:
            return bool(client.set(LOCK_KEY, f"{os.getpid()}", nx=True, ex=CHECK_EVERY - 30))
    except Exception:  # noqa: BLE001
        pass
    global _lock_file
    try:
        if _lock_file is None:
            from app.core.config import get_settings

            _lock_file = open(os.path.join(get_settings().uploads_dir or ".", ".support_alerts.lock"), "a")
        fcntl.flock(_lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


_lock_file = None


def start_alert_loop() -> None:
    """main.py, website / all-in-one processes. Idempotent; never raises."""
    global _started
    from app.core.process_role import role

    with _guard:
        if _started or role() not in ("all", "web"):
            return
        _started = True

    def _loop() -> None:
        from app.db.session import SessionLocal

        last = datetime.now(timezone.utc)
        time.sleep(60)
        while True:
            now = datetime.now(timezone.utc)
            try:
                if _take_lock():
                    db = SessionLocal()
                    try:
                        check_once(db, last)
                    finally:
                        db.close()
            except Exception:  # noqa: BLE001 - alerts must never hurt the app
                logger.exception("support alert check failed")
            last = now
            time.sleep(CHECK_EVERY)

    threading.Thread(target=_loop, daemon=True, name="support-alerts").start()
