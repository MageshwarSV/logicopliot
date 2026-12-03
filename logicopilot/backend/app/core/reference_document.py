"""Reference documents: a field whose value calls for a SUPPORTING document, read from the job's
Unclassified pile - no document slot, no label on the template.

Built for 4S Sea / Air Export (2026-12-02): a product line on Scheme Code 03 (Advance Licence -
also 41, 50, 71, 80) needs its DEEC details, and those come in a "DEEC declaration" the
exporter attaches beside the pre-alert - an Excel workbook, a PDF or a scan - which lands in
Unclassified because it is not one of the template's documents. This finds it there by its file
name and its content, has the AI read it, and fills the DEEC fields of the lines on those
schemes: the once-per-line fields and Set 1 on the line itself, Set 2, 3, ... as the DEEC
Details group's "Add row" sets (Job.line_extra_sets). The file is then marked as used
("used_for") - shown so in Document Capture and counted as used pages on the Billing page.

Configured on the deciding field (FieldMark.reference_document, Super Admin > template > field
settings), so other schemes, documents or keywords are a setting, not code:

    {
      "name": "DEEC declaration",                     # shown on the used file
      "when_in": ["03", "41", "50", "71", "80"],      # this field's values that call for it
      "file_keywords": ["DEEC"],                       # any one in the file name ...
      "content_keywords": ["DEEC", "Regn No", "LICENCE No", "Imp.Item", "Part-C"],
      "min_content_hits": 2,                           # ... or at least this many in the text
      "group": "DEEC Details",                         # the product-card group it fills
      "fields": {"DEEC_Regn_No": "the Advance Licence (AL / Licence) number", ...},
      "instructions": "extra guidance for the AI (optional)"
    }

Which of `fields` repeat per set is the group's own add_row_fields (Screen Designer layout), so
the screen, the Excel and this reader always agree. A value the operator typed is never
overwritten, and a line that already has DEEC values is not read again.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

MAX_SOURCE_CHARS = 40_000


def clean(value) -> dict | None:
    """Check a reference_document setting; None / {} removes it. Raises ValueError."""
    if value in (None, {}, ""):
        return None
    if not isinstance(value, dict):
        raise ValueError("reference_document must be an object")

    def _list(key: str) -> list[str]:
        raw = value.get(key) or []
        if isinstance(raw, str):
            raw = raw.split(",")
        return [str(x).strip() for x in raw if str(x).strip()]

    when_in = _list("when_in")
    if not when_in:
        raise ValueError("reference_document.when_in needs at least one value")
    fields = value.get("fields") or {}
    if not isinstance(fields, dict) or not fields:
        raise ValueError("reference_document.fields needs at least one field")
    if not (_list("file_keywords") or _list("content_keywords")):
        raise ValueError("reference_document needs file_keywords or content_keywords")
    return {
        "name": str(value.get("name") or "Reference document").strip()[:80],
        "when_in": when_in,
        "file_keywords": _list("file_keywords"),
        "content_keywords": _list("content_keywords"),
        "min_content_hits": max(1, int(value.get("min_content_hits") or 2)),
        "group": str(value.get("group") or "").strip(),
        "fields": {str(k).strip(): str(v or "").strip() for k, v in fields.items() if str(k).strip()},
        "instructions": str(value.get("instructions") or "").strip(),
    }


def _matches(cfg: dict, filename: str, text: str) -> bool:
    name = (filename or "").lower()
    if any(k.lower() in name for k in cfg["file_keywords"]):
        return True
    body = (text or "").lower()
    hits = sum(1 for k in cfg["content_keywords"] if k.lower() in body)
    return bool(cfg["content_keywords"]) and hits >= cfg["min_content_hits"]


def _excel_text(path: str, filename: str) -> str:
    from app.core.excel_text import read_workbook, sheet_text

    try:
        wb = read_workbook(Path(path).read_bytes(), filename)
    except Exception:  # noqa: BLE001 - an unreadable file is simply not a source
        logger.exception("reference document: could not read %s", filename[:120])
        return ""
    return "\n\n".join(sheet_text(s) for s in wb.sheets if s.data_rows)


def _sources(db: Session, job, cfg: dict) -> list[dict]:
    """The job's Unclassified files / pages that look like this reference document - Excel
    first (the cleanest reading), then PDF / image pages grouped by their file."""
    from app.models.job import UnclassifiedFile, UnmatchedUploadPage

    out: list[dict] = []
    for f in db.query(UnclassifiedFile).filter(UnclassifiedFile.job_id == job.id).all():
        text = _excel_text(f.file_path, f.original_filename)
        if text and _matches(cfg, f.original_filename, text):
            out.append({"kind": "excel", "name": f.original_filename, "text": text, "rows": [f]})
    by_file: dict[str, list] = {}
    for p in (db.query(UnmatchedUploadPage).filter(UnmatchedUploadPage.job_id == job.id)
              .order_by(UnmatchedUploadPage.original_filename, UnmatchedUploadPage.page_number).all()):
        by_file.setdefault(p.original_filename, []).append(p)
    for name, pages in by_file.items():
        hit = [p for p in pages if _matches(cfg, name, p.ocr_text or "")]
        if hit:
            text = "\n\n".join(f"=== {name} page {p.page_number} ===\n{p.ocr_text or ''}" for p in hit)
            out.append({"kind": "pages", "name": name, "text": text, "rows": hit})
    return out


def _repeat_labels(db: Session, mark, cfg: dict) -> set[str]:
    """Labels of the group's add_row_fields - the fields that repeat per set."""
    from app.models.field_mark import FieldMark
    from app.models.screen_layout import ScreenLayout

    if not cfg.get("group"):
        return set()
    row = db.query(ScreenLayout).filter(ScreenLayout.template_document_id == mark.document_id).first()
    layout = (row.layout if row is not None else None) or {}
    group = next((g for g in ((layout.get("product_card") or {}).get("groups") or [])
                  if (g.get("title") or "").strip() == cfg["group"]), None)
    refs = [r[2:] for r in ((group or {}).get("add_row_fields") or []) if str(r).startswith("m:")]
    if not refs:
        return set()
    return {m.label_name for m in db.query(FieldMark).filter(FieldMark.id.in_(refs)).all()}


