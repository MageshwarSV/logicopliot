"""An air import read as landing at an airport its importer does not use (31 Dec 2026).

BLR/AI/4640 (Flextronics, Sandavellore near Chennai) was entered at Bangalore. The job holds two waybills:
one read CHENNAI, the other - DHL's label, "ABLR  CN-SHA-NHE  IN-MAA-PBD  PBBA" - read BANGALORE from the
courier's sorting code. Between 21 and 23 Dec six more went there the same way (FedEx prints BLR beside
"FEDEX AWB COPY"), each of them already entered at Chennai by hand. In the ERP Flextronics has 2,921 air
imports at Chennai and 8 at Bangalore.

Both must hold, before Auto ERP sends the job:
  1. the ERP's job list has this importer's air imports nearly always at ANOTHER branch (MIN_JOBS, MIN_SHARE);
  2. the job's own papers side with that branch: another waybill was read as landing there; or the consignee's
     PIN is in that branch's state, not in this one's, and no waybill writes this branch's city out - a
     courier's label only has the code ("602106 / TN-IN / BLR / FEDEX AWB COPY").
History alone never moves a job: Terex goes through Bangalore, but the waybill of MAA/AI/39477 says CHENNAI, and
its BLR is only the stop on the way.

The first version (12:32 the same day) looked the importer up by its ERP name, which Auto ERP only fills in later:
played over 508 past Flextronics jobs as if misread, it caught 117. Now the name on the papers is enough
(FLEXTRONICS TECH (I) Pvt Ltd = FLEXTRONICS TECHNOLOGIES (INDIA) PRIVATELIMITED). And when the ERP is all but certain
(STRONG_JOBS, STRONG_SHARE): a scanned waybill, whose text cannot be searched, does not stand against the PIN; and
where the papers settle nothing, the job waits for a person instead of going in at an office the importer never uses.

The customs house and the airport boxes change with the branch. A branch or house a person typed, or a fixed
value skill set, is left alone. Always shown on the job to check.
"""
from __future__ import annotations

import difflib
import logging
import re
from collections import Counter

logger = logging.getLogger(__name__)

SOURCE = "arrival_branch"       # JobFieldValue.value_source of a value filled here
MIN_JOBS = 20                   # the importer's air imports in the ERP before "nearly always" means anything
MIN_SHARE = 0.9
STRONG_JOBS = 100               # all but certain: enough to stop a job the papers do not settle
STRONG_SHARE = 0.97
ADDRESS = "Consignee Address"
_AIRPORT = re.compile(r"^\s*\(IN([A-Z]{3})\d?\)")


# The first two digits of a PIN are the state's. Branch code -> its state's.
_PINS = {"MAA": ("60", "61", "62", "63", "64"), "TUT": ("60", "61", "62", "63", "64"), "BLR": ("56", "57", "58", "59"),
         "HYD": ("50",), "COK": ("67", "68", "69"), "MUM": ("40", "41", "42", "43", "44")}
_PIN = re.compile(r"(?<!\d)([1-9]\d{2}) ?(\d{3})(?!\d)")
_OTHER_NAMES = {"BLR": ("BENGALURU",), "MAA": ("MADRAS",), "MUM": ("BOMBAY",), "COK": ("KOCHI",)}


def pin_sides_with(address: str, code: str, at: str) -> str:
    """The consignee's PIN when it lies in the state of branch `code` and not in that of `at`, else ""."""
    pins = [m.group(1) + m.group(2) for m in _PIN.finditer(address or "")]
    if not pins or code not in _PINS or at not in _PINS or _PINS[code] == _PINS[at]:
        return ""
    return pins[-1] if all(p[:2] in _PINS[code] for p in pins) else ""


def names_city(text: str, branch: str, at: str) -> bool:
    return any(re.search(rf"\b{re.escape(n)}\b", text or "", re.I) for n in (branch, *_OTHER_NAMES.get(at, ())))


# Where a company's own name ends and what every company is called begins.
_NAME_ENDS = {"PRIVATE", "PRIVATELIMITED", "LIMITED", "INDIA", "I", "COMPANY", "CORPORATION", "INCORPORATED", "LLP"}


