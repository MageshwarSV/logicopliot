"""Super Admin - ERP Learning (self-learning ERP, phase 4, 2026-12-04): what changed between what
Cargora SENT to the ERP and what the ERP finally held, per field, sorted business / format.

Read only: nothing here changes a job, a template, a skill or the ERP. The comparisons are made by
app/core/erp_learning.py (compare_job), the FINAL data pulled by app/core/erp_final_pull.py."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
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


def _skipped_fields(db: Session, template_id: str) -> tuple[set[str], dict[str, int]]:
    """Fields marked "Not for skills" (IGM Date ...): their corrections are facts of one shipment,
    not mistakes - shown greyed and left out of the totals. Returns the job fields whose every
    correction (here) is covered by a mark, and the corrections left out per nature."""
    from app.core.erp_learning_suggest import skip_marks, skipped_by

    marks = skip_marks(db)
    if not marks:
        return set(), {}
    rows = (_filtered(db.query(ErpCorrection.tenant_id, ErpCorrection.template_id, ErpCorrection.job_field,
                               ErpCorrection.standard_field, ErpCorrection.nature, func.count()), template_id, "")
            .group_by(ErpCorrection.tenant_id, ErpCorrection.template_id, ErpCorrection.job_field,
                      ErpCorrection.standard_field, ErpCorrection.nature).all())
    out: dict[str, int] = {}
    seen: dict[str, bool] = {}
    for tid, gid, field, std, nature, n in rows:
        hit = skipped_by(marks, tenant_id=tid or "", template_id=gid or "", job_field=field or "", standard_field=std or "") is not None
        seen[field] = seen.get(field, True) and hit
        if hit:
            out[nature] = out.get(nature, 0) + n
    return {f for f, all_hit in seen.items() if all_hit}, out


@router.get("/summary")
def summary(template_id: str = "", db: Session = Depends(get_db), _: User = Depends(_admin)) -> dict:
    """Totals, the most-corrected fields (with one example each) and the last runs. Fields marked
    "Not for skills" are listed last, greyed, and left out of the totals."""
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
    skipped, left_out = _skipped_fields(db, template_id)
    for f in fields:
        f["not_for_skills"] = f["job_field"] in skipped
    fields.sort(key=lambda f: f["not_for_skills"])          # stable: the order above stays within each part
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
        "corrections": sum(by_nature.values()) - sum(left_out.values()),
        "business": by_nature.get("business", 0) - left_out.get("business", 0),
        "format": by_nature.get("format", 0) - left_out.get("format", 0),
        "not_for_skills": sum(left_out.values()),
        "unsure": by_nature.get("unsure", 0) - left_out.get("unsure", 0),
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
    from app.core.erp_learning_suggest import skip_marks, skipped_by

    marks = skip_marks(db)
    q = _filtered(db.query(ErpCorrection), template_id, nature, job_field).order_by(ErpCorrection.created_at.desc())
    return [{"not_for_skills": bool(marks) and skipped_by(marks, tenant_id=c.tenant_id or "", template_id=c.template_id or "",
                                                          job_field=c.job_field or "", standard_field=c.standard_field or "") is not None,
             "id": c.id, "job_id": c.job_id, "job_reference": c.job_reference, "importer": c.importer,
             "stream": c.stream, "office": c.office, "job_field": c.job_field, "standard_field": c.standard_field,
             "sheet": c.sheet, "column": c.column, "line_key": c.line_key, "sent": c.sent_value, "final": c.final_value,
             "kind": c.kind, "nature": c.nature, "created_at": _iso(c.created_at)}
            for c in q.limit(max(1, min(limit, 500))).all()]


@router.get("/unsure")
def unsure(template_id: str = "", db: Session = Depends(get_db), _: User = Depends(_admin)) -> list[dict]:
    """The "Not sure" pile: differences that may be the ERP's way of writing a value, which the code
    cannot tell (erp_learning.maybe_format). One row per customer, field and pair of values."""
    from app.core.erp_learning import _same_text

    rows = (_filtered(db.query(ErpCorrection), template_id, "unsure")
            .order_by(ErpCorrection.created_at.desc()).limit(1000).all())
    tenants = {t.id: t.name for t in db.query(Tenant).all()}
    groups: list[dict] = []
    for c in rows:
        g = next((x for x in groups if x["_tid"] == c.tenant_id and x["job_field"] == c.job_field
                  and _same_text(x["sent"], c.sent_value) and _same_text(x["final"], c.final_value)), None)
        if g is None:
            g = {"_tid": c.tenant_id, "id": c.id, "customer": tenants.get(c.tenant_id, ""), "job_field": c.job_field,
                 "sheet": c.sheet, "column": c.column, "sent": c.sent_value, "final": c.final_value, "jobs": 0,
                 "example": {"job_id": c.job_id, "job_reference": c.job_reference, "importer": c.importer}}
            groups.append(g)
        g["jobs"] += 1
    groups.sort(key=lambda x: -x["jobs"])
    return [{k: v for k, v in g.items() if k != "_tid"} for g in groups[:200]]


class UnsureIn(BaseModel):
    correction_id: str
    nature: str                 # format (the same value, the ERP's way) | business (a real change)
    save_map: bool = True       # format: remember the pair, so the next job sorts itself


@router.post("/unsure/decide")
def decide_unsure(payload: UnsureIn, db: Session = Depends(get_db), user: User = Depends(_admin)) -> dict:
    """A person sorts a Not-sure difference (and every one like it for that customer and field).
    Business: a skill may be learned from it. Format: the ERP's spelling - with save_map, a
    confirmed value map for that customer."""
    from app.core import erp_learning as el

    c = db.get(ErpCorrection, payload.correction_id)
    if c is None or c.nature != "unsure":
        raise HTTPException(status_code=404, detail="No such Not-sure difference")
    try:
        return el.decide_unsure(db, c, payload.nature, save_map=payload.save_map, by=user.full_name or user.email or "")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


# ---- phase 8: screen-only work ----

@router.get("/screen-tasks")
def screen_tasks(template_id: str = "", db: Session = Depends(get_db), _: User = Depends(_admin)) -> dict:
    """8.1 + 8.2: the ERP-only work per template and sheet (screen-only, or an Excel gap), each
    screen-only one with its work path on the screen map when one is matched."""
    from app.core.erp_screen_tasks import screen_tasks as find
    from app.models.erp_learning import ErpWorkPath
    from app.models.erp_screen_map import ErpMapScreen

    tasks = find(db, template_id=template_id or None)
    paths = {p.task_key: p for p in db.query(ErpWorkPath).all()}
    screens = {s.id: s for s in db.query(ErpMapScreen).filter(ErpMapScreen.id.in_([p.screen_id for p in paths.values()])).all()}
    names = dict(db.query(TemplateGroup.id, TemplateGroup.name).filter(
        TemplateGroup.id.in_({t["template_id"] for t in tasks})).all()) if tasks else {}
    for t in tasks:
        t["template"] = names.get(t["template_id"], "")
        p = paths.get(t["sheet"])
        t["work_path"] = None if p is None or t["kind"] != "screen_only" else {
            "id": p.id, "status": p.status, "steps": p.steps or [], "fields": p.fields or [], "note": p.note,
            "screen": (screens[p.screen_id].title if p.screen_id in screens else ""), "set_by_name": p.set_by_name}
    return {"tasks": tasks}


@router.post("/work-paths/suggest")
def suggest_paths(db: Session = Depends(get_db), _: User = Depends(_admin)) -> dict:
    """8.2: match every screen-only task on the screen map (confirmed / rejected ones stay)."""
    from app.core.erp_screen_tasks import suggest_work_paths

    return suggest_work_paths(db)


class WorkPathPatch(BaseModel):
    status: str


@router.patch("/work-paths/{path_id}")
def patch_path(path_id: str, payload: WorkPathPatch, db: Session = Depends(get_db), user: User = Depends(_admin)) -> dict:
    from app.models.erp_learning import ErpWorkPath

    p = db.get(ErpWorkPath, path_id)
    if p is None:
        raise HTTPException(status_code=404, detail="No such work path")
    if payload.status not in ("suggested", "confirmed", "rejected"):
        raise HTTPException(status_code=400, detail="Status must be suggested, confirmed or rejected.")
    p.status, p.set_by_name = payload.status, user.full_name or user.email
    db.commit()
    return {"id": p.id, "status": p.status, "set_by_name": p.set_by_name}


@router.get("/show-me")
def show_me_runs(db: Session = Depends(get_db), _: User = Depends(_admin)) -> list[dict]:
    """8.3: the last show-me runs (job, task, tabs clicked, fields found) with their screenshot."""
    runs = (db.query(ErpLearningRun).filter(ErpLearningRun.kind == "show_me")
            .order_by(ErpLearningRun.created_at.desc()).limit(20).all())
    out = []
    for r in runs:
        rep = r.report or {}
        sm = rep.get("show_me") or {}
        out.append({"id": r.id, "status": r.status, "started_at": _iso(r.started_at), "error": (r.error or "")[:300],
                    "job_no": rep.get("job_no", ""), "task": rep.get("task", ""), "steps": sm.get("steps", []),
                    "fields": sm.get("fields", []), "has_screenshot": bool(sm.get("screenshots")),
                    "closed_by_erp": (rep.get("close") or {}).get("closed_by_erp")})
    return out


@router.get("/show-me/{run_id}/screenshot")
def show_me_screenshot(run_id: str, db: Session = Depends(get_db), _: User = Depends(_admin)):
    from pathlib import Path

    from fastapi.responses import FileResponse

    r = db.get(ErpLearningRun, run_id)
    shots = ((r.report or {}).get("show_me") or {}).get("screenshots") if r else None
    if not shots or not Path(shots[0]).is_file():
        raise HTTPException(status_code=404, detail="No screenshot")
    return FileResponse(shots[0], media_type="image/png")
