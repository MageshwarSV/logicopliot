"""Reply-all: a LEO copy goes into the shipment's own mail conversation (29 Dec 2026).

A branch set to "reply" (OocMailbox.branch_how) does not need the job's quotation: the copy is a reply to everybody on the
mail where the CHECKLIST was sent to the customer. How the mail is found, in this order:

  1. The mails Mail intake has seen (mail_intake_log) whose subject names the ERP job's invoice, HBL, reference
     or job number, grouped into conversations (the subject without RE: / FW:).
  2. Each of those mails is opened read-only in its mailbox: who is on it, does it carry or mention a checklist.
     A conversation with nobody outside the company on it is internal and is never used.
  3. The conversation where one of us sent the checklist to somebody outside. None: where the customer writes
     about the checklist. None: the pre-alert, the first conversation an outside sender began.
  4. In that conversation, the LAST mail with somebody outside on it - so a later internal mail is passed over
     and its text and people never reach the customer.

Checklists sent in several conversations with different companies on them: held ("pick_chain"), a person picks.
The reply never quotes the older mails. Plain rules, no AI; nothing in any mailbox is changed."""
from __future__ import annotations

import email
import email.policy
import html
import logging
import re
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import getaddresses, make_msgid, parseaddr

from sqlalchemy import or_
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

LOOK_BACK = timedelta(days=60)
MAX_MAILS = 40                 # mails opened for one copy, the newest ones
MAX_CHAINS = 8                 # conversations shown to a person
PART = 40000                   # bytes of a mail read: headers, text and the first attachment names
CHECKLIST = re.compile(r"check[\s_\-]*list", re.I)
_QUOTE = re.compile(r"^\s*(?:>|-{2,}\s*Original Message|-{4,}|_{8,}|From:\s|\*From:|On .{5,200}wrote:)", re.I | re.M)
_NO_REPLY = re.compile(r"^(?:no|do|donot)[\-_.]?(?:not)?[\-_.]?reply|^mailer-daemon|^postmaster", re.I)
PUBLIC = {"gmail.com", "googlemail.com", "yahoo.com", "yahoo.co.in", "yahoo.in", "outlook.com", "hotmail.com",
          "live.com", "rediffmail.com", "icloud.com", "zoho.com", "zohomail.in"}
NOT_A_CUSTOMER = ("icegate.gov.in",)


def _aware(t: datetime | None) -> datetime | None:
    return t.replace(tzinfo=timezone.utc) if t is not None and t.tzinfo is None else t


# --- whose address is it ------------------------------------------------------------------------

class People:
    """Ours, Cargora's own mailboxes, or somebody outside."""

    def __init__(self, db: Session, tenant_id: str, mailbox_email: str):
        from app.models.connected_mailbox import ConnectedMailbox
        from app.models.mail_intake import MailIntakeSource
        from app.models.ooc_copies import OocMailbox

        self.drop = {e.lower() for (e,) in db.query(ConnectedMailbox.email) if e} | {mailbox_email.lower()}
        ours = {mailbox_email.lower()}
        for m in (MailIntakeSource, OocMailbox):
            ours |= {e.lower() for (e,) in db.query(m.email).filter(m.tenant_id == tenant_id) if e}
        self.ours = ours
        self.domains = {e.rsplit("@", 1)[-1] for e in ours} - PUBLIC

    def own(self, addr: str) -> bool:
        a = addr.lower()
        return a in self.ours or a in self.drop or a.rsplit("@", 1)[-1] in self.domains

    def outside(self, addr: str) -> bool:
        return self.usable(addr) and not self.own(addr)

    def usable(self, addr: str) -> bool:
        a = (addr or "").lower()
        return ("@" in a and a not in self.drop and not _NO_REPLY.match(a)
                and not a.rsplit("@", 1)[-1].endswith(NOT_A_CUSTOMER))


# --- the mails that can be it -------------------------------------------------------------------

def job_keys(job) -> list[str]:
    """The numbers of a job that a mail's subject can name: invoice, HBL, reference, ERP job no. (without year)."""
    out: list[str] = []
    for text in (job.invoice_no, job.hbl_no, job.importer_ref_no):
        for k in re.split(r"[,;\n]", text or ""):
            k = " ".join(k.split()).upper()
            if len(re.sub(r"\W", "", k)) >= 6 and re.search(r"\d{3}", k) and k not in out:
                out.append(k)
    no = (job.erp_job_no or "").rsplit("/", 1)[0].upper()
    if no.count("/") >= 2:
        out.append(no)
    return out


def _names(k: str, subject: str) -> bool:
    return re.search(r"(?<![A-Z0-9])" + re.escape(k) + r"(?![A-Z0-9])", subject) is not None


