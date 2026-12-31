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
     unread mail - and logs "forwarded". Only approved copies of rules forward (each rule has its own
     approval); a mail only a rule waiting for approval matches is logged "waiting" and forwarded when
     that rule is approved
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
from email.utils import getaddresses, parseaddr, parsedate_to_datetime

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

HEADER_FIELDS = ("BODY.PEEK[HEADER.FIELDS "
                 "(FROM TO CC SUBJECT MESSAGE-ID DATE REFERENCES IN-REPLY-TO X-CARGORA X-COPY-FORWARD)]")
BATCH = 40                 # mails per IMAP fetch (big batches time out on Zoho)
MAX_PER_CHECK = 400        # never more than this many mails in one check of one source
ONE_JOB_PER_THREAD_DAYS = 30   # a reply to a pre-alert we already sent is the same shipment
MAX_PREVIEW = 500          # matching mails listed by "Test on past days" (the Email Preview tab)
_scheduler_started = False
_check_lock = threading.Lock()


# ------------------------------------------------------------------------------------- rules

def _norm(s: str | None) -> str:
    """Upper case, runs of spaces as one - mail clients fold long subjects with extra spaces."""
    return re.sub(r"\s+", " ", s or "").strip().upper()


_REPLY_PREFIX = re.compile(r"^(?:RE|FW|FWD|AW|WG|TR|SV|VS)(?:\[\d+\])?\s*[:：]\s*")


def _thread_subject(s: str | None) -> str:
    """The subject without its RE: / FW: prefixes. A reply keeps the subject of the mail it
    answers; a new pre-alert that an agent sends inside an old thread has a new BL / AWB / date
    in it (Kuehne + Nagel sends every new Nokia ocean BL as a reply in one long thread)."""
    t = _norm(s)
    while (n := _REPLY_PREFIX.sub("", t, count=1)) != t:
        t = n.strip()
    return t


# What the email puller wrote for a mail it read but made no job from.
NO_JOB_VERDICTS = ("no_documents", "unreadable", "no_customer", "ambiguous", "error")
# Real documents. Pictures are left out: a signature logo or a pasted screenshot is not a pre-alert.
DOCUMENT_KINDS = ("pdf", "excel", "word", "zip")


def documents_but_no_job(db: Session, tenant_id: str, answered: list[str], subject: str, full) -> str | None:
    """Why a mail that would be held as "Same shipment" (a reply in a thread already sent) must go through
    after all - or None to hold it.

    It goes through when (1) it carries real documents, (2) every mail of the thread it answers was read by
    the email puller and made no job (e.g. the agent's first "pre-alert" with nothing attached, a "please
    file under MOOWR" note), and (3) no recent job of this customer carries a number its subject names.
    15-16 Dec 2026: Flex 6283102512 and Geodis HKGA26557555 - the mails with the documents were held, the
    earlier mail of the thread had made no job, and the shipment never reached Cargora.
    A mail the puller has not read yet may still make a job, so a reply to it is held as before."""
    from app.core import shipment_check as sc
    from app.core.duplicate_hbl import job_for_bills
    from app.models.email_seen import EmailSeen

    if not answered:
        return None
    seen = {e.message_id: e for e in db.query(EmailSeen).filter(EmailSeen.message_id.in_(answered))}
    if any(m not in seen or seen[m].job_id or seen[m].verdict not in NO_JOB_VERDICTS for m in answered):
        return None
    parts = full() if full else None
    docs = [n for n, kind in (parts or {}).get("files", []) if kind in DOCUMENT_KINDS]
    if not docs:
        return None
    nums = sc.numbers(subject)
    if nums:
        job, bill = job_for_bills(db, tenant_id, nums)
        if job is not None:
            return None
    return (f"it carries documents ({', '.join(docs[:3])}) and the earlier mail of the thread made no job "
            f"({seen[answered[0]].verdict.replace('_', ' ')}) - sent as the pre-alert")


def reply_naming_new_shipment(db: Session, rules: list["RuleView"], sender: str, subject: str, own: set[str],
                              to, full, known, source_email: str, tenant_id: str,
                              needs_invoice: bool = False) -> tuple["RuleView | None", str]:
    """A reply / forward ("RE:", "FW:") that no rule took, that is a new pre-alert after all: (the rule that
    takes it, why) - or (None, "").

    Taken when ALL hold: (1) a rule takes the subject once its RE: / FW: prefix is removed - so the reply marker
    was the only thing in the way, (2) no skip word a person wrote ("CHECKLIST", "ARRIVAL" ...) is in it,
    (3) it is from outside the customer, (4) its subject names the house bill with a label ("BL -", "HBL NO",
    "HAWB:", "HB#" - email_bl.extract_bl_number; a bare number can be a PO, an invoice or a quote), and neither
    it nor any other number in the subject is a job in Cargora or in a forwarded mail still waiting to be read
    (shipment_check.Known), and (5) it carries real documents. A real reply names a shipment that already has a
    job, so it is still held.
    24 Dec 2026: Jusda sent BL SNLGSKONP00020 only as "RE: SEA - Pre-alert : BL - SNLGSKONP00020" - skipped on
    imports@ and muthu@ (the AI check said "a reply about an existing shipment"), entered in the ERP by hand.
    Needs the shipment check or the AI check on (`known`): without it "has no job" cannot be checked.

    `needs_invoice` (the mailbox's own setting, MailIntakeSource.reply_needs_invoice): a file must be named as an
    invoice. Shipments a team works outside Cargora have no job either, and their replies carry e-way bills and
    certificates: 6 of those on jose@, 27-31 Dec 2026, would each have made a job."""
    from app.core import shipment_check as sc
    from app.core.duplicate_hbl import job_for_bills, usable
    from app.core.email_bl import extract_bl_number

    if known is None:
        return None, ""
    bare = _thread_subject(subject)
    if not bare or bare == _norm(subject):          # not a reply or a forward
        return None, ""
    if not sc.outside(sender, source_email, own) or refused_by_skip_word(rules, sender, subject):
        return None, ""
    house = usable(extract_bl_number(subject))
    if not house:
        return None, ""
    nums = sc.numbers(subject) | {house}
    if known.find(nums):
        return None, ""
    rule, why = first_match(rules, sender, bare, own, to, full)
    if rule is None:
        return None, ""
    parts = full() if full else None
    docs = [n for n, kind in (parts or {}).get("files", []) if kind in DOCUMENT_KINDS]
    if not docs or (needs_invoice and not named_invoices(docs)):
        return None, ""
    job, _ = job_for_bills(db, tenant_id, nums)
    if job is not None:
        return None, ""
    return rule, (f"{why} once its reply prefix is removed | a reply, but house bill {house} has no job in Cargora "
                  f"and it carries documents ({', '.join(docs[:3])}) - sent as a new pre-alert")


