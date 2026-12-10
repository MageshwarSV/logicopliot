"""Mail intake / auto-forward: copy pre-alerts from a customer's own mailbox into Cargora (Dec 2026, 4S).

Why: the customer's staff forwarded pre-alerts to Cargora by hand, and about three in four were never
forwarded (4S Nokia Air, 25 Nov - 9 Dec 2026: 216 arrived, 49 forwarded). Now a SOURCE mailbox
(Super Admin > Mail intake) is read every few minutes and each mail that matches a RULE is copied,
unchanged, into one of Cargora's own connected mailboxes - the email puller makes the job as before.

No AI: rules are plain words in the subject and parts of the sender address (models/mail_intake.py).

One check of one source, start to finish:
  1. log in, open the folder READ-ONLY (nothing can be marked read), compare UIDVALIDITY
  2. the first time: start from the newest mail (nothing old is sent); then only UIDs after last_uid
  3. read the headers only (BODY.PEEK), skip a Message-ID already in the log
  4. first matching rule wins; watch mode logs "would forward", on mode copies the whole original
     (BODY.PEEK[]) into the destination mailbox as UNREAD and dated now - the puller reads today's
     unread mail - and logs "forwarded"
  5. last_uid moves on after each mail; a copy that fails stops the check there, so that mail is
     tried again next time instead of being lost

The source mailbox is never changed: no flags, no moves, no deletes, nothing sent from it.
"""
from __future__ import annotations

import email
import imaplib
import logging
import re
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.header import decode_header, make_header
from email.utils import getaddresses, parseaddr

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

HEADER_FIELDS = "BODY.PEEK[HEADER.FIELDS (FROM TO CC SUBJECT MESSAGE-ID DATE)]"
BATCH = 40                 # mails per IMAP fetch (big batches time out on Zoho)
MAX_PER_CHECK = 400        # never more than this many mails in one check of one source
_scheduler_started = False
_check_lock = threading.Lock()


# ------------------------------------------------------------------------------------- rules

def _norm(s: str | None) -> str:
    """Upper case, runs of spaces as one - mail clients fold long subjects with extra spaces."""
    return re.sub(r"\s+", " ", s or "").strip().upper()


def _words(v) -> list[str]:
    return [_norm(w) for w in (v or []) if _norm(w)]


@dataclass
class RuleView:
    id: str | None
    name: str
    must_contain: list[str]
    any_of: list[str]
    never_if: list[str]
    senders_allowed: list[str]
    senders_blocked: list[str]
    destination_email: str = ""
    destination_mailbox_id: str | None = None


def rule_view(rule, destination_email: str = "") -> RuleView:
    return RuleView(id=getattr(rule, "id", None), name=rule.name, must_contain=_words(rule.must_contain),
                    any_of=_words(rule.any_of), never_if=_words(rule.never_if),
                    senders_allowed=[s.strip().lower() for s in (rule.senders_allowed or []) if s and s.strip()],
                    senders_blocked=[s.strip().lower() for s in (rule.senders_blocked or []) if s and s.strip()],
                    destination_email=destination_email,
                    destination_mailbox_id=getattr(rule, "destination_mailbox_id", None))


def check_rule(rule: RuleView, sender: str, subject: str) -> tuple[bool, str]:
    """(matches, why). Why is plain words for the log: what made it match, or the first thing that did not."""
    s, frm = _norm(subject), (sender or "").lower()
    for w in rule.never_if:
        if w in s:
            return False, f'subject has "{w}"'
    for b in rule.senders_blocked:
        if b in frm:
            return False, f'sender blocked ({b})'
    if rule.senders_allowed and not any(a in frm for a in rule.senders_allowed):
        return False, "sender not in the allowed list"
    for w in rule.must_contain:
        if w not in s:
            return False, f'subject lacks "{w}"'
    if rule.any_of:
        hit = next((w for w in rule.any_of if w in s), None)
        if hit is None:
            return False, "subject has none of: " + ", ".join(rule.any_of)
        return True, f'matched "{hit}"' + (f' + {", ".join(rule.must_contain)}' if rule.must_contain else "")
    return True, "matched" + (f' {", ".join(rule.must_contain)}' if rule.must_contain else "")


