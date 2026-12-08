"""Checklist for approval (8 Dec 2026, 4S) - the checklist mail to the client, from the company's own email id.

The operator reviews the job in Live IMPEX and presses Send for approval (the Cargora extension; until it
has the button, the website's test send). Here:

  settings   the company's mailbox (Tenant Admin): from address, SMTP to send, IMAP to read the replies
             (part E), one password; the CC lists (always + per branch); ONE common mail for all clients.
  contacts   To / CC per client x branch x shipment type ("" = any). The most specific row matching the
             job wins: a named client 4, a branch 2, a shipment type 1 (as Job Owners).
  send       the mail with the checklist PDF; the job is marked "Checklist sent" (who, when) so the phone
             moves it to Sent today; every mail is kept (ChecklistSend) with its Message-ID for the reply.
  report     the 10-minute report: mail in -> in the ERP -> checklist sent, per job and per operator.
"""
from __future__ import annotations

import csv
import io
import re
import statistics
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy.orm import Session

DEFAULT_SUBJECT = "Checklist for approval - {erp_job_no} - {client} - Inv {invoice_no}"
DEFAULT_BODY = """Dear Sir / Madam,

Please find attached the checklist for your {shipment_type} shipment.

Job no.: {erp_job_no}
Invoice: {invoice_no}
BL / AWB: {bl_no}

Kindly check and reply to this mail with your approval, or with the corrections needed.

Regards,
{company}"""
PLACEHOLDERS = ("erp_job_no", "client", "invoice_no", "bl_no", "shipment_type", "branch", "operator", "company")
EMAIL = re.compile(r"^[^@\s,;]+@[^@\s,;]+\.[^@\s,;]+$")
TARGET_MIN = 10
IST = timezone(timedelta(hours=5, minutes=30))


# ------------------------------------------------------------------ small helpers
def emails(raw) -> list[str]:
    """Addresses from a list or a "a@x.com, b@y.com; c@z.com" string: trimmed, lower-case, each once, valid only."""
    parts = raw if isinstance(raw, list) else re.split(r"[,;\s]+", str(raw or ""))
    out: list[str] = []
    for p in parts:
        p = str(p or "").strip().strip("<>").lower()
        if p and EMAIL.match(p) and p not in out:
            out.append(p)
    return out


def bad_emails(raw) -> list[str]:
    parts = raw if isinstance(raw, list) else re.split(r"[,;\s]+", str(raw or ""))
    return [p.strip() for p in parts if str(p or "").strip() and not EMAIL.match(str(p).strip().strip("<>"))]


def render(template: str, facts: dict) -> str:
    """{erp_job_no}-style blanks filled; an unknown or empty one becomes "" (never an error)."""
    return re.sub(r"\{(\w+)\}", lambda m: str(facts.get(m.group(1)) or ""), template or "")


# ------------------------------------------------------------------ settings
def get_settings_row(db: Session, tenant_id: str, create: bool = False):
    from app.models.checklist_approval import ChecklistMailSettings

    row = db.query(ChecklistMailSettings).filter(ChecklistMailSettings.tenant_id == tenant_id).first()
    if row is None and create:
        row = ChecklistMailSettings(tenant_id=tenant_id, subject_template=DEFAULT_SUBJECT, body_template=DEFAULT_BODY,
                                    cc_default=[], cc_by_branch={})
        db.add(row)
        db.flush()
    return row


def settings_out(row) -> dict:
    if row is None:
        return {"enabled": False, "from_email": "", "from_name": "", "smtp_host": "", "smtp_port": 465, "imap_host": "",
                "imap_port": 993, "username": "", "has_password": False, "cc_default": [], "cc_by_branch": {},
                "subject_template": DEFAULT_SUBJECT, "body_template": DEFAULT_BODY, "last_test_at": None,
                "last_test_result": "", "placeholders": list(PLACEHOLDERS)}
    return {"enabled": row.enabled, "from_email": row.from_email, "from_name": row.from_name, "smtp_host": row.smtp_host,
            "smtp_port": row.smtp_port, "imap_host": row.imap_host, "imap_port": row.imap_port, "username": row.username,
            "has_password": bool(row.password_encrypted), "cc_default": row.cc_default or [],
            "cc_by_branch": row.cc_by_branch or {}, "subject_template": row.subject_template or DEFAULT_SUBJECT,
            "body_template": row.body_template or DEFAULT_BODY,
            "last_test_at": row.last_test_at.isoformat() if row.last_test_at else None,
            "last_test_result": row.last_test_result, "placeholders": list(PLACEHOLDERS)}