def seen_mails(db: Session, tenant_id: str, keys: list[str], received_at: datetime | None) -> list:
    from app.core.mail_intake import _norm
    from app.models.mail_intake import MailIntakeLog as L

    if not keys:
        return []
    since = (_aware(received_at) or datetime.now(timezone.utc)) - LOOK_BACK
    rows = (db.query(L).filter(L.tenant_id == tenant_id, L.created_at >= since, L.uid.isnot(None),
                               or_(*[L.subject.icontains(k, autoescape=True) for k in keys]))
            .order_by(L.created_at.desc(), L.id).all())
    out, mids = [], set()
    for r in rows:
        if r.message_id not in mids and any(_names(k, _norm(r.subject)) for k in keys):
            mids.add(r.message_id)
            out.append(r)
    return out[:MAX_MAILS]


# --- reading them -------------------------------------------------------------------------------

def parse_light(raw: bytes, extra: bytes = b"") -> dict:
    """Who, when, the text its writer typed (not the quoted mails below) and the attachment names. `raw` can be cut."""
    m = email.message_from_bytes(raw, policy=email.policy.default)

    def head(name: str) -> str:
        try:
            return " ".join(str(m.get(name) or "").split())
        except Exception:  # noqa: BLE001 - a header no parser likes
            return ""

    def people(name: str) -> list[str]:
        return list(dict.fromkeys(a.lower() for _, a in getaddresses([head(name)]) if "@" in a))

    text, rich, names = "", "", [extra.decode("utf-8", errors="replace")]
    for part in m.walk():
        if part.is_multipart():
            continue
        try:
            name = part.get_filename() or ""
            if name:
                names.append(name)
            elif part.get_content_type() in ("text/plain", "text/html"):
                t = (part.get_payload(decode=True) or b"").decode(part.get_content_charset() or "utf-8", errors="replace")
                if part.get_content_type() == "text/plain":
                    text = text or t
                else:
                    rich = rich or t
        except Exception:  # noqa: BLE001 - a part cut in the middle or an unknown charset
            continue
    if not text.strip() and rich:
        rich = re.sub(r"(?is)<(style|script|head)\b.*?</\1>", " ", rich)
        text = html.unescape(re.sub(r"<[^>]+>", " ", re.sub(r"(?i)<(br|/p|/div|/tr)\b[^>]*>", "\n", rich)))
    q = _QUOTE.search(text)
    typed = text[:q.start()] if q else text
    sender = (people("Reply-To") or people("From") or [""])[0]
    return {"message_id": head("Message-ID"), "subject": head("Subject")[:500], "date": head("Date"),
            "from": (people("From") or [""])[0], "reply": sender, "to": people("To"), "cc": people("Cc"),
            "refs": re.findall(r"<[^<>\s]+>", head("References"))[-20:],
            "checklist": bool(CHECKLIST.search(typed) or any(CHECKLIST.search(n) for n in names))}


class Reader:
    """Opens the Mail intake mailboxes read-only, each once, and every mail once. Close it when done."""

    def __init__(self, db: Session, connect=None):
        self.db, self.connect, self.boxes, self.mails = db, connect, {}, {}
        self.failed: set[str] = set()

    def _box(self, source_id: str):
        from app.core.mail_intake import _login
        from app.models.mail_intake import MailIntakeSource

        if source_id not in self.boxes:
            s = self.db.get(MailIntakeSource, source_id)
            conn = (self.connect or _login)(s.host, s.email, s.app_password_encrypted)
            self.boxes[source_id] = conn
            conn.select(s.folder or "INBOX", readonly=True)
        return self.boxes[source_id]

    def mail(self, row) -> dict | None:
        """The logged mail, or None: moved or deleted (its number now belongs to another mail), or unreadable."""
        k = (row.source_id, row.uid)
        if k in self.mails:
            return self.mails[k]
        if row.source_id in self.failed:
            return None
        got = None
        try:
            typ, data = self._box(row.source_id).uid("FETCH", str(row.uid), f"(BODYSTRUCTURE BODY.PEEK[]<0.{PART}>)")
            raw = next((p[1] for p in data or [] if isinstance(p, tuple) and p[1]), b"")
            rest = b" ".join(p if isinstance(p, bytes) else p[0] for p in data or [] if p)
            got = parse_light(raw, rest) if typ == "OK" and raw else None
            if got is not None and got["message_id"] and got["message_id"] != (row.message_id or "").strip():
                got = None
        except Exception as exc:  # noqa: BLE001 - one mailbox that cannot be read never stops the others
            logger.warning("copy reply: mailbox %s could not be read: %s", row.source_id, exc)
            self.failed.add(row.source_id)
        else:
            self.mails[k] = got
        return got

    def close(self) -> None:
        for conn in self.boxes.values():
            try:
                conn.logout()
            except Exception:  # noqa: BLE001
                pass
        self.boxes = {}


