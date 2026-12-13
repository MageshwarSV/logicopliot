"""The Fix screen (Super Admin -> Extraction Corrections): improve ONE field's extraction prompt
from the corrections operators made to it.

  info()      the field's current prompt (and format hint), whether it can be edited, its history
  suggest()   ask the extraction model to analyse the AI-vs-corrected values (and the pages they
              were read from) and propose a better prompt - shown, never saved
  test()      read the field again on the latest corrected jobs with a candidate prompt and
              compare with what the operator saved - read-only, no job is changed
  apply()     save the prompt through the template's own update (field_marks.edit_mark /
              edit_custom_field), keeping the old one in prompt_changes
  revert()    put an earlier prompt back (recorded as a change of its own)

The model is the one extraction itself uses (by request): the prompt is written for the model
that will run it. Only fields with a prompt of their own can be fixed: a field read off a
document (FieldMark.extraction_prompt + value_format_hint) or a computed AI field
(CustomField.ai_prompt). Lookups, operator-entry and composite fields have none.
"""
from __future__ import annotations

import json
import logging

from app.core.extraction_engines import reads_page_images
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

from fastapi import HTTPException
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

SAMPLE_JOBS = 5          # jobs whose pages go to AI Suggestion and which Test re-reads
MAX_IMAGES = 8           # page images in one suggestion request
MAX_PAIRS = 200          # before/after pairs in one suggestion request
TEST_WORKERS = 5         # documents re-read at the same time by Test
RIGHT_JOBS = 10          # "already right" jobs Test also re-reads: does the new prompt keep them right?
RIGHT_BLANKS = 3         # of those, at most this many where the right answer was blank
RIGHT_SCAN = 300         # newest jobs of the template looked at to find them

NOT_EDITABLE = {
    "lookup": "Its value comes from the reference sheet or saved values, not from a prompt.",
    "hardcoded": "The operator fills it (or it holds a fixed value); the AI does not read it.",
    "composite": "It is built from other fields; fix those fields instead.",
}


# ---------------------------------------------------------------------------- the field

def resolve(db: Session, group_id: str, template_document_id: str | None, label_name: str):
    """(kind, obj): ("mark", FieldMark) | ("custom", CustomField). 404 when it no longer exists."""
    from app.models.custom_field import CustomField
    from app.models.field_mark import FieldMark

    if template_document_id:
        mark = (db.query(FieldMark).filter(FieldMark.document_id == template_document_id,
                                           FieldMark.label_name == label_name).first())
        if mark is not None:
            return "mark", mark
    cf = (db.query(CustomField).filter(CustomField.group_id == group_id,
                                       CustomField.label_name == label_name).first())
    if cf is not None:
        return "custom", cf
    raise HTTPException(status_code=404, detail=f"The field {label_name!r} is no longer in this template.")


def _editable(kind: str, obj) -> tuple[bool, str | None]:
    if kind == "mark":
        return True, None
    if obj.kind == "ai":
        return True, None
    return False, NOT_EDITABLE.get(obj.kind, "This field has no prompt of its own.")


def _current(kind: str, obj) -> tuple[str, str | None]:
    if kind == "mark":
        return obj.extraction_prompt or "", obj.value_format_hint
    return obj.ai_prompt or "", None


def extraction_model(db: Session) -> tuple[str, bool]:
    """(model, reads_images) - what run_extraction uses for a document field: the vision model
    when the platform's extraction engine is set to read page images, else the text model."""
    from app.core.config import get_settings
    from app.core.system_settings import get_extraction_engine

    settings = get_settings()
    if reads_page_images(get_extraction_engine(db)):
        return settings.vision_engine_model, True
    return settings.openai_model, False


def info(db: Session, group_id: str, template_document_id: str | None, label_name: str) -> dict:
    from app.models.prompt_change import PromptChange

    kind, obj = resolve(db, group_id, template_document_id, label_name)
    editable, reason = _editable(kind, obj)
    prompt, hint = _current(kind, obj)
    model, images = extraction_model(db)
    q = db.query(PromptChange)
    q = q.filter(PromptChange.mark_id == obj.id) if kind == "mark" else q.filter(PromptChange.custom_field_id == obj.id)
    history = [{"id": c.id, "at": c.created_at.isoformat(), "by": c.changed_by_name, "action": c.action,
                "old_prompt": c.old_prompt, "new_prompt": c.new_prompt,
                "old_format_hint": c.old_format_hint, "new_format_hint": c.new_format_hint}
               for c in q.order_by(PromptChange.created_at.desc()).limit(20).all()]
    return {
        "kind": kind, "field_id": obj.id, "label_name": label_name,
        "editable": editable, "reason": reason,
        "prompt": prompt, "format_hint": hint, "has_format_hint": kind == "mark",
        "format_rule": getattr(obj, "tenant_format_prompt", None) if kind == "mark" else None,
        "multi_value": bool(getattr(obj, "is_multi_value", False)) if kind == "mark" else bool(getattr(obj, "per_row", False)),
        "model": model, "reads_images": images,
        "test_supported": kind == "mark" or not getattr(obj, "per_row", False),
        "history": history,
    }


