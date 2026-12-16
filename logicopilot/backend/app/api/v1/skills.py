"""Skill Studio API (2026-12-01) - Super Admin only. Teach Cargora by voice or text and keep the
rules in the Skill Library. Capture and store only: nothing in the job pipeline reads them yet.
See app/core/skill_library.py.

  GET   /skills/library                 sets -> skills with rule counts (catalog filled on first use)
  GET   /skills/meta                    rule types, condition operators, standard fields, customers
  POST  /skills/teach/voice             audio file -> saved note + transcript
  POST  /skills/teach/translate         what was said (Tamil / Hindi / mixed) -> English
  POST  /skills/teach/understand        English text (+ original, note) -> rule cards and questions
  POST  /skills/rules                   save cards as DRAFT rules (creates proposed skills)
  GET   /skills/rules?skill_id=&status= rules, newest first
  PATCH /skills/rules/{id}              edit, approve or retire (never delete)
  GET   /skills/notes/{id}/audio        the original recording
  GET   /skills/parties?customer_id=&q=&template_id=  importer names (import: the importer dump, India)
  GET   /skills/job-fields?customer_id=&stream=  the fields on that customer's job screen
  GET   /skills/jobs?customer_id=&q=    jobs to link as a rule's example
  GET   /skills/templates?customer_id=  the customer's templates
  GET   /skills/templates/{id}          one template's set-up: pages and fields, ERP screens
  POST  /skills/rules/{id}/test         run the rule on the template's recent jobs (changes nothing)
  GET   /skills/apply                   customers: apply switch, approved skills, preview numbers
  PUT   /skills/apply/{tenant_id}       apply created / Cargora-learned skills on / off for one customer,
                                        or (kind=customer) let its Tenant Admin run its own skills (My Skills)
  POST  /skills/apply/all-off           switch applying off for every customer
  PUT   /skills/learning                the nightly learning run on / off
  POST  /skills/learning/run-now        ask the ERP server for one learning run now (a test)
  PUT   /skills/rules/{id}/active       one skill's own Active / Off switch
  DELETE /skills/rules/{id}             delete a skill (and its per-job checks)
  PUT   /skills/learning/schedule       hours, how often, jobs per run, streams (+ days after sending)
  GET   /skills/not-for-skills          fields learning never makes a skill of (IGM Date, ...)
  POST  /skills/not-for-skills          mark one (from a skill card); its waiting learned drafts retire
  DELETE /skills/not-for-skills/{id}    learning may suggest that field again
  GET   /skills/requests?status=        customers' requests (My Skills) waiting for the SaaS Admin
  POST  /skills/requests/{id}/decide    the SaaS Admin's final yes / no on one
  POST  /skills/rules/{id}/proposal     a paused skill's proposed fix: use it / dismiss it
  POST  /skills/rules/{id}/propose      work out a fix for a paused skill now
  GET/PUT /skills/mail                  the mailbox Skills notices are sent from (password never shown)
  POST  /skills/mail/test               send a test mail to yourself
"""
from __future__ import annotations
from app.core.party_master import owner_filter_any

from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core import skill_library as sl
from app.core.config import get_settings
from app.core import skill_scope
from app.core.deps import get_db, require_role
from app.models.skill import Skill, SkillNote, SkillRule, SkillSet
from app.models.tenant import Tenant
from app.models.user import SUPER_ADMIN, User

router = APIRouter(prefix="/skills", tags=["skill studio"])
_admin = require_role(SUPER_ADMIN)

MAX_AUDIO_BYTES = 25 * 1024 * 1024        # the transcription API's own limit
_EXT = {"audio/webm": ".webm", "audio/ogg": ".ogg", "audio/mp4": ".m4a", "audio/mpeg": ".mp3",
        "audio/wav": ".wav", "audio/x-wav": ".wav", "audio/x-m4a": ".m4a"}
STATUSES = ("draft", "approved", "paused", "retired")


def _origin(r: SkillRule) -> str:
    from app.core.skill_apply import origin

    return origin(r)


def _rule_out(r: SkillRule, skills: dict[str, Skill], tenants: dict[str, str],
              templates: dict[str, str] | None = None) -> dict:
    sk = skills.get(r.skill_id)
    return {
        "id": r.id, "skill_id": r.skill_id, "skill_name": sk.name if sk else "", "note_id": r.note_id,
        "rule_type": r.rule_type, "title": r.title, "plain": r.plain, "when": r.when or [],
        "then": r.then or {}, "scope_kind": r.scope_kind, "tenant_id": r.tenant_id,
        "tenant_name": tenants.get(r.tenant_id or "", ""), "erp_name": r.erp_name,
        "applies_in": r.applies_in or "cargora", "stream": r.stream or "", "party_name": r.party_name or "",
        "direction": r.direction or "", "mode": r.mode or "", "level": skill_scope.level(r),
        "origin": _origin(r),
        "specificity": skill_scope.specificity(r),
        "job_field": r.job_field or "", "job_field_display": r.job_field_display or "",
        "example_job_id": r.example_job_id, "template_id": r.template_id,
        "template_name": (templates or {}).get(r.template_id or "", ""), "page_key": r.page_key or "",
        "page_name": r.page_name or "", "erp_screen": r.erp_screen or "",
        "tested_at": r.tested_at.isoformat() if r.tested_at else None, "test_result": r.test_result,
        "testable": sl.testable(r) == "", "untestable_reason": sl.testable(r),
        "applies_to": r.applies_to, "priority": r.priority, "status": r.status, "active": bool(r.active),
        "proposal": r.proposal if (r.proposal or {}).get("status") == "open" else None,
        "simple": ({k: v for k, v in r.simple_text.items() if k != "src"} if r.simple_text else None),
        "taught_by_name": r.taught_by_name, "approved_by_name": r.approved_by_name,
        "created_at": r.created_at.isoformat() if r.created_at else None,
        "updated_at": r.updated_at.isoformat() if r.updated_at else None,
    }


@router.get("/builtin")
def list_builtin(db: Session = Depends(get_db), _u: User = Depends(_admin)) -> dict:
    """The business rules Cargora already follows (template settings and code), shown as
    read-only "Built-in" skills. Built on the fly - never stored, never applied by skill_apply
    (app/core/builtin_skills.py). A failure here only empties this list."""
    from app.core import builtin_skills

    from app.core import skill_text

    sl.ensure_catalog(db)
    try:
        rules = builtin_skills.all_builtin(db)
        texts = skill_text.builtin_texts(db)
        for b in rules:
            st = texts.get(b["id"])
            b["simple"] = {k: v for k, v in st.items() if k != "src"} if st else None
        skill_text.kick()
        return {"rules": rules}
    except Exception as exc:  # noqa: BLE001 - never break Skill Studio for a read-only list
        import logging

        logging.getLogger(__name__).exception("built-in skills")
        return {"rules": [], "error": f"{type(exc).__name__}: {str(exc)[:200]}"}


@router.get("/library")
def library(db: Session = Depends(get_db), _u: User = Depends(_admin)) -> dict:
    sl.ensure_catalog(db)
    counts: dict[str, dict[str, int]] = {}
    for skill_id, status, n in db.query(SkillRule.skill_id, SkillRule.status, func.count()).group_by(
            SkillRule.skill_id, SkillRule.status).all():
        counts.setdefault(skill_id, {})[status] = n
    try:                                    # read-only built-in skills, counted apart ("builtin")
        from app.core import builtin_skills

        for b in builtin_skills.all_builtin(db):
            if b["skill_id"]:
                c = counts.setdefault(b["skill_id"], {})
                c["builtin"] = c.get("builtin", 0) + 1
    except Exception:  # noqa: BLE001 - the library still shows its own skills
        db.rollback()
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
    from app.core.modes import MODES

    return {"rule_types": sl.RULE_TYPES, "ops": list(sl.CONDITION_OPS), "fields": sl.STANDARD_FIELDS,
            "streams": MODES,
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
    # The English window: rules are always built from English, whatever language was spoken.
    english, language = "", ""
    try:
        t = sl.translate(note.transcript)
        english, language = t["english"], t["language"]
    except Exception:  # noqa: BLE001
        pass          # the screen asks again (translate) or the teacher types the English
    note.english = english
    db.commit()
    return {"note_id": note.id, "transcript": note.transcript, "english": english, "language": language}


class TranslateIn(BaseModel):
    text: str = Field(min_length=1, max_length=20000)


@router.post("/teach/translate")
def teach_translate(payload: TranslateIn, _u: User = Depends(_admin)) -> dict:
    try:
        return sl.translate(payload.text)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"The AI could not be reached ({exc}). Try again.")


class UnderstandIn(BaseModel):
    text: str = Field(min_length=1, max_length=20000)        # the English the rules are built from
    original: str | None = Field(default=None, max_length=20000)  # what was said, any language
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
    original = (payload.original or "").strip()
    note.transcript = original or payload.text.strip()
    # The English the teacher checked in the English window is what the rules were built from.
    note.english = payload.text.strip() if original and original != payload.text.strip() else out["english"]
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
    applies_in: str = "cargora"
    erp_name: str | None = None
    stream: str = ""
    party_name: str = ""
    job_field: str = ""
    job_field_display: str = ""
    example_job_id: str | None = None
    template_id: str | None = None
    page_key: str = ""
    page_name: str = ""
    erp_screen: str = ""
    priority: int = 100


