"""Fixed value skills (2026-12-13) - "for these jobs, this field is always this value".

The customer sets them in Master Data > Fixed value skills (Tenant Admin, Manager; the SaaS Admin
for every customer and for the whole trade). The model is app/models/fixed_value_skill.py.

Why: a value that is not printed on the documents, or printed wrongly, but is fixed per client /
branch / Shipment Type - the insurance rate (13 Dec 2026: every Nokia job came out 1.125, the
template's fixed value; operators typed 0.03 by hand on 84 jobs and 134 jobs sent to the ERP without
review went out with 1.125).

WHICH SKILL: the live skills whose levels all match the job (empty = any). The most specific wins:
    customer > trade, then client > branch > Shipment Type > import/export
(client + branch beats client only, client only beats branch only, branch beats the whole Shipment
Type). Equal: the latest approved.

WHERE IT GOES
    target "field"  the job's own value (job-level rows of that label): value_source "skill", with
                    the reading it replaced kept in FixedValueSkillUse. apply_to_job runs after
                    extraction (the screen shows it) and again when the ERP Excel is built, when the
                    branch is surely known and a changed value reaches every unsent job.
    target "excel"  an ERP Excel column (apply_to_config, on that one build's copy of the config).
    target "erp"    a field only the ERP screen shows: one the ERP script types from a job field ([[label]] / its
                    field pill) that is not an Excel column. The robot reads the job's own values
                    (jobs.entry_values_and_rows, which applies the skills first), so it is set exactly like a
                    "field" - with a job-level value row made when the job has none. The robot is not changed.
ITEM LINES: a skill on a line field (a column of the invoice's table) sets EVERY line of it; each line's own
reading is kept (FixedValueSkillUse.value_id) and given back on its own.
SUGGESTIONS (suggestions()): a value the checklist comparisons show the team keeps putting in for one client,
offered as a ready-made skill.
A value an operator typed (corrected_value) always wins. A skill that stops, or no longer covers a
job that is not sent yet, gives the job back the value it replaced.

CONDITIONS (28 Dec 2026, optional): [{"field": a job-level label, "contains": "MOOW|BONDED WAREHOUSE"}] -
the skill covers a job only when every one holds: the job's value of that field contains the text (any
case, spacing ignored; "|" = any of these words). With the same levels, the skill with more conditions
wins - so "always KANCHIPURAM 19" + "33 (33) when the Consignee Address says MOOWR" gives the
MOOWR jobs 33 and all the others 19 (Flextronics Chennai, Air Import). A condition on a value Auto ERP
picks (the ERP importer name) holds once Auto ERP has picked it: auto_erp.maybe_auto_submit applies
the skills again right after its picks, and the ERP Excel build applies them anyway.
"""
from __future__ import annotations

import copy
import logging
import re
from datetime import datetime, timezone

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

SOURCE = "skill"                 # JobFieldValue.value_source of a value a fixed value skill set
MODES = ("always", "if_empty")
TARGETS = ("field", "excel", "erp")
VALUE_TARGETS = ("field", "erp")   # both write the job's own value of a label
REFRESH_JOBS = 500               # newest unsent jobs a saved skill is re-applied to
EDITABLE = ("direction", "group_id", "branch", "client", "target", "field", "field_display",
            "excel_sheet", "excel_column", "value", "mode", "conditions", "note")


def _key(v) -> str:
    return " ".join(str(v or "").split()).upper()


def _now():
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------------------- a job's levels

def job_levels(db: Session, job) -> dict:
    """What a skill is matched against: customer, import/export, template, branch, client."""
    from app.core import skill_party
    from app.core.job_owner import job_branch
    from app.core.skill_scope import split_stream
    from app.models.template_group import TemplateGroup

    grp = db.get(TemplateGroup, job.group_id) if job.group_id else None
    stream = (getattr(grp, "mode", None) or "").strip()
    direction, _mode = split_stream(stream)
    try:
        branch = job_branch(db, job)
    except Exception:  # noqa: BLE001
        branch = ""
    try:
        values = skill_party.job_values(db, [job.id], stream).get(job.id, {})
    except Exception:  # noqa: BLE001
        values = {}
    client = skill_party.party_from(values, stream)
    # Every name the job carries for its client - the ERP Party AND what the documents print
    # (23 Dec 2026: "NOKIA CHENNAI" on the documents is NOKIA SOLUTIONS AND NETWORKS INDIA in the
    # ERP). A skill for the printed name keeps covering the job after it has set the Party itself.
    keys = {skill_party.client_key(v) for lbl, v in values.items()
            if (lbl or "").strip().lower() in {x.lower() for x in skill_party.labels_for(stream)} and (v or "").strip()}
    keys.discard("")
    return {"tenant_id": job.tenant_id, "direction": direction, "group_id": job.group_id,
            "branch": branch, "client_key": skill_party.client_key(client) if client else "",
            "client_keys": keys, "values": _job_values(db, job)}