def _ask_ai(job, cfg: dict, once: list[str], per_set: list[str], options: dict[str, list[str]],
            sources: list[dict], lines: list[tuple[int, int]]) -> list[dict]:
    from app.core.config import get_settings
    from app.core.llm import create_chat_completion_with_retry

    def _spec(labels: list[str]) -> str:
        rows = []
        for lb in labels:
            opt = options.get(lb)
            rows.append(f'- "{lb}": {cfg["fields"].get(lb) or lb}'
                        + (f" - answer EXACTLY one of: {json.dumps(opt)}" if opt else ""))
        return "\n".join(rows) or "(none)"

    blob, used = [], 0
    for s in sources:
        part = f"##### SOURCE ({'Excel workbook' if s['kind'] == 'excel' else 'scanned / PDF pages'}): {s['name']}\n{s['text']}"
        if used + len(part) > MAX_SOURCE_CHARS:
            part = part[: max(0, MAX_SOURCE_CHARS - used)]
        blob.append(part)
        used += len(part)
        if used >= MAX_SOURCE_CHARS:
            break
    prompt = (
        f"You read a {cfg['name']} that came with a customs shipment and return its values as JSON.\n"
        "Sources are listed Excel first: the Excel workbook is the primary source; use the other "
        "sources only to fill what the Excel does not give (or when there is no Excel).\n"
        f"The shipment's invoice has {len(lines)} product line(s) on this scheme: line numbers "
        f"{[r for _s, r in lines]}.\n\n"
        "Return {\"entries\": [...]}, one entry per EXPORT product the document covers:\n"
        "  {\"invoice_item_no\": the invoice line / item number this export product is "
        "(a number, or null if the document does not say),\n"
        "   \"fields\": {values filled ONCE for the export product},\n"
        "   \"sets\": [one object per IMPORT item / row listed for it, in document order]}\n\n"
        f"ONCE fields:\n{_spec(once)}\n\nPER-SET fields (one object per import item):\n{_spec(per_set)}\n\n"
        "Copy values exactly as printed (numbers without thousands separators, dates as "
        "DD/MM/YYYY). A value the document does not give is \"\". Never invent a value.\n"
        + (f"\nAlso: {cfg['instructions']}\n" if cfg.get("instructions") else "")
        + "\n" + "\n\n".join(blob)
    )
    settings = get_settings()
    resp = create_chat_completion_with_retry(
        timeout=120, tenant_id=job.tenant_id, model=settings.openai_model, temperature=0,
        max_tokens=6000, response_format={"type": "json_object"},
        messages=[{"role": "user", "content": prompt}],
    )
    data = json.loads(resp.choices[0].message.content or "{}")
    entries = data.get("entries") if isinstance(data, dict) else None
    return [e for e in (entries or []) if isinstance(e, dict)]


def _snap(value, opts: list[str] | None) -> str:
    v = str(value or "").strip()
    if not v or not opts:
        return v
    if v in opts:
        return v
    low = v.lower()
    for o in opts:
        if o.lower() == low or o.lower().startswith(low) or low in o.lower():
            return o
    return v


