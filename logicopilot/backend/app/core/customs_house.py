"""An import's empty customs house code, filled before Auto ERP sends the job (29 Dec 2026).

CustomsHouseCode is looked up from port_of_entry + TransportModeCode while the documents are read. With
two waybills on a job one of them may leave its port_of_entry box empty, and that empty box was the one
looked at (JOB-3AED8A, JOB-B0FF42: CHENNAI was there); with no port on the papers there is nothing to look
up at all. Auto ERP then worked the branch out, sent the job, and the ERP refused the whole entry:
"GENERAL CustomsHouseCode This field is mandatory".

So, for a field still empty: the same table is asked again with any port the job does hold, else with the
branch the job goes in at (Chennai + A -> INMAA4). A city with several houses (Chennai by sea: INMAA1,
INENR1, INKAT1) takes the one this template's jobs use most. Always shown on the job to check.
"""
from __future__ import annotations

import logging
from collections import Counter

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

LABEL = "CustomsHouseCode"
PORT = "port_of_entry"
SOURCE = "branch_port"          # JobFieldValue.value_source of a code filled here


def _codes(db: Session, cf, keys: list[str]) -> list[str]:
    """The table's active codes for these keys, each once."""
    from app.models.custom_field_reference import CustomFieldReferenceValue as Ref

    want = [k.strip().casefold() for k in keys]
    out: list[str] = []
    for r in db.query(Ref).filter(Ref.custom_field_id == cf.id, Ref.is_active.is_(True)).all():
        have = [(getattr(r, f"match_value_{i + 1}") or "").strip().casefold() for i in range(len(want))]
        code = (r.resolved_value or "").strip()
        if have == want and code and code not in out:
            out.append(code)
    return out


def _most_used(db: Session, job, codes: list[str]) -> str:
    from app.models.job import Job, JobFieldValue

    used = Counter(v for (v,) in db.query(JobFieldValue.extracted_value).join(Job, Job.id == JobFieldValue.job_id).filter(
        Job.group_id == job.group_id, Job.gk2_status == "submitted", JobFieldValue.label_name == LABEL,
        JobFieldValue.extracted_value.in_(codes)).order_by(Job.created_at.desc()).limit(500).all())
    return max(codes, key=lambda c: (used[c], -codes.index(c)))


def fill(db: Session, job, branch: str, items: list | None = None) -> list[str]:
    from app.core.auto_erp_items import field_item
    from app.models.custom_field import CustomField
    from app.models.job import JobFieldValue

    cf = db.query(CustomField).filter(CustomField.group_id == job.group_id, CustomField.label_name == LABEL).first()
    labels = [lb.strip() for lb in (getattr(cf, "lookup_key_label", None) or "").split(",") if lb.strip()]
    if cf is None or not getattr(cf, "is_target_value", False) or PORT not in labels or len(labels) > 4:
        return []
    values: dict[str, list] = {}
    for fv in db.query(JobFieldValue).filter(JobFieldValue.job_id == job.id, JobFieldValue.row_index.is_(None),
                                             JobFieldValue.label_name.in_([LABEL] + labels)).all():
        values.setdefault(fv.label_name, []).append(fv)
    boxes = values.get(LABEL, [])
    if any((fv.value or "").strip() for fv in boxes):
        return []
    held = {lb: [v for fv in values.get(lb, []) if (v := (fv.value or "").strip())] for lb in labels}
    if any(not held[lb] for lb in labels if lb != PORT):
        return []
    for port, how in [(p, f"port of entry {p}") for p in held[PORT]] + ([(branch, f"the job's branch {branch}")] if branch else []):
        codes = _codes(db, cf, [port if lb == PORT else held[lb][0] for lb in labels])
        if not codes:
            continue
        code = codes[0] if len(codes) == 1 else _most_used(db, job, codes)
        why = f"no code was read; taken from {how} - check it in the ERP"
        if not boxes:
            boxes = [JobFieldValue(tenant_id=job.tenant_id, job_id=job.id, custom_field_id=cf.id, label_name=LABEL)]
            db.add(boxes[0])
        for fv in boxes:
            fv.extracted_value, fv.value_source, fv.source_note = code, SOURCE, why
            if fv.corrected_value is not None:
                fv.corrected_value = None          # a blank "correction" would hide the code
        db.flush()
        if items is not None:
            items[:] = [i for i in items if i.get("label") != LABEL]
            items.append(field_item(LABEL, code, why, boxes))
        return [f"{LABEL} = {code} ({why})"]
    return []


def safe_fill(db: Session, job, branch: str, items: list | None = None) -> list[str]:
    """fill, which can never stop an ERP entry."""
    try:
        with db.begin_nested():
            return fill(db, job, branch, items)
    except Exception:  # noqa: BLE001
        logger.exception("job %s: customs house code not filled", getattr(job, "reference", ""))
        return []


def refresh_for_retry(db: Session, job) -> list[str]:
    """The same before a failed Auto ERP job is sent again."""
    from app.api.v1.jobs import entry_values_and_rows
    from app.core.auto_erp import ready_script

    try:
        script = ready_script(db, job)
        field = (getattr(script, "branch_field", None) or "").strip()
        branch = str(entry_values_and_rows(db, job)[0].get(field) or "").strip() if field else ""
    except Exception:  # noqa: BLE001
        logger.exception("job %s: branch not read before the retry", getattr(job, "reference", ""))
        return []
    data = dict(job.auto_erp_items or {})
    items = [dict(i) for i in (data.get("items") or [])]
    notes = safe_fill(db, job, branch, items)
    if notes:
        data["items"] = items
        job.auto_erp_items = data
    return notes