class SaveIn(BaseModel):
    note_id: str | None = None
    cards: list[CardIn] = Field(min_length=1)


def _scope(db: Session, scope_kind: str, tenant_id: str | None, applies_in: str, erp_name: str | None,
           stream: str, party_name: str) -> dict:
    """The four answers on a card, checked: in Cargora or the ERP (any ERP or a named one),
    every customer or one, every stream or one, every importer / party or one."""
    from app.core.modes import MODES

    if scope_kind not in ("universal", "customer", "erp"):
        raise HTTPException(status_code=400, detail="Customer must be all customers or one customer.")
    if scope_kind == "customer" and (not tenant_id or db.get(Tenant, tenant_id) is None):
        raise HTTPException(status_code=400, detail="Pick the customer this skill is for.")
    if applies_in not in ("cargora", "erp"):
        raise HTTPException(status_code=400, detail="Applies in must be Cargora or the ERP.")
    stream = (stream or "").strip()
    if stream and stream not in MODES:
        raise HTTPException(status_code=400, detail=f"Unknown shipment type: {stream}")
    customer = scope_kind == "customer"
    return {"scope_kind": "customer" if customer else "universal",
            "tenant_id": tenant_id if customer else None, "applies_in": applies_in,
            "erp_name": ((erp_name or "").strip() or None) if applies_in == "erp" else None,
            "stream": stream, "party_name": (party_name or "").strip()[:255]}


def _example(db: Session, where: dict, job_field: str, job_field_display: str, example_job_id: str | None) -> dict:
    """The job-screen field (Cargora rules only) and the example job (must be the rule's customer's)."""
    from app.models.job import Job

    out = {"job_field": "", "job_field_display": "", "example_job_id": None}
    if where["applies_in"] == "cargora":
        out["job_field"] = (job_field or "").strip()[:100]
        out["job_field_display"] = (job_field_display or "").strip()[:255] if out["job_field"] else ""
    if example_job_id:
        job = db.get(Job, example_job_id)
        if job is None or (where["tenant_id"] and job.tenant_id != where["tenant_id"]):
            raise HTTPException(status_code=400, detail="The example job must be one of this customer's jobs.")
        out["example_job_id"] = job.id
    return out


def _target(db: Session, where: dict, template_id: str | None, page_key: str, page_name: str,
            erp_screen: str) -> dict:
    """The template (one of the rule's customer's), then the job-screen page (Cargora) or the
    ERP screen (ERP). A template sets the stream to its own mode."""
    from app.models.template_group import TemplateGroup

    out = {"template_id": None, "page_key": "", "page_name": "", "erp_screen": ""}
    if not template_id:
        if where["applies_in"] == "erp":
            out["erp_screen"] = (erp_screen or "").strip()[:255]
        return out
    grp = db.get(TemplateGroup, template_id)
    if grp is None or not where["tenant_id"] or grp.tenant_id != where["tenant_id"]:
        raise HTTPException(status_code=400, detail="The template must be one of this customer's templates.")
    out["template_id"] = grp.id
    if grp.mode:
        out["stream"] = grp.mode
    if where["applies_in"] == "cargora":
        out["page_key"] = (page_key or "").strip()[:64]
        out["page_name"] = (page_name or "").strip()[:255] if out["page_key"] else ""
    else:
        out["erp_screen"] = (erp_screen or "").strip()[:255]
    return out


def _template_names(db: Session) -> dict[str, str]:
    from app.models.template_group import TemplateGroup

    return {g.id: g.name for g in db.query(TemplateGroup.id, TemplateGroup.name).all()}


@router.post("/rules")
def save_rules(payload: SaveIn, db: Session = Depends(get_db), user: User = Depends(_admin)) -> dict:
    sl.ensure_catalog(db)
    sets = {s.key: s for s in db.query(SkillSet).all()}
    saved = []
    for c in payload.cards:
        if c.rule_type not in sl.RULE_TYPES:
            raise HTTPException(status_code=400, detail=f"Unknown skill type: {c.rule_type}")
        where = _scope(db, c.scope_kind, c.tenant_id, c.applies_in, c.erp_name, c.stream, c.party_name)
        where.update(_example(db, where, c.job_field, c.job_field_display, c.example_job_id))
        where.update(_target(db, where, c.template_id, c.page_key, c.page_name, c.erp_screen))
        skill = db.get(Skill, c.skill_id) if c.skill_id else None
        if skill is None:
            p = c.proposed_skill or {}
            name = str(p.get("name") or "").strip()
            sset = sets.get(str(p.get("set_key") or "")) or sets.get("exceptions")
            if not name or sset is None:
                raise HTTPException(status_code=400, detail="Pick the skill area this skill belongs to.")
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
            then=c.then if c.rule_type != "knowledge_note" else {}, **where,
            priority=c.priority, status="draft",
            taught_by_id=user.id, taught_by_name=user.full_name)
        if payload.note_id:
            note = db.get(SkillNote, payload.note_id)
            if note is not None and note.taught_by_name:
                rule.taught_by_name = note.taught_by_name
        db.add(rule)
        saved.append(rule)
    db.commit()
    from app.core import skill_text as _st

    _st.kick()
    skills = {s.id: s for s in db.query(Skill).all()}
    tenants = {t.id: t.name for t in db.query(Tenant).all()}
    templates = _template_names(db)
    return {"rules": [_rule_out(r, skills, tenants, templates) for r in saved]}


@router.get("/rules")
def list_rules(skill_id: str | None = None, status: str | None = None, db: Session = Depends(get_db),
               _u: User = Depends(_admin)) -> dict:
    q = db.query(SkillRule)
    if skill_id:
        q = q.filter(SkillRule.skill_id == skill_id)
    if status:
        q = q.filter(SkillRule.status == status)
    rows = q.order_by(SkillRule.priority, SkillRule.created_at.desc()).limit(500).all()
    from app.core import skill_text

    skill_text.kick()                      # wording for new / changed skills, in the background
    return {"rules": _items(db, rows)}


@router.get("/rules/{rule_id}")
def get_rule(rule_id: str, db: Session = Depends(get_db), _u: User = Depends(_admin)) -> dict:
    """One skill, as on the list - for the skill's own page (opened in a new tab)."""
    r = db.get(SkillRule, rule_id)
    if r is None:
        raise HTTPException(status_code=404, detail="No such skill")
    return _items(db, [r])[0]


class WordingIn(BaseModel):
    title: str
    what: str = ""
    why: str = ""


@router.put("/rules/{rule_id}/wording")
def edit_wording(rule_id: str, payload: WordingIn, db: Session = Depends(get_db), user: User = Depends(_admin)) -> dict:
    """The admin's own heading and explanation (display only - the skill itself does not change)."""
    from app.core import skill_text

    r = db.get(SkillRule, rule_id)
    if r is None:
        raise HTTPException(status_code=404, detail="No such skill")
    if not payload.title.strip():
        raise HTTPException(status_code=400, detail="Give the skill a heading.")
    skill_text.edit(db, r, title=payload.title, what=payload.what, why=payload.why, by=user.full_name or user.email)
    return _items(db, [r])[0]


@router.post("/rules/{rule_id}/wording/ai")
def rewrite_wording(rule_id: str, db: Session = Depends(get_db), _u: User = Depends(_admin)) -> dict:
    """Ask the AI again now (replaces an admin's wording too). The skill keeps its wording if it fails."""
    from app.core import skill_text

    r = db.get(SkillRule, rule_id)
    if r is None:
        raise HTTPException(status_code=404, detail="No such skill")
    if skill_text.write(db, r) is None:
        raise HTTPException(status_code=502, detail="The AI could not write a clear heading for this skill - it keeps its current one.")
    return _items(db, [r])[0]


class BuiltinWordingIn(WordingIn):
    id: str


def _builtin(db: Session, bid: str) -> dict:
    from app.core import builtin_skills

    item = next((b for b in builtin_skills.all_builtin(db) if b["id"] == bid), None)
    if item is None:
        raise HTTPException(status_code=404, detail="No such built-in skill")
    return item


@router.put("/builtin/wording")
def edit_builtin_wording(payload: BuiltinWordingIn, db: Session = Depends(get_db), user: User = Depends(_admin)) -> dict:
    """The admin's own heading and explanation for a built-in skill (display only)."""
    from app.core import skill_text

    if not payload.title.strip():
        raise HTTPException(status_code=400, detail="Give the skill a heading.")
    st = skill_text.edit_builtin(db, _builtin(db, payload.id), title=payload.title, what=payload.what, why=payload.why,
                                 by=user.full_name or user.email)
    return {k: v for k, v in st.items() if k != "src"}


class BuiltinIdIn(BaseModel):
    id: str


