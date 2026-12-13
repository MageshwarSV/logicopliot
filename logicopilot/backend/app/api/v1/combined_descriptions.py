"""Settings > Combined Descriptions: every saved Combined Description format of the company in one
list (importer / exporter, branch, Shipment Type, the format, who saved it last), so the team can
see, add, edit and delete them outside a job.

Add and Edit use the existing Combined Description Configuration screen and its endpoints
(/template-groups/{id}/composite-field-config in jobs.py); this router only lists and deletes.
Each person sees only the templates (Shipment Types) they work on - the same access as their
jobs list (_allowed_groups). Delete is for the Tenant Admin and Manager only: a format is used on every future job of that
importer / exporter, so removing one is a company decision. Jobs already open keep their values.
"""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.deps import get_db, require_role, require_write_access
from app.models.composite_consignee_default import CompositeFieldConsigneeDefault
from app.models.custom_field import CustomField
from app.models.template_group import TemplateGroup
from app.models.user import GK2, MANAGER, OPERATOR, TENANT_ADMIN, User

router = APIRouter(prefix="/combined-descriptions", tags=["combined-descriptions"])
_DELETERS = (TENANT_ADMIN, MANAGER)


def _allowed_groups(db: Session, user: User, groups: dict[str, TemplateGroup]) -> dict[str, TemplateGroup]:
    """The templates this person works on, as their jobs list decides it: an operator with
    Shipment Types assigned - those; else the templates assigned to them; neither - all of the
    company's. GK2 - its Shipment Types. Manager - its assigned templates. Tenant Admin - all."""
    from app.models.user_template import assigned_group_ids

    if user.role == TENANT_ADMIN:
        return groups
    if user.role in (OPERATOR, GK2) and (user.assigned_modes or user.role == GK2):
        modes = set(user.assigned_modes or [])
        return {k: g for k, g in groups.items() if g.mode in modes}
    assigned = set(assigned_group_ids(db, user.id))
    if user.role == OPERATOR and not assigned:
        return groups
    return {k: g for k, g in groups.items() if k in assigned}


class CombinedTemplate(BaseModel):
    id: str
    name: str
    shipment_type: str
    field: str


class CombinedFormat(BaseModel):
    id: str
    template_id: str
    template: str
    shipment_type: str
    field: str
    party: str
    branch: str
    pieces: list[str | dict[str, str]]
    separators: list[str]
    updated_at: datetime | None
    updated_by: str
    # The format applied to this party's latest real product line ("" = no job of theirs yet).
    sample: str = ""


class CombinedList(BaseModel):
    formats: list[CombinedFormat]
    # The templates that have a Combined Description field - what Add can pick.
    templates: list[CombinedTemplate]
    can_delete: bool


@router.get("", response_model=CombinedList)
def list_formats(
    db: Session = Depends(get_db),
    user: User = Depends(require_role(OPERATOR, GK2, MANAGER, TENANT_ADMIN)),
) -> CombinedList:
    """Every Combined Description format saved for this company's importers / exporters, on the
    templates this person works on."""
    if not user.tenant_id:
        raise HTTPException(status_code=403, detail="Combined Descriptions belong to a company.")
    groups = _allowed_groups(db, user, {g.id: g for g in db.query(TemplateGroup).filter(
        TemplateGroup.tenant_id == user.tenant_id).all()})
    fields = {c.id: c for c in db.query(CustomField).filter(
        CustomField.group_id.in_(list(groups) or [""]), CustomField.kind == "composite",
        CustomField.per_row.is_(True)).all()}
    templates: dict[str, CombinedTemplate] = {}
    for c in sorted(fields.values(), key=lambda c: c.label_name):
        g = groups[c.group_id]
        templates.setdefault(g.id, CombinedTemplate(id=g.id, name=g.name, shipment_type=g.mode or "", field=c.label_name))
    rows = db.query(CompositeFieldConsigneeDefault).filter(
        CompositeFieldConsigneeDefault.tenant_id == user.tenant_id,
        CompositeFieldConsigneeDefault.custom_field_id.in_(list(fields) or [""])).all()
    out = []
    for r in rows:
        c = fields[r.custom_field_id]
        g = groups[c.group_id]
        pieces = list(r.source_labels or [])
        out.append(CombinedFormat(
            id=r.id, template_id=g.id, template=g.name, shipment_type=g.mode or "", field=c.label_name,
            party=r.consignee_key, branch=r.branch_key or "", pieces=pieces,
            separators=(list(r.separators or [" "] * len(pieces)) + [""] * len(pieces))[:len(pieces)],
            updated_at=r.updated_at, updated_by=r.updated_by_name or "",
            sample=_sample(db, g.id, r.consignee_key, pieces, list(r.separators or []))))
    out.sort(key=lambda f: (f.party.lower(), f.shipment_type, f.branch))
    return CombinedList(formats=out, templates=sorted(templates.values(), key=lambda t: (t.shipment_type, t.name)),
                        can_delete=user.role in _DELETERS)


def _sample(db: Session, group_id: str, party: str, pieces: list, separators: list) -> str:
    """The format applied to the first product line of the party's latest job - what a job gets.
    Reads that one job only. Never fails the list: no job yet, or anything unexpected, gives ""."""
    from sqlalchemy import func

    from app.api.v1.jobs import _CONSIGNEE_LABELS, _join_composite_pieces
    from app.models.job import Job, JobFieldValue

    try:
        labels = [p for p in pieces if isinstance(p, str)]
        if not labels:
            return ""
        job_id = db.query(Job.id).join(JobFieldValue, JobFieldValue.job_id == Job.id).filter(
            Job.group_id == group_id, JobFieldValue.row_index.is_(None),
            JobFieldValue.label_name.in_(_CONSIGNEE_LABELS),
            func.coalesce(JobFieldValue.corrected_value, JobFieldValue.extracted_value) == party,
        ).order_by(Job.created_at.desc()).limit(1).scalar()
        if job_id is None:
            return ""
        lines: dict[tuple, dict[str, str]] = {}
        for fv in db.query(JobFieldValue).filter(JobFieldValue.job_id == job_id, JobFieldValue.row_index.isnot(None),
                                                 JobFieldValue.label_name.in_(labels)).all():
            val = (fv.corrected_value or fv.extracted_value or "").strip()
            if val:
                lines.setdefault((fv.set_index or 0, fv.row_index), {})[fv.label_name] = val
        if not lines:
            return ""
        row = lines[min(lines)]
        values = [row.get(p, "") if isinstance(p, str) else str(p.get("fixed") or "") for p in pieces]
        return _join_composite_pieces(values, separators or None, cfg=pieces)[:300]
    except Exception:  # noqa: BLE001 - an example must never break the list
        return ""


@router.delete("/{format_id}")
def delete_format(
    format_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(require_write_access(*_DELETERS)),
) -> dict:
    """Deletes one saved format. That importer / exporter's next jobs use its All branches format
    (for a branch format), else the template's own; jobs already open are not changed."""
    r = db.get(CompositeFieldConsigneeDefault, format_id)
    cf = db.get(CustomField, r.custom_field_id) if r is not None else None
    groups = _allowed_groups(db, user, {g.id: g for g in db.query(TemplateGroup).filter(
        TemplateGroup.tenant_id == user.tenant_id).all()})
    if r is None or r.tenant_id != user.tenant_id or cf is None or cf.group_id not in groups:
        raise HTTPException(status_code=404, detail="Format not found - it may be deleted already.")
    db.delete(r)
    db.commit()
    return {"deleted": format_id}
