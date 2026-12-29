"""Production Support - the WhatsApp inbox page (app/core/support_inbox.py).

For ONE login only: settings.support_whatsapp_owner. Everybody else, the Super Admin included, gets
"Not found" from every endpoint here except /access, which only says whether to show the menu item.
"""
from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core import bi_queue, support_inbox as inbox, support_questions as questions, support_reminders as reminders
from app.core.deps import get_current_user, get_db
from app.models.support_item import SupportItem
from app.models.support_whatsapp import SupportWaGroup, SupportWaMessage, SupportWaQuestion, SupportWaReport
from app.models.tenant import Tenant
from app.models.user import User

router = APIRouter(prefix="/support/whatsapp", tags=["support-whatsapp"])


def _owner(user: User = Depends(get_current_user)) -> User:
    if not inbox.is_owner(user):
        raise HTTPException(status_code=404, detail="Not found")
    return user


class GroupIn(BaseModel):
    jid: str = Field(min_length=6, max_length=128)
    watching: bool
    tenant_id: str | None = None
    module: str = ""
    mode: str = "auto"


class RemindersIn(BaseModel):
    jid: str = Field(default="", max_length=128)
    hour: int = reminders.DEFAULT_HOUR
    on: bool = True
    members: dict[str, str] = {}             # login id -> WhatsApp member id


class TeamIn(BaseModel):
    id: str = Field(min_length=1, max_length=128)
    name: str = ""
    on: bool


@router.get("/access")
def access(user: User = Depends(get_current_user)) -> dict:
    return {"allowed": inbox.is_owner(user)}


def _status(db: Session) -> dict:
    ch = inbox.channel(db)
    live = bi_queue.live(inbox.INBOX_ID)
    ok, why = bi_queue.ready()
    status = ch.status
    if status == "connected" and not live.get("worker"):
        status = "reconnecting"
    return {"ready": ok, "why_not": why, "status": status, "phone": ch.phone, "name": ch.display_name,
            "qr": live.get("qr", "") if status in ("starting", "waiting_qr") else "", "error": ch.last_error,
            "down_since": ch.down_since.isoformat() if ch.down_since else None,
            "waiting": db.query(SupportWaMessage).filter(SupportWaMessage.status == "waiting").count(),
            "quiet_minutes": inbox.QUIET_SECONDS // 60}


@router.get("/status")
def status(db: Session = Depends(get_db), user: User = Depends(_owner)) -> dict:
    out = _status(db)
    db.commit()
    return out


@router.post("/connect")
def connect(db: Session = Depends(get_db), user: User = Depends(_owner)) -> dict:
    ok, why = bi_queue.ready()
    if not ok:
        raise HTTPException(status_code=409, detail=why)
    inbox.connect(db)
    return _status(db)


@router.post("/disconnect")
def disconnect(db: Session = Depends(get_db), user: User = Depends(_owner)) -> dict:
    inbox.disconnect(db)
    return _status(db)


@router.get("/groups")
def groups(db: Session = Depends(get_db), user: User = Depends(_owner)) -> dict:
    """The linked number's groups (live, not stored), ticked ones first, and the team list."""
    saved = {g.jid: g for g in db.query(SupportWaGroup).all()}
    names = {g["id"]: g for g in inbox.live_groups() if str(g.get("id", "")).endswith("@g.us")}
    rows = []
    for jid in {*names, *(j for j, g in saved.items() if g.watching)}:
        g, seen = saved.get(jid), names.get(jid)
        rows.append({"jid": jid, "name": (seen or {}).get("name") or (g.name if g else ""),
                     "participants": (seen or {}).get("participants", 0), "present": seen is not None,
                     "watching": bool(g and g.watching), "tenant_id": g.tenant_id if g else None,
                     "module": g.module if g else "", "mode": g.mode if g else "auto"})
    rows.sort(key=lambda r: (not r["watching"], r["name"].lower()))
    return {"groups": rows, "team": inbox.channel(db).team or []}


@router.post("/groups/refresh")
def refresh(user: User = Depends(_owner)) -> dict:
    bi_queue.command(inbox.INBOX_ID, "refresh_groups")
    return {"ok": True}


@router.put("/groups")
def set_group(body: GroupIn, db: Session = Depends(get_db), user: User = Depends(_owner)) -> dict:
    from app.api.v1.support_items import MODULES

    if not body.jid.endswith("@g.us"):
        raise HTTPException(status_code=422, detail="Only WhatsApp groups can be watched.")
    if body.mode not in ("auto", "ask") or (body.module and body.module not in MODULES):
        raise HTTPException(status_code=422, detail="Unknown choice")
    if body.tenant_id and db.get(Tenant, body.tenant_id) is None:
        raise HTTPException(status_code=422, detail="Unknown customer")
    g = db.query(SupportWaGroup).filter(SupportWaGroup.jid == body.jid).first()
    if g is None:
        if not body.watching:
            return groups(db, user)
        g = SupportWaGroup(jid=body.jid, watching=False, watch_since=inbox.now())
        db.add(g)
    if body.watching and body.jid == reminders.settings(inbox.channel(db))["jid"]:
        raise HTTPException(status_code=422, detail="Late ticket reminders go to this group, so it cannot be read for tickets.")
    if body.watching and not g.watching:
        g.watch_since = inbox.now()          # nothing written before the tick is ever read
    g.watching, g.tenant_id, g.module, g.mode = body.watching, body.tenant_id or None, body.module, body.mode
    g.name = next((x.get("name") for x in inbox.live_groups() if x.get("id") == body.jid), "") or g.name
    db.commit()
    bi_queue.command(inbox.INBOX_ID, "watch")
    return groups(db, user)


@router.get("/reminders")
def get_reminders(db: Session = Depends(get_db), user: User = Depends(_owner)) -> dict:
    """The late ticket reminder: where it goes, who is who in the group, and the message as it is now."""
    from app.api.v1.support_items import _assignable, _name

    s = reminders.settings(inbox.channel(db))
    m = reminders.build(db)
    seen = next((g for g in inbox.live_groups() if g.get("id") == s["jid"]), {})
    return {"jid": s["jid"], "name": seen.get("name") or s["name"], "participants": seen.get("participants", 0),
            "hour": s["hour"], "on": s["on"], "started": s["started"], "last": s["last"],
            "people": [{"id": u.id, "name": _name(u), "email": u.email, "member": s["members"].get(u.id, "")}
                       for u in _assignable(db)],
            "members": reminders.members() if s["jid"] else [],
            "count": m["count"], "preview": m["preview"], "untagged": m["untagged"]}


@router.put("/reminders")
def put_reminders(body: RemindersIn, db: Session = Depends(get_db), user: User = Depends(_owner)) -> dict:
    try:
        reminders.save(db, jid=body.jid, hour=body.hour, on=body.on, people=body.members)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    return get_reminders(db, user)


@router.post("/reminders/send")
def send_reminder(db: Session = Depends(get_db), user: User = Depends(_owner)) -> dict:
    """Send now: the owner has seen the message and pressed the button."""
    try:
        reminders.send(db, user.email)
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e))
    return get_reminders(db, user)


