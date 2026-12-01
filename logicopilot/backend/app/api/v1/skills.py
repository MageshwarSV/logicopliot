"""Skill Studio API (2026-12-01) - Super Admin only. Teach Cargora by voice or text and keep the
rules in the Skill Library. Capture and store only: nothing in the job pipeline reads them yet.
See app/core/skill_library.py.

  GET   /skills/library                 sets -> skills with rule counts (catalog filled on first use)
  GET   /skills/meta                    rule types, condition operators, standard fields, customers
  POST  /skills/teach/voice             audio file -> saved note + transcript
  POST  /skills/teach/understand        text (+ note) -> rule cards and questions (not saved)
  POST  /skills/rules                   save cards as DRAFT rules (creates proposed skills)
  GET   /skills/rules?skill_id=&status= rules, newest first
  PATCH /skills/rules/{id}              edit, approve or retire (never delete)
  GET   /skills/notes/{id}/audio        the original recording
"""
from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core import skill_library as sl
from app.core.deps import get_db, require_role
from app.models.skill import Skill, SkillNote, SkillRule, SkillSet
from app.models.tenant import Tenant
from app.models.user import SUPER_ADMIN, User

router = APIRouter(prefix="/skills", tags=["skill studio"])
_admin = require_role(SUPER_ADMIN)

MAX_AUDIO_BYTES = 25 * 1024 * 1024        # the transcription API's own limit
_EXT = {"audio/webm": ".webm", "audio/ogg": ".ogg", "audio/mp4": ".m4a", "audio/mpeg": ".mp3",
        "audio/wav": ".wav", "audio/x-wav": ".wav", "audio/x-m4a": ".m4a"}
STATUSES = ("draft", "approved", "retired")


def _rule_out(r: SkillRule, skills: dict[str, Skill], tenants: dict[str, str]) -> dict:
    sk = skills.get(r.skill_id)
    return {
        "id": r.id, "skill_id": r.skill_id, "skill_name": sk.name if sk else "", "note_id": r.note_id,
        "rule_type": r.rule_type, "title": r.title, "plain": r.plain, "when": r.when or [],
        "then": r.then or {}, "scope_kind": r.scope_kind, "tenant_id": r.tenant_id,
        "tenant_name": tenants.get(r.tenant_id or "", ""), "erp_name": r.erp_name,
        "applies_to": r.applies_to, "priority": r.priority, "status": r.status,
        "taught_by_name": r.taught_by_name, "approved_by_name": r.approved_by_name,
        "created_at": r.created_at.isoformat() if r.created_at else None,
    }


@router.get("/library")
def library(db: Session = Depends(get_db), _u: User = Depends(_admin)) -> dict:
    sl.ensure_catalog(db)
    counts: dict[str, dict[str, int]] = {}
    for skill_id, status, n in db.query(SkillRule.skill_id, SkillRule.status, func.count()).group_by(
            SkillRule.skill_id, SkillRule.status).all():
        counts.setdefault(skill_id, {})[status] = n
    skills_by_set: dict[str, list] = {}
    for sk in db.query(Skill).order_by(Skill.position, Skill.name).all():
        skills_by_set.setdefault(sk.set_id, []).append({
            "id": sk.id, "key": sk.key, "name": sk.name, "description": sk.description, "status": sk.status,
            "rules": counts.get(sk.id, {})})
    return {"sets": [{"id": s.id, "key": s.key, "name": s.name, "description": s.description,
                      "skills": skills_by_set.get(s.id, [])}
                     for s in db.query(SkillSet).order_by(SkillSet.position).all()]}


@router.get("/meta")
def meta(db: Session = Depends(get_db), _u: User = Depends(_admin)) -> dict:
    return {"rule_types": sl.RULE_TYPES, "ops": list(sl.CONDITION_OPS), "fields": sl.STANDARD_FIELDS,
            "customers": [{"id": t.id, "name": t.name}
                          for t in db.query(Tenant).order_by(Tenant.name).all()]}


