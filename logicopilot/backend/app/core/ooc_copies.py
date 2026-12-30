"""OOC Copy Automation: ICEGATE's final OOC copy of a Bill of Entry -> the customer, without anyone
forwarding it by hand.

For each ICEGATE mailbox connected under OOC Copy Automation (OocMailbox, e.g. 4S's imp1@):
1. read new mails (read-only: they stay unread) whose subject is a final OOC copy of a BOE
   ("Electronic Final OOC copy of BoE for Bill of Entry No5587711Dt09122026"); other ICEGATE mails are left;
2. BE number and BE date come from the SUBJECT only - the PDF is not read, no AI. The attachment's file
   name gives the port code, used only to choose between two jobs with the same BE number and date;
3. find the ERP job in the ERP job register by BE number (BE date decides when there are several; the
   port next). Still more than one: held as "two_jobs" - never guessed;
4. take the job's ERP quotation name + branch from the register - filled only by the quotation read robot
   (app/core/ooc_quotation_read.py). Either empty: "no_quotation" (the robot reads it at once);
5. the customer emails Super Admin set for exactly that name + branch (OocQuotationEmail); none: "no_email";
6. watch: record who it WOULD go to.  test: forward it ONLY to the mailbox's test email.  on: forward the
   mail with its PDF - from the mailbox itself (send_from "own") or from Cargora's sending account as
   "<customer> via Cargora AI" with Reply-To the customer (send_from "cargora"). Each copy sent is charged
   once (OocCharge, the customer's OOC copy rate).
Waiting copies (no_job / no_quotation / no_email, last 30 days) are matched again after every register read
and quotation read, and every 30 minutes (rematch). One is SENT by itself only when it arrived while the
mailbox was "on" and the mailbox is still "on" - and a "no_email" copy only when at most 3 days old; the
rest wait for a person's Send. Plain text and positions - no AI.

LEO copies (export, 29 Dec 2026) go the same way from their own mailboxes (copy_kind "leo"): ICEGATE's final LEO
copy of a Shipping Bill -> the export job with that Shipping Bill number -> its quotation name + branch -> the
customer emails set for LEO, which are a list of their own. A branch set to "reply" (OocMailbox.branch_how)
does not need the quotation: the copy is a reply-all in the job's own mail conversation (app/core/copy_reply.py).
A LEO copy sent is charged like an OOC copy, at the customer's same rate.
"""
from __future__ import annotations

import email
import email.policy
import imaplib
import logging
import re
import smtplib
import threading
import time
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import getaddresses, parsedate_to_datetime

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import icegate_copies as ic

logger = logging.getLogger(__name__)

MAX_PER_CHECK = 60
HEADER_BATCH = 200
EMAIL_RE = re.compile(r"^[^@\s,;]+@[^@\s,;]+\.[^@\s,;]+$")
_FILE_RE = re.compile(r"(\d{6,8})(\d{2})(\d{2})(\d{4})(IN[A-Z0-9]{4})(?:BE|SB)", re.I)
# The subject's copy type, and how the number is called, per copy_kind
MAIL_KIND = {"ooc": "ooc_boe", "leo": "leo_sb"}
NUMBER = {"ooc": "BE", "leo": "Shipping Bill"}
_check_lock = threading.Lock()
_scheduler_started = False


def key(text: str) -> str:
    return " ".join((text or "").upper().split())


def split_emails(text: str) -> list[str]:
    out: list[str] = []
    for part in re.split(r"[,;\s]+", text or ""):
        p = part.strip().lower()
        if p and EMAIL_RE.match(p) and p not in out:
            out.append(p)
    return out


