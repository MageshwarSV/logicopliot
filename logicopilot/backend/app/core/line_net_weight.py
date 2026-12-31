"""A product line's SQC quantity in kilograms, when the invoice prints one net weight for all its products (29 Dec 2026).

JOB-CB7027 (4S Pharma): invoice SI3626403066 has two products and one "NET WT. 7,419.100 KGS". Its lines' SQC
Quantity (unit KGS) stayed blank and the ERP refused the job. The packing list prints the weight of every batch.

PIECES RD-0064 (30 Dec 2026): on 4S Sea Export the box is read as the line's quantity, so goods counted in pieces
       went in as that many kilograms (MUM/SE/0925: 21560 pieces, 21560 KGS; 60 jobs in 40 days). 4S typed the
       weight by hand on 96 others, on 92 of them the net weight of the papers. A box nobody typed that only repeats
       the number of pieces is no weight: it counts as blank here.

WHEN   every line of an invoice has a BLANK SQC Quantity and the unit KGS. One line that has a weight, from the
       document or typed, and the whole invoice is left alone: what the invoice itself says always comes first.
       An invoice without a net weight takes the one of its packing list.
HOW    1. one product: the invoice's net weight.
       2. more: the packing list's table is read, its rows are matched to the products by name, strength (20MG
          is never 80MG) and pack size, or by part number and quantity, and added up. Taken only when they make
          the invoice's net weight.
       3. no packing list that does: the net weight shared by quantity - a guess, shown "to check", so the job
          still goes in.
TONNES JOB-3CC26D (Carborundum, 31 Dec 2026): the tariff counts 69022020 in MTS, its other lines in KGS. The
       lines are weighed together and a line in MTS gets its kilograms / 1000 (4 sets of 6896 kg are 6.896, not 4).
NEVER  a job already in the ERP. Nothing here can stop or fail a job.
"""
from __future__ import annotations

import logging
import re
import tempfile
from decimal import Decimal, InvalidOperation
from pathlib import Path

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

SOURCE = "packing_weight"       # JobFieldValue.value_source: printed weights that add up
GUESS = "shared_weight"         # ... the net weight shared by quantity, "to check"
QUANTITY, UNIT = "sqc quantity", ("sqc quantity unit", "sqc unit")
PART = ("part number", "item_material_code", "material code")
KILOS = {"KG", "KGS", "KGM", "KILOGRAM", "KILOGRAMS"}
TONNES = {"MT", "MTS", "TON", "TONS", "TONNE", "TONNES"}    # the tariff's unit for some goods: kilograms / 1000
# words many products carry: never enough to call two of them the same
_COMMON = {"TABLET", "TABLETS", "CAPSULE", "CAPSULES", "EXTENDED", "DELAYED", "RELEASE", "INJECTION", "SOLUTION",
           "CALCIUM", "SODIUM", "HYDROCHLORIDE", "SUCCINATE", "COATED", "BOTTLE", "BOTTLES", "NORTHSTAR"}
MAX_PACKING_LISTS = 4           # read for one invoice
MAX_PAGES = 12                  # of one packing list or invoice
_ROWS = [
    {"label": "Product", "prompt": "The product's name as printed, with its strength and pack size.", "variations": ["Description", "Item"]},
    {"label": "Net Weight", "prompt": "The NET weight in kilograms of THIS row (Net Wt). Never the gross or the tare weight, "
                                     "never the total of the table. A plain number.", "variations": ["Net Wt", "N.W."]},
    {"label": "Part No", "prompt": "The part, item, material or drawing number printed for this row. Empty when none is.",
     "variations": ["Item Code", "Material No", "Drawing No"]},
    {"label": "Quantity", "prompt": "The number of pieces of this row. A plain number.", "variations": ["Qty", "Nos", "Pcs"]},
]


def number(value) -> Decimal | None:
    text = re.sub(r"[^\d.\-]", "", str(value or "").replace(",", "")).strip(".")
    try:
        got = Decimal(text)
    except InvalidOperation:
        return None
    return got if got > 0 else None


def _name(text: str | None) -> tuple[frozenset, frozenset, frozenset]:
    """What tells products apart: (strengths: 20MG; pack sizes: 1000S; the other words)."""
    text = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", (text or "").replace("'", "").replace("\u2019", "")).upper()
    strengths = {n + u for n, u in re.findall(r"(\d+(?:\.\d+)?)\s*(MG|MCG|ML|GM|G|IU)(?![A-Z])", text)}
    packs = set(re.findall(r"(?<![\d.])(\d+)\s?S(?![A-Z])", text))
    return frozenset(strengths), frozenset(packs), frozenset(re.findall(r"[A-Z]{5,}", text)) - _COMMON


