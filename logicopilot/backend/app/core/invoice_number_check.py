"""An invoice number the invoice and its packing list do not agree on: read again, larger (29 Dec 2026).

MAA/AI/39597: the page prints SOA102612190103, the invoice was read SOA10262190103 (a "1" lost) and went to
the ERP that way; its packing list was read SA0102612190103. 4S Pharma: EXOU/26-27/0632 where the page prints
EXEOU. A wrong number also hides a duplicate: the ERP only says "A job already exists" for the exact number.

WHEN   an Invoice document's number is ALMOST a packing list's number on the same job (1-2 characters apart, or
       look-alikes: O/0, I/1, S/5, B/8) and neither is a number the other kind of document also carries.
       About 1 job in 20. Every other number is never looked at, so a number read right stays as it is.
HOW    the invoice's own page is read again: the upper part of the page in two enlarged pictures, twice, without
       telling the AI either reading. The packing list's number is NEVER simply copied: on 24 finished
       jobs of December the invoice was the right one far more often than the packing list.
         both new readings agree on what we have       -> it stays
         two new readings agree on something else      -> that number goes in, shown "to check"
         they do not agree                             -> it stays, shown "to check"
       A difference in look-alikes only is taken just when the packing list prints that very number.
NEVER  a number a person typed, a number the PDF's own text holds, a job already in the ERP. Nothing here can
       stop or fail a job.
"""
from __future__ import annotations

import logging
import re
from pathlib import Path

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

SOURCE = "reread"               # JobFieldValue.value_source of a number this module put right
UNSURE = "reread_unsure"        # ... of a number it could not settle: unchanged, "to check"
LABELS = ("invoice no", "invoice number", "invoice no.", "invoice_number", "invoice_no")
MIN_LEN = 6
MAX_REREADS = 12                # documents of one job read again; the rest stay as they are
_ALIKE = str.maketrans("IJLOQDSBRZG", "11100058826")
_PROMPT = (
    "The number of THIS commercial invoice, as printed beside or under \"Invoice No\", \"Invoice Number\", "
    "\"Commercial Invoice No\" or \"Comm. Inv.\" - on an Indian e-Invoice (IRN, Ack. No) it is the \"Document No\". Two pictures are the upper left and the upper right part of one "
    "page, enlarged. Copy it character by character, keep every repeated character and every "
    "leading zero, and count the characters again before answering. Never a purchase order, delivery, waybill, "
    "customer or tax number, never a date. Empty when the pictures do not show it.")


def norm(value: str | None) -> str:
    return re.sub(r"[^A-Z0-9]", "", (value or "").upper())


def alike(a: str, b: str) -> bool:
    return a.translate(_ALIKE) == b.translate(_ALIKE)


def distance(a: str, b: str) -> int:
    """Characters added, lost, changed or swapped with their neighbour (SOA/SA0 is one swap)."""
    before: list[int] = []
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i]
        for k, y in enumerate(b, 1):
            best = min(prev[k] + 1, cur[-1] + 1, prev[k - 1] + (x != y))
            if i > 1 and k > 1 and x == b[k - 2] and a[i - 2] == y:
                best = min(best, before[k - 2] + 1)
            cur.append(best)
        before, prev = prev, cur
    return prev[-1]


def near(a: str, b: str) -> bool:
    """Not the same, but too close to be two documents' own numbers."""
    return a != b and min(len(a), len(b)) >= MIN_LEN and distance(a.translate(_ALIKE), b.translate(_ALIKE)) <= 2


def suspects(invoices: dict, packing: dict) -> dict:
    """{invoice document id: [packing list numbers it is almost]}. Both: {document id: number}."""
    inv = {norm(v) for v in invoices.values()}
    pls = {norm(v): v for v in packing.values() if norm(v)}
    out: dict = {}
    for doc, value in invoices.items():
        me = norm(value)
        if me in pls:
            continue                    # the packing list says the same
        close = [v for n, v in pls.items() if n not in inv and near(me, n)]
        if close:
            out[doc] = close
    return out


def decide(current: str, others: list[str], read) -> tuple[str, bool]:
    """(the number to keep, "to check"?). `read()` = one new reading of the page, "" when none."""
    seen: list[str] = []
    for _ in range(3):
        got = (read() or "").strip()
        match = next((s for s in seen if norm(s) and norm(s) == norm(got)), None)
        seen.append(got)
        if match is None:
            if seen == ["", ""]:
                break                   # this page does not show a number
            continue
        new, now = norm(match), norm(current)
        if new == now:
            return current, False
        if alike(new, now):
            printed = next((o for o in others if norm(o) == new), None)
            return (printed, True) if printed else (current, False)
        if near(new, now) or any(new == norm(o) or near(new, norm(o)) for o in others):
            printed = next((o for o in others if norm(o) == new), None)
            return (printed or match.strip(" .,:;")), True
        return current, True            # another number of the page altogether
    return current, True


def _in_text(pdf: Path, page: int, value: str) -> bool:
    import pymupdf

    with pymupdf.open(pdf) as doc:
        return norm(value) in norm(doc[min(page, doc.page_count) - 1].get_text())


def crops(pdf: Path, page: int, out: Path) -> list[Path]:
    """The page's upper part, left and right, enlarged (the two overlap in the middle)."""
    import pymupdf

    with pymupdf.open(pdf) as doc:
        p = doc[min(page, doc.page_count) - 1]
        r = p.rect
        paths = []
        for name, x0, x1 in (("left", 0.0, 0.56), ("right", 0.44, 1.0)):
            clip = pymupdf.Rect(r.x0 + r.width * x0, r.y0, r.x0 + r.width * x1, r.y0 + r.height * 0.5)
            path = out / f"{name}.png"
            p.get_pixmap(dpi=260, clip=clip).save(path)
            paths.append(path)
        whole = out / "whole.png"
        p.get_pixmap(dpi=200).save(whole)
        return paths + [whole]