# A file its sender named as an invoice: "2627SJT31130 Invoice Copy.pdf", "INV1007960411 (1).pdf", "CAT CI-1059.pdf".
_INVOICE_FILE = re.compile(r"(?<![a-z])(?:invoices?|inv|ci)(?![a-z])", re.IGNORECASE)
# ... and not one about it.
_NOT_THE_INVOICE = re.compile(r"check\s*list|booking|confirm|pro\s*-?forma|quot|freight|debit|credit|import|no\.?\s*list"
                             r"|scomet|declaration|vgm|swb|b[_ /]?l copy", re.IGNORECASE)


def named_invoices(names: list[str]) -> list[str]:
    """The files their sender named as an invoice, without the ones only about it."""
    return [n for n in names if _INVOICE_FILE.search(n.replace("_", " ")) and not _NOT_THE_INVOICE.search(n)]


def reply_with_invoice(db: Session, rules: list["RuleView"], sender: str, subject: str, own: set[str], to, full,
                       known, source_email: str, tenant_id: str, shipment_type: str) -> tuple["RuleView | None", str]:
    """An export agent's reply that brings the shipment's invoice, for a shipment with no job: (rule, why) or (None, "").

    Kuehne + Nagel books an export first and sends the shipper's invoice later, as a "RE:" in the same thread.
    The rule skips every RE:, and the first mail had nothing attached, so no job was made (RD-0044, 29 Dec 2026:
    1079714503 Husky, #TN#1079451679 Newall). Nearly all their other replies carry a booking confirmation, a
    checklist or a B/L copy, and stay skipped. Taken when ALL hold: an EXPORT mailbox; a rule takes the subject
    without its RE:; from outside the customer; no skip word, not about a quote; no number of the subject is a job,
    a forwarded mail, or a mail that became a job any other way; and either a file is named as an invoice that is
    not in the ERP yet, or an earlier mail on this number was sent, made no job, and this one has documents (Husky:
    "20261229072323359.pdf"). 14-29 Dec 2026, 593 replies: 12 of those taken were typed into the ERP by hand."""
    from app.core import shipment_check as sc

    if known is None or not (shipment_type or "").lower().endswith("export"):
        return None, ""
    bare = _thread_subject(subject)
    if not bare or bare == _norm(subject):
        return None, ""
    if not sc.outside(sender, source_email, own) or refused_by_skip_word(rules, sender, subject) or "QUOT" in bare:
        return None, ""
    nums = sc.numbers(subject) - known.shared
    if not nums or known.find(nums) or known.read_as_job(db, tenant_id, nums):
        return None, ""
    rule, why = first_match(rules, sender, bare, own, to, full)
    if rule is None:
        return None, ""
    files = (full() or {}).get("files", []) if full else []
    docs = [n for n, kind in files if kind in DOCUMENT_KINDS and not _NOT_THE_INVOICE.search(n)]
    invoices = named_invoices(docs)
    first = next((known.made_no_job[n] for n in sorted(nums) if known.made_no_job.get(n) in NO_JOB_VERDICTS), None)
    if not invoices and not (docs and first):
        return None, ""
    if known.entered_in_erp(db, tenant_id, nums.union(*(sc.numbers(n) for n in docs))):
        return None, ""
    brings = "the invoice" if invoices else f"documents (the earlier mail made no job: {first.replace('_', ' ')})"
    return rule, (f"{why} once its reply prefix is removed | a reply, but it brings {brings} "
                  f"({', '.join((invoices or docs)[:3])}) of a shipment with no job in Cargora - sent as a new pre-alert")


def new_in_thread(rule: "RuleView", date_header: str | None) -> bool:
    """The rule says every mail in a thread is a new pre-alert, and this mail is dated from the moment that
    was switched on. A mail from before (or with a date that cannot be read) is held as before - mail that
    arrived before the switch was already dealt with (forwarded by hand) and is never sent again."""
    since = rule.each_mail_new_from
    if since is None:
        return False
    try:
        sent = parsedate_to_datetime(date_header or "")
    except (TypeError, ValueError, IndexError):
        return False
    if sent is None:
        return False
    return _aware(sent) >= since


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
    to_contains: tuple = ()
    body_contains: tuple = ()
    has_attachment: bool = False
    attachment_name_contains: tuple = ()
    attachment_types: tuple = ()
    each_mail_new_from: datetime | None = None    # "every mail in a thread is a new pre-alert" since then

    @property
    def needs_full(self) -> bool:
        """True when the rule looks inside the mail (body / attachments) - then the whole mail is read."""
        return bool(self.body_contains or self.has_attachment or self.attachment_name_contains or self.attachment_types)


def rule_view(rule, destination_email: str = "") -> RuleView:
    return RuleView(id=getattr(rule, "id", None), name=rule.name, must_contain=_words(rule.must_contain),
                    any_of=_words(rule.any_of), never_if=_words(rule.never_if),
                    senders_allowed=[s.strip().lower() for s in (rule.senders_allowed or []) if s and s.strip()],
                    senders_blocked=[s.strip().lower() for s in (rule.senders_blocked or []) if s and s.strip()],
                    destination_email=destination_email,
                    destination_mailbox_id=getattr(rule, "destination_mailbox_id", None),
                    to_contains=tuple(x.strip().lower() for x in (getattr(rule, "to_contains", None) or []) if x and x.strip()),
                    body_contains=tuple(_words(getattr(rule, "body_contains", None))),
                    has_attachment=bool(getattr(rule, "has_attachment", False)),
                    attachment_name_contains=tuple(x.strip().lower() for x in (getattr(rule, "attachment_name_contains", None) or [])
                                                   if x and x.strip()),
                    attachment_types=tuple(x for x in (getattr(rule, "attachment_types", None) or []) if x),
                    each_mail_new_from=_aware(getattr(rule, "each_mail_new_from", None)))


def mail_parts(raw: bytes) -> dict:
    """What the body / attachment conditions look at: the body words (plain text, else the HTML's text) and
    each attachment's file name and kind."""
    from app.models.mail_intake import ATTACHMENT_TYPES

    m = email.message_from_bytes(raw)
    body, html, files = "", "", []
    for part in m.walk():
        if part.is_multipart():
            continue
        name = part.get_filename()
        disp = (part.get("Content-Disposition") or "").lower()
        if name or "attachment" in disp:
            n = _dec(name or "").lower()
            kind = next((k for k, ends in ATTACHMENT_TYPES.items() if n.endswith(ends)), "")
            if not kind and part.get_content_type() == "application/pdf":
                kind = "pdf"
            files.append((n, kind))
            continue
        try:
            text = (part.get_payload(decode=True) or b"").decode(part.get_content_charset() or "utf-8", "replace")
        except Exception:  # noqa: BLE001
            text = ""
        if part.get_content_type() == "text/plain" and not body:
            body = text
        elif part.get_content_type() == "text/html" and not html:
            html = re.sub(r"<[^>]+>", " ", text)
    return {"body": _norm(body or html)[:20000], "files": files}