def product_for(product: str, products: list[tuple]) -> tuple | None | bool:
    """The one product (a `_name` of the invoice's lines) a packing list row belongs to. None: no product
    of this invoice (one packing list can cover several invoices). False: more than one could be meant."""
    strengths, packs, words = _name(product)
    scores = {}
    for p in products:
        s, k, w = p
        same = sum(1 for x in words if any(x in y or y in x for y in w))
        if same and s == strengths and (k == packs or not k or not packs):
            scores[p] = same
    top = [p for p, n in scores.items() if n == max(scores.values())]
    return None if not top else top[0] if len(top) == 1 else False


def add_up(rows: list[dict], lines: dict[int, str], quantities: dict[int, Decimal | None],
           total: Decimal) -> tuple[dict[int, Decimal], bool] | None:
    """({line: kilograms}, every line printed on its own?) - only when each product of the invoice has a
    row and together they make its net weight. Lines of one same product share that product's weight."""
    products: dict[tuple, list[int]] = {}
    for row, text in lines.items():
        products.setdefault(_name(text), []).append(row)
    kilos: dict[tuple, Decimal] = {}
    for r in rows:
        kg = number(r.get("Net Weight"))
        if kg is None:
            continue
        p = product_for(r.get("Product") or "", list(products))
        if p is False:
            return None
        if p is not None:
            kilos[p] = kilos.get(p, Decimal(0)) + kg
    if set(kilos) != set(products) or abs(sum(kilos.values()) - total) > max(Decimal("0.1"), total / 1000):
        return None
    out: dict[int, Decimal] = {}
    for p, own in products.items():
        out.update(share(kilos[p], {r: quantities.get(r) for r in own}))
    return out, len(products) == len(lines)


def _codes(text: str | None) -> set[str]:
    """The part, drawing and material numbers in a text: words of 4 or more characters with a digit."""
    words = re.split(r"[\s,;:()\[\]\"']+", (text or "").upper())
    return {c for w in words if len(c := re.sub(r"[^A-Z0-9]", "", w)) >= 4 and re.search(r"\d", c)}


def _place(found: list[tuple], codes: dict[int, set[str]], quantities: dict[int, Decimal | None]) -> list[int] | None:
    """The line of each (codes, pieces, kilograms): by part number, else by a quantity only one line has; what
    is left over when one of each is left. None unless every one has a line and every line has one."""
    at: list[int | None] = []
    for own, qty, _kg in found:
        same = {row: sum(1 for a in own if any(a == b or (min(len(a), len(b)) > 5 and (a in b or b in a)) for b in have))
                for row, have in codes.items()}
        best = [row for row, n in same.items() if n and n == max(same.values())]
        if len(best) != 1:
            best = [row for row in (best or codes) if qty and quantities.get(row) == qty]
        at.append(best[0] if len(best) == 1 else None)
    left = [row for row in codes if row not in at]
    if at.count(None) == 1 and len(left) == 1:
        at[at.index(None)] = left[0]
    return at if None not in at and set(at) == set(codes) else None


def by_part(rows: list[dict], lines: dict[int, str], quantities: dict[int, Decimal | None],
            total: Decimal) -> dict[int, Decimal] | None:
    """{line: kilograms} of goods told apart by part number or quantity (_place), else by their order when the
    quantities are the same all the way down, else with the boxes of one part added up first. The rows must make
    the net weight - as the weight of the row, or of one piece."""
    read = [(r, kg, number(r.get("Quantity"))) for r in rows if (kg := number(r.get("Net Weight"))) is not None]
    fits = lambda kilos, part: abs(sum(kilos) - total) <= max(Decimal("0.1"), total / part)
    kilos = [kg for _r, kg, _q in read]
    if not fits(kilos, 1000):
        # The weight of one piece is printed rounded: 60 of 0.32 kg.
        if not all(q for _r, _kg, q in read) or not fits(kilos := [kg * q for _r, kg, q in read], 100):
            return None
    codes = {row: _codes(text) for row, text in lines.items()}
    found = [(_codes(f"{r.get('Product') or ''} {r.get('Part No') or ''}"), q, kg)
             for (r, _kg, q), kg in zip(read, kilos)]
    at = _place(found, codes, quantities)
    if at is None:
        order = sorted(lines)
        if len(found) == len(order) and all(quantities.get(row) == q for row, (_c, q, _kg) in zip(order, found)):
            at = order
    if at is None:
        parts: dict[tuple, list] = {}
        for (r, _kg, q), kg in zip(read, kilos):
            key = tuple(re.sub(r"[^A-Z0-9]", "", str(r.get(k) or "").upper()) for k in ("Part No", "Product"))
            parts.setdefault(key[:1] if key[0] else key, []).append((r, q, kg))
        found = [(_codes(" ".join(f"{r.get('Product') or ''} {r.get('Part No') or ''}" for r, _q, _kg in own)),
                  sum(q for _r, q, _kg in own) if all(q for _r, q, _kg in own) else None,
                  sum(kg for _r, _q, kg in own)) for own in parts.values()]
        at = _place(found, codes, quantities)
    if at is None:
        return None
    out: dict[int, Decimal] = {}
    for row, (_c, _q, kg) in zip(at, found):
        out[row] = out.get(row, Decimal(0)) + kg
    return out