def first_match(rules: list[RuleView], sender: str, subject: str, own_addresses: set[str]) -> tuple[RuleView | None, str]:
    """The first rule (already in priority order) that matches - or None and the closest reason."""
    frm = (sender or "").lower()
    if frm in own_addresses:
        return None, "sent from a Cargora mailbox (never sent round again)"
    reasons = []
    for r in rules:
        ok, why = check_rule(r, sender, subject)
        if ok:
            return r, why
        reasons.append(f"{r.name}: {why}")
    return None, "; ".join(reasons[:3]) if reasons else "no active rule"


# ------------------------------------------------------------------------------------- IMAP

def _dec(v) -> str:
    try:
        return str(make_header(decode_header(v or ""))).replace("\r", " ").replace("\n", " ").strip()
    except Exception:  # noqa: BLE001
        return (v or "").strip()


def _parse_headers(raw: bytes) -> dict:
    m = email.message_from_bytes(raw)
    name, addr = parseaddr(_dec(m.get("From")))
    to = [a.lower() for _, a in getaddresses([_dec(m.get("To")), _dec(m.get("Cc"))]) if a]
    return {"sender": (addr or "").lower(), "sender_name": name, "subject": _dec(m.get("Subject"))[:500],
            "message_id": (m.get("Message-ID") or "").strip()[:998], "date": _dec(m.get("Date")), "to": to}


def _login(host: str, user: str, password_encrypted: str) -> imaplib.IMAP4_SSL:
    from app.core.mail_crypto import decrypt_secret

    conn = imaplib.IMAP4_SSL(host, timeout=90)
    conn.login(user, decrypt_secret(password_encrypted))
    return conn


def _uid_validity(conn) -> str | None:
    typ, data = conn.response("UIDVALIDITY")
    return (data[0].decode() if data and data[0] else None) if typ == "OK" else None


def _fetch_headers(conn, uids: list[int]) -> dict[int, dict]:
    out: dict[int, dict] = {}
    for i in range(0, len(uids), BATCH):
        chunk = ",".join(str(u) for u in uids[i:i + BATCH])
        typ, data = conn.uid("FETCH", chunk, f"(UID {HEADER_FIELDS})")
        if typ != "OK":
            raise RuntimeError(f"could not read mail headers ({typ})")
        for part in data or []:
            if isinstance(part, tuple):
                m = re.search(rb"UID (\d+)", part[0])
                if m:
                    out[int(m.group(1))] = _parse_headers(part[1])
    return out


def _aware(t: datetime | None) -> datetime | None:
    return t.replace(tzinfo=t.tzinfo or timezone.utc) if t else None


def _first_uid_from(conn, start: datetime) -> int | None:
    """The first mail (UID) that arrived at or after `start`, or None when none has yet. The server's own
    arrival time (INTERNALDATE) decides; SEARCH SINCE is by date only, so a day earlier is asked for."""
    since = (start - timedelta(days=1)).strftime("%d-%b-%Y")
    typ, data = conn.uid("SEARCH", None, "SINCE", since)
    uids = sorted(int(x) for x in (data[0].split() if typ == "OK" and data and data[0] else []))
    for i in range(0, len(uids), BATCH):
        chunk = ",".join(str(u) for u in uids[i:i + BATCH])
        typ, got = conn.uid("FETCH", chunk, "(UID INTERNALDATE)")
        if typ != "OK":
            raise RuntimeError(f"could not read arrival times ({typ})")
        times: list[tuple[int, datetime]] = []
        for part in got or []:
            line = part[0] if isinstance(part, tuple) else part
            if not isinstance(line, bytes):
                continue
            m, tt = re.search(rb"UID (\d+)", line), imaplib.Internaldate2tuple(line)
            if m and tt:
                times.append((int(m.group(1)), datetime.fromtimestamp(time.mktime(tt), tz=timezone.utc)))
        for uid, at in sorted(times):
            if at >= start:
                return uid
    return None


def _fetch_full(conn, uid: int) -> bytes:
    typ, data = conn.uid("FETCH", str(uid), "(BODY.PEEK[])")     # PEEK: the source stays unread
    for part in data or []:
        if isinstance(part, tuple) and part[1]:
            return part[1]
    raise RuntimeError(f"could not read mail UID {uid} ({typ})")


