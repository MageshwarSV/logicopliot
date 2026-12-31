"""Last checks on what a job sends to the ERP (29 Dec 2026, 4S failed jobs).

Export product lines (export_lines, read by jobs.entry_values_and_rows - the job screen keeps every line):
  * a line with no rate and no amount is text of the line above it, not a product (B225C5: the fabric of a
    garment; 316A91: a heading);
  * a line with an amount but no quantity and no rate whose text names a charge ("Packing Charges", C2528A)
    is the invoice's charge - only when the job's Packing FOB Amount already carries it.
Both only when the invoice's own total proves it: the products left (and the charge, less the job's discount)
add up to it to the cent. A product whose price was merely not read breaks the sum, so it stays and is asked for.

On a job of several invoices the job's packing / discount amount is the sum of all of them, and each INVOICES
row carried that whole sum. When the invoices' own figures add up to exactly it, each row gets its own part.

sample_sheet_sets: a filled-in example of an upload form ("Sample CSV FILE.xls", JOB-0A5BDF and 92986D: the
same two lines on both) is not an invoice of the shipment.

charge_bill_sets: a forwarder's bill read as an invoice of the shipment (RD-0030, JOB-CE90FC, JOB-BC0C84).

freight_page_sets: one page of the forwarder's freight bill read as an invoice of the shipment (JOB-5A3E96).

charge_lines: a charge printed among the goods of an import invoice (RD-0029, JOB-3F6B74, A56276, B4DDF8).

fill_import: a container number printed on the bill of lading but not read, and a package unit that only
counts pieces (NOS), which the ERP does not have as a package unit.

fill_export: a drawback number the invoice prints without its letter (761699, JOB-8998F9), sent as the ERP lists it.
"""
from __future__ import annotations

import logging
import os
import re

from sqlalchemy.orm import Session

from app.core.invoice_set_copies import _cents, _is_money

logger = logging.getLogger(__name__)

SOURCE = "entry_check"
_QTY, _RATE, _AMOUNT, _DESC, _TOTAL = "quantity", "Rate", "Product Amount", "description", "total_amount"
_PACKING, _DISCOUNT = "Packing FOB Amount", "Discount Amount"
_DBK = "DBK_Sr_No"
_CHARGE = re.compile(r"^\W*(?:packing|packaging|forwarding|handling|p\s*&\s*f)\b.{0,30}$", re.I)
_CONTAINER = re.compile(r"(?<![A-Z])([A-Z]{3}[UJZ])[\s./-]*(\d{6})[\s./-]*(\d)(?!\d)")


def _number(text) -> float | None:
    try:
        return float(re.sub(r"[^\d.\-]", "", str(text or "")))
    except ValueError:
        return None


