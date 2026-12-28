"""Master Data > Fixed value skills - "for these jobs, this field is always this value".

Tenant Admin and Manager: their own customer's skills - create, edit, approve (live at once - no Cargora
approval since 13 Dec 2026), stop, delete, and move "field = value" skills in from Skills.
SaaS Admin: every customer's, and trade-level ones (all customers). The engine is app/core/fixed_value_skills.py.
Shown in the Skills portal (customers) and Skill Studio (SaaS Admin).
"""
from __future__ import annotations

import io
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core import fixed_value_skills as fvs
from app.core.deps import get_db, require_role
from app.models.fixed_value_skill import FixedValueSkill, FixedValueSkillChange, FixedValueSkillHide, FixedValueSkillUse
from app.models.template_group import TemplateGroup
from app.models.user import MANAGER, OPERATOR, SUPER_ADMIN, TENANT_ADMIN, User

router = APIRouter(prefix="/fixed-value-skills", tags=["fixed-value-skills"])
_any = require_role(TENANT_ADMIN, MANAGER, SUPER_ADMIN)
# Operators (GK1) too, from their Settings menu (14 Dec 2026): they see their company's skills and add,
# change and stop them - what an operator saves is approved at once (live). Delete, the Excel upload and
# moving old skills stay with the Tenant Admin / Manager.
_ops = require_role(TENANT_ADMIN, MANAGER, SUPER_ADMIN, OPERATOR)
_sa = require_role(SUPER_ADMIN)

MODE_WORDS = {"always": "Always", "if_empty": "Only if empty"}
TARGET_WORDS = {"field": "Cargora field", "excel": "Excel column", "erp": "ERP screen"}


def _now():
    return datetime.now(timezone.utc)


def _tenant(user: User, tenant_id: str | None) -> str | None:
    """The customer acted on: the user's own, or (SaaS Admin) the one asked for - None = trade level."""
    if user.role == SUPER_ADMIN:
        return tenant_id or None
    if not user.tenant_id:
        raise HTTPException(status_code=403, detail="No customer on this login.")
    return user.tenant_id


def _skill(db: Session, user: User, skill_id: str) -> FixedValueSkill:
    s = db.get(FixedValueSkill, skill_id)
    if s is None or (user.role != SUPER_ADMIN and s.tenant_id != user.tenant_id):
        raise HTTPException(status_code=404, detail="Skill not found.")
    return s


def _out(s: FixedValueSkill, groups: dict, uses: dict, last: dict | None = None) -> dict:
    g = groups.get(s.group_id)
    return {
        "id": s.id, "tenant_id": s.tenant_id, "level": "customer" if s.tenant_id else "trade",
        "direction": s.direction, "group_id": s.group_id, "template": g.name if g else "",
        "shipment_type": (g.mode or "") if g else "", "branch": s.branch, "client": s.client,
        "target": s.target, "field": s.field, "field_display": s.field_display,
        "excel_sheet": s.excel_sheet, "excel_column": s.excel_column,
        "value": s.value, "mode": s.mode, "conditions": s.conditions or [], "note": s.note,
        "status": s.status, "review": s.review,
        "created_by": s.created_by_name, "approved_by": s.approved_by_name,
        "approved_at": s.approved_at.isoformat() if s.approved_at else None,
        "reviewed_by": s.reviewed_by_name, "reviewed_at": s.reviewed_at.isoformat() if s.reviewed_at else None,
        "updated_at": s.updated_at.isoformat() if s.updated_at else None, "jobs": uses.get(s.id, 0),
        "last_used_at": (last or {}).get(s.id).isoformat() if (last or {}).get(s.id) else None,
    }


def _groups(db: Session, tenant_id: str | None) -> dict:
    q = db.query(TemplateGroup)
    if tenant_id:
        q = q.filter(TemplateGroup.tenant_id == tenant_id)
    return {g.id: g for g in q.all()}