def check_rule(rule: RuleView, sender: str, subject: str, to: list | None = None, full=None) -> tuple[bool, str]:
    """(matches, why). Why is plain words for the log: what made it match, or the first thing that did not.
    Cheap checks first (subject, sender, to / cc); `full()` - the whole mail, read once and only when needed -
    for a rule that looks at the body or the attachments."""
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
    hit = None
    if rule.any_of:
        hit = next((w for w in rule.any_of if w in s), None)
        if hit is None:
            return False, "subject has none of: " + ", ".join(rule.any_of)
    if rule.to_contains:
        tos = " ".join(a.lower() for a in (to or []))
        if not any(t in tos for t in rule.to_contains):
            return False, "not sent to: " + ", ".join(rule.to_contains)
    if rule.needs_full:
        parts = full() if full else None
        if parts is None:
            return False, "the mail could not be read"
        for w in rule.body_contains:
            if w not in parts["body"]:
                return False, f'body lacks "{w}"'
        files = parts["files"]
        if rule.has_attachment and not files:
            return False, "no attachment"
        if rule.attachment_name_contains and not any(n in f for f, _ in files for n in rule.attachment_name_contains):
            return False, "no attachment named: " + ", ".join(rule.attachment_name_contains)
        if rule.attachment_types and not any(k in rule.attachment_types for _, k in files):
            return False, "no attachment of type: " + ", ".join(rule.attachment_types)
    why = (f'matched "{hit}"' if hit else "matched") + (f' + {", ".join(rule.must_contain)}' if rule.must_contain else "")
    return True, why


# Reply / forward markers in a rule's skip words: they say "not this rule", not "never a pre-alert" -
# a reply can still bring a new shipment's documents (e030bb18), so they never stop the AI check.
_REPLY_MARKS = {"RE:", "FW:", "FWD:"}


def _has_word(word: str, text: str) -> bool:
    """`word` in `text` as a whole word (or phrase): "MBL" is not found in "ASSEMBLY", "OOC" not in "FOOCON"."""
    return re.search(r"(?<![A-Z0-9])" + re.escape(word) + r"(?![A-Z0-9])", text) is not None


def ignored(ignore_list: list | None, sender: str, subject: str) -> str | None:
    """Why this mail is on the mailbox's ignore list ("subject has ..." / "sender ..."), or None.
    Entries with "@" are senders (part of the From address), "WORDS + @domain" needs both; the rest are subject words, matched as whole
    words, ignoring case and extra spaces. Reads the subject and sender only - nothing is downloaded."""
    s, frm = _norm(subject), (sender or "").strip().lower()
    for raw in ignore_list or []:
        e = (raw or "").strip()
        if not e:
            continue
        if " + " in e:
            # words AND sender ("LEO COPY + @agent.com") - made by the Wrong mail button (28 Dec 2026)
            words, _, who = e.partition(" + ")
            if who.strip().lower() in frm and _has_word(_norm(words), s):
                return f'subject has "{_norm(words)}" from {who.strip().lower()}'
            continue
        if "@" in e:
            if e.lower() in frm:
                return f"sender {e.lower()}"
        elif _has_word(_norm(e), s):
            return f'subject has "{_norm(e)}"'
    return None


def refused_by_skip_word(rules: list[RuleView], sender: str, subject: str) -> str | None:
    """A rule of this mailbox that would take mail from this sender refused this one for a skip word
    ("never if") a person wrote - "ARRIVAL", "LANDING" ... Then the AI check is not asked: a person already
    said no to such mail (21 Dec 2026: the AI forwarded Expeditors arrival alerts the rules had skipped).
    Reply markers (RE: / FW:) never count. Returns "<rule>: <word>" or None."""
    s, frm = _norm(subject), (sender or "").lower()
    for r in rules:
        if any(b in frm for b in r.senders_blocked):
            continue
        if r.senders_allowed and not any(a in frm for a in r.senders_allowed):
            continue
        for w in r.never_if:
            if w not in _REPLY_MARKS and _has_word(w, s):
                return f'{r.name}: "{w}"'
    return None


def first_match(rules: list[RuleView], sender: str, subject: str, own_addresses: set[str],
                to: list | None = None, full=None) -> tuple[RuleView | None, str]:
    """The first rule (already in priority order) that matches - or None and the closest reason."""
    frm = (sender or "").lower()
    if frm in own_addresses:
        return None, "sent from a Cargora mailbox (never sent round again)"
    reasons = []
    for r in rules:
        ok, why = check_rule(r, sender, subject, to, full)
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
    # Every Message-ID above this one in the thread. A reply carries the whole chain, so one
    # look is enough however deep it is; a fresh mail carries none.
    refs = re.findall(r"<[^<>]+>", (m.get("References") or "") + " " + (m.get("In-Reply-To") or ""))
    return {"sender": (addr or "").lower(), "sender_name": name, "subject": _dec(m.get("Subject"))[:500],
            "message_id": (m.get("Message-ID") or "").strip()[:998], "date": _dec(m.get("Date")), "to": to,
            "refs": [r.strip()[:998] for r in refs], "x_cargora": (m.get("X-Copy-Forward") or m.get("X-Cargora") or "").strip()}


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


def _arrival_times(conn, uids: list[int]) -> dict[int, datetime]:
    """The server's own arrival time (INTERNALDATE) of these mails; one it does not give is left out."""
    out: dict[int, datetime] = {}
    for i in range(0, len(uids), BATCH):
        typ, got = conn.uid("FETCH", ",".join(str(u) for u in uids[i:i + BATCH]), "(UID INTERNALDATE)")
        if typ != "OK":
            raise RuntimeError(f"could not read arrival times ({typ})")
        for part in got or []:
            line = part[0] if isinstance(part, tuple) else part
            if not isinstance(line, bytes):
                continue
            m, tt = re.search(rb"UID (\d+)", line), imaplib.Internaldate2tuple(line)
            if m and tt:
                out[int(m.group(1))] = datetime.fromtimestamp(time.mktime(tt), tz=timezone.utc)
    return out


