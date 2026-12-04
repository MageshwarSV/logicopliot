"""My Skills (2026-12-04) - a customer runs its own skills: see -> test -> approve -> apply.

For the customer's Tenant Admin, and only once the Cargora team has allowed it for that customer
(Tenant.skills_customer_access, switched in Skill Studio > Apply to jobs). Everything here is limited
to the user's own company:

  GET  /my-skills/allowed               for the menu: on for this company? skills waiting to be checked
  GET  /my-skills                       allowed?, the apply switches, the customer's skills (+ the
                                        Cargora skills for every customer, read-only)
  POST /my-skills/{id}/test             run one of its skills on its recent jobs (changes nothing)
  POST /my-skills/{id}/status           approve (tested first) / back to draft / retire / restore
  PUT  /my-skills/{id}/active           the skill's own on / off switch
  POST /my-skills/{id}/not-for-skills   this field is never a skill for this company (e.g. IGM Date)
  PUT  /my-skills/apply                 use approved skills on new jobs: on / off, per kind

Teaching, editing and deleting stay in Skill Studio (Cargora team). The same rules as Skill Studio
apply: a skill is tested before it is approved, applying changes only the ERP Excel (the job keeps
what was read, a value the operator corrected wins), and a skill that keeps disagreeing with the
ERP pauses itself (app/core/skill_apply.py)."""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.deps import get_db, require_role
from app.models.skill import Skill, SkillNote, SkillRule
from app.models.tenant import Tenant
from app.models.user import TENANT_ADMIN, User

router = APIRouter(prefix="/my-skills", tags=["my skills"])
_tenant_admin = require_role(TENANT_ADMIN)
logger = logging.getLogger(__name__)


def _tenant(db: Session, user: User) -> Tenant:
    t = db.get(Tenant, user.tenant_id) if user.tenant_id else None
    if t is None:
        raise HTTPException(status_code=403, detail="No company")
    return t


def _allowed(db: Session, user: User) -> Tenant:
    t = _tenant(db, user)
    if not t.skills_customer_access:
        raise HTTPException(status_code=403, detail="Skills are not switched on for your company yet - ask the Cargora team.")
    return t


def _own(db: Session, t: Tenant, rule_id: str) -> SkillRule:
    """One of this company's own skills (never another company's, never a Cargora skill for everyone)."""
    r = db.get(SkillRule, rule_id)
    if r is None or r.tenant_id != t.id:
        raise HTTPException(status_code=404, detail="No such skill")
    return r


def _view(db: Session, r: SkillRule, t: Tenant, *, use: dict, notes: dict) -> dict:
    from app.api.v1.skills import _example_view, _rule_out, _template_names
    from app.core import skill_apply

    own = r.tenant_id == t.id
    item = _rule_out(r, {s.id: s for s in db.query(Skill).all()}, {t.id: t.name}, _template_names(db))
    item["own"] = own
    item["use"] = use.get(r.id, {"right": 0, "wrong": 0, "waiting": 0, "applied": 0})
    item["customer_applying"] = bool(r.active and item["origin"] in skill_apply.allowed_kinds(t))
    n = notes.get(r.note_id or "") if own else None
    item["note"] = ({"source": n.source, "transcript": n.transcript, "english": n.english, "has_audio": False}
                    if n else None)
    item["example"] = _example_view(db, r) if own else None
    if not own:                                   # a Cargora skill for every customer: no other company's jobs
        item.update({"test_result": None, "example_job_id": None, "template_id": None, "template_name": ""})
    return item


def _rules(db: Session, t: Tenant) -> list[SkillRule]:
    return (db.query(SkillRule)
            .filter(((SkillRule.tenant_id == t.id))
                    | ((SkillRule.tenant_id.is_(None) | (SkillRule.tenant_id == "")) & (SkillRule.status == "approved")
                       & ((SkillRule.applies_in.is_(None)) | (SkillRule.applies_in == "cargora"))))
            .order_by(SkillRule.created_at.desc()).limit(500).all())


def _one(db: Session, r: SkillRule, t: Tenant) -> dict:
    from app.core import skill_apply

    notes = {n.id: n for n in db.query(SkillNote).filter(SkillNote.id == r.note_id).all()} if r.note_id else {}
    return _view(db, r, t, use=skill_apply.stats(db, [r.id]), notes=notes)


@router.get("/allowed")
def my_skills_allowed(db: Session = Depends(get_db), user: User = Depends(_tenant_admin)) -> dict:
    """For the menu: is the Skills page on for this company, and how many skills wait to be checked."""
    t = _tenant(db, user)
    if not t.skills_customer_access:
        return {"allowed": False, "to_check": 0}
    n = db.query(SkillRule).filter(SkillRule.tenant_id == t.id, SkillRule.status.in_(["draft", "paused"])).count()
    return {"allowed": True, "to_check": n}