@router.post("/builtin/wording/ai")
def rewrite_builtin_wording(payload: BuiltinIdIn, db: Session = Depends(get_db), _u: User = Depends(_admin)) -> dict:
    from app.core import skill_text

    st = skill_text.write_builtin(db, _builtin(db, payload.id))
    if st is None:
        raise HTTPException(status_code=502, detail="The AI could not write a clear heading for this skill - it keeps its current one.")
    return {k: v for k, v in st.items() if k != "src"}


def _items(db: Session, rows: list[SkillRule]) -> list[dict]:
    skills = {s.id: s for s in db.query(Skill).all()}
    tenants = {t.id: t.name for t in db.query(Tenant).all()}
    templates = _template_names(db)
    notes = {n.id: n for n in db.query(SkillNote).filter(SkillNote.id.in_({r.note_id for r in rows if r.note_id})).all()}
    from app.core import skill_apply

    use = skill_apply.stats(db, [r.id for r in rows])
    applying = {t.id: skill_apply.allowed_kinds(t) for t in db.query(Tenant).filter(
        (Tenant.skills_apply_enabled.is_(True)) | (Tenant.skills_apply_learned_enabled.is_(True)))}
    out = []
    for r in rows:
        item = _rule_out(r, skills, tenants, templates)
        item["use"] = use.get(r.id, {"right": 0, "wrong": 0, "waiting": 0, "applied": 0})
        item["customer_applying"] = bool(r.active and r.tenant_id and item["origin"] in applying.get(r.tenant_id, set()))
        n = notes.get(r.note_id or "")
        item["note"] = ({"source": n.source, "transcript": n.transcript, "english": n.english,
                         "has_audio": bool(n.audio_path)} if n else None)
        item["example"] = _example_view(db, r)
        out.append(item)
    return out


def _example_view(db: Session, r: SkillRule) -> dict | None:
    """The example job's reference and what the rule's job field holds on it today."""
    from app.models.job import Job, JobFieldValue

    if not r.example_job_id:
        return None
    job = db.get(Job, r.example_job_id)
    if job is None:
        return None
    value = None
    if r.job_field:
        fv = db.query(JobFieldValue).filter(JobFieldValue.job_id == job.id, JobFieldValue.label_name == r.job_field,
                                            JobFieldValue.row_index.is_(None)).first()
        value = fv.value if fv is not None else None
    return {"job_id": job.id, "reference": job.reference, "value": value}


class RulePatch(BaseModel):
    rule_type: str | None = None
    title: str | None = None
    plain: str | None = None
    when: list[Condition] | None = None
    then: dict | None = None
    scope_kind: str | None = None
    tenant_id: str | None = None
    applies_in: str | None = None
    erp_name: str | None = None
    stream: str | None = None
    party_name: str | None = None
    job_field: str | None = None
    job_field_display: str | None = None
    example_job_id: str | None = None
    template_id: str | None = None
    page_key: str | None = None
    page_name: str | None = None
    erp_screen: str | None = None
    priority: int | None = None
    skill_id: str | None = None
    status: str | None = None


class ActiveIn(BaseModel):
    active: bool


@router.put("/rules/{rule_id}/active")
def rule_active(rule_id: str, payload: ActiveIn, db: Session = Depends(get_db), user: User = Depends(_admin)) -> dict:
    """The skill's own switch. Off: neither applied nor checked on jobs, whatever its status and the
    customer's switches. Status, test and history are kept."""
    import logging

    r = db.get(SkillRule, rule_id)
    if r is None:
        raise HTTPException(status_code=404, detail="No such skill")
    r.active = payload.active
    db.commit()
    logging.getLogger(__name__).info("skill %s %s by %s", r.id, "ACTIVE" if r.active else "OFF", user.email)
    return {"id": r.id, "active": bool(r.active)}


@router.delete("/rules/{rule_id}")
def delete_rule(rule_id: str, db: Session = Depends(get_db), user: User = Depends(_admin)) -> dict:
    """Delete a skill, with its per-job checks. Values it already put in an ERP Excel stay where they
    are (the job keeps what was read). A deleted Cargora-learned skill can be suggested again if the
    ERP corrections keep repeating - retire it to keep it out for good. The teaching note stays."""
    import logging

    from app.models.skill import SkillJobCheck

    r = db.get(SkillRule, rule_id)
    if r is None:
        raise HTTPException(status_code=404, detail="No such skill")
    applied = db.query(SkillJobCheck).filter(SkillJobCheck.rule_id == r.id, SkillJobCheck.applied.is_(True)).count()
    checks = db.query(SkillJobCheck).filter(SkillJobCheck.rule_id == r.id).delete(synchronize_session=False)
    title = r.title
    db.delete(r)
    db.commit()
    logging.getLogger(__name__).info("skill %s (%s) DELETED by %s - %d checks, applied on %d jobs",
                                     rule_id, title, user.email, checks, applied)
    return {"deleted": rule_id, "checks": checks, "applied_jobs": applied}


@router.patch("/rules/{rule_id}")
def patch_rule(rule_id: str, payload: RulePatch, db: Session = Depends(get_db), user: User = Depends(_admin)) -> dict:
    r = db.get(SkillRule, rule_id)
    if r is None:
        raise HTTPException(status_code=404, detail="No such skill")
    data = payload.model_dump(exclude_unset=True)
    if "rule_type" in data and data["rule_type"] not in sl.RULE_TYPES:
        raise HTTPException(status_code=400, detail=f"Unknown skill type: {data['rule_type']}")
    # Anything but a status change makes the last test out of date - the skill is tested again.
    if set(data) - {"status"}:
        r.tested_at = None
        r.test_result = None
    if "status" in data:
        if data["status"] not in STATUSES:
            raise HTTPException(status_code=400, detail="Status must be draft, approved, paused or retired.")
        if data["status"] == "approved" and r.status != "approved" and sl.testable(r) == "" and r.tested_at is None:
            raise HTTPException(status_code=400, detail="Test the skill first, then approve it.")
        r.status = data.pop("status")
        if r.status == "approved":
            r.approved_by_name = user.full_name
            from datetime import datetime, timezone

            from app.models.skill import SkillRequest

            for x in db.query(SkillRequest).filter(SkillRequest.rule_id == r.id, SkillRequest.kind == "approve",
                                                   SkillRequest.status == "pending").all():
                x.status, x.decided_by_name, x.decided_at = "approved", user.full_name or "", datetime.now(timezone.utc)
                x.answer = "Approved in Skill Studio."
    if "skill_id" in data:
        if db.get(Skill, data["skill_id"]) is None:
            raise HTTPException(status_code=400, detail="No such skill")
        r.skill_id = data.pop("skill_id")
    if "when" in data:
        data["when"] = [w.model_dump() for w in payload.when or []]
    where = _scope(db, data.pop("scope_kind", r.scope_kind), data.pop("tenant_id", r.tenant_id),
                   data.pop("applies_in", r.applies_in or "cargora"), data.pop("erp_name", r.erp_name),
                   data.pop("stream", r.stream or ""), data.pop("party_name", r.party_name or ""))
    where.update(_example(db, where, data.pop("job_field", r.job_field or ""),
                          data.pop("job_field_display", r.job_field_display or ""),
                          data.pop("example_job_id", r.example_job_id)))
    where.update(_target(db, where, data.pop("template_id", r.template_id), data.pop("page_key", r.page_key or ""),
                         data.pop("page_name", r.page_name or ""), data.pop("erp_screen", r.erp_screen or "")))
    for k, v in {**data, **where}.items():
        setattr(r, k, v)
    db.commit()
    from app.core import skill_text as _st

    _st.kick()
    skills = {s.id: s for s in db.query(Skill).all()}
    tenants = {t.id: t.name for t in db.query(Tenant).all()}
    templates = _template_names(db)
    return _rule_out(r, skills, tenants, templates)


@router.get("/notes/{note_id}/audio")
def note_audio(note_id: str, db: Session = Depends(get_db), _u: User = Depends(_admin)) -> FileResponse:
    n = db.get(SkillNote, note_id)
    if n is None or not n.audio_path or not Path(n.audio_path).is_file():
        raise HTTPException(status_code=404, detail="No recording for this note")
    return FileResponse(n.audio_path, media_type=n.audio_type or "audio/webm")


