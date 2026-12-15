"""OOC Copy Automation: ICEGATE's final OOC copy of a Bill of Entry -> the customer, without anyone
forwarding it by hand.

For each ICEGATE mailbox connected under OOC Copy Automation (OocMailbox, e.g. 4S's imp1@):
1. read new mails (read-only: they stay unread) whose subject is a final OOC copy of a BOE;
2. read the attached PDF - ICEGATE's fixed BE print: MAWB and HAWB/HBL numbers sit right under
   "6.MAWB NO" / "8.HAWB NO" on page 1; the file name carries BE number, BE date and port code;
3. find the ERP job in the ERP job register (Live IMPEX reports) by BE number (and BE date when
   several), cross-checked with the HBL/HAWB when both are known;
4. take the job's ERP quotation name + branch - from the register (the daily Live IMPEX download,
   when it carries Quotation / Quotation Branch columns), else from the Cargora job that made it
   (the job's "Erp Entry Name" + "branch_name", the Quotation Master pair) - and the address(es)
   Super Admin set for exactly that name + branch (OocQuotationEmail);
5. watch: record who it WOULD go to.  test: forward it ONLY to the mailbox's test email ("[TEST]",
   naming who it would go to) - nothing to the customer.  on: forward the mail, with its PDF, from the ICEGATE mailbox
   itself (its own SMTP and app password - the mailbox is connected under OOC, not Mail intake).
Anything that cannot be matched is only listed (status says why). Plain text and positions - no AI.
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
from datetime import datetime, timezone
from email.message import EmailMessage
from email.utils import getaddresses, parsedate_to_datetime

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import icegate_copies as ic

logger = logging.getLogger(__name__)

MAX_PER_CHECK = 60
HEADER_BATCH = 200
EMAIL_RE = re.compile(r"^[^@\s,;]+@[^@\s,;]+\.[^@\s,;]+$")
_FILE_RE = re.compile(r"(\d{6,8})(\d{2})(\d{2})(\d{4})(IN[A-Z0-9]{4})BE", re.I)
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


def _value_under(words: list, label: str) -> str:
    """The first word on the line right under the word containing `label` (ICEGATE's table: labels in one
    row, values in the next)."""
    hits = [w for w in words if label in w[4].upper()]
    if not hits:
        return ""
    x0, _y0, _x1, y1 = hits[0][:4]
    below = [w for w in words if 0 < w[1] - y1 < 16 and x0 - 20 <= w[0] <= x0 + 70]
    if not below:
        return ""
    below.sort(key=lambda w: (round(w[1]), abs(w[0] - x0)))
    v = below[0][4].strip()
    return "" if re.fullmatch(r"\d{2}[/-]\d{2}[/-]\d{2,4}|\d{2}-[A-Z]{3}-\d{2,4}", v.upper()) else v


def read_pdf(data: bytes) -> dict:
    """MAWB and HAWB from page 1 of ICEGATE's BE print. Empty strings when not found."""
    import fitz

    try:
        doc = fitz.open(stream=data, filetype="pdf")
        words = doc[0].get_text("words") if doc.page_count else []
    except Exception:  # noqa: BLE001 - a damaged PDF is reported, never fatal
        return {"mawb": "", "hawb": "", "ok": False}
    return {"mawb": _value_under(words, "MAWB"), "hawb": _value_under(words, "HAWB"), "ok": True}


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

