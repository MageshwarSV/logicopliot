"""Skills from Checklists, step 3 (compare) - read the latest Live IMPEX checklist and set it beside what
Cargora sent, field by field.

  Before  what Cargora SENT to the ERP, by template field: the Excel workbook the robot really uploaded to
          Live IMPEX (it is built into the job's ERP files at entry - jobs/_erp_captured/<job>/*.xlsx, the
          newest one), read through the template's ERP map. Only for a job without that file: the learning
          loop's "sent" snapshot (app/core/erp_learning.py:record_sent - the operator's saved Excel, else the
          workbook rebuilt from the job's values now). The job itself is never changed. Never a checklist PDF.
  After   the latest checklist (a PDF uploaded by hand wins over the one the robot downloaded), read by
          the AI into the SAME template fields: the AI gets the field names, how the screen shows them and
          the ERP column each goes to - never the sent values, so it cannot copy them.
  Diff    only the fields the checklist shows. Same meaning written differently (12 = 12.00, case,
          spaces) is no difference; "format" = probably the ERP's own way of writing the same value
          (BLR -> INBLR4, NOS -> NUMBERS); "changed" = the team changed the value (a skill may come from it).

The result is kept on the comparison's job row (ChecklistBatchJob.before_data / after_data / diff), with
diff = {"state": "running" | "done", "started": iso, "items": [...], "counts": {...}}.
Nothing here runs by itself: a person presses Compare (app/api/v1/checklist_compare.py).
"""
from __future__ import annotations

import base64
import json
import logging
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy.orm import Session

from app.core.config import get_settings

logger = logging.getLogger(__name__)

MAX_PAGES = 6            # a BE checklist is 2-5 pages; more is a long item list
DPI = 130
STALE_MINUTES = 15       # a "running" row older than this was cut off (a restart) and may be run again


def after_file(db: Session, row) -> Path | None:
    """The latest checklist of a comparison row: the one uploaded by hand, else the robot's download."""
    from app.core.checklist_latest import latest_path
    from app.models.checklist_compare import ChecklistUpload

    if row.upload_id:
        u = db.get(ChecklistUpload, row.upload_id)
        if u is not None:
            p = Path(get_settings().uploads_dir) / u.path
            if p.exists():
                return p
    if row.latest_status == "done" and row.latest_file and ".." not in row.latest_file.split("/"):
        p = latest_path(row.job_id, row.latest_file)
        if p.exists():
            return p
    return None


def uploaded_excel(job) -> Path | None:
    """The workbook the robot uploaded to the ERP for this job (the newest .xlsx in its ERP files), or None."""
    folder = Path(get_settings().uploads_dir) / "jobs" / "_erp_captured" / job.id
    books = [p for p in folder.glob("*.xlsx") if p.is_file()] if folder.is_dir() else []
    return max(books, key=lambda p: p.stat().st_mtime) if books else None


def sent_fields(db: Session, job) -> tuple[dict, str, str]:
    """What Cargora sent, by template field -> (fields, source, file name). source: "uploaded" (the Excel the
    robot uploaded to the ERP) | "edited" / "rebuilt" (the learning loop's snapshot, for a job without it)."""
    from datetime import datetime as _dt

    from app.core.erp_learning import record_sent
    from app.core.erp_learning_map import read_as_fields
    from app.core.erp_rules import effective_config
    from app.models.erp_learning import ErpJobSnapshot
    from app.models.template_group import TemplateGroup

    book = uploaded_excel(job)
    grp = db.get(TemplateGroup, job.group_id)
    if book is not None and grp is not None and grp.excel_config:
        when = _dt.fromtimestamp(book.stat().st_mtime, timezone.utc).isoformat()
        return read_as_fields(book, effective_config(grp)), "uploaded", f"{book.name}|{when}"
    res = record_sent(db, job.id)
    if res.get("error"):
        raise ValueError(f"What Cargora sent cannot be read: {res['error']}.")
    snap = db.get(ErpJobSnapshot, res["snapshot_id"])
    return (snap.fields if snap is not None else {}), (snap.source if snap is not None else ""), ""