@router.get("/parties")
def parties(customer_id: str | None = None, q: str = "", template_id: str | None = None,
            db: Session = Depends(get_db), _u: User = Depends(_admin)) -> dict:
    """Importer names, names starting with the typed text first.

    For an IMPORT template: the importer dump the job screen uses (ERP Master Data - Importer, the
    ERP Branch Address table) - Indian importers only, and only those with a GSTIN when the template
    has the GSTIN rule on (importer_gstin.py) - so the list matches what an operator can pick.
    Otherwise: the customer's importer name list (behind ERP Consignee Name)."""
    from app.models.custom_field import CustomField
    from app.models.custom_field_reference import CustomFieldReferenceValue as Ref
    from app.models.template_group import TemplateGroup

    term = q.strip()
    if len(term) < 2:
        return {"names": []}
    grp = db.get(TemplateGroup, template_id) if template_id else None
    if grp is not None and "import" in (grp.mode or "").lower():
        from app.core.importer_gstin import ADDRESS_LABEL, GSTIN_COUNTRY, _has_gstin

        addr_ids = [c.id for c in db.query(CustomField).filter(CustomField.group_id == grp.id).all()
                    if (c.label_name or "").strip().lower() == ADDRESS_LABEL]
        if addr_ids:
            like = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            qy = db.query(Ref.match_value_1).filter(*owner_filter_any(db, addr_ids), Ref.is_active.is_(True),
                                                    Ref.match_value_3 == GSTIN_COUNTRY,
                                                    Ref.match_value_1.ilike(f"%{like}%", escape="\\"))
            if getattr(grp, "importer_requires_gstin", False):
                qy = qy.filter(_has_gstin())
            names = sorted({(v or "").strip() for (v,) in qy.distinct().limit(300).all() if (v or "").strip()},
                           key=lambda n: (not n.upper().startswith(term.upper()), n.upper()))
            return {"names": names[:25], "source": "importer dump (India)"}
    groups = db.query(TemplateGroup.id)
    if customer_id:
        groups = groups.filter(TemplateGroup.tenant_id == customer_id)
    group_ids = [g for (g,) in groups.all()]
    field_ids = [c.id for c in db.query(CustomField).filter(CustomField.group_id.in_(group_ids))
                 .all() if (c.label_name or "").strip().lower() == "erp consignee name"]
    if not field_ids:
        return {"names": []}
    like = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    rows = (db.query(Ref.resolved_value).filter(*owner_filter_any(db, field_ids), Ref.is_active.is_(True),
                                                Ref.resolved_value.ilike(f"%{like}%", escape="\\"))
            .distinct().limit(200).all())
    names = sorted({(v or "").strip() for (v,) in rows if (v or "").strip()},
                   key=lambda n: (not n.upper().startswith(term.upper()), n.upper()))
    return {"names": names[:25]}


@router.get("/job-fields")
def job_fields(customer_id: str, stream: str = "", db: Session = Depends(get_db), _u: User = Depends(_admin)) -> dict:
    """The fields on the customer's job screen (its templates, one stream or all), named as the
    screen names them (display_label, else the label)."""
    from app.models.custom_field import CustomField
    from app.models.field_mark import FieldMark
    from app.models.template_document import TemplateDocument
    from app.models.template_group import TemplateGroup

    gq = db.query(TemplateGroup).filter(TemplateGroup.tenant_id == customer_id)
    if stream:
        gq = gq.filter(TemplateGroup.mode == stream)
    groups = {g.id: g for g in gq.all()}
    if not groups:
        return {"fields": []}
    seen: dict[str, dict] = {}
    docs = {d.id: d for d in db.query(TemplateDocument).filter(TemplateDocument.group_id.in_(list(groups))).all()}
    for m in db.query(FieldMark).filter(FieldMark.document_id.in_(list(docs))).all():
        d = docs.get(m.document_id)
        seen.setdefault(m.label_name, {"label": m.label_name, "display": (m.display_label or "").strip() or m.label_name,
                                       "where": d.name if d else ""})
    for c in db.query(CustomField).filter(CustomField.group_id.in_(list(groups))).all():
        seen.setdefault(c.label_name, {"label": c.label_name, "display": (c.display_label or "").strip() or c.label_name,
                                       "where": "Job details"})
    return {"fields": sorted(seen.values(), key=lambda f: f["display"].lower())}


@router.get("/jobs")
def jobs(customer_id: str, q: str = "", stream: str = "", db: Session = Depends(get_db),
         _u: User = Depends(_admin)) -> dict:
    """The customer's recent jobs, to link one as a rule's example."""
    from app.models.job import Job
    from app.models.template_group import TemplateGroup

    query = db.query(Job, TemplateGroup).join(TemplateGroup, TemplateGroup.id == Job.group_id).filter(
        Job.tenant_id == customer_id)
    if q.strip():
        query = query.filter(Job.reference.ilike(f"%{q.strip()}%"))
    if stream:
        query = query.filter(TemplateGroup.mode == stream)
    rows = query.order_by(Job.created_at.desc()).limit(15).all()
    return {"jobs": [{"id": j.id, "reference": j.reference, "template": g.name, "stream": g.mode or "",
                      "created_at": j.created_at.isoformat() if j.created_at else None} for j, g in rows]}


def _readable(label: str) -> str:
    """A code name as words: underscores to spaces, camelCase split, acronyms kept."""
    import re

    s = (label or "").replace("_", " ")
    s = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", s)
    s = re.sub(r"(?<=[A-Z])(?=[A-Z][a-z])", " ", s)
    s = " ".join(s.split())
    return s[:1].upper() + s[1:] if s else label


@router.get("/templates")
def templates(customer_id: str, db: Session = Depends(get_db), _u: User = Depends(_admin)) -> dict:
    """The customer's templates, with how much each has set up."""
    from app.models.custom_field import CustomField
    from app.models.erp_script import ErpScript
    from app.models.template_document import TemplateDocument
    from app.models.template_group import TemplateGroup

    groups = db.query(TemplateGroup).filter(TemplateGroup.tenant_id == customer_id).order_by(TemplateGroup.name).all()
    scripts = db.query(ErpScript).filter(ErpScript.tenant_id == customer_id).all()
    out = []
    for g in groups:
        out.append({"id": g.id, "name": g.name, "stream": g.mode or "", "status": g.status,
                    "documents": db.query(TemplateDocument).filter(TemplateDocument.group_id == g.id).count(),
                    "custom_fields": db.query(CustomField).filter(CustomField.group_id == g.id).count(),
                    "erp_scripts": [x.name for x in scripts if g.id in (x.template_ids or [])]})
    return {"templates": out}


@router.get("/templates/{template_id}")
def template_detail(template_id: str, db: Session = Depends(get_db), _u: User = Depends(_admin)) -> dict:
    """One template's set-up for the card: its job-screen pages (each document, then Additional
    Details) with their fields as the screen names them, and the ERP screens its ERP script opens."""
    from urllib.parse import urlparse

    from app.models.custom_field import CustomField
    from app.models.erp_script import ErpScript
    from app.models.field_mark import FieldMark
    from app.models.template_document import TemplateDocument
    from app.models.template_group import TemplateGroup

    g = db.get(TemplateGroup, template_id)
    if g is None:
        raise HTTPException(status_code=404, detail="No such template")
    docs = db.query(TemplateDocument).filter(TemplateDocument.group_id == g.id).order_by(TemplateDocument.order_index).all()
    cfs = db.query(CustomField).filter(CustomField.group_id == g.id).all()
    marks = db.query(FieldMark).filter(FieldMark.document_id.in_([d.id for d in docs])).all() if docs else []

    def fld(label, display, asked=False):
        """As the job screen names it (the template's label); without one, the code name made
        readable ("IGST_LevyNotn" -> "IGST Levy Notn") with the code shown beside it."""
        shown = (display or "").strip() or _readable(label)
        return {"label": label, "display": shown, "code": "" if shown == label or (display or "").strip() else label,
                "asked": asked}

    pages = []
    for d in docs:
        fields = [fld(m.label_name, m.display_label) for m in marks if m.document_id == d.id]
        fields += [fld(c.label_name, c.display_label, bool(c.ask_operator)) for c in cfs if c.display_document_id == d.id]
        pages.append({"key": d.id, "name": d.name, "kind": d.doc_type, "fields": fields})
    # Additional Details shows the operator's own fields (asked on the job screen); the rest
    # are values the job carries for the Excel / ERP without showing them.
    loose = [c for c in cfs if not c.display_document_id]
    pages.append({"key": "additional", "name": "Additional Details", "kind": "On the job screen",
                  "fields": [fld(c.label_name, c.display_label, True) for c in loose if c.ask_operator]})
    hidden = [fld(c.label_name, c.display_label) for c in loose if not c.ask_operator]
    if hidden:
        pages.append({"key": "other", "name": "Other job values", "kind": "Not on the screen (Excel / ERP)",
                      "fields": sorted(hidden, key=lambda f: f["display"].lower())})

    screens: list[dict] = []
    scripts = [x for x in db.query(ErpScript).filter(ErpScript.tenant_id == g.tenant_id).all()
               if g.id in (x.template_ids or [])]
    for sc in scripts:
        seen = set()
        for st in sc.steps or []:
            if not isinstance(st, dict) or st.get("action") != "navigate":
                continue
            name = (st.get("description") or "").strip() or (urlparse(str(st.get("value") or "")).path or "").strip("/")
            if name and name not in seen:
                seen.add(name)
                screens.append({"name": name, "script": sc.name})
        if not seen:
            screens.append({"name": f"{sc.name} - job entry", "script": sc.name})
    return {"id": g.id, "name": g.name, "stream": g.mode or "", "status": g.status,
            "entry_mode": g.entry_mode or "fields", "erp_scripts": [x.name for x in scripts],
            "pages": pages, "erp_screens": screens}