def export_lines(job_fvs: list, invoice_sets: set) -> tuple[set, dict[int, dict[str, str]]]:
    """(lines that are not products as (set, row), {set: {label: this invoice's own part}})."""
    lines: dict[int, dict[int, dict[str, str]]] = {}
    totals: dict[int, int | None] = {}
    whole: dict[str, int] = {}
    for fv in job_fvs:
        s, v = fv.set_index or 1, (fv.value or "").strip()
        if fv.row_index is not None:
            row = lines.setdefault(s, {}).setdefault(fv.row_index, {})
            if fv.label_name in (_QTY, _RATE, _AMOUNT, _DESC) and v:
                row.setdefault(fv.label_name, v)
        elif fv.label_name == _TOTAL and v:
            totals.setdefault(s, _cents(v))
        elif fv.label_name in (_PACKING, _DISCOUNT) and v and not fv.set_index:
            whole[fv.label_name] = _cents(v) or 0
    sets = sorted(invoice_sets or {1})
    text: dict[int, set] = {}
    charge_rows: dict[int, set] = {}
    charge: dict[int, int] = {}
    less: dict[int, int] = {}
    for s in sets:
        good, c, total = 0, 0, totals.get(s)
        t_rows, c_rows = set(), set()
        for r, row in (lines.get(s) or {}).items():
            q, rate, amount = _number(row.get(_QTY)), _number(row.get(_RATE)), _cents(row.get(_AMOUNT))
            if q and rate and amount and abs(q * rate * 100 - amount) <= max(2, amount * 0.001):
                good += amount
            elif not row.get(_RATE) and not row.get(_AMOUNT):
                if row:
                    t_rows.add((s, r))
            elif amount and not row.get(_RATE) and not row.get(_QTY) and _CHARGE.match(row.get(_DESC, "")):
                c += amount
                c_rows.add((s, r))
            else:
                return set(), {}        # a line half read: nothing is judged on this job
        if not good or total is None or total > good + c:
            return set(), {}
        text[s], charge_rows[s], charge[s], less[s] = t_rows, c_rows, c, good + c - total
    if sum(less.values()) != 0 and sum(less.values()) != whole.get(_DISCOUNT, 0):
        return set(), {}
    dead = set().union(*text.values())
    own: dict[int, dict[str, str]] = {}
    if sum(charge.values()) and sum(charge.values()) == whole.get(_PACKING, 0):
        dead |= set().union(*charge_rows.values())
        for s in sets:
            own.setdefault(s, {})[_PACKING] = f"{charge[s] / 100:.2f}"
    if sum(less.values()):
        for s in sets:
            own.setdefault(s, {})[_DISCOUNT] = f"{less[s] / 100:.2f}"
    return dead, (own if len(sets) > 1 else {})


def sample_sheet_sets(db: Session, job_fvs: list, invoice_sets: set) -> set[int]:
    """Invoice sets read from an Excel sheet of a file named "sample" that states no money at all, beside
    an invoice that does."""
    from app.models.job import JobDocument

    money: set[int] = set()
    docs: dict[int, set] = {}
    for fv in job_fvs:
        if fv.set_index not in invoice_sets:
            continue
        if fv.job_document_id:
            docs.setdefault(fv.set_index, set()).add(fv.job_document_id)
        if _is_money(fv.label_name) and _cents(fv.value):
            money.add(fv.set_index)
    out = set()
    for s in (invoice_sets - money) if money else ():
        files = db.query(JobDocument).filter(JobDocument.id.in_(docs.get(s) or [""])).all()
        if files and all(d.sheet_name and re.search(r"(?<![a-z])sample(?![a-z])", (d.original_name or "").lower())
                         for d in files):
            out.add(s)
    return out


_CHARGE_LINE = re.compile(r"\b(?:freight|fees?|charges?|surcharge|clearance|handling|documentation)\b", re.I)
_CTH = ("CTH", "Dump CTH Number", "Document CTH", "RITC")
_GOODS_CODE = re.compile(r"^\s*(?!99)\d")          # 99xxxx is a service code (SAC), never a customs tariff heading
_IMPORT_DESC, _PARTS = "product_description", ("item_material_code", "Customer Part code")
_NUMBER = re.compile(r"^invoice\s*(?:no|number)\b", re.I)


def charge_bill_sets(job_fvs: list, invoice_sets: set) -> set[int]:
    """Import invoice sets that are a carrier's or forwarder's bill: no invoice number was read, and every line
    names a charge and has neither a part code nor a CTH (a service code 99xxxx is none). Only beside an invoice with a line that has a CTH -
    a job never loses its only goods. Anything less clear stays, for a person to see."""
    lines: dict[int, dict[int, dict[str, str]]] = {}
    numbered: set[int] = set()
    for fv in job_fvs:
        v = (fv.value or "").strip()
        if fv.set_index not in invoice_sets or not v:
            continue
        if fv.row_index is not None:
            lines.setdefault(fv.set_index, {}).setdefault(fv.row_index, {})[fv.label_name] = v
        elif _NUMBER.match(fv.label_name or ""):
            numbered.add(fv.set_index)
    goods = {s for s, rows in lines.items() if any(_GOODS_CODE.match(row.get(c, "")) for row in rows.values() for c in _CTH)}
    if not goods:
        return set()
    out = set()
    for s in set(lines) - goods - numbered:
        named = [row for row in lines[s].values() if row.get(_IMPORT_DESC)]
        if named and all(_CHARGE_LINE.search(row[_IMPORT_DESC]) for row in named) \
                and not any(row.get(p) for row in lines[s].values() for p in _PARTS):
            out.add(s)
    return out


