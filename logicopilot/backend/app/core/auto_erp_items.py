"""The Auto ERP submission checklist: one item per value Auto ERP Submission filled in.

Auto ERP sends a job to the ERP with no review, filling every empty choice the way an operator
would (app/core/auto_erp.py, app/core/auto_erp_complete.py). It used to say so in one long
sentence (job.auto_erp_note) the operator had to read to find what needed checking. The same
facts are now also kept as items (job.auto_erp_items) so the job screen shows a checklist:

    matched     the documents named it exactly ("exact match", "names the job branch")
    suggested   worked out - the AI, the closest choice, the other lines ("AI match", ...)
    default     no evidence, a rule picked it ("first choice", "most used on this template's jobs")
    confirm     a person should look ("no match on the documents ...", a document not received)

The status is read off the reason Auto ERP already writes - the same words, sorted - so no
second opinion (and no AI call) is involved. Each item points at the job's own field values
(`fv_ids`), so the screen corrects them through the ordinary correction endpoint.
"""
from __future__ import annotations

import hashlib
import re
from collections import OrderedDict
from datetime import datetime, timezone

from sqlalchemy.orm import Session

STATUSES = ("confirm", "default", "suggested", "matched")

_CONFIRM = ("no match on the documents", "check it in the erp", "not received")
_MATCHED = ("exact match", "only branch", "names the job branch")
_SUGGESTED = ("ai ", "ai match", "close match", "nearest choice", "same as the other lines",
              "the job's quantity unit", "the product lines' unit", "shipper's country")


def classify(how: str) -> str:
    h = f" {(how or '').lower()} "
    if any(w in h for w in _CONFIRM):
        return "confirm"
    if any(w in h for w in _MATCHED):
        return "matched"
    if " ai " in h or "(ai" in h or any(w in h for w in _SUGGESTED[1:]):
        return "suggested"
    return "default"


def _key(label: str, value: str, how: str, where: str) -> str:
    return hashlib.sha1(f"{label}|{value}|{how}|{where}".encode()).hexdigest()[:12]


def field_item(label: str, value: str, how: str, fvs: list, where: str = "") -> dict:
    """One checklist row for a value written into one or more of the job's field values."""
    return {
        "key": _key(label, value, how, where), "kind": "field", "label": label, "value": value,
        "how": how or "", "where": where, "status": classify(how),
        "fv_ids": [fv.id for fv in fvs if getattr(fv, "id", None)],
    }


def grouped_items(touched: list) -> list[dict]:
    """`touched` = (fv, value, how, where) per field value written. Lines that took the same
    value for the same reason become one row ("3 lines"), so 40 product lines are one row."""
    groups: "OrderedDict[tuple, list]" = OrderedDict()
    for fv, value, how, where in touched:
        is_line = (where or "").startswith("line")
        groups.setdefault((fv.label_name, value, how, "lines" if is_line else where), []).append(fv)
    out = []
    for (label, value, how, where), fvs in groups.items():
        if where == "lines":
            where = f"line {fvs[0].row_index}" if len(fvs) == 1 else f"{len(fvs)} lines"
        out.append(field_item(label, value, how, fvs, where))
    return out


def document_item(name: str) -> dict:
    return {"key": _key("doc", name, "", ""), "kind": "document", "label": name, "value": "",
            "how": "not received - sent without it", "where": "", "status": "confirm", "fv_ids": []}


def note_item(text: str, label: str = "Customs tariff") -> dict:
    return {"key": _key("note", text, "", ""), "kind": "note", "label": label, "value": "",
            "how": text, "where": "", "status": "suggested", "fv_ids": []}


def current_items(db: Session, job) -> list[dict]:
    """The stored items with what each field holds NOW: a value a person corrected since is
    shown as theirs (`changed`), and counts as checked."""
    from app.models.job import JobFieldValue

    items = list(((job.auto_erp_items or {}).get("items")) or [])
    ids = [i for it in items for i in (it.get("fv_ids") or [])]
    fvs = {fv.id: fv for fv in db.query(JobFieldValue).filter(JobFieldValue.id.in_(ids)).all()} if ids else {}
    out = []
    for it in items:
        row = dict(it)
        mine = [fvs[i] for i in (it.get("fv_ids") or []) if i in fvs]
        if mine:
            now = sorted({(fv.value or "").strip() for fv in mine})
            row["current"] = now[0] if len(now) == 1 else ", ".join(now)
            row["changed"] = any(fv.corrected_value is not None for fv in mine)
            row["custom_field_id"] = next((fv.custom_field_id for fv in mine if fv.custom_field_id), None)
        else:
            row["current"] = it.get("value") or ""
            row["changed"] = False
        row["checked"] = bool(row.get("confirmed_at") or row["changed"])
        out.append(row)
    order = {s: i for i, s in enumerate(STATUSES)}
    out.sort(key=lambda r: (r["checked"], order.get(r["status"], 9)))
    return out