def _job_values(db: Session, job) -> dict:
    """{label: value} of the job's own job-level values - what a skill's conditions read."""
    from app.models.job import JobFieldValue

    return {fv.label_name: fv.value or "" for fv in db.query(JobFieldValue).filter(
        JobFieldValue.job_id == job.id, JobFieldValue.row_index.is_(None)).all()}


def _flat(v) -> str:
    """Letters and digits only, upper case: "Private Bonded Warehouse (MOOW" -> "PRIVATEBONDEDWAREHOUSEMOOW"."""
    return re.sub(r"[^A-Z0-9]+", "", str(v or "").upper())


def conditions_hold(skill, values: dict | None) -> bool:
    """Every condition of the skill holds on these job values (no conditions = holds). "contains":
    the text appears in the value, any case, spaces and punctuation ignored; "A|B" = A or B."""
    for c in (getattr(skill, "conditions", None) or []):
        have = _flat((values or {}).get(c.get("field") or "", ""))
        words = [_flat(w) for w in str(c.get("contains") or "").split("|")]
        if not any(w and w in have for w in words):
            return False
    return True


def matches(skill, lv: dict) -> bool:
    if skill.tenant_id and skill.tenant_id != lv["tenant_id"]:
        return False
    if skill.direction and _key(skill.direction) != _key(lv["direction"]):
        return False
    if skill.group_id and skill.group_id != lv["group_id"]:
        return False
    if skill.branch and _key(skill.branch) != _key(lv["branch"]):
        return False
    if skill.client_key and skill.client_key != lv["client_key"] \
            and skill.client_key not in (lv.get("client_keys") or ()):
        return False
    if getattr(skill, "conditions", None) and not conditions_hold(skill, lv.get("values")):
        return False
    return True


def specificity(skill) -> tuple:
    """Bigger = more specific. The customer's own skill beats a trade one; then client > branch >
    Shipment Type > import/export; with the same levels, the one with MORE conditions wins (it is the
    narrower rule: "33 (33) when the name is X AND the address says MOOWR" beats "KANCHIPURAM 19 when
    the name is X", whichever was approved first); equal -> the latest approved."""
    score = ((32 if skill.tenant_id else 0) + (16 if skill.client_key else 0) + (8 if skill.branch else 0)
             + (4 if skill.group_id else 0) + (2 if skill.direction else 0))
    at = skill.approved_at or skill.created_at
    return score, len(getattr(skill, "conditions", None) or []), at.timestamp() if at else 0


def target_key(skill) -> tuple:
    return ("field", skill.field) if skill.target in VALUE_TARGETS else ("excel", _key(skill.excel_sheet), _key(skill.excel_column))


def winners(db: Session, job, lv: dict | None = None) -> dict:
    """{target key: the skill that applies} for this job - live skills only."""
    from app.models.fixed_value_skill import FixedValueSkill

    lv = lv or job_levels(db, job)
    live = (db.query(FixedValueSkill).filter(FixedValueSkill.status == "live",
                                             (FixedValueSkill.tenant_id == job.tenant_id)
                                             | (FixedValueSkill.tenant_id.is_(None))).all())
    best: dict = {}
    for s in live:
        if not matches(s, lv):
            continue
        k = target_key(s)
        if k not in best or specificity(s) > specificity(best[k]):
            best[k] = s
    return best


# ---------------------------------------------------------------------------- applying

def _sent(job) -> bool:
    return bool(job.erp_submitted_at or job.ai_submitted_at or job.status in ("completed",))


def _template_links(db: Session, group_id: str | None, label: str) -> dict:
    """The custom field / mark a new job-level value row of `label` belongs to (so the screen shows it)."""
    from app.models.custom_field import CustomField
    from app.models.field_mark import FieldMark
    from app.models.template_document import TemplateDocument

    if not group_id:
        return {}
    cf = db.query(CustomField).filter(CustomField.group_id == group_id, CustomField.label_name == label).first()
    if cf is not None:
        return {"custom_field_id": cf.id}
    docs = [d.id for d in db.query(TemplateDocument.id).filter(TemplateDocument.group_id == group_id)]
    m = (db.query(FieldMark).filter(FieldMark.document_id.in_(docs or [""]), FieldMark.label_name == label).first())
    return {"mark_id": m.id, "template_document_id": m.document_id} if m is not None else {}