# ---------------------------------------------------------------------------- the evidence

def _corrected_lines(db: Session, group_id, template_document_id, label_name) -> list[dict]:
    from app.core import field_edits

    return field_edits.edits(db, group_id=group_id, label_name=label_name,
                             template_document_id=template_document_id)["lines"]


def _samples(lines: list[dict]) -> list[dict]:
    """The latest SAMPLE_JOBS jobs that still exist - every corrected line of each."""
    jobs: list[str] = []
    for line in lines:
        if line["job_exists"] and line["job_id"] not in jobs:
            jobs.append(line["job_id"])
        if len(jobs) == SAMPLE_JOBS:
            break
    return [line for line in lines if line["job_id"] in jobs]


def _right_lines(db: Session, group_id: str, template_document_id: str | None, label_name: str,
                 skip_jobs: set) -> list[dict]:
    """Jobs where the AI's value for this field was right - Test re-reads them too, so a prompt
    that fixes the corrected jobs but breaks jobs that were fine is seen before Apply.

    Right means: the job went into the ERP (erp_status ok), nobody edited the field in Cargora,
    and the team did not change it afterwards (learning from ERP / checklist comparison). Every
    line of the field on the job must be unchanged.
      confirmed      a person saw the value: the job was reviewed in Cargora, or it went to the
                     ERP without review and learning / a checklist comparison shows the final
                     value. Taken first.
      not confirmed  sent to the ERP without review and nothing known after - only when fewer
                     than RIGHT_JOBS are confirmed (13 Dec 2026: 297 of the latest 300 4S Air
                     Import jobs were sent without review), and never a blank value, which on
                     such a job was as often missed as right.
    Newest first, spread over clients (one per client per round), at most RIGHT_BLANKS where the
    right answer was blank (a page that has no such value - a prompt that stops returning blank
    must not invent one there)."""
    from app.core import skill_party
    from app.core.extraction_signals import _checklist_changes
    from app.models.erp_learning import ErpCorrection
    from app.models.field_value_edit import FieldValueEdit
    from app.models.job import Job, JobFieldValue
    from app.models.template_group import TemplateGroup

    def same_doc(col):
        return col.is_(None) if not template_document_id else col == template_document_id

    jobs = (db.query(Job).filter(Job.group_id == group_id, Job.erp_status == "ok",
                                 Job.id.notin_(skip_jobs or {""}))
            .order_by(Job.created_at.desc()).limit(RIGHT_SCAN).all())
    if not jobs:
        return []
    ids = [j.id for j in jobs]
    rows: dict[str, list] = {}
    for fv in (db.query(JobFieldValue).filter(JobFieldValue.job_id.in_(ids), JobFieldValue.label_name == label_name,
                                              same_doc(JobFieldValue.template_document_id)).all()):
        rows.setdefault(fv.job_id, []).append(fv)
    edited = {i for (i,) in db.query(FieldValueEdit.job_id).filter(
        FieldValueEdit.job_id.in_(ids), FieldValueEdit.label_name == label_name).distinct().all()}
    learned, changed = set(), set()
    for job_id, field, nature in (db.query(ErpCorrection.job_id, ErpCorrection.job_field, ErpCorrection.nature)
                                  .filter(ErpCorrection.job_id.in_(ids)).all()):
        learned.add(job_id)
        if (field or "") == label_name and nature != "format":
            changed.add(job_id)
    for c in _checklist_changes(db, set(ids)):
        learned.add(c["job_id"])
        if c["field"] == label_name:
            changed.add(c["job_id"])

    def untouched(fv) -> bool:
        return fv.corrected_value is None or (fv.corrected_value or "").strip() == (fv.extracted_value or "").strip()

    def blank(j) -> bool:
        return not any((fv.extracted_value or "").strip() for fv in rows[j.id])

    keep = [j for j in jobs if rows.get(j.id) and j.id not in edited and j.id not in changed
            and all(untouched(fv) for fv in rows[j.id])]
    confirmed = {j.id for j in keep if not j.auto_erp_submitted or j.id in learned}
    keep = [j for j in keep if j.id in confirmed or not blank(j)]
    if not keep:
        return []
    group = db.get(TemplateGroup, group_id)
    stream = (getattr(group, "mode", None) or "") if group is not None else ""   # the Shipment Type
    values = skill_party.job_values(db, [j.id for j in keep], stream)
    client = {j.id: skill_party.client_key(skill_party.party_from(values.get(j.id, {}), stream)) for j in keep}
    picked: list = []
    blanks = 0
    for tier in ([j for j in keep if j.id in confirmed], [j for j in keep if j.id not in confirmed]):
        while len(picked) < RIGHT_JOBS:
            seen, added = set(), False
            for j in tier:
                if j in picked or client[j.id] in seen or len(picked) == RIGHT_JOBS:
                    continue
                if blank(j) and blanks >= RIGHT_BLANKS:
                    continue
                seen.add(client[j.id])
                picked.append(j)
                blanks += blank(j)
                added = True
            if not added:
                break
    out = []
    for j in picked:
        for fv in sorted(rows[j.id], key=lambda f: (f.row_index or 0, f.set_index or 0)):
            out.append({"job_id": j.id, "job_reference": j.reference, "job_document_id": fv.job_document_id,
                        "row_index": fv.row_index, "set_index": fv.set_index, "ai_value": fv.extracted_value,
                        "final_value": fv.extracted_value or "", "job_exists": True, "group": "right",
                        "confirmed": j.id in confirmed})
    return out


