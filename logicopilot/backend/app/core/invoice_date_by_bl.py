"""An import invoice's date that can be read two ways - 10/12/2026 - is settled by the bill of lading.

document_dates.settle_day_month judges by the day the job came in and believes anything up to 90 days old, so
10 December read as 12 October stays: nine Taiyo Yuden invoices of MAA/SI/04635 (28 Dec 2026, shipped 24 Dec)
went into the ERP that way. The house bill's date is known once the whole job is read, and an invoice is dated
days before it, not months.

The date is turned round only when ALL of these hold:
  - day and month are both 12 or less, and nobody corrected it;
  - the house bill's own date can only be read one way (or its other reading cannot belong to this job);
  - as read, the invoice is more than FAR days older than the bill (or dated after it), and turned round it is
    at most NEAR days older;
  - the page does not prove the date as read: written out ("12 Nov 2026", 2026-11-12), carried in the invoice
    number, or shown by the other dates on the page.
The last one comes first in importance: MAA/SI/04363's invoices really are of 12 November, 33 days before the
bill, and say so.

Measured on production's import jobs of 22 Nov - 29 Dec 2026 (read only): 138 dates turned round. The supplier's
other invoices show how it prints dates for 101 of them - 101 right, 0 wrong; an operator had made the same change on
3; nothing to compare the other 34 with. A sea invoice is genuinely over 30 days older than
the bill far more often than an air one (14% against 1%), so sea has the wider FAR. A changed date is marked "to check".
"""
from __future__ import annotations

import logging
import re
from datetime import date, timedelta

from sqlalchemy.orm import Session

from app.core.document_dates import (
    AHEAD_DAYS, _INVOICE_DATE_LABELS, _label_key, _number_starts_with, _parse, own_number, received_day,
)
from app.core.invoice_number_check import SOURCE

logger = logging.getLogger(__name__)

NEAR = 21                                       # turned round, at most this many days before the bill
FAR = {"Air Import": 30, "Sea Import": 45}      # as read, more than this many days before the bill
AFTER = 2                                       # an invoice dated a day or two after the bill is normal
BILL_BACK = 45                                  # a bill is never this much older than its job
_BILL_LABELS = frozenset({"hbl date", "hawb date"})
_MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()
_NUMERIC = re.compile(r"(?<![\d./-])(\d{1,2})[./-](\d{1,2})[./-](?:20)?\d{2}(?!\d)")


def is_invoice_date(label: str | None) -> bool:
    return _label_key(label) in _INVOICE_DATE_LABELS


def turned(day: date) -> date | None:
    """The same numbers read the other way round; None when there is only one way."""
    if day.day > 12 or day.day == day.month:
        return None
    return date(day.year, day.day, day.month)


def bill_day(values: list[str | None], received: date | None) -> date | None:
    """The day the house bill was issued, None unless it is one day and certain."""
    days = {p[0] for p in (_parse((v or "").strip()) for v in values) if p}
    if len(days) != 1:
        return None
    day = days.pop()
    other = turned(day)
    if other is None:
        return day
    if received is None:
        return None
    first, last = received - timedelta(days=BILL_BACK), received + timedelta(days=AHEAD_DAYS)
    return day if first <= day <= last and not first <= other <= last else None


def _written(text: str, day: date) -> bool:
    """The page writes this day with its month in letters, or year first."""
    m, d, yy = _MONTHS[day.month - 1], day.day, day.year % 100
    return bool(re.search(
        rf"(?<!\d)0?{d}(?:st|nd|rd|th)?[\s.,/-]*{m}[a-z]*[\s.,/-]*(?:20)?{yy:02d}(?!\d)"
        rf"|{m}[a-z]*[\s.,/-]*0?{d}(?:st|nd|rd|th)?[\s.,/-]+(?:20)?{yy:02d}(?!\d)"
        rf"|(?<!\d){day.year}[./-]0?{day.month}[./-]0?{d}(?!\d)", text, re.I))


def page_proves(text: str, number: str | None, read: date, other: date) -> bool:
    """True when the page itself shows `read` is the right one of the two."""
    for_read = _written(text, read) or _number_starts_with(number, read)
    for_other = _written(text, other) or _number_starts_with(number, other)
    if for_read or for_other:
        return for_read             # both ways on the page: not ours to change
    pairs = [(int(a), int(b)) for a, b in _NUMERIC.findall(text)]
    month_first = any(b > 12 >= a for a, b in pairs)
    day_first = any(a > 12 >= b for a, b in pairs)
    if month_first == day_first:
        return False
    return ((read.month, read.day) if month_first else (read.day, read.month)) in pairs


def settle(value: str | None, bill: date | None, mode: str | None, text: str = "",
           number: str | None = None) -> str | None:
    """`value`, or the same date turned round, in the same form."""
    parsed = _parse((value or "").strip())
    if parsed is None or bill is None or mode not in FAR:
        return value
    read, fmt = parsed
    other = turned(read)
    if other is None or not -AFTER <= (bill - other).days <= NEAR:
        return value
    if -AFTER <= (bill - read).days <= FAR[mode] or page_proves(text or "", number, read, other):
        return value
    return other.strftime(fmt)


def apply(db: Session, job, mode: str | None) -> int:
    """Settle every invoice date of a job that has just been read. Returns how many changed."""
    from app.models.job import JobDocument, JobFieldValue

    if mode not in FAR:
        return 0
    rows = db.query(JobFieldValue).filter(JobFieldValue.job_id == job.id, JobFieldValue.row_index.is_(None)).all()
    bill = bill_day([v.value for v in rows if _label_key(v.label_name) in _BILL_LABELS and (v.value or "").strip()],
                    received_day(job.created_at))
    if bill is None:
        return 0
    changed = 0
    for fv in rows:
        if (not is_invoice_date(fv.label_name) or not fv.job_document_id
                or fv.corrected_value is not None):
            continue
        parsed = _parse((fv.extracted_value or "").strip())
        if parsed is None or turned(parsed[0]) is None:
            continue
        doc = db.get(JobDocument, fv.job_document_id)
        text = str(((doc.extracted_json if doc is not None else None) or {}).get("text") or "")
        number = own_number({v.label_name: v.value for v in rows if v.job_document_id == fv.job_document_id})
        new = settle(fv.extracted_value, bill, mode, text, number)
        if new == fv.extracted_value:
            continue
        logger.info("job %s: invoice %s date %s read the other way round: %s (house bill of %s)",
                    job.reference, number or "?", fv.extracted_value, new, bill.isoformat())
        fv.value_source = SOURCE
        fv.source_note = (f"Read as {fv.extracted_value}. The day and month can be read either way; {new} fits "
                          f"the bill of lading of {bill.strftime('%d-%b-%Y')}. Check it on the invoice.")
        fv.extracted_value = new
        changed += 1
    return changed


def safe_apply(db: Session, job, mode: str | None) -> int:
    """apply(), but never at the cost of the extraction."""
    try:
        db.flush()
        with db.begin_nested():
            n = apply(db, job, mode)
            db.flush()
        return n
    except Exception:  # noqa: BLE001
        logger.exception("job %s: invoice dates not checked against the bill of lading", job.reference)
        return 0
