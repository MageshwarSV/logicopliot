"""One shipment, one job: the house bill (HBL / HAWB) a customer's recent jobs already carry.

Two checks, both against the HBL numbers this customer's jobs of the last 30 days actually read
off their documents ("HBL No" - the same field the Jobs list shows as BL No):

1. BEFORE a mail becomes a job (email_puller, next to the subject-BL check in duplicate_bl.py):
   any number in the subject that is already a recent job's HBL holds the mail on Duplicate
   Emails - nothing downloaded, nothing OCR'd. duplicate_bl only reads a number that has a label
   in front of it ("HBL NO:", "HAWB:"); real subjects often have none - "PRE-ALERT //
   SEC138542304", "AIR PRE ALERT - HANR0648930", "AWB- 45N0036704 Shipping Notice ..." - so those
   all went through (production, 14-17 Dec 2026: 44 of 473 jobs were a second job for a
   shipment, 8 of them entered in the ERP twice).

2. AFTER extraction (jobs.run_extraction, next to the content-checksum check): the job's own HBL
   matches another job of the same customer -> "possible_duplicate", the same hold and popup the
   checksum check uses (Approve as a separate shipment / Delete / Hold). A held job is never sent
   to the ERP by Auto ERP. This catches the mails whose subject names no number at all.

Only the HOUSE bill counts. A master bill (MAWB / MBL) is shared by many separate shipments: a
labelled one is skipped, and an air master waybill (airline prefix + 8 digits with its check digit)
is skipped wherever it appears when a house number is there too (see without_masters).
Never across customers: two customers can quote the same carrier reference.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.duplicate_bl import DUPLICATE_WINDOW_DAYS
from app.core.email_bl import _MASTER, normalise_bl

logger = logging.getLogger(__name__)

# The field that holds the house bill on every template (see jobs._hbl_no).
HOUSE_BILL_KEY = "hbl no"
MIN_LEN = 6                       # shorter numbers collide by chance
MAX_LEN = 25

# Statuses that are not a settled job to be a duplicate OF.
_NOT_AN_ORIGINAL = ("possible_duplicate",)

_WORD = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?")


def _label_key(name: str | None) -> str:
    key = re.sub(r"[^a-z ]+", " ", (name or "").lower()).strip()
    return re.sub(r"\s+", " ", key)


def usable(value: str | None) -> str | None:
    """The normalised house bill, or None when it is too short / has no digit to identify a shipment."""
    key = normalise_bl(value)
    if MIN_LEN <= len(key) <= MAX_LEN and any(c.isdigit() for c in key):
        return key
    return None


def is_master_awb(value: str | None) -> bool:
    """An air MASTER waybill number: a 3-digit airline prefix + an 8-digit serial whose last digit is
    the first seven digits mod 7 - the check digit every airline waybill carries ("217-10886573",
    "160 13139033", "23271302475"). Sea master bills have no such shape, so only a label tells them."""
    key = normalise_bl(value)
    return len(key) == 11 and key.isdigit() and int(key[3:10]) % 7 == int(key[10])


def without_masters(keys: set[str]) -> set[str]:
    """`keys` without the air master waybill numbers, when a house number is left. Several houses travel
    under one master (Flex consols, 23 Dec 2026: SEC138542364 and SEC138542369 under 217-10886573;
    Vishay 4915213280 and 4915213281 under 828-57156470), so a shared master never makes them one
    shipment. A shipment that has only a master (a direct AWB) is known by it, so masters alone are kept."""
    houses = {k for k in keys if not is_master_awb(k)}
    return houses if houses else set(keys)


def subject_numbers(subject: str | None) -> set[str]:
    """Every number-like word in a subject that could be a house bill. A number right after a
    master-bill label (MAWB / MBL / MB#) is left out, and so is an unlabelled air master waybill
    when the subject also names a house ("RE: PRE-ALERT // 217-10886573 // SEC138542369")."""
    text = " ".join((subject or "").split())
    out: set[str] = set()
    for m in _WORD.finditer(text):
        if _MASTER.search(text[max(0, m.start() - 24): m.start()]):
            continue
        key = usable(m.group())
        if key:
            out.add(key)
    return without_masters(out)


def job_house_bills(db: Session, job_id: str) -> set[str]:
    """The house bills this job read off its documents. A master waybill some page gave as "HBL No"
    (a freight certificate, a master AWB page) does not count when the job has a house number too."""
    from app.models.job import JobFieldValue

    rows = (db.query(JobFieldValue.label_name, JobFieldValue.corrected_value, JobFieldValue.extracted_value)
            .filter(JobFieldValue.job_id == job_id, func.lower(JobFieldValue.label_name).like("%hbl%"))
            .all())
    out: set[str] = set()
    for label, corrected, extracted in rows:
        if _label_key(label) != HOUSE_BILL_KEY:
            continue
        key = usable(corrected if corrected not in (None, "") else extracted)
        if key:
            out.add(key)
    return without_masters(out)


def _jobs_with(db: Session, tenant_id: str, bills: set[str], *, exclude_job_id: str | None = None,
               days: int = DUPLICATE_WINDOW_DAYS, now: datetime | None = None) -> dict[str, set[str]]:
    """{job_id: the bills it shares} - this customer's jobs of the window that carry any of `bills`."""
    from app.models.job import Job, JobFieldValue

    if not bills or not tenant_id:
        return {}
    cutoff = (now or datetime.now(timezone.utc)) - timedelta(days=days)
    q = (db.query(Job.id, JobFieldValue.label_name, JobFieldValue.corrected_value, JobFieldValue.extracted_value)
         .join(JobFieldValue, JobFieldValue.job_id == Job.id)
         .filter(Job.tenant_id == tenant_id, Job.created_at >= cutoff,
                 Job.status.notin_(_NOT_AN_ORIGINAL),
                 func.lower(JobFieldValue.label_name).like("%hbl%")))
    if exclude_job_id:
        q = q.filter(Job.id != exclude_job_id)
    per_job: dict[str, set[str]] = {}
    for job_id, label, corrected, extracted in q.all():
        if _label_key(label) != HOUSE_BILL_KEY:
            continue
        key = usable(corrected if corrected not in (None, "") else extracted)
        if key:
            per_job.setdefault(job_id, set()).add(key)
    # Each job by its own house bills - a master it also read is not what identifies it.
    found: dict[str, set[str]] = {}
    for job_id, keys in per_job.items():
        shared = without_masters(keys) & bills
        if shared:
            found[job_id] = shared
    return found


def job_for_subject(db: Session, tenant_id: str | None, subject: str | None):
    """(the earliest recent job of this customer whose HBL is named in the subject, that HBL), or (None, None)."""
    return job_for_bills(db, tenant_id, subject_numbers(subject), skip_empty=True)


def job_for_split_shipment(db: Session, tenant_id: str | None, hawb: str | None, message_id: str | None):
    """(the earliest recent job of this customer that already has this split shipment's OWN house
    bill, that HBL), or (None, None).

    A pre-alert covering several shipments is split into one mail per shipment
    (prealert_shipments.split_message). Each of those is checked for its own HAWB only - never for
    the other numbers in the subject, so the sister shipments of the same pre-alert never hold each
    other. The job this very split mail already made (a retry) is not counted as an original.
    Production, 18 Dec 2026: the DHL original of a pre-alert 4S had forwarded an hour earlier was
    split into the same 13 shipments and all 13 were read and billed again."""
    from app.models.email_seen import EmailSeen

    key = usable(hawb)
    if not key:
        return None, None
    own = set()
    if message_id:
        own = {r[0] for r in db.query(EmailSeen.job_id)
               .filter(EmailSeen.message_id == message_id, EmailSeen.job_id.isnot(None)).all()}
    return job_for_bills(db, tenant_id, {key}, exclude_job_ids=own)


def job_for_bills(db: Session, tenant_id: str | None, bills: set[str], *, exclude_job_ids=(),
                  skip_empty: bool = False):
    """(the earliest recent job of this customer carrying any of `bills`, that HBL), or (None, None).

    skip_empty: an untouched job holding no document but the waybill Cargora wrote from a mail's
    text (see holds_no_documents) is not counted - a mail naming its number may be the real
    pre-alert, with the invoice (19 Dec 2026: AWB 8733123722, 8033684584)."""
    from app.models.job import Job

    numbers = set(bills or ())
    if not tenant_id or not numbers:
        return None, None
    try:
        found = _jobs_with(db, tenant_id, numbers)
        for job_id in exclude_job_ids or ():
            found.pop(job_id, None)
        if skip_empty and found:
            for o in db.query(Job).filter(Job.id.in_(list(found))).all():
                if _untouched(o) and holds_no_documents(db, o.id):
                    found.pop(o.id, None)
    except Exception:  # noqa: BLE001 - never stop the mail over this check
        logger.exception("house-bill subject check failed")
        db.rollback()
        return None, None
    if not found:
        return None, None
    job = (db.query(Job).filter(Job.id.in_(list(found))).order_by(Job.created_at.asc()).first())
    return (job, sorted(found[job.id])[0]) if job is not None else (None, None)


# The file name of the Air Waybill Cargora writes from a pre-alert's own text
# (prealert_shipments.awb_filename).
_GENERATED_WAYBILL = re.compile(r"^AWB_[A-Za-z0-9]+\.pdf$")


def holds_no_documents(db: Session, job_id: str) -> bool:
    """True when the only document the job holds is the waybill Cargora wrote from a mail's text -
    nothing that arrived with the mail. Such a job is never the original of a job that has them."""
    from app.models.job import JobDocument

    names = [n or "" for (n,) in db.query(JobDocument.original_name)
             .filter(JobDocument.job_id == job_id, JobDocument.page_count > 0).all()]
    return bool(names) and all(_GENERATED_WAYBILL.match(n) for n in names)


def _has_mail_documents(db: Session, job_id: str) -> bool:
    """The job holds at least one document that arrived with its mail (not a generated waybill)."""
    from app.models.job import JobDocument

    return any(not _GENERATED_WAYBILL.match(n or "") for (n,) in db.query(JobDocument.original_name)
               .filter(JobDocument.job_id == job_id, JobDocument.page_count > 0).all())


def _hold_as_duplicates(db: Session, held: list, original, found: dict) -> None:
    """Put `held` on hold as possible duplicates of `original` - Cargora's mistake, not billed."""
    from app.core.billing import set_duplicate_pages

    for o in held:
        o.status = "possible_duplicate"
        o.duplicate_of_job_id = original.id
        set_duplicate_pages(db, o.id, True)
        logger.info("job %s: held as a possible duplicate of %s (same house bill %s)",
                    o.reference, original.reference, ", ".join(sorted(found[o.id])))
    db.flush()                  # committed with the original's own result by the caller


def _untouched(job) -> bool:
    """Nobody has worked on it and it is not in the ERP - safe to put on hold instead."""
    return (job.status == "extracted" and not job.erp_submitted_at and not job.erp_first_submitted_at
            and not job.auto_erp_submitted and not job.review_started_at and not job.completed_at
            and not job.checklist_sent_at and not job.validation_approved)


_PACKAGES = re.compile(r"^(?:package[_ ]count|no of packages|total packages)$", re.IGNORECASE)
_WEIGHT = re.compile(r"^gross[_ ](?:wt|weight)$", re.IGNORECASE)


def _number(value: str | None) -> float | None:
    m = re.search(r"\d[\d,]*(?:\.\d+)?", value or "")
    return round(float(m.group().replace(",", "")), 1) if m else None


def _in_erp_register(db: Session, job, first_mail_at: datetime | None = None) -> str | None:
    """The ERP job that already is this shipment - also one entered there by hand - or None.

    By the house bill or an invoice number; and, since most ERP jobs carry no house bill and one with
    several invoices only says "Various", by the number of packages and the gross weight on an ERP job no
    Cargora job made, dated from the day of the first mail on (31 Dec 2026: HEL0174769, 7 invoices, 4 PKG
    778 KGS, was entered by hand as MAA/AI/39996)."""
    from app.models.erp_job_register import ErpJobRegister
    from app.models.job import JobFieldValue

    known = job_house_bills(db, job.id) | _job_values(db, job.id, _INVOICE_KEYS)
    packages, weights = set(), set()
    for label, corrected, extracted in (
            db.query(JobFieldValue.label_name, JobFieldValue.corrected_value, JobFieldValue.extracted_value)
            .filter(JobFieldValue.job_id == job.id, JobFieldValue.row_index.is_(None)).all()):
        n = _number(corrected if corrected not in (None, "") else extracted)
        if n and _PACKAGES.match(label or ""):
            packages.add(n)
        elif n and _WEIGHT.match(label or ""):
            weights.add(n)
    since = (datetime.now(timezone.utc) - timedelta(days=ERP_WINDOW_DAYS)).date()
    first_day = (first_mail_at or job.created_at or datetime.now(timezone.utc)).date()
    for r in (db.query(ErpJobRegister.erp_job_no, ErpJobRegister.hbl_no, ErpJobRegister.mbl_no,
                       ErpJobRegister.invoice_no, ErpJobRegister.no_of_packages, ErpJobRegister.gross_wt,
                       ErpJobRegister.cargora_job_id, ErpJobRegister.job_date)
              .filter(ErpJobRegister.tenant_id == job.tenant_id, ErpJobRegister.job_date >= since).all()):
        if any(normalise_bl(part) in known for value in (r.hbl_no, r.mbl_no, r.invoice_no)
               for part in re.split(r"[,;\s]+", value or "") if part):
            return r.erp_job_no
        if (r.cargora_job_id is None and r.job_date >= first_day and _number(r.no_of_packages) in packages
                and _number(r.gross_wt) in weights):
            return r.erp_job_no
    return None


def _mandatory_missing(db: Session, job) -> set[str]:
    """The kinds of mandatory document (template setting "required") this job has no file for."""
    from app.models.job import JobDocument
    from app.models.template_document import TemplateDocument

    have = {d for (d,) in db.query(JobDocument.template_document_id)
            .filter(JobDocument.job_id == job.id, JobDocument.file_path.isnot(None)).all()}
    return {kind for did, kind in db.query(TemplateDocument.id, TemplateDocument.doc_type)
            .filter(TemplateDocument.group_id == job.group_id, TemplateDocument.is_required.is_(True)).all()
            if did not in have}


def waits_for_papers(db: Session, job) -> set[str]:
    """The mandatory documents this job still waits for - empty when it waits for none, when somebody
    worked on it, or when the ERP already has the shipment (4S entered it by hand: a second job would
    enter it twice)."""
    if not _untouched(job):
        return set()
    missing = _mandatory_missing(db, job)
    return missing if missing and not _in_erp_register(db, job) else set()


# The ERP Job Register is read about four times a day, so an ERP job entered by hand can be missing in it.
HAND_ENTRY_HOURS = 2


def may_be_entered_by_hand(db: Session, job) -> str | None:
    """Why a job that took the place of one still waiting for its papers is not entered in the ERP by
    itself, or None: the first mail came hours before, so somebody may have entered the shipment by hand."""
    from app.models.job import Job

    for first in (db.query(Job).filter(Job.tenant_id == job.tenant_id, Job.duplicate_of_job_id == job.id,
                                       Job.created_at < job.created_at).order_by(Job.created_at).all()):
        if job.created_at - first.created_at > timedelta(hours=HAND_ENTRY_HOURS) and _mandatory_missing(db, first):
            return (f"the first mail for this shipment ({first.reference}) came without "
                    f"{', '.join(sorted(_mandatory_missing(db, first)))}, and this one hours later. It may have been "
                    f"entered in the ERP by hand by now - check there first, then submit.")
    return None


def mail_brings_the_invoice(db: Session, job, msg) -> bool:
    """`msg` names a shipment `job` already has, but the job still waits for its invoice and this mail
    carries a file its sender named as one: it is read, not held on Duplicate Emails (18-31 Dec 2026:
    AWB 6396094057, 9898663600, RAF0738345). Its job then takes the place of the first one, or is held
    like any other copy when the file was no invoice after all (same_house_bill). Never raises."""
    from app.core.mail_intake import named_invoices

    try:
        if job is None or "Invoice" not in waits_for_papers(db, job):
            return False
        from app.core.email_puller import _decode

        return bool(named_invoices([_decode(p.get_filename()) for p in msg.walk() if p.get_filename()]))
    except Exception:  # noqa: BLE001 - held for a person to decide, as before
        logger.exception("could not check whether a mail brings the missing invoice")
        db.rollback()
        return False


def same_house_bill(db: Session, job):
    """The job `job` duplicates by house bill, or None. Called at the end of extraction.

    Earlier-made job with the same HBL -> that one is the original. When the only match was made
    LATER (two copies read at the same time, the later one finished first) and nobody has touched
    it yet, the later one is put on hold instead, so the first mail keeps the job either way.
    A job a person already approved as separate (duplicate_of_job_id set) or re-read is skipped.
    """
    from app.models.job import Job

    if job.duplicate_of_job_id or getattr(job, "extraction_is_rerun", False) or job.erp_first_submitted_at:
        return None
    bills = job_house_bills(db, job.id)
    if not bills:
        return None
    found = _jobs_with(db, job.tenant_id, bills, exclude_job_id=job.id)
    if not found:
        return None
    others = db.query(Job).filter(Job.id.in_(list(found))).order_by(Job.created_at.asc()).all()
    created = job.created_at
    earlier = [o for o in others if created is None or o.created_at is None or o.created_at <= created]
    if earlier and all(_untouched(o) and holds_no_documents(db, o.id) for o in earlier) \
            and _has_mail_documents(db, job.id):
        # Every earlier job holds only a waybill written from a mail's text (a reply, a charges
        # notice) and nobody worked on it; this one brought the documents, so it is the shipment
        # and the empty ones go on hold instead (19 Dec 2026: JOB-ABB4E0 held for JOB-EA4E34).
        _hold_as_duplicates(db, earlier, job, found)
        earlier = []
        others = [o for o in others if o.status != "possible_duplicate"]
    if (earlier and not _mandatory_missing(db, job) and all(waits_for_papers(db, o) for o in earlier)
            and not _in_erp_register(db, job, earlier[0].created_at)):
        # Every earlier job still waits for a mandatory document and this one has them all: this is
        # the shipment, and the unfinished ones go on hold (31 Dec 2026: HEL0174769 - the agent's
        # pre-alert came without the invoice, 4S sent the 7 invoices the next day, and that job was
        # put away as a copy of the unfinished one).
        _hold_as_duplicates(db, earlier, job, found)
        earlier = []
        others = [o for o in others if o.status != "possible_duplicate"]
    if earlier:
        return earlier[0]
    later = others
    if not later:
        return None
    if all(_untouched(o) for o in later):
        complete = [o for o in later if not _mandatory_missing(db, o)]
        if complete and _mandatory_missing(db, job):
            return complete[0]          # the later mail brought every document, this one did not
        _hold_as_duplicates(db, later, job, found)
        return None
    return later[0]


# --------------------------------------------------------------------------------------------- #
# The last gate: right before a job is entered into the ERP (jobs._run_gk2_submission - the one
# function every route into the ERP ends in: Final Approve, Auto ERP, IRN signing, retries,
# restart/stuck resume). Reads the job's values AT THAT MOMENT, operator corrections included,
# so a house bill typed in after extraction, or a duplicate approved as "separate" by mistake,
# is still caught. The job is not entered; it fails with the reason, and is never auto-retried
# (failure code duplicate_shipment).
# --------------------------------------------------------------------------------------------- #
ERP_WINDOW_DAYS = 60
# Put in Job.accepted_verifications by allow_same_house_bill() when a Tenant Admin confirms a
# real separate shipment that shares a house bill (rare: one HAWB entered as two BEs).
ALLOW_TAG = "same_house_bill_ok"
# A Super Admin re-entering a job that is ALREADY in the ERP on purpose (never from the screen).
ALLOW_REENTER_TAG = "reenter_erp_ok"

_MASTER_KEYS = {"mawb number", "mawb no", "mbl no", "mbl number"}
_INVOICE_KEYS = {"invoice no", "invoice number"}
# A gk2_status of a job that is being entered or was entered.
_IN_ERP_GK2 = ("preparing_erp", "entering_erp", "submitted")


def _job_values(db: Session, job_id: str, keys: set[str], min_len: int = MIN_LEN) -> set[str]:
    """Normalised values of these fields. Invoice numbers are short ("INV-77"), so they pass a
    lower min_len - they only ever count together with a matching master bill."""
    from app.models.job import JobFieldValue

    out: set[str] = set()
    for label, corrected, extracted in (
            db.query(JobFieldValue.label_name, JobFieldValue.corrected_value, JobFieldValue.extracted_value)
            .filter(JobFieldValue.job_id == job_id).all()):
        if _label_key(label) in keys:
            key = normalise_bl(corrected if corrected not in (None, "") else extracted)
            if min_len <= len(key) <= MAX_LEN and any(c.isdigit() for c in key):
                out.add(key)
    return out


def _in_erp(other, job) -> bool:
    """`other` is in the ERP, or is on its way there ahead of `job`."""
    if other.status == "possible_duplicate":
        return False
    if (other.erp_status or "") in ("already_submitted",):
        return False                    # itself a copy the ERP already had - not an original
    if other.status == "completed" or (other.erp_status or "") == "ok":
        return True
    if (other.gk2_status or "") in _IN_ERP_GK2:
        # Two copies approved together: the earlier-made job goes, the later one is stopped.
        return (other.created_at or job.created_at) <= (job.created_at or other.created_at) and other.id != job.id
    return False


def same_shipment_in_erp(db: Session, job):
    """(the job of this customer already in the ERP for the same shipment, why) or (None, "").

    Same shipment = the same house bill; for a job with no house bill, the same master bill
    (MAWB / MBL) AND a shared invoice number. Never across customers; the last 60 days."""
    from app.models.job import Job

    if ALLOW_TAG in (job.accepted_verifications or []):
        return None, ""
    cutoff = datetime.now(timezone.utc) - timedelta(days=ERP_WINDOW_DAYS)

    bills = job_house_bills(db, job.id)
    if bills:
        found = _jobs_with(db, job.tenant_id, bills, exclude_job_id=job.id, days=ERP_WINDOW_DAYS)
        for other in db.query(Job).filter(Job.id.in_(list(found))).order_by(Job.created_at.asc()).all():
            if _in_erp(other, job):
                return other, f"house bill {', '.join(sorted(found[other.id]))}"
        return None, ""

    masters = _job_values(db, job.id, _MASTER_KEYS)
    invoices = _job_values(db, job.id, _INVOICE_KEYS, min_len=3)
    if not masters or not invoices:
        return None, ""
    from app.models.job import JobFieldValue

    cands = {jid for (jid,) in db.query(JobFieldValue.job_id).join(Job, Job.id == JobFieldValue.job_id)
             .filter(Job.tenant_id == job.tenant_id, Job.id != job.id, Job.created_at >= cutoff,
                     func.lower(JobFieldValue.label_name).in_(list(_MASTER_KEYS))).distinct().all()}
    for other in db.query(Job).filter(Job.id.in_(list(cands))).order_by(Job.created_at.asc()).all() if cands else []:
        if not _in_erp(other, job):
            continue
        m = masters & _job_values(db, other.id, _MASTER_KEYS)
        i = invoices & _job_values(db, other.id, _INVOICE_KEYS, min_len=3)
        if m and i:
            return other, f"master bill {sorted(m)[0]} and invoice {sorted(i)[0]}"
    return None, ""


def erp_block_reason(db: Session, job) -> str | None:
    """The reason this job must not be entered into the ERP, or None. Never raises."""
    from app.core.erp_resubmit import marked as _resubmit_marked

    if _resubmit_marked(job):
        # Resubmit pressed: this run goes INTO the job's own ERP job (app/core/erp_resubmit.py),
        # it does not make a second one - the duplicate checks are about exactly that.
        return None
    try:
        num = erp_job_number(db, job)
        if num and ALLOW_REENTER_TAG not in (job.accepted_verifications or []):
            return (f"Same shipment already in the ERP: this job is already there as {num}. "
                    "It was not entered again, so the ERP does not get it twice.")
        other, why = same_shipment_in_erp(db, job)
    except Exception:  # noqa: BLE001 - a broken check must not stop every ERP entry
        logger.exception("job %s: same-shipment ERP check failed", getattr(job, "reference", "?"))
        db.rollback()
        return None
    if other is None:
        return None
    return (f"Same shipment already in the ERP: {why} is already on job {other.reference}. "
            "This job was not entered, so the ERP does not get it twice. Delete this job - or, if it "
            "really is a separate shipment, a Tenant Admin can allow it.")


def allow_same_house_bill(job) -> None:
    """A Tenant Admin confirmed this job is a separate shipment despite the shared bill."""
    tags = list(job.accepted_verifications or [])
    if ALLOW_TAG not in tags:
        tags.append(ALLOW_TAG)
    job.accepted_verifications = tags


# --------------------------------------------------------------------------------------------- #
# The job ITSELF already in the ERP. Prod 16-17 Dec 2026: MAA/AI/38302 and MAA/AI/38273 were
# completed in the ERP, then "Re-run extraction" put them back in review, and 38273 was started
# into the ERP a second time from the Entry Browser (stopped by hand after 35 s).
# --------------------------------------------------------------------------------------------- #
_PLACEHOLDER = re.compile(r"JOB-[0-9A-F]{6}")


def erp_job_number(db: Session, job) -> str | None:
    """The ERP job number this job already has in the ERP, or None.

    Read back off the ERP (erp_captured ERP_Job_No), or the ERP Job Register's link to this job,
    or - a job that finished an ERP entry and whose reference was renamed to the ERP's number."""
    cap = (job.erp_captured or {}).get("ERP_Job_No") if isinstance(job.erp_captured, dict) else None
    val = str((cap.get("value") if isinstance(cap, dict) else cap) or "").strip()
    if "/" in val:
        return val
    try:
        from app.models.erp_job_register import ErpJobRegister

        reg = (db.query(ErpJobRegister.erp_job_no)
               .filter(ErpJobRegister.tenant_id == job.tenant_id, ErpJobRegister.cargora_job_id == job.id)
               .first())
        if reg and reg[0]:
            return reg[0]
    except Exception:  # noqa: BLE001
        db.rollback()
    ref = (job.reference or "").strip()
    if job.completed_at and job.erp_first_submitted_at and ref and not _PLACEHOLDER.fullmatch(ref):
        return ref
    return None


def reread_block_reason(db: Session, job) -> str | None:
    """Why this job must not be read again (its documents re-extracted), or None."""
    num = erp_job_number(db, job)
    if not num:
        return None
    return (f"Already in the ERP as {num}. It cannot be read again - a re-read would put it back "
            "in review as if it were not entered. Correct anything still needed in the ERP itself.")
