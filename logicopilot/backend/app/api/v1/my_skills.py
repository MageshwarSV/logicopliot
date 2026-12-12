"""My Skills (2026-12-04, approval flow 2026-12-05) - a customer's own skills, with the SaaS Admin
(Cargora team) giving every final approval.

Only once the SaaS Admin has switched it on for the customer (Tenant.skills_customer_access, Skill
Studio > Apply to jobs). Everything here is limited to the user's own company. Who does what:

  Operator / GK2 / Manager  create skills (typed, any language - the AI reads it), test their own, and send
                  them to the company's Tenant Admin.
  Tenant Admin    creates and tests skills too, reviews the team's (send on to Cargora / send back),
                  asks Cargora to approve a skill, to use approved skills on new jobs, to switch a
                  stopped skill on again, or to never make a skill of a field. STOPS a skill or turns
                  applying OFF at once - wrong values must not wait - and Cargora reviews the stop.
  Manager         sees the skills, their numbers and the requests (read-only, as everywhere).
  SaaS Admin      decides every request in Skill Studio > Requests (app/api/v1/skills.py).

  GET  /my-skills/allowed                 for the menu: on? skills / requests waiting for me
  GET  /my-skills                         skills (+ general Cargora ones, read-only), switches, requests
  GET  /my-skills/builtin                 built-in skills (what Cargora already does): Cargora's own
                                          (every customer) + this company's template settings; read-only
  GET  /my-skills/templates               the company's templates
  GET  /my-skills/streams                 the company's streams (Air Import ...), busiest first
  GET  /my-skills/clients?stream=&q=      the clients on that stream's jobs (importer / exporter), with counts
  GET  /my-skills/job-fields?template_id= one template's job-screen fields (or ?stream= : every
                                          template of that stream)
  POST /my-skills/teach/voice             a spoken skill -> its words (kept with the recording)
  POST /my-skills/teach                   what the person wrote or said (any language) -> skill cards (AI)
  POST /my-skills/rules                   save one skill as a draft (this company only)
  PATCH /my-skills/{id}                   change a draft (not while it waits for a decision)
  POST /my-skills/{id}/test               run it on the company's recent jobs (changes nothing)
  POST /my-skills/{id}/submit             send it for approval (to the Tenant Admin, or to Cargora)
  POST /my-skills/{id}/retire             a draft that is not right (it never ran on a job)
  DELETE /my-skills/{id}                  delete a skill that is not live (draft, stopped itself, not used)
  POST /my-skills/{id}/proposal           a paused skill's proposed fix: use it / dismiss it
  POST /my-skills/{id}/stop               Tenant Admin: stop a live skill now (Cargora reviews)
  POST /my-skills/{id}/resume             Tenant Admin: ask to switch a stopped skill on again
  POST /my-skills/{id}/not-for-skills     Tenant Admin: ask that this field is never a skill
  PUT  /my-skills/apply                   Tenant Admin: ask to apply (on) / turn applying off now
  POST /my-skills/requests/{id}/forward   Tenant Admin: a team member's skill -> Cargora
  POST /my-skills/requests/{id}/send-back Tenant Admin: back to the team member, with a note
  POST /my-skills/requests/{id}/withdraw  take back a request that waits
  POST /my-skills/requests/seen           the person has seen the decisions (menu count)

Who is told: app/core/skill_notify.py (menu counts always; email when SMTP is set)."""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.deps import get_db, require_role
from app.models.skill import Skill, SkillNote, SkillRequest, SkillRule
from app.models.tenant import Tenant
from app.models.user import GK2, MANAGER, OPERATOR, TENANT_ADMIN, User

router = APIRouter(prefix="/my-skills", tags=["my skills"])
_reader = require_role(TENANT_ADMIN, OPERATOR, GK2, MANAGER)
_maker = require_role(TENANT_ADMIN, OPERATOR, GK2, MANAGER)
_head = require_role(TENANT_ADMIN)
logger = logging.getLogger(__name__)

KIND_TEXT = {"approve": "Approve the skill", "apply": "Use approved skills on new jobs", "stop": "Skill stopped",
             "resume": "Switch the skill on again", "skip_field": "Never a skill: this field"}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _name(user: User) -> str:
    return (user.full_name or user.email or "")[:255]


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
    """One of this company's own skills (never another company's, never a general Cargora skill)."""
    r = db.get(SkillRule, rule_id)
    if r is None or r.tenant_id != t.id:
        raise HTTPException(status_code=404, detail="No such skill")
    return r


def _mine_to_work_on(r: SkillRule, user: User) -> None:
    """A Tenant Admin works on every company skill; an operator / GK2 on the skills they taught."""
    if user.role != TENANT_ADMIN and r.taught_by_id != user.id:
        raise HTTPException(status_code=403, detail="Only the person who taught this skill, or your Tenant Admin, can do that.")


