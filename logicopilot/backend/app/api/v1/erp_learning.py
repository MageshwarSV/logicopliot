"""Super Admin - ERP Learning (self-learning ERP, phase 4, 2026-12-04): what changed between what
Cargora SENT to the ERP and what the ERP finally held, per field, sorted business / format.

Read only: nothing here changes a job, a template, a skill or the ERP. The comparisons are made by
app/core/erp_learning.py (compare_job), the FINAL data pulled by app/core/erp_final_pull.py."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.deps import get_db, require_role
from app.models.erp_learning import ErpCorrection, ErpJobSnapshot, ErpLearningRun
from app.models.template_group import TemplateGroup
from app.models.tenant import Tenant
from app.models.user import SUPER_ADMIN, User

router = APIRouter(prefix="/erp-learning", tags=["erp learning"])
_admin = require_role(SUPER_ADMIN)


def _iso(dt) -> str | None:
    return dt.isoformat() if dt else None


def _filtered(q, template_id: str, nature: str, job_field: str = ""):
    if template_id:
        q = q.filter(ErpCorrection.template_id == template_id)
    if nature:
        q = q.filter(ErpCorrection.nature == nature)
    if job_field:
        q = q.filter(ErpCorrection.job_field == job_field)
    return q


@router.get("/summary")
def summary(template_id: str = "", db: Session = Depends(get_db), _: User = Depends(_admin)) -> dict:
    """Totals, the most-corrected fields (with one example each) and the last runs."""
    cq = _filtered(db.query(ErpCorrection), template_id, "")
    by_nature = dict(_filtered(db.query(ErpCorrection.nature, func.count()), template_id, "")
                     .group_by(ErpCorrection.nature).all())
    snaps = db.query(ErpJobSnapshot.kind, func.count(func.distinct(ErpJobSnapshot.job_id))).group_by(ErpJobSnapshot.kind)
    if template_id:
        snaps = snaps.filter(ErpJobSnapshot.job_id.in_(
            db.query(ErpCorrection.job_id).filter(ErpCorrection.template_id == template_id)))
    rows = (_filtered(db.query(ErpCorrection.job_field, ErpCorrection.sheet, ErpCorrection.column, ErpCorrection.nature,
                               func.count(), func.count(func.distinct(ErpCorrection.job_id))), template_id, "")
            .group_by(ErpCorrection.job_field, ErpCorrection.sheet, ErpCorrection.column, ErpCorrection.nature)
            .order_by(func.count(func.distinct(ErpCorrection.job_id)).desc()).limit(60).all())
    fields = []
    for field, sheet, column, nature, n, jobs in rows:
        ex = (_filtered(db.query(ErpCorrection), template_id, nature, field)
              .order_by(ErpCorrection.created_at.desc()).first())
        fields.append({"job_field": field, "sheet": sheet, "column": column, "nature": nature, "corrections": n,
                       "jobs": jobs, "example": {"sent": ex.sent_value[:120], "final": ex.final_value[:120],
                                                 "job_reference": ex.job_reference, "importer": ex.importer} if ex else None})
    runs = db.query(ErpLearningRun).order_by(ErpLearningRun.created_at.desc()).limit(10).all()
    templates = (db.query(TemplateGroup.id, TemplateGroup.name, Tenant.name)
                 .join(Tenant, Tenant.id == TemplateGroup.tenant_id)
                 .filter(TemplateGroup.id.in_(db.query(ErpCorrection.template_id).distinct())).all())
    from app.core.erp_learning_suggest import LEARNED_BY
    from app.models.skill import SkillRule

    suggested = dict(db.query(SkillRule.status, func.count()).filter(SkillRule.taught_by_name == LEARNED_BY)
                     .group_by(SkillRule.status).all())
    return {
        "suggested_skills": suggested,
        "jobs_compared": cq.with_entities(func.count(func.distinct(ErpCorrection.job_id))).scalar() or 0,
        "corrections": sum(by_nature.values()),
        "business": by_nature.get("business", 0), "format": by_nature.get("format", 0),
        "snapshots": dict(snaps.all()),
        "fields": fields,
        "runs": [{"id": r.id, "kind": r.kind, "status": r.status, "started_at": _iso(r.started_at),
                  "finished_at": _iso(r.finished_at), "counts": r.counts or {}, "error": (r.error or "")[:300]} for r in runs],
        "templates": [{"id": i, "name": n, "customer": c} for i, n, c in templates],
    }


@router.get("/corrections")
def corrections(template_id: str = "", nature: str = "", job_field: str = "", limit: int = 200,
                db: Session = Depends(get_db), _: User = Depends(_admin)) -> list[dict]:
    """The latest corrections, newest first (at most 500)."""
    q = _filtered(db.query(ErpCorrection), template_id, nature, job_field).order_by(ErpCorrection.created_at.desc())
    return [{"id": c.id, "job_id": c.job_id, "job_reference": c.job_reference, "importer": c.importer,
             "stream": c.stream, "office": c.office, "job_field": c.job_field, "standard_field": c.standard_field,
             "sheet": c.sheet, "column": c.column, "line_key": c.line_key, "sent": c.sent_value, "final": c.final_value,
             "kind": c.kind, "nature": c.nature, "created_at": _iso(c.created_at)}
            for c in q.limit(max(1, min(limit, 500))).all()]
