"""A job's own documents, ready for an ERP that takes them one by one (Mageshwar, 30 Dec 2026).

Live IMPEX keeps a shipment's papers on the job's eSanchit tab: Add, a small form (level, document
type code, reference number, date of issue), the file, Save - once per document. A job rarely has
every document, and one with nine invoices has nine of them, so a script cannot simply list four
uploads. It records the form ONCE, inside a step:

    {"action": "each_document", "value": "Invoice", "then_steps": [ ...the form... ]}

and the robot runs those steps once for every Invoice on the job - none at all when it has none.
Which documents, which type code, which level: all of it is in the script, nothing is in here.

Inside then_steps:
    upload "Invoice" (what the recorder's Pre-alert documents card writes)   this copy's file
    [[Document > Invoice No]]   that field as read from THIS document; when the document does not
                                carry it, from its own invoice; then the job's value.
    book_sheet / book_match / book_text on the step: the row this document belongs to in the
    Excel that was imported into the ERP - "INVOICES", matched on "Invoice_No". Every column of
    it is then a field ([[Document > Invoice_Date]]), and [[Document > Excel text]] is book_text
    filled from it: "[#{InvSrNo:0>4}] {Invoice_No}" is how Live IMPEX names an invoice.
    An IF / ELSE closes what a form left open; a step in it with `not_saved` says that finding
    the form still open means the ERP did not take this document.

The file is made fit for the ERP first (paper_pdf.py): Excel / Word become a PDF, and a file over
the step's `max_mb` (default 4, Live IMPEX's own limit) is made smaller without becoming hard to
read, or filed in parts. One that still cannot go in is left out, and the run says so - the job
itself is never failed for a paper.
A script without an each_document step never reaches any of this."""
from __future__ import annotations

import copy
import logging
import re
from pathlib import Path

logger = logging.getLogger(__name__)

ACTION = "each_document"
DEFAULT_MAX_MB = 4.0
NOTES = "_document_notes > "       # values[NOTES + label]: what was left out, and why
_FIELD = "[[Document > "
_PDF_LIKE = {".pdf"}


def blocks(steps) -> list[dict]:
    """Every each_document step of a script, also inside an IF / ELSE."""
    out: list[dict] = []
    for st in steps or []:
        if not isinstance(st, dict) or st.get("disabled"):
            continue
        if st.get("action") == ACTION:
            out.append(st)
            continue
        for key in ("then_steps", "else_steps"):
            out += blocks(st.get(key))
    return out


def name_of(label: str, n: int) -> str:
    """The name the n-th document of a label is attached under: "Invoice", "Invoice #2", ..."""
    return label if n == 1 else f"{label} #{n}"


def _max_bytes(step: dict) -> int:
    try:
        mb = float(step.get("max_mb") or DEFAULT_MAX_MB)
    except (TypeError, ValueError):
        mb = DEFAULT_MAX_MB
    return int(mb * 1024 * 1024)


# --- the file ---------------------------------------------------------------------------------

def fit_file(src: Path, name: str, out_dir: Path, limit: int, sheet: str | None = None) -> list[Path]:
    """`src` as a PDF of at most `limit` bytes - or, when it cannot be that small and stay
    readable, as parts that are (paper_pdf.py). Raises RuntimeError with the reason."""
    from app.core import office_convert as oc
    from app.core import paper_pdf

    out_dir.mkdir(parents=True, exist_ok=True)
    stem = paper_pdf.safe_stem(name)
    work = out_dir / "_work" / stem
    pdf, ext = src, src.suffix.lower()
    if ext in oc.EXCEL_EXTS:
        pdf = paper_pdf.excel_to_pdf(src, sheet, work)
    elif ext in oc.OFFICE_EXTS:
        pdf = oc.convert_word_to_pdf(src, work, work)
    elif ext not in _PDF_LIKE:
        from app.core.image_convert import to_pdf

        _n, data = to_pdf(src.name, src.read_bytes())
        pdf = out_dir / f"{stem}-picture.pdf"
        pdf.write_bytes(data)
    if pdf.stat().st_size <= 0:
        raise RuntimeError("the file is empty")
    return paper_pdf.under(pdf, limit, out_dir, stem)


