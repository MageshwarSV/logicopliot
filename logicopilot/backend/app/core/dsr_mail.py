"""The DSR's mail: the Excel to the customer's people, from the company's own mailbox (29 Dec 2026).

Per DSR: To, CC, the send time and days (India time) and the mode - off (the default), review (at the send time the
report is put ready; a person presses Send) or auto. "Send now" is there in every mode.

  * Never twice by itself on one day: the day's row in dsr_sends is claimed (unique) before anything is sent. A crash
    in between leaves it "sending" - it is not sent again by itself.
  * Held, with the reason in the log, when the last ERP read failed or its values are older than hold_after_hours;
    looked at again for HOLD_HOURS after the send time, then left for a person.
  * Nothing is sent when the DSR has no jobs.
  * The customer's customers read it: Cargora is named nowhere - not in the subject, the text, the headers or the
    file. A mail that would name it is held.
"""
from __future__ import annotations

import logging
import smtplib
import threading
import time
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import dsr

logger = logging.getLogger(__name__)

HOLD_HOURS = 2
XLSX = ("application", "vnd.openxmlformats-officedocument.spreadsheetml.sheet")
SUBJECT = "{name} - Daily Status Report - {date}"
BODY = "Dear Team,\n\nPlease find attached the daily status report of your shipments as on {date}.\n\nRegards,\n{company}"
NEVER = "cargora"
_started = False


def _now() -> datetime:
    return datetime.now(timezone.utc)


def company_name(db: Session, tenant_id: str) -> str:
    from app.models.tenant import Tenant

    t = db.get(Tenant, tenant_id)
    return (t.name if t else "") or ""


def mailboxes(db: Session, tenant_id: str) -> list:
    """The company's own connected mailboxes a DSR can go out from (those of OOC / LEO Copy Automation), each once."""
    from app.models.ooc_copies import OocMailbox

    out: dict[str, object] = {}
    for m in db.query(OocMailbox).filter(OocMailbox.tenant_id == tenant_id).order_by(OocMailbox.email, OocMailbox.copy_kind).all():
        out.setdefault(m.email.lower(), m)
    return list(out.values())


def _mailbox(db: Session, p):
    from app.models.ooc_copies import OocMailbox

    m = db.get(OocMailbox, p.mailbox_id) if p.mailbox_id else None
    return m if m is not None and m.tenant_id == p.tenant_id else None


def not_ready(db: Session, p) -> str:
    """Why this DSR cannot be mailed at all, "" when its mail settings are complete."""
    from app.core.ooc_copies import split_emails

    if not split_emails(p.mail_to):
        return "No To address is set."
    if _mailbox(db, p) is None:
        return "No mailbox to send from is chosen."
    return ""


def hold_reason(db: Session, p, built: dict, now: datetime | None = None) -> str:
    """Why this report should not go out now: the last ERP read failed, or the values are old. "" when it can go."""
    from app.models.erp_learning import ErpLearningRun as Run

    now = now or _now()
    if not p.enabled:
        return "The night read from the ERP is off for this DSR, so its values can be old."
    ended = (db.query(Run).filter(Run.kind == dsr.KIND, Run.tenant_id == p.tenant_id, Run.status.in_(("done", "failed")))
             .order_by(Run.created_at.desc()).limit(20).all())
    last = next((r for r in ended if (r.report or {}).get("profile_id") in (None, "", p.id)), None)
    if last is not None and last.status == "failed":
        return f"The last read from the ERP failed: {last.error or 'no reason given'}"[:500]
    live = [j for j in built["jobs"] if not j["cleared"]]
    since = now - timedelta(hours=p.hold_after_hours or 24)
    old = [j for j in live if not j["read_at"] or datetime.fromisoformat(j["read_at"]) < since]
    if live and len(old) * 2 > len(live):
        return f"{len(old)} of {len(live)} open jobs were not read from the ERP in the last {p.hold_after_hours or 24} hours."
    return ""