def company(name: str) -> str:
    """The company's own name: FLEXTRONICS TECH (I) Pvt Ltd. and FLEXTRONICS TECHNOLOGIES (INDIA) PRIVATELIMITED
    are both FLEXTRONICS TECHNOLOGIES."""
    from app.core.auto_erp_match import norm_company

    out: list[str] = []
    for w in norm_company(name).split():
        if w in _NAME_ENDS and out:
            break
        out.append(w)
    return " ".join(out)


def same_company(a: str, b: str) -> bool:
    """The same, or typed a little differently (FLEXTRONICS TECHINOLOGIES, FLEXTRONICS TECHNOL)."""
    if a == b:
        return True
    first = a.split()[0]
    return (len(first) >= 5 and first == b.split()[0] and min(len(a), len(b)) >= 12
            and difflib.SequenceMatcher(None, a, b).ratio() >= 0.85)


def usual_branch(rows: list[tuple[str, str]], at: str) -> tuple[str, str, int, int] | None:
    """(branch code, airport code, jobs there, all jobs) of an importer whose air imports go nearly always
    through one branch that is not `at`. `rows` = (branch, destination port) of its jobs in the ERP."""
    by = Counter(b for b, _p in rows if b)
    total = sum(by.values())
    if total < MIN_JOBS:
        return None
    top, n = by.most_common(1)[0]
    if top == at or n / total < MIN_SHARE:
        return None
    ports = Counter(m.group(1) for b, p in rows if b == top and (m := _AIRPORT.match(p or "")))
    return (top, ports.most_common(1)[0][0], n, total) if ports else None


def decide(db, job, branch_field: str, branch: str) -> dict | None:
    """What to do with a job about to go in at `branch`: {branch, house, boxes, why} to move it, {hold: why} to
    let a person look, or None. Reads only."""
    from sqlalchemy import func

    from app.core import customs_house
    from app.core.auto_erp import _DOC_ADDRESS_LABELS
    from app.core.house_bill import page_texts
    from app.core.party_learning import DOC_NAME_LABELS, NAME_LABEL
    from app.models.custom_field import CustomField
    from app.models.erp_job_register import ErpJobRegister as Reg
    from app.models.job import JobDocument, JobFieldValue
    from app.models.template_document import TemplateDocument
    from app.models.template_group import TemplateGroup

    group = db.get(TemplateGroup, job.group_id) if job.group_id else None
    mode = (group.mode or "").lower() if group is not None else ""
    at = customs_house._branch_code(db, branch)
    if "import" not in mode or "air" not in mode or not at:
        return None
    cfs = {cf.label_name: cf for cf in db.query(CustomField).filter(
        CustomField.group_id == job.group_id, CustomField.label_name.in_([branch_field, customs_house.LABEL])).all()}
    field, house_cf = cfs.get(branch_field), cfs.get(customs_house.LABEL)
    options = [o.strip() for o in (getattr(field, "fixed_options", None) or []) if isinstance(o, str) and o.strip()]
    keys = [k.strip() for k in (getattr(house_cf, "lookup_key_label", None) or "").split(",") if k.strip()]
    if not options or customs_house.PORT not in keys:
        return None

    addresses = [ADDRESS, *(lb for lb in _DOC_ADDRESS_LABELS if lb != ADDRESS)]
    boxes: dict[str, list] = {}
    for fv in db.query(JobFieldValue).filter(
            JobFieldValue.job_id == job.id, JobFieldValue.row_index.is_(None), JobFieldValue.label_name.in_(
                [branch_field, customs_house.LABEL, NAME_LABEL, *addresses, *DOC_NAME_LABELS, *keys])).all():
        boxes.setdefault(fv.label_name, []).append(fv)
    ours = boxes.get(branch_field, []) + boxes.get(customs_house.LABEL, [])
    if not boxes.get(branch_field) or any(
            (fv.corrected_value or "").strip() or fv.value_source == "skill" for fv in ours):
        return None

    def held(label: str) -> str:
        return next((v for fv in boxes.get(label, []) if (v := (fv.value or "").strip())), "")

    # The ERP name when the job has it (it is usually filled later), else the name on the papers.
    names = {company(v) for lb in (NAME_LABEL, *DOC_NAME_LABELS) if (v := held(lb))} - {""}
    if not names:
        return None
    parties: dict[str, bool] = {}
    rows = []
    for name, b, p, n in db.query(Reg.party_name, Reg.branch, Reg.dest_port, func.count()).filter(
            Reg.tenant_id == job.tenant_id, Reg.job_type == "Import", Reg.trans_mode == "Air").group_by(
            Reg.party_name, Reg.branch, Reg.dest_port).all():
        if name not in parties:
            own = company(name)
            parties[name] = bool(own) and any(same_company(own, x) for x in names)
        if parties[name]:
            rows += [(b, p)] * n
    usual = usual_branch(rows, at)
    if usual is None:
        return None
    code, airport, n, total = usual
    new = next((o for o in options if customs_house._branch_code(db, o) == code), "")
    if not new:
        return None
    strong = total >= STRONG_JOBS and n / total >= STRONG_SHARE
    known = f"{n} of {total} air imports of this importer are at {new} in the ERP"

    clue = ""
    if any((fv.value or "").strip().casefold() == new.casefold() for fv in boxes.get(customs_house.PORT, [])):
        clue = f"another waybill on the job says {new}"
    else:
        address = next((v for lb in addresses if _PIN.search(v := held(lb))), "")
        pin = pin_sides_with(address, code, at)
        texts = [t for jd in db.query(JobDocument).join(
            TemplateDocument, TemplateDocument.id == JobDocument.template_document_id).filter(
            JobDocument.job_id == job.id, TemplateDocument.doc_type == "BL").all()
            if (t := "\n".join(page_texts(jd))).strip()]
        if pin and texts and not any(names_city(t, branch, at) for t in texts):
            clue = f"the consignee's PIN {pin} is on the {new} side and no waybill names {branch}"
        elif pin and not texts and strong:
            clue = f"the consignee's PIN {pin} is on the {new} side"
        elif strong and not pin_sides_with(address, at, code):
            return {"hold": f"the airport was read as {branch}, but {known}, and the papers do not settle which is "
                            f"right. Look at the airport on the waybill, correct {branch_field} if it is wrong, "
                            f"then submit."}
        else:
            return None
    want = [new if k == customs_house.PORT else held(k) or ("A" if k == "TransportModeCode" else "") for k in keys]
    codes = [c for c in customs_house._codes(db, house_cf, want)
             if c.upper().startswith("IN" + airport)]
    if len(codes) != 1:
        return {"hold": f"{clue}, and {known}, but the customs house for {new} could not be worked out. Choose "
                        f"{branch_field} and {customs_house.LABEL}, then submit."}
    return {"branch": new, "house": codes[0], "boxes": boxes, "why": f"{clue}, and {known} - please check"}


