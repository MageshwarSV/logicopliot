"""Printed-value check: is the Invoice No / Invoice Date we read really printed on the PDF?

Documents are read from page pictures (extraction_engine page_images), and a picture read can
drop a digit, add a slash or turn 21.12 into 12-Dec (MAA/AI/39114, 39139, BLR/AI/4505 -
23 Dec 2026). A PDF with a text layer prints the true value in its own text, so after a
document is read each of these values is compared with that text:

  ok            the value is printed on the page                      -> kept
  corrected     not printed, but exactly ONE printed value is a close
                match (1-2 characters / day-month digits)             -> the printed value
  unsure        no close match, or several                            -> kept, with a note
  not_checked   the page has no text (a scan)                         -> kept

The job is always sent on to the ERP (decision "A", 23 Dec 2026): a corrected or unsure value
shows as a note on the job and in Production Support's "Invoice checks" list.

Pure functions; no database, no AI.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, asdict
from datetime import date

from app.core.document_dates import _parse

OK, CORRECTED, UNSURE, NOT_CHECKED = "ok", "corrected", "unsure", "not_checked"

# Which fields are checked. A label is matched on its letters only, any case.
NUMBER_LABELS = {"invoice no", "invoice number", "invoice no.", "inv no", "invoice num"}
DATE_LABELS = {"invoice date", "inv date", "invoice dt"}

MIN_NUMBER_LEN = 5  # shorter values are too easy to find by chance
# A page with less text than this is a scan with a stray line of text (a parcel ID, a page
# number): too little to say a value is not printed (MAA/AI/39075, 39129 - 23 Dec 2026).
MIN_TEXT_CHARS = 150

_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
_MON = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?"


@dataclass
class Result:
    status: str
    value: str | None        # the value the job should use
    read: str | None = None  # what was read from the picture
    note: str = ""

    def as_dict(self) -> dict:
        return asdict(self)


def _key(label: str | None) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9.]+", " ", (label or "").lower())).strip()


def kind_of(label: str | None) -> str | None:
    k = _key(label)
    if k in NUMBER_LABELS or k.rstrip(".") in NUMBER_LABELS:
        return "number"
    if k in DATE_LABELS:
        return "date"
    return None


def _alnum(s: str) -> str:
    return re.sub(r"[^0-9A-Za-z]", "", s or "").upper()


def _distance(a: str, b: str, cap: int = 3) -> int:
    """Levenshtein distance, stopping early once it passes `cap`."""
    if abs(len(a) - len(b)) > cap:
        return cap + 1
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        if min(cur) > cap:
            return cap + 1
        prev = cur
    return prev[-1]


def _no_text(text: str | None) -> bool:
    return len(re.sub(r"\s+", "", text or "")) < MIN_TEXT_CHARS


def _tokens(text: str) -> list[str]:
    """Printed words that could be a document number: split on spaces and the marks that
    separate a label from its value, trimmed of edge punctuation, holding a digit."""
    out = []
    for t in re.split(r"[\s:;,()\[\]{}<>\"'|]+", text or ""):
        t = t.strip(".-/#*_")
        if len(t) >= 4 and any(c.isdigit() for c in t):
            out.append(t)
    return out


def check_number(value: str | None, text: str | None) -> Result:
    if not value or not str(value).strip():
        return Result(OK, value)
    value = str(value).strip()
    if _no_text(text):
        return Result(NOT_CHECKED, value, value, "scanned page - not checked against the PDF")
    squashed_text = re.sub(r"\s+", "", text)
    if re.sub(r"\s+", "", value) in squashed_text:
        return Result(OK, value)
    want = _alnum(value)
    if len(want) < MIN_NUMBER_LEN:
        return Result(OK, value)  # too short to judge
    toks = _tokens(text)
    # Only the slashes / dashes differ: OP/I/321323 read, OP/I321323 printed.
    same = {t for t in toks if _alnum(t) == want}
    if len(same) == 1:
        printed = same.pop()
        return Result(CORRECTED, printed, value, f"corrected from {value} to {printed} (as printed)")
    if len(same) > 1:
        return Result(UNSURE, value, value, f"{value} is printed in more than one form - check")
    limit = 1 if len(want) < 8 else 2
    near: dict[str, tuple[int, str]] = {}
    for t in toks:
        a = _alnum(t)
        if not a or a in near:
            continue
        # A printed value that is the read one with letters/digits only added or dropped at an
        # end (26120310 vs IY26120310) is a different part of the number, not a misread.
        if a in want or want in a:
            continue
        d = _distance(want, a, cap=limit)
        if d <= limit:
            near[a] = (d, t)
    if not near:
        return Result(UNSURE, value, value, f"{value} not found on the PDF - check")
    best = min(d for d, _ in near.values())
    top = [t for d, t in near.values() if d == best]
    if len(top) == 1:
        return Result(CORRECTED, top[0], value, f"corrected from {value} to {top[0]} (as printed)")
    return Result(UNSURE, value, value, f"{value} not found on the PDF; close: {', '.join(sorted(top)[:3])} - check")


# ------------------------------------------------------------------ dates

_NUMERIC = re.compile(r"(?<!\d)(\d{1,4})[./\-](\d{1,2})[./\-](\d{1,4})(?!\d)")
_DAY_MON = re.compile(r"(?<![0-9a-z])(\d{1,2})(?:st|nd|rd|th)?[\s.\-/,]*" + _MON + r"[\s.\-/,']*(\d{4}|\d{2})(?!\d)", re.I)
_MON_DAY = re.compile(r"(?<![a-z])" + _MON + r"[\s.\-/,]*(\d{1,2})(?:st|nd|rd|th)?[\s.\-/,]+(\d{4})(?!\d)", re.I)
_DATE_LABEL = re.compile(r"inv(?:oice)?[\s._]*(?:date|dt)\b", re.I)


def _year(y: str) -> int:
    n = int(y)
    return n + 2000 if n < 100 else n


def _mk(y: int, m: int, d: int) -> date | None:
    try:
        return date(y, m, d) if 1990 <= y <= 2100 else None
    except ValueError:
        return None


def _dates(text: str) -> list[tuple[int, date]]:
    """Every date printed on the page, with where it starts. A numeric date that can be read
    both ways (03/04/2026) is listed both ways."""
    out: list[tuple[int, date]] = []
    for m in _NUMERIC.finditer(text):
        a, b, c = m.group(1), m.group(2), m.group(3)
        if len(a) == 4:  # yyyy-mm-dd
            ds = [_mk(int(a), int(b), int(c))] if len(c) <= 2 else []
        elif len(a) <= 2 and len(c) in (2, 4):
            y = _year(c)
            ds = [_mk(y, int(b), int(a)), _mk(y, int(a), int(b))]
        else:
            ds = []
        for d in ds:
            if d:
                out.append((m.start(), d))
    for m in _DAY_MON.finditer(text):
        d = _mk(_year(m.group(3)), _MONTHS[m.group(2)[:3].lower()], int(m.group(1)))
        if d:
            out.append((m.start(), d))
    for m in _MON_DAY.finditer(text):
        d = _mk(_year(m.group(3)), _MONTHS[m.group(1)[:3].lower()], int(m.group(2)))
        if d:
            out.append((m.start(), d))
    return out


def _related(read: date, printed: date) -> bool:
    """Could a picture read have turned `printed` into `read`? Day and month swapped, the
    day's two digits swapped (21 -> 12), or one digit of dd mm yyyy different."""
    if read == printed:
        return False
    if (read.year, read.day, read.month) == (printed.year, printed.month, printed.day):
        return True
    a, b = read.strftime("%d%m%Y"), printed.strftime("%d%m%Y")
    if a[2:] == b[2:] and a[:2] == b[1::-1][:2]:
        return True
    return sum(x != y for x, y in zip(a, b)) == 1