def apply_to_job(db: Session, job, *, force: bool = False) -> list[str]:
    """Write the winning "field" / "erp" skills into the job's values - job level and every item line of
    a line field. Returns what changed ("Insurance Rate (%): 1.125 -> 0.03"). A value an operator typed is
    never touched. A value a skill set earlier that no skill covers any more is given back. Jobs already
    sent are left alone unless `force` (the ERP Excel being built for them right now)."""
    from app.models.fixed_value_skill import FixedValueSkillUse
    from app.models.job import JobFieldValue

    if _sent(job) and not force:
        return []
    best = {k[1]: s for k, s in winners(db, job).items() if k[0] == "field"}
    rows = db.query(JobFieldValue).filter(JobFieldValue.job_id == job.id).all()
    if not best and not any(fv.value_source == SOURCE for fv in rows):
        return []
    uses = (db.query(FixedValueSkillUse).filter(FixedValueSkillUse.job_id == job.id,
                                                FixedValueSkillUse.target.in_(VALUE_TARGETS)).all())
    by_vid = {u.value_id: u for u in uses if u.value_id}
    legacy = {u.field: u for u in uses if not u.value_id}         # set before item lines were known: job level

    def prior(fv):
        return by_vid.get(fv.id) or (legacy.get(fv.label_name) if fv.row_index is None else None)

    # A job-level field the job has no value for at all (an ERP-screen field the documents never carry).
    present = {fv.label_name for fv in rows}
    job_level: set | None = None
    for label, s in best.items():
        if label in present:
            continue
        if s.target != "erp":
            if job_level is None:
                job_level = {f["field"] for f in template_fields(db, job.group_id) if not f.get("lines")} if job.group_id else set()
            if label not in job_level:
                continue                                    # a line field with no lines: nothing to set
        fv = JobFieldValue(tenant_id=job.tenant_id, job_id=job.id, label_name=label[:100], row_index=None,
                           extracted_value="", **_template_links(db, job.group_id, label))
        db.add(fv)
        db.flush()
        rows.append(fv)

    done: list[str] = []
    for fv in rows:
        s = best.get(fv.label_name)
        mine = fv.value_source == SOURCE
        if s is None and not mine:
            continue
        if fv.corrected_value is not None and (fv.corrected_value or "").strip() != (fv.extracted_value or "").strip():
            continue                                        # the operator decided
        u = prior(fv)
        line = f" (line {fv.row_index + 1})" if fv.row_index is not None else ""
        if s is None:                                       # the skill stopped / no longer covers this job
            fv.extracted_value = u.before_value if u else fv.extracted_value
            fv.value_source, fv.source_note = None, None
            done.append(f"{fv.label_name}{line}: given back {fv.extracted_value or '(empty)'}")
            continue
        current = fv.extracted_value or ""
        if s.mode == "if_empty" and current.strip() and not mine:
            continue                                        # the documents gave a value: kept
        if mine and _key(current) == _key(s.value) and (fv.source_note or "").endswith(s.id[:8]):
            continue                                        # already this skill's value
        if u is None:
            u = FixedValueSkillUse(tenant_id=job.tenant_id, job_id=job.id, skill_id=s.id, target=s.target,
                                   field=fv.label_name, value_id=fv.id, row_index=fv.row_index, before_value=current)
            db.add(u)
            by_vid[fv.id] = u
        else:
            if not mine:
                u.before_value = current                    # given back earlier: this is the reading now
            u.value_id, u.row_index = u.value_id or fv.id, fv.row_index
        u.skill_id, u.target, u.value = s.id, s.target, s.value
        fv.extracted_value = s.value
        if fv.corrected_value is not None:
            fv.corrected_value = None                       # it equalled the old reading - not a choice
        fv.value_source = SOURCE
        fv.source_note = f"Fixed value skill: {describe(s)} · {s.id[:8]}"[:500]
        if _key(current) != _key(s.value):
            done.append(f"{s.field_display or s.field}{line}: {current or '(empty)'} -> {s.value}")
    if done:
        db.flush()
        logger.info("job %s: fixed value skills - %s", getattr(job, "reference", job.id), "; ".join(done[:20]))
    return done


def safe_apply_to_job(db: Session, job, **kw) -> list[str]:
    """apply_to_job that never breaks extraction or the ERP Excel."""
    try:
        with db.begin_nested():
            return apply_to_job(db, job, **kw)
    except Exception:  # noqa: BLE001
        logger.exception("fixed value skills not applied to job %s", getattr(job, "id", "?"))
        return []