def move(db, job, branch_field: str, branch: str) -> tuple[list[tuple[str, str, str, list]], str]:
    """([(label, value, why, boxes)], "") of what was changed - the branch and its customs house, or nothing - or
    ([], why) when the job must wait for a person."""
    from app.core import customs_house
    from app.models.job import JobFieldValue

    to = decide(db, job, branch_field, branch)
    if to is None or to.get("hold"):
        return [], (to or {}).get("hold", "")
    boxes, why, out = to["boxes"], to["why"], []
    if not boxes.get(customs_house.LABEL):
        boxes[customs_house.LABEL] = [JobFieldValue(tenant_id=job.tenant_id, job_id=job.id, label_name=customs_house.LABEL)]
        db.add(boxes[customs_house.LABEL][0])
    for label, value in ((branch_field, to["branch"]), (customs_house.LABEL, to["house"])):
        for fv in boxes[label]:
            fv.extracted_value, fv.value_source, fv.source_note = value, SOURCE, why
            fv.corrected_value = None              # only ever a blank one here: it would hide the value
        out.append((label, value, why, boxes[label]))
    for fv in boxes.get(customs_house.PORT, []):   # the misread airport, so the job reads one way
        if not (fv.corrected_value or "").strip() and (fv.extracted_value or "").strip().casefold() == branch.casefold():
            fv.extracted_value, fv.value_source, fv.source_note = to["branch"].upper(), SOURCE, why
    db.flush()
    logger.info("job %s: branch %s -> %s, customs house %s", getattr(job, "reference", ""), branch, to["branch"], to["house"])
    return out, ""


def safe_move(db, job, branch_field: str, branch: str) -> tuple[list[tuple[str, str, str, list]], str]:
    """move, which can never stop an ERP entry by failing."""
    try:
        with db.begin_nested():
            return move(db, job, branch_field, branch)
    except Exception:  # noqa: BLE001
        logger.exception("job %s: airport of arrival not checked", getattr(job, "reference", ""))
        return [], ""
