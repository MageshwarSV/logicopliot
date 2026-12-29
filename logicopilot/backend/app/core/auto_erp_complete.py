"""Auto ERP Submission: no mandatory ERP column goes out empty.

Found on production (JOB-E739B0, 2026-11-25): the product-line "unit" (a document field with a
list of 70 unit codes) was empty on all 16 lines, so LogiLENS refused the import - "ITEMS / Unit
/ This field is mandatory" for every product. With Auto ERP Submission on nothing in Cargora may
stop the job (business rule), so right before the ERP workbook is built the values are
completed, for auto-submitted jobs only:

  A column whose field has a list of choices (header, every product line, invoice rows):
    1. a valid value stays;
    2. a value not in the list -> the nearest choice (PCS / PC / PIECES / NOS, KG / KGS, ...);
    3. empty on a product line -> the value the other lines of this job use, else the job's
       quantity unit;
    4. the value this template's completed jobs use most for that field;
    5. the first choice.
    4 and 5 never for an export's port or country abroad (export_ports.abroad_labels).
  A column whose field has no list, but which Cargora marks required (ask the operator,
  required): "NA" for text, 0 for numbers.
  A product-line unit column whose ERP column rule is "tariff_unit_of" (the SQC unit - 4S Sea
  Export, 22 Dec 2026): the Indian Customs Tariff's unit for the line's CTH, always - the ERP
  stops on "Warnings Found." for any other unit. Lines whose CTH has no tariff unit: as above.
  An invoice-number column of an invoice that prints no number (DHL Express invoices, pro
  formas - 19 Dec 2026, 6 jobs refused "Invoice No. #1 : This field is mandatory"): "NA", what
  4S keys by hand for those (MAA/AI/35121, 35254, 35929, 38480 - all accepted by the ERP). The
  column's ERP rule "if_empty" sets another text for a template. Only when NO invoice of the job
  has a number: a numberless set beside a numbered one is usually the same invoice read twice.

Nothing is written to the job's own values - the screen still shows what was read. Every
value filled is returned so the job note can list it for 4S to correct in the ERP. Manual
jobs never come here.
"""
from __future__ import annotations

import difflib
import re
from collections import Counter

from sqlalchemy.orm import Session

_UNIT_GROUPS = [
    {"PCS", "PC", "PCE", "PIECE", "PIECES", "NOS", "NO", "NUMBER", "NUMBERS", "EA", "EACH", "UNIT",
     "UNITS", "UNT", "U"},
    {"KGS", "KG", "KILOGRAM", "KILOGRAMS", "KGM", "KILO"},
    {"GMS", "G", "GM", "GRAM", "GRAMS", "GRM"},
    {"MTR", "M", "METER", "METERS", "METRE", "METRES", "MTRS"},
    {"SET", "SETS", "SETS."},
    {"PRS", "PAIR", "PAIRS", "PR"},
    {"LTR", "L", "LITRE", "LITRES", "LITER", "LITERS", "LTRS"},
    {"BOX", "BOXES", "BXS"},
    {"ROL", "ROLL", "ROLLS"},
    {"TON", "TONS", "TONNE", "TONNES", "MT", "MTS"},
]
_NUMBER_HINTS = ("qty", "quantity", "value", "amount", "amt", "weight", "wt", "price", "rate",
                 "no_of", "no of", "count", "total", "fob", "cif", "freight", "insurance", "duty")
_QTY_UNIT_LABELS = ("total quantity unit", "quantity unit", "qty unit", "total qty unit")


_TOI_LABELS = {"toi", "terms of invoice", "terms_of_invoice", "incoterm", "incoterms"}
_ORIGIN_LABELS = {"origin", "countryoforigincode", "country of origin", "country of origin code",
                  "country_of_origin", "country_of_origin_code", "origin country code"}
# Where the shipper's country is, best first: the supplier / shipper country the template reads,
# else the country the goods were shipped from (an import's AWB / B/L).
_SHIPPER_COUNTRY_LABELS = ("supplier country", "shipper country", "supplier_country", "shipper_country",
                           "countryofshipmentcode", "country of shipment code")


def _shipper_country_code(header: dict) -> str | None:
    """The shipper's 2-letter country code from the job's header values, or None."""
    by_label = {label.strip().lower(): fv for label, fv in header.items()}
    for key in _SHIPPER_COUNTRY_LABELS:
        fv = by_label.get(key)
        v = (fv.value or "").strip().upper() if fv is not None else ""
        if re.fullmatch(r"[A-Z]{2}", v):
            return v
    return None