def _pending(db: Session, rule_id: str, kinds: tuple[str, ...] | None = None) -> SkillRequest | None:
    q = db.query(SkillRequest).filter(SkillRequest.rule_id == rule_id, SkillRequest.status == "pending")
    if kinds:
        q = q.filter(SkillRequest.kind.in_(kinds))
    return q.order_by(SkillRequest.created_at.desc()).first()


def _ask(db: Session, t: Tenant, user: User, kind: str, *, rule: SkillRule | None = None, detail: dict | None = None,
         note: str = "", stage: str = "cargora") -> SkillRequest:
    req = SkillRequest(tenant_id=t.id, rule_id=rule.id if rule else None, kind=kind, detail=detail or {}, stage=stage,
                       status="pending", note=(note or "").strip()[:2000], requested_by_id=user.id,
                       requested_by_name=_name(user), requested_role=user.role or "")
    if stage == "cargora" and user.role == TENANT_ADMIN:
        req.company_by_name, req.company_at = _name(user), _now()
    db.add(req)
    return req


def _told(db: Session, t: Tenant, req: SkillRequest, rule: SkillRule | None = None) -> None:
    """After the commit: tell who must act (app/core/skill_notify.py)."""
    from app.core import skill_notify

    try:
        skill_notify.request_made(db, req, customer=t.name, title=(rule.title if rule else "") or "")
    except Exception:  # noqa: BLE001 - telling never undoes the request
        logger.exception("skill request notice")


def _told_decided(db: Session, req: SkillRequest, rule: SkillRule | None = None) -> None:
    from app.core import skill_notify

    try:
        skill_notify.request_decided(db, req, title=(rule.title if rule else "") or "")
    except Exception:  # noqa: BLE001
        logger.exception("skill decision notice")


def request_out(req: SkillRequest, rules: dict[str, SkillRule] | None = None, tenants: dict[str, str] | None = None) -> dict:
    r = (rules or {}).get(req.rule_id or "")
    return {"id": req.id, "kind": req.kind, "kind_text": KIND_TEXT.get(req.kind, req.kind), "detail": req.detail or {},
            "stage": req.stage, "status": req.status, "note": req.note, "answer": req.answer,
            "tenant_id": req.tenant_id, "customer": (tenants or {}).get(req.tenant_id, ""),
            "rule_id": req.rule_id, "rule_title": (r.title or r.plain[:80]) if r else "",
            "requested_by": req.requested_by_name, "requested_role": req.requested_role,
            "company_by": req.company_by_name, "company_at": req.company_at.isoformat() if req.company_at else None,
            "decided_by": req.decided_by_name, "decided_at": req.decided_at.isoformat() if req.decided_at else None,
            "at": req.created_at.isoformat() if req.created_at else None}


def _view(db: Session, r: SkillRule, t: Tenant, user: User, *, use: dict, notes: dict, waiting: dict) -> dict:
    from app.api.v1.skills import _example_view, _rule_out, _template_names
    from app.core import skill_apply

    own = r.tenant_id == t.id
    item = _rule_out(r, {s.id: s for s in db.query(Skill).all()}, {t.id: t.name}, _template_names(db))
    item["own"] = own
    item["mine"] = bool(own and r.taught_by_id == user.id)
    item["can_work"] = bool(own and user.role in (TENANT_ADMIN, OPERATOR, GK2, MANAGER) and (user.role == TENANT_ADMIN or item["mine"]))
    item["use"] = use.get(r.id, {"right": 0, "wrong": 0, "waiting": 0, "applied": 0})
    item["customer_applying"] = bool(r.active and item["origin"] in skill_apply.allowed_kinds(t))
    w = waiting.get(r.id)
    item["waiting"] = {"id": w.id, "kind": w.kind, "stage": w.stage, "by": w.requested_by_name,
                       "at": w.created_at.isoformat() if w.created_at else None} if w else None
    n = notes.get(r.note_id or "") if own else None
    item["note"] = ({"source": n.source, "transcript": n.transcript, "english": n.english, "has_audio": False}
                    if n else None)
    item["example"] = _example_view(db, r) if own else None
    if not own:                                   # a general Cargora skill: no other company's jobs
        item.update({"test_result": None, "example_job_id": None, "template_id": None, "template_name": ""})
    return item


