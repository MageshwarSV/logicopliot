"""A sea import whose bill carries the goods on to another of our branches is entered there (30 Dec 2026).

The Sea Import template's branch is a fixed "Chennai". SEG AUTOMOTIVE's goods land at Chennai and are delivered
to Bangalore, cleared at Whitefield (INWFD6): 4S enters them on the Bangalore login by hand (BLR/SI/0398), while
Auto ERP sent the same shipments to Chennai, INMAA1 (MAA/SI/04671), or failed there (JOB-5A3E96, JOB-CAB93D).

Both must hold, before Auto ERP sends the job:
  1. the bill of lading made out to the importer says so: the branch's city as the port of discharge and, right
     under it, another branch of the branch field's own list as the place of delivery;
  2. the ERP's job list already has sea imports of this importer at that branch (MIN_JOBS). A customer whose goods
     go on to Bangalore after clearing at Chennai (FOXCONN) has none there and stays at Chennai.
The customs house changes with the branch: the template table's code for the city that those ERP jobs use. No such
code, or a branch or house a person typed: nothing changes. Always shown on the job to check.
"""
from __future__ import annotations

import logging
import re
from collections import Counter

logger = logging.getLogger(__name__)

SOURCE = "delivery_branch"      # JobFieldValue.value_source of a value filled here
MIN_JOBS = 3
_DEST = re.compile(r"^\s*\((IN[A-Z0-9]{3,4})\)")
_NAME_MIN = 8                   # letters of a company name before one may be the start of the other (the ERP cuts it)


def delivered_to(text: str, landed: str, branches: list[str]) -> str:
    """The branch named as the place of delivery directly under `landed`, the port of discharge."""
    for name in branches:
        if re.search(rf"\b{re.escape(landed)}\b[^\n]{{0,20}}\n\s*(?:place of delivery[^\n]{{0,12}}\n\s*)?"
                     rf"{re.escape(name)}\b[^\n]{{0,12}}(?:\n|$)", text or "", re.I):
            return name
    return ""


def _same_party(a: str, b: str) -> bool:
    return min(len(a), len(b)) >= _NAME_MIN and (a.startswith(b) or b.startswith(a))


def move(db, job, branch_field: str, branch: str) -> list[tuple[str, str, str, list]]:
    """[(label, value, why, boxes)] of what was changed: the branch and its customs house, or nothing."""
    from app.core import customs_house
    from app.core.export_ports import _words
    from app.core.house_bill import page_texts
    from app.models.custom_field import CustomField
    from app.models.erp_job_register import ErpJobRegister as Reg
    from app.models.job import JobDocument, JobFieldValue
    from app.models.template_document import TemplateDocument
    from app.models.template_group import TemplateGroup

    group = db.get(TemplateGroup, job.group_id) if job.group_id else None
    mode = (group.mode or "").lower() if group is not None else ""
    if "import" not in mode or "sea" not in mode or not branch:
        return []
    cfs = {cf.label_name: cf for cf in db.query(CustomField).filter(
        CustomField.group_id == job.group_id, CustomField.label_name.in_([branch_field, customs_house.LABEL])).all()}
    field, house_cf = cfs.get(branch_field), cfs.get(customs_house.LABEL)
    others = [o for o in (getattr(field, "fixed_options", None) or []) if isinstance(o, str)
              and o.strip().casefold() != branch.casefold()]
    keys = [k.strip() for k in (getattr(house_cf, "lookup_key_label", None) or "").split(",") if k.strip()]
    if not others or customs_house.PORT not in keys:
        return []

    boxes: dict[str, list] = {}
    for fv in db.query(JobFieldValue).filter(
            JobFieldValue.job_id == job.id, JobFieldValue.row_index.is_(None),
            JobFieldValue.label_name.in_([branch_field, customs_house.LABEL, "ERP Consignee Name", *keys])).all():
        boxes.setdefault(fv.label_name, []).append(fv)
    ours = boxes.get(branch_field, []) + boxes.get(customs_house.LABEL, [])
    if not boxes.get(branch_field) or not boxes.get(customs_house.LABEL) or any(
            fv.corrected_value is not None or fv.value_source == "skill" for fv in ours):
        return []

    def held(label: str) -> str:
        return next((v for fv in boxes.get(label, []) if (v := (fv.value or "").strip())), "")

    party = _words(held("ERP Consignee Name"))
    bills = [_text for jd in db.query(JobDocument).join(
        TemplateDocument, TemplateDocument.id == JobDocument.template_document_id).filter(
        JobDocument.job_id == job.id, TemplateDocument.doc_type == "BL").all() if (_text := "\n".join(page_texts(jd)))]
    named = [t for t in bills if party and party[:12].strip() in _words(t)]
    to = {delivered_to(t, branch, others) for t in (named or bills)}
    if len(to) != 1 or not (new := to.pop()):
        return []

    at = customs_house._branch_code(db, new)
    rows = db.query(Reg.party_name, Reg.dest_port).filter(
        Reg.tenant_id == job.tenant_id, Reg.job_type == "Import", Reg.trans_mode == "Sea", Reg.branch == at).all() if at else []
    ports = Counter(m.group(1) for name, port in rows
                    if _same_party(_words(name), party) and (m := _DEST.match(port or "")))
    if sum(ports.values()) < MIN_JOBS:
        return []
    port, n = ports.most_common(1)[0]
    codes = [c for c in customs_house._codes(db, house_cf, [new if k == customs_house.PORT else held(k) for k in keys])
             if c.upper().startswith(port)]
    if len(codes) != 1:
        return []

    why = (f"the bill of lading says delivery {new}, and {n} sea imports of this importer are at {new} "
           f"({codes[0]}) in the ERP - please check")
    out = []
    for label, value in ((branch_field, new), (customs_house.LABEL, codes[0])):
        for fv in boxes[label]:
            fv.extracted_value, fv.value_source, fv.source_note = value, SOURCE, why
        out.append((label, value, why, boxes[label]))
    db.flush()
    logger.info("job %s: branch %s -> %s, customs house %s", getattr(job, "reference", ""), branch, new, codes[0])
    return out


def safe_move(db, job, branch_field: str, branch: str) -> list[tuple[str, str, str, list]]:
    """move, which can never stop an ERP entry."""
    try:
        with db.begin_nested():
            return move(db, job, branch_field, branch)
    except Exception:  # noqa: BLE001
        logger.exception("job %s: place of delivery not checked", getattr(job, "reference", ""))
        return []
