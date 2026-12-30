"""An import's empty customs house code, filled before Auto ERP sends the job (29 Dec 2026).

CustomsHouseCode is looked up from port_of_entry + TransportModeCode while the documents are read. With
two waybills on a job one of them may leave its port_of_entry box empty, and that empty box was the one
looked at (JOB-3AED8A, JOB-B0FF42: CHENNAI was there); with no port on the papers there is nothing to look
up at all. Auto ERP then worked the branch out, sent the job, and the ERP refused the whole entry:
"GENERAL CustomsHouseCode This field is mandatory".

So, for a field still empty: the same table is asked again with any port the job does hold, else with the
branch the job goes in at (Chennai + A -> INMAA4). A city with several houses (Chennai by sea: INMAA1,
INENR1, INKAT1) takes the one this template's jobs use most. Always shown on the job to check.

An export's customs house (export_house): the papers print the sea port the goods leave from (NHAVA SHEVA),
the entry is filed at the house of the branch (ICD Hyderabad). JOB-87B7F0 was sent from Hyderabad with INNSA1:
"The selected custom house is not available" - none of that branch's 373 sea exports in the ERP used it, and
4S had the same mistake put right by hand the day before (MUM/SE/0936 -> HYD/SE/1764). So a house its branch
has never used, by air or sea, gives way to the one this exporter's ERP jobs at that branch use. An empty box
is left alone: a job with too little read may not even say whether it goes by air or sea.

JOB-01CC13 (30 Dec 2026): the invoice says ICD BANGALORE, the AI gave the airport's code (INBLR4) on a sea
export and another code on the packing list. On a template for one way only (Sea Export), that is no doubt about
the mode: every code read has to give way when none of them is a house the branch uses for that way.
"""
from __future__ import annotations

import logging
from collections import Counter

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

LABEL = "CustomsHouseCode"
PORT = "port_of_entry"
SOURCE = "branch_port"          # JobFieldValue.value_source of a code filled here
EXPORT_HEADER = "customhousecode"
MIN_BRANCH_JOBS = 50            # the branch's own exports in the ERP before "never used" means anything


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


def _branch_code(db: Session, branch: str) -> str:
    """The branch as the ERP's job numbers write it: Hyderabad -> HYD."""
    from app.core.branch_reads import MORE_CODES
    from app.core.erp_learning import schedule
    from app.core.erp_learning_queue import BRANCH_CODES

    codes = {**BRANCH_CODES, **MORE_CODES, **{str(k).strip().upper(): str(v).strip().upper()
                                              for k, v in (schedule(db).get("branch_codes") or {}).items()}}
    return codes.get((branch or "").strip().upper(), "")


def export_house(db: Session, job, branch: str, items: list | None = None) -> list[str]:
    """An export's customs house its branch never uses (see the module text)."""
    from app.core.auto_erp_complete import _Fields
    from app.core.auto_erp_items import field_item
    from app.core.excel_entry import _code_in_brackets
    from app.core.export_ports import _REG_LOAD, _columns, _words, both_ways, stream_of, usual_port
    from app.models.erp_job_register import ErpJobRegister as Reg
    from app.models.job import JobFieldValue
    from app.models.template_group import TemplateGroup

    group = db.get(TemplateGroup, job.group_id) if job.group_id else None
    if group is None or "export" not in (group.mode or "").lower():
        return []
    label = _columns(group.excel_config, (EXPORT_HEADER,)).get(EXPORT_HEADER)
    at = _branch_code(db, branch)
    if not label or not at:
        return []
    fvs = db.query(JobFieldValue).filter(JobFieldValue.job_id == job.id, JobFieldValue.row_index.is_(None),
                                         JobFieldValue.label_name.in_([label, "ERP Consignee Name"])).all()
    boxes = [fv for fv in fvs if fv.label_name == label]
    exporter = _words(next((v for fv in fvs if fv.label_name != label and (v := (fv.value or "").strip())), ""))
    if not boxes or not exporter or any(fv.corrected_value is not None or fv.value_source == "skill" for fv in boxes):
        return []
    said = {v: _code_in_brackets(v).strip().upper() for fv in boxes if (v := (fv.value or "").strip())}
    held = {c for c in said.values() if _REG_LOAD.match(f"({c})")}
    # A box without a code ("ICD BANGALORE") is no objection when it names the place of one with a code
    # ("Bangalore (INBLR4)"); any other text is left for a person.
    places = [w for v, c in said.items() if c in held and (w := _words(v.split("(")[0])) and w != c]
    if not held or any(c not in held and not any(f" {w} " in f" {_words(v)} " for w in places)
                       for v, c in said.items()):
        return []
    stream = stream_of(db, job, group)
    # An air house ends in 4. Where the job itself says air or sea, a code of the other kind means that
    # is in doubt, and so do two codes.
    one_way = not both_ways(group)
    if not one_way and (len(held) != 1 or (stream == "Air") != next(iter(held)).endswith("4")):
        return []
    used: list[tuple[str, bool]] = []
    for load, party, by in db.query(Reg.load_port, Reg.party_name, Reg.trans_mode).filter(
            Reg.tenant_id == job.tenant_id, Reg.job_type == "Export", Reg.branch == at).all():
        if not (m := _REG_LOAD.match(load or "")):
            continue
        if m.group(1) in held and (by == stream or not one_way):
            return []
        if by == stream:
            used.append((m.group(1), _words(party) == exporter))
    if len(used) < MIN_BRANCH_JOBS:
        return []
    house, n, total = usual_port([c for c, mine in used if mine])
    if not house:
        return []
    choices = _Fields(db, job).options.get(label)
    value = next((o for o in choices if _code_in_brackets(o).upper() == house), "") if choices else house
    if not value:
        return []
    by_way = f" for {stream.lower()} exports" if one_way else ""
    are = "is not a customs house" if len(held) == 1 else "are not customs houses"
    why = (f"{', '.join(sorted(held))} {are} the {branch} branch uses{by_way}; {n} of this exporter's {total} "
           f"ERP jobs there use {house} - please check")
    for fv in boxes:
        fv.extracted_value, fv.value_source, fv.source_note = value, SOURCE, why
    db.flush()
    if items is not None:
        row = field_item(label, value, why, boxes)
        row["status"] = "confirm"
        items[:] = [i for i in items if i.get("label") != label]
        items.append(row)
    return [f"{label} = {value} ({why})"]


def safe_fill(db: Session, job, branch: str, items: list | None = None) -> list[str]:
    """fill and export_house, which can never stop an ERP entry."""
    notes: list[str] = []
    for step in (fill, export_house):
        try:
            with db.begin_nested():
                notes += step(db, job, branch, items)
        except Exception:  # noqa: BLE001
            logger.exception("job %s: customs house code not filled", getattr(job, "reference", ""))
    return notes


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