def _alnum(s: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", (s or "").upper())


# --- reading the mail and its PDF ------------------------------------------------------------

def from_filename(name: str) -> dict:
    """ICEGATE's file name: <BE no><ddmmyyyy><port code>BE... e.g. 545115302122026INCJS6BE1151220261057.pdf"""
    m = _FILE_RE.search(name or "")
    if not m:
        return {}
    return {"be_no": m.group(1), "be_date": f"{m.group(2)}-{m.group(3)}-{m.group(4)}", "port_code": m.group(5).upper()}


def mode_from_port(port: str) -> str:
    """Indian customs location codes: the 6th character 4 = air cargo complex, otherwise sea port / ICD."""
    if len(port or "") == 6:
        return "Air" if port[5] == "4" else "Sea"
    return ""


def parse_mail(raw: bytes) -> dict:
    m = email.message_from_bytes(raw, policy=email.policy.default)
    subject = " ".join(str(m.get("Subject") or "").split())
    try:
        received = parsedate_to_datetime(str(m.get("Date"))) if m.get("Date") else None
    except (TypeError, ValueError):
        received = None
    pdfs: list[tuple[str, bytes]] = []
    text = ""
    for part in m.walk():
        if part.is_multipart():
            continue
        name = part.get_filename() or ""
        payload = part.get_payload(decode=True) or b""
        if name.lower().endswith(".pdf") or part.get_content_type() == "application/pdf":
            pdfs.append((name or "ooc-copy.pdf", payload))
        elif part.get_content_type() == "text/plain" and not text:
            text = payload.decode(part.get_content_charset() or "utf-8", errors="replace")
    return {"message": m, "message_id": str(m.get("Message-ID") or "").strip(), "subject": subject,
            "from": str(m.get("From") or ""), "date": str(m.get("Date") or ""), "received_at": received,
            "pdfs": pdfs, "text": text}


# --- matching ----------------------------------------------------------------------------------

_SNO = re.compile(r"\s*\(\d+\)\s*$")
_PORT = re.compile(r"\((IN[A-Z0-9]{3,4})\)")
AUTO_SEND_NO_EMAIL_DAYS = 3          # a "no_email" copy is sent by itself (once its pair is added) only this fresh
REMATCH_DAYS = 30
REMATCH_EVERY_MIN = 30


def branch_key(text: str) -> str:
    """A quotation branch for comparing: "ORAGADAM (8)" and "oragadam" are the same branch."""
    return key(_SNO.sub("", text or ""))


def _port_fits(job, port_code: str, kind: str = "ooc") -> bool:
    """The job's destination port code (export: load port) ("(INMAA4) Chennai Air Cargo") is the file name's port
    (INMAA4) - a 5-letter code ("(INTUT) Tuticorin") fits every location of that port."""
    m = _PORT.search((job.load_port if kind == "leo" else job.dest_port) or "")
    if not (m and port_code):
        return False
    code = m.group(1).upper()
    return code == port_code.upper() or (len(code) == 5 and port_code.upper().startswith(code))


def find_jobs(db: Session, tenant_id: str, be_no: str, be_date: str = "", port_code: str = "", kind: str = "ooc") -> list:
    """The ERP job register rows that can be this BE: the BE number (digits compared), then the BE date,
    then the port. More than one left = the caller holds the copy. A LEO copy only fits an export job: import
    and export numbers can be the same."""
    from app.models.erp_job_register import ErpJobRegister

    if not be_no:
        return []
    rows = [r for r in db.query(ErpJobRegister).filter(
        ErpJobRegister.tenant_id == tenant_id, ErpJobRegister.be_sb_no.like(f"%{be_no}%")).all()
        if re.sub(r"\D", "", r.be_sb_no or "") == be_no and (kind != "leo" or r.job_type == "Export")]
    if len(rows) > 1 and be_date:
        same = [r for r in rows if r.be_sb_date and r.be_sb_date.strftime("%d-%m-%Y") == be_date]
        rows = same or [r for r in rows if not r.be_sb_date] or rows
    if len(rows) > 1 and port_code:
        rows = [r for r in rows if _port_fits(r, port_code, kind)] or rows
    return rows


def quotation_master(db: Session, tenant_id: str) -> list[dict]:
    """Every active ERP quotation name + branch in the tenant's Quotation Master (all its templates)."""
    from app.models.custom_field import CustomField
    from app.models.custom_field_reference import CustomFieldReferenceValue as Ref
    from app.models.template_group import TemplateGroup

    rows = (db.query(Ref.match_value_1, Ref.match_value_2)
            .join(CustomField, CustomField.id == Ref.custom_field_id)
            .join(TemplateGroup, TemplateGroup.id == CustomField.group_id)
            .filter(TemplateGroup.tenant_id == tenant_id, Ref.is_active.is_(True))
            .filter(CustomField.label_name.ilike("quotation_address")).all())
    from app.core.party_master import tenant_scope_on
    if tenant_scope_on(db, tenant_id):
        # One quotation list for the whole tenant (app/core/party_master.py).
        rows += (db.query(Ref.match_value_1, Ref.match_value_2)
                 .filter(Ref.owner_tenant_id == tenant_id, Ref.party_kind == "q_address", Ref.is_active.is_(True)).all())
    seen: dict[tuple[str, str], dict] = {}
    for name, branch in rows:
        n, b = " ".join(str(name or "").split()), " ".join(str(branch or "").split())
        if n and (key(n), key(b)) not in seen:
            seen[(key(n), key(b))] = {"quotation": n, "branch": b}
    return sorted(seen.values(), key=lambda x: (key(x["quotation"]), key(x["branch"])))


def emails_for(db: Session, tenant_id: str, quotation: str, branch: str, kind: str = "ooc") -> tuple[list[str], str]:
    """The emails set for exactly this quotation name + branch (the branch's number, "(8)", is ignored)."""
    from app.models.ooc_copies import OocQuotationEmail

    if not (quotation and branch):
        return [], ""
    for row in db.query(OocQuotationEmail).filter(OocQuotationEmail.tenant_id == tenant_id, OocQuotationEmail.copy_kind == kind,
                                                  OocQuotationEmail.quotation_key == key(quotation)).all():
        if branch_key(row.branch) == branch_key(branch):
            if not row.active:
                return [], f'"{quotation}" / {branch} is not active in Customer emails.'
            return split_emails(row.emails), ""
    return [], f'No customer email set for "{quotation}" / {branch}.'


def register_pairs(db: Session, tenant_id: str) -> list[dict]:
    """Every quotation name + branch the quotation read robot found on the customer's ERP jobs."""
    from app.models.erp_job_register import ErpJobRegister as R

    seen: dict[tuple[str, str], dict] = {}
    for name, branch in (db.query(R.quotation, R.quotation_branch).filter(R.tenant_id == tenant_id, R.quotation != "",
                                                                         R.quotation_branch != "").distinct()):
        n, b = " ".join(name.split()), " ".join(branch.split())
        seen.setdefault((key(n), branch_key(b)), {"quotation": n, "branch": b})
    return list(seen.values())


def decide_be(db: Session, tenant_id: str, be_no: str, be_date: str = "", port_code: str = "", kind: str = "ooc") -> dict:
    """Job, quotation and emails for one BE (LEO: Shipping Bill), with the status it would get (before sending)."""
    out = {"erp_job_no": "", "party_name": "", "quotation": "", "quotation_branch": "", "quotation_from": "",
           "emails": [], "status": "", "reason": "",
           "mode": mode_from_port(port_code)[:10]}
    no = NUMBER[kind]
    if not be_no:
        out.update(status="no_job", reason=f"No {no} number in the mail's subject.")
        return out
    jobs = find_jobs(db, tenant_id, be_no, be_date, port_code, kind)
    if not jobs:
        out.update(status="no_job", reason=f"No ERP job with {no} {be_no} in the ERP job register yet.")
        return out
    if len(jobs) > 1:
        out.update(status="two_jobs", reason=f"{no} {be_no} fits {len(jobs)} ERP jobs ("
                   + ", ".join(j.erp_job_no for j in jobs[:4]) + ") - held, nothing sent.")
        return out
    job = jobs[0]
    out["erp_job_no"], out["party_name"] = job.erp_job_no, job.party_name or ""
    out["mode"] = (job.trans_mode or out["mode"])[:10]
    out["quotation"] = " ".join((job.quotation or "").split())
    out["quotation_branch"] = " ".join((job.quotation_branch or "").split())
    out["quotation_from"] = "register" if out["quotation"] else ""
    if not (out["quotation"] and out["quotation_branch"]):
        out.update(status="no_quotation", reason=f"ERP job {job.erp_job_no}: waiting for its quotation name and branch "
                                                 "(the quotation read robot reads them from Live IMPEX).")
        return out
    out["emails"], why = emails_for(db, tenant_id, out["quotation"], out["quotation_branch"], kind)
    if not out["emails"]:
        out.update(status="no_email", reason=why)
        return out
    out["status"] = "ready"
    return out


def decide(db: Session, tenant_id: str, mail: dict, kind: str = "ooc") -> dict:
    """Everything read and matched for one OOC / LEO mail, with the status it would get (before sending)."""
    be_no, be_date = ic.number_and_date(mail["subject"])
    name = mail["pdfs"][0][0] if mail["pdfs"] else ""
    port = from_filename(name).get("port_code", "")
    base = {"be_no": be_no, "be_date": be_date, "port_code": port, "mawb": "", "hawb": "", "pdf_name": name[:255]}
    if not mail["pdfs"]:
        d = decide_be(db, tenant_id, "", "", "", kind)
        d.update(base, status="no_pdf", reason="The mail has no PDF attached.")
        return d
    return {**decide_be(db, tenant_id, be_no, be_date, port, kind), **base}


# --- sending -----------------------------------------------------------------------------------

def smtp_host_for(imap_host: str) -> str:
    h = (imap_host or "").strip().lower()
    return "smtp." + h[len("imap."):] if h.startswith("imap.") else h


def cargora_sender_ready() -> bool:
    """Cargora's own sending account (SMTP_* in .env) is set up - "Send from: Cargora AI" can be chosen."""
    from app.core.config import get_settings

    st = get_settings()
    return bool(st.smtp_host and st.smtp_user and st.smtp_password and st.smtp_from)


def _tenant_name(mailbox) -> str:
    """The customer's name, from the mailbox's own database session."""
    from sqlalchemy.orm import object_session

    from app.models.tenant import Tenant

    db = object_session(mailbox)
    t = db.get(Tenant, mailbox.tenant_id) if db is not None else None
    return (t.name if t else "") or ""


# The customers of our customer read these mails: Cargora is not named in them (Senthil, 29 Dec 2026).
FOOTER_DEFAULT = "Delivered by {company} – your Out of Charge copy, sent the moment ICEGATE issues it."
FOOTER_LEO = "Delivered by {company} – your Let Export Order copy, sent the moment ICEGATE issues it."

COPY_HEADER = "X-Copy-Forward"      # marks our own copy mails, so Mail Intake never takes one for a pre-alert


def footer_default(kind: str) -> str:
    return FOOTER_LEO if kind == "leo" else FOOTER_DEFAULT


def footer_for(mailbox) -> str:
    """The mailbox's mail footer with the customer's name in it; "" when switched off."""
    if not getattr(mailbox, "footer_on", True):
        return ""
    text = (getattr(mailbox, "footer_text", "") or "").strip() or footer_default(mailbox.copy_kind)
    return text.replace("{company}", _tenant_name(mailbox) or "your forwarder")


def build_forward(source_email: str, mail: dict, to: list[str], *, test_for: list[str] | None = None,
                  reply_to: str = "", footer: str = "", kind: str = "ooc") -> EmailMessage:
    """The forward. test_for = the customer emails it WOULD go to: then it is a test mail ("[TEST]").
    footer: a line at the end (the mailbox's mail footer), on live and test mails alike."""
    msg = EmailMessage()
    msg["From"] = source_email
    msg["To"] = ", ".join(to)
    if reply_to:
        msg["Reply-To"] = reply_to
    subj = mail["subject"]
    fwd = subj if subj.upper().startswith(("FWD:", "FW:")) else f"Fwd: {subj}"
    msg["Subject"] = f"[TEST] {fwd}" if test_for is not None else fwd
    msg[COPY_HEADER] = f"{kind}-copy-test" if test_for is not None else f"{kind}-copy"
    from email.utils import make_msgid, parseaddr

    domain = (parseaddr(source_email)[1].rsplit("@", 1) + [""])[1] or "cargora.ai"
    msg["Message-ID"] = make_msgid(kind, domain=domain)     # the sent log's proof: find this mail by it
    head = (f"---------- Forwarded message ----------\nFrom: {mail['from']}\nDate: {mail['date']}\n"
            f"Subject: {subj}\n\n")
    if test_for is not None:
        head = (f"TEST - {kind.upper()} Copy Forwarding. Live, this mail would go to: {', '.join(test_for) or '-'}\n"
                f"Nothing was sent to the customer.\n\n") + head
    body = head + (mail["text"] or "")
    if footer:
        body = body.rstrip() + "\n\n--\n" + footer + "\n"
    msg.set_content(body)
    for name, data in mail["pdfs"]:
        msg.add_attachment(data, maintype="application", subtype="pdf", filename=name)
    return msg


def _build(mailbox, source: str, mail: dict, to: list[str], test_for: list[str] | None, reply_to: str, row):
    """The mail that goes out: a reply-all in the job's conversation when one was chosen, else the forward."""
    if row is None or not replies(row):
        return build_forward(source, mail, to, test_for=test_for, reply_to=reply_to, footer=footer_for(mailbox),
                             kind=mailbox.copy_kind)
    from sqlalchemy.orm import object_session

    from app.core import copy_reply as cr

    db = object_session(mailbox)
    t = row.reply["target"]
    return cr.build_reply(source, mail, row, _job_row(db, row.tenant_id, row.erp_job_no), company=_tenant_name(mailbox),
                          to=to if test_for is not None else t["to"], cc=[] if test_for is not None else t["cc"],
                          test_for=test_for, reply_to=reply_to, footer=footer_for(mailbox))


def send_forward(mailbox, mail: dict, to: list[str], *, smtp_factory=None, test_for: list[str] | None = None,
                 sent: dict | None = None, row=None) -> None:
    """From the mailbox itself (send_from "own"), or from Cargora's sending account as "<customer> via Cargora AI"
    with Reply-To the customer's address (send_from "cargora"). `sent` gets the mail's From, Subject and
    Message-ID once it is built (for the sent log), even if the sending then fails."""
    from email.utils import formataddr

    if (getattr(mailbox, "send_from", "") or "own") == "cargora":
        from app.core.config import get_settings

        if not cargora_sender_ready():
            raise RuntimeError("Send from Cargora AI is chosen, but Cargora's sending account is not set up.")
        st = get_settings()
        who = f"{_tenant_name(mailbox) or 'Customer'} via Cargora AI"
        msg = _build(mailbox, formataddr((who, st.smtp_from)), mail, to, test_for, mailbox.reply_to or mailbox.email, row)
        _note(sent, msg)
        factory = smtp_factory or (lambda host: smtplib.SMTP_SSL(host, st.smtp_port or 465, timeout=60))
        with factory(st.smtp_host) as s:
            s.login(st.smtp_user, st.smtp_password)
            s.send_message(msg)
        return
    from app.core.mail_crypto import decrypt_secret

    msg = _build(mailbox, mailbox.email, mail, to, test_for, mailbox.reply_to or "", row)
    _note(sent, msg)
    factory = smtp_factory or (lambda host: smtplib.SMTP_SSL(host, 465, timeout=60))
    with factory(smtp_host_for(mailbox.host)) as s:
        s.login(mailbox.email, decrypt_secret(mailbox.app_password_encrypted))
        s.send_message(msg)


def charge(db: Session, row) -> None:
    """One charge for a copy SENT to the customer (never twice: unique per copy), at the customer's OOC copy
    rate now. Test, Watch, unmatched and failed copies are never charged. LEO copies are at the same rate."""
    from app.models.ooc_copies import OocCharge
    from app.models.tenant_billing_config import TenantBillingConfig

    if row.status != "sent" or row.id is None:
        return
    if db.query(OocCharge.id).filter(OocCharge.ooc_copy_id == row.id).first():
        return
    cfg = db.get(TenantBillingConfig, row.tenant_id)
    rate = float(cfg.ooc_copy_rate) if cfg is not None and cfg.ooc_copy_rate is not None else 1.0
    try:
        with db.begin_nested():
            db.add(OocCharge(tenant_id=row.tenant_id, ooc_copy_id=row.id, rate=rate,
                             sent_at=row.sent_at or datetime.now(timezone.utc)))
    except IntegrityError:
        pass


# --- one mail ----------------------------------------------------------------------------------

COPIED = ("be_no", "be_date", "port_code", "mode", "mawb", "hawb", "pdf_name", "erp_job_no", "party_name",
          "quotation", "quotation_branch", "quotation_from", "reason")
MATCHED = ("erp_job_no", "party_name", "quotation", "quotation_branch", "quotation_from", "mode")


def _note(sent: dict | None, msg) -> None:
    if sent is not None:
        sent.update({"from": str(msg["From"] or ""), "subject": str(msg["Subject"] or ""),
                     "message_id": str(msg["Message-ID"] or "")})


def log_send(mailbox, row, mail: dict, *, kind: str, to: list[str], would_go_to: list[str], sent: dict,
             error: str = "") -> None:
    """One line of the sent log (OocSendLog) for a mail sent or tried - live or test."""
    from sqlalchemy.orm import object_session

    from app.models.ooc_copies import OocSendLog

    db = object_session(mailbox) or object_session(row)
    if db is None:
        return
    if row.id is None:
        from app.models.mixins import new_uuid

        row.id = new_uuid()
    db.add(OocSendLog(
        tenant_id=mailbox.tenant_id, mailbox_id=mailbox.id, ooc_copy_id=row.id, kind=kind,
        copy_kind=row.copy_kind or "ooc",
        from_email=(sent.get("from") or mailbox.email)[:320], to_emails=", ".join(to), would_go_to=", ".join(would_go_to),
        subject=(sent.get("subject") or mail.get("subject") or "")[:500],
        attachments=", ".join(n for n, _ in mail.get("pdfs") or []), be_no=row.be_no or "", erp_job_no=row.erp_job_no or "",
        quotation=row.quotation or "", quotation_branch=row.quotation_branch or "",
        message_id=(sent.get("message_id") or "")[:998], ok=not error, error=error[:1000],
        sent_at=datetime.now(timezone.utc)))


def sent_before(db: Session, row):
    """Another copy of the same BE (same BE date when both have one) of this customer already sent live - ICEGATE
    sometimes mails the same OOC twice. None when there is none."""
    from app.models.ooc_copies import OocCopy

    if not (row.be_no or "").strip():
        return None
    q = db.query(OocCopy).filter(OocCopy.tenant_id == row.tenant_id, OocCopy.be_no == row.be_no, OocCopy.status == "sent",
                                 OocCopy.copy_kind == row.copy_kind)
    if row.id is not None:
        q = q.filter(OocCopy.id != row.id)
    for other in q.order_by(OocCopy.sent_at).all():
        if not (row.be_date and other.be_date) or row.be_date == other.be_date:
            return other
    return None


def _mark_duplicate(row, other) -> None:
    from zoneinfo import ZoneInfo

    at = other.sent_at.astimezone(ZoneInfo("Asia/Kolkata")).strftime("%d %b %H:%M") if other.sent_at else "before"
    row.status = "duplicate"
    row.reason = f"Duplicate - {NUMBER[row.copy_kind]} {row.be_no} was already sent on {at} to {other.emails}; not sent again (press Send to send it anyway)."


def _send_live(mailbox, mail: dict, row, emails: list[str], smtp_factory=None) -> None:
    sent: dict = {}
    try:
        send_forward(mailbox, mail, emails, smtp_factory=smtp_factory, sent=sent, row=row)
        row.status, row.sent_at = "sent", datetime.now(timezone.utc)
        row.reason = f"Sent to {', '.join(emails)}."
        log_send(mailbox, row, mail, kind="live", to=emails, would_go_to=[], sent=sent)
    except Exception as exc:  # noqa: BLE001 - recorded on the row; "Send again" retries it
        row.status, row.reason = "error", f"Could not send: {type(exc).__name__}: {str(exc)[:300]}"
        log_send(mailbox, row, mail, kind="live", to=emails, would_go_to=[], sent=sent, error=row.reason)


# --- reply-all in the job's own conversation ----------------------------------------------------

def replies(row) -> bool:
    """This copy goes out as a reply in a conversation that was chosen."""
    return bool(row.reply and row.reply.get("status") == "ready" and row.reply.get("target"))


def _job_row(db: Session, tenant_id: str, erp_job_no: str):
    from app.models.erp_job_register import ErpJobRegister as R

    return (db.query(R).filter(R.tenant_id == tenant_id, R.erp_job_no == erp_job_no).first()
            if db is not None and erp_job_no else None)


def how_for(mailbox, branch: str) -> str:
    """How a copy of this branch goes out: "reply", "emails" or "off"."""
    return (mailbox.branch_how or {}).get(branch) or mailbox.send_how or "emails"


def _route(db: Session, mailbox, d: dict, *, received_at, reader=None, before: dict | None = None) -> dict:
    """decide()'s answer, by how the job's branch sends (how_for). "reply": the job's conversation takes the place of
    the quotation name and its emails; no conversation: the customer emails when they are set, else it waits."""
    d["reply"] = None
    if mailbox is None or not d["erp_job_no"] or d["status"] not in ("ready", "no_quotation", "no_email"):
        return d
    job = _job_row(db, mailbox.tenant_id, d["erp_job_no"])
    branch = (job.branch if job else "") or ""
    how = how_for(mailbox, branch)
    if how == "off":
        d.update(status="branch_off", emails=[], reason=f"Branch {branch or '(not known)'} is set to \"Don't send\" in Mailbox settings.")
        return d
    if how != "reply":
        return d
    from app.core import copy_reply as cr

    own = reader is None
    reader = reader or cr.Reader(db)
    try:
        got = cr.find(db, mailbox, job, received_at=received_at, reader=reader, before=before)
    finally:
        if own:
            reader.close()
    d["reply"] = got
    if got["status"] == "ready":
        d.update(status="ready", reason=got["reason"], emails=[*got["target"]["to"], *got["target"]["cc"]])
    elif got["status"] == "pick_chain" or d["status"] != "ready" or not got["sig"]:   # no sig: a mailbox did not open
        d.update(status=got["status"], reason=got["reason"], emails=[])
    return d


def pick_chain(db: Session, row, chain: str, by: str) -> None:
    """A person chose the conversation. Sends nothing: the copy is then ready like any other."""
    if row.status == "sent":
        raise ValueError("Already sent.")
    r = row.reply or {}
    c = next((c for c in r.get("chains") or [] if c["key"] == chain), None)
    if c is None:
        raise ValueError("This conversation is no longer in the list. Press Check again.")
    row.reply = {**r, "status": "ready", "chain": c["key"], "target": c["target"], "picked": c["key"], "picked_by": by,
                 "reason": f"Picked by {by}"}
    row.emails = ", ".join([*c["target"]["to"], *c["target"]["cc"]])
    row.status, row.reason = "would_send", f"Conversation picked by {by}; would reply to {row.emails}."
    db.commit()


def handle(db: Session, mailbox, uid: int | None, raw: bytes, *, smtp_factory=None, reader=None):
    """One OOC mail -> one OocCopy row (never twice for the same Message-ID)."""
    from app.models.ooc_copies import OocCopy

    mail = parse_mail(raw)
    mid = mail["message_id"] or f"<no-message-id-uid-{uid}>"
    if db.query(OocCopy.id).filter(OocCopy.mailbox_id == mailbox.id, OocCopy.message_id == mid).first():
        return None
    d = _route(db, mailbox, decide(db, mailbox.tenant_id, mail, mailbox.copy_kind), received_at=mail["received_at"], reader=reader)
    row = OocCopy(tenant_id=mailbox.tenant_id, mailbox_id=mailbox.id, copy_kind=mailbox.copy_kind, message_id=mid[:998], uid=uid,
                  subject=mail["subject"][:500], received_at=mail["received_at"],
                  **{k: d[k] for k in COPIED}, reply=d["reply"], emails=", ".join(d["emails"]), status=d["status"],
                  received_mode=mailbox.mode, last_checked_at=datetime.now(timezone.utc))
    if d["status"] == "ready":
        if mailbox.mode == "on" and (dup := sent_before(db, row)) is not None:
            _mark_duplicate(row, dup)
        elif mailbox.mode == "on":
            _send_live(mailbox, mail, row, d["emails"], smtp_factory)
        elif mailbox.mode == "test" and (mailbox.test_email or "").strip():
            _send_test(mailbox, mail, row, d["emails"], smtp_factory)
        else:
            row.status, row.reason = "would_send", f"{_why(row)}Watch only - would send to {row.emails}."
    try:
        with db.begin_nested():
            db.add(row)
    except IntegrityError:
        return None
    db.flush()
    charge(db, row)
    db.commit()
    return row


def _why(row) -> str:
    """Why this conversation, in front of the row's reason."""
    return f"{row.reply['reason']}. " if replies(row) else ""


def _send_test(mailbox, mail: dict, row, emails: list[str], smtp_factory=None) -> None:
    """Forward to the mailbox's test email only ("[TEST]"); the customer gets nothing."""
    test_to = split_emails(mailbox.test_email)
    sent: dict = {}
    try:
        send_forward(mailbox, mail, test_to, smtp_factory=smtp_factory, test_for=emails, sent=sent, row=row)
        log_send(mailbox, row, mail, kind="test", to=test_to, would_go_to=emails, sent=sent)
        row.test_sent_at = datetime.now(timezone.utc)
        if row.status != "sent":   # a copy the customer already has stays "Sent"
            row.status = "test_sent"
            row.reason = f"Test - sent to {', '.join(test_to)} only; live it would go to {', '.join(emails)}."
    except Exception as exc:  # noqa: BLE001
        log_send(mailbox, row, mail, kind="test", to=test_to, would_go_to=emails, sent=sent,
                 error=f"{type(exc).__name__}: {str(exc)[:300]}")
        if row.status == "sent":
            raise ValueError(f"Could not send the test: {exc}") from exc
        row.status, row.reason = "error", f"Could not send the test: {type(exc).__name__}: {str(exc)[:300]}"


def _fetch_mail(mailbox, uid: int, connect=None) -> dict:
    from app.core.mail_intake import _fetch_full, _login

    conn = (connect or _login)(mailbox.host, mailbox.email, mailbox.app_password_encrypted)
    try:
        conn.select(mailbox.folder or "INBOX", readonly=True)
        raw = _fetch_full(conn, uid)
    finally:
        try:
            conn.logout()
        except Exception:  # noqa: BLE001
            pass
    return parse_mail(raw)


def resend(db: Session, row, *, connect=None, smtp_factory=None, test: bool = False,
           reader=None) -> None:
    """Send one recorded OOC copy (again): re-read the mail by UID, decide again, send if ready.
    test=True sends it to the mailbox's test email only, never to the customer. Charged once at most."""
    from app.models.ooc_copies import OocMailbox

    mailbox = db.get(OocMailbox, row.mailbox_id)
    if mailbox is None or row.uid is None:
        raise ValueError("The mailbox or the mail is no longer known.")
    mail = _fetch_mail(mailbox, row.uid, connect)
    # looked up again: a newer mail in the conversation, or the one a person picked
    d = _route(db, mailbox, decide(db, row.tenant_id, mail, row.copy_kind), received_at=row.received_at, reader=reader,
               before=row.reply)
    for k in MATCHED:
        setattr(row, k, d[k])
    row.reply = d["reply"]
    row.emails = ", ".join(d["emails"])
    row.last_checked_at = datetime.now(timezone.utc)
    if d["status"] != "ready":
        row.status, row.reason = d["status"], d["reason"]
    elif test:
        if not split_emails(mailbox.test_email or ""):
            raise ValueError("Set a test email in Mailbox settings first.")
        _send_test(mailbox, mail, row, d["emails"], smtp_factory)
    else:
        was_sent = row.status == "sent"
        _send_live(mailbox, mail, row, d["emails"], smtp_factory)
        if row.status == "error" and was_sent:
            row.status = "sent"                 # the customer already has it; the failed resend is in reason
    charge(db, row)
    db.commit()


TEST_BATCH = 15


def _test_candidates(db: Session, mailbox, since: datetime):
    """Copies of the mailbox received since `since` that could go out now and were never test-sent: waiting
    or would-send - a "Waiting for quotation" copy only once its job's quotation name + branch are read."""
    from sqlalchemy import and_, exists, or_

    from app.models.erp_job_register import ErpJobRegister as R
    from app.models.ooc_copies import WAITING, OocCopy

    has_q = exists().where(and_(R.tenant_id == OocCopy.tenant_id, R.erp_job_no == OocCopy.erp_job_no,
                                R.quotation != "", R.quotation_branch != ""))
    return (db.query(OocCopy)
            .filter(OocCopy.mailbox_id == mailbox.id, OocCopy.received_at >= since, OocCopy.test_sent_at.is_(None),
                    OocCopy.uid.isnot(None), OocCopy.status.in_((*WAITING, "would_send", "error")),
                    OocCopy.status.notin_(("no_chain", "pick_chain", "branch_off")),
                    or_(OocCopy.status != "no_quotation", has_q))
            .order_by(OocCopy.received_at))


def test_since(db: Session, mailbox, since: datetime, *, limit: int = TEST_BATCH, connect=None,
               smtp_factory=None) -> dict:
    """"Test from date" (16 Dec 2026): every copy since `since` that is ready goes to the mailbox's TEST
    email only ("[TEST]"), in any mode - never to a customer; `limit` a press (each one reads its mail
    again). Copies still waiting keep their status with the reason. {"done": {status: n}, "left": n}."""
    if not split_emails(mailbox.test_email or ""):
        raise ValueError("Set a test email in Mailbox settings first.")
    done: dict[str, int] = {}
    for row in _test_candidates(db, mailbox, since).limit(limit).all():
        try:
            resend(db, row, connect=connect, smtp_factory=smtp_factory, test=True)
        except ValueError as exc:
            db.rollback()
            row.status, row.reason = "error", str(exc)[:300]
            db.commit()
        done[row.status] = done.get(row.status, 0) + 1
    return {"done": done, "left": _test_candidates(db, mailbox, since).count()}


# --- waiting copies: matched again -------------------------------------------------------------

def _age_days(row, now: datetime) -> float:
    t = row.received_at or row.created_at
    if t is None:
        return 0.0
    t = t if t.tzinfo else t.replace(tzinfo=timezone.utc)
    return (now - t).total_seconds() / 86400


def _after_live_from(mailbox, row) -> bool:
    """The copy came at or after the mailbox's "Live from" time (so it goes once ready, in any mode it came in)."""
    lf, t = getattr(mailbox, "live_from", None), row.received_at
    if lf is None or t is None:
        return False
    lf, t = (lf if lf.tzinfo else lf.replace(tzinfo=timezone.utc)), (t if t.tzinfo else t.replace(tzinfo=timezone.utc))
    return t >= lf


def rematch(db: Session, tenant_id: str, *, now: datetime | None = None, connect=None, smtp_factory=None,
            reader=None) -> dict:
    """Match the customer's waiting copies (no_job / no_quotation / no_email, last REMATCH_DAYS days) again.
    Ready: sent by itself only when it arrived while the mailbox was "on" and the mailbox is still "on" (a
    copy that had waited for its job, quotation or customer email only when at most AUTO_SEND_NO_EMAIL_DAYS old: the
    office has likely sent an older one by hand); in Test both ways, its test copy;
    otherwise it waits as "would_send" for a person's Send. Returns counts by new status."""
    from app.models.ooc_copies import WAITING, OocCopy, OocMailbox

    now = now or datetime.now(timezone.utc)
    since = now - timedelta(days=REMATCH_DAYS)
    counts: dict[str, int] = {}
    rows = db.query(OocCopy).filter(OocCopy.tenant_id == tenant_id, OocCopy.status.in_(WAITING),
                                    OocCopy.created_at >= since).all()
    # "Live from": the copies held as would-send since that time, of a mailbox that is On, are matched again too
    for mb in db.query(OocMailbox).filter(OocMailbox.tenant_id == tenant_id, OocMailbox.mode == "on",
                                          OocMailbox.live_from.isnot(None)):
        rows += db.query(OocCopy).filter(OocCopy.mailbox_id == mb.id, OocCopy.status == "would_send",
                                         OocCopy.received_at >= mb.live_from).all()
    from app.core import copy_reply as cr

    boxes: dict[str, object] = {}
    own, reader = reader is None, reader or cr.Reader(db)
    try:
        for row in rows:
            if row.copy_kind == "leo" and len(reader.mails) >= MAILS_PER_REMATCH:
                continue                                 # the rest in the next round: the other mailboxes wait
            _rematch_one(db, tenant_id, row, boxes, reader, counts, now, connect, smtp_factory)
    finally:
        if own:
            reader.close()
    db.commit()
    return counts


def _rematch_one(db: Session, tenant_id: str, row, boxes: dict, reader, counts: dict, now: datetime, connect, smtp_factory) -> None:
    from app.models.ooc_copies import OocMailbox

    was = row.status
    mb = boxes.get(row.mailbox_id) or db.get(OocMailbox, row.mailbox_id)
    boxes[row.mailbox_id] = mb
    d = _route(db, mb, decide_be(db, tenant_id, row.be_no, row.be_date, row.port_code, row.copy_kind),
               received_at=row.received_at, reader=reader, before=row.reply)
    for k in MATCHED:
        setattr(row, k, d[k])
    row.reply = d["reply"]
    row.emails, row.last_checked_at = ", ".join(d["emails"]), now
    if d["status"] != "ready":
        row.status, row.reason = d["status"], d["reason"]
    else:
        fresh = was not in ("no_job", "no_quotation", "no_email", "would_send", "no_chain", "pick_chain", "branch_off") or _age_days(row, now) <= AUTO_SEND_NO_EMAIL_DAYS
        live = mb is not None and mb.mode == "on" and fresh and (row.received_mode == "on" or _after_live_from(mb, row))
        test = mb is not None and mb.mode == "test" and row.received_mode == "test" and split_emails(mb.test_email or "")
        dup = sent_before(db, row) if live else None
        if dup is not None:
            _mark_duplicate(row, dup)
        elif (live or test) and row.uid is not None:
            try:
                mail = _fetch_mail(mb, row.uid, connect)
                if live:
                    _send_live(mb, mail, row, d["emails"], smtp_factory)
                else:
                    _send_test(mb, mail, row, d["emails"], smtp_factory)
            except Exception as exc:  # noqa: BLE001
                row.status, row.reason = "error", f"Could not send: {type(exc).__name__}: {str(exc)[:300]}"
        else:
            if mb is not None and mb.mode == "watch" and row.received_mode in ("watch", ""):
                why = "Watch only"
            elif row.received_mode != "on" and not _after_live_from(mb, row):
                why = f"It arrived in {row.received_mode or 'an earlier'} mode, so it is not sent by itself - press Send"
            elif not fresh:
                what = {"no_job": "Its job was found", "no_quotation": "Its quotation was read"}.get(was, "Its customer email was added")
                why = f"{what} more than {AUTO_SEND_NO_EMAIL_DAYS} days after it came - press Send"
            else:
                why = "The mailbox is not On - press Send"
            row.status, row.reason = "would_send", f"{_why(row)}{why}; would send to {row.emails}."
    db.flush()
    charge(db, row)
    counts[row.status] = counts.get(row.status, 0) + 1
    if row.copy_kind == "leo":
        db.commit()                                  # opening mails takes time: keep what is done


MAILS_PER_REMATCH = 300       # Mail intake mails opened in one round, for the reply-all copies

_last_rematch: dict[str, datetime] = {}


def rematch_due(db: Session, now: datetime | None = None) -> list[dict]:
    """Every customer with an OOC mailbox: re-match its waiting copies when a register read or quotation
    read finished since the last re-match, or every REMATCH_EVERY_MIN minutes."""
    from app.models.erp_learning import ErpLearningRun
    from app.models.ooc_copies import OocMailbox

    now = now or datetime.now(timezone.utc)
    out = []
    tenants = {t for (t,) in db.query(OocMailbox.tenant_id).filter(OocMailbox.mode.in_(("watch", "test", "on")))}
    for tid in tenants:
        last = _last_rematch.get(tid)
        fin = (db.query(ErpLearningRun.finished_at).filter(ErpLearningRun.tenant_id == tid,
                                                          ErpLearningRun.kind.in_(("register", "quotation")),
                                                          ErpLearningRun.finished_at.isnot(None))
               .order_by(ErpLearningRun.finished_at.desc()).first())
        fin_at = fin[0] if fin else None
        fin_at = fin_at.replace(tzinfo=timezone.utc) if fin_at is not None and fin_at.tzinfo is None else fin_at
        if last is None or (fin_at and fin_at > last) or (now - last) >= timedelta(minutes=REMATCH_EVERY_MIN):
            _last_rematch[tid] = now
            try:
                out.append({"tenant_id": tid, **rematch(db, tid, now=now)})
            except Exception:  # noqa: BLE001 - one customer never stops the others
                db.rollback()
                logger.warning("ooc re-match failed for %s", tid, exc_info=True)
    return out


# --- one mailbox -------------------------------------------------------------------------------

def _all_uids(conn) -> list[int]:
    typ, data = conn.uid("SEARCH", None, "ALL")
    return sorted(int(x) for x in (data[0].split() if typ == "OK" and data and data[0] else []))


def check(db: Session, mailbox, *, connect=None, smtp_factory=None, reader=None) -> dict:
    """Read the mailbox's new mails once (read-only). Returns counts by status."""
    from app.core.mail_intake import _fetch_full, _fetch_headers, _first_uid_from, _login, _uid_validity

    counts: dict[str, int] = {}
    wanted = MAIL_KIND[mailbox.copy_kind]
    first_copies = wanted == "ooc_boe" and (getattr(mailbox, "first_copy_mode", "off") or "off") != "off"
    from app.core import copy_reply as cr

    own, reader = reader is None, reader or cr.Reader(db)
    conn = (connect or _login)(mailbox.host, mailbox.email, mailbox.app_password_encrypted)
    try:
        typ, _ = conn.select(mailbox.folder or "INBOX", readonly=True)
        if typ != "OK":
            raise RuntimeError(f"could not open {mailbox.folder or 'INBOX'}")
        validity = _uid_validity(conn)
        uids = _all_uids(conn)
        if mailbox.last_uid is None or (mailbox.uid_validity and validity and validity != mailbox.uid_validity):
            start = mailbox.start_from
            first = _first_uid_from(conn, start if start.tzinfo else start.replace(tzinfo=timezone.utc)) if start else None
            mailbox.last_uid = (first - 1) if first else (uids[-1] if uids else 0)
            mailbox.uid_validity = validity
        new = [u for u in uids if u > (mailbox.last_uid or 0)]
        for i in range(0, len(new), HEADER_BATCH):
            chunk = new[i:i + HEADER_BATCH]
            heads = _fetch_headers(conn, chunk)
            for uid in chunk:
                subject = (heads.get(uid) or {}).get("subject", "")
                if ic.kind_of(subject) == wanted:
                    if sum(counts.values()) >= MAX_PER_CHECK:
                        mailbox.last_check_at = datetime.now(timezone.utc)
                        db.commit()
                        return counts                     # the rest next time; last_uid stops here
                    row = handle(db, mailbox, uid, _fetch_full(conn, uid), smtp_factory=smtp_factory, reader=reader)
                    if row is not None:
                        counts[row.status] = counts.get(row.status, 0) + 1
                elif first_copies and ic.kind_of(subject) == "first_boe":
                    # BoE first copy -> Bond Documents (app/core/boe_first_copy.py); sends nothing
                    if sum(counts.values()) >= MAX_PER_CHECK:
                        mailbox.last_check_at = datetime.now(timezone.utc)
                        db.commit()
                        return counts
                    from app.core import boe_first_copy as bfc

                    fc = bfc.handle_safely(db, mailbox, uid, _fetch_full(conn, uid))
                    if fc is not None:
                        counts[f"first_copy_{fc.status}"] = counts.get(f"first_copy_{fc.status}", 0) + 1
                mailbox.last_uid = uid
            db.commit()
    finally:
        if own:
            reader.close()
        try:
            conn.logout()
        except Exception:  # noqa: BLE001
            pass
    if first_copies:
        from app.core import boe_first_copy as bfc

        try:
            for st, n in bfc.rematch(db, mailbox).items():
                counts[f"first_copy_{st}"] = counts.get(f"first_copy_{st}", 0) + n
        except Exception:  # noqa: BLE001 - never stops the OOC reading
            logger.exception("BoE first copy: matching again failed for %s", mailbox.email)
            db.rollback()
    mailbox.last_check_at = datetime.now(timezone.utc)
    mailbox.last_error = ""
    db.commit()
    return counts


def run_all(db: Session) -> list[dict]:
    from app.models.ooc_copies import OocMailbox

    now = datetime.now(timezone.utc)
    out = []
    with _check_lock:
        for mb in db.query(OocMailbox).filter(OocMailbox.mode.in_(("watch", "test", "on"))).all():
            start = mb.start_from if (mb.start_from is None or mb.start_from.tzinfo) else mb.start_from.replace(tzinfo=timezone.utc)
            if start and start > now:
                continue
            last = mb.last_check_at if (mb.last_check_at is None or mb.last_check_at.tzinfo) else mb.last_check_at.replace(tzinfo=timezone.utc)
            if last and (now - last).total_seconds() < max(1, mb.check_every_minutes) * 60 - 20:
                continue
            try:
                out.append({"mailbox": mb.email, **check(db, mb)})
            except Exception as exc:  # noqa: BLE001 - one mailbox never stops the others
                db.rollback()
                mb = db.get(OocMailbox, mb.id)
                mb.last_error, mb.last_check_at = f"{type(exc).__name__}: {exc}"[:2000], datetime.now(timezone.utc)
                db.commit()
                logger.warning("ooc copies %s failed: %s", mb.email, mb.last_error)
    return out


def start_scheduler() -> bool:
    """Runs in the same worker process as Mail intake (singleton) and only when MAIL_INTAKE_MINUTES > 0 -
    its own thread and its own mailboxes; it changes nothing in Mail intake."""
    global _scheduler_started
    from app.core.config import get_settings

    if _scheduler_started or get_settings().mail_intake_minutes <= 0:
        return False

    def _loop():
        from app.db.session import SessionLocal

        time.sleep(45)
        while True:
            db = SessionLocal()
            try:
                res = [r for r in run_all(db) if len(r) > 1]
                if res:
                    logger.info("ooc copies: %s", res)
                again = [r for r in rematch_due(db) if len(r) > 1]
                if again:
                    logger.info("ooc copies matched again: %s", again)
            except Exception:  # noqa: BLE001 - never stop the loop
                logger.exception("ooc copies check failed")
            finally:
                db.close()
            time.sleep(60)

    threading.Thread(target=_loop, daemon=True, name="ooc-copies").start()
    _scheduler_started = True
    return True


def recipients_ok(text: str) -> tuple[list[str], list[str]]:
    """(valid addresses, rejected bits) of what was typed into Customer emails."""
    good, bad = [], []
    for name, addr in getaddresses([text.replace(";", ",")]):
        a = (addr or name or "").strip().lower()
        if not a:
            continue
        (good if EMAIL_RE.match(a) else bad).append(a)
    return list(dict.fromkeys(good)), bad