def _doc_dir(job_document_id: str) -> Path:
    from app.core.config import get_settings

    return Path(get_settings().uploads_dir) / "jobs" / job_document_id


def _doc_text(jd) -> str:
    """The document's text, read the way extraction read it: the text extraction saved on the
    document first (jd.extracted_json["text"]), else its cached page OCR with repeated page
    headers stripped. Excel sheets are read from their cells.

    The saved text comes first because OCR can be switched off after a job was read: the page
    OCR then falls back to the PDF's own text layer, which a scanned air waybill does not have,
    and Test asked the AI about an empty page (production, 13 Dec 2026: MAWB Date 0 / 5)."""
    from app.core.docai import get_page_ocr
    from app.core.page_filter import strip_repeated_page_header

    saved = getattr(jd, "extracted_json", None)
    if isinstance(saved, dict) and str(saved.get("text") or "").strip():
        return str(saved["text"])
    if getattr(jd, "source_kind", "pdf") == "excel":
        from app.api.v1.jobs import _excel_sheet_text

        return _excel_sheet_text(jd)
    parts = []
    for page in range(1, (jd.page_count or 0) + 1):
        try:
            ocr = get_page_ocr(_doc_dir(jd.id), page)
            parts.append(ocr.get("layout_text") or ocr.get("text", ""))
        except Exception:  # noqa: BLE001
            parts.append("")
    return "\n".join(strip_repeated_page_header(parts))


def _pages(jd, found_page: int | None = None) -> list[Path]:
    if getattr(jd, "source_kind", "pdf") == "excel":
        return []
    want = [found_page] if found_page else list(range(1, min(jd.page_count or 0, 2) + 1))
    out = [_doc_dir(jd.id) / "pages" / f"page_{p}.png" for p in want if p]
    return [p for p in out if p.exists()]


def _all_pages(jd) -> list[Path]:
    if getattr(jd, "source_kind", "pdf") == "excel":
        return []
    out = [_doc_dir(jd.id) / "pages" / f"page_{p}.png" for p in range(1, (jd.page_count or 0) + 1)]
    return [p for p in out if p.exists()]


def _source_docs(db: Session, kind: str, obj, job_id: str, job_document_id: str | None) -> list:
    from app.models.job import JobDocument

    if kind == "mark" and job_document_id:
        jd = db.get(JobDocument, job_document_id)
        return [jd] if jd is not None and jd.file_path else []
    q = db.query(JobDocument).filter(JobDocument.job_id == job_id, JobDocument.file_path.isnot(None))
    src = [s for s in (getattr(obj, "source_document_ids", None) or []) if s]
    if src:
        q = q.filter(JobDocument.template_document_id.in_(src))
    return q.all()


def _found_page(db: Session, line: dict, label_name: str) -> int | None:
    from app.models.job import JobFieldValue

    q = db.query(JobFieldValue.found_page).filter(
        JobFieldValue.job_id == line["job_id"], JobFieldValue.label_name == label_name,
        JobFieldValue.job_document_id == line["job_document_id"])
    q = q.filter(JobFieldValue.row_index.is_(None)) if line["row_index"] is None \
        else q.filter(JobFieldValue.row_index == line["row_index"])
    row = q.first()
    return row[0] if row else None


# ---------------------------------------------------------------------------- AI Suggestion