def mark_confirmed(job, key: str, who: str) -> dict | None:
    data = dict(job.auto_erp_items or {})
    items = [dict(it) for it in (data.get("items") or [])]
    hit = None
    for it in items:
        if it.get("key") == key:
            it["confirmed_by"] = who
            it["confirmed_at"] = datetime.now(timezone.utc).isoformat()
            hit = it
    if hit is None:
        return None
    data["items"] = items
    job.auto_erp_items = data          # a new dict, so the JSON column is seen as changed
    return hit


def options_for(db: Session, job, label: str) -> list[str]:
    """The choices for one field on this job, found the way Auto ERP found them: a master's
    branch among the picked name's own branches, a reference list (country / GSTIN aware),
    else the field's fixed choices."""
    from app.api.v1.jobs import _reference_options_payload
    from app.core.auto_erp_complete import _Fields
    from app.core.erp_ui_fields import master_of
    from app.core.importer_gstin import gstin_rule
    from app.models.custom_field import CustomField
    from app.models.job import JobFieldValue
    from app.models.template_group import TemplateGroup

    cf = db.query(CustomField).filter(CustomField.group_id == job.group_id,
                                      CustomField.label_name == label).first()
    if cf is not None:
        header = {fv.label_name: fv for fv in db.query(JobFieldValue).filter(
            JobFieldValue.job_id == job.id, JobFieldValue.row_index.is_(None)).all()}
        cfv = header.get("ERP Consignee Country")
        country = (cfv.value or "").strip() if cfv is not None and cfv.value else ""
        grp = db.get(TemplateGroup, job.group_id)
        gst = gstin_rule(db, grp, cf) if grp is not None else None
        parent = (master_of(label) or {}).get("depends_on")
        try:
            if parent:
                pfv = header.get(parent)
                key = (pfv.value or "").strip() if pfv is not None and pfv.value else ""
                opts = _reference_options_payload(db, cf.id, key=key, country=country, gstin=gst)["options"] if key else []
            else:
                opts = _reference_options_payload(db, cf.id, country=country, gstin=gst)["options"]
        except Exception:  # noqa: BLE001 - fall back to the fixed choices below
            opts = []
        values = [str(o.get("value")).strip() for o in opts if str(o.get("value") or "").strip()]
        if values:
            return list(dict.fromkeys(values))
    return list(dict.fromkeys(_Fields(db, job).options.get(label) or []))


# ------------------------------------------------------------------ jobs sent before the checklist

_LINE = re.compile(r"^(.*) \((\d+) lines?\), (.+)$")
_PAREN = re.compile(r"^(.+) \((.+)\)$")
_COMMA = re.compile(r"^(.+?), (.+)$")
_LABELED = re.compile(r"^([^=;]{1,120}?) = (.*)$")


def items_from_note(db: Session, job) -> list[dict]:
    """The checklist rebuilt from an older job's one-line note (auto_erp.maybe_auto_submit wrote
    "Sent without: ... (not received). Picked automatically: Label = value (how); ..."), linked
    to the job's field values by label - so a job sent before 30 Nov 2026 gets the same
    checklist. Best effort: a part it cannot read is left out, never guessed."""
    from app.models.job import JobFieldValue

    note = job.auto_erp_note or ""
    out: list[dict] = []
    m = re.search(r"Sent without: (.+?) \(not received\)\.", note)
    if m:
        out += [document_item(n.strip()) for n in m.group(1).split(",") if n.strip()]
    if "Picked automatically: " not in note:
        return out
    picked = note.split("Picked automatically: ", 1)[1].strip()
    if picked.endswith("."):
        picked = picked[:-1]
    fvs = db.query(JobFieldValue).filter(JobFieldValue.job_id == job.id).all()

    entries: list[tuple[str, str]] = []
    for seg in picked.split("; "):
        lm = _LABELED.match(seg)
        if lm:
            entries.append((lm.group(1).strip(), lm.group(2).strip()))
        elif entries:
            entries.append((entries[-1][0], seg.strip()))
    for label, rest in entries:
        lm = _LINE.match(rest)
        if lm:
            value, how = lm.group(1).strip(), lm.group(3).strip()
            mine = [fv for fv in fvs if fv.label_name == label and fv.row_index is not None
                    and (fv.extracted_value or "").strip() == value]
            where = f"line {mine[0].row_index}" if len(mine) == 1 else f"{int(lm.group(2))} lines"
            out.append(field_item(label, value, how, mine, where))
            continue
        pm, cm = _PAREN.match(rest), _COMMA.match(rest)
        value, how = (pm.group(1), pm.group(2)) if pm else (cm.group(1), cm.group(2)) if cm else (rest, "")
        mine = [fv for fv in fvs if fv.label_name == label and fv.row_index is None]
        out.append(field_item(label, value.strip(), how.strip(), mine[:1]))
    return out