def _views(db: Session, rows: list[SkillRule], t: Tenant, user: User) -> list[dict]:
    from app.core import skill_apply

    use = skill_apply.stats(db, [r.id for r in rows])
    notes = {n.id: n for n in db.query(SkillNote).filter(SkillNote.id.in_({r.note_id for r in rows if r.note_id})).all()}
    waiting: dict[str, SkillRequest] = {}
    for req in (db.query(SkillRequest).filter(SkillRequest.tenant_id == t.id, SkillRequest.status == "pending",
                                              SkillRequest.rule_id.isnot(None)).order_by(SkillRequest.created_at).all()):
        waiting[req.rule_id] = req
    return [_view(db, r, t, user, use=use, notes=notes, waiting=waiting) for r in rows]


def _one(db: Session, r: SkillRule, t: Tenant, user: User) -> dict:
    return _views(db, [r], t, user)[0]


@router.get("/allowed")
def my_skills_allowed(db: Session = Depends(get_db), user: User = Depends(_reader)) -> dict:
    """For the menu: is Skills on for this company; for a Tenant Admin, what waits for them.
    checklist = Skills from Checklists is on (its own SaaS Admin switch, Tenant.checklist_skills_enabled)."""
    t = _tenant(db, user)
    checklist = bool(t.checklist_skills_enabled)
    if not t.skills_customer_access:
        return {"allowed": False, "to_check": 0, "news": 0, "checklist": checklist}
    n = 0
    if user.role == TENANT_ADMIN:
        n = db.query(SkillRequest).filter(SkillRequest.tenant_id == t.id, SkillRequest.status == "pending",
                                          SkillRequest.stage == "company").count()
        n += db.query(SkillRule).filter(SkillRule.tenant_id == t.id, SkillRule.status.in_(["draft", "paused"]),
                                        SkillRule.taught_by_name == _learned_by()).count()
    return {"allowed": True, "to_check": n, "news": _unseen(db, t, user).count(), "checklist": checklist}


def _unseen(db: Session, t: Tenant, user: User):
    """Decisions this person has not seen: on their own requests; a Tenant Admin also the company's."""
    from datetime import timedelta

    q = db.query(SkillRequest).filter(SkillRequest.tenant_id == t.id, SkillRequest.status.in_(["approved", "rejected"]),
                                      SkillRequest.decided_at >= _now() - timedelta(days=30))
    mine = (SkillRequest.requested_by_id == user.id) & SkillRequest.seen_by_requester_at.is_(None)
    if user.role == TENANT_ADMIN:
        return q.filter(mine | SkillRequest.seen_by_company_at.is_(None))
    return q.filter(mine)


@router.post("/requests/seen")
def my_requests_seen(db: Session = Depends(get_db), user: User = Depends(_reader)) -> dict:
    """The person opened Requests: their unseen decisions are seen."""
    t = _allowed(db, user)
    n = 0
    for q in _unseen(db, t, user).all():
        if q.requested_by_id == user.id:
            q.seen_by_requester_at = _now()
        if user.role == TENANT_ADMIN:
            q.seen_by_company_at = _now()
        n += 1
    db.commit()
    return {"seen": n}


def _learned_by() -> str:
    from app.core.erp_learning_suggest import LEARNED_BY

    return LEARNED_BY


@router.get("")
def my_skills(db: Session = Depends(get_db), user: User = Depends(_reader)) -> dict:
    from app.core import skill_apply, skill_text

    t = _tenant(db, user)
    if not t.skills_customer_access:
        return {"allowed": False}
    skill_text.kick()                      # plain wording for new / changed skills, in the background
    rows = (db.query(SkillRule)
            .filter((SkillRule.tenant_id == t.id)
                    | ((SkillRule.tenant_id.is_(None) | (SkillRule.tenant_id == "")) & (SkillRule.status == "approved")
                       & ((SkillRule.applies_in.is_(None)) | (SkillRule.applies_in == "cargora"))))
            .order_by(SkillRule.created_at.desc()).limit(500).all())
    reqs = (db.query(SkillRequest).filter(SkillRequest.tenant_id == t.id)
            .order_by(SkillRequest.created_at.desc()).limit(100).all())
    rules = {r.id: r for r in rows}
    missing = {q.rule_id for q in reqs if q.rule_id and q.rule_id not in rules}
    if missing:
        rules.update({r.id: r for r in db.query(SkillRule).filter(SkillRule.id.in_(missing)).all()})
    pending_apply = {(q.detail or {}).get("kind"): q.id for q in reqs if q.kind == "apply" and q.status == "pending"
                     and (q.detail or {}).get("enabled")}
    return {"allowed": True, "company": t.name, "role": user.role,
            "apply": {"created": bool(t.skills_apply_enabled), "learned": bool(t.skills_apply_learned_enabled)},
            "apply_asked": {"created": "created" in pending_apply, "learned": "learned" in pending_apply},
            "watch": {"last": skill_apply.WATCH_LAST, "min_accuracy": skill_apply.SKILL_MIN_ACCURACY},
            "rules": _views(db, rows, t, user),
            "requests": [request_out(q, rules, {t.id: t.name}) for q in reqs],
            "news": _unseen(db, t, user).count()}