@router.put("/team")
def set_team(body: TeamIn, db: Session = Depends(get_db), user: User = Depends(_owner)) -> dict:
    """Mark a sender as our own team: their messages never make a ticket."""
    ch = inbox.channel(db)
    team = [p for p in (ch.team or []) if p.get("id") != body.id]
    ch.team = team + ([{"id": body.id, "name": body.name[:255]}] if body.on else [])
    db.commit()
    return {"team": ch.team}


def _rows(db: Session, reps: list[SupportWaReport]) -> list[dict]:
    from app.api.v1.support_items import _key

    gs = {g.id: g for g in db.query(SupportWaGroup).all()}
    iids = {i for r in reps for i in (r.item_id, (r.draft or {}).get("item_id")) if i}
    items = {i.id: i for i in db.query(SupportItem).filter(SupportItem.id.in_(iids)).all()} if iids else {}
    mids = {i for r in reps for i in (r.message_ids or [])}
    photos = {m.id for m in db.query(SupportWaMessage).filter(
        SupportWaMessage.id.in_(mids), SupportWaMessage.photo_path != "").all()} if mids else set()
    out = []
    for r in reps:
        d, item = r.draft or {}, items.get(r.item_id)
        about = items.get(d.get("item_id"))
        out.append({
            "id": r.id, "group": gs[r.group_id].name if r.group_id in gs else "", "sender_id": r.sender_id,
            "sender": r.sender_name, "sent_at": inbox.aware(r.sent_at).isoformat(), "text": r.text, "result": r.result,
            "reason": r.reason, "photos": [i for i in (r.message_ids or []) if i in photos],
            "item_id": item.id if item else None, "item_key": _key(item.number) if item else "",
            "item_title": item.title if item else "",
            "draft_title": d.get("title", ""), "draft_details": d.get("details", ""), "draft_job": d.get("job_ref", ""),
            "draft_comment_on": _key(about.number) if about and d.get("action") == "comment" else ""})
    return out