def _append(dest_conn, raw: bytes) -> None:
    """Into the destination INBOX, unread (no flags) and dated now - the puller reads today's unread mail."""
    typ, data = dest_conn.append("INBOX", None, imaplib.Time2Internaldate(time.time()), raw)
    if typ != "OK":
        raise RuntimeError(f"could not copy into the Cargora mailbox ({typ} {data})")


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ------------------------------------------------------------------------------------- one check

def _rules_for(db: Session, source) -> list[RuleView]:
    from app.models.connected_mailbox import ConnectedMailbox
    from app.models.mail_intake import MailIntakeRule

    rows = (db.query(MailIntakeRule).filter(MailIntakeRule.source_id == source.id, MailIntakeRule.active.is_(True))
            .order_by(MailIntakeRule.priority, MailIntakeRule.created_at).all())
    boxes = {b.id: b for b in db.query(ConnectedMailbox).all()}
    return [rule_view(r, boxes[r.destination_mailbox_id].email if r.destination_mailbox_id in boxes else "") for r in rows]


def _own_addresses(db: Session) -> set[str]:
    from app.models.connected_mailbox import ConnectedMailbox

    return {b.email.lower() for b in db.query(ConnectedMailbox).all()}


def check_source(db: Session, source, *, connect=None, connect_dest=None) -> dict:
    """One check of one source. Returns counts; the source row is updated (last_uid, last_check_at,
    last_error) and every mail looked at gets one MailIntakeLog row. `connect` / `connect_dest` are
    for tests (a fake IMAP)."""
    from app.models.connected_mailbox import ConnectedMailbox
    from app.models.mail_intake import MailIntakeLog

    counts = {"looked": 0, "forwarded": 0, "watch": 0, "skipped": 0, "errors": 0}
    if source.mode == "paused":
        return counts
    rules = _rules_for(db, source)
    own = _own_addresses(db)
    conn = (connect or (lambda s: _login(s.host, s.email, s.app_password_encrypted)))(source)
    dest_conns: dict[str, object] = {}
    try:
        typ, _ = conn.select(source.folder or "INBOX", readonly=True)
        if typ != "OK":
            raise RuntimeError(f"could not open folder {source.folder!r}")
        validity = _uid_validity(conn)
        typ, data = conn.uid("SEARCH", None, "ALL")
        all_uids = [int(x) for x in (data[0].split() if data and data[0] else [])]
        newest = max(all_uids) if all_uids else 0
        if source.last_uid is None or (validity and source.uid_validity and validity != source.uid_validity):
            # first check (or the folder was rebuilt, or a new start time): from the start date and time
            # when one is set, else from now - mail before it is never sent
            start = _aware(source.start_from)
            first = _first_uid_from(conn, start) if start and start <= _now() else None
            source.last_uid = (first - 1) if first else newest
            source.uid_validity = validity
            source.last_check_at, source.last_error = _now(), None
            db.commit()
            if not first:
                return {**counts, "started_at_uid": newest}
            all_uids = [u for u in all_uids if u >= first]      # and read them now
        source.uid_validity = validity or source.uid_validity
        todo = [u for u in all_uids if u > (source.last_uid or 0)][:MAX_PER_CHECK]
        if not todo:
            source.last_check_at, source.last_error = _now(), None
            db.commit()
            return counts
        heads = _fetch_headers(conn, todo)
        for uid in todo:
            h = heads.get(uid)
            if h is None:                       # deleted between SEARCH and FETCH
                source.last_uid = uid
                continue
            mid = h["message_id"] or f"<no-message-id uid {uid} {source.uid_validity}>"
            if db.query(MailIntakeLog.id).filter(MailIntakeLog.source_id == source.id,
                                                 MailIntakeLog.message_id == mid).first():
                source.last_uid = uid
                continue
            counts["looked"] += 1
            rule, why = first_match(rules, h["sender"], h["subject"], own)
            log = MailIntakeLog(tenant_id=source.tenant_id, source_id=source.id, message_id=mid, uid=uid,
                                sender=h["sender"][:320], subject=h["subject"][:500], created_at=_now(),
                                rule_id=rule.id if rule else None, rule_name=rule.name if rule else "",
                                destination_email=rule.destination_email if rule else "", reason=why[:2000])
            if rule is None:
                log.decision = "skipped"
                counts["skipped"] += 1
            elif source.mode != "on":
                log.decision = "watch"
                counts["watch"] += 1
            else:
                try:
                    raw = _fetch_full(conn, uid)
                    box = db.get(ConnectedMailbox, rule.destination_mailbox_id)
                    if box is None:
                        raise RuntimeError("the destination Cargora mailbox is no longer connected")
                    if box.id not in dest_conns:
                        dest_conns[box.id] = (connect_dest or (lambda b: _login(b.host, b.email, b.app_password_encrypted)))(box)
                    _append(dest_conns[box.id], raw)
                    log.decision = "forwarded"
                    counts["forwarded"] += 1
                    source.last_forward_at = _now()
                except Exception as exc:  # noqa: BLE001 - stop here; this mail is tried again next check
                    counts["errors"] += 1
                    source.last_error = f"copy failed for '{h['subject'][:80]}': {exc}"[:2000]
                    source.last_check_at = _now()
                    db.commit()
                    logger.warning("mail intake %s: %s", source.email, source.last_error)
                    return counts
            db.add(log)
            source.last_uid = uid
            db.commit()
        source.last_check_at, source.last_error = _now(), None
        db.commit()
        return counts
    finally:
        for c in [conn, *dest_conns.values()]:
            try:
                c.logout()
            except Exception:  # noqa: BLE001
                pass