@router.get("/builtin")
def my_builtin(db: Session = Depends(get_db), user: User = Depends(_reader)) -> dict:
    """Built-in skills - the rules Cargora already follows - for this company only: Cargora's own
    (every customer) and the settings on this company's own templates. Read-only, never stored
    (app/core/builtin_skills.py). Where a rule lives in the code is not shown to customers."""
    from app.core import builtin_skills, skill_text

    t = _allowed(db, user)
    try:
        rules = [b for b in builtin_skills.all_builtin(db) if not b.get("tenant_id") or b.get("tenant_id") == t.id]
        texts = skill_text.builtin_texts(db)
    except Exception:  # noqa: BLE001 - a read-only list never breaks the page
        logger.exception("my skills: built-in skills")
        return {"rules": []}
    out = []
    for b in rules:
        st = texts.get(b["id"])
        b["simple"] = {k: v for k, v in st.items() if k != "src"} if st else None
        b["builtin"] = {"source": (b.get("builtin") or {}).get("source", ""), "where": ""}
        b.update({"own": False, "mine": False, "can_work": False, "waiting": None, "note": None, "example": None,
                  "use": {"right": 0, "wrong": 0, "waiting": 0, "applied": 0}, "customer_applying": False})
        out.append(b)
    return {"rules": out}


# ------------------------------------------------------------------------------ create

@router.get("/templates")
def my_templates(db: Session = Depends(get_db), user: User = Depends(_maker)) -> dict:
    from app.models.template_group import TemplateGroup

    t = _allowed(db, user)
    gs = db.query(TemplateGroup).filter(TemplateGroup.tenant_id == t.id).order_by(TemplateGroup.name).all()
    return {"templates": [{"id": g.id, "name": g.name, "stream": g.mode or ""} for g in gs]}


@router.get("/streams")
def my_streams(db: Session = Depends(get_db), user: User = Depends(_maker)) -> dict:
    """Teach a skill, question 1: which work is it for - the company's streams, busiest first."""
    from app.core import skill_party

    t = _allowed(db, user)
    return {"streams": skill_party.streams(db, t.id)}


@router.get("/clients")
def my_clients(stream: str, q: str = "", db: Session = Depends(get_db), user: User = Depends(_maker)) -> dict:
    """Teach a skill, question 3: which client - the importers (an export stream: the exporters) on
    the company's own jobs of this stream, with how many jobs each. No typing a name from memory."""
    from app.core import skill_party

    t = _allowed(db, user)
    return {"clients": skill_party.clients(db, t.id, stream, q[:100]),
            "party": "exporter" if skill_party.is_export(stream) else "importer"}


@router.get("/job-fields")
def my_job_fields(template_id: str = "", stream: str = "", db: Session = Depends(get_db), user: User = Depends(_maker)) -> dict:
    """The job-screen fields of one of the company's templates - or of every template of a stream -
    named as the screen names them."""
    from app.core import skill_party
    from app.models.custom_field import CustomField
    from app.models.field_mark import FieldMark
    from app.models.template_document import TemplateDocument
    from app.models.template_group import TemplateGroup

    t = _allowed(db, user)
    if template_id:
        g = db.get(TemplateGroup, template_id)
        if g is None or g.tenant_id != t.id:
            raise HTTPException(status_code=404, detail="No such template")
        groups = [g]
    elif stream:
        groups = skill_party.stream_groups(db, t.id, stream)
    else:
        raise HTTPException(status_code=400, detail="Give a template or a shipment type.")
    gids = [g.id for g in groups]
    seen: dict[str, dict] = {}
    docs = [d.id for d in db.query(TemplateDocument.id).filter(TemplateDocument.group_id.in_(gids or [""]))]
    if docs:
        for m in db.query(FieldMark).filter(FieldMark.document_id.in_(docs)).all():
            seen.setdefault(m.label_name, {"label": m.label_name, "display": (m.display_label or "").strip() or m.label_name})
    for c in db.query(CustomField).filter(CustomField.group_id.in_(gids or [""])).all():
        seen.setdefault(c.label_name, {"label": c.label_name, "display": (c.display_label or "").strip() or c.label_name})
    return {"fields": sorted(seen.values(), key=lambda f: f["display"].lower())}


MAX_VOICE_BYTES = 10 * 1024 * 1024          # a few minutes of speech is plenty for one skill