SUGGEST_SYSTEM = (
    "You improve the instruction that tells an AI model how to read ONE field from shipping and "
    "customs documents (invoices, air waybills, bills of lading, packing lists). You are given "
    "the field's current instruction, its format hint, every value the model read for it next "
    "to the value a human operator corrected it to, and page images where the value appears.\n"
    "1. Work out WHY the model was wrong: the pattern behind the corrections (wrong column, "
    "dropped letters, wrong unit, value missed, a neighbouring field taken instead, formatting).\n"
    "2. Write an improved instruction that fixes that pattern and keeps everything in the current "
    "instruction that still holds. Be specific about where on the document to look and how to "
    "write the value. Describe the technique, never hard-code one job's value as the answer.\n"
    "3. If the format hint contributed to the errors, give a corrected one; otherwise repeat it.\n"
    "Where the operator's corrections disagree with each other or look like a different field, "
    "say so in the analysis rather than forcing them into the instruction.\n"
    'Reply with JSON only: {"analysis": "2-6 short sentences", "prompt": "the full new '
    'instruction", "format_hint": "the format hint"}'
)


def suggest(db: Session, group_id: str, template_document_id: str | None, label_name: str,
            prompt: str | None = None, format_hint: str | None = None) -> dict:
    """Never saves anything. `prompt` / `format_hint` default to the field's current ones."""
    from app.core.llm import _user_content, create_chat_completion_with_retry, reasoning_safe_chat_params
    from app.models.job import Job

    kind, obj = resolve(db, group_id, template_document_id, label_name)
    editable, reason = _editable(kind, obj)
    if not editable:
        raise HTTPException(status_code=400, detail=reason)
    cur_prompt, cur_hint = _current(kind, obj)
    prompt = cur_prompt if prompt is None else prompt
    format_hint = cur_hint if format_hint is None else format_hint
    lines = _corrected_lines(db, group_id, template_document_id, label_name)
    if not lines:
        raise HTTPException(status_code=400, detail="This field has no corrections to learn from.")

    pairs = [{"job": line["job_reference"],
              "line": line["row_index"], "ai_read": line["ai_value"] or "",
              "operator_saved": line["final_value"] or "", "type": line["kind"]}
             for line in lines[:MAX_PAIRS]]
    images: list[Path] = []
    tenant_id = None
    for line in _samples(lines):
        job = db.get(Job, line["job_id"])
        tenant_id = tenant_id or getattr(job, "tenant_id", None)
        fp = _found_page(db, line, label_name) if kind == "mark" else None
        for jd in _source_docs(db, kind, obj, line["job_id"], line["job_document_id"]):
            for p in _pages(jd, fp):
                if p not in images and len(images) < MAX_IMAGES:
                    images.append(p)
    per_line = bool(getattr(obj, "is_multi_value", False) if kind == "mark" else getattr(obj, "per_row", False))
    text = (f"FIELD: {label_name}\n"
            f"FIELD TYPE: {'read off one document' if kind == 'mark' else 'computed from the documents'}"
            f"{' - one value per line item' if per_line else ''}\n\n"
            f"CURRENT INSTRUCTION:\n{prompt or '(empty)'}\n\n"
            + (f"CURRENT FORMAT HINT:\n{format_hint or '(none)'}\n\n" if kind == "mark" else "")
            + (f"FORMAT RULE APPLIED AFTERWARDS (not editable here):\n{obj.tenant_format_prompt}\n\n"
               if kind == "mark" and getattr(obj, "tenant_format_prompt", None) else "")
            + f"CORRECTIONS ({len(lines)} in total, {len(pairs)} shown) - what the model read vs what the operator saved:\n"
            + json.dumps(pairs, ensure_ascii=False, indent=0))
    model, _ = extraction_model(db)
    resp = create_chat_completion_with_retry(
        timeout=180, tenant_id=tenant_id, model=model,
        messages=[{"role": "system", "content": SUGGEST_SYSTEM},
                  {"role": "user", "content": _user_content(text, images or None)}],
        response_format={"type": "json_object"},
        **reasoning_safe_chat_params(model, temperature=0.2, max_tokens=4000),
    )
    raw = resp.choices[0].message.content or "{}"
    try:
        data = json.loads(raw)
    except ValueError:
        data = {"analysis": "The model's reply was not in the expected form.", "prompt": raw}
    return {
        "analysis": str(data.get("analysis") or "").strip(),
        "prompt": str(data.get("prompt") or "").strip(),
        "format_hint": (str(data.get("format_hint") or "").strip() or None) if kind == "mark" else None,
        "model": model, "corrections_used": len(pairs), "images_used": len(images),
    }


# ---------------------------------------------------------------------------- Test

def _settle(label: str | None, value, job):
    """A document's own date settled by the day the job came in - only where extraction does
    it too (app/core/document_dates.py; a server without it reads the date as extraction did)."""
    if job is None:
        return value
    try:
        from app.core.document_dates import received_day, settle_day_month
    except ImportError:
        return value
    return settle_day_month(label, value, received_day(job.created_at))