@router.post("/rules/{rule_id}/test")
def test_rule(rule_id: str, db: Session = Depends(get_db), _u: User = Depends(_admin)) -> dict:
    """Run the rule on the template's recent jobs and keep the result on the rule. Changes no job."""
    from datetime import datetime, timezone

    r = db.get(SkillRule, rule_id)
    if r is None:
        raise HTTPException(status_code=404, detail="No such skill")
    result = sl.test_rule(db, r)
    if result.get("testable"):
        r.tested_at = datetime.now(timezone.utc)
        r.test_result = result
        db.commit()
    skills = {x.id: x for x in db.query(Skill).all()}
    tenants = {t.id: t.name for t in db.query(Tenant).all()}
    return {"result": result, "rule": _rule_out(r, skills, tenants, _template_names(db))}


# ------------------------------------------------------------------------------ phase 7: apply

@router.get("/apply")
def apply_overview(db: Session = Depends(get_db), _u: User = Depends(_admin)) -> dict:
    """Every customer with its switch and the numbers to decide by: approved / paused skills that
    are its own, and how often they were right when the ERP's final data was compared (preview)."""
    from app.core import skill_apply

    from app.core.erp_learning_suggest import LEARNED_BY

    rules = db.query(SkillRule.id, SkillRule.tenant_id, SkillRule.status, SkillRule.taught_by_name).filter(
        SkillRule.status.in_(["approved", "paused"])).all()
    use = skill_apply.stats(db, [r.id for r in rules])

    def blank() -> dict:
        return {"approved": 0, "paused": 0, "right": 0, "wrong": 0, "applied": 0}
    per: dict[tuple[str, str], dict] = {}
    trade = {"created": 0, "learned": 0}
    for rid, tid, status, by in rules:
        kind = "learned" if by == LEARNED_BY else "created"
        if not tid:
            trade[kind] += status == "approved"
            continue
        p = per.setdefault((tid, kind), blank())
        p[status] += 1
        for k in ("right", "wrong", "applied"):
            p[k] += use.get(rid, {}).get(k, 0)
    from app.models.erp_script import ErpScript

    # the ready ERP scripts a customer's latest checklist download can use (Skills from Checklists)
    scripts: dict[str, list] = {}
    for sc in db.query(ErpScript).filter(ErpScript.status == "ready").order_by(ErpScript.name).all():
        scripts.setdefault(sc.tenant_id, []).append({"id": sc.id, "name": sc.name,
                                                     "branch_field": sc.branch_field or "",
                                                     "action": sc.action_label or ""})
    customers = [{"id": t.id, "name": t.name,
                  "created": {"enabled": bool(t.skills_apply_enabled), **per.get((t.id, "created"), blank())},
                  "learned": {"enabled": bool(t.skills_apply_learned_enabled), **per.get((t.id, "learned"), blank())},
                  "customer_access": bool(t.skills_customer_access),
                  "checklist_skills": bool(t.checklist_skills_enabled),
                  "checklist_script_id": t.checklist_latest_script_id,
                  "checklist_scripts": scripts.get(t.id, [])}
                 for t in db.query(Tenant).filter(Tenant.is_active.is_(True)).order_by(Tenant.name).all()]
    from app.core.system_settings import get_system_settings
    from app.models.erp_learning import ErpLearningRun

    from app.core.erp_learning import hours_text, schedule

    ss = get_system_settings(db)
    sch = schedule(db)
    el_hours = hours_text(sch)
    last = db.query(ErpLearningRun).order_by(ErpLearningRun.created_at.desc()).first()
    learning = {"on": bool(ss.erp_learning_on), "changed_by": ss.erp_learning_changed_by or "",
                "changed_at": ss.erp_learning_changed_at.isoformat() if ss.erp_learning_changed_at else None,
                "hours": el_hours, "batch": sch["batch"],
                "last_run": {"kind": last.kind, "status": last.status, "counts": last.counts or {},
                             "at": last.created_at.isoformat() if last.created_at else None} if last else None}
    from app.core import erp_learning_scheduler as sched

    cur, last_shadow = sched.current_and_last(db)
    learning.update({"every_minutes": sch["every_minutes"], "current": cur, "last_learning_run": last_shadow,
                     "schedule": {**sch, "available_streams": _learning_streams(db, sch),
                                  "available_branches": _learning_branches(db, sch), "waiting": _learning_waiting(db),
                                  "tonight": _learning_tonight(db),
                                  **_learning_customers(db, sch)}})
    return {"learning": learning, "customers": customers, "trade_wide_approved": trade,
            "watch": {"last": skill_apply.WATCH_LAST, "min_checks": skill_apply.SKILL_MIN_CHECKS,
                      "min_accuracy": skill_apply.SKILL_MIN_ACCURACY}}


class ApplyIn(BaseModel):
    enabled: bool
    kind: str = "created"          # created (taught by a person) | learned (Cargora, from ERP corrections)
    #                                | customer = the customer's own Tenant Admin manages its skills (My Skills)
    #                                | checklist = the customer's Skills from Checklists menu


@router.put("/apply/{tenant_id}")
def apply_switch(tenant_id: str, payload: ApplyIn, db: Session = Depends(get_db), user: User = Depends(_admin)) -> dict:
    """On: approved skills set values in this customer's ERP Excel (the job keeps what was read;
    a value corrected by hand wins). Off: preview only."""
    import logging

    t = db.get(Tenant, tenant_id)
    if t is None:
        raise HTTPException(status_code=404, detail="No such customer")
    if payload.kind not in ("created", "learned", "customer", "checklist"):
        raise HTTPException(status_code=400, detail="kind must be created, learned, customer or checklist")
    col = {"created": "skills_apply_enabled", "learned": "skills_apply_learned_enabled",
           "customer": "skills_customer_access", "checklist": "checklist_skills_enabled"}[payload.kind]
    setattr(t, col, payload.enabled)
    db.commit()
    logging.getLogger(__name__).info("%s skills apply %s for %s by %s", payload.kind, "ON" if payload.enabled else "OFF",
                                     t.name, user.email)
    return {"id": t.id, "kind": payload.kind, "enabled": bool(getattr(t, col))}


class ChecklistScriptIn(BaseModel):
    script_id: str | None = None


@router.put("/checklist-script/{tenant_id}")
def set_checklist_script(tenant_id: str, payload: ChecklistScriptIn, db: Session = Depends(get_db),
                         user: User = Depends(_admin)) -> dict:
    """Skills from Checklists: the ERP script that downloads a job's LATEST checklist for this customer. It is
    recorded without login steps (it runs on the branch's existing login) and must have a branch field;
    None = not set (the download button then says so)."""
    import logging

    from app.models.erp_script import ErpScript

    t = db.get(Tenant, tenant_id)
    if t is None:
        raise HTTPException(status_code=404, detail="No such customer")
    if payload.script_id:
        sc = db.get(ErpScript, payload.script_id)
        if sc is None or sc.tenant_id != t.id:
            raise HTTPException(status_code=400, detail="That ERP script is not this customer's.")
        if sc.status != "ready":
            raise HTTPException(status_code=400, detail=f"{sc.name} is not ready yet.")
        if not (sc.branch_field or "").strip():
            raise HTTPException(status_code=400, detail=f"{sc.name} has no branch field - the latest checklist "
                                                        "script must run on the branch logins.")
    t.checklist_latest_script_id = payload.script_id or None
    db.commit()
    logging.getLogger(__name__).info("checklist latest script for %s set to %s by %s", t.name, payload.script_id, user.email)
    return {"id": t.id, "checklist_script_id": t.checklist_latest_script_id}


class LearningIn(BaseModel):
    on: bool


@router.put("/learning")
def learning_switch(payload: LearningIn, db: Session = Depends(get_db), user: User = Depends(_admin)) -> dict:
    """The nightly learning run on / off (pulls the ERP's final data with the spare read-only login,
    compares, suggests skills). Changes nothing in jobs or in the ERP."""
    import logging
    from datetime import datetime, timezone

    from app.core.system_settings import get_system_settings

    ss = get_system_settings(db)
    ss.erp_learning_on = payload.on
    ss.erp_learning_changed_by = (user.full_name or user.email or "")[:255]
    ss.erp_learning_changed_at = datetime.now(timezone.utc)
    db.commit()
    logging.getLogger(__name__).info("ERP learning %s by %s", "ON" if payload.on else "OFF", user.email)
    return {"on": ss.erp_learning_on, "changed_by": ss.erp_learning_changed_by,
            "changed_at": ss.erp_learning_changed_at.isoformat()}


def _learning_streams(db: Session, sch: dict) -> list[dict]:
    """Every stream with an ERP-Excel template, whether it is learned, its days after sending, its
    own branches, and a note while it has not been tried on the ERP (export streams use the ERP's
    Customs - EXP job list, import streams Customs - IMP)."""
    from app.core.erp_learning import branches_for
    from app.models.template_group import TemplateGroup

    modes = sorted({m for (m,) in db.query(TemplateGroup.mode).filter(TemplateGroup.entry_mode == "excel").distinct() if m}
                   | set(sch["streams"]))
    return [{"stream": m, "on": m in sch["streams"], "wait_days": sch["streams"].get(m, 2),
             "supported": True, "branches": sorted(branches_for(sch, m)),
             "note": "" if m == "Air Import" else "not tried on the ERP yet"}
            for m in modes]