def share(total: Decimal, quantities: dict[int, Decimal | None]) -> dict[int, Decimal]:
    """The total shared by quantity (equally when a quantity is missing); adds up exactly."""
    known = all(quantities.values())
    parts = {r: (q if known else Decimal(1)) for r, q in quantities.items()}
    whole, out = sum(parts.values()), {}
    rows = sorted(parts)
    for r in rows[:-1]:
        out[r] = (total * parts[r] / whole).quantize(Decimal("0.001"))
    out[rows[-1]] = total - sum(out.values())
    return out


def _read(doc, uploads: Path, tenant_id: str | None) -> list[dict]:
    """The packing list's rows, from its page pictures (scans have no text)."""
    import pymupdf

    from app.core.config import get_settings
    from app.core.extraction import extract_document_rows_from_images

    pdf = Path(doc.file_path or "")
    if not pdf.exists():
        pdf = uploads / pdf
    if pdf.suffix.lower() != ".pdf" or not pdf.exists():
        return []
    with tempfile.TemporaryDirectory() as tmp, pymupdf.open(pdf) as book:
        pages = []
        for i, page in enumerate(book):
            if i == MAX_PAGES:
                break
            pages.append(Path(tmp) / f"{i}.png")
            page.get_pixmap(dpi=200).save(pages[-1])
        return extract_document_rows_from_images(pages, _ROWS, model=get_settings().vision_engine_model,
                                                 tenant_id=tenant_id, skip_crate_table=True)


def _is_open(fv, line: dict, counts: set[Decimal]) -> bool:
    """No weight in this box: blank, or read as a number of pieces of the invoice (RD-0064). Of any of its lines:
    on 82 lines the counts slipped down by one (JOB-827577)."""
    if not (fv.value or "").strip():
        return True
    if fv.corrected_value is not None or fv.value_source:
        return False
    unit = next((u for f in line.get("quantity unit", []) if (u := (f.value or "").strip().upper().rstrip("."))), "")
    return bool(unit) and unit not in KILOS and number(fv.value) in counts