_SHARED_LINES = 8      # a letterhead, the customer and the bill's own number and date - two companies never share that


def freight_page_sets(db: Session, job, job_fvs: list, invoice_sets: set) -> set[int]:
    """Import invoice sets that are a page of the freight bill already in the freight slot: "INVOICE DRAFT, page
    2 of 2" of Scan Global's bill, where page 1 has the charges (JOB-5A3E96, 30 Dec 2026: the ERP refused the
    whole entry, invoice 2 has no value and no supplier).

    Left out only when all of it holds: nothing but charges was read in the set (no money, part code or CTH);
    another invoice of the job has goods; the page prints the same invoice number and the same letterhead lines as
    the freight paper without being the same page; and that paper prints a bill number of this shipment. An invoice
    whose lines were merely not read meets none of the last two, so it stays and is asked for."""
    from app.core.freight_source import _is_freight_slot
    from app.core.house_bill import page_texts
    from app.models.job import JobDocument
    from app.models.template_document import TemplateDocument

    goods: set[int] = set()
    number: dict[int, str] = {}
    bills: set[str] = set()
    for fv in job_fvs:
        v = (fv.value or "").strip()
        if not v:
            continue
        if fv.row_index is None and re.search(r"(?i)\b(?:hbl|mbl|hawb|mawb)\b", fv.label_name or "") \
                and len(re.sub(r"\W", "", v)) >= 6:
            bills.add(v)
        if fv.set_index not in invoice_sets:
            continue
        if fv.row_index is None and _NUMBER.match(fv.label_name or ""):
            number.setdefault(fv.set_index, v)
        if (_is_money(fv.label_name) and _cents(v)) or (fv.row_index is not None and (
                fv.label_name in _PARTS or (fv.label_name in _CTH and _GOODS_CODE.match(v))
                or (fv.label_name == _IMPORT_DESC and not _CHARGE_LINE.search(v)))):
            goods.add(fv.set_index)
    if not goods or not bills or not (invoice_sets - goods) & set(number):
        return set()

    def lines(text: str) -> set[str]:
        return {re.sub(r"\s+", " ", ln).strip().upper() for ln in text.split("\n") if len(ln.strip()) > 5}

    docs = (db.query(JobDocument, TemplateDocument)
            .join(TemplateDocument, TemplateDocument.id == JobDocument.template_document_id)
            .filter(JobDocument.job_id == job.id).all())
    freight = []
    for jd, td in docs:
        if _is_freight_slot(td.name, td.doc_type):
            text = "\n".join(page_texts(jd))
            if any(b in text for b in bills):
                freight.append((text, lines(text)))
    out = set()
    for s in (invoice_sets - goods) & set(number) if freight else ():
        pages = [t for jd, td in docs if jd.set_index == s and (td.doc_type or "").strip().lower() == "invoice"
                 for t in page_texts(jd)]
        if pages and all(any(number[s] in ftext and len(lines(t) & flines) >= _SHARED_LINES and lines(t) - flines
                             for ftext, flines in freight) for t in pages):
            out.add(s)
    return out


# A description made of these words only, one of them a charge, is a charge - "PACKED AND DELIVERED AIR FREIGHT".
# One word more ("PACKING TAPE", "SHIPPING CAP", "EXPORT PACKAGING", "RETURNABLE PACKAGING CRATES") is goods.
_CHARGE_NOUN = {"freight", "fee", "fees", "charge", "charges", "cost", "costs", "surcharge", "surcharges", "postage",
                "handling", "insurance"}