def _tenant_filter() -> set[str]:
    from app.core.config import get_settings

    return {t.strip() for t in (get_settings().mail_intake_tenants or "").split(",") if t.strip()}


def is_on(db: Session) -> bool:
    """The master switch on the screen (Super Admin > Mail intake). Off = nothing is read."""
    from app.core.system_settings import get_system_settings

    return bool(get_system_settings(db).mail_intake_on)


def set_on(db: Session, on: bool, by: str) -> dict:
    from app.core.system_settings import get_system_settings

    ss = get_system_settings(db)
    ss.mail_intake_on, ss.mail_intake_changed_by, ss.mail_intake_changed_at = bool(on), (by or "")[:255], _now()
    db.commit()
    return switch_out(db)


def switch_out(db: Session) -> dict:
    from app.core.config import get_settings
    from app.core.system_settings import get_system_settings

    ss = get_system_settings(db)
    return {"on": bool(ss.mail_intake_on), "changed_by": ss.mail_intake_changed_by or "",
            "changed_at": ss.mail_intake_changed_at.isoformat() if ss.mail_intake_changed_at else None,
            "every_minutes": max(0, get_settings().mail_intake_minutes)}


def run_all(db: Session) -> list[dict]:
    """Check every source in watch / on mode (only MAIL_INTAKE_TENANTS' when set). One failing source
    never stops the others: its error goes to last_error."""
    from app.models.mail_intake import MailIntakeSource

    if not is_on(db):
        return []
    from app.core.config import get_settings

    default_every = max(1, get_settings().mail_intake_minutes or 1)
    now = _now()

    def due(src) -> bool:
        """Checked again once its own interval has passed since the last check (a small 20 s slack, so a
        check that ran a little late is not pushed a whole extra round)."""
        start = _aware(src.start_from)
        if start and start > now:
            return False                    # its start date and time has not come yet
        if src.last_check_at is None or src.last_uid is None:
            return True
        every = src.check_every_minutes or default_every
        last = src.last_check_at if src.last_check_at.tzinfo else src.last_check_at.replace(tzinfo=timezone.utc)
        return (now - last).total_seconds() >= every * 60 - 20

    only = _tenant_filter()
    q = db.query(MailIntakeSource).filter(MailIntakeSource.mode.in_(("watch", "on")))
    if only:
        q = q.filter(MailIntakeSource.tenant_id.in_(only))
    out = []
    with _check_lock:
        for src in q.all():
            if not due(src):
                continue
            try:
                out.append({"source": src.email, **check_source(db, src)})
            except Exception as exc:  # noqa: BLE001
                db.rollback()
                src = db.get(MailIntakeSource, src.id)
                src.last_error = f"{type(exc).__name__}: {exc}"[:2000]
                src.last_check_at = _now()
                db.commit()
                logger.warning("mail intake %s failed: %s", src.email, src.last_error)
                out.append({"source": src.email, "error": src.last_error})
    return out


TICK_S = 60      # the loop looks every minute; a mailbox is checked when its own interval has passed


