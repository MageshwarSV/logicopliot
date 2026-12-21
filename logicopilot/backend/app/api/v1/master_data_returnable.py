"""Master Data - Returnable Packaging: what a customer's crate lines should say.

Tenant Admin -> Administration -> Master Data -> Returnable Packaging. An invoice's
"DETAILS OF RETURNABLE PACKAGING" table prints a material number, a container marking, a count
and a price; what the crate is CALLED, its unit of measure and its country of origin are not on
the page at all, and for a given customer they are the same on every shipment. This screen is
where those answers live, per template, as a list of "this field gets this value" rules.

A value may quote the line's own other fields by label in braces, which is how a description
carries that line's material and container code - for example:

    DURABLE CONTAINERS- FOR RE- EXPORT PLASTIC CRATES
    MATERIAL #{item_material_code}/CNTR#{Customer Part code}

Applied by app/core/returnable_defaults.py once extraction has read the rows, and only into a
field the invoice itself left empty, so a printed value is never overwritten.
"""
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core import returnable_defaults as rd
from app.core.deps import get_db, require_role
from app.models.field_mark import FieldMark
from app.models.job import Job, JobFieldValue
from app.models.returnable_default import ReturnableRowDefault
from app.models.template_document import TemplateDocument
from app.models.template_group import TemplateGroup
from app.models.user import TENANT_ADMIN, User

router = APIRouter(prefix="/master-data/returnable", tags=["master data"])

MAX_RULES = 40


class RuleIn(BaseModel):
    #: Whose crate lines this is for. "" = every customer of the template.
    consignee_key: str = Field(default="", max_length=255)
    #: WHICH SITE of that customer ("ORAGADAM" is Allison's Chennai plant). "" = every branch.
    branch_key: str = Field(default="", max_length=255)
    #: A rule that fills nothing: this customer at this branch declares NO returnable
    #: packaging, and the crate lines are removed from the job. label_name is then ignored.
    skip_rows: bool = False
    label_name: str = Field(default="", max_length=100)
    value_pattern: str = Field(default="", max_length=2000)
    is_active: bool = True
    always_apply: bool = False


class RulesIn(BaseModel):
    rules: list[RuleIn] = Field(default_factory=list)


class PreviewIn(BaseModel):
    rules: list[RuleIn] = Field(default_factory=list)
    row: dict[str, str] = Field(default_factory=dict)
    #: Which customer's job to preview - the rules are chosen the same way a job chooses them.
    consignee_key: str = Field(default="", max_length=255)


def _group(db: Session, user: User, group_id: str) -> TemplateGroup:
    group = db.get(TemplateGroup, group_id)
    if group is None or group.tenant_id != user.tenant_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Template not found")
    return group


def _row_fields(db: Session, group_id: str) -> list[dict]:
    """The template's own per-row fields - the only ones a crate line has to fill."""
    rows = (
        db.query(FieldMark.label_name, FieldMark.display_label, TemplateDocument.name)
        .join(TemplateDocument, TemplateDocument.id == FieldMark.document_id)
        .filter(TemplateDocument.group_id == group_id, FieldMark.is_multi_value.is_(True))
        .all()
    )
    seen: dict[str, dict] = {}
    for label, display, doc in rows:
        field = seen.setdefault(label, {"label_name": label,
                                        "display_label": display or label,
                                        "documents": []})
        if doc not in field["documents"]:
            field["documents"].append(doc)
    return sorted(seen.values(), key=lambda f: f["display_label"].lower())


def _all_rules(db: Session, group_id: str) -> list[ReturnableRowDefault]:
    """Every rule of the template, switched on or off - the screen edits both."""
    return (db.query(ReturnableRowDefault)
            .filter(ReturnableRowDefault.group_id == group_id)
            .order_by(ReturnableRowDefault.consignee_key,
                      ReturnableRowDefault.label_name).all())


def _consignee_groups(db: Session, group_id: str,
                      rules: list[ReturnableRowDefault]) -> list[dict]:
    """One entry per CUSTOMER this template's own jobs have carried - not one per spelling.

    The names come from the jobs, deliberately, and not from the ERP consignee dump: that dump
    is the ERP's whole party list (25,141 names on production, 22 of them Allison entities in
    India, the US, Japan, Shanghai and elsewhere), nearly all of which are the shipper side and
    will never be a consignee here. The customers that have actually shipped are the useful
    list.

    One real company arrives under several spellings - "ALLISON TRANSMISSION INDIA PVT LTD" and
    "ALLISON TRANSMISSION INDIA PVT. LTD" on the same job, Flextronics in four forms - so the
    spellings are folded with the SAME key the engine matches on. The screen then shows the
    company once, and its rule count is the count that will really apply, however the next job
    happens to spell it.
    """
    rows = (db.query(func.coalesce(func.nullif(JobFieldValue.corrected_value, ""),
                                   JobFieldValue.extracted_value))
            .join(Job, Job.id == JobFieldValue.job_id)
            .filter(Job.group_id == group_id,
                    JobFieldValue.row_index.is_(None),
                    JobFieldValue.label_name.in_(rd._CONSIGNEE_LABELS))
            .distinct().all())
    by_key: dict[str, list[str]] = {}
    for name in sorted({(r[0] or "").strip() for r in rows if (r[0] or "").strip()}):
        by_key.setdefault(rd.consignee_match_key(name), []).append(name)

    # A rule may name a spelling no job has carried - it was typed, or that job has aged out.
    # Keep it listed, or the rule would be impossible to see or edit on the screen.
    for rule in rules:
        who = (rule.consignee_key or "").strip()
        if who and who not in by_key.setdefault(rd.consignee_match_key(who), []):
            by_key[rd.consignee_match_key(who)].append(who)

    out = []
    for key, spellings in by_key.items():
        # Show the spelling the rules are already stored under, so editing them keeps working;
        # otherwise the first, so the choice is stable from one visit to the next.
        stored = next((r.consignee_key for r in rules
                       if rd.consignee_match_key(r.consignee_key) == key), None)
        name = stored or sorted(spellings)[0]
        out.append({
            "name": name,
            "also": sorted(s for s in spellings if s != name),
            "rules": sum(1 for r in rules if rd.consignee_match_key(r.consignee_key) == key),
        })
    return sorted(out, key=lambda c: c["name"].lower())