def field_catalog(db: Session, job, sent: dict) -> dict:
    """What the AI is asked to read: {"job": [{field, label, column}], "lines": {sheet: {"scope", "fields": [...]}}}
    - the fields of the sent snapshot, with the screen label (display_label) and the ERP column header."""
    from app.core.erp_learning_map import field_map
    from app.core.erp_rules import effective_config
    from app.models.custom_field import CustomField
    from app.models.field_mark import FieldMark
    from app.models.template_document import TemplateDocument
    from app.models.template_group import TemplateGroup

    grp = db.get(TemplateGroup, job.group_id)
    labels: dict[str, str] = {}
    for m in (db.query(FieldMark).join(TemplateDocument, TemplateDocument.id == FieldMark.document_id)
              .filter(TemplateDocument.group_id == job.group_id).all()):
        if m.display_label and m.label_name not in labels:
            labels[m.label_name] = m.display_label
    for c in db.query(CustomField).filter(CustomField.group_id == job.group_id).all():
        if c.display_label and c.label_name not in labels:
            labels[c.label_name] = c.display_label
    fmap = field_map(effective_config(grp)) if grp is not None else []
    column: dict[tuple[str, str], str] = {}
    scope: dict[str, str] = {}
    for e in fmap:
        if e["kind"] == "field":
            column.setdefault((e["sheet"], e["field"]), e["header"])
            scope.setdefault(e["sheet"], e["scope"])
    job_cols = {f: h for (_s, f), h in column.items()}

    def _entry(field: str, sheet: str | None) -> dict:
        col = column.get((sheet, field)) if sheet is not None else job_cols.get(field)
        return {"field": field, "label": labels.get(field, field), "column": col or ""}

    out = {"job": [_entry(f, None) for f in (sent.get("job") or {}) if not f.startswith("#")], "lines": {}}
    for sheet, rows in (sent.get("lines") or {}).items():
        names: list[str] = []
        for r in rows or []:
            for f in r:
                if not f.startswith("#") and f not in names:
                    names.append(f)
        if names:
            out["lines"][sheet] = {"scope": scope.get(sheet, "item"), "fields": [_entry(f, sheet) for f in names]}
    return out


def _prompt(catalog: dict, text: str) -> str:
    def _line(e: dict) -> str:
        extra = [f'shown as "{e["label"]}"' if e["label"] != e["field"] else "", f'ERP column "{e["column"]}"' if e["column"] else ""]
        extra = [x for x in extra if x]
        return f'- "{e["field"]}"' + (f" ({', '.join(extra)})" if extra else "")

    parts = [
        "You read a customs checklist printed from the ERP (Live IMPEX) - for an import, the draft Bill of Entry. "
        "The page images are the truth; the extracted text below helps with exact characters.",
        "Read what the CHECKLIST says for each field below. Rules:",
        "- Copy the value exactly as printed (same spelling, codes, units). Do not convert or correct it.",
        "- null when the checklist does not show that field at all. Never guess and never fill from other fields.",
        "- Numbers as printed, without thousands separators. Dates as printed.",
        "",
        "JOB FIELDS (one value each):",
        *[_line(e) for e in catalog["job"]],
    ]
    for sheet, s in catalog["lines"].items():
        parts += ["", f'LINES "{sheet}" (one row per {s["scope"] or "item"} on the checklist, in the checklist\'s order):',
                  *[_line(e) for e in s["fields"]]]
    parts += [
        "",
        'Answer JSON only: {"job": {"<field>": "<value>" or null, ...}, "lines": {"<sheet>": [{"<field>": "<value>" or null, ...}, ...]}}',
        "using exactly the field and sheet names above.",
        "",
        "EXTRACTED TEXT:",
        text[:20000],
    ]
    return "\n".join(parts)


