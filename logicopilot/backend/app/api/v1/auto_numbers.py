"""Template Settings > Auto number (Super Admin): the running numbers of a template. See app/core/auto_number.py."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.auto_number import written
from app.core.deps import get_db, require_role, require_write_access
from app.models.auto_number import AutoNumberIssue, AutoNumberSeries
from app.models.custom_field import CustomField
from app.models.field_mark import FieldMark
from app.models.template_document import TemplateDocument
from app.models.template_group import TemplateGroup
from app.models.user import SUPER_ADMIN, User

router = APIRouter(prefix="/onboarding/template", tags=["onboarding: auto number"])


class SeriesIn(BaseModel):
    field_label: str = Field(min_length=1, max_length=100)
    by_label: str = Field(default="", max_length=100)
    by_value: str = Field(default="", max_length=150)
    prefix: str = Field(default="", max_length=20)
    pad_width: int = Field(default=0, ge=0, le=12)
    next_no: int = Field(default=1, ge=0, le=2_000_000_000)
    only_when_empty: bool = True
    is_active: bool = False


def _out(db: Session, s: AutoNumberSeries) -> dict:
    return {"id": s.id, "field_label": s.field_label, "by_label": s.by_label, "by_value": s.by_value,
            "prefix": s.prefix, "pad_width": s.pad_width, "next_no": s.next_no,
            "only_when_empty": s.only_when_empty, "is_active": s.is_active, "next_text": written(s, s.next_no),
            "given": db.query(AutoNumberIssue).filter(AutoNumberIssue.series_id == s.id).count()}


def _group(db: Session, group_id: str) -> TemplateGroup:
    group = db.get(TemplateGroup, group_id)
    if group is None:
        raise HTTPException(status_code=404, detail="Template not found")
    return group


def _series(db: Session, series_id: str) -> AutoNumberSeries:
    s = db.get(AutoNumberSeries, series_id)
    if s is None:
        raise HTTPException(status_code=404, detail="Auto number not found")
    return s


def _checked(db: Session, group: TemplateGroup, body: SeriesIn, own_id: str | None = None) -> dict:
    """The body, tidied; refused when a field is not on the template or two series would fill the same jobs."""
    val = {k: " ".join(v.split()) if isinstance(v, str) else v for k, v in body.model_dump().items()}
    marks = (db.query(FieldMark).join(TemplateDocument, FieldMark.document_id == TemplateDocument.id)
             .filter(TemplateDocument.group_id == group.id).all())
    customs = db.query(CustomField).filter(CustomField.group_id == group.id).all()
    single = ({m.label_name for m in marks if not m.is_multi_value}
              | {c.label_name for c in customs if not c.per_row and not c.multi_value_from_document})
    if val["field_label"] not in single:
        raise HTTPException(status_code=422, detail=f"{val['field_label']!r} is not a one-value field of this template.")
    if val["by_label"]:
        if val["by_label"] not in single or val["by_label"] == val["field_label"]:
            raise HTTPException(status_code=422, detail=f"{val['by_label']!r} is not another one-value field of this template.")
        if not val["by_value"]:
            raise HTTPException(status_code=422, detail=f"Say which {val['by_label']} this series is for.")
    else:
        val["by_value"] = ""
    for o in db.query(AutoNumberSeries).filter(AutoNumberSeries.group_id == group.id,
                                               AutoNumberSeries.field_label == val["field_label"]).all():
        if o.id != own_id and o.by_label == val["by_label"] and o.by_value.casefold() == val["by_value"].casefold():
            raise HTTPException(status_code=409, detail="There is already a series for this field and these jobs.")
    return val


@router.get("/groups/{group_id}/auto-numbers")
def list_series(group_id: str, db: Session = Depends(get_db), _: User = Depends(require_role(SUPER_ADMIN))) -> list[dict]:
    """The template's running numbers, with the next one as it will be written and how many were given."""
    _group(db, group_id)
    return [_out(db, s) for s in db.query(AutoNumberSeries).filter(AutoNumberSeries.group_id == group_id)
            .order_by(AutoNumberSeries.field_label, AutoNumberSeries.by_value).all()]


@router.post("/groups/{group_id}/auto-numbers")
def add_series(group_id: str, body: SeriesIn, db: Session = Depends(get_db),
               _: User = Depends(require_write_access(SUPER_ADMIN))) -> dict:
    """Add a running number. Off unless it is sent switched on."""
    group = _group(db, group_id)
    s = AutoNumberSeries(tenant_id=group.tenant_id, group_id=group.id, **_checked(db, group, body))
    db.add(s)
    db.commit()
    return _out(db, s)


@router.put("/auto-numbers/{series_id}")
def change_series(series_id: str, body: SeriesIn, db: Session = Depends(get_db),
                  _: User = Depends(require_write_access(SUPER_ADMIN))) -> dict:
    """Change a running number, or switch it on / off. Numbers already given stay on their jobs."""
    s = _series(db, series_id)
    for k, v in _checked(db, _group(db, s.group_id), body, own_id=s.id).items():
        setattr(s, k, v)
    db.commit()
    return _out(db, s)


@router.delete("/auto-numbers/{series_id}")
def delete_series(series_id: str, db: Session = Depends(get_db),
                  _: User = Depends(require_write_access(SUPER_ADMIN))) -> dict:
    """Remove a running number that has given none yet; one that has is switched off instead, so that no number of
    it can be given twice."""
    s = _series(db, series_id)
    if db.query(AutoNumberIssue.id).filter(AutoNumberIssue.series_id == s.id).first():
        raise HTTPException(status_code=409, detail="This series has already given numbers - switch it off instead.")
    db.delete(s)
    db.commit()
    return {"ok": True}