def _learning_branches(db: Session, sch: dict) -> list[dict]:
    """The branch codes of jobs sent to the ERP (the code before the first "/" of the ERP job
    number), with how many sent jobs each has - in all and per stream (by_stream) - and whether
    each is ticked for any stream."""
    from app.core.erp_learning import branches_for
    from collections import Counter

    from app.core.erp_learning import branch_of, erp_job_ref
    from app.models.job import Job
    from app.models.template_group import TemplateGroup

    groups = {g.id: g.mode for g in db.query(TemplateGroup).filter(TemplateGroup.entry_mode == "excel").all()}
    counts: Counter = Counter()
    per: dict[str, Counter] = {}
    for j in db.query(Job).filter(Job.group_id.in_(list(groups) or [""]), Job.erp_submitted_at.isnot(None)).all():
        b = branch_of(erp_job_ref(j))
        if b:
            counts[b] += 1
            per.setdefault(b, Counter())[groups.get(j.group_id) or ""] += 1
    ticked = set(sch["branches"]).union(*[branches_for(sch, st) for st in sch["streams"]]) if sch["streams"] else set(sch["branches"])
    codes = sorted(set(counts) | ticked, key=lambda b: (-counts[b], b))
    return [{"branch": b, "jobs": counts[b], "on": b in ticked, "by_stream": dict(per.get(b, {}))} for b in codes]


def _learning_customers(db: Session, sch: dict) -> dict:
    """L4: every active customer with its cadence, how far back its next run looks ("since the last
    run"), and whether it is learned tonight; and the lanes (ERP logins) learning uses."""
    from datetime import datetime, timezone

    from app.core import erp_learning_queue as lq
    from app.core.erp_learning import customer_plan, due_customers, since_last_run_days

    now = datetime.now(timezone.utc)
    tonight = set(due_customers(db, now))
    rows = [{"id": tid, "name": c["name"], "cadence": c["cadence"], "weekday": c["weekday"],
             "since_days": since_last_run_days(db, tid, now), "tonight": tid in tonight}
            for tid, c in customer_plan(db, sch).items()]
    return {"available_customers": rows, "lanes": lq.lanes(db, now)}


def _learning_waiting(db: Session) -> dict:
    """How many jobs the schedule as saved would learn from (due, no final data yet), oldest first."""
    from app.core.erp_learning import shadow_candidates

    try:
        due = shadow_candidates(db, limit=500)
    except Exception:  # noqa: BLE001 - a count for the screen only
        return {"jobs": None, "first": [], "oldest_days": None}
    return {"jobs": len(due), "first": [d["job_no"] for d in due[:5]], "oldest_days": due[0]["age_days"] if due else None}


def _learning_tonight(db: Session, now=None) -> dict:
    """Tonight's result for the schedule screen (beside "up to N jobs a night"): jobs downloaded
    (FINAL data saved) and jobs that failed, since the learning hours last started (India time)."""
    from datetime import datetime, timedelta, timezone
    from zoneinfo import ZoneInfo

    from app.core.erp_learning import schedule
    from app.models.erp_learning import ErpJobSnapshot, ErpLearningRun

    ist = (now or datetime.now(timezone.utc)).astimezone(ZoneInfo("Asia/Kolkata"))
    start = ist.replace(hour=schedule(db)["from_hour"], minute=0, second=0, microsecond=0)
    if start > ist:
        start -= timedelta(days=1)
    since = start.astimezone(timezone.utc)        # compared in UTC (SQLite compares the stored text)
    try:
        downloaded = {j for (j,) in db.query(ErpJobSnapshot.job_id).filter(
            ErpJobSnapshot.kind == "final", ErpJobSnapshot.created_at >= since)}
        failed: set[str] = set()
        for (rep,) in db.query(ErpLearningRun.report).filter(ErpLearningRun.kind == "pull", ErpLearningRun.created_at >= since):
            for j in (rep or {}).get("jobs") or []:
                if j.get("error") and j.get("job_no"):
                    failed.add(j["job_no"])
        ok_nos = {r for (r,) in db.query(ErpJobSnapshot.erp_job_ref).filter(
            ErpJobSnapshot.kind == "final", ErpJobSnapshot.created_at >= since)}
    except Exception:  # noqa: BLE001 - a count for the screen only
        return {"since": start.isoformat(), "downloaded": None, "failed": None}
    return {"since": start.isoformat(), "downloaded": len(downloaded), "failed": len(failed - ok_nos)}


class ScheduleIn(BaseModel):
    from_hour: int
    to_hour: int
    every_minutes: int
    batch: int
    streams: dict[str, int]          # stream -> days after sending; a stream left out is not learned
    branches: list[str] = []         # ERP job-number branch codes (BLR, MAA, ...); empty = every branch
    # stream -> its own branch codes ([] = every branch); a stream left out uses `branches`
    stream_branches: dict[str, list[str]] = {}
    sent_from: str = ""              # jobs sent to the ERP from this date (India time, YYYY-MM-DD); "" = last 14 days
    sent_to: str = ""                # ... up to and including this date; "" = up to now
    windows: int = 3                 # browser windows on the one ERP login (1-4)
    daytime_run_now: bool = True     # may a person press Run now outside the learning hours
    # L4: tenant_id -> {"cadence": daily | weekly | off, "weekday": 0 (Mon) - 6 (Sun)};
    # None = keep what was saved (a customer left out of a saved list is off)
    customers: dict[str, dict] | None = None
    borrowed_lanes: bool = False     # L5: may learning borrow other ERP logins (ERP_LEARNING_LANES) in their hours
    continuous: bool = True          # Step 2: a night run works through every due job (a login per type, 50 jobs at most)
    branch_lanes: bool = False       # Step 4: the branch logins download too (saved session, submissions first)
    branch_codes: dict[str, str] = {}   # branch name -> job-number code (Chennai -> MAA), beside the built-in ones


@router.put("/learning/schedule")
def learning_schedule(payload: ScheduleIn, db: Session = Depends(get_db), user: User = Depends(_admin)) -> dict:
    """The learning run's schedule: India-time hours (from > to runs across midnight), how often a
    run starts inside them, jobs per run, and which streams are learned and how many days after
    sending a job counts as final. Takes effect at the scheduler's next look (within a minute)."""
    import logging

    from app.core.erp_learning import schedule
    from app.core.system_settings import get_system_settings

    if not (0 <= payload.from_hour <= 23 and 0 <= payload.to_hour <= 23) or payload.from_hour == payload.to_hour:
        raise HTTPException(status_code=400, detail="Hours must be 0-23, and the start and end hour must differ")
    if not 15 <= payload.every_minutes <= 720:
        raise HTTPException(status_code=400, detail="Every: 15 to 720 minutes")
    if not 1 <= payload.batch <= 20:
        raise HTTPException(status_code=400, detail="Jobs per run: 1 to 20")
    from app.core.erp_learning import MAX_WINDOWS
    if not 1 <= payload.windows <= MAX_WINDOWS:
        raise HTTPException(status_code=400, detail=f"Windows: 1 to {MAX_WINDOWS}")
    bad = [k for k, v in payload.streams.items() if not 0 <= v <= 30]
    if bad:
        raise HTTPException(status_code=400, detail=f"Days must be 0-30: {', '.join(bad)}")
    from datetime import date

    try:
        days = [date.fromisoformat(d) for d in (payload.sent_from, payload.sent_to) if d]
    except ValueError:
        raise HTTPException(status_code=400, detail="Dates must be YYYY-MM-DD") from None
    if len(days) == 2 and days[0] > days[1]:
        raise HTTPException(status_code=400, detail="'Jobs sent from' must be before 'to'")
    from app.core.erp_learning import CADENCES

    data = payload.model_dump()
    ss = get_system_settings(db)
    old_saved = ss.erp_learning_schedule if isinstance(ss.erp_learning_schedule, dict) else {}
    for k in ("register_on", "register_hours", "register_tenants"):   # the register page's own settings
        if k in old_saved:
            data[k] = old_saved[k]
    if payload.customers is None:            # not sent: keep the saved customers
        data.pop("customers")
        old = ss.erp_learning_schedule if isinstance(ss.erp_learning_schedule, dict) else {}
        if "customers" in old:
            data["customers"] = old["customers"]
    else:
        known = {t.id for t in db.query(Tenant.id).all()}
        clean = {}
        for tid, c in payload.customers.items():
            cad, wd = str((c or {}).get("cadence", "")), (c or {}).get("weekday", 6)
            if tid not in known:
                raise HTTPException(status_code=400, detail="No such customer")
            if cad not in CADENCES or not isinstance(wd, int) or not 0 <= wd <= 6:
                raise HTTPException(status_code=400, detail="Customers: daily, weekly or off; weekday 0 (Mon) to 6 (Sun)")
            clean[tid] = {"cadence": cad, "weekday": wd}
        data["customers"] = clean
    ss.erp_learning_schedule = data
    db.commit()
    logging.getLogger(__name__).info("ERP learning schedule %s by %s", payload.model_dump(), user.email)
    sch = schedule(db)
    return {**sch, "available_streams": _learning_streams(db, sch), "available_branches": _learning_branches(db, sch),
            "waiting": _learning_waiting(db), "tonight": _learning_tonight(db), **_learning_customers(db, sch)}