def save_settings(db: Session, tenant_id: str, data: dict) -> dict:
    """Save what was sent; a blank password keeps the saved one. Raises ValueError with a plain reason."""
    from app.core.mail_crypto import encrypt_secret

    row = get_settings_row(db, tenant_id, create=True)
    if "from_email" in data:
        fe = str(data.get("from_email") or "").strip().lower()
        if fe and not EMAIL.match(fe):
            raise ValueError(f"'{fe}' is not an email address")
        row.from_email = fe
    for k in ("from_name", "smtp_host", "imap_host", "username"):
        if k in data:
            setattr(row, k, str(data.get(k) or "").strip()[:255])
    for k, default in (("smtp_port", 465), ("imap_port", 993)):
        if k in data:
            row.__setattr__(k, int(data.get(k) or default))
    if data.get("password"):
        row.password_encrypted = encrypt_secret(str(data["password"]))
    if "cc_default" in data:
        bad = bad_emails(data.get("cc_default"))
        if bad:
            raise ValueError(f"Not an email address: {', '.join(bad[:3])}")
        row.cc_default = emails(data.get("cc_default"))
    if "cc_by_branch" in data:
        out = {}
        for b, lst in (data.get("cc_by_branch") or {}).items():
            bad = bad_emails(lst)
            if bad:
                raise ValueError(f"Not an email address ({b}): {', '.join(bad[:3])}")
            if str(b).strip() and emails(lst):
                out[str(b).strip()] = emails(lst)
        row.cc_by_branch = out
    for k in ("subject_template", "body_template"):
        if k in data:
            setattr(row, k, str(data.get(k) or ""))
    if "enabled" in data:
        row.enabled = bool(data["enabled"])
    if row.enabled and not (row.from_email and row.smtp_host and row.password_encrypted):
        raise ValueError("Fill in the email id, the SMTP server and the password before switching sending on")
    db.commit()
    return settings_out(row)


def _mail_cfg(row) -> dict:
    from app.core.mail_crypto import decrypt_secret

    if row is None or not (row.from_email and row.smtp_host and row.password_encrypted):
        raise ValueError("The company mailbox is not set up yet (Checklist Approval > Mail settings)")
    try:
        password = decrypt_secret(row.password_encrypted)
    except Exception:  # noqa: BLE001
        raise ValueError("The mailbox password cannot be read - type it again in Mail settings")
    return {"host": row.smtp_host, "port": int(row.smtp_port or 465), "user": row.username or row.from_email,
            "password": password, "from": row.from_email, "name": row.from_name}


def cc_for(row, branch: str) -> list[str]:
    """The Tenant Admin's CC: always-CC plus the branch's own list (branch name or ERP code, e.g. Chennai = MAA)."""
    from app.core.job_owner import _same_branch

    out = emails((row.cc_default if row else None) or [])
    for b, lst in ((row.cc_by_branch if row else None) or {}).items():
        if branch and _same_branch(b, branch):
            out += [e for e in emails(lst) if e not in out]
    return out


# ------------------------------------------------------------------ contacts
def contact_score(c, facts: dict) -> int:
    """How specifically an ApprovalContact fits the job: 0 = not at all, else 1 + client 4 + branch 2 + type 1."""
    from app.core.job_owner import _ckey, _same_branch

    score = 1
    if c.client:
        if not facts.get("client") or _ckey(c.client) != _ckey(facts["client"]):
            return 0
        score += 4
    if c.branch:
        if not _same_branch(c.branch, facts.get("branch") or ""):
            return 0
        score += 2
    if c.stream:
        if (c.stream or "").strip().casefold() != (facts.get("shipment_type") or "").strip().casefold():
            return 0
        score += 1
    return score


def contact_for(db: Session, tenant_id: str, facts: dict):
    from app.models.checklist_approval import ApprovalContact

    best, top = None, 0
    for c in db.query(ApprovalContact).filter(ApprovalContact.tenant_id == tenant_id).all():
        sc = contact_score(c, facts)
        if sc > top and emails(c.to_emails):
            best, top = c, sc
    return best