@router.post("/teach/voice")
async def my_teach_voice(file: UploadFile = File(...), db: Session = Depends(get_db), user: User = Depends(_maker)) -> dict:
    """A spoken skill (English, Tamil, mixed) -> its words, to check before Cargora reads it. The
    recording is kept with the note, like Skill Studio's."""
    from pathlib import Path

    from app.api.v1.skills import _EXT
    from app.core import skill_library as sl

    t = _allowed(db, user)
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="The recording is empty. Record again.")
    if len(data) > MAX_VOICE_BYTES:
        raise HTTPException(status_code=400, detail="The recording is too long. Say one skill at a time.")
    ctype = (file.content_type or "audio/webm").split(";")[0].strip()
    note = SkillNote(source="voice", taught_by_id=user.id, taught_by_name=_name(user), audio_type=ctype)
    db.add(note)
    db.flush()
    path = sl.audio_folder() / f"{note.id}{_EXT.get(ctype, Path(file.filename or '').suffix or '.webm')}"
    path.write_bytes(data)
    note.audio_path = str(path)
    try:
        note.transcript = sl.transcribe(data, path.name, ctype)
    except Exception as exc:  # noqa: BLE001
        db.commit()
        raise HTTPException(status_code=502, detail=f"Could not turn the recording into text ({exc}). Type the skill instead, or try again.")
    db.commit()
    logger.info("my skills: %s recorded a skill (%s)", user.email, t.name)
    return {"note_id": note.id, "text": note.transcript}


class TeachIn(BaseModel):
    text: str = Field(min_length=1, max_length=5000)
    note_id: str | None = None        # the recording's note (teach/voice), when it was spoken
    stream: str = ""                  # already chosen in the teach flow ("Air Import")
    party_name: str = ""              # already chosen: the client ("" = every client)


@router.post("/teach")
def my_teach(payload: TeachIn, db: Session = Depends(get_db), user: User = Depends(_maker)) -> dict:
    """What the person wrote (English, Tamil, mixed) -> the AI's skill cards, to check and save."""
    from app.core import skill_library as sl

    t = _allowed(db, user)
    text = payload.text.strip()
    try:
        tr = sl.translate(text)
        english = (tr.get("english") or "").strip() or text
        said = english
        if payload.stream.strip() or payload.party_name.strip():   # the flow already knows for whom
            who = f"for {payload.party_name.strip()}" if payload.party_name.strip() else "for every client"
            said = f"On {payload.stream.strip() or 'all'} jobs {who}: {english}"
        out = sl.understand(db, said, customer_name=t.name)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"The AI could not be reached ({exc}). Try again, or fill the skill in yourself.")
    note = db.get(SkillNote, payload.note_id) if payload.note_id else None
    if note is None or note.taught_by_id != user.id:
        note = SkillNote(source="text", taught_by_id=user.id, taught_by_name=_name(user))
        db.add(note)
    note.transcript = text                                    # as checked by the person
    note.english = english if english != text else out.get("english", "")
    db.commit()
    skills = {s.key: s for s in db.query(Skill).all()}
    cards = []
    for c in out.get("rules", []):
        sk = skills.get(c.get("skill_key"))
        cards.append({"skill_id": sk.id if sk else None, "skill_name": sk.name if sk else "", "rule_type": c.get("rule_type"),
                      "title": c.get("title", ""), "plain": c.get("plain", ""), "then": c.get("then") or {},
                      "party_name": c.get("party_name", ""), "stream": c.get("stream", "")})
    words = f" {english.lower()} "
    always = any(w in words for w in (" always ", " every time ", " whatever ", " even if ", " override ", " regardless "))
    return {"note_id": note.id, "english": english, "cards": cards, "questions": out.get("questions", []),
            "said_always": always}


class SkillIn(BaseModel):
    note_id: str | None = None
    skill_id: str | None = None
    title: str = Field(min_length=1, max_length=255)
    plain: str = ""
    template_id: str = ""             # one template - or empty with a stream: every template of it
    stream: str = ""
    job_field: str = Field(min_length=1, max_length=100)
    job_field_display: str = ""
    value: str = Field(min_length=1, max_length=500)
    party_name: str = ""
    only_if_empty: bool = False       # True = only when the documents leave it empty; False = always


def _fallback_skill(db: Session) -> Skill:
    from app.core import skill_library as sl

    sl.ensure_catalog(db)
    return (db.query(Skill).filter(Skill.status != "proposed").order_by(Skill.position).first()
            or db.query(Skill).first())