class RunNowIn(BaseModel):
    limit: int = 1
    stream: str = ""                 # "" = the streams of the saved schedule


@router.post("/learning/run-now")
def learning_run_now(payload: RunNowIn, db: Session = Depends(get_db), user: User = Depends(_admin)) -> dict:
    """One learning run now (a manual run): the ERP server picks the request up within a minute and
    pulls the final data of up to `limit` due jobs (1-500; 10 per ERP login) with the spare
    read-only login - the saved schedule's streams, branches and dates, or one `stream` - compares
    and suggests skills. Runs even with learning switched off and in the daytime - a person asked.
    Nothing in the jobs or the ERP is changed."""
    import logging

    from app.core.erp_learning_scheduler import request_run

    if not 1 <= payload.limit <= 500:
        raise HTTPException(status_code=400, detail="limit must be 1 to 500 jobs")
    if payload.stream and not payload.stream.lower().endswith("import"):
        raise HTTPException(status_code=400, detail="Only import shipment types can be learned for now")
    from app.core.erp_learning import in_erp_visiting_hours, schedule
    if not in_erp_visiting_hours(None, db) and not schedule(db)["daytime_run_now"]:
        raise HTTPException(status_code=409, detail="Run now outside the learning hours is switched off "
                                                    "(Skill Studio > Switches > Learn from ERP)")
    out = request_run(db, limit=payload.limit, by=(user.full_name or user.email or "")[:120], stream=payload.stream)
    if out.get("error"):
        raise HTTPException(status_code=409, detail=out["error"])
    logging.getLogger(__name__).info("ERP learning Run now (%d jobs) by %s", payload.limit, user.email)
    return out["run"]


@router.get("/learning/eligible")
def learning_eligible(db: Session = Depends(get_db), user: User = Depends(_admin)) -> dict:
    """Jobs ready to learn from now, with the saved schedule's branches (per shipment type) and
    dates: the total for the streams ticked, and a count per stream (a stream not ticked is counted
    with its days, or 2)."""
    from app.core.erp_learning import schedule, shadow_candidates
    from datetime import datetime, timezone

    sch = schedule(db)
    rows = []
    for st in _learning_streams(db, sch):
        n = len(shadow_candidates(db, limit=1000, streams={st["stream"]: sch["streams"].get(st["stream"], 2)}))
        rows.append({"stream": st["stream"], "jobs": n, "on": st["on"], "supported": st["supported"],
                     "branches": st["branches"]})
    total = sum(r["jobs"] for r in rows if r["on"] and r["supported"])
    return {"total": total, "streams": rows, "branches": sch["branches"], "sent_from": sch["sent_from"],
            "sent_to": sch["sent_to"], "checked_at": datetime.now(timezone.utc).isoformat()}


@router.get("/learning/runs")
def learning_runs(db: Session = Depends(get_db), user: User = Depends(_admin)) -> dict:
    """The learning runs (night and Run now), newest first, with what each did."""
    from app.core import erp_learning_scheduler as sched
    from app.models.erp_learning import ErpLearningRun

    rows = (db.query(ErpLearningRun).filter(ErpLearningRun.kind == sched.KIND)
            .order_by(ErpLearningRun.created_at.desc()).limit(50).all())
    return {"runs": [sched.run_out(r) for r in rows]}


@router.post("/apply/all-off")
def apply_all_off(db: Session = Depends(get_db), user: User = Depends(_admin)) -> dict:
    """Stop applying skills - both kinds - for every customer at once (they stay approved; preview goes on)."""
    import logging

    n = (db.query(Tenant).filter((Tenant.skills_apply_enabled.is_(True)) | (Tenant.skills_apply_learned_enabled.is_(True)))
         .update({"skills_apply_enabled": False, "skills_apply_learned_enabled": False}, synchronize_session=False))
    db.commit()
    logging.getLogger(__name__).info("skills apply OFF for all (%d customers) by %s", n, user.email)
    return {"switched_off": n}


# ---------------------------------------------------------------- fields that are never a skill

class SkipFieldIn(BaseModel):
    rule_id: str = ""                # mark the field of this skill (its customer / template come with it)
    job_field: str = ""              # or name the field directly
    scope: str = "all"               # all = every customer | customer = this skill's customer | template
    reason: str = ""


def _skip_out(db: Session, m) -> dict:
    from app.models.template_group import TemplateGroup

    t = db.get(Tenant, m.tenant_id) if m.tenant_id else None
    g = db.get(TemplateGroup, m.template_id) if m.template_id else None
    return {"id": m.id, "job_field": m.job_field, "standard_field": m.standard_field,
            "customer": t.name if t else "", "template": g.name if g else "",
            "scope": "template" if m.template_id else "customer" if m.tenant_id else "all",
            "reason": m.reason, "set_by": m.set_by_name, "at": m.created_at.isoformat() if m.created_at else None}


@router.get("/not-for-skills")
def not_for_skills(db: Session = Depends(get_db), _u: User = Depends(_admin)) -> list[dict]:
    """Fields learning never makes a skill of - their values are facts of each shipment that the team
    fills later from tracking (e.g. IGM Date, IGM No)."""
    from app.models.erp_learning import ErpSkipField

    return [_skip_out(db, m) for m in db.query(ErpSkipField).order_by(ErpSkipField.created_at.desc()).all()]


@router.post("/not-for-skills")
def mark_not_for_skills(payload: SkipFieldIn, db: Session = Depends(get_db), user: User = Depends(_admin)) -> dict:
    """Mark a field "Not for skills": from now on learning never suggests a skill for it, whatever the
    value; the Cargora-learned drafts (and paused ones) already waiting for it are retired now.
    Approved skills stay as they are - a person decided those."""
    import logging

    from app.core.erp_learning_suggest import LEARNED_BY, skipped_by
    from app.models.erp_learning import ErpFieldLink, ErpSkipField

    rule = db.get(SkillRule, payload.rule_id) if payload.rule_id else None
    if payload.rule_id and rule is None:
        raise HTTPException(status_code=404, detail="No such skill")
    field = (rule.job_field if rule else payload.job_field).strip()
    if not field:
        raise HTTPException(status_code=400, detail="Which field?")
    if payload.scope not in ("all", "customer", "template"):
        raise HTTPException(status_code=400, detail="Scope: all, customer or template")
    if payload.scope != "all" and rule is None:
        raise HTTPException(status_code=400, detail="One customer / template: mark it from one of its skills")
    template_id = (rule.template_id or "") if rule else ""
    std = ""
    if template_id:
        link = db.query(ErpFieldLink).filter(ErpFieldLink.template_id == template_id, ErpFieldLink.job_field == field,
                                             ErpFieldLink.status.in_(["confirmed", "suggested"])).first()
        std = link.standard_field if link else ""
    m = ErpSkipField(tenant_id=(rule.tenant_id or "") if rule and payload.scope != "all" else "",
                     template_id=template_id if payload.scope == "template" else "",
                     job_field=field[:255], standard_field=std[:100], reason=payload.reason[:500],
                     set_by_name=(user.full_name or user.email or "")[:255])
    db.add(m)
    db.flush()
    retired = 0
    for r in db.query(SkillRule).filter(SkillRule.taught_by_name == LEARNED_BY, SkillRule.status.in_(["draft", "paused"])).all():
        if skipped_by([m], tenant_id=r.tenant_id or "", template_id=r.template_id or "", job_field=r.job_field):
            r.status = "retired"
            retired += 1
    approved = sum(1 for r in db.query(SkillRule).filter(SkillRule.taught_by_name == LEARNED_BY, SkillRule.status == "approved").all()
                   if skipped_by([m], tenant_id=r.tenant_id or "", template_id=r.template_id or "", job_field=r.job_field))
    db.commit()
    logging.getLogger(__name__).info("Not for skills: %s (%s) by %s - %d drafts retired", field, payload.scope, user.email, retired)
    return {**_skip_out(db, m), "retired": retired, "approved_left": approved}


@router.delete("/not-for-skills/{mark_id}")
def unmark_not_for_skills(mark_id: str, db: Session = Depends(get_db), user: User = Depends(_admin)) -> dict:
    """Learning may suggest skills for that field again (retired drafts stay retired)."""
    from app.models.erp_learning import ErpSkipField

    m = db.get(ErpSkipField, mark_id)
    if m is None:
        raise HTTPException(status_code=404, detail="No such mark")
    db.delete(m)
    db.commit()
    return {"deleted": mark_id}


# ------------------------------------------------------------------------------ customer requests