@router.get("")
def list_skills(tenant_id: str | None = None, review: str | None = None, db: Session = Depends(get_db),
                user: User = Depends(_ops)) -> dict:
    """The customer's skills plus the trade-level ones that reach it. SaaS Admin without a customer:
    every skill (review="pending" = waiting for the final approval)."""
    q = db.query(FixedValueSkill)
    if user.role == SUPER_ADMIN and not tenant_id:
        tid = None
    else:
        tid = _tenant(user, tenant_id)
        q = q.filter((FixedValueSkill.tenant_id == tid) | (FixedValueSkill.tenant_id.is_(None)))
    if review:
        q = q.filter(FixedValueSkill.review == review)
    skills = q.order_by(FixedValueSkill.updated_at.desc()).all()
    from sqlalchemy import func

    uses = dict(db.query(FixedValueSkillUse.skill_id, func.count(func.distinct(FixedValueSkillUse.job_id)))
                .filter(FixedValueSkillUse.skill_id.in_([s.id for s in skills] or [""]))
                .group_by(FixedValueSkillUse.skill_id).all())
    last = dict(db.query(FixedValueSkillUse.skill_id, func.max(FixedValueSkillUse.updated_at))
                .filter(FixedValueSkillUse.skill_id.in_([s.id for s in skills] or [""]))
                .group_by(FixedValueSkillUse.skill_id).all())
    groups = _groups(db, None) if tid is None else _groups(db, tid)
    from app.models.tenant import Tenant

    names = {t.id: t.name for t in db.query(Tenant.id, Tenant.name).filter(
        Tenant.id.in_({s.tenant_id for s in skills if s.tenant_id} or {""}))}
    rows = [{**_out(s, groups, uses, last), "customer": names.get(s.tenant_id, "") if s.tenant_id else "All customers"}
            for s in skills]
    return {"skills": rows, "can_review": user.role == SUPER_ADMIN}


@router.get("/choices")
def choices(tenant_id: str | None = None, group_id: str | None = None, db: Session = Depends(get_db),
            user: User = Depends(_ops)) -> dict:
    """What can be picked: the customer's templates (Shipment Types), and for the chosen one its
    fields (by screen tab), its Excel columns and the branches seen on its jobs."""
    tid = _tenant(user, tenant_id)
    groups = [{"id": g.id, "name": g.name, "shipment_type": g.mode or ""}
              for g in sorted(_groups(db, tid).values(), key=lambda g: g.name or "")] if tid else []
    out = {"templates": groups, "fields": [], "excel_columns": [], "erp_fields": [], "branches": []}
    if group_id:
        if tid and group_id not in {g["id"] for g in groups}:
            raise HTTPException(status_code=404, detail="Template not found.")
        out["fields"] = fvs.template_fields(db, group_id)
        out["excel_columns"] = fvs.excel_columns(db, group_id)
        out["erp_fields"] = fvs.erp_fields(db, group_id)
    if tid:
        out["branches"] = fvs.branches(db, tid, group_id)
    return out


@router.get("/clients")
def clients(tenant_id: str | None = None, group_id: str | None = None, q: str = "", db: Session = Depends(get_db),
            user: User = Depends(_ops)) -> list[dict]:
    """The customer's clients (importers / exporters) on its jobs, for the picker."""
    from app.core.skill_party import clients as _clients

    tid = _tenant(user, tenant_id)
    if not tid:
        return []
    g = db.get(TemplateGroup, group_id) if group_id else None
    return _clients(db, tid, (g.mode if g else "") or "Import", q=q, limit=30)


class SkillBody(BaseModel):
    tenant_id: str | None = None
    direction: str = ""
    group_id: str | None = None
    branch: str = ""
    client: str = ""
    target: str = "field"
    field: str = ""
    field_display: str = ""
    excel_sheet: str = ""
    excel_column: str = ""
    value: str = ""
    mode: str = "always"
    # Optional: [{"field": "Consignee Address", "contains": "MOOW|BONDED WAREHOUSE"}] - the skill covers a
    # job only when every one holds (app/core/fixed_value_skills.py, CONDITIONS). Left out on an edit =
    # kept as it is (the screen does not send them).
    conditions: list[dict] | None = None
    note: str = ""
    approve: bool = False