def _fill(db: Session, t: Tenant, r: SkillRule, p: SkillIn) -> None:
    from app.core import skill_party
    from app.models.template_group import TemplateGroup

    if p.template_id:
        g = db.get(TemplateGroup, p.template_id)
        if g is None or g.tenant_id != t.id:
            raise HTTPException(status_code=400, detail="Pick one of your templates.")
        template_id, stream = g.id, g.mode or ""
    else:
        groups = skill_party.stream_groups(db, t.id, p.stream) if p.stream.strip() else []
        if not groups:
            raise HTTPException(status_code=400, detail="Pick the shipment type it is for (one of yours).")
        template_id, stream = None, (groups[0].mode or "").strip()
    skill = db.get(Skill, p.skill_id) if p.skill_id else None
    r.skill_id = (skill or db.get(Skill, r.skill_id or "") or _fallback_skill(db)).id
    r.rule_type, r.title, r.plain = "default_value", p.title.strip()[:255], p.plain.strip()
    r.when = []
    r.then = {"field": p.job_field.strip(), "value": p.value.strip(), **({"only_if_empty": True} if p.only_if_empty else {})}
    r.scope_kind, r.tenant_id, r.applies_in, r.erp_name = "customer", t.id, "cargora", None
    r.template_id, r.stream = template_id, stream
    r.job_field, r.job_field_display = p.job_field.strip()[:100], (p.job_field_display or p.job_field).strip()[:255]
    r.party_name = (p.party_name or "").strip()[:255]
    r.tested_at, r.test_result = None, None


@router.post("/rules")
def my_save(payload: SkillIn, db: Session = Depends(get_db), user: User = Depends(_maker)) -> dict:
    """Save one skill for this company as a draft: on this template, this field gets this value
    (for one importer, or all). Testing and approval come next."""
    t = _allowed(db, user)
    r = SkillRule(status="draft", priority=100, taught_by_id=user.id, taught_by_name=_name(user),
                  note_id=payload.note_id if payload.note_id and db.get(SkillNote, payload.note_id) else None)
    _fill(db, t, r, payload)
    db.add(r)
    db.commit()
    logger.info("my skills: %s taught %s (%s)", user.email, r.id, t.name)
    from app.core import skill_text as _st

    _st.kick()
    return _one(db, r, t, user)


@router.patch("/{rule_id}")
def my_change(rule_id: str, payload: SkillIn, db: Session = Depends(get_db), user: User = Depends(_maker)) -> dict:
    t = _allowed(db, user)
    r = _own(db, t, rule_id)
    _mine_to_work_on(r, user)
    if r.status != "draft":
        raise HTTPException(status_code=400, detail="Only a draft can be changed.")
    if _pending(db, r.id):
        raise HTTPException(status_code=400, detail="It waits for a decision - take the request back first.")
    _fill(db, t, r, payload)
    db.commit()
    from app.core import skill_text as _st

    _st.kick()
    return _one(db, r, t, user)


# ------------------------------------------------------------------------------ test, submit

@router.post("/{rule_id}/test")
def my_test(rule_id: str, db: Session = Depends(get_db), user: User = Depends(_maker)) -> dict:
    """Run the skill on the company's recent jobs and keep the result on it. Changes no job."""
    from app.core import skill_library as sl
    from app.models.template_group import TemplateGroup

    t = _allowed(db, user)
    r = _own(db, t, rule_id)
    _mine_to_work_on(r, user)
    g = db.get(TemplateGroup, r.template_id) if r.template_id else None
    if g is not None and g.tenant_id != t.id:
        raise HTTPException(status_code=404, detail="No such skill")
    result = sl.test_rule(db, r)
    if result.get("testable"):
        r.tested_at = _now()
        r.test_result = result
        db.commit()
    return {"result": result, "rule": _one(db, r, t, user)}


class NoteIn(BaseModel):
    note: str = ""


@router.post("/{rule_id}/submit")
def my_submit(rule_id: str, payload: NoteIn, db: Session = Depends(get_db), user: User = Depends(_maker)) -> dict:
    """Send a tested draft for approval: an operator / GK2 to the Tenant Admin; the Tenant Admin to
    Cargora. Only the SaaS Admin's yes makes it live."""
    from app.core import skill_library as sl

    t = _allowed(db, user)
    r = _own(db, t, rule_id)
    _mine_to_work_on(r, user)
    if r.status not in ("draft", "paused"):
        raise HTTPException(status_code=400, detail="Only a draft or a paused skill can be sent for approval.")
    if sl.testable(r) == "" and r.tested_at is None:
        raise HTTPException(status_code=400, detail="Test the skill first, then send it.")
    waiting = _pending(db, r.id, ("approve",))
    if waiting and (waiting.stage == "cargora" or user.role != TENANT_ADMIN):
        raise HTTPException(status_code=400, detail="It is already waiting for a decision.")
    if waiting:                                               # the Tenant Admin sends a team member's on
        waiting.stage, waiting.company_by_name, waiting.company_at = "cargora", _name(user), _now()
        if payload.note.strip():
            waiting.note = (waiting.note + "\n" + payload.note.strip()).strip()[:2000]
        req = waiting
    else:
        req = _ask(db, t, user, "approve", rule=r, note=payload.note, stage="cargora" if user.role == TENANT_ADMIN else "company")
    db.commit()
    _told(db, t, req, r)
    logger.info("my skills: %s sent %s for approval (%s)", user.email, r.id, t.name)
    return _one(db, r, t, user)