_CHARGE_WORDS = _CHARGE_NOUN | {
    "air", "sea", "ocean", "inland", "international", "domestic", "shipping", "shipment", "shipped", "delivery", "delivered",
    "packing", "packaging", "packed", "transport", "transportation", "courier", "forwarding", "documentation", "document",
    "customs", "clearance", "fuel", "security", "admin", "bank", "misc", "miscellaneous", "other", "export", "import",
    "service", "order", "pickup", "d", "o", "cc", "and", "for", "of", "the"}
_MISC_LINE = re.compile(r"^\W*misc(?:\.|ellaneous)?\s+(?:charges?|fees?|costs?)\W*$", re.I)
_CHARGE_PART = re.compile(r"freight|fracht|versand", re.I)


def is_charge(description: str, part: str = "") -> bool:
    words = re.findall(r"[^\W\d_]+", (description or "").lower())
    if not set(words) & _CHARGE_NOUN:
        return False
    # "SHIPPING HANDLING TEREX", part TEREX-FREIGHT: the seller's own part number calls it freight.
    return set(words) <= _CHARGE_WORDS or bool(_CHARGE_PART.search(part or ""))


def charge_lines(job_fvs: list) -> tuple[set, dict[int, str]]:
    """(import lines that are a charge, not goods, as (set, row), {set: amount of its line named "misc charges"}).

    4S, 30 Dec 2026: a charge among the products is not a product, and its money goes nowhere - only a line that
    says misc charges is the misc charge. An invoice whose every line is a charge is left as it is."""
    lines: dict[int, dict[int, dict[str, str]]] = {}
    for fv in job_fvs:
        if fv.row_index is not None and (fv.value or "").strip():
            lines.setdefault(fv.set_index or 1, {}).setdefault(fv.row_index, {}).setdefault(fv.label_name, fv.value.strip())
    out: set = set()
    misc: dict[int, str] = {}
    for s, rows in lines.items():
        named = {r: row for r, row in rows.items() if row.get(_IMPORT_DESC)}
        mine = {r for r, row in named.items()
                if is_charge(row[_IMPORT_DESC], " ".join(row.get(p, "") for p in _PARTS))}
        if not mine or len(mine) == len(named):
            continue
        out |= {(s, r) for r in mine}
        amount = sum(_cents(named[r].get("product_amount")) or 0 for r in mine if _MISC_LINE.match(named[r][_IMPORT_DESC]))
        if amount:
            misc[s] = f"{amount / 100:.2f}"
    return out, misc


def container_ok(number: str) -> bool:
    """ISO 6346: the last digit is worked out from the ten characters before it."""
    values, n = {}, 10
    for ch in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
        n += 1 if n % 11 == 0 else 0
        values[ch] = n
        n += 1
    total = sum((values.get(ch) if ch.isalpha() else int(ch)) * 2 ** i for i, ch in enumerate(number[:10]))
    return total % 11 % 10 == int(number[10])


def containers_in(text: str) -> list[str]:
    found = ["".join(m.groups()) for m in _CONTAINER.finditer((text or "").upper())]
    return [n for n in dict.fromkeys(found) if container_ok(n)]


def _pdf_text(path: str) -> str:
    if not path or not path.lower().endswith(".pdf") or not os.path.exists(path):
        return ""
    import fitz

    with fitz.open(path) as doc:
        return "\n".join(page.get_text() for page in doc)