def fill(db: Session, job, *, reader=None) -> int:
    """Give the invoices' kilogram lines without a weight their weight. Returns how many lines were filled."""
    from app.core.config import get_settings
    from app.models.job import JobDocument, JobFieldValue
    from app.models.template_document import TemplateDocument

    if job.erp_status == "ok":
        return 0
    docs = (db.query(JobDocument, TemplateDocument.name)
            .join(TemplateDocument, TemplateDocument.id == JobDocument.template_document_id)
            .filter(JobDocument.job_id == job.id).all())
    values = db.query(JobFieldValue).filter(JobFieldValue.job_id == job.id).all()
    label = lambda fv: (fv.label_name or "").strip().lower()
    of_doc: dict[str, list] = {}
    for fv in values:
        if fv.job_document_id:
            of_doc.setdefault(fv.job_document_id, []).append(fv)
    head = lambda doc_id, name: next((fv.value for fv in of_doc.get(doc_id, [])
                                      if fv.row_index is None and label(fv) == name and fv.value), None)
    kilos_total = lambda doc_id: (number(head(doc_id, "net weight")) if (head(doc_id, "net weight unit") or "KGS")
                                  .strip().upper().rstrip(".") in KILOS else None)
    packing = [d for d, name in docs if "pack" in (name or "").lower()]
    invoices = [d for d, name in docs if "invoice" in (name or "").lower() and "pack" not in (name or "").lower()]
    seen: dict[str, list[dict]] = {}
    filled = 0
    for inv in invoices:
        lines: dict[int, dict] = {}
        for fv in of_doc.get(inv.id, []):
            if fv.row_index is not None:
                lines.setdefault(fv.row_index, {}).setdefault(label(fv), []).append(fv)
        # the same line's box of a field that belongs to no document (an AI field of the template)
        same = lambda row: [fv for fv in values if fv.job_document_id is None and fv.row_index == row
                            and label(fv) == QUANTITY and fv.set_index == inv.set_index]
        boxes = {r: v.get(QUANTITY, []) + same(r) for r, v in lines.items()}
        unit = lambda v: {(fv.value or "").strip().upper().rstrip(".") for u in UNIT for fv in v.get(u, [])}
        kilos = lambda v: bool(unit(v) & (KILOS | TONNES))
        quantities = {r: next((number(fv.value) for fv in v.get("quantity", [])), None) for r, v in lines.items()}
        counts = {q for q in quantities.values() if q}
        if not lines or any(not boxes[r] or not kilos(v) or any(not _is_open(fv, v, counts) for fv in boxes[r])
                            for r, v in lines.items()):
            continue
        total = kilos_total(inv.id)
        if total is None and not head(inv.id, "net weight"):
            own = [d for d in packing if len(invoices) == 1 or d.set_index == inv.set_index]
            weights = {w for d in own if (w := kilos_total(d.id)) is not None}
            total = weights.pop() if len(weights) == 1 else None
        if total is None:
            continue
        counted = [next((n for fv in boxes[r] if (n := number(fv.value))), None) for r in lines]
        if all(counted) and sum(counted) == total and not any(unit(v) & TONNES for v in lines.values()):
            continue                    # goods of one kilogram a piece: the count is the weight
        text = {r: next((fv.value or "" for fv in v.get("description", [])), "") for r, v in lines.items()}
        part = {r: " ".join(fv.value or "" for lb in PART for fv in v.get(lb, [])) for r, v in lines.items()}
        source, why, got = SOURCE, "the invoice's net weight - its only product", None
        if len(lines) == 1:
            got = {next(iter(lines)): total}
        else:
            # The packing list that says the same net weight first.
            order = sorted(packing, key=lambda d: number(head(d.id, "net weight")) != total)
            # Some invoices print the weight of each line themselves (JOB-827577).
            for d in [*order[:MAX_PACKING_LISTS], inv]:
                if d.id not in seen:
                    try:
                        seen[d.id] = reader(d) if reader else _read(d, Path(get_settings().uploads_dir), job.tenant_id)
                    except Exception:  # noqa: BLE001 - the next one, or the shared weight
                        logger.warning("job %s: document %s not read for weights", job.reference, d.id, exc_info=True)
                        seen[d.id] = []
                found = add_up(seen[d.id], text, quantities, total)
                got, each = found or (None, False)
                paper = "invoice" if d is inv else "packing list"
                why = f"added up from the {paper}; all lines make the net weight {total} KGS"
                if not each and (own := by_part(seen[d.id], {r: f"{text[r]} {part[r]}" for r in lines},
                                                quantities, total)):
                    got, each = own, True
                if got and not each:        # one product on two lines (batches): its weight shared by quantity
                    source, why = GUESS, why + "; the lines of one product share its weight - check them"
                if got:
                    break
        if not got:
            source, got = GUESS, share(total, quantities)
            why = (f"no weight per product found: the invoice's net weight {total} KGS shared by quantity "
                   "- check it on the packing list")
        for row, kg in got.items():
            if unit(lines[row]) & TONNES:
                kg = kg / 1000
            for fv in boxes[row]:
                fv.extracted_value = f"{kg:.6f}" if fv.job_document_id is None else f"{kg:.3f}"
                fv.value_source, fv.source_note = source, why
            filled += 1
        logger.info("job %s: net weight of %d line(s) - %s", job.reference, len(got), why)
    db.flush()
    return filled


def safe_fill(db: Session, job) -> int:
    try:
        with db.begin_nested():
            return fill(db, job)
    except Exception:  # noqa: BLE001 - never a reason to stop a job
        logger.exception("job %s: line net weights not filled", job.reference)
        return 0


def items_for(db: Session, job) -> list[dict]:
    """Checklist rows of the weights this module gave; a shared (guessed) one is "to check"."""
    from app.core.auto_erp_items import field_item
    from app.models.job import JobFieldValue

    from app.models.job import JobDocument

    sets = dict(db.query(JobDocument.id, JobDocument.set_index).filter(JobDocument.job_id == job.id).all())
    out: dict[tuple, dict] = {}
    for fv in db.query(JobFieldValue).filter(JobFieldValue.job_id == job.id,
                                             JobFieldValue.value_source.in_((SOURCE, GUESS))).all():
        # the invoice's own box and the template's AI box of the same line are one row
        key = (sets.get(fv.job_document_id) if fv.job_document_id else fv.set_index, fv.row_index, number(fv.value))
        if key in out:
            out[key]["fv_ids"].append(fv.id)
            continue
        item = field_item(fv.label_name, fv.value or "", fv.source_note or "", [fv], f"line {fv.row_index}")
        item["status"] = "confirm" if fv.value_source == GUESS else "suggested"
        out[key] = item
    return list(out.values())


def refresh_for_retry(db: Session, job) -> None:
    """The same before a failed Auto ERP job is sent again; the rows join its checklist."""
    if not safe_fill(db, job):
        return
    data = dict(job.auto_erp_items or {})
    old = [dict(i) for i in (data.get("items") or [])]
    have = {i.get("key") for i in old}
    data["items"] = old + [i for i in items_for(db, job) if i["key"] not in have]
    job.auto_erp_items = data