def _read_mark(db: Session, mark, prompt: str, format_hint: str | None, jd, tenant_id, job=None) -> dict:
    """{row_index or None: value} for one document, read the way run_extraction reads it
    (a document's own date then settled by the day the job came in, as extraction does)."""
    from app.core import extraction as ex

    model, forced_images = extraction_model(db)
    multi = bool(getattr(mark, "is_multi_value", False))
    m = SimpleNamespace(**{c: getattr(mark, c, None) for c in (
        "label_name", "tenant_format_prompt", "anchor_variations", "semantic_description",
        "example_value", "detected_anchor")})
    m.extraction_prompt, m.value_format_hint = prompt, format_hint
    spec = ex.field_spec(m, inline_format=not multi)
    text = _doc_text(jd)
    images = _all_pages(jd)
    excel = getattr(jd, "source_kind", "pdf") == "excel"
    use_images = (forced_images and not excel) or (not text.strip() and not excel)
    vision_model = model if forced_images else None
    if not multi:
        got = (ex.extract_document_fields_from_images(images, [spec], model=vision_model, tenant_id=tenant_id)
               if use_images else ex.extract_document_fields(text, [spec], tenant_id=tenant_id))
        return {None: _settle(mark.label_name, got.get(mark.label_name), job)}
    rows = (ex.extract_document_rows_from_images(images, [spec], model=vision_model,
                                                tenant_id=tenant_id, doc_text=text)
            if use_images else ex.extract_document_rows(text, [spec], tenant_id=tenant_id))
    return {i + 1: r.get(mark.label_name) for i, r in enumerate(rows)}


def _has_body(text: str) -> bool:
    """Is there document text beyond the "=== name ===" heading lines?"""
    return any(ln.strip() and not (ln.startswith("=== ") and ln.endswith(" ===")) for ln in text.splitlines())


def _custom_images(docs: list) -> list | None:
    """Page images for a computed field with no text behind it - every file's first page first,
    the same order extraction sends them (jobs._custom_field_page_images)."""
    files = [jd for jd in docs if getattr(jd, "source_kind", "pdf") != "excel"]
    pages: list = []
    for p in range(1, 1 + max([jd.page_count or 0 for jd in files] or [0])):
        for jd in files:
            img = _doc_dir(jd.id) / "pages" / f"page_{p}.png"
            if p <= (jd.page_count or 0) and img.exists():
                pages.append(img)
    return pages or None


def _read_custom(db: Session, cf, prompt: str, docs: list, tenant_id, job=None) -> dict:
    """{None: value} for a job-level computed field, read the way extraction computes it: the
    documents' text (page images when there is none), every document's record, and the same
    clean-up after (MAWB shape, a BL date never in the future, day/month settled by the day
    the job came in)."""
    from app.core.llm import compute_custom_field

    text = "\n\n".join(f"=== {getattr(jd, 'original_name', None) or jd.id} ===\n{_doc_text(jd)}" for jd in docs)
    images = None if _has_body(text) else _custom_images(docs)
    records = None
    if job is not None:
        try:
            from app.api.v1.jobs import _document_records
            from app.models.template_group import TemplateGroup

            group = db.get(TemplateGroup, job.group_id)
            records = _document_records(db, job, group) if group is not None else None
        except Exception:  # noqa: BLE001
            logger.warning("prompt test: no document records for job %s", job.id, exc_info=True)
    value = compute_custom_field(prompt, text, records=records, tenant_id=tenant_id,
                                 field_label=cf.label_name, images=images)
    if job is not None:
        from app.api.v1.jobs import _apply_mawb_shape, _clamp_bl_date_not_future

        try:
            value = _apply_mawb_shape(db, job, cf, value, text)
        except Exception:  # noqa: BLE001
            logger.warning("prompt test: MAWB shape check failed for job %s", job.id, exc_info=True)
        value = _clamp_bl_date_not_future(cf.label_name, value)
    return {None: _settle(cf.label_name, value, job)}


def same_value(a: str | None, b: str | None) -> bool:
    """Strict: what the operator saved, ignoring only case, spaces and number formatting
    (1,450.00 = 1450), and a date written another way (10-Dec-2026 = 10/12/2026, day first).
    Not the cross-document check's word overlap - "95670" vs "9AN5670" is a
    wrong answer here, not a near match."""
    import re

    ca, cb = "".join(str(a or "").split()).upper(), "".join(str(b or "").split()).upper()
    if ca == cb:
        return True
    plain = re.compile(r"^-?[\d,]*\.?\d+$")
    if plain.match(ca) and plain.match(cb):
        try:
            return float(ca.replace(",", "")) == float(cb.replace(",", ""))
        except ValueError:
            return False
    da, db_ = _as_date(a), _as_date(b)
    return da is not None and da == db_


# The forms a date is saved in on a job. Day first, as every date prompt and the ERP read it:
# 10-Dec-2026 = 10/12/2026 = 10.12.2026 = 2026-12-10 (production MAWB Date, JOB-9BF7F8).
_DATE_FORMS = ("%d-%b-%Y", "%d-%B-%Y", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%Y-%m-%d",
               "%d %b %Y", "%d %B %Y", "%d/%b/%Y", "%d-%b-%y", "%d/%m/%y")


