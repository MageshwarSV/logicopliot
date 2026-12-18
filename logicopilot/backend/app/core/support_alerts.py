"""Production Support S5 - alerts by email (WhatsApp left out by request, 2026-11-27).

Every CHECK_EVERY seconds ONE process (a Redis lock, or a file lock without Redis - the
website runs several workers) looks for:

  - a health box that is down (a server not reporting, ERP logins all down, AI unavailable,
    disk nearly full) - support_health.components();
  - a stuck queue (queue_status warnings);
  - new failed jobs since the last check;
  - extractions running past the SLA.

Each alert is written to the support activity log (kind "alert", shown on the support screen)
and emailed to the addresses saved on Application Health, through the SMTP_* settings in
.env. The same alert (alert_key) is not repeated within REPEAT_AFTER. Without SMTP settings
the alert is still logged - only the email is skipped. Support phones registered in the
support app get a push notification too (app/core/support_app.send_push).
"""
from __future__ import annotations

import fcntl
import logging
import os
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

DEFAULT_SLA = {"email_to_ai": 2, "extraction": 4, "queue_wait": 3, "erp": 5}

_started = False
_guard = threading.Lock()


# ---------------------------------------------------------------- settings

def get_config(db: Session) -> dict:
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
            "auto_archive_duplicates": bool(raw.get("auto_archive_duplicates", True))}


def set_config(db: Session, sla: dict | None, alert_emails: list[str] | None,
               auto_recover_tenants: list[str] | None = None,
               auto_retry_tenants: list[str] | None = None,
               auto_archive_duplicates: bool | None = None) -> dict:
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

    since = datetime.now(timezone.utc) - REPEAT_AFTER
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
            out.append((f"down:{b['key']}", f"{b['label']} is DOWN - {b['detail']}"))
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