def _code(opt) -> str:
    v = opt.get("value") or opt.get("label") if isinstance(opt, dict) else opt
    v = str(v or "").strip()
    return v.split(":", 1)[0].strip() if ":" in v else v


def _norm(v: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", (v or "").upper())


def nearest_option(value: str, options: list[str]) -> str | None:
    """The list's own code for a value written another way, or None."""
    n = _norm(value)
    if not n:
        return None
    by_norm = {_norm(o): o for o in options}
    if n in by_norm:
        return by_norm[n]
    for group in _UNIT_GROUPS:
        if n in group:
            same = [o for o in options if _norm(o) in group]
            if same:
                # PIECES -> PCS rather than NOS: the closest spelling within the group.
                return max(same, key=lambda o: difflib.SequenceMatcher(None, n, _norm(o)).ratio())
    close = difflib.get_close_matches(n, list(by_norm), n=1, cutoff=0.85)
    return by_norm[close[0]] if close else None


def _empty(v) -> bool:
    return not str(v if v is not None else "").strip()


def _numeric(label: str, past: list[str]) -> bool:
    nums = [p for p in past if re.fullmatch(r"-?[\d,]*\.?\d+", p.strip())]
    if past:
        return len(nums) >= max(1, len(past) // 2)
    lo = label.lower()
    return any(h in lo for h in _NUMBER_HINTS)


def _other_mode_labels(db: Session, job) -> set[str]:
    """The fields whose ERP column takes another list for the way this job travels (excel_entry._for_mode)."""
    from app.models.template_group import TemplateGroup

    group = db.get(TemplateGroup, job.group_id) if job.group_id else None
    cols = [c for s in ((getattr(group, "excel_config", None) or {}).get("sheets") or [])
            for c in s.get("columns") or [] if isinstance(c, dict) and c.get("by_mode") and c.get("field")]
    if not cols:
        return set()
    from app.core.erp_script_pick import transport_code

    mode = transport_code(db, job)
    return {c["field"] for c in cols if "ai_map" in (c["by_mode"].get(mode) or {})}


class _Fields:
    """What the template knows about each field label: its choices and whether it is required."""

    def __init__(self, db: Session, job):
        from app.models.custom_field import CustomField
        from app.models.field_mark import FieldMark
        from app.models.template_document import TemplateDocument

        self.db, self.job = db, job
        self.options: dict[str, list[str]] = {}
        self.required: set[str] = set()
        marks = (db.query(FieldMark).join(TemplateDocument, TemplateDocument.id == FieldMark.document_id)
                 .filter(TemplateDocument.group_id == job.group_id).all())
        cfs = db.query(CustomField).filter(CustomField.group_id == job.group_id).all()
        for f in [*marks, *cfs]:
            label = (f.label_name or "").strip()
            opts = [c for c in (_code(o) for o in (f.fixed_options or [])) if c]
            if opts and label not in self.options:
                self.options[label] = opts
            if getattr(f, "ask_operator", False) and getattr(f, "ask_operator_required", False):
                self.required.add(label)
        for label in _other_mode_labels(db, job):
            # The list is for the other way of travel (Pharma's sea ports, on an air job): "HYDERABAD"
            # was sent as its first choice, Chennai sea. What was read stays; the column's own list maps it.
            self.options.pop(label, None)
            self.required.discard(label)
        # An export's port or country abroad is never "what this template's jobs use most": goods for
        # the Netherlands went out as ZHENGZHOU, CHINA (5 Air Exports of 29 Dec 2026). What was read
        # stays; an empty box is settled from the job's country by app/core/export_ports.py, or left
        # empty for a person.
        from app.core.export_ports import abroad_labels

        self.no_guess: set[str] = abroad_labels(db, job)
        self._past: dict[str, list[str]] = {}

    def past(self, label: str) -> list[str]:
        """This field's values on the template's latest completed jobs, newest first."""
        if label not in self._past:
            from app.models.job import Job, JobFieldValue

            recent = [r[0] for r in self.db.query(Job.id).filter(
                Job.group_id == self.job.group_id, Job.status == "completed", Job.id != self.job.id)
                .order_by(Job.updated_at.desc()).limit(200).all()]
            vals = []
            if recent:
                for fv in self.db.query(JobFieldValue).filter(JobFieldValue.job_id.in_(recent),
                                                               JobFieldValue.label_name == label).all():
                    v = (fv.value or "").strip()
                    if v:
                        vals.append(v)
            self._past[label] = vals
        return self._past[label]

    def most_used(self, label: str, options: list[str] | None) -> str | None:
        counts = Counter(self.past(label))
        for v, _n in counts.most_common():
            if not options:
                return v
            hit = nearest_option(v, options)
            if hit:
                return hit
        return None


def complete_for_erp(db: Session, job, config: dict, values: dict, rows: dict) -> tuple[dict, dict, list[str]]:
    """(values, rows, notes) with every mandatory ERP column filled - see the module docstring."""
    from app.core.excel_entry import SERIALS, _literals, _picked_field, _set_values, sheet_plans

    values = dict(values or {})
    rows = {k: (list(v) if isinstance(v, list) else v) for k, v in (rows or {}).items()}
    info = _Fields(db, job)
    # Indian Customs Tariff (template switch on): a CTH column only ever carries a tariff code -
    # never an "NA" placeholder, never a code outside the tariff (that is emptied instead).
    from app.core.customs_tariff import active_codes
    from app.core.customs_tariff_jobs import erp_value, tariff_labels

    cth_labels = tariff_labels(db, job)
    tariff_codes = active_codes(db) if cth_labels else frozenset()
    filled: dict[str, list] = {}           # label -> [(where, value, how)]
    from app.core.erp_rules import effective_rules, rule_key
    from app.models.template_group import TemplateGroup

    group = db.get(TemplateGroup, job.group_id) if job.group_id else None
    col_rules = effective_rules(group) if group is not None else {}
    from app.core.customs_tariff import clean_cth, unit_of
    from app.core.erp_rules import tariff_unit_columns

    unit_cols = {(u["sheet"], u["header"]): u for u in tariff_unit_columns(group)} if group is not None else {}

    def note(label, where, value, how):
        filled.setdefault(label, []).append((where, value, how))

    def qty_unit(options):
        for k, v in values.items():
            if k.split("@@")[0].strip().lower() in _QTY_UNIT_LABELS and not _empty(v):
                hit = nearest_option(str(v), options)
                if hit:
                    return hit
        return None

    def choose(label: str, current, siblings: list) -> tuple[str | None, str]:
        base = label.split("@@")[0].strip()
        if base in cth_labels:
            if _empty(current):
                return None, ""
            ok = erp_value(db, current, tariff_codes)
            if ok == str(current).strip():
                return None, ""
            return ok, ("tariff format" if ok else f'"{current}" removed - not in the Indian Customs Tariff')
        options = info.options.get(base)
        if options:
            if not _empty(current):
                if str(current).strip() in options:
                    return None, ""                         # valid: keep
                hit = nearest_option(str(current), options)
                if hit:
                    return hit, f'nearest choice for "{current}"'
            sib = Counter(nearest_option(str(s), options) for s in siblings if not _empty(s))
            sib.pop(None, None)
            if sib:
                return sib.most_common(1)[0][0], "same as the other lines"
            if "unit" in base.lower():
                hit = qty_unit(options)
                if hit:
                    return hit, "the job's quantity unit"
            if base in info.no_guess:
                return None, ""
            hit = info.most_used(base, options)
            if hit:
                return hit, "most used on this template's jobs"
            return options[0], "first choice"
        if base in info.required and _empty(current):
            return ("0", "placeholder") if _numeric(base, info.past(base)) else ("NA", "placeholder")
        return None, ""

    for plan in sheet_plans(config or {}):
        cols = plan["columns"]
        labels = [_picked_field(c, values) for c in cols]
        depth = 0
        if plan["scope"] == "line":
            for lbl in labels:
                if lbl and lbl not in SERIALS and isinstance(rows.get(lbl), list):
                    depth = max(depth, len(rows[lbl]))
        for col, label in zip(cols, labels):
            if not label or label in SERIALS or _literals(col) is not None:
                continue
            # A product-line unit the ERP holds to the line's CTH (rule tariff_unit_of): the
            # tariff's unit comes before the column's own fallback (4S: SQC unit, else the line's
            # Quantity Unit) - that fallback stays for lines whose CTH has no tariff unit.
            unit_col = (unit_cols.get((plan.get("sheet") or "", col.get("header") or col.get("field") or ""))
                        if plan["scope"] == "line" else None)
            fallback_on = bool(col.get("fallback_fields")) and any(
                not _empty(values.get(f)) for f in col["fallback_fields"])
            if fallback_on and not unit_col:
                continue
            if plan["scope"] == "line" and not depth:
                continue                      # no product lines on this job: nothing to fill
            if plan["scope"] == "line":
                seq = rows.get(label)
                if not isinstance(seq, list):
                    seq = [values.get(label, "")] * depth if not _empty(values.get(label)) else [""] * depth
                seq = list(seq) + [""] * (depth - len(seq))
                cths = rows.get(unit_col["cth_field"]) if unit_col else None
                for i in range(depth):
                    if unit_col:
                        # The tariff's unit for this line's CTH - the only unit the ERP takes
                        # without stopping on its warning screen (app/core/erp_rules.py).
                        cth = cths[i] if isinstance(cths, list) and i < len(cths) else values.get(unit_col["cth_field"], "")
                        unit = unit_of(db, cth)
                        if unit:
                            if str(seq[i] or "").strip().upper() != unit:
                                seq[i] = unit
                                note(label, f"line {i + 1}", unit,
                                     f"the Indian Customs Tariff's unit for CTH {clean_cth(cth)}")
                            continue
                        if fallback_on:
                            continue          # no tariff unit: the column's own fallback, as before
                    new, how = choose(label, seq[i], seq)
                    if new is not None:
                        seq[i] = new
                        note(label, f"line {i + 1}", new, how)
                rows[label] = seq
            elif plan["scope"] == "invoice" and _set_values(rows):
                no_number = _no_invoice_number(col, label, col_rules.get(rule_key(plan.get("sheet"),
                                                                                  col.get("header") or label)))
                if any(not _empty(d.get(label)) for d in _set_values(rows)):
                    # Another invoice of the job has its number: a set without one is more likely the
                    # same invoice read twice (JOB-EE281A, 19 Dec 2026) - "NA" would send its value
                    # twice, so it stays empty and the ERP stops the job as before.
                    no_number = None
                for n, d in enumerate(_set_values(rows), 1):
                    cur = d.get(label, values.get(label, ""))
                    if no_number and _empty(cur):
                        new, how = no_number, "no invoice number on the invoice - check it in the ERP"
                    else:
                        new, how = choose(label, cur, [])
                    if new is not None:
                        d[label] = new
                        note(label, f"invoice {n}", new, how)
            else:
                no_number = plan["scope"] == "invoice" and _no_invoice_number(
                    col, label, col_rules.get(rule_key(plan.get("sheet"), col.get("header") or label)))
                if no_number and _empty(values.get(label, "")):
                    new, how = no_number, "no invoice number on the invoice - check it in the ERP"
                else:
                    new, how = choose(label, values.get(label, ""), [])
                if new is not None:
                    values[label] = new
                    note(label, "", new, how)

    notes = []
    for label, items in filled.items():
        name = label.split("@@")[0]
        vals = Counter((v, how) for _w, v, how in items)
        parts = []
        lines = items[0][0].startswith("line")
        for (v, how), n in vals.items():
            where = f" ({n} line{'s' if n > 1 else ''})" if lines else (f" ({n} invoices)" if n > 1 else "")
            parts.append(f"{v}{where}, {how}")
        notes.append(f"{name} = " + "; ".join(parts))
    return values, rows, notes


_INVOICE_NO_NAMES = {"invoiceno", "invoicenumber", "invno", "invnumber"}


def _no_invoice_number(col: dict, label: str, rule: dict | None) -> str | None:
    """What an EMPTY invoice-number column of an invoice sheet is sent as - the column rule's
    "if_empty", else "NA" - or None when the column is not an invoice number."""
    names = {re.sub(r"[^a-z]", "", str(x or "").lower()) for x in (col.get("header"), label)}
    if not names & _INVOICE_NO_NAMES:
        return None
    text = str((rule or {}).get("if_empty") or "").strip()
    return text or "NA"


def _is_quotation(label: str) -> bool:
    """ERP Quotation Name / Branch / Address: left empty when not known, never "NA" (2026-12-06)."""
    from app.core.erp_ui_fields import master_of

    return (master_of(label) or {}).get("source") == "quotation_master"


def fill_job_values(db: Session, job, items: list | None = None, skip_labels: set | None = None,
                    only_labels: set | None = None) -> list[str]:
    """Save a value into every field of the job that has a list of choices and is empty (or
    holds something not in its list) - header fields and every product line - so the job screen
    shows what goes to the ERP instead of "not found". Same choice rules as complete_for_erp.
    Written as the extracted value, never as a correction; a person's correction is kept as it
    is. Required fields with no list get NA / 0. Returns "Label = value (how)" lines.
    skip_labels: fields left for later (the tariff-unit fields, filled once the CTH is final);
    only_labels: just those fields - the later pass, for the lines the tariff gave no unit."""
    from app.models.job import JobFieldValue

    info = _Fields(db, job)
    fvs = db.query(JobFieldValue).filter(JobFieldValue.job_id == job.id).all()

    def wanted(label) -> bool:
        return not (skip_labels and label in skip_labels) and (only_labels is None or label in only_labels)

    header = {fv.label_name: fv for fv in fvs if fv.row_index is None}
    lines: dict[tuple, list] = {}
    for fv in fvs:
        if fv.row_index is not None:
            lines.setdefault((fv.label_name, fv.set_index), []).append(fv)
    filled: dict[str, list] = {}
    touched: list = []          # (fv, value, how, where) - the checklist items (auto_erp_items.py)

    def valid(label, v) -> bool:
        opts = info.options.get(label)
        return not _empty(v) and (not opts or str(v).strip() in opts)

    def set_value(fv, value, how, where):
        fv.extracted_value = value
        filled.setdefault(fv.label_name, []).append((where, value, how))
        touched.append((fv, value, how, where))

    def header_qty_unit(options):
        for label, fv in header.items():
            if label.strip().lower() in _QTY_UNIT_LABELS and valid(label, fv.value):
                return nearest_option(fv.value, options)
        return None

    def from_lines(options):
        c = Counter()
        for (label, _s), group in lines.items():
            lo = label.lower()
            if "unit" in lo or "quantity type" in lo:
                for fv in group:
                    hit = nearest_option(fv.value or "", options) if not _empty(fv.value) else None
                    if hit:
                        c[hit] += 1
        return c.most_common(1)[0][0] if c else None

    def pick(label, current, siblings, *, line: bool):
        options = info.options[label]
        if not _empty(current):
            hit = nearest_option(str(current), options)
            if hit:
                return hit, f'nearest choice for "{current}"'
        sib = Counter(nearest_option(str(s), options) for s in siblings if not _empty(s))
        sib.pop(None, None)
        if sib:
            return sib.most_common(1)[0][0], "same as the other lines"
        lo = label.lower()
        if line and ("unit" in lo or "quantity type" in lo):
            hit = header_qty_unit(options)
            if hit:
                return hit, "the job's quantity unit"
        if not line and "unit" in lo and "quantity" in lo:
            hit = from_lines(options)
            if hit:
                return hit, "the product lines' unit"
        if label in info.no_guess:
            return None, ""
        hit = info.most_used(label, options)
        if hit:
            return hit, "most used on this template's jobs"
        return options[0], "first choice"

    # Two business defaults, auto jobs only (4S, 2026-11-26) - before the list rules below, so a
    # field that also has a list of choices gets these values, not "the first choice":
    #   * Terms of Invoice not printed -> FOB, on every invoice of the job;
    #   * Country of Origin not printed (the job's Origin and every product line's) -> the
    #     shipper's country code (Supplier Country, else the AWB's country of shipment).
    for fv in (fvs if only_labels is None else []):
        if fv.corrected_value is None and _empty(fv.value) and fv.label_name.strip().lower() in _TOI_LABELS:
            set_value(fv, "FOB", "Terms of Invoice not on the invoice", f"invoice {fv.set_index}" if fv.set_index else "")
    shipper_cc = _shipper_country_code(header)
    if shipper_cc and only_labels is None:
        for fv in fvs:
            if fv.corrected_value is None and _empty(fv.value) and fv.label_name.strip().lower() in _ORIGIN_LABELS:
                set_value(fv, shipper_cc, "Country of Origin not printed - the shipper's country",
                          f"line {fv.row_index}" if fv.row_index is not None else "")

    # Product lines first, so an empty header quantity unit can take the lines' unit.
    for (label, set_index), group in lines.items():
        if label not in info.options or not wanted(label):
            continue
        for fv in sorted(group, key=lambda f: f.row_index):
            if fv.corrected_value is not None or valid(label, fv.value):
                continue
            value, how = pick(label, fv.value, [g.value for g in group if valid(label, g.value)], line=True)
            if value is not None:
                set_value(fv, value, how, f"line {fv.row_index}")
    for label, fv in header.items():
        if fv.corrected_value is not None or valid(label, fv.value) or not wanted(label):
            continue
        if label in info.options:
            value, how = pick(label, fv.value, [], line=False)
            if value is not None:
                set_value(fv, value, how, "")
        elif label in info.required and _empty(fv.value) and not _is_quotation(label):
            value = "0" if _numeric(label, info.past(label)) else "NA"
            set_value(fv, value, "placeholder", "")
    db.flush()
    if items is not None:
        from app.core.auto_erp_items import grouped_items

        items.extend(grouped_items(touched))

    notes = []
    for label, items in filled.items():
        vals = Counter((v, how) for _w, v, how in items)
        is_line = items[0][0].startswith("line")
        parts = [f"{v}" + (f" ({n} line{'s' if n > 1 else ''})" if is_line else "") + f", {how}"
                 for (v, how), n in vals.items()]
        notes.append(f"{label} = " + "; ".join(parts))
    return notes


def tariff_unit_labels(db: Session, job) -> set[str]:
    """The job's product-line fields that take the tariff's unit (ERP column rule tariff_unit_of)."""
    from app.core.erp_rules import tariff_unit_columns
    from app.models.template_group import TemplateGroup

    group = db.get(TemplateGroup, job.group_id) if job.group_id else None
    return {u["field"] for u in tariff_unit_columns(group)} if group is not None else set()


def fill_tariff_units(db: Session, job, items: list | None = None) -> list[str]:
    """Auto ERP, after the tariff step has settled each line's CTH: every product line of a
    tariff_unit_of field (app/core/erp_rules.py - the SQC unit) gets the Indian Customs Tariff's
    unit for its CTH, so the screen shows what goes to the ERP. Written as the extracted value; a
    person's correction stays (the workbook still sends the tariff's unit - complete_for_erp). A
    line whose CTH has no tariff unit is left as it is, for fill_job_values. Returns the note lines."""
    from app.core.customs_tariff import clean_cth, unit_of
    from app.core.erp_rules import tariff_unit_columns
    from app.models.job import JobFieldValue
    from app.models.template_group import TemplateGroup

    group = db.get(TemplateGroup, job.group_id) if job.group_id else None
    cols = tariff_unit_columns(group) if group is not None else []
    if not cols:
        return []
    labels = {u["field"] for u in cols} | {u["cth_field"] for u in cols}
    by_line = {(fv.label_name, fv.set_index or 1, fv.row_index): fv for fv in db.query(JobFieldValue).filter(
        JobFieldValue.job_id == job.id, JobFieldValue.row_index.isnot(None),
        JobFieldValue.label_name.in_(list(labels))).all()}
    filled: dict[str, list] = {}
    touched: list = []
    for u in cols:
        for (label, set_index, row_index), fv in sorted(by_line.items(), key=lambda kv: (kv[0][1], kv[0][2])):
            if label != u["field"] or fv.corrected_value is not None:
                continue
            c = by_line.get((u["cth_field"], set_index, row_index))
            cth = (c.value or "") if c is not None else ""
            unit = unit_of(db, cth)
            if not unit or (fv.value or "").strip().upper() == unit:
                continue
            how = f"the Indian Customs Tariff's unit for CTH {clean_cth(cth)}"
            fv.extracted_value = unit
            filled.setdefault(label, []).append((unit, how))
            touched.append((fv, unit, how, f"line {row_index}"))
    db.flush()
    if items is not None and touched:
        from app.core.auto_erp_items import grouped_items

        items.extend(grouped_items(touched))
    notes = []
    for label, got in filled.items():
        parts = [f"{v} ({n} line{'s' if n > 1 else ''}), {how}" for (v, how), n in Counter(got).items()]
        notes.append(f"{label} = " + "; ".join(parts))
    return notes