def contact_out(c) -> dict:
    return {"id": c.id, "client": c.client, "branch": c.branch, "stream": c.stream, "to": c.to_emails or [],
            "cc": c.cc_emails or [], "source": c.source, "updated_at": c.updated_at.isoformat() if c.updated_at else None}


def save_contact(db: Session, tenant_id: str, *, client: str, branch: str, stream: str, to, cc, source: str,
                 user_id: str | None, contact_id: str | None = None):
    """Add or change one row; the same client x branch x type is updated, not doubled. Raises ValueError."""
    from app.core.job_owner import _ckey
    from app.models.checklist_approval import ApprovalContact

    bad = bad_emails(to) + bad_emails(cc)
    if bad:
        raise ValueError(f"Not an email address: {', '.join(bad[:3])}")
    to_l, cc_l = emails(to), emails(cc)
    if not to_l:
        raise ValueError("Give at least one To address")
    client, branch, stream = (client or "").strip()[:255], (branch or "").strip()[:100], (stream or "").strip()[:100]
    row = db.get(ApprovalContact, contact_id) if contact_id else None
    if row is not None and row.tenant_id != tenant_id:
        row = None
    if row is None:
        row = next((c for c in db.query(ApprovalContact).filter(ApprovalContact.tenant_id == tenant_id).all()
                    if _ckey(c.client) == _ckey(client) and c.branch.casefold() == branch.casefold()
                    and c.stream.casefold() == stream.casefold()), None)
    if row is None:
        row = ApprovalContact(tenant_id=tenant_id, created_by_id=user_id)
        db.add(row)
    row.client, row.branch, row.stream, row.to_emails, row.cc_emails, row.source = client, branch, stream, to_l, cc_l, source
    db.flush()
    return row


HEADERS = {"client": ("client", "importer", "exporter", "importer / exporter", "party", "customer"),
           "branch": ("branch",), "stream": ("shipment type", "type", "stream", "mode"),
           "to": ("to", "email", "emails", "to email"), "cc": ("cc", "cc email")}


def read_contacts_file(content: bytes, filename: str) -> list[dict]:
    """Rows of an Excel / CSV upload with the headers Client, Branch, Shipment type, To, CC (any case). A branch
    or type cell may list several, comma separated: one row each."""
    rows: list[list[str]] = []
    if filename.lower().endswith((".xlsx", ".xlsm")):
        from openpyxl import load_workbook

        ws = load_workbook(io.BytesIO(content), read_only=True, data_only=True).active
        rows = [["" if v is None else str(v) for v in r] for r in ws.iter_rows(values_only=True)]
    else:
        rows = list(csv.reader(io.StringIO(content.decode("utf-8-sig", errors="ignore"))))
    if not rows:
        return []
    head = [str(h or "").strip().lower() for h in rows[0]]
    col = {k: next((i for i, h in enumerate(head) if h in names), None) for k, names in HEADERS.items()}
    if col["to"] is None:
        raise ValueError("The first row must have the headers Client, Branch, Shipment type, To, CC")
    out = []
    for r in rows[1:]:
        cell = lambda k: (r[col[k]] if col[k] is not None and col[k] < len(r) else "") or ""  # noqa: E731
        if not str(cell("to")).strip():
            continue
        for b in [x.strip() for x in str(cell("branch")).split(",")] or [""]:
            for s in [x.strip() for x in str(cell("stream")).split(",")] or [""]:
                out.append({"client": str(cell("client")).strip(), "branch": b, "stream": s,
                            "to": str(cell("to")), "cc": str(cell("cc"))})
    return out