# --- the job ----------------------------------------------------------------------------------

def _norm(value) -> str:
    return re.sub(r"[^a-z0-9]", "", str(value or "").lower())


def _own_values(fvs, jd) -> dict[str, str]:
    """{field: value} printed on this one document (header fields, not table rows)."""
    out: dict[str, str] = {}
    for fv in fvs:
        if fv.row_index is not None:
            continue
        if fv.job_document_id != jd.id and not (
                fv.job_document_id is None and fv.template_document_id
                and fv.template_document_id == jd.template_document_id
                and fv.set_index == jd.set_index):
            continue
        val = fv.corrected_value if fv.corrected_value is not None else fv.extracted_value
        if str(val or "").strip():
            out.setdefault(fv.label_name, str(val).strip())
    return out


def _invoice_for(own: dict, invoices: list[dict], field: str) -> dict:
    """The invoice a document belongs to: the one whose number it prints; else the only one."""
    mine = _norm(own.get(field))
    if mine:
        return next((inv for inv in invoices if _norm(inv.get(field)) == mine), {})
    if len(invoices) == 1:
        return invoices[0]
    # It prints no number: the one invoice with the same total quantity, else the same weight.
    for what in ("quantity", "gross", "net w"):
        same = [inv for inv in invoices if any(
            what in name.lower() and _amount(val) and _amount(val) == _amount(inv.get(name))
            for name, val in own.items())]
        if len(same) == 1:
            return same[0]
    return {}


def _amount(value) -> float:
    try:
        return round(float(str(value or "").replace(",", "")), 3)
    except ValueError:
        return 0.0


def _book_rows(path, sheet: str) -> list[dict]:
    """The rows of one sheet of the import workbook, {column heading: text}."""
    import openpyxl

    book = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        name = next((n for n in book.sheetnames if n.strip().lower() == sheet.strip().lower()), None)
        if name is None:
            return []
        rows = book[name].iter_rows(values_only=True)
        heads = [str(h or "").strip() for h in next(rows, ())]
        return [{h: str(v).strip() for h, v in zip(heads, row) if h and str(v or "").strip()}
                for row in rows if any(str(v or "").strip() for v in row)]
    finally:
        book.close()


def _named_row(rows: list[dict], column: str, number) -> dict | None:
    """The row whose number a document prints - alone, in a list ("A-1, A-2") or as a range
    ("STI-426121429-32" for four invoices): then the first one it names."""
    by = {_norm(r.get(column)): r for r in reversed(rows) if _norm(r.get(column))}
    if _norm(number) in by:
        return by[_norm(number)]
    for part in re.split(r"[,;&\n]|\band\b", str(number), flags=re.I):
        if _norm(part) in by:
            return by[_norm(part)]
    span = re.fullmatch(r"\s*(.*\d)\s*(?:-|~|\bto\b)\s*(\d{1,4})\s*", str(number), flags=re.I)
    if span:
        first, end = _norm(span[1]), span[2]
        if first in by and first[:-len(end)] + end in by:      # both ends are invoices of this job
            return by[first]
    return None


def _one_letter_off(a, b) -> bool:
    a, b = _norm(a), _norm(b)
    return len(a) == len(b) >= 8 and sum(x != y for x, y in zip(a, b)) == 1