@router.post("/{rule_id}/retire")
def my_retire(rule_id: str, payload: NoteIn, db: Session = Depends(get_db), user: User = Depends(_maker)) -> dict:
    """A draft that is not right. A draft never ran on a job, so this needs no approval; a live
    skill is stopped instead (stop)."""
    t = _allowed(db, user)
    r = _own(db, t, rule_id)
    _mine_to_work_on(r, user)
    if r.status not in ("draft", "paused"):
        raise HTTPException(status_code=400, detail="A live skill is stopped, not set aside.")
    for q in db.query(SkillRequest).filter(SkillRequest.rule_id == r.id, SkillRequest.status == "pending").all():
        q.status, q.answer = "withdrawn", "The skill was set aside."
    r.status = "retired"
    db.commit()
    logger.info("my skills: %s set %s aside (%s) %s", user.email, r.id, t.name, payload.note[:200])
    return _one(db, r, t, user)


class UseIn(BaseModel):
    use: bool


@router.delete("/{rule_id}")
def my_delete(rule_id: str, db: Session = Depends(get_db), user: User = Depends(_maker)) -> dict:
    """Delete one of the company's skills that is not live - a draft, one that stopped itself, or
    one set aside. A live (approved) skill is stopped instead, never deleted here. Not while it
    waits for a decision. The person who taught it, or the Tenant Admin. Requests already decided
    stay in the history."""
    from app.models.skill import SkillJobCheck

    t = _allowed(db, user)
    r = _own(db, t, rule_id)
    _mine_to_work_on(r, user)
    if r.status == "approved":
        raise HTTPException(status_code=400, detail="A live skill cannot be deleted - stop it instead.")
    if _pending(db, r.id):
        raise HTTPException(status_code=400, detail="It waits for a decision - take the request back first.")
    db.query(SkillJobCheck).filter(SkillJobCheck.rule_id == r.id).delete(synchronize_session=False)
    title = r.title
    db.delete(r)
    db.commit()
    logger.info("my skills: %s deleted %s (%s) - %s", user.email, rule_id, title, t.name)
    return {"deleted": rule_id}


@router.post("/{rule_id}/proposal")
def my_proposal(rule_id: str, payload: UseIn, db: Session = Depends(get_db), user: User = Depends(_maker)) -> dict:
    """A paused skill's proposed fix: use it (the skill changes and goes back to draft - test it and
    send it for approval again) or dismiss it."""
    from app.core import skill_fix

    t = _allowed(db, user)
    r = _own(db, t, rule_id)
    _mine_to_work_on(r, user)
    try:
        (skill_fix.use if payload.use else skill_fix.dismiss)(db, r, by=_name(user))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return _one(db, r, t, user)


# ------------------------------------------------------------------------------ Tenant Admin

@router.post("/{rule_id}/stop")
def my_stop(rule_id: str, payload: NoteIn, db: Session = Depends(get_db), user: User = Depends(_head)) -> dict:
    """Stop a live skill NOW (it fills no more jobs); the Cargora team reviews the stop."""
    t = _allowed(db, user)
    r = _own(db, t, rule_id)
    if not r.active:
        raise HTTPException(status_code=400, detail="It is already stopped.")
    r.active = False
    req = _ask(db, t, user, "stop", rule=r, note=payload.note)
    db.commit()
    _told(db, t, req, r)
    logger.warning("my skills: %s STOPPED %s (%s)", user.email, r.id, t.name)
    return _one(db, r, t, user)


@router.post("/{rule_id}/resume")
def my_resume(rule_id: str, payload: NoteIn, db: Session = Depends(get_db), user: User = Depends(_head)) -> dict:
    t = _allowed(db, user)
    r = _own(db, t, rule_id)
    if r.active:
        raise HTTPException(status_code=400, detail="It is on already.")
    if _pending(db, r.id, ("resume",)):
        raise HTTPException(status_code=400, detail="Already asked.")
    req = _ask(db, t, user, "resume", rule=r, note=payload.note)
    db.commit()
    _told(db, t, req, r)
    return _one(db, r, t, user)