@router.get("")
def my_skills(db: Session = Depends(get_db), user: User = Depends(_tenant_admin)) -> dict:
    """The company's skills with what the ERP's final data said about each (right / wrong), and the
    two apply switches. allowed=False (and nothing else) until the Cargora team switches it on."""
    from app.core import skill_apply

    t = _tenant(db, user)
    if not t.skills_customer_access:
        return {"allowed": False}
    rows = _rules(db, t)
    use = skill_apply.stats(db, [r.id for r in rows])
    notes = {n.id: n for n in db.query(SkillNote).filter(SkillNote.id.in_({r.note_id for r in rows if r.note_id})).all()}
    return {"allowed": True, "company": t.name,
            "apply": {"created": bool(t.skills_apply_enabled), "learned": bool(t.skills_apply_learned_enabled)},
            "watch": {"last": skill_apply.WATCH_LAST, "min_accuracy": skill_apply.SKILL_MIN_ACCURACY},
            "rules": [_view(db, r, t, use=use, notes=notes) for r in rows]}


@router.post("/{rule_id}/test")
def test_my_skill(rule_id: str, db: Session = Depends(get_db), user: User = Depends(_tenant_admin)) -> dict:
    """Run the skill on the company's recent jobs and keep the result on it. Changes no job."""
    from datetime import datetime, timezone

    from app.core import skill_library as sl
    from app.models.template_group import TemplateGroup

    t = _allowed(db, user)
    r = _own(db, t, rule_id)
    g = db.get(TemplateGroup, r.template_id) if r.template_id else None
    if g is not None and g.tenant_id != t.id:
        raise HTTPException(status_code=404, detail="No such skill")
    result = sl.test_rule(db, r)
    if result.get("testable"):
        r.tested_at = datetime.now(timezone.utc)
        r.test_result = result
        db.commit()
    return {"result": result, "rule": _one(db, r, t)}


class StatusIn(BaseModel):
    status: str        # approved | draft | retired


@router.post("/{rule_id}/status")
def my_skill_status(rule_id: str, payload: StatusIn, db: Session = Depends(get_db), user: User = Depends(_tenant_admin)) -> dict:
    """Approve (a testable skill is tested first), back to draft, retire, or restore (= draft)."""
    from app.core import skill_library as sl

    t = _allowed(db, user)
    r = _own(db, t, rule_id)
    if payload.status not in ("approved", "draft", "retired"):
        raise HTTPException(status_code=400, detail="Status must be approved, draft or retired.")
    if payload.status == "approved" and r.status != "approved" and sl.testable(r) == "" and r.tested_at is None:
        raise HTTPException(status_code=400, detail="Test the skill first, then approve it.")
    r.status = payload.status
    if r.status == "approved":
        r.approved_by_name = user.full_name or user.email
    db.commit()
    logger.info("my skills: %s -> %s by %s (%s)", r.id, r.status, user.email, t.name)
    return _one(db, r, t)


class ActiveIn(BaseModel):
    active: bool


@router.put("/{rule_id}/active")
def my_skill_active(rule_id: str, payload: ActiveIn, db: Session = Depends(get_db), user: User = Depends(_tenant_admin)) -> dict:
    t = _allowed(db, user)
    r = _own(db, t, rule_id)
    r.active = payload.active
    db.commit()
    logger.info("my skills: %s %s by %s (%s)", r.id, "ACTIVE" if r.active else "OFF", user.email, t.name)
    return {"id": r.id, "active": bool(r.active)}


class SkipIn(BaseModel):
    reason: str = ""


@router.post("/{rule_id}/not-for-skills")
def my_not_for_skills(rule_id: str, payload: SkipIn, db: Session = Depends(get_db), user: User = Depends(_tenant_admin)) -> dict:
    """This skill's field is never a skill for this company - its values belong to one shipment."""
    from app.api.v1.skills import SkipFieldIn, mark_not_for_skills

    t = _allowed(db, user)
    r = _own(db, t, rule_id)
    return mark_not_for_skills(SkipFieldIn(rule_id=r.id, scope="customer", reason=payload.reason), db=db, user=user)


class ApplyIn(BaseModel):
    kind: str          # created (taught by a person) | learned (Cargora-learned)
    enabled: bool


@router.put("/apply")
def my_apply(payload: ApplyIn, db: Session = Depends(get_db), user: User = Depends(_tenant_admin)) -> dict:
    """On: approved skills set values in this company's ERP Excel. Off: they are only checked."""
    t = _allowed(db, user)
    if payload.kind not in ("created", "learned"):
        raise HTTPException(status_code=400, detail="kind must be created or learned")
    col = "skills_apply_enabled" if payload.kind == "created" else "skills_apply_learned_enabled"
    setattr(t, col, payload.enabled)
    db.commit()
    logger.warning("my skills: %s skills apply %s for %s by %s", payload.kind, "ON" if payload.enabled else "OFF",
                   t.name, user.email)
    return {"created": bool(t.skills_apply_enabled), "learned": bool(t.skills_apply_learned_enabled)}