def message(db: Session, p, built: dict, now: datetime | None = None) -> tuple[EmailMessage, str]:
    """(the mail, its file name). Raises ValueError when it would name Cargora."""
    from email.utils import make_msgid

    from app.core.ooc_copies import COPY_HEADER, split_emails

    today = dsr._ist(now or _now()).date()
    box, company = _mailbox(db, p), company_name(db, p.tenant_id)
    words = {"name": p.name, "date": f"{today:%d.%m.%Y}", "company": company}

    def fill(text: str) -> str:
        for k, v in words.items():
            text = text.replace("{" + k + "}", v)
        return text

    subject = " ".join(fill(p.mail_subject.strip() or SUBJECT).split())
    body, name = fill(p.mail_body.strip() or BODY), dsr.file_name(p, today)
    cells = [str(v) for s in built["sheets"] for v in [s["name"], *s["heads"].values()]]
    cells += [str(r.get(k) or "") for s in built["sheets"] for r in s["rows"] for k in s["columns"]]
    for where, text in (("sender", box.email), ("subject", subject), ("text", body), ("file name", name), ("report", "\n".join(cells))):
        if NEVER in text.lower():
            raise ValueError(f"The mail's {where} names Cargora - change it first.")
    msg = EmailMessage()
    msg["From"] = box.email
    msg["To"] = ", ".join(split_emails(p.mail_to))
    if split_emails(p.mail_cc):
        msg["Cc"] = ", ".join(split_emails(p.mail_cc))
    if box.reply_to and NEVER not in box.reply_to.lower():
        msg["Reply-To"] = box.reply_to
    msg["Subject"] = subject
    msg[COPY_HEADER] = "dsr"                   # our own mail: Mail Intake never takes it for a pre-alert
    msg["Message-ID"] = make_msgid("dsr", domain=box.email.rsplit("@", 1)[-1])
    msg.set_content(body)
    msg.add_attachment(dsr.to_excel(built, company), maintype=XLSX[0], subtype=XLSX[1], filename=name)
    return msg, name


def _deliver(box, msg: EmailMessage, smtp_factory=None) -> None:
    """Through the company's own mail server, with the mailbox's own app password (as the OOC copies)."""
    from app.core.mail_crypto import decrypt_secret
    from app.core.ooc_copies import smtp_host_for

    factory = smtp_factory or (lambda host: smtplib.SMTP_SSL(host, 465, timeout=60))
    with factory(smtp_host_for(box.host)) as s:
        s.login(box.email, decrypt_secret(box.app_password_encrypted))
        s.send_message(msg)


def _finish(db: Session, row, status: str, reason: str = "") -> object:
    row.status, row.reason = status, reason[:2000]
    db.commit()
    return row


def _send(db: Session, p, row, built: dict, *, by: str, now: datetime, smtp_factory=None):
    """Send the claimed row's report. Whatever happens is on the row."""
    try:
        msg, name = message(db, p, built, now)
    except ValueError as exc:
        return _finish(db, row, "held", str(exc))
    row.mail_from, row.mail_to, row.mail_cc = str(msg["From"]), str(msg["To"]), str(msg["Cc"] or "")
    row.subject, row.file_name, row.message_id = str(msg["Subject"])[:500], name[:255], str(msg["Message-ID"])
    row.sent_by = by
    db.commit()
    try:
        _deliver(_mailbox(db, p), msg, smtp_factory)
    except Exception as exc:  # noqa: BLE001
        logger.warning("DSR mail %s failed", row.id, exc_info=True)
        return _finish(db, row, "error", f"{type(exc).__name__}: {exc}")
    row.sent_at = now
    return _finish(db, row, "sent")


def _claim(db: Session, p, slot: str | None, take=()) -> object | None:
    """The day's row, ours alone: a new one, or the one already there in one of the `take` statuses. None = somebody
    else's, or already done."""
    from app.models.dsr import DsrSend as S

    row = db.query(S).filter(S.profile_id == p.id, S.slot == slot).first() if slot else None
    if row is not None:
        n = (db.query(S).filter(S.id == row.id, S.status.in_(tuple(take))).update({"status": "sending", "reason": ""}, synchronize_session=False)
             if take else 0)
        db.commit()
        db.refresh(row)
        return row if n else None
    row = S(tenant_id=p.tenant_id, profile_id=p.id, slot=slot, status="sending")
    try:
        with db.begin_nested():
            db.add(row)
    except IntegrityError:
        db.rollback()
        return None
    db.commit()
    return row


def _sent_by_hand(db: Session, p, now: datetime) -> bool:
    """A person sent it today already: the automatic one would be the second."""
    from app.models.dsr import DsrSend as S

    last = (db.query(S).filter(S.profile_id == p.id, S.slot.is_(None), S.status == "sent").order_by(S.created_at.desc()).first())
    return last is not None and dsr._ist(last.sent_at).date() == dsr._ist(now).date()