def apply_to_values(db: Session, job, values: dict) -> None:
    """The workbook's job-level values follow the job's skill values - after any older default-value
    skill (app/core/skill_apply.py) set them, so a fixed value skill wins."""
    from app.models.job import JobFieldValue

    for fv in db.query(JobFieldValue).filter(JobFieldValue.job_id == job.id, JobFieldValue.row_index.is_(None),
                                             JobFieldValue.value_source == SOURCE).all():
        if fv.label_name in values and fv.corrected_value is None:
            values[fv.label_name] = fv.extracted_value or ""


def apply_to_config(db: Session, job, cfg: dict) -> tuple[dict, list[str]]:
    """A copy of the Excel config with every winning "excel" skill's column set to its value:
    "always" -> the column carries the value only; "if_empty" -> what the column reads first, the
    value only when that is blank."""
    from app.core.excel_entry import sheet_plans

    best = {k: s for k, s in winners(db, job).items() if k[0] == "excel"}
    if not best or not cfg:
        return cfg, []
    out = copy.deepcopy(cfg)
    sheets = out.get("sheets") if isinstance(out.get("sheets"), list) and out.get("sheets") else None
    plans = sheets if sheets is not None else [out]
    names = [p.get("sheet") for p in sheet_plans(cfg)]
    done: list[str] = []
    for plan, name in zip(plans, names):
        for col in plan.get("columns") or []:
            if not isinstance(col, dict):
                continue
            head = col.get("header") or col.get("field") or ""
            s = best.get(("excel", _key(name), _key(head)))
            if s is None:
                continue
            if s.mode == "if_empty" and (col.get("field") or "").strip():
                col.pop("values", None)
                col["value"] = s.value                       # the field first, then this (excel_entry chain)
            else:
                for k in ("field", "values", "fallback_fields", "pick_by", "from_document", "transform", "ai_map",
                          "value_fix", "country_from"):
                    col.pop(k, None)
                col["header"], col["value"] = head, s.value
            done.append(f"{name} / {head}: {s.value}")
    return out, done


def refresh_open_jobs(db: Session, skill) -> int:
    """After a skill is approved, changed or stopped: the jobs it can touch that are not sent yet
    follow it now (the newest REFRESH_JOBS). Returns how many jobs changed."""
    from app.models.job import Job

    if skill.target not in VALUE_TARGETS:
        return 0                                             # Excel columns are set when each workbook is built
    q = db.query(Job).filter(Job.erp_submitted_at.is_(None), Job.ai_submitted_at.is_(None),
                             Job.status.in_(("extracted", "possible_duplicate")))
    if skill.tenant_id:
        q = q.filter(Job.tenant_id == skill.tenant_id)
    if skill.group_id:
        q = q.filter(Job.group_id == skill.group_id)
    n = 0
    for job in q.order_by(Job.created_at.desc()).limit(REFRESH_JOBS).all():
        if safe_apply_to_job(db, job):
            n += 1
    return n


# ---------------------------------------------------------------------------- describing / editing

def describe(s) -> str:
    """'Nokia · Bangalore · 4S - Air Import' - who the skill is for, in words."""
    parts = [s.client or "", s.branch or ""]
    parts += [f"when {c.get('field')} contains {c.get('contains')}" for c in (getattr(s, "conditions", None) or [])]
    return " · ".join(p for p in parts if p) or "everyone in scope"


def snapshot(s) -> dict:
    return {k: getattr(s, k) for k in EDITABLE + ("status", "review")}


def record(db: Session, s, action: str, user, before: dict | None = None, note: str = "") -> None:
    from app.models.fixed_value_skill import FixedValueSkillChange

    db.add(FixedValueSkillChange(skill_id=s.id, tenant_id=s.tenant_id, action=action, before=before,
                                 after=snapshot(s), by_name=_who(user), by_role=getattr(user, "role", "") or "",
                                 note=note[:2000]))


def _who(user) -> str:
    return (getattr(user, "full_name", None) or getattr(user, "email", None) or "")[:255]