# --- choosing -----------------------------------------------------------------------------------

def recipients(mail: dict, people: People) -> tuple[list[str], list[str]]:
    """Reply all. Our own last mail (we wrote to the customer): to the people it went to. Cargora's own mailboxes,
    the sending mailbox and no-reply addresses are left out."""
    if people.own(mail["reply"]):
        to, cc = mail["to"], [mail["reply"], *mail["cc"]]
    else:
        to, cc = [mail["reply"]], [*mail["to"], *mail["cc"]]
    to = [a for a in dict.fromkeys(to) if people.usable(a)]
    cc = [a for a in dict.fromkeys(cc) if people.usable(a) and a not in to]
    if not any(people.outside(a) for a in to):
        out = [a for a in cc if people.outside(a)]
        to, cc = [*out, *to], [a for a in cc if a not in out]
    return to, cc


def _everybody(mail: dict) -> list[str]:
    return [mail["from"], mail["reply"], *mail["to"], *mail["cc"]]


def chains_of(rows: list, reader: Reader, people: People) -> list[dict]:
    """The conversations with somebody outside on them, the newest first."""
    from app.core.mail_intake import _thread_subject

    by: dict[str, list] = {}
    for r in sorted(rows, key=lambda r: (_aware(r.created_at), r.uid or 0)):
        by.setdefault(_thread_subject(r.subject), []).append(r)
    out = []
    for name, group in by.items():
        read = [(r, m) for r in group if (m := reader.mail(r)) is not None]
        shared = [(r, m) for r, m in read if any(people.outside(a) for a in _everybody(m))]
        if not shared:
            continue
        last, mail = shared[-1]
        to, cc = recipients(mail, people)
        if not any(people.outside(a) for a in [*to, *cc]):
            continue
        ours = [m for _, m in shared if m["checklist"] and people.own(m["from"])
                and any(people.outside(a) for a in [*m["to"], *m["cc"]])]
        theirs = [m for _, m in shared if m["checklist"] and people.outside(m["from"])]
        said = ours or theirs
        out.append({
            "key": name[:300], "subject": mail["subject"], "mails": len(group),
            "first_at": _aware(group[0].created_at).isoformat(), "last_at": _aware(last.created_at).isoformat(),
            "checklist": "sent" if ours else "mentioned" if theirs else "",
            "began_outside": people.outside(shared[0][1]["from"]),
            "companies": sorted({a.rsplit("@", 1)[-1] for m in (said or [mail]) for a in _everybody(m) if people.outside(a)}),
            "target": {k: mail[k] for k in ("message_id", "subject", "date", "from", "refs")} | {"to": to, "cc": cc},
        })
    return sorted(out, key=lambda c: c["last_at"], reverse=True)


def choose(chains: list[dict]) -> tuple[dict | None, str]:
    """(the conversation, why) - or (None, why a person has to pick)."""
    for kind, why in (("sent", "The conversation where the checklist was sent"),
                      ("mentioned", "The conversation where the customer wrote about the checklist")):
        got = [c for c in chains if c["checklist"] == kind]
        if len(got) == 1:
            return got[0], why
        if got:
            if set.intersection(*[set(c["companies"]) for c in got]):
                return got[0], f"{why} (the latest of {len(got)}, all with the same company)"
            return None, f"The checklist is in {len(got)} conversations with different companies - pick the right one."
    outside = [c for c in chains if c["began_outside"]] or chains
    return min(outside, key=lambda c: c["first_at"]), "No checklist mail found - the pre-alert conversation"


def find(db: Session, mailbox, job, *, received_at, reader: Reader, before: dict | None = None) -> dict:
    """What a copy of this job would reply to: {"status": ready | pick_chain | no_chain, "reason", "chains",
    "chain" (the chosen one's key), "target", "sig", "picked", "picked_by"}. Nothing new since `before`: the same."""
    before = before or {}
    rows = seen_mails(db, mailbox.tenant_id, job_keys(job), received_at)
    sig = f"{len(rows)}:{rows[0].id if rows else ''}"
    if before.get("sig") == sig and before.get("status"):
        return before
    keep = {k: before[k] for k in ("picked", "picked_by") if before.get(k)}
    if not rows:
        return {"status": "no_chain", "reason": "No mail with this job's invoice, HBL or reference number in its subject was "
                                                "seen in the Mail intake mailboxes.", "chains": [], "sig": sig, **keep}
    chains = chains_of(rows, reader, People(db, mailbox.tenant_id, mailbox.email))
    unread = any(r.source_id in reader.failed for r in rows)
    out = {"chains": chains[:MAX_CHAINS], "sig": "" if unread else sig, **keep}
    if unread:
        # never choose from half of the mails: the right one may be in the mailbox that did not open
        return {**out, "status": "no_chain", "reason": "A mailbox could not be read just now - tried again by itself."}
    if not chains:
        return {**out, "status": "no_chain", "reason": "Only internal mails (nobody outside the company on them) or mails that "
                                                       "are no longer in the mailbox."}
    chosen = next((c for c in chains if c["key"] == before.get("picked")), None)
    why = f"Picked by {before.get('picked_by') or 'a person'}"
    if chosen is None:
        chosen, why = choose(chains)
    if chosen is None:
        return {**out, "status": "pick_chain", "reason": why}
    if chosen not in out["chains"]:
        out["chains"] = [*out["chains"][:MAX_CHAINS - 1], chosen]
    return {**out, "status": "ready", "reason": why, "chain": chosen["key"], "target": chosen["target"]}