def _as_date(value: str | None):
    from datetime import datetime

    text = " ".join(str(value or "").split())
    if not text:
        return None
    for fmt in _DATE_FORMS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def test(db_factory, group_id: str, template_document_id: str | None, label_name: str,
         prompt: str, format_hint: str | None) -> dict:
    """Read the field again with `prompt` on the latest corrected jobs. Read-only."""
    from app.models.job import Job

    db = db_factory()
    try:
        kind, obj = resolve(db, group_id, template_document_id, label_name)
        editable, reason = _editable(kind, obj)
        if not editable:
            raise HTTPException(status_code=400, detail=reason)
        if kind == "custom" and getattr(obj, "per_row", False):
            raise HTTPException(status_code=400, detail="Test is not available yet for a computed field with one value per line.")
        lines = [{**line, "group": "fix"} for line in _samples(_corrected_lines(db, group_id, template_document_id, label_name))]
        if not lines:
            raise HTTPException(status_code=400, detail="No corrected job of this field still exists to test on.")
        try:
            lines += _right_lines(db, group_id, template_document_id, label_name, {line["job_id"] for line in lines})
        except Exception:  # noqa: BLE001 - the corrected jobs are still tested
            logger.warning("prompt test: could not pick already-right jobs for %s", label_name, exc_info=True)
        # One read per document (a line-item field is read once for all its lines).
        work: dict[tuple, dict] = {}
        for line in lines:
            key = (line["job_id"], line["job_document_id"] if kind == "mark" else None)
            work.setdefault(key, {"lines": []})["lines"].append(line)
        obj_id = obj.id
    finally:
        db.close()

    def run(key):
        session = db_factory()
        try:
            from app.models.custom_field import CustomField
            from app.models.field_mark import FieldMark

            fresh = session.get(FieldMark if kind == "mark" else CustomField, obj_id)
            docs = _source_docs(session, kind, fresh, key[0], key[1])
            if not docs:
                return key, None, "The document is no longer on this job."
            job = session.get(Job, key[0])
            tenant_id = job.tenant_id if job is not None else None
            if kind == "mark":
                return key, _read_mark(session, fresh, prompt, format_hint, docs[0], tenant_id, job), None
            return key, _read_custom(session, fresh, prompt, docs, tenant_id, job), None
        except HTTPException:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.warning("prompt test failed for %s", key, exc_info=True)
            return key, None, f"Could not read: {exc}"[:200]
        finally:
            session.close()

    with ThreadPoolExecutor(max_workers=max(1, min(TEST_WORKERS, len(work)))) as pool:
        results = list(pool.map(run, list(work)))

    names = _document_names(db_factory, {line.get("job_document_id") for line in lines} - {None})
    out = []
    for key, values, error in results:
        for line in work[key]["lines"]:
            new = None if values is None else values.get(line["row_index"] if kind == "mark" else None)
            target = line["final_value"] or ""
            out.append({
                "group": line["group"], "confirmed": line.get("confirmed", True),
                "job_id": line["job_id"], "job_reference": line["job_reference"],
                "job_document_id": line.get("job_document_id"), "document": names.get(line.get("job_document_id")),
                "row_index": line["row_index"], "ai_value": line["ai_value"], "new_value": new,
                "corrected_value": target, "error": error,
                "old_matches": same_value(line["ai_value"], target),
                "new_matches": error is None and same_value(new, target),
            })
    out.sort(key=lambda r: (r["group"] != "fix", r["job_reference"], r["row_index"] or 0))
    fix = [r for r in out if r["group"] == "fix"]
    right = [r for r in out if r["group"] == "right"]
    return {"lines": out, "old_correct": sum(r["old_matches"] for r in fix),
            "new_correct": sum(r["new_matches"] for r in fix), "total": len(fix),
            # jobs that were already right: kept right by the new prompt, or broken by it
            "right_total": len(right), "right_kept": sum(r["new_matches"] for r in right),
            "right_jobs": len({r["job_id"] for r in right}),
            "broken_jobs": len({r["job_id"] for r in right if not r["new_matches"]}),
            "right_unconfirmed": len({r["job_id"] for r in right if not r["confirmed"]})}


def _document_names(db_factory, ids: set) -> dict:
    """job_document_id -> its file name, so a job with several invoices shows which one a line is on."""
    from app.models.job import JobDocument

    if not ids:
        return {}
    db = db_factory()
    try:
        return {i: (n or "") for i, n in db.query(JobDocument.id, JobDocument.original_name)
                .filter(JobDocument.id.in_(ids)).all()}
    finally:
        db.close()