def one(db: Session, p, now: datetime, smtp_factory=None) -> str:
    """One DSR at this minute; the day's status when something was done, else ""."""
    from app.models.dsr import DsrSend as S

    ist = dsr._ist(now)
    days = p.send_days if p.send_days is not None else [0, 1, 2, 3, 4, 5]
    if p.mail_mode not in ("review", "auto") or ist.weekday() not in days or not dsr.RUN_TIME.match(p.send_time or ""):
        return ""
    at = ist.replace(hour=int(p.send_time[:2]), minute=int(p.send_time[3:]), second=0, microsecond=0)
    if ist < at:
        return ""
    slot = ist.date().isoformat()
    row = db.query(S).filter(S.profile_id == p.id, S.slot == slot).first()
    if (row is not None and row.status != "held") or _sent_by_hand(db, p, now):
        return ""
    if ist > at + timedelta(hours=HOLD_HOURS):
        if row is None and dsr._ist(p.updated_at) < at:       # not one switched on after today's send time
            row = _claim(db, p, slot)
            if row is not None:
                _finish(db, row, "held", f"The send time {p.send_time} passed while the mail sender was not running - press Send now.")
                return "held"
        return ""
    if row is not None and dsr._aware(row.updated_at) > now - timedelta(minutes=5):
        return ""                                             # held: looked at again every few minutes
    row = _claim(db, p, slot, take=("held",))
    if row is None:
        return ""
    try:
        built = dsr.build(db, p)
        row.jobs = len(built["jobs"])
        if not built["jobs"]:
            return _finish(db, row, "no_jobs", "The DSR has no jobs today - nothing was sent.").status
        why = not_ready(db, p) or hold_reason(db, p, built, now)
        if why:
            return _finish(db, row, "held", why).status
        if p.mail_mode == "review":
            return _finish(db, row, "review", "Ready - open the report and press Send now.").status
    except Exception as exc:  # noqa: BLE001 - nothing was sent yet
        logger.exception("DSR mail of %s not made", p.id)
        db.rollback()
        return _finish(db, row, "held", f"The report could not be made: {type(exc).__name__}: {exc}").status
    return _send(db, p, row, built, by="", now=now, smtp_factory=smtp_factory).status


def tick(db: Session, now: datetime | None = None, smtp_factory=None) -> dict[str, int]:
    """Every DSR whose mail is on, once a minute."""
    from app.models.dsr import DsrProfile

    out: dict[str, int] = {}
    for pid in [i for (i,) in db.query(DsrProfile.id).filter(DsrProfile.mail_mode.in_(("review", "auto"))).all()]:
        try:
            p = db.get(DsrProfile, pid)
            got = one(db, p, now or _now(), smtp_factory) if p is not None else ""
        except Exception:  # noqa: BLE001 - one DSR never stops the others
            logger.exception("DSR mail %s failed", pid)
            db.rollback()
            continue
        if got:
            out[got] = out.get(got, 0) + 1
    return out


def send_now(db: Session, p, *, by: str, anyway: bool = False, now: datetime | None = None, smtp_factory=None) -> dict:
    """A person's Send. {"error"} = it cannot go; {"hold": why} = the values are old: sent only with anyway=True;
    {"row"} = tried, its status says how it went. Today's row that waits (review / held) becomes this one."""
    now = now or _now()
    why = not_ready(db, p)
    if why:
        return {"error": why}
    built = dsr.build(db, p)
    if not built["jobs"]:
        return {"error": "The DSR has no jobs - nothing to send."}
    why = "" if anyway else hold_reason(db, p, built, now)
    if why:
        return {"hold": why}
    slot = dsr._ist(now).date().isoformat()
    row = _claim(db, p, slot, take=("review", "held")) if _waits(db, p, slot) else _claim(db, p, None)
    if row is None:
        return {"error": "This report is being sent at this moment."}
    row.jobs = len(built["jobs"])
    return {"row": _send(db, p, row, built, by=by or "a person", now=now, smtp_factory=smtp_factory)}


def _waits(db: Session, p, slot: str) -> bool:
    from app.models.dsr import DsrSend as S

    return db.query(S.id).filter(S.profile_id == p.id, S.slot == slot, S.status.in_(("review", "held"))).first() is not None


def log(db: Session, p, limit: int = 30) -> list[dict]:
    from app.models.dsr import DsrSend as S

    def iso(t):
        return dsr._aware(t).isoformat() if t else None

    return [{"id": r.id, "created_at": iso(r.created_at), "automatic": r.slot is not None, "status": r.status,
             "reason": r.reason, "from": r.mail_from, "to": r.mail_to, "cc": r.mail_cc, "subject": r.subject,
             "file_name": r.file_name, "jobs": r.jobs, "sent_by": r.sent_by, "sent_at": iso(r.sent_at)}
            for r in db.query(S).filter(S.profile_id == p.id).order_by(S.created_at.desc()).limit(limit).all()]


def start_scheduler() -> bool:
    """In the mail process (beside OOC Copy Automation), once: its own thread, a look every minute."""
    global _started
    from app.core.config import get_settings

    if _started or get_settings().mail_intake_minutes <= 0:
        return False

    def _loop() -> None:
        from app.db.session import SessionLocal

        time.sleep(60)
        while True:
            db = SessionLocal()
            try:
                got = tick(db)
                if got:
                    logger.info("DSR mail: %s", got)
            except Exception:  # noqa: BLE001 - never stop the loop
                logger.exception("DSR mail check failed")
            finally:
                db.close()
            time.sleep(60)

    threading.Thread(target=_loop, daemon=True, name="dsr-mail").start()
    _started = True
    return True