def _fill_import(db: Session, job, items: list | None) -> list[str]:
    from app.core.auto_erp_items import field_item
    from app.models.job import JobDocument, JobFieldValue
    from app.models.template_group import TemplateGroup

    group = db.get(TemplateGroup, job.group_id) if job.group_id else None
    if group is None or "import" not in (group.mode or "").lower():
        return []
    notes: list[str] = []

    def put(fvs: list, value: str, why: str) -> None:
        for fv in fvs:
            fv.extracted_value, fv.value_source, fv.source_note = value, SOURCE, why
        notes.append(f"{fvs[0].label_name} = {value} ({why})")
        if items is not None:
            row = field_item(fvs[0].label_name, value, why, fvs)
            row["status"] = "confirm"
            items[:] = [i for i in items if i.get("label") != fvs[0].label_name]
            items.append(row)

    fvs = db.query(JobFieldValue).filter(JobFieldValue.job_id == job.id, JobFieldValue.label_name.in_(
        ["Package Unit", "container_number"])).all()
    unit = [fv for fv in fvs if fv.label_name == "Package Unit"]
    if unit and all(fv.corrected_value is None and (fv.value or "").strip().upper() in ("NOS", "UNT") for fv in unit):
        put(unit, "PKG", f"the ERP has no package unit {unit[0].value.strip()} - please check")
    boxes = [fv for fv in fvs if fv.label_name == "container_number"]
    if len(boxes) == 1 and boxes[0].corrected_value is None and not (boxes[0].value or "").strip():
        doc = db.get(JobDocument, boxes[0].job_document_id) if boxes[0].job_document_id else None
        found = containers_in(_pdf_text(doc.file_path)) if doc else []
        if len(found) == 1:
            put(boxes, found[0], "printed on the bill of lading, not read the first time - please check")
    if notes:
        db.flush()
    return notes


def _fill_export(db: Session, job, items: list | None) -> list[str]:
    """The ERP's drawback master lists a number with its rate column, "761699B"; many invoices print "761699", and
    the ERP then refuses the whole entry. Of 257 numbers it accepted, 256 end in B. A number it already took as
    printed stays as printed; every other one gets the letter - also one it has never seen: a bare number it does
    not list is refused anyway (870811, Rane, JOB-1E8DBD, 31 Dec 2026)."""
    from sqlalchemy import func

    from app.core.auto_erp_items import field_item
    from app.models.job import Job, JobFieldValue
    from app.models.template_group import TemplateGroup

    group = db.get(TemplateGroup, job.group_id) if job.group_id else None
    if group is None or "export" not in (group.mode or "").lower():
        return []
    bare = [fv for fv in db.query(JobFieldValue).filter(JobFieldValue.job_id == job.id, JobFieldValue.label_name == _DBK).all()
            if fv.corrected_value is None and re.fullmatch(r"\d{4,8}", (fv.value or "").strip())]
    if not bare:
        return []
    taken = func.coalesce(JobFieldValue.corrected_value, JobFieldValue.extracted_value)
    numbers = {fv.value.strip() for fv in bare}
    known = {v for (v,) in db.query(taken).join(Job, Job.id == JobFieldValue.job_id).filter(
        Job.tenant_id == job.tenant_id, Job.gk2_status == "submitted", JobFieldValue.label_name == _DBK,
        taken.in_(numbers | {n + "B" for n in numbers})).distinct().all()}
    notes: list[str] = []
    for number in sorted(n + "B" for n in numbers if n + "B" in known or n not in known):
        fvs = [fv for fv in bare if fv.value.strip() + "B" == number]
        why = f"the ERP lists drawback number {number[:-1]} as {number} - please check"
        for fv in fvs:
            fv.extracted_value, fv.value_source, fv.source_note = number, SOURCE, why
        notes.append(f"{_DBK} = {number} ({why})")
        if items is not None:
            row = field_item(_DBK, number, why, fvs)
            row["status"] = "confirm"
            items[:] = [i for i in items if i.get("label") != _DBK]
            items.append(row)
    if notes:
        db.flush()
    return notes


def safe_fill_import(db: Session, job, items: list | None = None) -> list[str]:
    """_fill_import and _fill_export (each looks at the job's own mode), which can never stop an ERP entry."""
    try:
        with db.begin_nested():
            return _fill_import(db, job, items) + _fill_export(db, job, items)
    except Exception:  # noqa: BLE001
        logger.exception("job %s: import values not checked", getattr(job, "reference", ""))
        return []


def refresh_for_retry(db: Session, job) -> list[str]:
    """The same before a failed Auto ERP job is sent again."""
    data = dict(job.auto_erp_items or {})
    items = [dict(i) for i in (data.get("items") or [])]
    notes = safe_fill_import(db, job, items)
    if notes:
        data["items"] = items
        job.auto_erp_items = data
    return notes
