"""Shipment check for Mail intake (one switch per customer mailbox: off / watch / on, off by default).

The AWB / HAWB numbers in a mail's subject are compared with what Cargora already has for the customer:

  * a recent job (last 30 days) whose house bill ("HBL No", as duplicate_hbl reads it) is that number, or
  * a mail forwarded to Cargora from any of the customer's mailboxes in the last 30 days that named it.

Two uses, while the mail is decided (mail_intake.check_source):

  1. A mail a rule would forward that names a number Cargora already has is a reminder, an update or a
     second copy of the same pre-alert, not a new shipment. On: it is held ("Same shipment") and not
     copied. Watch: it is forwarded as before and the log says it would be held. This catches what the
     thread check cannot: the same pre-alert sent twice in different threads, or to two mailboxes - before
     the first copy has become a job with its house bill read.
  2. A mail NO rule took that is about a shipment (AWB / HAWB / B/L / pre-alert / arrival / landing / cargo in
     the subject) and names numbers Cargora has never seen, from outside the customer (not its own staff, not
     Cargora), is flagged as a **possible missed pre-alert** - once per number - a same-day warning, without an ERP
     export, that a rule is missing (Gap check, 17-19 Dec 2026: DHL "Landing" / "CARGO DHL AWB" mails).

Numbers: every number-like word of the subject that duplicate_hbl would read as a house bill (6-25 letters
and digits with a digit, not after a MAWB / MBL label, and not an unlabelled air master waybill when the subject
names a house too - 23 Dec 2026: the second Flex house under 217-10886573 / 160-13139033 was held because the
first house's mail had named the same master) - except dates (17-12-2026, 20261217, and with the
month's name: 22DEC26, 21DEC2026, 22-Dec-26), which different shipments share. A date read as a number held
four real pre-alerts as "repeat" on 22 Dec 2026 ("ETD (22-Dec-26 ...)" -> "22DEC26").

A number already forwarded on mails of DIFFERENT shipments - two forwarded mails that share it and no other
number - is the agent's own reference, not a shipment, and never holds a mail as "already forwarded" (29 Dec
2026: every Kuehne + Nagel export subject ends "(PM11-217754)"; read as "PM11217754" it held each new K+N
pre-alert as the same shipment as the first one, 20-29 Dec). A real repeat still shares its TN / SB / HAWB.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

MODES = ("off", "watch", "on")
DAYS = 30
FLAG_HELD = "same_number"           # held (On) - a number Cargora already has
FLAG_WOULD_HOLD = "would_hold"      # Watch: would have been held
FLAG_NEW = "new_number"             # skipped, but names a number Cargora has never seen

# A skipped mail is flagged only when its subject also says it is about a shipment - without this, booking,
# invoice, PO and ticket numbers in everyday threads flag ~340 mails a day at 4S (19 Dec 2026 trial).
_SHIPMENT_WORDS = re.compile(r"\b(?:H?AWB|HBL|MBL|B\s*/\s*L|PRE[\s_-]?ALERT|PRE[\s_-]?ADVICE|ARRIVAL|LANDING|CARGO|"
                             r"CONSIGNMENT|AIR\s*WAY\s*BILL|BILL\s+OF\s+LADING)\b", re.IGNORECASE)
_WORD = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9./-]*[A-Za-z0-9])?")
_SEP_DATE = re.compile(r"^\d{1,4}[./-]\d{1,2}[./-]\d{1,4}$")
_MONTH = (r"(?:JAN(?:UARY)?|FEB(?:RUARY)?|MAR(?:CH)?|APR(?:IL)?|MAY|JUNE?|JULY?|AUG(?:UST)?|SEPT?(?:EMBER)?|"
          r"OCT(?:OBER)?|NOV(?:EMBER)?|DEC(?:EMBER)?)")
# 22DEC26, 21DEC2026, 22-Dec-26, 22.DEC.2026, 22DECEMBER2026, DEC22, DEC-22-2026 (month first: the year only
# after a separator, so a bill like MAR123456 stays a number)
_NAMED_DATE = re.compile(r"^(?:\d{1,2}[./-]?" + _MONTH + r"(?:[./-]?(?:\d{2}|\d{4}))?"
                         r"|" + _MONTH + r"[./-]?\d{1,2}(?:[./-](?:\d{2}|\d{4}))?)$", re.IGNORECASE)


def _is_date(raw: str) -> bool:
    if _SEP_DATE.match(raw):
        return True
    m = _NAMED_DATE.match(raw)
    if m:
        day = re.match(r"\d{1,2}", raw) or re.search(r"(?<=[A-Za-z./-])\d{1,2}", raw)
        if day and 1 <= int(day.group()) <= 31:
            return True
    digits = re.sub(r"\D", "", raw)
    if len(digits) == 8 and digits == raw:
        for fmt in ("%Y%m%d", "%d%m%Y"):
            try:
                d = datetime.strptime(digits, fmt).date()
                if 2000 <= d.year <= 2100:
                    return True
            except ValueError:
                pass
    return False


def about_a_shipment(subject: str | None) -> bool:
    return bool(_SHIPMENT_WORDS.search(subject or ""))


def numbers(subject: str | None) -> set[str]:
    """The shipment numbers a subject names, normalised (see the module docstring)."""
    from app.core.duplicate_hbl import usable, without_masters
    from app.core.email_bl import _MASTER

    text = " ".join((subject or "").split())
    out: set[str] = set()
    for m in _WORD.finditer(text):
        raw = m.group().strip("./-")
        if _is_date(raw) or _MASTER.search(text[max(0, m.start() - 24): m.start()]):
            continue
        for part in ([raw] if "/" not in raw else raw.split("/")):
            key = usable(part)
            if key and not _is_date(part):
                out.add(key)
    return without_masters(out)


class Known:
    """What Cargora already has for one customer, read once per check: the house bills of its jobs of the last
    30 days, and the numbers its mailboxes forwarded in the last 30 days."""

    def __init__(self, db: Session, tenant_id: str, now: datetime | None = None):
        from sqlalchemy import func

        from app.core.duplicate_hbl import HOUSE_BILL_KEY, _label_key, usable, without_masters
        from app.models.job import Job, JobFieldValue
        from app.models.mail_intake import MailIntakeLog, MailIntakeSource

        since = (now or datetime.now(timezone.utc)) - timedelta(days=DAYS)
        self.jobs: dict[str, str] = {}
        q = (db.query(Job.reference, JobFieldValue.label_name, JobFieldValue.corrected_value, JobFieldValue.extracted_value)
             .join(JobFieldValue, JobFieldValue.job_id == Job.id)
             .filter(Job.tenant_id == tenant_id, Job.created_at >= since, Job.status.notin_(("possible_duplicate", "draft")),
                     JobFieldValue.row_index.is_(None), func.lower(JobFieldValue.label_name).like("%hbl%"))
             .order_by(Job.created_at))
        per_job: dict[str, set[str]] = {}
        for ref, label, corrected, extracted in q.all():
            if _label_key(label) == HOUSE_BILL_KEY:
                key = usable(corrected if corrected not in (None, "") else extracted)
                if key:
                    per_job.setdefault(ref, set()).add(key)
        for ref, keys in per_job.items():           # oldest job first (the query's order)
            for key in without_masters(keys):       # a job by its house bill, not a master it also read
                self.jobs.setdefault(key, ref)
        # Forwarded mails count only when they made a job, or the email puller has not read them yet: an agent's
        # first "Pre-Alert Notification" often carries no documents (no job), and the next mail with the
        # documents must still go through.
        from app.models.email_seen import EmailSeen

        self.sent: dict[str, tuple[str, str]] = {}
        rows = (db.query(MailIntakeLog.message_id, MailIntakeLog.subject, MailIntakeLog.created_at, MailIntakeSource.email)
                .join(MailIntakeSource, MailIntakeSource.id == MailIntakeLog.source_id)
                .filter(MailIntakeLog.tenant_id == tenant_id, MailIntakeLog.decision == "forwarded",
                        MailIntakeLog.created_at >= since).order_by(MailIntakeLog.created_at).all())
        ids = [r[0] for r in rows if r[0]]
        no_job: dict[str, str] = {}
        for i in range(0, len(ids), 500):
            no_job.update({m: verdict for m, verdict, job in
                           db.query(EmailSeen.message_id, EmailSeen.verdict, EmailSeen.job_id)
                           .filter(EmailSeen.message_id.in_(ids[i:i + 500])) if not job})
        # number -> why the forwarded mail that named it made no job ("no_documents" ...)
        self.made_no_job: dict[str, str] = {}
        # number -> the other numbers of each forwarded mail that named it; shared = seen on different shipments
        self._with: dict[str, list[frozenset]] = {}
        self.shared: set[str] = set()
        for mid, subject, at, email in rows:
            nums = numbers(subject)
            self._note(nums)                         # every forwarded mail shows which shipments a number sits on
            if mid in no_job:
                self.made_no_job.update(dict.fromkeys(nums, no_job[mid]))
                continue
            for n in nums:
                self.sent.setdefault(n, (email, at.isoformat() if at else ""))
        # numbers already flagged as a possible missed pre-alert: each is flagged once, not on every reply
        self.flagged: set[str] = set()
        for (subject,) in db.query(MailIntakeLog.subject).filter(MailIntakeLog.tenant_id == tenant_id,
                                                                 MailIntakeLog.flag == FLAG_NEW,
                                                                 MailIntakeLog.created_at >= since):
            self.flagged |= numbers(subject)

    def read_as_job(self, db: Session, tenant_id: str, nums: set[str]) -> str | None:
        """The job a mail naming one of these numbers became, however it reached Cargora - also one a person
        forwarded by hand, which no log of this mailbox knows. An agent's reference (`shared`) is no shipment."""
        from app.models.email_seen import EmailSeen
        from app.models.job import Job

        if not hasattr(self, "_read"):
            self._read: dict[str, str] = {}
            since = datetime.now(timezone.utc) - timedelta(days=DAYS)
            for subject, ref in (db.query(EmailSeen.subject, Job.reference).join(Job, Job.id == EmailSeen.job_id)
                                 .filter(Job.tenant_id == tenant_id, EmailSeen.created_at >= since)):
                for n in numbers(subject):
                    self._read.setdefault(n, ref)
        return next((self._read[n] for n in sorted(nums - self.shared) if n in self._read), None)

    def entered_in_erp(self, db: Session, tenant_id: str, nums: set[str]) -> str | None:
        """The ERP job whose invoice number is one of these - a shipment a person already typed in by hand."""
        from app.models.erp_job_register import ErpJobRegister

        if not hasattr(self, "_erp"):
            self._erp: dict[str, str] = {}
            since = (datetime.now(timezone.utc) - timedelta(days=DAYS)).date()
            for invoices, job_no in (db.query(ErpJobRegister.invoice_no, ErpJobRegister.erp_job_no)
                                     .filter(ErpJobRegister.tenant_id == tenant_id, ErpJobRegister.job_date >= since,
                                             ErpJobRegister.invoice_no.isnot(None))):
                for n in numbers(invoices):
                    self._erp.setdefault(n, job_no)
        return next((self._erp[n] for n in sorted(nums) if n in self._erp), None)

    def find(self, nums: set[str]) -> str | None:
        """Why one of these numbers is already in Cargora, in words - or None."""
        for n in sorted(nums):
            if n in self.jobs:
                return f"{n} is already job {self.jobs[n]}"
        for n in sorted(nums):
            if n in self.sent and n not in self.shared:
                email, at = self.sent[n]
                return f"{n} was already forwarded from {email}" + (f" ({at[:16].replace('T', ' ')} UTC)" if at else "")
        return None

    def possible_miss(self, nums: set[str], subject: str) -> bool:
        """A skipped mail about a shipment whose numbers Cargora has never seen nor flagged. Flags them."""
        new = {n for n in nums if n not in self.jobs and n not in self.sent and n not in self.flagged}
        if not new or new != nums or not about_a_shipment(subject):
            return False
        self.flagged |= new
        return True

    def _note(self, nums: set[str]) -> None:
        """Remember which other numbers each number came with; one that came on two mails sharing nothing else
        sits on different shipments (an agent's reference like K+N's PM11-217754) - shared."""
        for n in nums:
            others = frozenset(nums - {n})
            seen = self._with.setdefault(n, [])
            if others and n not in self.shared and any(p and not (p & others) for p in seen):
                self.shared.add(n)
            seen.append(others)

    def add(self, subject: str, email: str) -> None:
        stamp = datetime.now(timezone.utc).isoformat()
        nums = numbers(subject)
        self._note(nums)
        for n in nums:
            self.sent.setdefault(n, (email, stamp))


def outside(sender: str, source_email: str, own: set[str]) -> bool:
    """From outside the customer: not its own staff (the mailbox's domain) and not a Cargora mailbox."""
    s = (sender or "").strip().lower()
    dom = (source_email or "").rsplit("@", 1)[-1].lower()
    return bool(s) and s not in own and not (dom and s.endswith("@" + dom))