def clean(data: dict) -> dict:
    """The editable values, trimmed and checked. Raises ValueError with a plain message."""
    from app.core.skill_party import client_key

    out = {k: data.get(k) for k in EDITABLE if k in data}
    for k, v in list(out.items()):
        if isinstance(v, str):
            out[k] = v.strip()
    if out.get("target", "field") not in TARGETS:
        raise ValueError("Choose where the value goes: a Cargora field, an Excel column or an ERP-screen field.")
    if out.get("mode", "always") not in MODES:
        raise ValueError("Choose how it applies: always, or only when empty.")
    if out.get("direction", "") not in ("", "Import", "Export"):
        raise ValueError("Import / Export must be Import, Export or empty.")
    if (out.get("target") or "field") in VALUE_TARGETS and "field" in out and not out["field"]:
        raise ValueError("Pick the field.")
    if out.get("target") == "excel" and not (out.get("excel_sheet") and out.get("excel_column")):
        raise ValueError("Pick the Excel sheet and column.")
    if "value" in out and out["value"] is None:
        out["value"] = ""
    if "client" in out:
        out["client_key"] = client_key(out["client"]) if out["client"] else ""
    if "group_id" in out:
        out["group_id"] = out["group_id"] or None
    if "conditions" in out:
        conds = []
        for c in out["conditions"] or []:
            field = str((c or {}).get("field") or "").strip()
            contains = str((c or {}).get("contains") or "").strip()
            if not field or not contains:
                raise ValueError("A condition needs a field and the text it must contain.")
            conds.append({"field": field[:150], "contains": contains[:500]})
        out["conditions"] = conds or None
    return out


# ---------------------------------------------------------------------------- what can be picked

_SKIP_KINDS = {"composite"}


def template_fields(db: Session, group_id: str) -> list[dict]:
    """The fields of a template, by the screen tab they are on (document name, or "Additional details"
    for computed fields): [{field, display, tab, lines}]. lines=True: an item-line field (a column of
    the document's table) - a skill on it sets every line."""
    from app.models.custom_field import CustomField
    from app.models.field_mark import FieldMark
    from app.models.template_document import TemplateDocument

    docs = {d.id: d.name for d in db.query(TemplateDocument).filter(TemplateDocument.group_id == group_id).all()}
    found: dict[str, dict] = {}
    for m in (db.query(FieldMark).filter(FieldMark.document_id.in_(docs or {""})).all()):
        lines = bool(getattr(m, "is_multi_value", False))
        old = found.get(m.label_name)
        if old is not None and (old["lines"] or not lines):
            continue                                        # a job-level mark of the label wins
        found[m.label_name] = {"field": m.label_name, "display": (m.display_label or m.label_name).strip(),
                               "tab": docs.get(m.document_id, ""), "lines": lines}
    for cf in db.query(CustomField).filter(CustomField.group_id == group_id).all():
        if cf.kind in _SKIP_KINDS or cf.label_name in found:
            continue
        found[cf.label_name] = {"field": cf.label_name, "display": (cf.display_label or cf.label_name).strip(),
                                "tab": "Additional details",
                                "lines": bool(cf.per_row or getattr(cf, "multi_value_from_document", False))}
    return sorted(found.values(), key=lambda f: (f["tab"], f["lines"], f["display"].lower()))


def erp_fields(db: Session, group_id: str) -> list[dict]:
    """The fields only the ERP screen shows for this template: every job field its ERP script types or
    picks that the ERP Excel does not carry: [{field, display, on_screen, lines, script}]. on_screen = the
    job screen shows it too (a skill on it then works like a "field" skill)."""
    from app.core.erp_rules import effective_config
    from app.core.erp_ui_fields import excel_labels, master_of, script_labels
    from app.models.erp_script import ErpScript
    from app.models.template_group import TemplateGroup

    grp = db.get(TemplateGroup, group_id)
    if grp is None:
        return []
    scripts = [sc for sc in db.query(ErpScript).filter(ErpScript.tenant_id == grp.tenant_id).all()
               if group_id in (sc.template_ids or [])]
    scripts.sort(key=lambda sc: (sc.status != "ready", sc.name or ""))
    try:
        in_excel = excel_labels(effective_config(grp))
    except Exception:  # noqa: BLE001
        in_excel = set()
    screen = {f["field"]: f for f in template_fields(db, group_id)}
    out, seen = [], set()
    for sc in scripts:
        for label in script_labels(sc.steps, sc.branch_field):
            if label in in_excel or label in seen:
                continue
            seen.add(label)
            f, m = screen.get(label), master_of(label)
            out.append({"field": label, "display": (m or {}).get("display") or (f or {}).get("display") or label,
                        "on_screen": f is not None, "lines": bool(f and f.get("lines")), "script": sc.name or ""})
    return out