def read_checklist(path: Path, catalog: dict, *, tenant_id: str | None = None) -> dict:
    """The checklist PDF -> {"job": {field: value|None}, "lines": {sheet: [{field: value|None}]}} in the
    catalog's fields. Raises on a PDF that cannot be opened or an AI call that fails."""
    import fitz  # PyMuPDF

    from app.core.llm import create_chat_completion_with_retry, reasoning_safe_chat_params

    content: list[dict] = []
    with fitz.open(path) as doc, tempfile.TemporaryDirectory(prefix="chk_read_") as tmp:
        text = "\n".join(doc[i].get_text() for i in range(min(len(doc), MAX_PAGES)))
        content.append({"type": "text", "text": _prompt(catalog, text)})
        for i in range(min(len(doc), MAX_PAGES)):
            png = Path(tmp) / f"p{i}.png"
            doc[i].get_pixmap(dpi=DPI).save(png)
            content.append({"type": "image_url", "image_url": {"url": f"data:image/png;base64,{base64.b64encode(png.read_bytes()).decode()}"}})
    model = get_settings().openai_model
    resp = create_chat_completion_with_retry(
        timeout=180, tenant_id=tenant_id, model=model,
        **reasoning_safe_chat_params(model, temperature=0, max_tokens=6000),
        response_format={"type": "json_object"},
        messages=[{"role": "user", "content": content}],
    )
    data = json.loads(resp.choices[0].message.content or "{}")
    return clean_read(data, catalog)


def _val(v) -> str | None:
    if v is None:
        return None
    s = str(v).strip()
    return None if s.lower() in ("", "null", "none", "n/a") else s


def clean_read(data: dict, catalog: dict) -> dict:
    """Keep only the catalog's fields; empty / "null" -> None (not on the checklist)."""
    job_in = data.get("job") if isinstance(data.get("job"), dict) else {}
    out: dict = {"job": {e["field"]: _val(job_in.get(e["field"])) for e in catalog["job"]}, "lines": {}}
    lines_in = data.get("lines") if isinstance(data.get("lines"), dict) else {}
    for sheet, s in catalog["lines"].items():
        rows = lines_in.get(sheet) if isinstance(lines_in.get(sheet), list) else []
        out["lines"][sheet] = [{e["field"]: _val(r.get(e["field"])) for e in s["fields"]} for r in rows if isinstance(r, dict)]
    return out


def differences(sent: dict, read: dict, catalog: dict) -> list[dict]:
    """The fields that differ between what Cargora sent and what the checklist shows. A field the checklist
    does not show (None) is left out. Lines pair by position (the checklist keeps the order Cargora sent).
    -> [{field, label, sheet, line, sent, checklist, nature: changed | format | added | missing}]"""
    from app.core.erp_learning import _same_text, maybe_format

    labels = {e["field"]: e["label"] for e in catalog["job"]}
    for s in catalog["lines"].values():
        for e in s["fields"]:
            labels.setdefault(e["field"], e["label"])
    out: list[dict] = []

    def _one(field: str, sv, cv, sheet: str, line: int | None) -> None:
        if cv is None and line is None:
            return                                  # not on the checklist
        sv, cv = str(sv or "").strip(), str(cv or "").strip()
        if not sv and not cv:
            return
        if sv and cv and _same_text(sv, cv):
            return
        nature = ("added" if not sv else "missing" if not cv else "format" if maybe_format(sv, cv) else "changed")
        out.append({"field": field, "label": labels.get(field, field), "sheet": sheet, "line": line,
                    "sent": sv, "checklist": cv, "nature": nature})

    sent_job = sent.get("job") or {}
    for e in catalog["job"]:
        _one(e["field"], sent_job.get(e["field"]), (read.get("job") or {}).get(e["field"]), "", None)
    for sheet, s in catalog["lines"].items():
        a = [r for r in ((sent.get("lines") or {}).get(sheet) or [])]
        b = (read.get("lines") or {}).get(sheet) or []
        if not b:
            continue                                # the checklist shows no such lines
        shown = {e["field"] for e in s["fields"] if any(r.get(e["field"]) is not None for r in b)}
        for i in range(max(len(a), len(b))):
            ra = a[i] if i < len(a) else {}
            rb = b[i] if i < len(b) else {}
            for e in s["fields"]:
                if e["field"] in shown:
                    _one(e["field"], ra.get(e["field"]), rb.get(e["field"]), sheet, i + 1)
    return out


def counts(items: list[dict]) -> dict:
    c = {"changed": 0, "format": 0, "added": 0, "missing": 0}
    for it in items:
        c[it["nature"]] = c.get(it["nature"], 0) + 1
    return c