@router.get("/requests")
def skill_requests(status: str = "pending", db: Session = Depends(get_db), _u: User = Depends(_admin)) -> dict:
    """Customers' requests (My Skills) for the SaaS Admin: approve a skill, apply on / off, a stop to
    review, switch on again, never a skill. status=pending (with Cargora) | all (the last 200)."""
    from app.api.v1.my_skills import request_out
    from app.models.skill import SkillRequest

    q = db.query(SkillRequest)
    q = q.filter(SkillRequest.status == "pending", SkillRequest.stage == "cargora") if status == "pending" else q
    reqs = q.order_by(SkillRequest.created_at.desc()).limit(200).all()
    ids = {x.rule_id for x in reqs if x.rule_id}
    rows = db.query(SkillRule).filter(SkillRule.id.in_(ids)).all() if ids else []
    rules = {r.id: r for r in rows}
    tenants = {t.id: t.name for t in db.query(Tenant).all()}
    skills = {s.id: s for s in db.query(Skill).all()}
    templates = _template_names(db)
    from app.core import skill_apply

    use = skill_apply.stats(db, list(rules))
    out = []
    for x in reqs:
        item = request_out(x, rules, tenants)
        r = rules.get(x.rule_id or "")
        item["rule"] = {**_rule_out(r, skills, tenants, templates), "use": use.get(r.id, {})} if r else None
        out.append(item)
    waiting = db.query(SkillRequest).filter(SkillRequest.status == "pending", SkillRequest.stage == "cargora").count()
    return {"requests": out, "waiting": waiting}


class DecideIn(BaseModel):
    approve: bool
    answer: str = ""


@router.post("/requests/{request_id}/decide")
def decide_request(request_id: str, payload: DecideIn, db: Session = Depends(get_db), user: User = Depends(_admin)) -> dict:
    """The SaaS Admin's final word on a customer's request.
    approve -> yes: the skill is approved (live where applying is on) / no: it goes back as a draft.
    apply   -> on asked, yes: switched on / off (already off), yes: stays off, no: switched on again.
    stop    -> (already off) yes: stays stopped / no: switched on again.
    resume  -> yes: switched on.        skip_field -> yes: the field is never a skill for that company."""
    import logging
    from datetime import datetime, timezone

    from app.api.v1.my_skills import request_out
    from app.models.skill import SkillRequest

    x = db.get(SkillRequest, request_id)
    if x is None:
        raise HTTPException(status_code=404, detail="No such request")
    if x.status != "pending" or x.stage != "cargora":
        raise HTTPException(status_code=400, detail="It is not waiting for the Cargora team.")
    t = db.get(Tenant, x.tenant_id)
    r = db.get(SkillRule, x.rule_id) if x.rule_id else None
    if x.kind != "apply" and r is None:
        raise HTTPException(status_code=400, detail="The skill no longer exists - reject the request.")
    yes = payload.approve
    if x.kind == "approve":
        if yes:
            r.status, r.approved_by_name = "approved", user.full_name or user.email
            r.active = True
    elif x.kind == "apply":
        d = x.detail or {}
        col = "skills_apply_enabled" if d.get("kind") == "created" else "skills_apply_learned_enabled"
        asked_on = bool(d.get("enabled"))
        if t is not None and asked_on == yes:
            # on asked + yes = switch on; off (already done) + no = the customer's off is undone.
            # on asked + no = stays off; off + yes = stays off.
            setattr(t, col, True)
    elif x.kind == "stop":
        if not yes:
            r.active = True
    elif x.kind == "resume":
        if yes:
            r.active = True
    elif x.kind == "skip_field":
        if yes:
            mark_not_for_skills(SkipFieldIn(rule_id=r.id, scope="customer", reason=x.note or "asked by the customer"),
                                db=db, user=user)
    x.status = "approved" if yes else "rejected"
    x.decided_by_name, x.decided_at = user.full_name or user.email or "", datetime.now(timezone.utc)
    x.answer = payload.answer.strip()[:2000]
    db.commit()
    from app.api.v1.my_skills import _told_decided

    _told_decided(db, x, r)
    logging.getLogger(__name__).warning("skill request %s (%s, %s) %s by %s", x.id, x.kind, t.name if t else x.tenant_id,
                                        x.status.upper(), user.email)
    return request_out(x, {r.id: r} if r else {}, {t.id: t.name} if t else {})


# ------------------------------------------------------------------------------ paused skill: proposed fix

class ProposalIn(BaseModel):
    use: bool


@router.post("/rules/{rule_id}/proposal")
def rule_proposal(rule_id: str, payload: ProposalIn, db: Session = Depends(get_db), user: User = Depends(_admin)) -> dict:
    """Use the proposed fix (the skill changes and goes back to draft - test and approve it again) or
    dismiss it (the skill stays paused; no more proposals for it)."""
    from app.core import skill_fix

    r = db.get(SkillRule, rule_id)
    if r is None:
        raise HTTPException(status_code=404, detail="No such skill")
    try:
        (skill_fix.use if payload.use else skill_fix.dismiss)(db, r, by=user.full_name or user.email or "")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return _rule_out(r, {s.id: s for s in db.query(Skill).all()}, {t.id: t.name for t in db.query(Tenant).all()}, _template_names(db))


@router.post("/rules/{rule_id}/propose")
def rule_propose(rule_id: str, db: Session = Depends(get_db), _u: User = Depends(_admin)) -> dict:
    """Work out a fix for a paused skill now (the learning run does it by itself at its end)."""
    from app.core import skill_fix

    r = db.get(SkillRule, rule_id)
    if r is None:
        raise HTTPException(status_code=404, detail="No such skill")
    if r.status != "paused":
        raise HTTPException(status_code=400, detail="Only a paused skill gets a proposed fix.")
    fix = skill_fix.propose(db, r)
    if fix is None:
        raise HTTPException(status_code=422, detail="No fix found: the checked jobs show no clear pattern (or too few jobs yet).")
    return _rule_out(r, {s.id: s for s in db.query(Skill).all()}, {t.id: t.name for t in db.query(Tenant).all()}, _template_names(db))


# ------------------------------------------------------------------------------ Skills mailbox

class MailIn(BaseModel):
    on: bool = True
    host: str = Field(default="", max_length=255)
    port: int = 465
    user: str = Field(default="", max_length=255)
    from_addr: str = Field(default="", max_length=255)
    password: str | None = Field(default=None, max_length=500)    # None / "" = keep the saved one


def _mail_out(db: Session) -> dict:
    from app.core import support_alerts
    from app.core.system_settings import get_system_settings

    ss = get_system_settings(db)
    c = ss.notify_smtp or {}
    return {"on": bool(c.get("on")), "host": c.get("host", ""), "port": int(c.get("port") or 465), "user": c.get("user", ""),
            "from_addr": c.get("from", ""), "password_saved": bool(ss.notify_smtp_password_encrypted),
            "changed_by": c.get("changed_by", ""), "changed_at": c.get("changed_at"),
            "server_fallback": support_alerts.email_configured()}


@router.get("/mail")
def skills_mail(db: Session = Depends(get_db), _u: User = Depends(_admin)) -> dict:
    """The mailbox Skills notices go out from. The password is never sent back - only whether one is saved."""
    return _mail_out(db)


@router.put("/mail")
def set_skills_mail(payload: MailIn, db: Session = Depends(get_db), user: User = Depends(_admin)) -> dict:
    import logging
    from datetime import datetime, timezone

    from app.core.mail_crypto import encrypt_secret
    from app.core.system_settings import get_system_settings

    if payload.port not in (465, 587, 25, 2525):
        raise HTTPException(status_code=400, detail="Port: 465 (SSL) or 587 (STARTTLS).")
    if payload.on and not payload.host.strip():
        raise HTTPException(status_code=400, detail="The mail server (host) is needed.")
    ss = get_system_settings(db)
    ss.notify_smtp = {"on": payload.on, "host": payload.host.strip(), "port": payload.port, "user": payload.user.strip(),
                      "from": payload.from_addr.strip() or payload.user.strip(), "changed_by": user.full_name or user.email or "",
                      "changed_at": datetime.now(timezone.utc).isoformat()}
    if payload.password:
        ss.notify_smtp_password_encrypted = encrypt_secret(payload.password)
    db.commit()
    logging.getLogger(__name__).info("Skills mailbox saved by %s (%s, on=%s)", user.email, payload.host, payload.on)
    return _mail_out(db)


@router.post("/mail/test")
def test_skills_mail(db: Session = Depends(get_db), user: User = Depends(_admin)) -> dict:
    """Send a test mail to the signed-in Super Admin through the saved mailbox (or the server's)."""
    from app.core import skill_notify, support_alerts

    cfg = skill_notify.mail_config(db)
    subject, body = "[Cargora Skills] Test mail", "This is a test. Skills notices will come from this mailbox."
    try:
        if cfg is not None:
            skill_notify.send_with(cfg, [user.email], subject, body)
            via = cfg["from"]
        elif support_alerts.email_configured():
            support_alerts.send_email([user.email], subject, body)
            via = "the server's SMTP settings"
        else:
            raise HTTPException(status_code=400, detail="No mailbox saved yet (and none on the server).")
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001 - show the mail server's own answer
        raise HTTPException(status_code=502, detail=f"The mail server said: {type(exc).__name__}: {str(exc)[:200]}")
    return {"sent_to": user.email, "via": via}