def excel_columns(db: Session, group_id: str) -> list[dict]:
    """Every column of the template's ERP Excel: [{sheet, column, field, on_screen}] - on_screen False
    = an Excel-only column (a fixed value or nothing from Cargora)."""
    from app.core.erp_rules import effective_config
    from app.core.excel_entry import sheet_plans
    from app.models.template_group import TemplateGroup

    grp = db.get(TemplateGroup, group_id)
    if grp is None:
        return []
    fields = {f["field"] for f in template_fields(db, group_id)}
    out = []
    for plan in sheet_plans(effective_config(grp)):
        for col in plan.get("columns") or []:
            if not isinstance(col, dict):
                continue
            head = (col.get("header") or col.get("field") or "").strip()
            if not head:
                continue
            fld = (col.get("field") or "").strip()
            out.append({"sheet": plan.get("sheet") or "", "column": head, "field": fld,
                        "on_screen": bool(fld and fld in fields), "now": str(col.get("value") or "")})
    return out


def branches(db: Session, tenant_id: str, group_id: str | None) -> list[str]:
    """Branch names seen on this customer's jobs (the ERP script's branch field) - for the picker."""
    from app.core.auto_erp import ready_script
    from app.models.job import Job, JobFieldValue

    q = db.query(Job).filter(Job.tenant_id == tenant_id)
    if group_id:
        q = q.filter(Job.group_id == group_id)
    jobs = q.order_by(Job.created_at.desc()).limit(300).all()
    fields: set[str] = set()
    for g in {j.group_id for j in jobs}:
        j = next(x for x in jobs if x.group_id == g)
        try:
            sc = ready_script(db, j)
        except Exception:  # noqa: BLE001
            sc = None
        if sc is not None and (sc.branch_field or "").strip():
            fields.add(sc.branch_field.strip())
    if not fields:
        return []
    vals = (db.query(JobFieldValue.extracted_value, JobFieldValue.corrected_value)
            .filter(JobFieldValue.job_id.in_([j.id for j in jobs]), JobFieldValue.label_name.in_(fields),
                    JobFieldValue.row_index.is_(None)).all())
    seen: dict[str, str] = {}
    for e, c in vals:
        v = (c if c is not None else e or "").strip()
        if v and not re.fullmatch(r"(?i)n/?a|-+", v):
            seen.setdefault(_key(v), v)
    return sorted(seen.values())


# ---------------------------------------------------------------------------- suggestions (learning)

SUGGEST_MIN_JOBS = 2            # the checklist comparison's own minimum (checklist_suggest.MIN_JOBS)
SUGGEST_SHARE = 0.8             # ... and on at least this share of that client's jobs where it was put in
SUGGEST_BATCHES = 10            # newest checklist comparisons read
EXAMPLES = 5


def suggestion_key(group_id, client_key_: str, target: str, where: str, value: str) -> str:
    return "|".join([group_id or "", client_key_ or "", target, _key(where), _key(value)])[:600]