# ------------------------------------------------------------------ job facts
def facts_for(db: Session, tenant_id: str, *, job_id: str = "", erp_job_no: str = "") -> dict:
    """What the mail and the contact choice need: from the Cargora job, else from Live IMPEX's job register
    (a job made by hand in the ERP has no Cargora job)."""
    from app.core.job_owner import job_facts
    from app.core.operator_todo import erp_no
    from app.models.erp_job_register import ErpJobRegister
    from app.models.job import Job, JobFieldValue
    from app.models.tenant import Tenant
    from app.models.user import User

    t = db.get(Tenant, tenant_id)
    facts = {"company": t.name if t else "", "job_id": None, "erp_job_no": erp_job_no.strip(), "client": "",
             "branch": "", "shipment_type": "", "invoice_no": "", "bl_no": "", "operator": ""}
    job = db.get(Job, job_id) if job_id else None
    if job is None and erp_job_no:
        for j in db.query(Job).filter(Job.tenant_id == tenant_id, Job.erp_captured.isnot(None)) \
                .order_by(Job.created_at.desc()).limit(3000).all():
            if erp_no(j).upper() == erp_job_no.strip().upper():
                job = j
                break
    if job is not None and job.tenant_id == tenant_id:
        f = job_facts(db, job)
        facts.update({"job_id": job.id, "erp_job_no": erp_no(job) or facts["erp_job_no"], "client": f["client"],
                      "branch": f["branch"], "shipment_type": f["stream"]})
        for fv in db.query(JobFieldValue).filter(JobFieldValue.job_id == job.id, JobFieldValue.row_index.is_(None)).all():
            low, v = (fv.label_name or "").lower(), (fv.value or "").strip()
            if not v:
                continue
            if not facts["invoice_no"] and "invoice" in low and ("no" in low or "number" in low):
                facts["invoice_no"] = v
            if not facts["bl_no"] and ("hbl" in low or "hawb" in low or "mbl" in low or "mawb" in low or "bill of lading" in low):
                facts["bl_no"] = v
        owner = db.get(User, job.assigned_operator_id or job.created_by_id) if (job.assigned_operator_id or job.created_by_id) else None
        facts["operator"] = (owner.full_name or owner.email) if owner else ""
    if facts["erp_job_no"]:
        r = db.query(ErpJobRegister).filter(ErpJobRegister.tenant_id == tenant_id,
                                            ErpJobRegister.erp_job_no == facts["erp_job_no"]).first()
        if r is not None:
            facts["client"] = facts["client"] or r.party_name
            facts["branch"] = facts["branch"] or r.branch
            facts["shipment_type"] = facts["shipment_type"] or r.stream
            facts["invoice_no"] = facts["invoice_no"] or r.invoice_no
            facts["bl_no"] = facts["bl_no"] or r.hbl_no or r.mbl_no
        if not facts["branch"] and "/" in facts["erp_job_no"]:
            facts["branch"] = facts["erp_job_no"].split("/", 1)[0].upper()
    return facts


def preview(db: Session, tenant_id: str, *, job_id: str = "", erp_job_no: str = "") -> dict:
    """What Send would do now: the job's facts, To / CC chosen, the subject and text."""
    row = get_settings_row(db, tenant_id)
    facts = facts_for(db, tenant_id, job_id=job_id, erp_job_no=erp_job_no)
    c = contact_for(db, tenant_id, facts)
    cc = list(c.cc_emails or []) if c else []
    cc += [e for e in cc_for(row, facts["branch"]) if e not in cc]
    st = settings_out(row)
    return {"facts": facts, "to": list(c.to_emails or []) if c else [], "cc": cc, "contact_id": c.id if c else None,
            "needs_contact": c is None, "subject": render(st["subject_template"], facts),
            "body": render(st["body_template"], facts), "ready": bool(row and row.enabled)}


# ------------------------------------------------------------------ send
def _deliver(cfg: dict, to: list[str], cc: list[str], subject: str, body: str, pdf: bytes | None, filename: str) -> str:
    """Send one mail through the company mailbox; returns its Message-ID. Raises on failure."""
    import smtplib
    import ssl
    from email.message import EmailMessage
    from email.utils import formataddr, make_msgid

    msg = EmailMessage()
    msg["From"] = formataddr((cfg["name"], cfg["from"])) if cfg["name"] else cfg["from"]
    msg["To"] = ", ".join(to)
    if cc:
        msg["Cc"] = ", ".join(cc)
    msg["Subject"] = subject
    msg["Message-ID"] = mid = make_msgid(domain=cfg["from"].split("@", 1)[-1])
    msg.set_content(body)
    if pdf:
        msg.add_attachment(pdf, maintype="application", subtype="pdf", filename=filename or "checklist.pdf")
    if cfg["port"] == 465:
        with smtplib.SMTP_SSL(cfg["host"], 465, context=ssl.create_default_context(), timeout=30) as smtp:
            smtp.login(cfg["user"], cfg["password"])
            smtp.send_message(msg, to_addrs=to + cc)
    else:
        with smtplib.SMTP(cfg["host"], cfg["port"], timeout=30) as smtp:
            smtp.starttls(context=ssl.create_default_context())
            smtp.login(cfg["user"], cfg["password"])
            smtp.send_message(msg, to_addrs=to + cc)
    return mid


