"""Skills from Checklists, step 3 (compare) - the checklist saved at job entry set beside the latest checklist,
field by field. PDF against PDF only.

  At entry  the Live IMPEX checklist PDF the robot generated and saved right after it created the job (the job's
            ERP files, "ERP Checklist" - app/core/checklist_compare.py:saved_checklist). A job without one cannot be
            compared. The Excel sheet is used only to create the job and is never read here.
  Latest    the latest checklist PDF (one uploaded by hand wins over the one the robot downloaded).
  Reading   ONE AI call reads both PDFs into the same template fields (the fields the template's ERP map fills,
            with their screen labels and ERP columns), so both are read the same way. Two PDFs with the same text
            are the same: no AI call, no difference.
  Diff      a field differs when the two checklists show different values. Same meaning written differently (12 =
            12.00, case, spaces) is no difference; "format" = probably the same value written another way;
            "changed" = the team changed the value after entry (a skill may come from it); "added" / "missing" =
            only the latest / only the entry checklist shows a value.

The result is kept on the comparison's job row (ChecklistBatchJob.before_data / after_data / diff), with
diff = {"state": "running" | "done" | "failed", "started": iso, "items": [...], "counts": {...}} and
before_data.source = "entry_checklist" (a result made the older way, against an Excel, is shown as not compared).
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
DPI = 120
STALE_MINUTES = 15       # a "running" row older than this was cut off (a restart) and may be run again
SOURCE = "entry_checklist"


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


def entry_file(job) -> Path | None:
    """The checklist PDF saved when the job was created in the ERP, or None."""
    from app.core.checklist_compare import captured_path, saved_checklist

    name = saved_checklist(job) if job is not None else None
    if not name or ".." in name.split("/"):
        return None
    p = captured_path(job, name)
    return p if p.exists() else None


def file_time(p: Path | None) -> str | None:
    """When a saved file was written (the checklist at entry: when the robot saved it), ISO."""
    return datetime.fromtimestamp(p.stat().st_mtime, timezone.utc).isoformat() if p is not None and p.exists() else None


def field_catalog(db: Session, job) -> dict:
    """What the AI reads from both checklists: the fields the template's ERP map fills -
    {"job": [{field, label, column}], "lines": {sheet: {"scope", "fields": [...]}}}."""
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
    out: dict = {"job": [], "lines": {}}
    seen_job: set[str] = set()
    for e in field_map(effective_config(grp)) if grp is not None and grp.excel_config else []:
        if e["kind"] != "field" or e["field"].startswith("#"):
            continue
        entry = {"field": e["field"], "label": labels.get(e["field"], e["field"]), "column": e["header"]}
        if e["scope"] == "job":
            if e["field"] not in seen_job:
                seen_job.add(e["field"])
                out["job"].append(entry)
        else:
            s = out["lines"].setdefault(e["sheet"], {"scope": e["scope"], "fields": []})
            if all(x["field"] != e["field"] for x in s["fields"]):
                s["fields"].append(entry)
    return out


def _fields_text(catalog: dict) -> list[str]:
    def _line(e: dict) -> str:
        extra = [f'shown as "{e["label"]}"' if e["label"] != e["field"] else "", f'ERP column "{e["column"]}"' if e["column"] else ""]
        extra = [x for x in extra if x]
        return f'- "{e["field"]}"' + (f" ({', '.join(extra)})" if extra else "")

    parts = ["JOB FIELDS (one value each):", *[_line(e) for e in catalog["job"]]]
    for sheet, s in catalog["lines"].items():
        parts += ["", f'LINES "{sheet}" (one row per {s["scope"] or "item"} on the checklist, in the checklist\'s order):',
                  *[_line(e) for e in s["fields"]]]
    return parts


def _prompt(catalog: dict, entry_text: str, latest_text: str) -> str:
    return "\n".join([
        "You get TWO customs checklists printed from the ERP (Live IMPEX) for the SAME job - for an import, the draft "
        "Bill of Entry. CHECKLIST A was printed when the job was created; CHECKLIST B is the latest one, after the team's "
        "work. The images come first for A, then for B; the page images are the truth, the extracted text helps with "
        "exact characters.",
        "Read what EACH checklist says for each field below, separately. Rules:",
        "- Copy each value exactly as printed on that checklist (same spelling, codes, units). Do not convert or correct.",
        "- null when that checklist does not show the field at all. Never guess, never copy from the other checklist.",
        "- Numbers as printed, without thousands separators. Dates as printed.",
        "",
        *_fields_text(catalog),
        "",
        'Answer JSON only: {"entry": {"job": {...}, "lines": {...}}, "latest": {"job": {...}, "lines": {...}}} where "job" is '
        '{"<field>": "<value>" or null} and "lines" is {"<sheet>": [{"<field>": "<value>" or null}, ...]}, using exactly the '
        "field and sheet names above. entry = CHECKLIST A, latest = CHECKLIST B.",
        "",
        "EXTRACTED TEXT OF CHECKLIST A:",
        entry_text[:15000],
        "",
        "EXTRACTED TEXT OF CHECKLIST B:",
        latest_text[:15000],
    ])


def pdf_text(path: Path) -> str:
    import fitz  # PyMuPDF

    with fitz.open(path) as doc:
        return "\n".join(doc[i].get_text() for i in range(min(len(doc), MAX_PAGES)))


def _same_text(a: str, b: str) -> bool:
    """The two checklists print the same thing (only the "Printed On" date may differ)."""
    import re

    norm = lambda t: re.sub(r"\d{1,2}-[A-Za-z]{3}-\d{4}\s*\n\s*Printed On", "", t)  # noqa: E731
    return " ".join(norm(a).split()) == " ".join(norm(b).split())


def read_pair(entry: Path, latest: Path, catalog: dict, *, tenant_id: str | None = None) -> tuple[dict, dict]:
    """Both checklist PDFs -> ({"job", "lines"} at entry, {"job", "lines"} latest) in the catalog's fields, in ONE
    AI call so both are read the same way. Raises on a PDF that cannot be opened or an AI call that fails."""
    import fitz  # PyMuPDF

    from app.core.llm import create_chat_completion_with_retry, reasoning_safe_chat_params

    content: list[dict] = [{"type": "text", "text": _prompt(catalog, pdf_text(entry), pdf_text(latest))}]
    with tempfile.TemporaryDirectory(prefix="chk_read_") as tmp:
        for tag, path in (("a", entry), ("b", latest)):
            with fitz.open(path) as doc:
                for i in range(min(len(doc), MAX_PAGES)):
                    png = Path(tmp) / f"{tag}{i}.png"
                    doc[i].get_pixmap(dpi=DPI).save(png)
                    content.append({"type": "image_url", "image_url": {"url": f"data:image/png;base64,{base64.b64encode(png.read_bytes()).decode()}"}})
    model = get_settings().openai_model
    resp = create_chat_completion_with_retry(
        timeout=240, tenant_id=tenant_id, model=model,
        **reasoning_safe_chat_params(model, temperature=0, max_tokens=12000),
        response_format={"type": "json_object"},
        messages=[{"role": "user", "content": content}],
    )
    data = json.loads(resp.choices[0].message.content or "{}")
    return (clean_read(data.get("entry") if isinstance(data.get("entry"), dict) else {}, catalog),
            clean_read(data.get("latest") if isinstance(data.get("latest"), dict) else {}, catalog))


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
    """The fields that differ between the checklist at entry (`sent`) and the latest checklist (`read`). A field
    neither shows is left out. Lines pair by position (Live IMPEX keeps the item order).
    -> [{field, label, sheet, line, sent (at entry), checklist (latest), nature: changed | format | added | missing}]"""
    from app.core.erp_learning import _same_text, maybe_format

    labels = {e["field"]: e["label"] for e in catalog["job"]}
    for s in catalog["lines"].values():
        for e in s["fields"]:
            labels.setdefault(e["field"], e["label"])
    out: list[dict] = []

    def _one(field: str, sv, cv, sheet: str, line: int | None) -> None:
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
        if not a and not b:
            continue                                # neither checklist shows such lines
        shown = {e["field"] for e in s["fields"] if any(r.get(e["field"]) is not None for r in a + b)}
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
    """Compare one job of a comparison: the checklist at entry against the latest checklist. The outcome (or the
    reason it could not be done) is saved on the row."""
    from app.models.job import Job

    now = datetime.now(timezone.utc)
    job = db.get(Job, row.job_id)
    try:
        if job is None:
            raise ValueError("The job was deleted.")
        entry = entry_file(job)
        if entry is None:
            raise ValueError("No checklist was saved when this job was created in the ERP - it cannot be compared.")
        latest = after_file(db, row)
        if latest is None:
            raise ValueError("No latest checklist yet - download it or upload it by hand.")
        catalog = field_catalog(db, job)
        if not catalog["job"] and not catalog["lines"]:
            raise ValueError("The template's ERP map has no fields to read.")
        if _same_text(pdf_text(entry), pdf_text(latest)):
            empty = {"job": {}, "lines": {}}
            first, last, items, same = empty, empty, [], True
        else:
            first, last = (reader or read_pair)(entry, latest, catalog, tenant_id=job.tenant_id)
            items, same = differences(first, last, catalog), False
        from app.core.checklist_compare import saved_checklist

        row.before_file = saved_checklist(job)
        row.before_source = "checklist"
        row.before_data = {**first, "source": SOURCE, "file": entry.name, "file_at": file_time(entry)}
        row.after_data = {**last, "file": latest.name}
        row.diff = {"state": "done", "started": now.isoformat(), "items": items, "counts": counts(items), "same": same,
                    "fields_read": sum(1 for v in last["job"].values() if v is not None)
                    + sum(1 for rows in last["lines"].values() for r in rows for v in r.values() if v is not None)}
        row.compare_error = None
    except Exception as exc:  # noqa: BLE001 - one job's failure never stops the others
        if not isinstance(exc, ValueError):
            logger.exception("checklist compare failed for row %s", row.id)
        row.diff = {"state": "failed", "started": now.isoformat()}
        row.compare_error = str(exc)[:500] if isinstance(exc, ValueError) else "Reading the checklists failed - try again."
    row.compared_at = datetime.now(timezone.utc)
    db.commit()


def current(row) -> bool:
    """A finished result made the current way (entry checklist vs latest checklist)."""
    d = row.diff if isinstance(row.diff, dict) else {}
    b = row.before_data if isinstance(row.before_data, dict) else {}
    return d.get("state") == "done" and b.get("source") == SOURCE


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
        if not current(r):
            continue
        for it in (r.diff.get("items") or []):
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
