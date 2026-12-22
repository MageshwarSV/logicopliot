"""A product line's other values from the CTH dump, by its CTH (or any other column) - 22 Dec 2026, 5WAY.

The dump (material_master.py - one workbook per template) can carry more than part / description /
CTH. 5WAY's carries each CTH's duty notifications: BCD NOTN, BCD SR NO, IGST NOTN, IGST SR NO.
A per-row custom field reads one of those columns for its line when it is set up as a COLUMN LOOKUP:

    kind="lookup", lookup_key_label="CTH"          the line field whose value is looked for
    lookup_match_columns=["CTH"]                    the dump column it is looked for in
    lookup_return_column="IGST SR NO"               the dump column whose text comes back

The text comes back exactly as written ("II296", "045/2025") - unlike the CTH lookup, which keeps
digits only. Several dump rows with the same key must agree, or nothing comes back (two products
with CTH 84734090 both give II458 - fine; a key with two different answers is the operator's call).

Run when a job is read (jobs.run_extraction) and again when any value on a product line is saved
(refill_lines), so a CTH set or changed later brings its notifications with it. A value a person
typed into the box (corrected_value) is never touched. A field without both columns set is not a
column lookup and keeps the CTH lookup's behaviour, so no existing field changes (none in
production had either column set on 22 Dec 2026).
"""
from __future__ import annotations

import logging
import re
import threading

from sqlalchemy.orm import Session

from app.core import material_master as mm

logger = logging.getLogger(__name__)

_CACHE: dict[str, tuple[tuple, list[str], list[list[str]]]] = {}
_LOCK = threading.Lock()


def is_column_lookup(cf) -> bool:
    return (getattr(cf, "kind", None) == "lookup" and bool(getattr(cf, "per_row", False))
            and bool((getattr(cf, "lookup_key_label", None) or "").strip())
            and bool((getattr(cf, "lookup_return_column", None) or "").strip())
            and bool(getattr(cf, "lookup_match_columns", None)))


def _cell(v) -> str:
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return "" if v is None else str(v).strip()


def _key(v: str) -> str:
    """"8443 99 59", "8443.99.59" and "84439959" are the same CTH; text compares without case."""
    return re.sub(r"[\s.]", "", (v or "").upper())


def _sheet(group_id: str) -> tuple[list[str], list[list[str]]]:
    path = mm.master_path(group_id)
    if not path.exists():
        return [], []
    stamp = mm._stamp(path)
    with _LOCK:
        hit = _CACHE.get(group_id)
        if hit and hit[0] == stamp:
            return hit[1], hit[2]
    import openpyxl

    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        rows = wb[wb.sheetnames[0]].iter_rows(values_only=True)
        headers = [_cell(h) for h in next(rows, ())]
        body = [[_cell(c) for c in r] for r in rows]
    finally:
        wb.close()
    with _LOCK:
        _CACHE[group_id] = (stamp, headers, body)
    return headers, body


def value_for(group_id: str, key: str, match_column: str, return_column: str) -> str:
    """The return column's text for the dump rows whose match column equals key; "" when there is
    no such row, the column is missing, or the rows disagree."""
    k = _key(key)
    if not k:
        return ""
    headers, body = _sheet(group_id)
    low = [h.lower() for h in headers]
    try:
        mi, ri = low.index(match_column.strip().lower()), low.index(return_column.strip().lower())
    except ValueError:
        return ""
    found = {r[ri] for r in body if mi < len(r) and ri < len(r) and _key(r[mi]) == k}
    found.discard("")
    return found.pop() if len(found) == 1 else ""


def answer(cf, key: str) -> str:
    cols = getattr(cf, "lookup_match_columns", None) or []
    return value_for(cf.group_id, key, str(cols[0]), cf.lookup_return_column)


def refill_lines(db: Session, job, lines: set) -> int:
    """Re-read every column-lookup field on these product lines ((set, row) pairs) from the line's
    current key value. Boxes a person typed into are left alone. Returns how many changed.
    Flushes nothing; the caller commits."""
    from app.models.custom_field import CustomField
    from app.models.job import JobFieldValue

    if not lines:
        return 0
    fields = [cf for cf in db.query(CustomField).filter(CustomField.group_id == job.group_id).all()
              if is_column_lookup(cf)]
    if not fields:
        return 0
    changed = 0
    for set_index, row_index in lines:
        line = db.query(JobFieldValue).filter(
            JobFieldValue.job_id == job.id, JobFieldValue.row_index == row_index).all()
        line = [fv for fv in line if (fv.set_index or 1) == (set_index or 1)]
        by_label = {fv.label_name: fv for fv in line}
        for cf in fields:
            key_fv = by_label.get(cf.lookup_key_label.strip())
            key = ((key_fv.corrected_value if key_fv is not None and key_fv.corrected_value is not None
                    else key_fv.extracted_value if key_fv is not None else "") or "").strip()
            value = answer(cf, key)
            target = next((fv for fv in line if fv.custom_field_id == cf.id), None)
            if target is None:
                target = JobFieldValue(tenant_id=job.tenant_id, job_id=job.id, custom_field_id=cf.id,
                                       label_name=cf.label_name, extracted_value=value,
                                       set_index=set_index, row_index=row_index)
                db.add(target)
                changed += 1
                continue
            if target.corrected_value is not None:
                continue
            if (target.extracted_value or "") != value:
                target.extracted_value = value
                changed += 1
    if changed:
        logger.info("job %s: %d dump column value(s) refilled on %d line(s)", job.reference, changed, len(lines))
    return changed