def send(db: Session, user, *, job_id: str = "", erp_job_no: str = "", pdf: bytes | None, filename: str = "",
         to=None, cc=None, remember: bool = False, deliver=None) -> dict:
    """Send the checklist for approval. to / cc given = used instead of the saved contact (remember = save them
    as this client's contact). Raises ValueError with a plain reason; a mailbox failure is kept as a failed send."""
    from app.models.checklist_approval import ChecklistSend
    from app.models.job import Job

    tid = user.tenant_id
    row = get_settings_row(db, tid)
    if row is None or not row.enabled:
        raise ValueError("Checklist mails are switched off - a Tenant Admin sets them up in Checklist Approval")
    if not pdf:
        raise ValueError("Attach the checklist PDF")
    if not pdf.startswith(b"%PDF"):
        raise ValueError("The checklist must be a PDF file")
    pv = preview(db, tid, job_id=job_id, erp_job_no=erp_job_no)
    facts = pv["facts"]
    if not facts["erp_job_no"]:
        raise ValueError("No ERP job number for this job")
    bad = bad_emails(to or []) + bad_emails(cc or [])
    if bad:
        raise ValueError(f"Not an email address: {', '.join(bad[:3])}")
    to_l = emails(to) if to else pv["to"]
    cc_l = emails(cc) if cc else pv["cc"]
    if not to_l:
        raise ValueError(f"No approval contact for {facts['client'] or 'this client'} - type the email address")
    if to and remember and facts["client"]:
        save_contact(db, tid, client=facts["client"], branch="", stream="", to=to_l,
                     cc=[e for e in cc_l if e not in cc_for(row, facts["branch"])], source="extension", user_id=user.id)
    cfg = _mail_cfg(row)
    now = datetime.now(timezone.utc)
    rec = ChecklistSend(tenant_id=tid, job_id=facts["job_id"], erp_job_no=facts["erp_job_no"], client=facts["client"],
                        branch=facts["branch"], stream=facts["shipment_type"], to_emails=to_l, cc_emails=cc_l,
                        subject=pv["subject"], sent_by_id=user.id, sent_at=now)
    db.add(rec)
    db.flush()
    from app.core.config import get_settings

    folder = Path(get_settings().uploads_dir) / "checklist_sends" / tid
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{rec.id}.pdf"
    path.write_bytes(pdf)
    rec.pdf_path = str(path)
    try:
        rec.message_id = (deliver or _deliver)(cfg, to_l, cc_l, pv["subject"], pv["body"], pdf,
                                 filename or f"Checklist {facts['erp_job_no'].replace('/', '-')}.pdf")
        rec.status = "sent"
    except Exception as exc:  # noqa: BLE001 - kept with the reason, shown to the operator
        rec.status, rec.error = "failed", f"{type(exc).__name__}: {str(exc)[:300]}"
        db.commit()
        raise ValueError(f"The mail could not be sent: {rec.error}")
    if facts["job_id"]:
        job = db.get(Job, facts["job_id"])
        if job is not None and job.checklist_sent_at is None:
            job.checklist_sent_at, job.checklist_sent_by_id = now, user.id
    db.commit()
    return {"id": rec.id, "to": to_l, "cc": cc_l, "subject": rec.subject, "erp_job_no": rec.erp_job_no,
            "job_id": facts["job_id"], "sent_at": now.isoformat()}


TEST_PDF = (b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj 2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj "
            b"3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 300 120]>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF")


def test_mail(db: Session, tenant_id: str, to: str, deliver=None) -> dict:
    """A test of the mailbox and the common mail, with sample job values and a sample PDF."""
    row = get_settings_row(db, tenant_id)
    to_l = emails(to)
    if not to_l:
        raise ValueError("Give an email address for the test")
    cfg = _mail_cfg(row)
    from app.models.tenant import Tenant

    t = db.get(Tenant, tenant_id)
    sample = {"erp_job_no": "MAA/AI/00000/26-27", "client": "Sample Client", "invoice_no": "INV-TEST",
              "bl_no": "BL-TEST", "shipment_type": "Air Import", "branch": "MAA", "operator": "Test", "company": t.name if t else ""}
    st = settings_out(row)
    try:
        (deliver or _deliver)(cfg, to_l, [], "[TEST] " + render(st["subject_template"], sample), render(st["body_template"], sample),
                TEST_PDF, "checklist-test.pdf")
        row.last_test_result = f"OK - sent to {to_l[0]}"
    except Exception as exc:  # noqa: BLE001
        row.last_test_result = f"Failed: {type(exc).__name__}: {str(exc)[:300]}"
    row.last_test_at = datetime.now(timezone.utc)
    db.commit()
    return {"ok": row.last_test_result.startswith("OK"), "result": row.last_test_result}