# ---------------------------------------------------------------------------- Why still wrong

EXPLAIN_JOBS = 5         # jobs explained in one go
EXPLAIN_DOC_CHARS = 8000  # of each document's text given to the model
EXPLAIN_DOCS = 8         # documents of one job given to the model
WHERE = ("this_document", "other_document", "not_printed", "several_values")

EXPLAIN_SYSTEM = (
    "An AI model reads ONE field from a shipment's documents with an instruction. On this job it "
    "still gives a different value from what the human operator saved, even with an improved "
    "instruction. Find out why, from the documents' text.\n"
    "Decide where the operator's value really comes from:\n"
    "- this_document: it is printed on the document the field is read from, for the line(s) in "
    "question - a better instruction can fix it. Say exactly where and how it is printed.\n"
    "- other_document: it is not on that document but is on another document of the job (name "
    "it, e.g. the packing list's COO column) - the field needs that document as a fallback.\n"
    "- not_printed: no document states it - the operator knows it (client, supplier, habit); a "
    "fixed value per client or supplier fits, not a prompt.\n"
    "- several_values: the documents print more than one candidate and the operator chose one - "
    "a business rule is needed (say which choice the operator made).\n"
    "A code may be written as a name (CN = China, IT = Italy) and a number or date in another "
    "format. Quote the evidence exactly as printed (short). Be concrete and brief.\n"
    'Reply with JSON only: {"where": "this_document|other_document|not_printed|several_values", '
    '"document": "the document name where the value is, or \"\"", "evidence": "short quote", '
    '"reason": "1-3 sentences: why the model cannot get it", "fix": "1-2 sentences: what to do"}'
)


def _explain_job(db: Session, kind: str, obj, label_name: str, prompt: str, job_id: str, lines: list[dict]) -> dict:
    from app.core.llm import _user_content, create_chat_completion_with_retry, reasoning_safe_chat_params
    from app.models.job import Job, JobDocument
    from app.models.template_document import TemplateDocument

    job = db.get(Job, job_id)
    if job is None:
        return {"where": "", "reason": "The job no longer exists.", "fix": "", "evidence": "", "document": ""}
    src = {jd.id for jd in _source_docs(db, kind, obj, job_id, lines[0].get("job_document_id"))}
    docs = (db.query(JobDocument).filter(JobDocument.job_id == job_id, JobDocument.file_path.isnot(None))
            .order_by(JobDocument.file_index).all())
    docs = sorted(docs, key=lambda d: d.id not in src)[:EXPLAIN_DOCS]
    tnames = {t.id: t.name for t in db.query(TemplateDocument).filter(
        TemplateDocument.id.in_({d.template_document_id for d in docs} or {""})).all()}
    parts, images = [], []
    for d in docs:
        text = _doc_text(d)
        role = "THE FIELD IS READ FROM THIS DOCUMENT" if d.id in src else "another document of the job"
        name = f"{tnames.get(d.template_document_id, 'Document')} - {d.original_name or d.id}"
        if not text.strip() and d.id in src:
            images += _pages(d)
        parts.append(f"=== {name} ({role}) ===\n{text[:EXPLAIN_DOC_CHARS] or '(no text - a scan; see the page images)'}")
    wrong = [{"line": ln.get("row_index"), "model_read": ln.get("new_value") or "",
              "operator_saved": ln.get("corrected_value") or ""} for ln in lines[:20]]
    text = (f"FIELD: {label_name}\nINSTRUCTION USED:\n{prompt}\n\n"
            f"STILL DIFFERENT ON JOB {job.reference} ({len(lines)} line(s)):\n{json.dumps(wrong, ensure_ascii=False)}\n\n"
            "DOCUMENTS:\n" + "\n\n".join(parts))
    model, _ = extraction_model(db)
    resp = create_chat_completion_with_retry(
        timeout=180, tenant_id=job.tenant_id, model=model,
        messages=[{"role": "system", "content": EXPLAIN_SYSTEM},
                  {"role": "user", "content": _user_content(text, images[:4] or None)}],
        response_format={"type": "json_object"},
        **reasoning_safe_chat_params(model, temperature=0.1, max_tokens=1500),
    )
    try:
        data = json.loads(resp.choices[0].message.content or "{}")
    except ValueError:
        data = {}
    where = str(data.get("where") or "").strip()
    return {"where": where if where in WHERE else "", "document": str(data.get("document") or "").strip(),
            "evidence": str(data.get("evidence") or "").strip(), "reason": str(data.get("reason") or "").strip(),
            "fix": str(data.get("fix") or "").strip()}