@router.post("/teach/voice")
async def teach_voice(file: UploadFile = File(...), db: Session = Depends(get_db),
                      user: User = Depends(_admin)) -> dict:
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="The recording is empty. Record again.")
    if len(data) > MAX_AUDIO_BYTES:
        raise HTTPException(status_code=400, detail="The recording is longer than about 25 minutes' worth. Split it into shorter notes.")
    ctype = (file.content_type or "audio/webm").split(";")[0].strip()
    note = SkillNote(source="voice", taught_by_id=user.id, taught_by_name=user.full_name, audio_type=ctype)
    db.add(note)
    db.flush()
    path = sl.audio_folder() / f"{note.id}{_EXT.get(ctype, Path(file.filename or '').suffix or '.webm')}"
    path.write_bytes(data)
    note.audio_path = str(path)
    try:
        note.transcript = sl.transcribe(data, path.name, ctype)
    except Exception as exc:  # noqa: BLE001
        db.commit()       # keep the recording; the teacher can type what they said instead
        raise HTTPException(status_code=502, detail=f"Could not turn the recording into text ({exc}). "
                                                    "The recording is kept - type the note instead, or try again.")
    db.commit()
    return {"note_id": note.id, "transcript": note.transcript}


class UnderstandIn(BaseModel):
    text: str = Field(min_length=1, max_length=20000)
    note_id: str | None = None
    customer_id: str | None = None


@router.post("/teach/understand")
def teach_understand(payload: UnderstandIn, db: Session = Depends(get_db), user: User = Depends(_admin)) -> dict:
    customer = db.get(Tenant, payload.customer_id) if payload.customer_id else None
    try:
        out = sl.understand(db, payload.text, customer_name=customer.name if customer else None)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"The AI could not be reached ({exc}). Try again.")
    # Keep the note (typed notes get one here) with what was said and its English reading.
    note = db.get(SkillNote, payload.note_id) if payload.note_id else None
    if note is None:
        note = SkillNote(source="text", taught_by_id=user.id, taught_by_name=user.full_name)
        db.add(note)
    note.transcript = payload.text.strip()
    note.english = out["english"]
    db.commit()
    skills = {s.key: s for s in db.query(Skill).all()}
    for card in out["rules"]:
        sk = skills.get(card["skill_key"])
        card["skill_id"] = sk.id if sk else None
        card["skill_name"] = sk.name if sk else None
        if card["scope_kind"] == "customer" and customer is not None:
            card["tenant_id"] = customer.id
    return {**out, "note_id": note.id}


class Condition(BaseModel):
    field: str = ""
    op: str = "equals"
    value: str | int | float | list | None = None


class CardIn(BaseModel):
    skill_id: str | None = None
    proposed_skill: dict | None = None
    rule_type: str
    title: str = ""
    plain: str = ""
    when: list[Condition] = []
    then: dict = {}
    scope_kind: str = "universal"
    tenant_id: str | None = None
    erp_name: str | None = None
    applies_to: str = ""
    priority: int = 100


class SaveIn(BaseModel):
    note_id: str | None = None
    cards: list[CardIn] = Field(min_length=1)


def _check_scope(db: Session, scope_kind: str, tenant_id: str | None, erp_name: str | None) -> None:
    if scope_kind not in ("universal", "customer", "erp"):
        raise HTTPException(status_code=400, detail="Scope must be universal, customer or ERP.")
    if scope_kind == "customer" and (not tenant_id or db.get(Tenant, tenant_id) is None):
        raise HTTPException(status_code=400, detail="Pick the customer this rule belongs to.")
    if scope_kind == "erp" and not (erp_name or "").strip():
        raise HTTPException(status_code=400, detail="Name the ERP this rule is about (e.g. Live IMPEX).")


@router.post("/rules")
def save_rules(payload: SaveIn, db: Session = Depends(get_db), user: User = Depends(_admin)) -> dict:
    sl.ensure_catalog(db)
    sets = {s.key: s for s in db.query(SkillSet).all()}
    saved = []
    for c in payload.cards:
        if c.rule_type not in sl.RULE_TYPES:
            raise HTTPException(status_code=400, detail=f"Unknown rule type: {c.rule_type}")
        _check_scope(db, c.scope_kind, c.tenant_id, c.erp_name)
        skill = db.get(Skill, c.skill_id) if c.skill_id else None
        if skill is None:
            p = c.proposed_skill or {}
            name = str(p.get("name") or "").strip()
            sset = sets.get(str(p.get("set_key") or "")) or sets.get("exceptions")
            if not name or sset is None:
                raise HTTPException(status_code=400, detail="Pick the skill this rule belongs to.")
            # A note that fitted no skill: a PROPOSED skill, waiting for an admin.
            key = "proposed_" + "".join(ch if ch.isalnum() else "_" for ch in name.lower())[:60]
            skill = db.query(Skill).filter(Skill.key == key).first()
            if skill is None:
                skill = Skill(set_id=sset.id, key=key, name=name[:150], status="proposed",
                              description=str(p.get("description") or ""), position=999)
                db.add(skill)
                db.flush()
        rule = SkillRule(
            skill_id=skill.id, note_id=payload.note_id, rule_type=c.rule_type, title=c.title[:255],
            plain=c.plain, when=[w.model_dump() for w in c.when] if c.rule_type != "knowledge_note" else [],
            then=c.then if c.rule_type != "knowledge_note" else {}, scope_kind=c.scope_kind,
            tenant_id=c.tenant_id if c.scope_kind == "customer" else None,
            erp_name=((c.erp_name or "").strip() or None) if c.scope_kind == "erp" else None,
            applies_to=c.applies_to[:255], priority=c.priority, status="draft",
            taught_by_id=user.id, taught_by_name=user.full_name)
        if payload.note_id:
            note = db.get(SkillNote, payload.note_id)
            if note is not None and note.taught_by_name:
                rule.taught_by_name = note.taught_by_name
        db.add(rule)
        saved.append(rule)
    db.commit()
    skills = {s.id: s for s in db.query(Skill).all()}
    tenants = {t.id: t.name for t in db.query(Tenant).all()}
    return {"rules": [_rule_out(r, skills, tenants) for r in saved]}