def sends(db: Session, tenant_id: str, limit: int = 100) -> list[dict]:
    from app.models.checklist_approval import ChecklistSend
    from app.models.user import User

    names = {u.id: (u.full_name or u.email) for u in db.query(User).filter(User.tenant_id == tenant_id).all()}
    rows = db.query(ChecklistSend).filter(ChecklistSend.tenant_id == tenant_id).order_by(ChecklistSend.sent_at.desc()).limit(limit).all()
    return [{"id": r.id, "erp_job_no": r.erp_job_no, "client": r.client, "to": r.to_emails, "cc": r.cc_emails,
             "status": r.status, "error": r.error, "sent_at": r.sent_at.isoformat() if r.sent_at else None,
             "sent_by": names.get(r.sent_by_id or "", ""), "reply_status": r.reply_status} for r in rows]


# ------------------------------------------------------------------ G. the 10-minute report
def report(db: Session, tenant_id: str, date_from: date, date_to: date) -> dict:
    """Jobs that came in (by mail) between the dates: minutes from mail in to the ERP and to the checklist
    sent, per job and per operator; how many made it within TARGET_MIN."""
    from app.core.job_owner import job_facts
    from app.core.operator_todo import erp_no, in_erp_at
    from app.models.job import Job
    from app.models.user import User

    lo = datetime.combine(date_from, datetime.min.time(), tzinfo=IST)
    hi = datetime.combine(date_to + timedelta(days=1), datetime.min.time(), tzinfo=IST)
    names = {u.id: (u.full_name or u.email) for u in db.query(User).filter(User.tenant_id == tenant_id).all()}
    aware = lambda t: t.replace(tzinfo=t.tzinfo or timezone.utc) if t else None  # noqa: E731
    mins = lambda a, b: round((b - a).total_seconds() / 60, 1) if a and b else None  # noqa: E731
    jobs = []
    for j in db.query(Job).filter(Job.tenant_id == tenant_id, Job.created_at >= lo, Job.created_at < hi,
                                  Job.status != "draft").order_by(Job.created_at).limit(3000).all():
        came, erp_at, sent = aware(j.created_at), aware(in_erp_at(j)), aware(j.checklist_sent_at)
        owner = j.assigned_operator_id or j.created_by_id
        jobs.append({"id": j.id, "reference": j.reference, "erp_job_no": erp_no(j), "client": job_facts(db, j)["client"],
                     "owner": names.get(owner or "", "No owner"), "came_in": came.isoformat() if came else None,
                     "to_erp_min": mins(came, erp_at) if erp_no(j) else None, "to_sent_min": mins(came, sent)})

    def summary(rows: list[dict]) -> dict:
        sent = [r["to_sent_min"] for r in rows if r["to_sent_min"] is not None]
        erp = [r["to_erp_min"] for r in rows if r["to_erp_min"] is not None]
        return {"jobs": len(rows), "in_erp": len(erp), "sent": len(sent),
                "median_to_erp_min": round(statistics.median(erp), 1) if erp else None,
                "median_to_sent_min": round(statistics.median(sent), 1) if sent else None,
                "within_target": sum(1 for m in sent if m <= TARGET_MIN),
                "within_target_pct": round(100 * sum(1 for m in sent if m <= TARGET_MIN) / len(sent)) if sent else 0}

    per: dict[str, list[dict]] = {}
    for r in jobs:
        per.setdefault(r["owner"], []).append(r)
    return {"from": date_from.isoformat(), "to": date_to.isoformat(), "target_min": TARGET_MIN, "overall": summary(jobs),
            "by_operator": sorted(({"owner": k, **summary(v)} for k, v in per.items()), key=lambda x: -x["jobs"]),
            "jobs": list(reversed(jobs))[:300]}