def _first_uid_from(conn, start: datetime) -> int | None:
    """The first mail (UID) that arrived at or after `start`, or None when none has yet. The server's own
    arrival time (INTERNALDATE) decides; SEARCH SINCE is by date only, so a day earlier is asked for."""
    since = (start - timedelta(days=1)).strftime("%d-%b-%Y")
    typ, data = conn.uid("SEARCH", None, "SINCE", since)
    uids = sorted(int(x) for x in (data[0].split() if typ == "OK" and data and data[0] else []))
    for i in range(0, len(uids), BATCH):
        for uid, at in sorted(_arrival_times(conn, uids[i:i + BATCH]).items()):
            if at >= start:
                return uid
    return None


COPY_WAIT_SECONDS = 600     # a mail with big attachments can take minutes to read or copy (90 s timed out at 2 MB)


def _long_wait(conn) -> None:
    sock = getattr(conn, "sock", None)
    if sock is not None:
        sock.settimeout(COPY_WAIT_SECONDS)


def _already_in(dest_conn, message_id: str) -> bool:
    """True when the Cargora mailbox already holds this mail - a copy that timed out may still have arrived,
    and copying it again would make a second job."""
    if not message_id or message_id.startswith("<no-message-id"):
        return False
    try:
        typ, _ = dest_conn.select("INBOX", readonly=True)
        if typ != "OK":
            return False
        typ, data = dest_conn.uid("SEARCH", None, "HEADER", "Message-ID", message_id)
        return typ == "OK" and bool(data and data[0] and data[0].split())
    except Exception:  # noqa: BLE001 - when the search fails, copy as before
        return False


def _fetch_full(conn, uid: int) -> bytes:
    _long_wait(conn)
    typ, data = conn.uid("FETCH", str(uid), "(BODY.PEEK[])")     # PEEK: the source stays unread
    for part in data or []:
        if isinstance(part, tuple) and part[1]:
            return part[1]
    raise RuntimeError(f"could not read mail UID {uid} ({typ})")


def _append(dest_conn, raw: bytes) -> None:
    """Into the destination INBOX, unread (no flags) and dated now - the puller reads today's unread mail."""
    _long_wait(dest_conn)
    typ, data = dest_conn.append("INBOX", None, imaplib.Time2Internaldate(time.time()), raw)
    if typ != "OK":
        raise CopyRefused(f"could not copy into the Cargora mailbox ({typ} {data})")


# A mail the Cargora mailbox will never take (Zoho: "BAD [TOOBIG] Message too large") is passed over at once.
# Only words about the message itself: "mailbox size limit exceeded" is a full mailbox, not a big mail.
TOO_BIG = re.compile(r"TOOBIG|(?:message|mail) (?:is )?too (?:large|big)|message size", re.I)
# The mailbox itself has a problem (full, busy, logged out): every mail would fail, so none is passed over.
BOX_TROUBLE = re.compile(r"quota|mailbox (?:is )?full|storage|try again|temporar|unavailable|\brate\b|too many|auth|login|\bbye\b", re.I)
COPY_TRIES = 3              # any other failure of one mail: passed over after this many checks
_refused: dict[tuple[str, int], int] = {}     # (source, uid) -> times failed; a restart only starts the count again
_reading: dict[str, tuple[int, str, dict]] = {}     # source -> the mail being looked at: (uid, message id, headers)


def give_up(exc: Exception, source_id: str, uid: int, mailboxes_ok=lambda: False) -> str:
    """Why this mail is passed over so the ones behind it still come in, or "" = stop here and try it again.
    23-27 Dec 2026: one 28 MB mail held up a mailbox for more than three days, 276 mails behind it.
    `mailboxes_ok` logs in again: a lost connection or a timeout counts against the mail only when the mailboxes
    themselves answer, so an outage never passes over a mail."""
    text = str(exc)
    if TOO_BIG.search(text):
        return "too large for the Cargora mailbox"
    if BOX_TROUBLE.search(text):
        return ""
    refused = (isinstance(exc, imaplib.IMAP4.error) and not isinstance(exc, imaplib.IMAP4.abort)) or isinstance(exc, CopyRefused)
    n = _refused[(source_id, uid)] = _refused.get((source_id, uid), 0) + 1
    if n < COPY_TRIES:
        return ""
    if not (refused or mailboxes_ok()):
        _refused.pop((source_id, uid), None)        # an outage: count afresh when it is over
        return ""
    _refused.pop((source_id, uid), None)
    return f"refused {n} times by the mail server" if refused else f"it failed {n} times while the mailboxes work"


def _answers(*logins) -> bool:
    """True when every one of these mailboxes lets us log in and answers."""
    for login in logins:
        conn = None
        try:
            conn = login()
            if conn.select("INBOX", readonly=True)[0] != "OK":
                return False
        except Exception:  # noqa: BLE001
            return False
        finally:
            try:
                if conn is not None:
                    conn.logout()
            except Exception:  # noqa: BLE001
                pass
    return True


def pass_over_unreadable(db: Session, source, exc: Exception, *, connect=None) -> bool:
    """The check itself broke on one mail (its content could not be read or worked out). After COPY_TRIES checks
    that mail is marked Error and passed over. False = the next check tries it again."""
    from app.models.mail_intake import MailIntakeLog

    at = _reading.pop(source.id, None)
    if at is None:
        return False                        # it broke before any mail: a login or folder problem
    uid, mid, h = at
    gone = give_up(exc, source.id, uid, lambda: _answers(
        lambda: (connect or (lambda s: _login(s.host, s.email, s.app_password_encrypted)))(source)))
    if not gone:
        return False
    db.add(MailIntakeLog(tenant_id=source.tenant_id, source_id=source.id, message_id=mid, uid=uid, sender=h["sender"][:320],
                         subject=h["subject"][:500], created_at=_now(), decision="error",
                         reason=f"not read: {gone} ({type(exc).__name__}: {exc})"[:2000]))
    source.last_uid = uid
    return True