def _reader(pictures: list[Path], tenant_id: str | None):
    """The two enlarged pictures; the whole page instead from the moment they show no number (it is
    printed lower down, or the page is scanned sideways)."""
    from app.core.config import get_settings
    from app.core.extraction import extract_document_fields_from_images

    show = [pictures[:2]]

    def ask() -> str:
        got = extract_document_fields_from_images(
            show[0], [{"label": "Invoice Number", "prompt": _PROMPT, "variations": []}],
            model=get_settings().vision_engine_model, tenant_id=tenant_id)
        return str((got or {}).get("Invoice Number") or "").strip()

    def read() -> str:
        got = ask()
        if not got and len(show[0]) > 1:
            show[0] = pictures[2:]
            got = ask()
        return got

    return read


def check(db: Session, job, *, reader=None) -> list[str]:
    """Settle the job's near-miss invoice numbers. One text per number changed or left to check."""
    from app.core.config import get_settings
    from app.models.job import JobDocument, JobFieldValue
    from app.models.template_document import TemplateDocument

    if job.erp_status == "ok":
        return []                       # in the ERP already
    rows = (db.query(JobFieldValue, JobDocument, TemplateDocument.name)
            .join(JobDocument, JobDocument.id == JobFieldValue.job_document_id)
            .join(TemplateDocument, TemplateDocument.id == JobDocument.template_document_id)
            .filter(JobFieldValue.job_id == job.id, JobFieldValue.row_index.is_(None)).all())
    boxes: dict[str, list] = {}         # invoice document id -> its number's boxes
    files: dict[str, JobDocument] = {}
    invoices: dict[str, str] = {}
    packing: dict[str, str] = {}
    for fv, doc, name in rows:
        if (fv.label_name or "").strip().lower() not in LABELS or not (fv.value or "").strip():
            continue
        kind = (name or "").strip().lower()
        if "pack" in kind:
            packing[doc.id] = fv.value
        elif "invoice" in kind:
            invoices.setdefault(doc.id, fv.value)
            boxes.setdefault(doc.id, []).append(fv)
            files[doc.id] = doc
    notes: list[str] = []
    # The same number on two copies of one invoice is one question: the copy whose page shows it answers.
    todo: dict[tuple, list[str]] = {}
    for d, others in suspects(invoices, packing).items():
        if all(fv.corrected_value is None and fv.value_source is None for fv in boxes[d]):
            todo.setdefault((norm(invoices[d]), tuple(others)), []).append(d)
    for (_n, near_ones), docs in list(todo.items())[:MAX_REREADS]:
        others = list(near_ones)
        now = invoices[docs[0]]
        new, to_check = now, True
        for doc_id in docs[:3]:
            new, to_check = _settle(files[doc_id], boxes[doc_id][0], now, others, job.tenant_id,
                                    Path(get_settings().uploads_dir), reader)
            if new != now or not to_check:
                break
        if not to_check:
            continue
        said = f"the packing list says {', '.join(others)}"
        why = (f"read again from the page: {new}, was {now} - {said}" if new != now
               else f"{said} - check it on the invoice")
        for fv in [fv for d in docs for fv in boxes[d]]:
            if new != now:
                fv.extracted_value = new
            fv.value_source, fv.source_note = (SOURCE if new != now else UNSURE), why
        notes.append(f"Invoice number {new} ({why})")
        logger.info("job %s: invoice number %s", job.reference, why)
    db.flush()
    return notes


def _settle(doc, box, now: str, others: list[str], tenant_id, uploads: Path, reader) -> tuple[str, bool]:
    """One document's number. Anything that goes wrong leaves it as it is, to check."""
    import tempfile

    try:
        if reader is not None:
            return decide(now, others, reader)
        pdf = Path(doc.file_path or "")
        if not pdf.exists():
            pdf = uploads / pdf
        if pdf.suffix.lower() != ".pdf" or not pdf.exists():
            return now, True
        page = box.found_page or 1
        if _in_text(pdf, page, now):
            return now, False           # typed text of the PDF, not a reading
        with tempfile.TemporaryDirectory() as tmp:
            return decide(now, others, _reader(crops(pdf, page, Path(tmp)), tenant_id))
    except Exception:  # noqa: BLE001 - a check, never a reason to stop
        logger.warning("invoice number %s could not be read again", now, exc_info=True)
        return now, True


def safe_check(db: Session, job) -> list[str]:
    try:
        with db.begin_nested():
            return check(db, job)
    except Exception:  # noqa: BLE001
        logger.exception("job %s: invoice number check failed", job.reference)
        return []


def items_for(db: Session, job) -> list[dict]:
    """Checklist rows ("to check") of the numbers this module changed or could not settle."""
    from app.core.auto_erp_items import field_item
    from app.models.job import JobFieldValue

    out = []
    for fv in db.query(JobFieldValue).filter(JobFieldValue.job_id == job.id,
                                             JobFieldValue.value_source.in_((SOURCE, UNSURE))).all():
        item = field_item(fv.label_name, fv.value or "", fv.source_note or "", [fv])
        item["status"] = "confirm"
        out.append(item)
    return out


def refresh_for_retry(db: Session, job) -> None:
    """The same before a failed Auto ERP job is sent again; the rows join its checklist."""
    if not safe_check(db, job):
        return
    data = dict(job.auto_erp_items or {})
    old = [dict(i) for i in (data.get("items") or [])]
    have = {i.get("key") for i in old}
    data["items"] = old + [i for i in items_for(db, job) if i["key"] not in have]
    job.auto_erp_items = data