def _book_values(step: dict, rows: list[dict], number: str | None) -> dict[str, str]:
    """The workbook row one document belongs to. An invoice that prints a number no row has gets
    none (it must not be filed under another invoice); a document that prints none gets the first.

    With only one row there is no other to mix it up with, so two more documents get it
    (31 Dec 2026: the ERP refused them for an empty box):
    - one that goes WITH the invoice, like a packing list whose number was a customer's typo;
    - one filed under the job, like a waybill whose date was not read. It keeps the number it
      prints, unless that is one letter off the job's own (a misread)."""
    column = str(step.get("book_match") or "")
    if column and _norm(number):
        row = _named_row(rows, column, number)
        if row is None and len(rows) == 1:
            kind = str(step.get("value") or "").strip().lower()
            own_kind = kind in ("", str(step.get("match_document") or "Invoice").strip().lower())
            if not own_kind:
                row = rows[0]
            elif not step.get("book_text"):
                row = rows[0] if _one_letter_off(rows[0].get(column), number) \
                    else {**rows[0], column: str(number).strip()}
    else:
        row = rows[0] if rows else None
    if not row:
        return {}
    out = dict(row)
    if step.get("book_text"):
        try:
            out["Excel text"] = str(step["book_text"]).format_map(row)
        except (KeyError, ValueError, IndexError) as exc:
            logger.warning("book_text %r could not be filled: %s", step["book_text"], exc)
    return out


def prepare(db, job, steps, uploads: dict, values: dict, out_dir) -> None:
    """Put this job's documents into `uploads` and their fields into `values`, for the
    each_document steps of its script. Nothing is touched when the script has none."""
    wanted = blocks(steps)
    if not wanted:
        return
    from app.models.job import JobDocument, JobFieldValue
    from app.models.template_document import TemplateDocument

    out = Path(out_dir) / "documents"
    names = {d.id: d.name for d in db.query(TemplateDocument).filter(
        TemplateDocument.group_id == job.group_id).all()}
    docs = [d for d in db.query(JobDocument).filter(JobDocument.job_id == job.id).all()
            if d.file_path and Path(d.file_path).exists()]
    docs.sort(key=lambda d: (d.file_index or 0, d.set_index or 0, d.id))
    fvs = db.query(JobFieldValue).filter(JobFieldValue.job_id == job.id).all()
    own = {d.id: _own_values(fvs, d) for d in docs}
    done: set[str] = set()
    for step in wanted:
        label = str(step.get("value") or "").strip()
        if not label or label.lower() in done:
            continue
        done.add(label.lower())
        # The plain name held the raw file; from here on it is this document's prepared one.
        for key in [k for k in uploads if k.strip().lower() == label.lower()]:
            uploads.pop(key)
        pair = str(step.get("match_field") or "Invoice No")
        invoices = [own[d.id] for d in docs if (names.get(d.template_document_id) or "").strip()
                    .lower() == str(step.get("match_document") or "Invoice").lower()]
        rows: list[dict] = []
        if step.get("book_sheet") and uploads.get("excel_import"):
            try:
                rows = _book_rows(uploads["excel_import"], str(step["book_sheet"]))
            except Exception as exc:  # noqa: BLE001 - the job's entry never depends on this
                logger.warning("job %s: %s not read from its Excel: %s", job.reference,
                               step["book_sheet"], exc)
        n = 0
        for d in docs:
            if (names.get(d.template_document_id) or "").strip().lower() != label.lower():
                continue
            shown = d.original_name or Path(d.file_path).name
            try:
                paths = fit_file(Path(d.file_path), name_of(label, n + 1), out,
                                 _max_bytes(step), d.sheet_name)
            except Exception as exc:  # noqa: BLE001 - one bad file never costs the job its entry
                logger.warning("job %s: %s left out: %s", job.reference, shown, exc)
                said = f"{shown} not attached: {exc}"
                values[NOTES + label] = "; ".join(filter(None, [values.get(NOTES + label), said]))
                continue
            mine = {**_invoice_for(own[d.id], invoices, pair), **own[d.id]}
            mine = {**mine, **_book_values(step, rows, mine.get(pair))}
            for path in paths:          # more than one: a document too big for one form
                n += 1
                name = name_of(label, n)
                uploads[name] = str(path)
                for field, val in mine.items():
                    values[f"{name} > {field}"] = val


# --- the run ----------------------------------------------------------------------------------