class CopyRefused(RuntimeError):
    """The Cargora mailbox answered, and said no to this mail."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ------------------------------------------------------------------------------------- one check

# The fields that decide which mails a rule matches and where they go: what a rule's approval approves.
# Its name is not one of them - renaming a rule needs no approval.
SNAPSHOT_LISTS = ("must_contain", "any_of", "never_if", "senders_allowed", "senders_blocked", "to_contains",
                  "body_contains", "attachment_name_contains", "attachment_types")


def rule_snapshot(rule) -> dict:
    """The approvable part of a rule as plain JSON (an empty value and an empty list are the same)."""
    d: dict = {k: [str(x) for x in (getattr(rule, k, None) or [])] for k in SNAPSHOT_LISTS}
    d["destination_mailbox_id"] = rule.destination_mailbox_id
    d["has_attachment"] = bool(getattr(rule, "has_attachment", False))
    d["priority"] = int(rule.priority if rule.priority is not None else 100)
    t = _aware(getattr(rule, "each_mail_new_from", None))
    d["each_mail_new_from"] = t.isoformat() if t else None
    return d


def rule_state(rule) -> str:
    """off (switched off), new (never approved), changed (approved, then edited - it keeps forwarding on its
    approved copy until the edit is approved) or approved."""
    if not rule.active:
        return "off"
    if not rule.approved_version:
        return "new"
    return "approved" if rule.approved_version == rule_snapshot(rule) else "changed"


def _approved_view(rule, destination_email: str) -> RuleView:
    """The rule as it was approved - what forwarding uses."""
    from types import SimpleNamespace

    snap = rule.approved_version or {}
    t = snap.get("each_mail_new_from")
    ns = SimpleNamespace(id=rule.id, name=rule.name, destination_mailbox_id=snap.get("destination_mailbox_id"),
                         has_attachment=bool(snap.get("has_attachment")),
                         each_mail_new_from=datetime.fromisoformat(t) if t else None,
                         **{k: snap.get(k) or [] for k in SNAPSHOT_LISTS})
    return rule_view(ns, destination_email)


def _active_rules(db: Session, source) -> list:
    from app.models.mail_intake import MailIntakeRule

    return (db.query(MailIntakeRule).filter(MailIntakeRule.source_id == source.id, MailIntakeRule.active.is_(True))
            .order_by(MailIntakeRule.priority, MailIntakeRule.created_at).all())


def _box_emails(db: Session) -> dict[str, str]:
    from app.models.connected_mailbox import ConnectedMailbox

    return {b.id: b.email for b in db.query(ConnectedMailbox).all()}


def _rules_for(db: Session, source) -> list[RuleView]:
    """Every active rule as it stands now (approved or not) - what Test on past days previews."""
    boxes = _box_emails(db)
    return [rule_view(r, boxes.get(r.destination_mailbox_id, "")) for r in _active_rules(db, source)]


def _forwarding_rules(db: Session, source) -> tuple[list[RuleView], list[RuleView], set[str]]:
    """(the approved copies, in their approved order - what forwards; every active rule as it stands now;
    the ids of the rules waiting for approval - new, or edited since their approval)."""
    rows, boxes = _active_rules(db, source), _box_emails(db)
    live = [rule_view(r, boxes.get(r.destination_mailbox_id, "")) for r in rows]
    approved = sorted((r for r in rows if r.approved_version),
                      key=lambda r: (int(r.approved_version.get("priority", 100)), _aware(r.created_at) or _now()))
    views = [_approved_view(r, boxes.get((r.approved_version or {}).get("destination_mailbox_id"), "")) for r in approved]
    return views, live, {r.id for r in rows if rule_state(r) in ("new", "changed")}


def recheck_from(db: Session, source, since: datetime) -> int:
    """Run today's rules again over every mail that arrived since `since`: the skipped / would-forward / waiting /
    error decisions logged since then are cleared and reading restarts from that moment. Mails already forwarded
    keep their log row, so they are never copied twice. Returns how many decisions were cleared."""
    from app.models.mail_intake import MailIntakeLog

    since = _aware(since)
    n = (db.query(MailIntakeLog).filter(MailIntakeLog.source_id == source.id, MailIntakeLog.created_at >= since,
                                        MailIntakeLog.decision.in_(("skipped", "watch", "waiting", "error")))
         .delete(synchronize_session=False))
    source.start_from, source.last_uid = since, None
    db.commit()
    return n


def approval_state(db: Session, source) -> str:
    """The mailbox's rules taken together: approved (every active rule approved as it stands), waiting (some rule
    new or edited and not approved yet - the approved ones keep forwarding), none (no approved rule yet)."""
    rows = _active_rules(db, source)
    if not any(r.approved_version for r in rows):
        return "none"
    return "waiting" if any(rule_state(r) in ("new", "changed") for r in rows) else "approved"


def approve_rule(db: Session, rule, by: str) -> None:
    """Approve the rule as it stands now: forwarding uses this version from the next mail."""
    from app.models.mail_intake import MailIntakeSource

    rule.approved_version, rule.approved_at, rule.approved_by = rule_snapshot(rule), _now(), (by or "")[:255]
    src = db.get(MailIntakeSource, rule.source_id)
    if src is not None:
        src.approved_at, src.approved_by = rule.approved_at, rule.approved_by
    db.commit()


def waiting_rows(db: Session, source_id: str, rule_id: str | None = None):
    from app.models.mail_intake import MailIntakeLog

    q = db.query(MailIntakeLog).filter(MailIntakeLog.source_id == source_id, MailIntakeLog.decision == "waiting")
    if rule_id:
        q = q.filter(MailIntakeLog.rule_id == rule_id)
    return q


def discard_waiting(db: Session, source_id: str, rule_id: str, why: str) -> int:
    """The mails a rule was waiting to forward are not forwarded after all (approved without them, or the rule
    was switched off / removed): they become skipped, with the reason."""
    n = 0
    for row in waiting_rows(db, source_id, rule_id).all():
        row.decision, row.reason = "skipped", (row.reason + f" | not forwarded: {why}")[:2000]
        n += 1
    db.commit()
    return n


MAX_FORWARD_WAITING = 300


def forward_waiting(db: Session, source, rule, by: str, *, connect=None, connect_dest=None) -> dict:
    """Forward, now, the mails this rule matched while it waited for approval (oldest first). Each is copied
    once: a mail already in the Cargora mailbox is not copied again. A copy that fails stops here; the rest
    stay waiting and can be forwarded with the next approval."""
    from app.models.connected_mailbox import ConnectedMailbox

    rows = waiting_rows(db, source.id, rule.id).order_by("created_at").limit(MAX_FORWARD_WAITING).all()
    out = {"forwarded": 0, "errors": 0, "error": None, "left": 0}
    if not rows:
        return out
    box = db.get(ConnectedMailbox, rule.destination_mailbox_id)
    if box is None:
        return {**out, "errors": 1, "error": "the destination Cargora mailbox is no longer connected"}
    out.update(_copy_rows(db, source, rows, box, "forwarded when the rule was approved", by,
                          connect=connect, connect_dest=connect_dest))
    out["left"] = waiting_rows(db, source.id, rule.id).count()
    return out


# What Forward now (the Gap check) may send late: a mail no approved rule forwarded.
LATE_DECISIONS = ("skipped", "watch", "waiting", "repeat", "error")


def forward_late(db: Session, source, row, box, by: str, *, connect=None, connect_dest=None) -> dict:
    """Forward now one mail a person picked on the Gap check (skipped, Watch only, waiting, held as the same
    shipment or failed) into the Cargora mailbox `box`. Copied once, like every forward: a mail already in that
    mailbox is not copied again. Returns {"forwarded": 0|1, "errors": 0|1, "error": str|None}."""
    if row.decision not in LATE_DECISIONS:
        return {"forwarded": 0, "errors": 1, "error": f"this mail is {row.decision}, not one to forward late"}
    return _copy_rows(db, source, [row], box, "forwarded late from the Gap check", by,
                      connect=connect, connect_dest=connect_dest)


def _copy_rows(db: Session, source, rows: list, box, note: str, by: str, *, connect=None, connect_dest=None) -> dict:
    """Copy these logged mails (by IMAP uid, checked against their Message-ID) from the customer's mailbox into
    the Cargora mailbox `box`, and mark each forwarded. A mail too large for it is marked Error and passed over;
    any other failure stops here."""
    out = {"forwarded": 0, "errors": 0, "error": None}
    conn = (connect or (lambda s: _login(s.host, s.email, s.app_password_encrypted)))(source)
    dest = None
    try:
        typ, _ = conn.select(source.folder or "INBOX", readonly=True)
        if typ != "OK":
            raise RuntimeError(f"could not open folder {source.folder!r}")
        dest = (connect_dest or (lambda b: _login(b.host, b.email, b.app_password_encrypted)))(box)
        for row in rows:
            try:
                raw = _fetch_full(conn, row.uid) if row.uid else None
                if raw is None or (row.message_id and not row.message_id.startswith("<no-message-id")
                                   and _parse_headers(raw)["message_id"] != row.message_id):
                    raise RuntimeError("the mail is no longer in the mailbox")
                said = note
                if _already_in(dest, row.message_id):
                    said += " (it was already in the Cargora mailbox)"
                else:
                    _append(dest, raw)
                row.decision, row.destination_email = "forwarded", box.email
                row.reason = (row.reason + f" | {said} by {by}")[:2000]
                source.last_forward_at = _now()
                out["forwarded"] += 1
                db.commit()
            except Exception as exc:  # noqa: BLE001 - stop; the rest stay as they were
                db.rollback()
                out["errors"] += 1
                out["error"] = f"'{row.subject[:80]}': {exc}"[:300]
                if not TOO_BIG.search(str(exc)):
                    break
                row.decision, row.destination_email = "error", box.email
                row.reason = (row.reason + f" | not copied: too large for the Cargora mailbox ({exc})")[:2000]
                db.commit()
                dest = _reopen(dest, box, connect_dest)
    finally:
        for c in (conn, dest):
            try:
                if c is not None:
                    c.logout()
            except Exception:  # noqa: BLE001
                pass
    return out


def _reopen(dest, box, connect_dest=None):
    """A fresh connection after the server broke off a copy half way."""
    try:
        dest.logout()
    except Exception:  # noqa: BLE001
        pass
    return (connect_dest or (lambda b: _login(b.host, b.email, b.app_password_encrypted)))(box)


def _own_addresses(db: Session) -> set[str]:
    from app.models.connected_mailbox import ConnectedMailbox

    return {b.email.lower() for b in db.query(ConnectedMailbox).all()}


def check_source(db: Session, source, *, connect=None, connect_dest=None) -> dict:
    """One check of one source. Returns counts; the source row is updated (last_uid, last_check_at,
    last_error) and every mail looked at gets one MailIntakeLog row. `connect` / `connect_dest` are
    for tests (a fake IMAP)."""
    from app.models.connected_mailbox import ConnectedMailbox
    from app.models.mail_intake import MailIntakeLog

    from app.core import shipment_check as sc

    counts = {"looked": 0, "forwarded": 0, "watch": 0, "waiting": 0, "skipped": 0, "repeat": 0, "errors": 0,
              "possible_misses": 0, "ai_asked": 0, "ai_yes": 0}
    if source.mode == "paused":
        return counts
    # Forwarding uses each rule's approved copy; a new or edited rule only says what it would do
    # ("waiting for approval") - one rule's change never stops the others (20 Dec 2026).
    approved, live, pending = _forwarding_rules(db, source)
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
        # The mails this source has already acted on, by Message-ID, with their subject: what a
        # reply to one of them would be a second job for. On a Watch mailbox the same question
        # is asked of what it WOULD have sent, so the log previews honestly instead of showing
        # repeats it would never make.
        # (On: what it sent, and what a rule waiting for approval would send - approving it can send those.)
        _earlier = ("forwarded", "waiting") if source.mode == "on" else ("watch",)
        already_sent = {m: _thread_subject(sub) for (m, sub) in db.query(
            MailIntakeLog.message_id, MailIntakeLog.subject).filter(
            MailIntakeLog.source_id == source.id,
            MailIntakeLog.decision.in_(_earlier),
            MailIntakeLog.created_at >= _now() - timedelta(days=ONE_JOB_PER_THREAD_DAYS)).all() if m}
        todo = [u for u in all_uids if u > (source.last_uid or 0)][:MAX_PER_CHECK]
        # Shipment check (off by default): what Cargora already has for this customer, read once per check.
        ship_mode = source.shipment_check if source.shipment_check in sc.MODES else "off"
        # AI check (off by default): asks about mails no rule took - see app/core/mail_ai.py
        from app.core import mail_ai

        ai_mode = source.ai_check if source.ai_check in mail_ai.MODES else "off"
        ai_day_left = mail_ai.DAILY_LIMIT - mail_ai.asked_today(db, source.id) if ai_mode != "off" and todo else 0
        ai_left = min(mail_ai.MAX_PER_CHECK, ai_day_left)
        ai_in_use = ai_left > 0
        ai_box = mail_ai.destination(db, source) if ai_left > 0 and ai_mode == "on" and source.mode == "on" else None
        customer = ""
        if ai_left > 0:
            from app.models.tenant import Tenant

            customer = getattr(db.get(Tenant, source.tenant_id), "name", "") or ""
        all_known = sc.Known(db, source.tenant_id) if (ship_mode != "off" or ai_in_use) and todo else None
        if not todo:
            source.last_check_at, source.last_error = _now(), None
            db.commit()
            return counts
        heads = _fetch_headers(conn, todo)
        # Each check works on mail that arrived from the moment it was switched on for; before it, as if off.
        ship_from, ai_from = _aware(source.shipment_check_from), _aware(source.ai_check_from)
        arrived = _arrival_times(conn, todo) if (ship_mode != "off" and ship_from) or (ai_in_use and ai_from) else {}
        for uid in todo:
            if ai_in_use and ai_left <= 0 < ai_day_left - mail_ai.MAX_PER_CHECK:
                break       # this check's share of AI questions is used: the next check goes on from here
            at = arrived.get(uid) or _now()
            ship_on = ship_mode != "off" and (ship_from is None or at >= ship_from)
            ai_on = ai_in_use and (ai_from is None or at >= ai_from)
            check_mode = ship_mode if ship_on else "off"
            known = all_known if ship_on or ai_on else None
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
            _reading[source.id] = (uid, mid, h)
            why_ignored = ignored(getattr(source, "ignore_list", None), h["sender"], h["subject"])
            if h.get("x_cargora") in ("ooc-copy", "leo-copy", "dsr"):      # a copy / DSR Cargora sent itself: never a pre-alert
                why_ignored = f"Cargora's own {h['x_cargora'][:3].upper()} copy mail"
            if why_ignored:
                # on the ignore list: not downloaded, not shown to the AI, never sent on
                db.add(MailIntakeLog(tenant_id=source.tenant_id, source_id=source.id, message_id=mid, uid=uid,
                                     sender=h["sender"][:320], subject=h["subject"][:500], created_at=_now(),
                                     decision="skipped", reason=f"ignore list: {why_ignored}"[:2000]))
                counts["skipped"] += 1
                counts["ignored"] = counts.get("ignored", 0) + 1
                source.last_uid = uid
                db.commit()
                continue
            cache: dict = {}

            def full(_uid=uid, _c=cache):
                if "parts" not in _c:
                    try:
                        _c["raw"] = _fetch_full(conn, _uid)
                        _c["parts"] = mail_parts(_c["raw"])
                    except Exception:  # noqa: BLE001 - the rule then simply does not match
                        _c["parts"] = None
                return _c["parts"]

            rule, why = first_match(approved, h["sender"], h["subject"], own, h.get("to"), full)
            now_rule, now_why = first_match(live, h["sender"], h["subject"], own, h.get("to"), full) \
                if pending else (rule, why)
            waiting_only = False
            if rule is None and now_rule is not None:
                # only a rule (or an edit) that is not approved yet takes it
                rule, why, waiting_only = now_rule, now_why + " | rule waiting for approval", True
            elif rule is None:
                why = now_why
            elif now_rule is None and rule.id in pending:
                why += " | the edit waiting for approval would not take this mail"
            elif now_rule is not None and now_rule.id != rule.id and now_rule.id in pending:
                why += f' | "{now_rule.name}" (waiting for approval) would take it first'
            log = MailIntakeLog(tenant_id=source.tenant_id, source_id=source.id, message_id=mid, uid=uid,
                                sender=h["sender"][:320], subject=h["subject"][:500], created_at=_now(),
                                rule_id=rule.id if rule else None, rule_name=rule.name if rule else "",
                                destination_email=rule.destination_email if rule else "", reason=why[:2000])
            # Held only when it answers a mail already sent AND keeps that mail's subject. Agents
            # also send NEW pre-alerts inside an old thread (K+N: every Nokia ocean BL; DHL: each
            # day's Nokia pre-alert) - their subject changes, and they are new shipments
            # (15 Dec 2026: 47 of 77 held mails in two days were such new shipments).
            subject_now = _thread_subject(h["subject"])
            answered = [r for r in dict.fromkeys(h.get("refs") or []) if already_sent.get(r) == subject_now]
            answers = answered[0] if answered else None
            if answers and rule is not None and new_in_thread(rule, h.get("date")):
                # This rule's agent sends every new pre-alert inside one thread with the same subject
                # (DHL's daily Nokia mail): a new shipment, not a repeat.
                answers = None
                log.reason = (log.reason + " | same thread, but this rule takes every mail in it as a new pre-alert")[:2000]
            if answers and rule is not None:
                why_not = documents_but_no_job(db, source.tenant_id, answered, h["subject"], full)
                if why_not:
                    answers = None
                    log.reason = (log.reason + " | same thread, but " + why_not)[:2000]
            nums = sc.numbers(h["subject"]) if known is not None else set()
            held = known.find(nums) if nums and rule is not None and not answers else None
            if held and check_mode == "watch":
                log.flag = sc.FLAG_WOULD_HOLD
                log.reason = (log.reason + f" | shipment check (Watch) would hold it: {held}")[:2000]
            ai_forward = None
            skip_word = refused_by_skip_word(approved, h["sender"], h["subject"]) \
                if rule is None and ai_on and ai_left > 0 else None
            if skip_word:
                log.reason = (log.reason + f" | AI check not asked: a skip word of {skip_word}")[:2000]
            if rule is None:
                # A new pre-alert sent as a reply ("RE: ... BL <a number with no job>") - a fixed rule, before the AI.
                new_rule, new_why = (None, "") if answers else reply_naming_new_shipment(
                    db, approved, h["sender"], h["subject"], own, h.get("to"), full, known, source.email,
                    source.tenant_id, needs_invoice=bool(source.reply_needs_invoice))
                if new_rule is None:
                    new_rule, new_why = reply_with_invoice(
                        db, approved, h["sender"], h["subject"], own, h.get("to"), full, known, source.email,
                        source.tenant_id, source.shipment_type or "")
                if new_rule is not None:
                    rule = new_rule
                    log.rule_id, log.rule_name = new_rule.id, new_rule.name
                    log.destination_email = new_rule.destination_email
                    log.reason = new_why[:2000]
                    answers = None          # not "Same shipment": the thread's earlier mail made no job
            if rule is None and ai_on and ai_left > 0 and not answers and not skip_word \
                    and sc.outside(h["sender"], source.email, own) and not (nums and known.find(nums)):
                parts = full()
                files = mail_ai.documents(parts)
                if files:
                    ai_left -= 1
                    counts["ai_asked"] += 1
                    answer, note = mail_ai.ask(
                        tenant_id=source.tenant_id, customer=customer, shipment_type=source.shipment_type or "",
                        sender=h["sender"], sender_name=h.get("sender_name", ""), subject=h["subject"],
                        to=h.get("to") or [], files=[n for n, _ in (parts or {}).get("files", [])],
                        body=(parts or {}).get("body", ""))
                    log.ai_answer, log.ai_note = answer, note
                    if answer:
                        log.reason = (log.reason + f" | AI check: {answer} - {note}")[:2000]
                    if answer == "yes":
                        counts["ai_yes"] += 1
                        if ai_box is not None:
                            ai_forward = ai_box
                            log.rule_name, log.destination_email = mail_ai.AI_RULE_NAME, ai_box.email
                        elif ai_mode == "watch":
                            log.reason = (log.reason + " | AI check (Watch): would forward it")[:2000]
                        else:
                            log.reason = (log.reason + " | not forwarded: the mailbox is in Watch, or its rules "
                                          "forward to more than one Cargora mailbox - use Forward now")[:2000]
            if rule is None and ai_forward is None:
                log.decision = "skipped"
                counts["skipped"] += 1
                if check_mode != "off" and nums and sc.outside(h["sender"], source.email, own) \
                        and known.possible_miss(nums, h["subject"]):
                    # no rule took it, yet it names a shipment Cargora has never seen
                    log.flag = sc.FLAG_NEW
                    log.reason = (log.reason + " | possible missed pre-alert: names " + ", ".join(sorted(nums)[:3])
                                  + " that Cargora has not seen")[:2000]
                    counts["possible_misses"] += 1
            elif held and check_mode == "on":
                # the same shipment again (a reminder, an update, a second copy in another thread or mailbox)
                log.decision, log.flag = "repeat", sc.FLAG_HELD
                log.reason = (log.reason + f" | shipment check: {held} - held as the same shipment")[:2000]
                counts["repeat"] += 1
            elif answers:
                # A reply to a pre-alert this mailbox already sent on. The thread runs for days
                # and every reply matches the same rule, so without this one shipment becomes
                # four or five jobs (aircargo@, 60 days: 379 mails for 163 shipments).
                log.decision = "repeat"
                log.reason = (log.reason + " | a reply to a mail already sent for this shipment")[:2000]
                counts["repeat"] += 1
            elif waiting_only and source.mode == "on":
                log.decision = "waiting"
                counts["waiting"] += 1
            elif source.mode != "on" or waiting_only:
                log.decision = "watch"
                counts["watch"] += 1
            else:
                box = None
                try:
                    raw = cache.get("raw") or _fetch_full(conn, uid)
                    box = ai_forward if rule is None else db.get(ConnectedMailbox, rule.destination_mailbox_id)
                    if box is None:
                        raise RuntimeError("the destination Cargora mailbox is no longer connected")
                    if box.id not in dest_conns:
                        dest_conns[box.id] = (connect_dest or (lambda b: _login(b.host, b.email, b.app_password_encrypted)))(box)
                    if _already_in(dest_conns[box.id], h["message_id"]):
                        log.reason = (log.reason + " | already in the Cargora mailbox (an earlier copy arrived)")[:2000]
                    else:
                        _append(dest_conns[box.id], raw)
                    log.decision = "forwarded"
                    counts["forwarded"] += 1
                    source.last_forward_at = _now()
                    if all_known is not None:
                        all_known.add(h["subject"], source.email)
                except Exception as exc:  # noqa: BLE001 - passed over, or stop here and try it again next check
                    counts["errors"] += 1
                    _reading.pop(source.id, None)
                    # no destination mailbox = every mail would fail: never passed over
                    gone = "" if box is None else give_up(exc, source.id, uid, lambda _b=box: _answers(
                        lambda: (connect or (lambda s: _login(s.host, s.email, s.app_password_encrypted)))(source),
                        lambda: (connect_dest or (lambda b: _login(b.host, b.email, b.app_password_encrypted)))(_b)))
                    if gone:
                        log.decision = "error"
                        log.reason = (log.reason + f" | not copied: {gone} ({exc})")[:2000]
                        db.add(log)
                        source.last_uid = uid
                        db.commit()
                        logger.warning("mail intake %s: passed over '%s': %s", source.email, h["subject"][:80], exc)
                        broken = dest_conns.pop(box.id, None) if box is not None else None
                        if broken is not None:      # the server may have broken off half way: a fresh one for the next
                            try:
                                broken.logout()
                            except Exception:  # noqa: BLE001
                                pass
                        try:                        # the same for the customer's mailbox, after a failed read
                            conn.logout()
                        except Exception:  # noqa: BLE001
                            pass
                        conn = (connect or (lambda s: _login(s.host, s.email, s.app_password_encrypted)))(source)
                        conn.select(source.folder or "INBOX", readonly=True)
                        continue
                    source.last_error = f"copy failed for '{h['subject'][:80]}': {exc}"[:2000]
                    source.last_check_at = _now()
                    db.commit()
                    logger.warning("mail intake %s: %s", source.email, source.last_error)
                    return counts
            if log.decision in _earlier:
                already_sent[mid] = subject_now
            db.add(log)
            source.last_uid = uid
            db.commit()
        _reading.pop(source.id, None)
        source.last_check_at, source.last_error = _now(), None
        db.commit()
        if counts["ai_yes"]:
            try:        # 3+ such mails from one sender with the same words: suggest a rule for a person to approve
                counts["suggested"] = mail_ai.refresh_suggestions(db, source)
            except Exception:  # noqa: BLE001 - a suggestion is never worth failing the check
                logger.exception("rule suggestions for %s failed", source.email)
                db.rollback()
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
            sid = src.id
            _reading.pop(sid, None)
            try:
                out.append({"source": src.email, **check_source(db, src)})
            except Exception as exc:  # noqa: BLE001
                db.rollback()
                src = db.get(MailIntakeSource, sid)
                if pass_over_unreadable(db, src, exc):
                    logger.warning("mail intake %s: passed over mail UID %s: %s", src.email, src.last_uid, exc)
                    src.last_check_at, src.last_error = None, None      # the mails after it: in the next round
                    db.commit()
                    out.append({"source": src.email, "error": f"passed over one mail: {exc}"[:300]})
                    continue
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
                    "manual_missed": [], "forward_not_manual": 0, "matches": []}
    try:
        conn.select(source.folder or "INBOX", readonly=True)
        typ, data = conn.uid("SEARCH", None, "SINCE", since)
        uids = [int(x) for x in (data[0].split() if data and data[0] else [])]
        heads = _fetch_headers(conn, uids)
        result["inbox"] = len(heads)
        hit_keys = set()
        for uid, h in sorted(heads.items(), reverse=True):
            cache: dict = {}

            def full(_uid=uid, _c=cache):
                if "parts" not in _c:
                    try:
                        _c["parts"] = mail_parts(_fetch_full(conn, _uid))
                    except Exception:  # noqa: BLE001
                        _c["parts"] = None
                return _c["parts"]

            if ignored(getattr(source, "ignore_list", None), h["sender"], h["subject"]):
                result["ignored"] = result.get("ignored", 0) + 1
                continue
            rule, why = first_match(rules, h["sender"], h["subject"], own, h.get("to"), full)
            if rule:
                result["would_forward"] += 1
                result["by_rule"][rule.name] = result["by_rule"].get(rule.name, 0) + 1
                hit_keys.add(_subject_key(h["subject"]))
                if len(result["examples_forward"]) < 15:
                    result["examples_forward"].append({"sender": h["sender"], "subject": h["subject"][:160], "rule": rule.name})
                if len(result["matches"]) < MAX_PREVIEW:
                    result["matches"].append({"date": h.get("date", "")[:40], "sender": h["sender"], "subject": h["subject"][:200],
                                              "rule": rule.name, "destination": rule.destination_email})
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