def suggestions(db: Session, tenant_id: str) -> list[dict]:
    """Values the team keeps putting in for one client, learnt from the checklist comparisons (the only
    learning source since 13 Dec 2026 - Learn from ERP is gone): the one-value suggestions of the newest
    SUGGEST_BATCHES comparisons. One suggestion per template + client + field: the value at least
    SUGGEST_MIN_JOBS jobs agree on, and at least SUGGEST_SHARE of them. Values a live or draft skill already
    sets, and suggestions the customer hid ("Not a skill"), are left out."""
    from collections import Counter, defaultdict

    from app.core import skill_party
    from app.models.fixed_value_skill import FixedValueSkill, FixedValueSkillHide
    from app.models.job import Job
    from app.models.template_group import TemplateGroup

    groups = {g.id: g for g in db.query(TemplateGroup).filter(TemplateGroup.tenant_id == tenant_id).all()}
    # (group, client key, target, field or "sheet / column") -> evidence
    pool: dict[tuple, dict] = {}

    def add(gid, client, target, where, value, job_ref, source, display="", sheet="", column=""):
        value = (value or "").strip()
        if not gid or not value or len(value) > 200:
            return
        ck = skill_party.client_key(client) if client else ""
        k = (gid, ck, target, _key(where))
        p = pool.setdefault(k, {"group_id": gid, "client": client or "", "client_key": ck, "target": target,
                                "field": where if target != "excel" else "", "field_display": display,
                                "excel_sheet": sheet, "excel_column": column, "values": Counter(),
                                "shown": {}, "jobs": defaultdict(set), "sources": Counter()})
        p["values"][_key(value)] += 1
        p["shown"].setdefault(_key(value), value)
        p["jobs"][_key(value)].add(job_ref)
        p["sources"][source] += 1

    # checklist comparisons (Skills portal > Skills from Checklists): their own one-value suggestions
    try:
        from app.core import checklist_suggest
        from app.models.checklist_compare import ChecklistBatch

        for b in (db.query(ChecklistBatch).filter(ChecklistBatch.tenant_id == tenant_id, ChecklistBatch.status == "compared")
                  .order_by(ChecklistBatch.created_at.desc()).limit(SUGGEST_BATCHES).all()):
            for it in checklist_suggest.suggestions(db, b).get("suggested") or []:
                refs = {j.id: (j.reference or j.id) for j in db.query(Job.id, Job.reference)
                        .filter(Job.id.in_(it.get("job_ids") or [""]))}
                for jid in it.get("job_ids") or []:
                    add(it["template_id"], it.get("party") or "", "field", it["field"], it["value"],
                        refs.get(jid, jid), "checklist", display=it.get("label") or "")
    except Exception:  # noqa: BLE001
        logger.exception("fixed value suggestions: checklist comparisons not read")

    skills = (db.query(FixedValueSkill).filter(FixedValueSkill.status != "stopped",
                                               (FixedValueSkill.tenant_id == tenant_id)
                                               | (FixedValueSkill.tenant_id.is_(None))).all())
    hidden = {h.key for h in db.query(FixedValueSkillHide).filter(FixedValueSkillHide.tenant_id == tenant_id)}
    shown_fields: dict[str, dict] = {}
    out: list[dict] = []
    for (gid, ck, target, where), p in pool.items():
        top, n = p["values"].most_common(1)[0]
        total = sum(p["values"].values())
        agree_jobs = p["jobs"][top]
        if len(agree_jobs) < SUGGEST_MIN_JOBS or n / total < SUGGEST_SHARE:
            continue
        value = p["shown"][top]
        place = p["field"] if target != "excel" else f"{p['excel_sheet']} / {p['excel_column']}"
        key = suggestion_key(gid, ck, target, place, value)
        if key in hidden:
            continue
        covered = any(
            (s.group_id in (gid, None)) and (s.client_key in (ck, "")) and
            (((s.target in VALUE_TARGETS) and target != "excel" and _key(s.field) == _key(p["field"])) or
             (s.target == "excel" and target == "excel" and (_key(s.excel_sheet), _key(s.excel_column))
              == (_key(p["excel_sheet"]), _key(p["excel_column"])))) and
            (s.client_key == ck or _key(s.value) == top)
            for s in skills)
        if covered:
            continue
        g = groups.get(gid)
        display = p["field_display"]
        if target != "excel" and not display:
            if gid not in shown_fields:
                shown_fields[gid] = {f["field"]: f for f in template_fields(db, gid)}
            f = shown_fields[gid].get(p["field"])
            display = f["display"] if f else p["field"]
        others = [(p["shown"][v], c) for v, c in p["values"].most_common(4) if v != top]
        out.append({
            "key": key, "group_id": gid, "template": g.name if g else "", "shipment_type": (g.mode or "") if g else "",
            "client": p["client"], "target": target, "field": p["field"], "field_display": display,
            "excel_sheet": p["excel_sheet"], "excel_column": p["excel_column"], "value": value,
            "jobs": len(agree_jobs), "share": round(n / total, 2), "sources": dict(p["sources"]),
            "examples": sorted(agree_jobs)[:EXAMPLES], "other_values": [{"value": v, "times": c} for v, c in others],
        })
    out.sort(key=lambda x: (-x["jobs"], x["client"], x["field_display"] or x["excel_column"]))
    return out


# ---------------------------------------------------------------------------- from the checklist comparisons
# Skills portal > Skills from Checklists: "Make draft skill" on a one-value suggestion makes a fixed value skill
# draft (since 13 Dec 2026 - before, a Skills draft). A Manager or Tenant Admin approves it: live at once.

STAGE = {"draft": "draft", "live": "approved", "stopped": "stopped"}     # the checklist card's status words


def checklist_skill(db: Session, tenant_id: str, group_id: str | None, field: str, client: str, value: str):
    """The fixed value skill already on this field / client with this value (newest first), if any."""
    from app.core.skill_party import client_key
    from app.models.fixed_value_skill import FixedValueSkill

    ck = client_key(client) if client else ""
    want = _key(value)
    for s in (db.query(FixedValueSkill).filter(FixedValueSkill.tenant_id == tenant_id, FixedValueSkill.group_id == group_id,
                                               FixedValueSkill.target.in_(VALUE_TARGETS), FixedValueSkill.field == field,
                                               FixedValueSkill.client_key == ck)
              .order_by(FixedValueSkill.created_at.desc()).all()):
        if _key(s.value) == want:
            return s
    return None


def checklist_status(s) -> dict:
    """How a checklist suggestion's skill stands, for its card."""
    return {"id": s.id, "kind": "fixed", "status": s.status, "stage": STAGE.get(s.status, s.status),
            "title": f"{s.field_display or s.field}: {s.value}"}


