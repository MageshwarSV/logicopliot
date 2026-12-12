"""A document's own date whose day and month can be read either way - 07-12-2026 - is settled
by the day the job came in, not by a guess about who printed it.

Why this exists. The AI is told how to tell 7 December from 12 July: day first by default,
month first for a US exporter, for a page that proves it, for a named supplier. Every rule of
that kind is a guess about the supplier, and every one has had a supplier proving it wrong:

- MAA/AI/37626/26-27 (11 Dec 2026): eight Altera invoices, every one printing "07-12-2026".
  Altera's seller is in San Jose - "a US exporter, so month first" - but it ships from
  Malaysia and prints day first. Two invoices came out 07-Dec-2026, six (and all eight packing
  lists) 12-Jul-2026, and the ERP was filed with both.
- MAA/AI/37577/26-27 (10 Dec 2026): Elec & Eltek printed "12/07/2026" meaning 7 December, read
  as 12-Jul-2026.
- MAA/AI/35959 (2 Dec 2026): Avnet's 01.12.2026 came out 12-Jan-2026 about half the time.

Rewording the prompt moved the errors around; it never ended them, because from the page
alone the date really is ambiguous. What is NOT ambiguous is the calendar: a commercial
invoice, packing list, bill of lading or air waybill already exists when its pre-alert reaches
us, and it is weeks old, not months. So when the AI's reading lands outside that span - in the
future, or months back - and the other reading of the same two numbers lands inside it, the
other reading is what was printed. When the AI's reading is inside the span it is never
touched, so a supplier that really prints month first (Juniper, Kamaya) keeps working exactly
as the prompt reads it.

Only a document's OWN date is judged (`DOCUMENT_DATE_LABELS`). An ETA, a due date or a licence
expiry can legitimately be in the future or years back, and is left alone.
"""
from __future__ import annotations

import logging
import re
from datetime import date, datetime, timedelta, timezone

logger = logging.getLogger(__name__)

# Fields that carry the date their own document was issued. Matched on the label's meaning -
# case, underscores and extra spaces ignored - so "Invoice Date", "invoice_date" and "INVOICE
# DATE" are one field, on every template, without naming a template or a customer.
DOCUMENT_DATE_LABELS = frozenset({
    "invoice date", "inv date", "commercial invoice date",
    "packing list date", "pl date",
    "bl date", "b l date", "hbl date", "mbl date", "bill of lading date",
    "awb date", "hawb date", "mawb date",
})

# How far back a document's own date may sit before the job arrives and still be believed.
# Measured on production (12 Dec 2026), see the extraction page in the Knowledge Hub.
LOOKBACK_DAYS = 90

# A date one day "ahead" of the job is still the same day somewhere: the job's clock is UTC,
# an invoice can be dated in Asia's tomorrow.
AHEAD_DAYS = 1

# The forms a date field comes back in. The value is written back in the SAME form it came in.
_FORMATS = ("%d-%b-%Y", "%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y", "%Y-%m-%d")


def _label_key(label: str | None) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", (label or "").lower())).strip()


def is_document_date(label: str | None) -> bool:
    return _label_key(label) in DOCUMENT_DATE_LABELS


def received_day(created_at: datetime | None) -> date | None:
    """The day the job came in, as a calendar date (UTC)."""
    if created_at is None:
        return None
    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=timezone.utc)
    return created_at.astimezone(timezone.utc).date()


def _parse(value: str) -> tuple[date, str] | None:
    for fmt in _FORMATS:
        try:
            return datetime.strptime(value, fmt).date(), fmt
        except ValueError:
            continue
    return None


def settle_day_month(label: str | None, value: str | None, received: date | None) -> str | None:
    """`value` as read, or - for a document's own date read the implausible way round - the
    same date with its day and month swapped. Anything that is not a document date, does not
    parse, cannot be read the other way round, or has no job date to judge by comes back
    unchanged."""
    if not value or received is None or not is_document_date(label):
        return value
    text = value.strip()
    parsed = _parse(text)
    if parsed is None:
        return value
    as_read, fmt = parsed
    if as_read.day > 12 or as_read.day == as_read.month:
        return value  # only one way to read it
    try:
        other = date(as_read.year, as_read.day, as_read.month)
    except ValueError:
        return value
    earliest = received - timedelta(days=LOOKBACK_DAYS)
    latest = received + timedelta(days=AHEAD_DAYS)

    def plausible(d: date) -> bool:
        return earliest <= d <= latest

    if plausible(as_read) or not plausible(other):
        return value
    swapped = other.strftime(fmt)
    logger.info("%s %r read the other way round: %s (job came in %s)",
                label, value, swapped, received.isoformat())
    return swapped