def _approve(db: Session, s: FixedValueSkill, user: User) -> None:
    s.status = "live"
    s.approved_by_name, s.approved_at = fvs._who(user), _now()
    s.review = ""                                # a Manager's or Tenant Admin's approval is final (13 Dec 2026)


def _check(db: Session, user: User, data: dict, tenant_id: str | None) -> None:
    if not tenant_id and user.role != SUPER_ADMIN:
        raise HTTPException(status_code=403, detail="Only Cargora sets a skill for every customer.")
    gid = data.get("group_id")
    if gid:
        g = db.get(TemplateGroup, gid)
        if g is None or (tenant_id and g.tenant_id != tenant_id):
            raise HTTPException(status_code=404, detail="Template not found.")
    elif data.get("target") == "excel":
        raise HTTPException(status_code=400, detail="An Excel column belongs to one Shipment Type: pick it.")
    elif data.get("target") == "erp":
        raise HTTPException(status_code=400, detail="An ERP-screen field belongs to one Shipment Type's ERP script: pick it.")


@router.post("")
def create(body: SkillBody, db: Session = Depends(get_db), user: User = Depends(_ops)) -> dict:
    tid = _tenant(user, body.tenant_id)
    try:
        data = fvs.clean(body.model_dump())
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    _check(db, user, data, tid)
    s = FixedValueSkill(tenant_id=tid, created_by_name=fvs._who(user), **data)
    db.add(s)
    db.flush()
    fvs.record(db, s, "created", user)
    changed = 0
    if body.approve or user.role == OPERATOR:
        _approve(db, s, user)
        fvs.record(db, s, "approved", user)
        db.flush()
        changed = fvs.refresh_open_jobs(db, s)
    db.commit()
    return {"id": s.id, "jobs_updated": changed}


@router.put("/{skill_id}")
def edit(skill_id: str, body: SkillBody, db: Session = Depends(get_db), user: User = Depends(_ops)) -> dict:
    """Change a skill. A live one stays live with the new value (the person changing it can approve)
    and goes back to the SaaS Admin for the final approval."""
    s = _skill(db, user, skill_id)
    if s.review == "stopped" and user.role != SUPER_ADMIN:
        raise HTTPException(status_code=400, detail="Cargora stopped this skill - ask Cargora to look at it again.")
    try:
        data = fvs.clean({k: v for k, v in body.model_dump().items() if k not in ("tenant_id", "approve")
                          and (k != "conditions" or "conditions" in body.model_fields_set)})
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    _check(db, user, data, s.tenant_id)
    before = fvs.snapshot(s)
    for k, v in data.items():
        setattr(s, k, v)
    if s.status == "live" or body.approve or user.role == OPERATOR:
        _approve(db, s, user)
    fvs.record(db, s, "edited", user, before)
    db.flush()
    changed = fvs.refresh_open_jobs(db, s) if s.status == "live" or before["status"] == "live" else 0
    db.commit()
    return {"id": s.id, "jobs_updated": changed}


class ActionBody(BaseModel):
    note: str = ""


@router.post("/{skill_id}/approve")
def approve(skill_id: str, body: ActionBody | None = None, db: Session = Depends(get_db), user: User = Depends(_ops)) -> dict:
    s = _skill(db, user, skill_id)
    if s.review == "stopped" and user.role != SUPER_ADMIN:
        raise HTTPException(status_code=400, detail="Cargora stopped this skill - ask Cargora to look at it again.")
    before = fvs.snapshot(s)
    _approve(db, s, user)
    fvs.record(db, s, "approved" if before["status"] == "draft" else "restarted", user, before, (body.note if body else ""))
    db.flush()
    changed = fvs.refresh_open_jobs(db, s)
    db.commit()
    return {"id": s.id, "jobs_updated": changed}