# --- the mail itself ----------------------------------------------------------------------------

def _rows(row, job) -> list[tuple[str, str]]:
    got = [("Shipping Bill No", row.be_no), ("Shipping Bill Date", row.be_date),
           ("Exporter", (job.party_name if job else "") or row.party_name), ("Invoice No", job.invoice_no if job else ""),
           ("HBL / HAWB No", job.hbl_no if job else ""), ("Port of Loading", job.load_port if job else ""),
           ("Our Job No", row.erp_job_no)]
    return [(k, " ".join(str(v).split())[:200]) for k, v in got if (v or "").strip()]


def build_reply(source_email: str, mail: dict, row, job, *, company: str, to: list[str], cc: list[str],
                test_for: list[str] | None = None, reply_to: str = "", footer: str = "") -> EmailMessage:
    """The reply with the copy's PDF: a short text and the shipment's details in a table. A test mail goes to the
    test email alone and is not put into the customer's conversation."""
    target = row.reply["target"]
    msg = EmailMessage()
    msg["From"] = source_email
    msg["To"] = ", ".join(to)
    if cc:
        msg["Cc"] = ", ".join(cc)
    if reply_to:
        msg["Reply-To"] = reply_to
    subj = target["subject"] or mail["subject"]
    subj = subj if re.match(r"\s*re\s*:", subj, re.I) else f"RE: {subj}"
    msg["Subject"] = f"[TEST] {subj}" if test_for is not None else subj
    from app.core.ooc_copies import COPY_HEADER

    msg[COPY_HEADER] = "leo-copy-test" if test_for is not None else "leo-copy"
    domain = (parseaddr(source_email)[1].rsplit("@", 1) + [""])[1] or "cargora.ai"
    msg["Message-ID"] = make_msgid("leo", domain=domain)
    if test_for is None and target.get("message_id"):
        msg["In-Reply-To"] = target["message_id"]
        msg["References"] = " ".join(dict.fromkeys([*(target.get("refs") or []), target["message_id"]]))
    notes = []
    if test_for is not None:
        notes = [f"TEST - LEO Copy Forwarding. Live, this mail would go to: {', '.join(test_for) or '-'}",
                 f"It would be a reply to the mail of {target.get('date') or '-'} from {target.get('from') or '-'}.",
                 "Nothing was sent to the customer."]
    rows = _rows(row, job)
    intro = "Please find attached the Let Export Order (LEO) copy issued by Customs for the shipment below."
    sign = company or "Export Team"
    msg.set_content("\n".join([*notes, *([""] if notes else []), "Dear Sir / Madam,", "", intro, "",
                               *[f"{k}: {v}" for k, v in rows], "", "Regards,", sign,
                               *(["", "--", footer] if footer else [])]) + "\n")
    e = html.escape
    cell = "border:1px solid #d0d7de;padding:6px 12px;text-align:left;"
    table = "".join(f'<tr><td style="{cell}background:#f3f6fa;font-weight:bold;">{e(k)}</td><td style="{cell}">{e(v)}</td></tr>'
                    for k, v in rows)
    box = ("" if not notes else '<p style="border:1px solid #e0b84c;background:#fff8e1;padding:8px 12px;">'
           + "<br>".join(e(n) for n in notes) + "</p>")
    msg.add_alternative(
        f'<div style="font-family:Arial,Helvetica,sans-serif;font-size:14px;color:#1f2933;">{box}'
        f"<p>Dear Sir / Madam,</p><p>{e(intro)}</p>"
        f'<table style="border-collapse:collapse;font-size:14px;">{table}</table><p>Regards,<br>{e(sign)}</p>'
        + (f'<p style="color:#6b7785;font-size:12px;">{e(footer)}</p>' if footer else "") + "</div>", subtype="html")
    for name, data in mail["pdfs"]:
        msg.add_attachment(data, maintype="application", subtype="pdf", filename=name)
    return msg