def _as_json(rule: ReturnableRowDefault) -> dict:
    return {"consignee_key": rule.consignee_key, "branch_key": rule.branch_key,
            "skip_rows": rule.skip_rows, "label_name": rule.label_name,
            "value_pattern": rule.value_pattern, "is_active": rule.is_active,
            "always_apply": rule.always_apply}


@router.get("")
def list_templates(db: Session = Depends(get_db),
                   user: User = Depends(require_role(TENANT_ADMIN))) -> dict:
    """Every template of the tenant, with how many crate rules it has."""
    groups = (db.query(TemplateGroup)
              .filter(TemplateGroup.tenant_id == user.tenant_id)
              .order_by(TemplateGroup.name).all())
    counts: dict[str, int] = {}
    for rule in (db.query(ReturnableRowDefault)
                 .filter(ReturnableRowDefault.tenant_id == user.tenant_id).all()):
        counts[rule.group_id] = counts.get(rule.group_id, 0) + 1
    return {"templates": [{"group_id": g.id, "name": g.name,
                           "mode": getattr(g, "mode", None),
                           "rules": counts.get(g.id, 0)} for g in groups]}


@router.get("/{group_id}")
def get_rules(group_id: str, db: Session = Depends(get_db),
              user: User = Depends(require_role(TENANT_ADMIN))) -> dict:
    group = _group(db, user, group_id)
    rules = _all_rules(db, group.id)
    return {
        "group_id": group.id,
        "name": group.name,
        "marker": rd.RETURNABLE_ROW_DESCRIPTION,
        "fields": _row_fields(db, group.id),
        "consignees": _consignee_groups(db, group.id, rules),
        "rules": [_as_json(r) for r in rules],
    }


@router.put("/{group_id}")
def save_rules(group_id: str, payload: RulesIn, db: Session = Depends(get_db),
               user: User = Depends(require_role(TENANT_ADMIN))) -> dict:
    """Replace this template's whole rule set.

    The screen edits a short list as one thing, so it is saved as one thing: there is no
    half-saved state where the description has been changed but the unit that goes with it
    has not.
    """
    group = _group(db, user, group_id)
    if len(payload.rules) > MAX_RULES:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail=f"At most {MAX_RULES} rules")
    known = {f["label_name"] for f in _row_fields(db, group.id)}
    seen: set[tuple[str, str]] = set()
    for rule in payload.rules:
        label = rule.label_name.strip()
        if rule.skip_rows:
            # A "declares no crates" rule names no field - it is about the whole table.
            if not rule.consignee_key.strip() and not rule.branch_key.strip():
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Say which customer or branch declares no returnable packaging - "
                           "a blank one would switch it off for every customer of this template.")
            label = ""
        elif label not in known:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"'{label}' is not a per-row field of this template")
        key = (rule.consignee_key.strip(), rule.branch_key.strip(), label)
        if key in seen:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"'{label or 'declares no returnable packaging'}' is listed twice for "
                       "the same customer and branch")
        seen.add(key)

    existing = {(r.consignee_key, r.branch_key, r.label_name): r for r in _all_rules(db, group.id)}
    for rule in payload.rules:
        label = "" if rule.skip_rows else rule.label_name.strip()
        who = rule.consignee_key.strip()
        where = rule.branch_key.strip()
        row = existing.pop((who, where, label), None)
        if row is None:
            row = ReturnableRowDefault(tenant_id=user.tenant_id, group_id=group.id,
                                       consignee_key=who, branch_key=where, label_name=label)
            db.add(row)
        row.branch_key = where
        row.skip_rows = rule.skip_rows
        row.value_pattern = "" if rule.skip_rows else rule.value_pattern.strip()
        row.is_active = rule.is_active
        row.always_apply = False if rule.skip_rows else rule.always_apply
    for leftover in existing.values():          # taken off the screen
        db.delete(leftover)
    db.commit()
    return {"saved": len(payload.rules),
            "rules": [_as_json(r) for r in _all_rules(db, group.id)]}


@router.post("/{group_id}/preview")
def preview(group_id: str, payload: PreviewIn, db: Session = Depends(get_db),
            user: User = Depends(require_role(TENANT_ADMIN))) -> dict:
    """What one crate line would end up saying.

    Runs the rules through the SAME code a job runs them through, so the screen cannot show
    one thing and the job produce another.
    """
    _group(db, user, group_id)
    row: dict = dict(payload.row)
    # apply() only touches rows the reader marked as returnable packaging; the preview is
    # asking about exactly such a row, so it carries the marker.
    row["__preview_marker__"] = rd.RETURNABLE_ROW_DESCRIPTION
    rules = [ReturnableRowDefault(group_id=group_id, consignee_key=r.consignee_key.strip(),
                                  branch_key=r.branch_key.strip(), skip_rows=r.skip_rows,
                                  label_name=r.label_name, value_pattern=r.value_pattern,
                                  is_active=r.is_active, always_apply=r.always_apply)
             for r in payload.rules if r.is_active]
    rd.apply([row], rd.rules_for(rules, payload.consignee_key))
    row.pop("__preview_marker__", None)
    return {"row": row}
