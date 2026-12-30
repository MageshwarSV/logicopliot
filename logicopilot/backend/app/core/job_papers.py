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

The file is made fit for the ERP first: Excel / Word become a PDF, and a file over the step's
`max_mb` (default 4, Live IMPEX's own limit) is made smaller. One that cannot be made to fit is
left out, and the run says so - the job itself is never failed for a paper.
A script without an each_document step never reaches any of this."""
from __future__ import annotations

import copy
import logging
import re
import subprocess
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

def _smaller(src: Path, out: Path, limit: int) -> Path | None:
    """`src` re-written under `limit` bytes, or None. Pictures are brought down in steps and never
    below 110 dpi: a paper nobody can read is worse than one that is missing."""
    for dpi in (200, 150, 110):
        try:
            subprocess.run(
                ["gs", "-q", "-dNOPAUSE", "-dBATCH", "-dSAFER", "-sDEVICE=pdfwrite",
                 "-dCompatibilityLevel=1.5", "-dDetectDuplicateImages=true",
                 "-dDownsampleColorImages=true", "-dDownsampleGrayImages=true",
                 "-dDownsampleMonoImages=true", "-dColorImageDownsampleThreshold=1.0",
                 "-dGrayImageDownsampleThreshold=1.0",
                 f"-dColorImageResolution={dpi}", f"-dGrayImageResolution={dpi}",
                 f"-dMonoImageResolution={max(dpi, 200)}", f"-sOutputFile={out}", str(src)],
                check=True, timeout=120, capture_output=True)
        except (OSError, subprocess.SubprocessError) as exc:
            logger.warning("could not make %s smaller: %s", src.name, str(exc)[:200])
            return None
        if out.exists() and 0 < out.stat().st_size <= limit:
            return out
    return None


def _office_to_pdf(src: Path, sheet: str | None, work: Path) -> Path:
    from app.core import office_convert as oc

    if src.suffix.lower() not in oc.EXCEL_EXTS:
        return oc.convert_word_to_pdf(src, work, work)
    made = oc.convert_excel_sheets_to_pdfs(src, work, work)
    mine = [pdf for name, pdf in made if sheet and name == sheet] or [pdf for _n, pdf in made]
    if not mine:
        raise RuntimeError("the workbook has no visible sheet")
    if len(mine) == 1:
        return mine[0]
    import fitz

    whole = fitz.open()
    for pdf in mine:
        with fitz.open(pdf) as part:
            whole.insert_pdf(part)
    out = work / f"{src.stem} - all sheets.pdf"
    whole.save(out)
    whole.close()
    return out


def fit_file(src: Path, name: str, out_dir: Path, limit: int, sheet: str | None = None) -> Path:
    """`src` as a PDF of at most `limit` bytes, named `name`. Raises RuntimeError with the reason."""
    from app.core.office_convert import OFFICE_EXTS

    out_dir.mkdir(parents=True, exist_ok=True)
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("_") or "document"
    pdf, ext = src, src.suffix.lower()
    if ext in OFFICE_EXTS:
        pdf = _office_to_pdf(src, sheet, out_dir / "_work")
    elif ext not in _PDF_LIKE:
        from app.core.image_convert import to_pdf

        _n, data = to_pdf(src.name, src.read_bytes())
        pdf = out_dir / f"{stem}-picture.pdf"
        pdf.write_bytes(data)
    size = pdf.stat().st_size
    if size <= 0:
        raise RuntimeError("the file is empty")
    final = out_dir / f"{stem}.pdf"
    if size > limit:
        if _smaller(pdf, final, limit) is None:
            raise RuntimeError(f"{size / 1048576:.1f} MB, and it could not be brought under "
                               f"{limit / 1048576:g} MB and stay readable")
        return final
    if pdf != final:
        final.write_bytes(pdf.read_bytes())
    return final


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
    return invoices[0] if len(invoices) == 1 else {}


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


def _book_values(step: dict, rows: list[dict], number: str | None) -> dict[str, str]:
    """The workbook row one document belongs to. A document that prints a number no row has gets
    none (it must not be filed under another invoice); one that prints none gets the first."""
    column = str(step.get("book_match") or "")
    if column and _norm(number):
        row = next((r for r in rows if _norm(r.get(column)) == _norm(number)), None)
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
                path = fit_file(Path(d.file_path), name_of(label, n + 1), out,
                                _max_bytes(step), d.sheet_name)
            except Exception as exc:  # noqa: BLE001 - one bad file never costs the job its entry
                logger.warning("job %s: %s left out: %s", job.reference, shown, exc)
                said = f"{shown} not attached: {exc}"
                values[NOTES + label] = "; ".join(filter(None, [values.get(NOTES + label), said]))
                continue
            n += 1
            name = name_of(label, n)
            uploads[name] = str(path)
            mine = {**_invoice_for(own[d.id], invoices, pair), **own[d.id]}
            mine = {**mine, **_book_values(step, rows, own[d.id].get(pair))}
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