def draft_from_checklist(db: Session, user, *, tenant_id: str, group_id: str | None, field: str, field_display: str,
                         client: str, value: str, note: str):
    """A fixed value skill DRAFT for one field / client / value, with the checklist evidence as its note.
    An existing skill with the same field / client / value is returned instead."""
    from app.models.fixed_value_skill import FixedValueSkill

    have = checklist_skill(db, tenant_id, group_id, field, client, value)
    if have is not None:
        return have, True
    data = clean({"group_id": group_id, "client": client, "target": "field", "field": field,
                  "field_display": field_display, "value": value, "mode": "always", "note": note[:4000]})
    s = FixedValueSkill(tenant_id=tenant_id, created_by_name=_who(user), status="draft", **data)
    db.add(s)
    db.flush()
    record(db, s, "created", user, note="From a checklist comparison")
    return s, False


def skills_to_move(db: Session, tenant_id: str) -> list:
    """The customer's "field = value" skills still in Skills (taught in Teach Cargora, made from a checklist before
    13 Dec 2026, or learnt from the ERP before that): draft, paused or approved, one job field, applied in Cargora.
    Each is moved to Fixed value skills - or set aside - by a person, one at a time, so one kind of skill lives in
    one place (13 Dec 2026)."""
    from app.models.skill import SkillRule

    return (db.query(SkillRule)
            .filter(SkillRule.tenant_id == tenant_id, SkillRule.rule_type == "default_value", SkillRule.job_field != "",
                    SkillRule.applies_in == "cargora", SkillRule.status.in_(("draft", "paused", "approved")))
            .order_by(SkillRule.status.desc(), SkillRule.created_at.desc()).all())


def _template_of(db: Session, rule) -> str | None:
    """The rule's template, else the customer's one template of its Shipment Type (stream)."""
    from app.models.template_group import TemplateGroup

    if rule.template_id:
        return rule.template_id
    if rule.stream:
        ids = [g.id for g in db.query(TemplateGroup).filter(TemplateGroup.tenant_id == rule.tenant_id,
                                                            TemplateGroup.mode == rule.stream).all()]
        if len(ids) == 1:
            return ids[0]
    return None


def move_skill(db: Session, rule, user):
    """Move one Skills "field = value" skill to Fixed value skills, same field / client / value and evidence. A live
    one stays live (and open unsent jobs follow it), a stopped one comes over stopped, a draft comes over as a draft.
    The old one is set aside. Returns (skill, already_there)."""
    from app.models.skill import SkillNote, SkillRequest

    then = rule.then or {}
    field = rule.job_field or str(then.get("field") or "")
    value = str(then.get("value") or "")
    if not field:
        raise ValueError("This skill has no field - it cannot be a fixed value skill.")
    gid = _template_of(db, rule)
    if gid is None and rule.stream:
        raise ValueError("This skill's Shipment Type has more than one template - add it in Fixed value skills by hand.")
    n = db.get(SkillNote, rule.note_id) if rule.note_id else None
    note = "\n".join(x for x in [rule.plain or "", (n.transcript if n else "") or ""] if x)
    s, had = draft_from_checklist(db, user, tenant_id=rule.tenant_id, group_id=gid, field=field,
                                  field_display=rule.job_field_display or field, client=rule.party_name or "",
                                  value=value, note=note)
    if not had and rule.status == "approved":
        before = snapshot(s)
        s.status = "live" if rule.active else "stopped"
        s.approved_by_name = (rule.approved_by_name or _who(user))[:255]
        s.approved_at = datetime.now(timezone.utc)
        record(db, s, "approved" if rule.active else "stopped", user, before, "Moved from Skills - it was approved there")
    for q in db.query(SkillRequest).filter(SkillRequest.rule_id == rule.id, SkillRequest.status == "pending").all():
        q.status, q.answer = "withdrawn", "Moved to Fixed value skills."
    rule.status, rule.active = "retired", False
    db.flush()
    if s.status == "live":
        refresh_open_jobs(db, s)
    return s, had


def set_aside(db: Session, rule) -> None:
    """Not worth moving: the old Skills skill is set aside. A live one is moved, not set aside."""
    from app.models.skill import SkillRequest

    if rule.status == "approved" and rule.active:
        raise ValueError("This skill is live - move it, or stop it first.")
    for q in db.query(SkillRequest).filter(SkillRequest.rule_id == rule.id, SkillRequest.status == "pending").all():
        q.status, q.answer = "withdrawn", "Set aside."
    rule.status, rule.active = "retired", False