def run_for_job(db: Session, job, *, only_line: tuple[int, int] | None = None) -> dict:
    """Fill every configured reference document's fields on this job. Returns a summary
    {"filled": n, "sources": [...], "skipped": reason}. Commits when it wrote anything."""
    from app.api.v1.jobs import _backfill_new_line_fields
    from app.models.field_mark import FieldMark
    from app.models.job import JobFieldValue
    from app.models.template_document import TemplateDocument

    summary: dict = {"filled": 0, "sources": [], "skipped": ""}
    marks = [m for m in (db.query(FieldMark)
                         .join(TemplateDocument, TemplateDocument.id == FieldMark.document_id)
                         .filter(TemplateDocument.group_id == job.group_id,
                                 FieldMark.reference_document.isnot(None)).all())
             if m.reference_document]
    if not marks:
        summary["skipped"] = "no reference document configured"
        return summary
    if _backfill_new_line_fields(db, job):
        db.flush()

    for mark in marks:
        try:
            cfg = clean(mark.reference_document)
        except ValueError:
            continue
        fvs = db.query(JobFieldValue).filter(JobFieldValue.job_id == job.id).all()
        want = {w.upper() for w in cfg["when_in"]}
        from app.core.show_if import _keys

        lines = sorted({((f.set_index or 1), f.row_index) for f in fvs
                        if f.label_name == mark.label_name and f.row_index is not None
                        and _keys(f.value) & want})
        if only_line is not None:
            lines = [ln for ln in lines if ln == only_line]
        labels = list(cfg["fields"])
        by_line: dict[tuple, list] = {}
        for f in fvs:
            if f.row_index is not None and f.label_name in labels:
                by_line.setdefault(((f.set_index or 1), f.row_index), []).append(f)
        # Already done - read from the reference document before, or typed by the operator - is
        # left alone. A value the template's own document reading put there does NOT count:
        # the invoice read can leave a stray "1" in DEEC Item SNo Part C (SIT, 2026-12-03),
        # which would otherwise keep the real DEEC declaration from ever being read.
        def _done(f) -> bool:
            return bool((f.corrected_value or "").strip()) or (
                f.value_source == "reference_doc" and bool((f.extracted_value or "").strip()))

        todo = [ln for ln in lines if not any(_done(f) for f in by_line.get(ln, []))]
        if not todo:
            summary["skipped"] = "no line on these schemes still needs it"
            continue
        sources = _sources(db, job, cfg)
        if not sources:
            summary["skipped"] = f"no {cfg['name']} found in Unclassified"
            logger.info("job %s: %s - none in Unclassified", job.reference, cfg["name"])
            continue
        repeat = _repeat_labels(db, mark, cfg)
        per_set = [lb for lb in labels if lb in repeat]
        once = [lb for lb in labels if lb not in repeat]
        options = {}
        for m in db.query(FieldMark).filter(FieldMark.document_id == mark.document_id,
                                            FieldMark.label_name.in_(labels)).all():
            if m.fixed_options:
                options[m.label_name] = list(m.fixed_options)
        try:
            entries = _ask_ai(job, cfg, once, per_set, options, sources, todo)
        except Exception:  # noqa: BLE001 - never break a save or an extraction over this
            logger.exception("job %s: reading the %s failed", job.reference, cfg["name"])
            summary["skipped"] = f"the {cfg['name']} could not be read"
            continue
        if not entries:
            summary["skipped"] = f"nothing read from the {cfg['name']}"
            continue

        def _entry_for(line: tuple[int, int]) -> dict | None:
            if len(entries) == 1:
                return entries[0]
            for e in entries:
                if str(e.get("invoice_item_no") or "").strip() == str(line[1]):
                    return e
            return None

        note = f"From {cfg['name']}: " + ", ".join(s["name"] for s in sources)
        extra = {g: dict(v) for g, v in (job.line_extra_sets or {}).items()}
        for line in todo:
            e = _entry_for(line)
            if e is None:
                continue
            sets = [s for s in (e.get("sets") or []) if isinstance(s, dict)]
            first = sets[0] if sets else {}
            vals = {lb: _snap((e.get("fields") or {}).get(lb), options.get(lb)) for lb in once}
            vals.update({lb: _snap(first.get(lb), options.get(lb)) for lb in per_set})
            for f in by_line.get(line, []):
                if f.label_name not in vals or (f.corrected_value or "").strip():
                    continue
                f.extracted_value = vals[f.label_name] or None
                f.value_source = "reference_doc"
                f.source_note = note[:1000]
                summary["filled"] += 1
            if cfg.get("group") and per_set and len(sets) > 1:
                key = f"{line[0]}|{line[1]}"
                group_sets = extra.setdefault(cfg["group"], {})
                current = group_sets.get(key) or []
                if not any((v or "").strip() for s in current for v in s.values()):
                    group_sets[key] = [{lb: _snap(s.get(lb), options.get(lb)) for lb in per_set}
                                       for s in sets[1:]]
        if extra != (job.line_extra_sets or {}):
            job.line_extra_sets = extra or None
        used_label = f"Used for {mark.label_name} ({cfg['name']})"[:100]
        for s in sources:
            for row in s["rows"]:
                row.used_for = used_label
        summary["sources"] += [s["name"] for s in sources]
        logger.info("job %s: %s read from %s - %d value(s) filled", job.reference, cfg["name"],
                    ", ".join(s["name"] for s in sources), summary["filled"])
    db.commit()
    return summary