def _bind(step: dict, label: str, name: str, values: dict, tag: str, tidy: bool = False) -> dict:
    out = copy.deepcopy(step)
    out["_paper"] = tag
    if tidy:
        out["_tidy"] = True      # a step inside an IF / ELSE: it still runs when the form failed
    if out.get("action") == "upload" and str(out.get("value") or "").strip().lower() == label.lower():
        out["value"] = name
    for key in ("value", "field_label"):
        raw = out.get(key)
        if not isinstance(raw, str):
            continue
        field = None
        if raw.startswith(_FIELD) and raw.endswith("]]"):
            field = raw[len(_FIELD):-2].strip()
        elif key == "field_label" and raw.startswith("Document > "):
            field = raw[len("Document > "):].strip()
        if field is None:
            continue
        mine = f"{name} > {field}"
        # The job's own value only when the document (and its invoice) has none.
        use = mine if str(values.get(mine) or "").strip() else field
        out[key] = f"[[{use}]]" if key == "value" else use
    for key in ("then_steps", "else_steps", "row_steps", "end_steps"):
        if out.get(key):
            out[key] = [_bind(s, label, name, values, tag, tidy or step.get("action") == "if_else")
                        for s in out[key]]
    return out


def extra_seconds(added: list[dict]) -> int:
    """More time for a run whose documents added these steps, at most 20 minutes a time. A job with
    9 documents was cut off by the 10 minute limit after its last save, before Save & Close, which
    leaves the job locked in the ERP (30 Dec 2026). A step that hangs is still stopped by its own
    limit (browser.STALL_SECONDS)."""
    return min(1200, 5 * len(added))


def copies(step: dict, uploads: dict | None, values: dict | None) -> tuple[list[dict], str]:
    """(the steps to run in place of an each_document step, a sentence for the log)."""
    label = str(step.get("value") or "").strip()
    have = {k.strip().lower(): k for k in (uploads or {})}
    out: list[dict] = []
    n = 0
    while label and name_of(label, n + 1).lower() in have:
        n += 1
        name = have[name_of(label, n).lower()]
        out += [_bind(s, label, name, values or {}, name) for s in step.get("then_steps") or []]
    left = (values or {}).get(NOTES + label) or ""
    say = f"{label}: {n} document{'' if n == 1 else 's'} to attach" if n else \
        f"{label}: none to attach on this job"
    return out, say + (f" ({left})" if left else "")


_DOES = {"autocomplete", "check", "click", "double_click", "fill", "pick_date", "radio", "select",
         "submit", "upload"}


def may_skip(step: dict, captured: dict) -> bool:
    """A box of ONE document's form the ERP will not take: leave that document out and go on, so the
    other documents still go in and the job is closed properly (stopping there left MAA/SE/04497
    and 04498 open, which locks them). Only once the ERP gave the job its number - without one the
    job itself was not saved, and the run must stop and say so."""
    number = str(((captured or {}).get("ERP_Job_No") or {}).get("value") or "")
    return bool(step.get("_paper")) and not step.get("_tidy") and any(c.isdigit() for c in number)


def unfinished(steps: list, upto: int, executed: set) -> set[str]:
    """Documents one of whose own steps, before `upto`, did not happen."""
    return {s["_paper"] for k, s in enumerate(steps[:upto])
            if s.get("_paper") and (
                (s.get("not_saved") and k in executed)
                or (s.get("action") in _DOES and k not in executed and not s.get("_tidy")
                    and not s.get("is_optional") and not s.get("disabled")))}


def summary(steps: list, executed: set, said: list[str]) -> dict | None:
    """What the completed screen shows: which documents went in, which did not."""
    if not said:
        return None
    tags = list(dict.fromkeys(s["_paper"] for s in steps if s.get("_paper")))
    bad = unfinished(steps, len(steps), executed)
    parts = [f"Attached: {', '.join(t for t in tags if t not in bad)}"
             if any(t not in bad for t in tags) else "Attached: none"]
    if bad:
        parts.append(f"Not attached, add by hand: {', '.join(t for t in tags if t in bad)}")
    parts += [s for s in said if "none to attach" in s or "not attached" in s]
    return {"label": "Documents in the ERP", "value": ". ".join(parts), "kind": "text",
            "description": "The job's documents the robot attached in the ERP.", "usage": "output"}