def start_scheduler() -> bool:
    """Background check (MAIL_INTAKE_MINUTES 0 = off; otherwise it is the default interval for a mailbox
    with none of its own). main.py starts it only in the process
    that owns the "mail_intake" part (process_role.py) and holds the singleton worker lock."""
    global _scheduler_started
    from app.core.config import get_settings

    interval = max(0, get_settings().mail_intake_minutes)
    if _scheduler_started or interval <= 0:
        return False

    def _loop():
        from app.db.session import SessionLocal

        time.sleep(20)
        while True:
            db = SessionLocal()
            try:
                res = run_all(db)
                moved = [r for r in res if r.get("forwarded") or r.get("watch") or r.get("error")]
                if moved:
                    logger.info("mail intake: %s", moved)
            except Exception:  # noqa: BLE001 - never stop the loop
                logger.exception("mail intake check failed")
            finally:
                db.close()
            time.sleep(TICK_S)          # each mailbox is checked on its own interval (run_all's due())

    threading.Thread(target=_loop, daemon=True, name="mail-intake").start()
    _scheduler_started = True
    return True


# ------------------------------------------------------------------------------------- test on past mail

def _subject_key(s: str) -> str:
    return re.sub(r"^((RE|FWD?|FW|AW)\s*:\s*)+", "", _norm(s))[:60]


def test_source(db: Session, source, days: int = 30, *, connect=None) -> dict:
    """Read-only: run the rules over the source's last `days` of mail and compare with what its users
    forwarded by hand to the rules' destination mailboxes (found in its Sent folder). Nothing is copied
    and nothing is marked read. The result is saved on the source (last_test) and returned."""
    days = max(1, min(int(days or 30), 60))
    rules = _rules_for(db, source)
    own = _own_addresses(db)
    dests = {r.destination_email.lower() for r in rules if r.destination_email}
    since = (_now() - timedelta(days=days)).strftime("%d-%b-%Y")
    conn = (connect or (lambda s: _login(s.host, s.email, s.app_password_encrypted)))(source)
    result: dict = {"days": days, "at": _now().isoformat(), "inbox": 0, "would_forward": 0, "by_rule": {},
                    "examples_forward": [], "examples_skipped_close": [], "manual": 0, "manual_caught": 0,
                    "manual_missed": [], "forward_not_manual": 0}
    try:
        conn.select(source.folder or "INBOX", readonly=True)
        typ, data = conn.uid("SEARCH", None, "SINCE", since)
        uids = [int(x) for x in (data[0].split() if data and data[0] else [])]
        heads = _fetch_headers(conn, uids)
        result["inbox"] = len(heads)
        hit_keys = set()
        for h in heads.values():
            rule, why = first_match(rules, h["sender"], h["subject"], own)
            if rule:
                result["would_forward"] += 1
                result["by_rule"][rule.name] = result["by_rule"].get(rule.name, 0) + 1
                hit_keys.add(_subject_key(h["subject"]))
                if len(result["examples_forward"]) < 15:
                    result["examples_forward"].append({"sender": h["sender"], "subject": h["subject"][:160], "rule": rule.name})
            elif any(w in _norm(h["subject"]) for r in rules for w in (r.any_of or r.must_contain)[:4]) \
                    and len(result["examples_skipped_close"]) < 15:
                result["examples_skipped_close"].append({"sender": h["sender"], "subject": h["subject"][:160], "why": why[:200]})
        # what people forwarded by hand to the destination mailboxes
        sent_folder = next((f for f in ("Sent", "Sent Items", "[Gmail]/Sent Mail") if conn.select(f, readonly=True)[0] == "OK"), None)
        if sent_folder and dests:
            typ, data = conn.uid("SEARCH", None, "SINCE", since)
            suids = [int(x) for x in (data[0].split() if data and data[0] else [])]
            manual_keys = []
            for h in _fetch_headers(conn, suids).values():
                if dests & set(h["to"]) and _subject_key(h["subject"]) not in ("", "(NO SUBJECT)"):
                    manual_keys.append((_subject_key(h["subject"]), h["subject"]))
            result["manual"] = len(manual_keys)
            result["manual_caught"] = sum(1 for k, _ in manual_keys if k in hit_keys)
            result["manual_missed"] = [s[:160] for k, s in manual_keys if k not in hit_keys][:15]
            result["forward_not_manual"] = len(hit_keys - {k for k, _ in manual_keys})
    finally:
        try:
            conn.logout()
        except Exception:  # noqa: BLE001
            pass
    source.last_test = result
    db.commit()
    return result
