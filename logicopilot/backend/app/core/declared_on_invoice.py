"""A line field decided by a statement the invoice prints ONCE for the whole invoice (30 Dec 2026).

Why: the product lines are read page by page. MAA/SE/04473 (Polyfit, 73 lines on two pages) prints
"EPCG LICENCE NO 0431011382" at the foot of the last page only: the 28 lines of page 1 came out Scheme
Code 00, the 45 of page 2 came out 12, and 4S files every line as 43 (drawback + zero duty EPCG). Of the
seven earlier exports with a licence number printed whose ERP entry is known, six are 43 in the ERP,
whatever was read (00, 12 or 19).

The rule is a setting of the ERP Excel column (template, excel_config):

    "declared": {"find": "<regular expression>",       # what the document prints
                 "then": "43",                         # what the column's field becomes, on every line
                 "instead_of": ["", "00", "12", "19"], # only these readings are replaced
                 "what": "EPCG licence number"}        # said in the field's note

It looks in the line's own document and in the other documents of the same invoice set (its packing
list) - never in another invoice of the job. Every other reading is kept, and a value an operator typed is
never touched. It writes the READING, so the job screen shows what the ERP gets, and it runs before
default_by and the fixed value skills: the rules that follow the scheme see it, and a customer's own skill
still wins.
"""
from __future__ import annotations

import json
import logging
import re

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

SOURCE = "declared"


def clean_rule(val) -> dict:
    """The setting, checked. Raises ValueError with a plain message."""
    if not isinstance(val, dict) or not str(val.get("find") or "").strip():
        raise ValueError("Declared needs the text to look for.")
    if not str(val.get("then") or "").strip():
        raise ValueError("Declared needs the value to set.")
    find = str(val["find"]).strip()
    try:
        re.compile(find)
    except re.error as e:
        raise ValueError(f"Declared: the text to look for is not a valid pattern ({e}).") from None
    old = val.get("instead_of")
    if not isinstance(old, list) or not old:
        raise ValueError("Declared needs the readings it replaces (an empty text = a blank reading).")
    return {"find": find, "then": str(val["then"]).strip(), "instead_of": [str(v or "").strip() for v in old],
            "what": str(val.get("what") or "").strip()[:100]}


def rules(config: dict | None) -> list[tuple[str, dict]]:
    """[(field, rule)] of the template's Excel columns. A rule that cannot be read is left out."""
    out = []
    for plan in (config or {}).get("sheets") or []:
        for col in plan.get("columns") or []:
            if not isinstance(col, dict) or not col.get("declared"):
                continue
            target = str(col.get("field") or "").split("@@")[0].strip()
            if not target or target.startswith("#"):
                continue
            try:
                out.append((target, clean_rule(col["declared"])))
            except ValueError as e:
                logger.warning("declared rule of %s left out: %s", target, e)
    return out


def page_text(extracted_json) -> str:
    pages = (extracted_json or {}).get("pages") if isinstance(extracted_json, dict) else None
    return "\n".join(p if isinstance(p, str) else json.dumps(p, ensure_ascii=False) for p in pages or [])


def apply(db: Session, job) -> int:
    """Set the reading of each line the rules decide. Returns how many lines changed. Does not commit."""
    from app.models.job import JobDocument, JobFieldValue
    from app.models.template_group import TemplateGroup

    group = db.get(TemplateGroup, job.group_id) if job.group_id else None
    found = rules(getattr(group, "excel_config", None))
    if not found:
        return 0
    docs = db.query(JobDocument).filter(JobDocument.job_id == job.id).all()
    texts = {d.id: page_text(d.extracted_json) for d in docs}
    changed = 0
    for target, rule in found:
        hits = {d.id: m for d in docs if (m := re.search(rule["find"], texts[d.id]))}
        if not hits:
            continue
        by_set = {d.set_index: hits[d.id] for d in docs if d.id in hits and d.set_index is not None}
        lines = 0
        for fv in db.query(JobFieldValue).filter(JobFieldValue.job_id == job.id, JobFieldValue.label_name == target,
                                                 JobFieldValue.row_index.isnot(None)).all():
            hit = hits.get(fv.job_document_id) or by_set.get(fv.set_index if fv.set_index is not None else 1)
            read = (fv.extracted_value or "").strip()
            if hit is None or fv.corrected_value is not None or read == rule["then"] or read not in rule["instead_of"]:
                continue
            fv.extracted_value = rule["then"]
            fv.value_source = SOURCE
            printed = " ".join((hit.group(1) if hit.re.groups else hit.group(0)).split())
            fv.source_note = f"{rule['what'] or 'Printed'}: {printed} (read as {read or 'blank'})"[:500]
            lines += 1
        if lines:
            logger.info("job %s: %s set to %s on %d line(s) - %s", job.reference, target, rule["then"], lines,
                        rule["what"] or rule["find"])
        changed += lines
    return changed


def safe_apply(db: Session, job) -> int:
    """apply() that never stops the extraction."""
    try:
        with db.begin_nested():
            n = apply(db, job)
            db.flush()
            return n
    except Exception:  # noqa: BLE001
        logger.exception("declared rules not applied to job %s", getattr(job, "id", "?"))
        return 0