def explain(db_factory, group_id: str, template_document_id: str | None, label_name: str,
            prompt: str, lines: list[dict]) -> dict:
    """Why the new prompt still misses these lines - where the operator's value really is (this
    document / another document / printed nowhere / several values), with the evidence and what to
    do. One read of all the job's documents per job, the first EXPLAIN_JOBS jobs. Read-only."""
    db = db_factory()
    try:
        kind, obj = resolve(db, group_id, template_document_id, label_name)
        obj_id = obj.id
    finally:
        db.close()
    by_job: dict[str, list] = {}
    for line in lines:
        if line.get("job_id"):
            by_job.setdefault(line["job_id"], []).append(line)
    picked = list(by_job)[:EXPLAIN_JOBS]
    if not picked:
        raise HTTPException(status_code=400, detail="Every line is right: nothing to explain.")

    def run(job_id):
        session = db_factory()
        try:
            from app.models.custom_field import CustomField
            from app.models.field_mark import FieldMark

            fresh = session.get(FieldMark if kind == "mark" else CustomField, obj_id)
            return job_id, _explain_job(session, kind, fresh, label_name, prompt, job_id, by_job[job_id])
        except Exception as exc:  # noqa: BLE001
            logger.warning("prompt explain failed for job %s", job_id, exc_info=True)
            return job_id, {"where": "", "document": "", "evidence": "", "fix": "",
                            "reason": f"Could not read: {exc}"[:200]}
        finally:
            session.close()

    with ThreadPoolExecutor(max_workers=max(1, min(TEST_WORKERS, len(picked)))) as pool:
        results = dict(pool.map(run, picked))
    jobs = [{"job_id": j, "job_reference": by_job[j][0].get("job_reference") or j, "lines": len(by_job[j]),
             **results[j]} for j in picked]
    counts = {w: sum(1 for x in jobs if x["where"] == w) for w in WHERE}
    model, _ = extraction_model_safe(db_factory)
    return {"jobs": jobs, "counts": counts, "explained": len(jobs), "total_jobs": len(by_job), "model": model}


def extraction_model_safe(db_factory) -> tuple[str, bool]:
    db = db_factory()
    try:
        return extraction_model(db)
    finally:
        db.close()


# ---------------------------------------------------------------------------- Apply / Revert

def _save(db: Session, kind: str, obj, prompt: str, format_hint: str | None) -> None:
    """Through the template's own update functions - the same code the template editor uses."""
    from app.api.v1.field_marks import edit_custom_field, edit_mark
    from app.schemas.onboarding import CustomFieldEdit, MarkEdit

    if kind == "mark":
        edit_mark(obj.id, MarkEdit(extraction_prompt=prompt, value_format_hint=format_hint), db, None)
    else:
        edit_custom_field(obj.id, CustomFieldEdit(ai_prompt=prompt), db, None)


def apply(db: Session, group_id: str, template_document_id: str | None, label_name: str,
          prompt: str, format_hint: str | None, user, action: str = "apply") -> dict:
    from app.models.prompt_change import PromptChange

    kind, obj = resolve(db, group_id, template_document_id, label_name)
    editable, reason = _editable(kind, obj)
    if not editable:
        raise HTTPException(status_code=400, detail=reason)
    prompt = (prompt or "").strip()
    if not prompt:
        raise HTTPException(status_code=400, detail="The new prompt is empty.")
    old_prompt, old_hint = _current(kind, obj)
    new_hint = ((format_hint or "").strip() or None) if kind == "mark" else None
    if prompt == (old_prompt or "").strip() and new_hint == ((old_hint or "").strip() or None):
        raise HTTPException(status_code=400, detail="Nothing changed: the prompt and format hint are the same as now.")
    db.add(PromptChange(
        tenant_id=getattr(obj, "tenant_id", None), group_id=group_id,
        mark_id=obj.id if kind == "mark" else None, custom_field_id=obj.id if kind == "custom" else None,
        label_name=label_name[:100], old_prompt=old_prompt, new_prompt=prompt,
        old_format_hint=old_hint, new_format_hint=new_hint, action=action,
        changed_by_id=getattr(user, "id", None),
        changed_by_name=(getattr(user, "full_name", None) or getattr(user, "email", None) or "")[:255] or None))
    _save(db, kind, obj, prompt, new_hint)          # commits, with the history row
    logger.info("prompt %s for %s %s (%s) by %s", action, kind, obj.id, label_name,
                getattr(user, "email", None))
    return info(db, group_id, template_document_id, label_name)


def revert(db: Session, change_id: str, group_id: str, template_document_id: str | None,
           label_name: str, user) -> dict:
    from app.models.prompt_change import PromptChange

    change = db.get(PromptChange, change_id)
    kind, obj = resolve(db, group_id, template_document_id, label_name)
    if change is None or obj.id not in (change.mark_id, change.custom_field_id):
        raise HTTPException(status_code=404, detail="That change is not part of this field's history.")
    return apply(db, group_id, template_document_id, label_name, change.old_prompt or "",
                 change.old_format_hint, user, action="revert")
