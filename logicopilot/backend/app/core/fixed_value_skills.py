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
A value an operator typed (corrected_value) always wins. A skill that stops, or no longer covers a
job that is not sent yet, gives the job back the value it replaced.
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
TARGETS = ("field", "excel")
REFRESH_JOBS = 500               # newest unsent jobs a saved skill is re-applied to
EDITABLE = ("direction", "group_id", "branch", "client", "target", "field", "field_display",
            "excel_sheet", "excel_column", "value", "mode", "note")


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
        client = skill_party.job_party(db, job, stream)
    except Exception:  # noqa: BLE001
        client = ""
    return {"tenant_id": job.tenant_id, "direction": direction, "group_id": job.group_id,
            "branch": branch, "client_key": skill_party.client_key(client) if client else ""}


def matches(skill, lv: dict) -> bool:
    if skill.tenant_id and skill.tenant_id != lv["tenant_id"]:
        return False
    if skill.direction and _key(skill.direction) != _key(lv["direction"]):
        return False
    if skill.group_id and skill.group_id != lv["group_id"]:
        return False
    if skill.branch and _key(skill.branch) != _key(lv["branch"]):
        return False
    if skill.client_key and skill.client_key != lv["client_key"]:
        return False
    return True


def specificity(skill) -> tuple:
    """Bigger = more specific. The customer's own skill beats a trade one; then client > branch >
    Shipment Type > import/export; equal -> the latest approved."""
    score = ((32 if skill.tenant_id else 0) + (16 if skill.client_key else 0) + (8 if skill.branch else 0)
             + (4 if skill.group_id else 0) + (2 if skill.direction else 0))
    at = skill.approved_at or skill.created_at
    return score, at.timestamp() if at else 0


def target_key(skill) -> tuple:
    return ("field", skill.field) if skill.target == "field" else ("excel", _key(skill.excel_sheet), _key(skill.excel_column))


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


def apply_to_job(db: Session, job, *, force: bool = False) -> list[str]:
    """Write the winning "field" skills into the job's job-level values. Returns what changed
    ("Insurance Rate (%): 1.125 -> 0.03"). A value an operator typed is never touched. A value a
    skill set earlier that no skill covers any more is given back. Jobs already sent are left alone
    unless `force` (the ERP Excel being built for them right now)."""
    from app.models.fixed_value_skill import FixedValueSkillUse
    from app.models.job import JobFieldValue

    if _sent(job) and not force:
        return []
    best = {k[1]: s for k, s in winners(db, job).items() if k[0] == "field"}
    rows = (db.query(JobFieldValue).filter(JobFieldValue.job_id == job.id, JobFieldValue.row_index.is_(None)).all())
    uses = {(u.field, u.skill_id): u for u in db.query(FixedValueSkillUse).filter(FixedValueSkillUse.job_id == job.id,
                                                                                  FixedValueSkillUse.target == "field")}
    done: list[str] = []
    for fv in rows:
        if fv.corrected_value is not None and (fv.corrected_value or "").strip() != (fv.extracted_value or "").strip():
            continue                                        # the operator decided
        s = best.get(fv.label_name)
        mine = fv.value_source == SOURCE
        if s is None:
            if mine:                                        # the skill stopped / no longer covers this job
                prior = next((u for (f, _sid), u in uses.items() if f == fv.label_name), None)
                fv.extracted_value = prior.before_value if prior else fv.extracted_value
                fv.value_source, fv.source_note = None, None
                done.append(f"{fv.label_name}: given back {fv.extracted_value or '(empty)'}")
            continue
        current = fv.extracted_value or ""
        if s.mode == "if_empty" and current.strip() and not mine:
            continue                                        # the documents gave a value: kept
        if mine and _key(current) == _key(s.value) and (fv.source_note or "").endswith(s.id[:8]):
            continue                                        # already this skill's value
        before = current
        if mine:                                            # another / changed skill: keep the ORIGINAL reading
            prior = next((u for (f, _sid), u in uses.items() if f == fv.label_name), None)
            before = prior.before_value if prior else current
        u = uses.get((fv.label_name, s.id))
        if u is None:
            u = FixedValueSkillUse(tenant_id=job.tenant_id, job_id=job.id, skill_id=s.id, target="field",
                                   field=fv.label_name, before_value=before)
            db.add(u)
            uses[(fv.label_name, s.id)] = u
        u.value = s.value
        fv.extracted_value = s.value
        if fv.corrected_value is not None:
            fv.corrected_value = None                       # it equalled the old reading - not a choice
        fv.value_source = SOURCE
        fv.source_note = f"Fixed value skill: {describe(s)} · {s.id[:8]}"[:500]
        if _key(current) != _key(s.value):
            done.append(f"{s.field_display or s.field}: {current or '(empty)'} -> {s.value}")
    if done:
        db.flush()
        logger.info("job %s: fixed value skills - %s", getattr(job, "reference", job.id), "; ".join(done))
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

    if skill.target != "field":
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
        raise ValueError("Choose where the value goes: a Cargora field or an Excel column.")
    if out.get("mode", "always") not in MODES:
        raise ValueError("Choose how it applies: always, or only when empty.")
    if out.get("direction", "") not in ("", "Import", "Export"):
        raise ValueError("Import / Export must be Import, Export or empty.")
    if (out.get("target") or "field") == "field" and "field" in out and not out["field"]:
        raise ValueError("Pick the field.")
    if out.get("target") == "excel" and not (out.get("excel_sheet") and out.get("excel_column")):
        raise ValueError("Pick the Excel sheet and column.")
    if "value" in out and out["value"] is None:
        out["value"] = ""
    if "client" in out:
        out["client_key"] = client_key(out["client"]) if out["client"] else ""
    if "group_id" in out:
        out["group_id"] = out["group_id"] or None
    return out


# ---------------------------------------------------------------------------- what can be picked

_SKIP_KINDS = {"composite"}


def template_fields(db: Session, group_id: str) -> list[dict]:
    """The job-level fields of a template, grouped by the screen tab they are on (document name, or
    "Additional details" for computed fields): [{field, display, tab}]. Line-item fields are not
    offered (a later step)."""
    from app.models.custom_field import CustomField
    from app.models.field_mark import FieldMark
    from app.models.template_document import TemplateDocument

    docs = {d.id: d.name for d in db.query(TemplateDocument).filter(TemplateDocument.group_id == group_id).all()}
    out, seen = [], set()
    for m in (db.query(FieldMark).filter(FieldMark.document_id.in_(docs or {""})).all()):
        if getattr(m, "is_multi_value", False) or m.label_name in seen:
            continue
        seen.add(m.label_name)
        out.append({"field": m.label_name, "display": (m.display_label or m.label_name).strip(), "tab": docs.get(m.document_id, "")})
    for cf in db.query(CustomField).filter(CustomField.group_id == group_id).all():
        if cf.per_row or getattr(cf, "multi_value_from_document", False) or cf.kind in _SKIP_KINDS or cf.label_name in seen:
            continue
        seen.add(cf.label_name)
        out.append({"field": cf.label_name, "display": (cf.display_label or cf.label_name).strip(), "tab": "Additional details"})
    out.sort(key=lambda f: (f["tab"], f["display"].lower()))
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