@router.post("/{skill_id}/stop")
def stop(skill_id: str, body: ActionBody | None = None, db: Session = Depends(get_db), user: User = Depends(_ops)) -> dict:
    """Stops at once; unsent jobs get back the value the skill replaced. The SaaS Admin stopping a
    customer's skill is its final decision."""
    s = _skill(db, user, skill_id)
    if not s.tenant_id and user.role != SUPER_ADMIN:
        raise HTTPException(status_code=403, detail="A skill for every customer is Cargora's - ask Cargora.")
    before = fvs.snapshot(s)
    s.status = "stopped"
    if user.role == SUPER_ADMIN:
        s.review, s.reviewed_by_name, s.reviewed_at = "stopped", fvs._who(user), _now()
    fvs.record(db, s, "stopped", user, before, (body.note if body else ""))
    db.flush()
    changed = fvs.refresh_open_jobs(db, s)
    db.commit()
    return {"id": s.id, "jobs_updated": changed}


@router.delete("/{skill_id}")
def delete(skill_id: str, db: Session = Depends(get_db), user: User = Depends(_any)) -> dict:
    """Delete a skill for good. A live one is stopped first, so unsent jobs get back the value it
    replaced. Its history stays, with a "deleted" line saying who deleted it and what it was."""
    s = _skill(db, user, skill_id)
    if not s.tenant_id and user.role != SUPER_ADMIN:
        raise HTTPException(status_code=403, detail="A skill for every customer is Cargora's - ask Cargora.")
    before = fvs.snapshot(s)
    changed = 0
    if s.status == "live":
        s.status = "stopped"
        db.flush()
        changed = fvs.refresh_open_jobs(db, s)
    fvs.record(db, s, "deleted", user, before)
    db.delete(s)
    db.commit()
    return {"id": skill_id, "jobs_updated": changed}


# ---------------------------------------------------------------------------- "field = value" skills still in Skills

def _to_move(db: Session, user: User, rule_id: str):
    from app.models.skill import SkillRule

    r = db.get(SkillRule, rule_id)
    if r is None or (user.role != SUPER_ADMIN and r.tenant_id != user.tenant_id) or \
            r.id not in {x.id for x in fvs.skills_to_move(db, r.tenant_id)}:
        raise HTTPException(status_code=404, detail="Skill not found - it may be moved already.")
    return r


@router.get("/to-move")
def to_move(tenant_id: str | None = None, db: Session = Depends(get_db), user: User = Depends(_any)) -> dict:
    """The customer's "field = value" skills still in Skills (taught, or made before 13 Dec 2026) - each one is moved
    here or set aside by a person."""
    tid = _tenant(user, tenant_id)
    if not tid:
        return {"skills": []}
    names = {g.id: g.name for g in db.query(TemplateGroup).filter(TemplateGroup.tenant_id == tid).all()}
    return {"skills": [{"id": r.id, "title": r.title, "field": r.job_field, "field_display": r.job_field_display or r.job_field,
                        "client": r.party_name or "", "value": str((r.then or {}).get("value") or ""),
                        "template": names.get(r.template_id or "", "") or r.stream,
                        "status": "live" if r.status == "approved" and r.active else "stopped" if r.status == "approved" else "draft",
                        "created_at": r.created_at.isoformat() if r.created_at else None}
                       for r in fvs.skills_to_move(db, tid)]}


@router.post("/to-move/{rule_id}/move")
def move(rule_id: str, db: Session = Depends(get_db), user: User = Depends(_any)) -> dict:
    """Move one here: same field / client / value; a live one stays live, the old one in Skills is set aside."""
    r = _to_move(db, user, rule_id)
    try:
        s, had = fvs.move_skill(db, r, user)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    db.commit()
    return {"id": s.id, "existing": had, "status": s.status}


@router.post("/to-move/{rule_id}/set-aside")
def set_aside(rule_id: str, db: Session = Depends(get_db), user: User = Depends(_any)) -> dict:
    """Not worth moving: the old one in Skills is set aside (never a live one)."""
    r = _to_move(db, user, rule_id)
    try:
        fvs.set_aside(db, r)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    db.commit()
    return {"id": r.id}


@router.get("/suggestions")
def list_suggestions(tenant_id: str | None = None, db: Session = Depends(get_db), user: User = Depends(_ops)) -> dict:
    """Values people keep putting in by hand for one client - on the job screen, in the ERP after sending,
    or on checklists - offered as ready-made skills (app/core/fixed_value_skills.suggestions)."""
    tid = _tenant(user, tenant_id)
    if not tid:
        return {"suggestions": [], "need_customer": True}
    return {"suggestions": fvs.suggestions(db, tid), "need_customer": False}