def check_date(value: str | None, text: str | None) -> Result:
    if not value or not str(value).strip():
        return Result(OK, value)
    value = str(value).strip()
    if _no_text(text):
        return Result(NOT_CHECKED, value, value, "scanned page - not checked against the PDF")
    parsed = _parse(value)
    if parsed is None:
        return Result(OK, value)  # a form we do not write back; leave it
    read, fmt = parsed
    found = _dates(text)
    if not found:
        return Result(UNSURE, value, value, f"{value}: no date found on the PDF - check")
    if any(d == read for _, d in found):
        return Result(OK, value)
    related = {d for _, d in found if _related(read, d)}
    # When the page labels its invoice date, only the date printed straight after that label
    # (the first one, within a line or two) can be the invoice's own: a ship or due date one
    # digit away must not replace it.
    near = set()
    for m in _DATE_LABEL.finditer(text):
        after = [pos for pos, _d in found if 0 <= pos - m.end() <= 80]
        if after:
            near |= {d for pos, d in found if pos == min(after)}
    if near:
        related &= near
    if len(related) == 1:
        printed = related.pop().strftime(fmt)
        return Result(CORRECTED, printed, value, f"corrected from {value} to {printed} (as printed)")
    return Result(UNSURE, value, value, f"{value} not found on the PDF - check")


def check(label: str | None, value: str | None, text: str | None) -> Result | None:
    """The check for this field, or None when the field is not one that is checked."""
    kind = kind_of(label)
    if kind == "number":
        return check_number(value, text)
    if kind == "date":
        return check_date(value, text)
    return None


def note_line(label: str, r: dict, set_no: int | None = None) -> str:
    where = f" (invoice {set_no})" if set_no else ""
    return f"{label}{where}: {r.get('note')}"


def flagged(notes: dict | None) -> list[dict]:
    """The corrected / unsure entries kept on a job (Job.attachment_notes["printed_check"])."""
    entries = ((notes or {}).get("printed_check") or {}) if isinstance(notes, dict) else {}
    return [e for e in entries.values() if isinstance(e, dict) and e.get("status") in (CORRECTED, UNSURE)]