@router.post("/{rule_id}/not-for-skills")
def my_not_for_skills(rule_id: str, payload: NoteIn, db: Session = Depends(get_db), user: User = Depends(_head)) -> dict:
    """Ask that this skill's field is never a skill for the company (its values belong to one shipment)."""
    t = _allowed(db, user)
    r = _own(db, t, rule_id)
    if _pending(db, r.id, ("skip_field",)):
        raise HTTPException(status_code=400, detail="Already asked.")
    req = _ask(db, t, user, "skip_field", rule=r, detail={"field": r.job_field_display or r.job_field}, note=payload.note)
    db.commit()
    _told(db, t, req, r)
    return _one(db, r, t, user)


class ApplyIn(BaseModel):
    kind: str          # created (taught by a person) | learned (Cargora-learned)
    enabled: bool
    note: str = ""


@router.put("/apply")
def my_apply(payload: ApplyIn, db: Session = Depends(get_db), user: User = Depends(_head)) -> dict:
    """On: ask Cargora to use approved skills on new jobs. Off: applying stops now, Cargora reviews."""
    t = _allowed(db, user)
    if payload.kind not in ("created", "learned"):
        raise HTTPException(status_code=400, detail="kind must be created or learned")
    col = "skills_apply_enabled" if payload.kind == "created" else "skills_apply_learned_enabled"
    for q in db.query(SkillRequest).filter(SkillRequest.tenant_id == t.id, SkillRequest.kind == "apply",
                                           SkillRequest.status == "pending").all():
        if (q.detail or {}).get("kind") == payload.kind:
            q.status, q.answer = "withdrawn", "A newer request replaced it."
    if payload.enabled:
        if getattr(t, col):
            raise HTTPException(status_code=400, detail="It is on already.")
    else:
        setattr(t, col, False)
    req = _ask(db, t, user, "apply", detail={"kind": payload.kind, "enabled": payload.enabled}, note=payload.note)
    db.commit()
    _told(db, t, req)
    logger.warning("my skills: %s asked %s skills apply %s for %s", user.email, payload.kind,
                   "ON" if payload.enabled else "OFF (now)", t.name)
    return {"created": bool(t.skills_apply_enabled), "learned": bool(t.skills_apply_learned_enabled)}


def _company_request(db: Session, t: Tenant, request_id: str) -> SkillRequest:
    q = db.get(SkillRequest, request_id)
    if q is None or q.tenant_id != t.id:
        raise HTTPException(status_code=404, detail="No such request")
    if q.status != "pending":
        raise HTTPException(status_code=400, detail="It was decided already.")
    return q


@router.post("/requests/{request_id}/forward")
def my_forward(request_id: str, payload: NoteIn, db: Session = Depends(get_db), user: User = Depends(_head)) -> dict:
    """The Tenant Admin agrees with a team member's skill: it goes on to Cargora."""
    t = _allowed(db, user)
    q = _company_request(db, t, request_id)
    if q.stage != "company":
        raise HTTPException(status_code=400, detail="It is with the Cargora team already.")
    q.stage, q.company_by_name, q.company_at = "cargora", _name(user), _now()
    if payload.note.strip():
        q.note = (q.note + "\n" + payload.note.strip()).strip()[:2000]
    db.commit()
    _told(db, t, q, db.get(SkillRule, q.rule_id) if q.rule_id else None)
    return request_out(q)


@router.post("/requests/{request_id}/send-back")
def my_send_back(request_id: str, payload: NoteIn, db: Session = Depends(get_db), user: User = Depends(_head)) -> dict:
    t = _allowed(db, user)
    q = _company_request(db, t, request_id)
    if q.stage != "company":
        raise HTTPException(status_code=400, detail="It is with the Cargora team already.")
    q.status, q.decided_by_name, q.decided_at, q.answer = "rejected", _name(user), _now(), payload.note.strip()[:2000]
    q.seen_by_company_at = _now()                             # the Tenant Admin decided it
    db.commit()
    _told_decided(db, q, db.get(SkillRule, q.rule_id) if q.rule_id else None)
    return request_out(q)


@router.post("/requests/{request_id}/withdraw")
def my_withdraw(request_id: str, db: Session = Depends(get_db), user: User = Depends(_maker)) -> dict:
    """Take back a request that waits. A stop cannot be taken back here - ask to switch it on again."""
    t = _allowed(db, user)
    q = _company_request(db, t, request_id)
    if user.role != TENANT_ADMIN and q.requested_by_id != user.id:
        raise HTTPException(status_code=403, detail="Only who asked, or your Tenant Admin, can take it back.")
    if q.kind == "stop" or (q.kind == "apply" and not (q.detail or {}).get("enabled")):
        raise HTTPException(status_code=400, detail="A stop is not taken back - ask to switch it on again.")
    q.status, q.answer = "withdrawn", f"Taken back by {_name(user)}"
    db.commit()
    return request_out(q)