class HideBody(BaseModel):
    key: str
    tenant_id: str | None = None


@router.post("/suggestions/hide")
def hide_suggestion(body: HideBody, db: Session = Depends(get_db), user: User = Depends(_any)) -> dict:
    """"Not a skill": this suggestion is not offered again."""
    tid = _tenant(user, body.tenant_id)
    if not tid:
        raise HTTPException(status_code=400, detail="Pick a customer.")
    key = (body.key or "").strip()[:600]
    if not key:
        raise HTTPException(status_code=400, detail="Nothing to hide.")
    if not db.query(FixedValueSkillHide).filter(FixedValueSkillHide.tenant_id == tid, FixedValueSkillHide.key == key).first():
        db.add(FixedValueSkillHide(tenant_id=tid, key=key, by_name=fvs._who(user)))
        db.commit()
    return {"ok": True}


@router.get("/{skill_id}/history")
def history(skill_id: str, db: Session = Depends(get_db), user: User = Depends(_ops)) -> list[dict]:
    s = _skill(db, user, skill_id)
    return [{"action": c.action, "by": c.by_name, "role": c.by_role, "at": c.created_at.isoformat(),
             "before": c.before, "after": c.after, "note": c.note}
            for c in db.query(FixedValueSkillChange).filter(FixedValueSkillChange.skill_id == s.id)
            .order_by(FixedValueSkillChange.created_at.desc()).all()]


# ---------------------------------------------------------------------------- Excel download / upload

HEADERS = ["Shipment Type (template)", "Import / Export", "Branch", "Client", "Goes to", "Field",
           "Excel sheet", "Excel column", "Value", "How", "Note", "Status"]


@router.get("/export")
def export(tenant_id: str | None = None, db: Session = Depends(get_db), user: User = Depends(_ops)):
    """Every skill of the customer as an Excel sheet - the same columns the upload reads."""
    from openpyxl import Workbook

    tid = _tenant(user, tenant_id)
    if not tid:
        raise HTTPException(status_code=400, detail="Pick a customer.")
    groups = _groups(db, tid)
    wb = Workbook()
    ws = wb.active
    ws.title = "Fixed value skills"
    ws.append(HEADERS)
    for s in db.query(FixedValueSkill).filter(FixedValueSkill.tenant_id == tid).order_by(FixedValueSkill.created_at).all():
        g = groups.get(s.group_id)
        ws.append([g.name if g else "", s.direction, s.branch, s.client, TARGET_WORDS.get(s.target, s.target),
                   s.field_display or s.field, s.excel_sheet, s.excel_column, s.value, MODE_WORDS.get(s.mode, s.mode),
                   s.note, s.status])
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(buf, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                             headers={"Content-Disposition": 'attachment; filename="fixed-value-skills.xlsx"'})