def find_job(db: Session, tenant_id: str, be_no: str, be_date: str = ""):
    """The ERP job register row with this BE number (digits compared); BE date breaks a tie."""
    from app.models.erp_job_register import ErpJobRegister

    if not be_no:
        return None
    rows = [r for r in db.query(ErpJobRegister).filter(
        ErpJobRegister.tenant_id == tenant_id, ErpJobRegister.be_sb_no.like(f"%{be_no}%")).all()
        if re.sub(r"\D", "", r.be_sb_no or "") == be_no]
    if len(rows) > 1 and be_date:
        same = [r for r in rows if r.be_sb_date and r.be_sb_date.strftime("%d-%m-%Y") == be_date]
        rows = same or rows
    rows.sort(key=lambda r: r.last_seen_at or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
    return rows[0] if rows else None


def hbl_differs(job_hbl: str, pdf_hawb: str) -> bool:
    """Both known and neither starts with the other (ICEGATE's print may cut a long number short)."""
    a, b = _alnum(job_hbl), _alnum(pdf_hawb)
    return bool(a and b and not (a.startswith(b) or b.startswith(a)))


# the job's Quotation Master pair, as the job screen stores it (master_data_quotation.py)
ENTRY_LABEL = "erp entry name"
BRANCH_LABEL = "branch_name"


def job_quotation(db: Session, job) -> tuple[str, str, str]:
    """(quotation name, branch, where from) for an ERP job register row."""
    name = " ".join((getattr(job, "quotation", "") or "").split())
    branch = " ".join((getattr(job, "quotation_branch", "") or "").split())
    if name:
        return name, branch, "register"
    if job.cargora_job_id:
        from app.models.job import JobFieldValue

        vals: dict[str, str] = {}
        for label, corrected, extracted in db.query(JobFieldValue.label_name, JobFieldValue.corrected_value,
                                                    JobFieldValue.extracted_value).filter(
                JobFieldValue.job_id == job.cargora_job_id):
            lab = (label or "").strip().lower()
            v = " ".join(str(corrected or extracted or "").split())
            if lab in (ENTRY_LABEL, BRANCH_LABEL) and v and lab not in vals:
                vals[lab] = v
        if vals.get(ENTRY_LABEL):
            return vals[ENTRY_LABEL], vals.get(BRANCH_LABEL, ""), "cargora_job"
    return "", "", ""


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
    seen: dict[tuple[str, str], dict] = {}
    for name, branch in rows:
        n, b = " ".join(str(name or "").split()), " ".join(str(branch or "").split())
        if n and (key(n), key(b)) not in seen:
            seen[(key(n), key(b))] = {"quotation": n, "branch": b}
    return sorted(seen.values(), key=lambda x: (key(x["quotation"]), key(x["branch"])))


def emails_for(db: Session, tenant_id: str, quotation: str, branch: str) -> tuple[list[str], str]:
    """The emails set for exactly this quotation name + branch. When the job's branch is not known, the
    name's emails are used only if every branch of that name has the same emails."""
    from app.models.ooc_copies import OocQuotationEmail

    if not quotation:
        return [], ""
    q = db.query(OocQuotationEmail).filter(OocQuotationEmail.tenant_id == tenant_id,
                                           OocQuotationEmail.quotation_key == key(quotation))
    if branch:
        row = q.filter(OocQuotationEmail.branch_key == key(branch)).first()
        return (split_emails(row.emails), "") if row else ([], f'No customer email set for "{quotation}" / {branch}.')
    rows = q.all()
    sets = {tuple(split_emails(r.emails)) for r in rows}
    if len(sets) == 1:
        return list(next(iter(sets))), ""
    if not rows:
        return [], f'No customer email set for "{quotation}".'
    return [], f'The job\'s quotation branch is not known and "{quotation}" has different emails per branch.'


def decide(db: Session, tenant_id: str, mail: dict) -> dict:
    """Everything read and matched for one OOC mail, with the status it would get (before sending)."""
    out = {"be_no": "", "be_date": "", "port_code": "", "mode": "", "mawb": "", "hawb": "", "pdf_name": "",
           "erp_job_no": "", "party_name": "", "quotation": "", "quotation_branch": "", "quotation_from": "",
           "emails": [], "status": "", "reason": ""}
    be_no, be_date = ic.number_and_date(mail["subject"])
    out["be_no"], out["be_date"] = be_no, be_date
    if not mail["pdfs"]:
        out.update(status="no_pdf", reason="The mail has no PDF attached.")
        return out
    name, data = mail["pdfs"][0]
    out["pdf_name"] = name[:255]
    f = from_filename(name)
    out["be_no"] = out["be_no"] or f.get("be_no", "")
    out["be_date"] = out["be_date"] or f.get("be_date", "")
    out["port_code"] = f.get("port_code", "")
    pdf = read_pdf(data)
    out["mawb"], out["hawb"] = pdf["mawb"][:60], pdf["hawb"][:60]
    job = find_job(db, tenant_id, out["be_no"], out["be_date"])
    out["mode"] = (job.trans_mode if job and job.trans_mode else mode_from_port(out["port_code"]))[:10]
    if job is None:
        out.update(status="no_job", reason=f"No ERP job with BE {out['be_no'] or '?'} in the ERP job register.")
        return out
    out["erp_job_no"], out["party_name"] = job.erp_job_no, job.party_name or ""
    if hbl_differs(job.hbl_no, out["hawb"]):
        out.update(status="hbl_differs",
                   reason=f"BE {out['be_no']} is ERP job {job.erp_job_no}, but its HBL {job.hbl_no} differs from the PDF's HAWB {out['hawb']}.")
        return out
    out["quotation"], out["quotation_branch"], out["quotation_from"] = job_quotation(db, job)
    if not out["quotation"]:
        out.update(status="no_quotation",
                   reason=f"ERP job {job.erp_job_no}: no quotation name in the daily Live IMPEX download, and no Cargora job with one.")
        return out
    out["emails"], why = emails_for(db, tenant_id, out["quotation"], out["quotation_branch"])
    if not out["emails"]:
        out.update(status="no_email", reason=why)
        return out
    out["status"] = "ready"
    return out


# --- sending -----------------------------------------------------------------------------------

def smtp_host_for(imap_host: str) -> str:
    h = (imap_host or "").strip().lower()
    return "smtp." + h[len("imap."):] if h.startswith("imap.") else h


def build_forward(source_email: str, mail: dict, to: list[str], *, test_for: list[str] | None = None) -> EmailMessage:
    """The forward. test_for = the customer emails it WOULD go to: then it is a test mail ("[TEST]")."""
    msg = EmailMessage()
    msg["From"] = source_email
    msg["To"] = ", ".join(to)
    subj = mail["subject"]
    fwd = subj if subj.upper().startswith(("FWD:", "FW:")) else f"Fwd: {subj}"
    msg["Subject"] = f"[TEST] {fwd}" if test_for is not None else fwd
    msg["X-Cargora"] = "ooc-copy-test" if test_for is not None else "ooc-copy"
    head = (f"---------- Forwarded message ----------\nFrom: {mail['from']}\nDate: {mail['date']}\n"
            f"Subject: {subj}\n\n")
    if test_for is not None:
        head = (f"TEST - OOC Copy Automation. Live, this mail would go to: {', '.join(test_for) or '-'}\n"
                f"Nothing was sent to the customer.\n\n") + head
    msg.set_content(head + (mail["text"] or ""))
    for name, data in mail["pdfs"]:
        msg.add_attachment(data, maintype="application", subtype="pdf", filename=name)
    return msg


def send_forward(mailbox, mail: dict, to: list[str], *, smtp_factory=None, test_for: list[str] | None = None) -> None:
    from app.core.mail_crypto import decrypt_secret

    msg = build_forward(mailbox.email, mail, to, test_for=test_for)
    factory = smtp_factory or (lambda host: smtplib.SMTP_SSL(host, 465, timeout=60))
    with factory(smtp_host_for(mailbox.host)) as s:
        s.login(mailbox.email, decrypt_secret(mailbox.app_password_encrypted))
        s.send_message(msg)


# --- one mail ----------------------------------------------------------------------------------

COPIED = ("be_no", "be_date", "port_code", "mode", "mawb", "hawb", "pdf_name", "erp_job_no", "party_name",
          "quotation", "quotation_branch", "quotation_from", "reason")


def handle(db: Session, mailbox, uid: int | None, raw: bytes, *, smtp_factory=None):
    """One OOC mail -> one OocCopy row (never twice for the same Message-ID)."""
    from app.models.ooc_copies import OocCopy

    mail = parse_mail(raw)
    mid = mail["message_id"] or f"<no-message-id-uid-{uid}>"
    if db.query(OocCopy.id).filter(OocCopy.mailbox_id == mailbox.id, OocCopy.message_id == mid).first():
        return None
    d = decide(db, mailbox.tenant_id, mail)
    row = OocCopy(tenant_id=mailbox.tenant_id, mailbox_id=mailbox.id, message_id=mid[:998], uid=uid,
                  subject=mail["subject"][:500], received_at=mail["received_at"],
                  **{k: d[k] for k in COPIED}, emails=", ".join(d["emails"]), status=d["status"])
    if d["status"] == "ready":
        if mailbox.mode == "on":
            try:
                send_forward(mailbox, mail, d["emails"], smtp_factory=smtp_factory)
                row.status, row.sent_at = "sent", datetime.now(timezone.utc)
                row.reason = f"Sent to {row.emails}."
            except Exception as exc:  # noqa: BLE001 - recorded on the row; "Send again" retries it
                row.status, row.reason = "error", f"Could not send: {type(exc).__name__}: {str(exc)[:300]}"
        elif mailbox.mode == "test" and (mailbox.test_email or "").strip():
            _send_test(mailbox, mail, row, d["emails"], smtp_factory)
        else:
            row.status, row.reason = "would_send", f"Watch only - would send to {row.emails}."
    try:
        with db.begin_nested():
            db.add(row)
    except IntegrityError:
        return None
    db.commit()
    return row


def _send_test(mailbox, mail: dict, row, emails: list[str], smtp_factory=None) -> None:
    """Forward to the mailbox's test email only ("[TEST]"); the customer gets nothing."""
    test_to = split_emails(mailbox.test_email)
    try:
        send_forward(mailbox, mail, test_to, smtp_factory=smtp_factory, test_for=emails)
        row.test_sent_at = datetime.now(timezone.utc)
        if row.status != "sent":   # a copy the customer already has stays "Sent"
            row.status = "test_sent"
            row.reason = f"Test - sent to {', '.join(test_to)} only; live it would go to {', '.join(emails)}."
    except Exception as exc:  # noqa: BLE001
        if row.status == "sent":
            raise ValueError(f"Could not send the test: {exc}") from exc
        row.status, row.reason = "error", f"Could not send the test: {type(exc).__name__}: {str(exc)[:300]}"


def resend(db: Session, row, *, connect=None, smtp_factory=None, test: bool = False) -> None:
    """Send one recorded OOC copy (again): re-read the mail by UID, decide again, send if ready.
    test=True sends it to the mailbox's test email only, never to the customer."""
    from app.core.mail_intake import _fetch_full, _login
    from app.models.ooc_copies import OocMailbox

    mailbox = db.get(OocMailbox, row.mailbox_id)
    if mailbox is None or row.uid is None:
        raise ValueError("The mailbox or the mail is no longer known.")
    conn = (connect or _login)(mailbox.host, mailbox.email, mailbox.app_password_encrypted)
    try:
        conn.select(mailbox.folder or "INBOX", readonly=True)
        raw = _fetch_full(conn, row.uid)
    finally:
        try:
            conn.logout()
        except Exception:  # noqa: BLE001
            pass
    mail = parse_mail(raw)
    d = decide(db, row.tenant_id, mail)
    for k in ("erp_job_no", "party_name", "quotation", "quotation_branch", "quotation_from", "mode", "mawb", "hawb"):
        setattr(row, k, d[k])
    row.emails = ", ".join(d["emails"])
    if d["status"] != "ready":
        row.status, row.reason = d["status"], d["reason"]
    elif test:
        if not split_emails(mailbox.test_email or ""):
            raise ValueError("Set a test email in Mailbox settings first.")
        _send_test(mailbox, mail, row, d["emails"], smtp_factory)
    else:
        try:
            send_forward(mailbox, mail, d["emails"], smtp_factory=smtp_factory)
            row.status, row.sent_at, row.reason = "sent", datetime.now(timezone.utc), f"Sent to {row.emails}."
        except Exception as exc:  # noqa: BLE001
            row.status, row.reason = "error", f"Could not send: {type(exc).__name__}: {str(exc)[:300]}"
    db.commit()


# --- one mailbox -------------------------------------------------------------------------------

def _all_uids(conn) -> list[int]:
    typ, data = conn.uid("SEARCH", None, "ALL")
    return sorted(int(x) for x in (data[0].split() if typ == "OK" and data and data[0] else []))


def check(db: Session, mailbox, *, connect=None, smtp_factory=None) -> dict:
    """Read the mailbox's new mails once (read-only). Returns counts by status."""
    from app.core.mail_intake import _fetch_full, _fetch_headers, _first_uid_from, _login, _uid_validity

    counts: dict[str, int] = {}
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
                if ic.kind_of(subject) == "ooc_boe":
                    if sum(counts.values()) >= MAX_PER_CHECK:
                        mailbox.last_check_at = datetime.now(timezone.utc)
                        db.commit()
                        return counts                     # the rest next time; last_uid stops here
                    row = handle(db, mailbox, uid, _fetch_full(conn, uid), smtp_factory=smtp_factory)
                    if row is not None:
                        counts[row.status] = counts.get(row.status, 0) + 1
                mailbox.last_uid = uid
            db.commit()
    finally:
        try:
            conn.logout()
        except Exception:  # noqa: BLE001
            pass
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
