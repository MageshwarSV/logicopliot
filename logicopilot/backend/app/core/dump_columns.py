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

Two more sources, opt-in the same way (24 Dec 2026, 5WAY - the SQC quantity and unit the ERP's
Single Window info needs per product, which 5WAY's team typed by hand off the packing list):

    lookup_match_columns=["@tariff"], lookup_return_column="unit", lookup_key_label="CTH"
        the Indian Customs Tariff's standard unit for the line's CTH (customs_tariff.unit_of):
        84833000 -> NOS, a screw -> KGS. Not the dump at all.

    lookup_match_columns=["@pick"], lookup_key_label="SQC Unit",
    lookup_return_column="KGS=PL Item Net Weight; *=PL Item Quantity, item_quantity"
        another box OF THE SAME LINE, chosen by the key's value: a KGS line sends its net
        weight, any other line its quantity. Each side may name fallbacks after a comma - the
        first one holding a value wins.

Pick fields go after tariff fields, which go after dump fields, so a line's unit is settled
before its quantity is chosen.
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


TARIFF = "@tariff"
PICK = "@pick"


def source(cf) -> str:
    """"@tariff", "@pick" or "dump" - where a column lookup's answer comes from."""
    cols = getattr(cf, "lookup_match_columns", None) or []
    first = str(cols[0]).strip().lower() if cols else ""
    return first if first in (TARIFF, PICK) else "dump"


def parse_pick(spec: str) -> list[tuple[str, list[str]]]:
    """"KGS=A; NOS|UNT=B, C; MTR=B*1.5" -> [("KGS", ["A"]), ("NOS|UNT", ["B", "C"]), ("MTR", ["B*1.5"])].
    A rule may name several units with "|"; a box may carry a factor ("*1.5": 5WAY sends every
    cable's SQC quantity as pieces x 1.5 m, 24 Dec 2026)."""
    out = []
    for part in (spec or "").split(";"):
        if "=" not in part:
            continue
        when, labels = part.split("=", 1)
        names = [x.strip() for x in labels.split(",") if x.strip()]
        if when.strip() and names:
            out.append((when.strip().upper(), names))
    return out


_FACTOR = re.compile(r"^(.+?)\s*\*\s*([0-9]+(?:\.[0-9]+)?)$")


def _box(name: str) -> tuple[str, float | None]:
    """"PL Item Quantity*1.5" -> ("PL Item Quantity", 1.5); a plain name -> (name, None)."""
    m = _FACTOR.match(name.strip())
    return (m.group(1).strip(), float(m.group(2))) if m else (name.strip(), None)


def pick_labels(cf) -> list[str]:
    """Every line box a pick field may read (so its caller can load them)."""
    return [_box(n)[0] for _w, names in parse_pick(getattr(cf, "lookup_return_column", "") or "") for n in names]


def _times(value: str, factor: float) -> str:
    """value x factor, at most 3 decimals, no trailing zeros ("800" x 1.5 -> "1200"); "" when the
    value is not a number."""
    try:
        n = float(value.replace(",", ""))
    except ValueError:
        return ""
    out = f"{round(n * factor, 3):.3f}".rstrip("0").rstrip(".")
    return out or "0"


def pick(cf, key: str, line: dict[str, str]) -> str:
    """The chosen box's value: the rule whose unit (one of "A|B") equals key, else the "*" rule;
    within a rule the first box holding a value, times its factor if it has one. "" when nothing
    matches or every named box is empty."""
    k = (key or "").strip().upper()
    rules = parse_pick(getattr(cf, "lookup_return_column", "") or "")
    chosen = next((names for when, names in rules if k and k in [u.strip() for u in when.split("|")]), None)
    if chosen is None:
        chosen = next((names for when, names in rules if when == "*"), [])
    for name in chosen:
        label, factor = _box(name)
        v = (line.get(label) or "").strip()
        if v:
            return _times(v, factor) if factor is not None else v
    return ""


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


def tariff_unit(db: Session, key: str) -> str:
    """The Indian Customs Tariff's standard unit for this CTH ("NOS", "KGS" ...), "" when the code
    is not in the tariff, inactive, or has no unit. Read straight off the tariff row, so it needs
    nothing beyond get_code - production's customs_tariff has no unit_of (24 Dec 2026: the
    import failed there and every 5WAY line save with an @tariff box returned 500)."""
    from app.core.customs_tariff import get_code

    row = get_code(db, key)
    if row is None or not getattr(row, "is_active", True):
        return ""
    return (row.unit or "").strip().upper()


def answer(cf, key: str, db: Session | None = None, line: dict[str, str] | None = None) -> str:
    kind = source(cf)
    if kind == TARIFF:
        return tariff_unit(db, key) if db is not None else ""
    if kind == PICK:
        return pick(cf, key, line or {})
    cols = getattr(cf, "lookup_match_columns", None) or []
    return value_for(cf.group_id, key, str(cols[0]), cf.lookup_return_column)


_ORDER = {"dump": 0, TARIFF: 1, PICK: 2}


def _line_value(fvs: list, label: str) -> str:
    """A line's value for a label: a filled copy beats a blank one (the same box can sit on the
    invoice and on a cross-check copy)."""
    for fv in fvs:
        if fv.label_name != label:
            continue
        v = (fv.corrected_value if fv.corrected_value is not None else fv.extracted_value) or ""
        if v.strip():
            return v.strip()
    return ""


def refill_lines(db: Session, job, lines: set, only_sources: set[str] | None = None) -> int:
    """Re-read every column-lookup field on these product lines ((set, row) pairs) from the line's
    current key value. Boxes a person typed into are left alone. Returns how many changed.
    Flushes nothing; the caller commits."""
    from app.models.custom_field import CustomField
    from app.models.job import JobFieldValue

    if not lines:
        return 0
    fields = [cf for cf in db.query(CustomField).filter(CustomField.group_id == job.group_id).all()
              if is_column_lookup(cf) and (only_sources is None or source(cf) in only_sources)]
    fields.sort(key=lambda cf: _ORDER[source(cf)])
    if not fields:
        return 0
    changed = 0
    for set_index, row_index in lines:
        line = db.query(JobFieldValue).filter(
            JobFieldValue.job_id == job.id, JobFieldValue.row_index == row_index).all()
        line = [fv for fv in line if (fv.set_index or 1) == (set_index or 1)]
        for cf in fields:
            key = _line_value(line, cf.lookup_key_label.strip())
            boxes = {n: _line_value(line, n) for n in pick_labels(cf)} if source(cf) == PICK else None
            try:
                value = answer(cf, key, db=db, line=boxes)
            except Exception:  # noqa: BLE001 - a looked-up box never stops the operator's save
                logger.warning("job %s: %r not refilled on line %s", job.reference, cf.label_name,
                               (set_index, row_index), exc_info=True)
                continue
            target = next((fv for fv in line if fv.custom_field_id == cf.id), None)
            if target is None:
                target = JobFieldValue(tenant_id=job.tenant_id, job_id=job.id, custom_field_id=cf.id,
                                       label_name=cf.label_name, extracted_value=value,
                                       set_index=set_index, row_index=row_index)
                db.add(target)
                line.append(target)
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


def refill_tariff_lines(db: Session, job, lines: set) -> int:
    """The tariff unit and the box picked by it ("@tariff" / "@pick") on these lines again - for a
    step that sets a line's CTH outside a person's save (the Customs Tariff step of a read, Auto
    ERP). Never raises: a failure is logged and the job carries on. Returns how many changed."""
    try:
        with db.begin_nested():
            n = refill_lines(db, job, lines, only_sources={TARIFF, PICK})
            db.flush()
        return n
    except Exception:  # noqa: BLE001
        logger.warning("job %s: tariff unit / SQC pick not refilled", job.reference, exc_info=True)
        return 0