@router.post("/import")
async def import_sheet(file: UploadFile = File(...), approve: bool = Form(False), tenant_id: str | None = Form(None),
                       db: Session = Depends(get_db), user: User = Depends(_any)) -> dict:
    """Many skills at once from the sheet /export gives. A row with the same levels and target as a
    skill already there changes that skill; any other row is a new one. approve=True makes them live
    at once (else drafts). Returns {created, changed, errors: [{row, error}]}."""
    from openpyxl import load_workbook

    tid = _tenant(user, tenant_id)
    if not tid:
        raise HTTPException(status_code=400, detail="Pick a customer.")
    try:
        wb = load_workbook(io.BytesIO(await file.read()), read_only=True, data_only=True)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=400, detail="That file is not an Excel workbook (.xlsx).") from e
    ws = wb.worksheets[0]
    rows = list(ws.iter_rows(values_only=True))
    if not rows:
        raise HTTPException(status_code=400, detail="The sheet is empty.")
    head = [fvs._key(h) for h in rows[0]]
    col = {h: head.index(fvs._key(h)) for h in HEADERS if fvs._key(h) in head}
    if fvs._key("Value") not in head:
        raise HTTPException(status_code=400, detail="The sheet needs the columns of the downloaded one (Value is missing).")
    groups = _groups(db, tid)
    by_name = {fvs._key(g.name): g for g in groups.values()}
    fields_of: dict = {}
    existing = db.query(FixedValueSkill).filter(FixedValueSkill.tenant_id == tid).all()
    created = changed = 0
    errors: list[dict] = []
    touched: list[FixedValueSkill] = []

    def cell(r, h):
        i = col.get(h)
        return "" if i is None or i >= len(r) or r[i] is None else str(r[i]).strip()

    for n, r in enumerate(rows[1:], start=2):
        if not any(v not in (None, "") for v in r):
            continue
        try:
            tname = cell(r, "Shipment Type (template)")
            g = by_name.get(fvs._key(tname)) if tname else None
            if tname and g is None:
                raise ValueError(f"no template called {tname!r}")
            goes = fvs._key(cell(r, "Goes to"))
            target = "excel" if goes.startswith("EXCEL") else "erp" if goes.startswith("ERP") else "field"
            field, display = "", ""
            if target == "erp":
                want = cell(r, "Field")
                if not g:
                    raise ValueError("an ERP-screen field needs its Shipment Type (template)")
                opts = fields_of.setdefault(("erp", g.id), fvs.erp_fields(db, g.id))
                hit = next((f for f in opts if fvs._key(want) in (fvs._key(f["field"]), fvs._key(f["display"]))), None)
                if hit is None:
                    raise ValueError(f"the ERP script of {g.name} fills no field {want!r} outside the Excel")
                field, display = hit["field"], hit["display"]
            if target == "field":
                want = cell(r, "Field")
                if not g:
                    raise ValueError("a Cargora field needs its Shipment Type (template)")
                opts = fields_of.setdefault(g.id, fvs.template_fields(db, g.id))
                hit = next((f for f in opts if fvs._key(want) in (fvs._key(f["field"]), fvs._key(f["display"]))), None)
                if hit is None:
                    raise ValueError(f"no field {want!r} on {g.name}")
                field, display = hit["field"], hit["display"]
            how = fvs._key(cell(r, "How"))
            data = fvs.clean({
                "direction": cell(r, "Import / Export").title(), "group_id": g.id if g else None,
                "branch": cell(r, "Branch"), "client": cell(r, "Client"), "target": target,
                "field": field, "field_display": display, "excel_sheet": cell(r, "Excel sheet"),
                "excel_column": cell(r, "Excel column"), "value": cell(r, "Value"),
                "mode": "if_empty" if "EMPTY" in how else "always", "note": cell(r, "Note")})
            _check(db, user, data, tid)
        except (ValueError, HTTPException) as e:
            errors.append({"row": n, "error": getattr(e, "detail", None) or str(e)})
            continue
        probe = FixedValueSkill(**data)
        same = next((s for s in existing if s.status != "stopped" and not s.conditions  # a sheet row has none
                     and fvs.target_key(s) == fvs.target_key(probe)
                     and (s.group_id, fvs._key(s.direction), fvs._key(s.branch), s.client_key)
                     == (probe.group_id, fvs._key(probe.direction), fvs._key(probe.branch), probe.client_key)), None)
        if same is not None:
            if fvs._key(same.value) == fvs._key(probe.value) and same.mode == probe.mode:
                continue
            before = fvs.snapshot(same)
            for k, v in data.items():
                setattr(same, k, v)
            if same.status == "live" or approve:
                _approve(db, same, user)
            fvs.record(db, same, "edited", user, before, "From the Excel upload")
            changed += 1
            touched.append(same)
        else:
            s = FixedValueSkill(tenant_id=tid, created_by_name=fvs._who(user), **data)
            db.add(s)
            db.flush()
            fvs.record(db, s, "created", user, note="From the Excel upload")
            if approve:
                _approve(db, s, user)
                fvs.record(db, s, "approved", user)
            existing.append(s)
            created += 1
            touched.append(s)
    db.flush()
    jobs = sum(fvs.refresh_open_jobs(db, s) for s in touched if s.status == "live")
    db.commit()
    return {"created": created, "changed": changed, "errors": errors, "jobs_updated": jobs}