def is_running(row, now: datetime | None = None) -> bool:
    d = row.diff if isinstance(row.diff, dict) else {}
    if d.get("state") != "running":
        return False
    try:
        started = datetime.fromisoformat(d.get("started") or "")
    except ValueError:
        return False
    now = now or datetime.now(timezone.utc)
    return (now - started).total_seconds() < STALE_MINUTES * 60


def compare_row(db: Session, row, *, reader=None) -> None:
    """Compare one job of a comparison: Before (sent), After (the checklist read), the differences.
    The outcome (or the reason it could not be done) is saved on the row."""
    from app.models.job import Job

    now = datetime.now(timezone.utc)
    job = db.get(Job, row.job_id)
    try:
        if job is None:
            raise ValueError("The job was deleted.")
        path = after_file(db, row)
        if path is None:
            raise ValueError("No latest checklist yet - download it or upload it by hand.")
        sent, source, sent_file = sent_fields(db, job)
        catalog = field_catalog(db, job, sent)
        if not catalog["job"] and not catalog["lines"]:
            raise ValueError("The template sends no fields to the ERP.")
        read = (reader or read_checklist)(path, catalog, tenant_id=job.tenant_id)
        items = differences(sent, read, catalog)
        row.before_data = {"job": sent.get("job") or {}, "lines": sent.get("lines") or {}, "source": source,
                           "file": sent_file.split("|")[0], "file_at": sent_file.split("|")[1] if "|" in sent_file else None}
        row.after_data = {**read, "file": path.name}
        row.diff = {"state": "done", "started": now.isoformat(), "items": items, "counts": counts(items),
                    "fields_read": sum(1 for v in read["job"].values() if v is not None)
                    + sum(1 for rows in read["lines"].values() for r in rows for v in r.values() if v is not None)}
        row.compare_error = None
    except Exception as exc:  # noqa: BLE001 - one job's failure never stops the others
        if not isinstance(exc, ValueError):
            logger.exception("checklist compare failed for row %s", row.id)
        row.diff = {"state": "failed", "started": now.isoformat()}
        row.compare_error = str(exc)[:500] if isinstance(exc, ValueError) else "Reading the checklist failed - try again."
    row.compared_at = datetime.now(timezone.utc)
    db.commit()


def run_batch(batch_id: str, row_ids: list[str], *, session_factory=None, reader=None) -> None:
    """Background: compare the given rows one after another, then mark the comparison compared."""
    from app.db.session import SessionLocal
    from app.models.checklist_compare import ChecklistBatch, ChecklistBatchJob

    db = (session_factory or SessionLocal)()
    try:
        for rid in row_ids:
            row = db.get(ChecklistBatchJob, rid)
            if row is not None and row.batch_id == batch_id:
                compare_row(db, row, reader=reader)
        b = db.get(ChecklistBatch, batch_id)
        if b is not None:
            rows = db.query(ChecklistBatchJob).filter(ChecklistBatchJob.batch_id == batch_id).all()
            if rows and all((r.diff or {}).get("state") in ("done", "failed") for r in rows):
                b.status = "compared"
                db.commit()
    finally:
        db.close()


def by_field(rows: list) -> list[dict]:
    """Across the comparison's jobs: each field the team changed, in how many jobs, with examples -
    what step 4 (suggested skills) starts from. Formats are listed apart."""
    agg: dict[tuple[str, str, str], dict] = {}
    for r in rows:
        d = r.diff if isinstance(r.diff, dict) else {}
        if d.get("state") != "done":
            continue
        for it in d.get("items") or []:
            k = (it["sheet"], it["field"], "format" if it["nature"] == "format" else "change")
            a = agg.setdefault(k, {"field": it["field"], "label": it["label"], "sheet": it["sheet"], "kind": k[2],
                                   "jobs": set(), "times": 0, "examples": []})
            a["jobs"].add(r.erp_job_no)
            a["times"] += 1
            pair = {"sent": it["sent"], "checklist": it["checklist"], "job": r.erp_job_no}
            if len(a["examples"]) < 3 and all((x["sent"], x["checklist"]) != (pair["sent"], pair["checklist"]) for x in a["examples"]):
                a["examples"].append(pair)
    out = [{**a, "jobs": len(a["jobs"])} for a in agg.values()]
    return sorted(out, key=lambda a: (a["kind"] != "change", -a["jobs"], -a["times"], a["label"]))