@router.get("/rules")
def list_rules(skill_id: str | None = None, status: str | None = None, db: Session = Depends(get_db),
               _u: User = Depends(_admin)) -> dict:
    q = db.query(SkillRule)
    if skill_id:
        q = q.filter(SkillRule.skill_id == skill_id)
    if status:
        q = q.filter(SkillRule.status == status)
    rows = q.order_by(SkillRule.priority, SkillRule.created_at.desc()).limit(500).all()
    skills = {s.id: s for s in db.query(Skill).all()}
    tenants = {t.id: t.name for t in db.query(Tenant).all()}
    notes = {n.id: n for n in db.query(SkillNote).filter(SkillNote.id.in_({r.note_id for r in rows if r.note_id})).all()}
    out = []
    for r in rows:
        item = _rule_out(r, skills, tenants)
        n = notes.get(r.note_id or "")
        item["note"] = ({"source": n.source, "transcript": n.transcript, "english": n.english,
                         "has_audio": bool(n.audio_path)} if n else None)
        out.append(item)
    return {"rules": out}


class RulePatch(BaseModel):
    title: str | None = None
    plain: str | None = None
    when: list[Condition] | None = None
    then: dict | None = None
    scope_kind: str | None = None
    tenant_id: str | None = None
    erp_name: str | None = None
    applies_to: str | None = None
    priority: int | None = None
    skill_id: str | None = None
    status: str | None = None


@router.patch("/rules/{rule_id}")
def patch_rule(rule_id: str, payload: RulePatch, db: Session = Depends(get_db), user: User = Depends(_admin)) -> dict:
    r = db.get(SkillRule, rule_id)
    if r is None:
        raise HTTPException(status_code=404, detail="No such rule")
    data = payload.model_dump(exclude_unset=True)
    if "status" in data:
        if data["status"] not in STATUSES:
            raise HTTPException(status_code=400, detail="Status must be draft, approved or retired.")
        r.status = data.pop("status")
        if r.status == "approved":
            r.approved_by_name = user.full_name
    if "skill_id" in data:
        if db.get(Skill, data["skill_id"]) is None:
            raise HTTPException(status_code=400, detail="No such skill")
        r.skill_id = data.pop("skill_id")
    if "when" in data:
        data["when"] = [w.model_dump() for w in payload.when or []]
    scope = data.get("scope_kind", r.scope_kind)
    tenant = data.get("tenant_id", r.tenant_id)
    erp = data.get("erp_name", r.erp_name)
    _check_scope(db, scope, tenant, erp)
    for k, v in data.items():
        setattr(r, k, v)
    r.tenant_id = tenant if scope == "customer" else None
    r.erp_name = erp if scope == "erp" else None
    db.commit()
    skills = {s.id: s for s in db.query(Skill).all()}
    tenants = {t.id: t.name for t in db.query(Tenant).all()}
    return _rule_out(r, skills, tenants)


@router.get("/notes/{note_id}/audio")
def note_audio(note_id: str, db: Session = Depends(get_db), _u: User = Depends(_admin)) -> FileResponse:
    n = db.get(SkillNote, note_id)
    if n is None or not n.audio_path or not Path(n.audio_path).is_file():
        raise HTTPException(status_code=404, detail="No recording for this note")
    return FileResponse(n.audio_path, media_type=n.audio_type or "audio/webm")