@router.get("/reports")
def reports(result: str = "", limit: int = 100, db: Session = Depends(get_db), user: User = Depends(_owner)) -> dict:
    q = db.query(SupportWaReport)
    if result:
        q = q.filter(SupportWaReport.result.in_(result.split(",")))
    reps = q.order_by(SupportWaReport.sent_at.desc(), SupportWaReport.created_at.desc()).limit(min(max(limit, 1), 300)).all()
    return {"reports": _rows(db, reps),
            "drafts": db.query(SupportWaReport).filter(SupportWaReport.result == "draft").count()}


# ------------------------------------------------ questions about a job, in the customer's group

class QuestionIn(BaseModel):
    job_id: str = Field(max_length=36)
    topic: str = Field(min_length=1, max_length=60)
    text: str = Field(min_length=10, max_length=questions.MAX_TEXT)


@router.get("/questions")
def list_questions(limit: int = 50, db: Session = Depends(get_db), user: User = Depends(_owner)) -> dict:
    from app.models.job import Job

    rows = (db.query(SupportWaQuestion, SupportWaGroup.name, Job.reference)
            .outerjoin(SupportWaGroup, SupportWaGroup.id == SupportWaQuestion.group_id)
            .outerjoin(Job, Job.id == SupportWaQuestion.job_id)
            .order_by(SupportWaQuestion.created_at.desc()).limit(min(max(limit, 1), 200)).all())
    return {"questions": [{"id": q.id, "group": name or "", "job_id": q.job_id, "job": ref or "", "topic": q.topic,
                           "text": q.text, "status": q.status, "error": q.error, "answers": q.answers or [],
                           "asked_by": q.asked_by, "asked_at": inbox.aware(q.created_at).isoformat()}
                          for q, name, ref in rows]}


@router.post("/questions")
def ask_question(body: QuestionIn, db: Session = Depends(get_db), user: User = Depends(_owner)) -> dict:
    from app.models.job import Job

    job = db.get(Job, body.job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    try:
        q = questions.ask(db, job, body.topic, body.text, user.full_name or user.email)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    return {"id": q.id, "status": q.status}


def _rep(db: Session, report_id: str) -> SupportWaReport:
    r = db.query(SupportWaReport).filter(SupportWaReport.id == report_id).with_for_update().first()
    if r is None:
        raise HTTPException(status_code=404, detail="Not found")
    return r


@router.post("/reports/{report_id}/ticket")
def make_ticket(report_id: str, db: Session = Depends(get_db), user: User = Depends(_owner)) -> dict:
    """Yes to a draft, or "this one IS a problem" on a message that was passed over."""
    r = _rep(db, report_id)
    if r.item_id:
        raise HTTPException(status_code=409, detail="This is already on a ticket.")
    g = db.get(SupportWaGroup, r.group_id)
    d = dict(r.draft or {})
    if not d:
        msgs = db.query(SupportWaMessage).filter(SupportWaMessage.id.in_(r.message_ids or [])).order_by(
            SupportWaMessage.sent_at).all()
        d = inbox._plain(g, msgs)
    if d.get("action") == "ignore":
        d["action"] = "new"
    item = inbox.apply_draft(db, g, r, d)
    db.commit()
    inbox.tell_assignee(item)
    return _rows(db, [r])[0]


@router.post("/reports/{report_id}/ignore")
def ignore(report_id: str, db: Session = Depends(get_db), user: User = Depends(_owner)) -> dict:
    r = _rep(db, report_id)
    if r.result != "draft":
        raise HTTPException(status_code=409, detail="Only a draft can be set aside.")
    r.result, r.reason = "ignored", "Set aside by you"
    db.commit()
    return _rows(db, [r])[0]


@router.get("/photos/{message_id}")
def photo(message_id: str, db: Session = Depends(get_db), user: User = Depends(_owner)) -> FileResponse:
    m = db.get(SupportWaMessage, message_id)
    if m is None or not m.photo_path or not Path(m.photo_path).is_file():
        raise HTTPException(status_code=404, detail="Not found")
    return FileResponse(m.photo_path, media_type=m.photo_type or "image/jpeg")
