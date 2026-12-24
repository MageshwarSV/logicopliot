"""Production Support - Requirements & Defects (2026-12-18).

Axiora's own list of Requirements and Defects, inside Production Support instead of a separate
tracker. Support, developers (role `developer`, this list only) and the Super Admin use it.

  * Three statuses only: Open -> In Progress -> Fixed. Moving back (Fixed -> Open / In Progress,
    In Progress -> Open) needs a reason, kept in the history.
  * Raising one is a chat: the person types or speaks (Tamil / English / mixed, voice turned to
    text by OpenAI), the AI asks at most three short questions and writes a draft card
    (/chat). NOTHING is saved until the person presses Save (POST ""). The AI never changes a
    status, closes or deletes anything. The plain form posts to the same endpoint.
  * The job number the person names is looked up in Cargora and its customer and last ERP
    error are added; similar open items are shown so a duplicate becomes a comment instead.
  * Every change writes a SupportItemNote (comment / created / status / assigned / edited),
    which is never edited or deleted.

AI cost: when SUPPORT_AI_OPENAI_API_KEY is set (a key of its own OpenAI project) chat and voice
use it, so the cost shows as its own line on the API Cost screen; otherwise the main key.
"""

from __future__ import annotations

import json
import logging
import os
import re
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, not_, or_
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.deps import get_db, require_role
from app.models.job import Job
from app.models.support_item import (
    ARCHIVE_AFTER_DAYS, KINDS, PRIORITIES, STATUSES, SupportItem, SupportItemFile, SupportItemNote, archived_condition,
    is_archived,
)
from app.models.tenant import Tenant
from app.models.user import DEVELOPER, SUPER_ADMIN, SUPPORT, User

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/support/items", tags=["support-items"])

_people = require_role(SUPPORT, DEVELOPER, SUPER_ADMIN)

MAX_FILE_BYTES = 15 * 1024 * 1024
MAX_VOICE_BYTES = 25 * 1024 * 1024        # OpenAI's own limit per recording
PHOTO_TYPES = ("image/jpeg", "image/png", "image/webp", "image/gif")
MAX_QUESTIONS = 3                          # the AI asks at most this many, then drafts anyway
MODULES = ("Mail intake", "Extraction", "Job screen", "ERP entry", "Checklist", "Billing", "Reports",
           "Skills", "Tracking", "Mobile app", "Login & users", "Customer setup", "Other")   # Customer setup: the Sales hand-over
STATUS_LABEL = {"open": "Open", "in_progress": "In Progress", "fixed": "Fixed"}
_ORDER = {s: i for i, s in enumerate(STATUSES)}
URGENT = ("blocker", "critical", "high")   # "High priority" everywhere: these three
LATE_HOURS = 48                            # a ticket still not fixed after this is late (red age)


# ------------------------------------------------------------------------------------ schemas
class ItemIn(BaseModel):
    kind: str = "defect"
    title: str = Field(min_length=3, max_length=300)
    details: str = ""
    product: str = "Cargora"
    module: str = ""
    priority: str = "medium"
    tenant_id: str | None = None
    job_ref: str = ""
    assigned_to_id: str | None = None
    due_date: date | None = None
    source: str = "form"
    original_text: str = ""


class ItemPatch(BaseModel):
    kind: str | None = None
    title: str | None = Field(default=None, min_length=3, max_length=300)
    details: str | None = None
    product: str | None = None
    module: str | None = None
    priority: str | None = None
    tenant_id: str | None = None
    job_ref: str | None = None
    assigned_to_id: str | None = None
    due_date: date | None = None
    # Which of the optional fields above were sent as null on purpose (to clear them).
    clear: list[str] = []


class StatusIn(BaseModel):
    status: str
    comment: str = ""


class CommentIn(BaseModel):
    text: str = Field(min_length=1, max_length=10000)
    # On a ticket the customer raised: True = a reply the customer sees; False = internal note.
    to_customer: bool = False


class ChatMessage(BaseModel):
    role: str
    content: str


class ChatIn(BaseModel):
    messages: list[ChatMessage]


# ------------------------------------------------------------------------------------ helpers
def _key(number: int) -> str:
    return f"RD-{number:04d}"


def _name(user: User) -> str:
    return (user.full_name or user.email or "").strip()


def _check(value: str, allowed: tuple, what: str) -> str:
    v = (value or "").strip().lower()
    if v not in allowed:
        raise HTTPException(status_code=422, detail=f"{what} must be one of: {', '.join(allowed)}")
    return v


def _assignable(db: Session) -> list[User]:
    return (db.query(User).filter(User.role.in_((SUPPORT, DEVELOPER, SUPER_ADMIN)), User.is_active.is_(True))
            .order_by(User.full_name).all())


def default_owner_id(db: Session) -> str | None:
    """Who a new ticket goes to when nobody was chosen (SUPPORT_DEFAULT_OWNER, the support manager)."""
    email = (get_settings().support_default_owner or "").strip().lower()
    if not email:
        return None
    u = (db.query(User).filter(func.lower(User.email) == email, User.is_active.is_(True),
                               User.role.in_((SUPPORT, DEVELOPER, SUPER_ADMIN))).first())
    return u.id if u else None


def _assignee(db: Session, user_id: str | None) -> str | None:
    if not user_id:
        return None
    u = db.get(User, user_id)
    if u is None or not u.is_active or u.role not in (SUPPORT, DEVELOPER, SUPER_ADMIN):
        raise HTTPException(status_code=422, detail="Assign to a support person or a developer.")
    return u.id


def _find_job(db: Session, ref: str, tenant_id: str | None = None) -> Job | None:
    ref = (ref or "").strip()
    if not ref:
        return None
    q = db.query(Job).filter(func.upper(Job.reference) == ref.upper())
    if tenant_id:
        q = q.filter(Job.tenant_id == tenant_id)
    return q.order_by(Job.created_at.desc()).first()


def _team_ids(db: Session, user_ids: list) -> set:
    """Which of these users are our team (support / developer / super admin) - the rest wrote as
    the customer."""
    ids = {u for u in user_ids if u}
    if not ids:
        return set()
    return {u.id for u in db.query(User).filter(User.id.in_(ids), User.role.in_((SUPPORT, DEVELOPER, SUPER_ADMIN))).all()}


def _note(db: Session, item: SupportItem, user: User, kind: str, text: str = "",
          from_status: str | None = None, to_status: str | None = None, to_customer: bool = False) -> None:
    db.add(SupportItemNote(item_id=item.id, kind=kind, text=text, from_status=from_status, to_status=to_status,
                           to_customer=to_customer,
                           user_id=user.id, user_name=_name(user)))


def _names(db: Session, items: list[SupportItem]) -> tuple[dict, dict]:
    uids = {i.assigned_to_id for i in items if i.assigned_to_id}
    tids = {i.tenant_id for i in items if i.tenant_id}
    users = {u.id: _name(u) for u in db.query(User).filter(User.id.in_(uids)).all()} if uids else {}
    tenants = {t.id: t.name for t in db.query(Tenant).filter(Tenant.id.in_(tids)).all()} if tids else {}
    return users, tenants


def _row(i: SupportItem, users: dict, tenants: dict) -> dict:
    return {
        "id": i.id, "key": _key(i.number), "number": i.number, "kind": i.kind, "title": i.title,
        "details": i.details, "product": i.product, "module": i.module, "priority": i.priority,
        "status": i.status, "tenant_id": i.tenant_id, "customer": tenants.get(i.tenant_id, "") if i.tenant_id else "",
        "job_id": i.job_id, "job_ref": i.job_ref, "assigned_to_id": i.assigned_to_id,
        "assigned_to": users.get(i.assigned_to_id, "") if i.assigned_to_id else "",
        "raised_by": i.raised_by_name, "due_date": i.due_date.isoformat() if i.due_date else None,
        "source": i.source, "created_at": i.created_at.isoformat(), "updated_at": i.updated_at.isoformat(),
        "fixed_at": i.fixed_at.isoformat() if i.fixed_at else None,
        "from_customer": bool(i.from_customer), "archived": is_archived(i),
    }


def _get(db: Session, item_id: str) -> SupportItem:
    item = db.get(SupportItem, item_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Item not found")
    return item


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]{3,}", (text or "").lower())
            if w not in {"the", "and", "for", "not", "with", "this", "that", "from", "are", "was", "job", "jobs"}}


def _similar(db: Session, title: str, details: str = "", job_ref: str = "", limit: int = 3,
             customer_of: str | None = None) -> list[dict]:
    """Open / In Progress items that look like the same thing: same job, or most title words shared.
    customer_of = a tenant id: only that customer's own tickets (what a customer may see)."""
    want = _words(title) | _words(details)
    out = []
    q = db.query(SupportItem).filter(SupportItem.status != "fixed")
    if customer_of:
        q = q.filter(SupportItem.tenant_id == customer_of, SupportItem.from_customer.is_(True))
    for i in q.all():
        same_job = bool(job_ref) and (i.job_ref or "").upper() == job_ref.upper()
        have = _words(i.title)
        score = len(want & have) / max(1, len(have))
        if same_job or (len(have) >= 2 and score >= 0.6):
            out.append((1.0 if same_job else score, i))
    out.sort(key=lambda x: -x[0])
    return [{"id": i.id, "key": _key(i.number), "title": i.title, "status": i.status} for _s, i in out[:limit]]


def _notify(user_ids: list[str], title: str, body: str, item: SupportItem) -> None:
    """Push to these people's support phones (the Cargora Support app). Tests replace this."""
    from app.core.support_app import push_to_users_later
    push_to_users_later(user_ids, title, body, {"ticket_id": item.id})


def _notify_assigned(item: SupportItem, actor: User) -> None:
    if item.assigned_to_id and item.assigned_to_id != actor.id:
        _notify([item.assigned_to_id], f"{_key(item.number)} assigned to you",
                f"{item.title} - from {_name(actor)}", item)


def _files_dir() -> Path:
    p = Path(get_settings().uploads_dir) / "support_items"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _ai_client(timeout: float):
    """(client or None). None = use the shared pool (create_chat_completion_with_retry picks)."""
    key = os.getenv("SUPPORT_AI_OPENAI_API_KEY", "").strip()
    if not key:
        return None
    from openai import OpenAI

    return OpenAI(api_key=key, timeout=timeout)


# ------------------------------------------------------------------------------------ list
@router.get("")
def list_items(
    status: str | None = None, kind: str | None = None, priority: str | None = None,
    assigned: str | None = None, tenant_id: str | None = None, q: str | None = None, archived: bool = False,
    module: str | None = None, older_hours: int | None = Query(None, ge=1), from_customer: bool = False,
    db: Session = Depends(get_db), user: User = Depends(_people),
) -> dict:
    """Items - the ones still to be done first, oldest on top, then the Fixed ones, last fixed on top -
    plus counts per status (for the tabs) and how many of mine are open.
    assigned = "mine" (assigned to me OR raised by me - the My tickets tab) | "me" (assigned to me)
    | "none" | a user id. archived=true: only the Archived tickets (the Archived menu); otherwise
    they are left out - a Fixed ticket moves there after ARCHIVE_AFTER_DAYS or when Archive is pressed.
    status = "live": everything not fixed. priority = "urgent": high, critical and blocker.
    module = "none": no area set. older_hours: came in at least that long ago."""
    base = db.query(SupportItem)
    if module:
        base = base.filter(SupportItem.module == ("" if module == "none" else module))
    if older_hours:
        base = base.filter(SupportItem.created_at <= datetime.now(timezone.utc) - timedelta(hours=older_hours))
    if from_customer:
        base = base.filter(SupportItem.from_customer.is_(True))
    if kind:
        base = base.filter(SupportItem.kind == kind)
    if priority:
        base = base.filter(SupportItem.priority.in_(URGENT) if priority == "urgent" else SupportItem.priority == priority)
    if tenant_id:
        base = base.filter(SupportItem.tenant_id == tenant_id)
    mine_cond = or_(SupportItem.assigned_to_id == user.id, SupportItem.raised_by_id == user.id)
    if assigned == "mine":
        base = base.filter(mine_cond)
    elif assigned == "me":
        base = base.filter(SupportItem.assigned_to_id == user.id)
    elif assigned == "none":
        base = base.filter(SupportItem.assigned_to_id.is_(None))
    elif assigned:
        base = base.filter(SupportItem.assigned_to_id == assigned)
    if q and q.strip():
        term = q.strip()
        num = re.sub(r"(?i)^rd-?", "", term)
        like = f"%{term}%"
        cond = [SupportItem.title.ilike(like), SupportItem.details.ilike(like), SupportItem.job_ref.ilike(like)]
        if num.isdigit():
            cond.append(SupportItem.number == int(num))
        base = base.filter(or_(*cond))
    arch = archived_condition()
    archived_count = base.filter(arch).count()
    base = base.filter(arch) if archived else base.filter(not_(arch))
    counts = {s: 0 for s in STATUSES}
    for s, n in base.with_entities(SupportItem.status, func.count(SupportItem.id)).group_by(SupportItem.status).all():
        counts[s] = n
    if status == "live":
        rows = base.filter(SupportItem.status != "fixed")
    else:
        rows = base.filter(SupportItem.status == status) if status else base
    items = rows.order_by(SupportItem.status == "fixed", SupportItem.fixed_at.desc(),
                          SupportItem.created_at, SupportItem.number).limit(1000).all()
    users, tenants = _names(db, items)
    mine = (db.query(func.count(SupportItem.id))
            .filter(mine_cond, SupportItem.status != "fixed").scalar() or 0)
    return {"items": [_row(i, users, tenants) for i in items], "counts": counts, "mine_open": mine,
            "archived_count": archived_count, "archive_after_days": ARCHIVE_AFTER_DAYS}


@router.get("/options")
def options(db: Session = Depends(get_db), user: User = Depends(_people)) -> dict:
    """What the form and filters offer: people to assign, customers, modules, priorities."""
    return {
        "people": [{"id": u.id, "name": _name(u), "role": u.role} for u in _assignable(db)],
        "customers": [{"id": t.id, "name": t.name} for t in db.query(Tenant).order_by(Tenant.name).all()],
        "modules": list(MODULES), "priorities": list(PRIORITIES), "kinds": list(KINDS),
        "statuses": [{"key": s, "label": STATUS_LABEL[s]} for s in STATUSES],
        "me": user.id, "default_owner_id": default_owner_id(db),
    }


@router.get("/dashboard")
def dashboard(days: int = Query(14, ge=7, le=90), who: str = "auto",
              db: Session = Depends(get_db), user: User = Depends(_people)) -> dict:
    """The Tickets dashboard: what to do first. Read-only; archived tickets count too (they are Fixed).
    who = "me" (assigned to me) | "all" (the whole team) | "auto" (me when I have something to do, else
    the team). The team table is always the whole team, and people are counted by login, not by name.
    do_first: not started yet - high priority, then late or past its due date, then the rest; a
    customer's own ticket before ours, oldest on top. working: in progress, oldest on top."""
    now = datetime.now(timezone.utc)
    today = now.date()
    everything = db.query(SupportItem).all()
    users, tenants = _names(db, everything)

    def aware(dt):
        return dt if dt is None or dt.tzinfo else dt.replace(tzinfo=timezone.utc)

    if who not in ("me", "all"):
        who = "me" if any(i.assigned_to_id == user.id and i.status != "fixed" for i in everything) else "all"
    items = [i for i in everything if i.assigned_to_id == user.id] if who == "me" else everything
    live = [i for i in items if i.status != "fixed"]
    fixed = [i for i in items if i.status == "fixed" and i.fixed_at]
    week_ago = now - timedelta(days=7)

    def late(i) -> bool:
        return now - aware(i.created_at) >= timedelta(hours=LATE_HOURS)

    def fixed_this_week(i) -> bool:
        return i.status == "fixed" and i.fixed_at is not None and aware(i.fixed_at) >= week_ago

    def first(i) -> tuple:
        overdue = bool(i.due_date and i.due_date < today)
        group = 0 if i.priority in ("blocker", "critical") else 1 if i.priority == "high" else 2 if late(i) or overdue else 3
        return group, not i.from_customer, aware(i.created_at)

    def brief(i) -> dict:
        return _row(i, users, tenants)

    people: dict[str, dict] = {}
    for i in everything:
        if not users.get(i.assigned_to_id, ""):
            continue
        p = people.setdefault(i.assigned_to_id, {"id": i.assigned_to_id, "name": users[i.assigned_to_id], "open": 0,
                                                 "in_progress": 0, "urgent": 0, "late": 0, "fixed_7d": 0})
        if i.status == "fixed":
            p["fixed_7d"] += fixed_this_week(i)
            continue
        p[i.status] += 1
        p["urgent"] += i.priority in URGENT
        p["late"] += late(i)

    modules: dict[str, dict] = {}
    for i in live:
        m = modules.setdefault(i.module, {"name": i.module, "count": 0, "late": 0})
        m["count"] += 1
        m["late"] += late(i)

    trend = []
    for n in range(days - 1, -1, -1):
        d = today - timedelta(days=n)
        trend.append({"date": d.isoformat(),
                      "raised": sum(1 for i in items if aware(i.created_at).date() == d),
                      "fixed": sum(1 for i in fixed if aware(i.fixed_at).date() == d)})

    waiting = sorted((i for i in live if i.status == "open"), key=first)
    return {
        "who": who, "me": user.id, "late_hours": LATE_HOURS,
        "totals": {
            "open": len(waiting),
            "in_progress": len(live) - len(waiting),
            "urgent": sum(1 for i in live if i.priority in URGENT),
            "late": sum(1 for i in live if late(i)),
            "from_customer": sum(1 for i in live if i.from_customer),
            "raised_7d": sum(1 for i in items if aware(i.created_at) >= week_ago),
            "fixed_7d": sum(1 for i in fixed if fixed_this_week(i)),
        },
        "do_first": [brief(i) for i in waiting[:8]],
        "working": [brief(i) for i in sorted((i for i in live if i.status == "in_progress"),
                                             key=lambda i: aware(i.created_at))[:8]],
        "people": sorted(people.values(), key=lambda p: (-(p["open"] + p["in_progress"]), p["name"])),
        "by_module": sorted(modules.values(), key=lambda m: (-m["count"], m["name"])),
        "trend": trend,
        "recent_fixed": [brief(i) for i in sorted(fixed, key=lambda i: aware(i.fixed_at), reverse=True)[:5]],
    }


# ------------------------------------------------------------------------------------ create
@router.post("", status_code=201)
def create_item(payload: ItemIn, db: Session = Depends(get_db), user: User = Depends(_people)) -> dict:
    item = new_item(db, payload, user, payload.source if payload.source in ("chat", "form") else "form")
    db.commit()
    logger.info("support items: %s raised %s (%s)", user.email, _key(item.number), item.kind)
    _notify_assigned(item, user)
    users, tenants = _names(db, [item])
    return _row(item, users, tenants)


def new_item(db: Session, payload: ItemIn, user: User, source: str, raised_by: str = "") -> SupportItem:
    """Make the ticket (the caller commits). The one way a ticket is raised by our side: the form, the
    chat and the WhatsApp inbox (app/core/support_inbox.py). raised_by = the name of someone without a
    login here (the person who wrote on WhatsApp): the ticket is theirs, not `user`'s."""
    kind = _check(payload.kind, KINDS, "Type")
    priority = _check(payload.priority, PRIORITIES, "Priority")
    tenant_id = payload.tenant_id or None
    if tenant_id and db.get(Tenant, tenant_id) is None:
        raise HTTPException(status_code=422, detail="Unknown customer")
    job = _find_job(db, payload.job_ref, tenant_id)
    if job is not None and not tenant_id:
        tenant_id = job.tenant_id
    # Numbers are handed out under a row lock on the highest one, so two saves never share one.
    last = db.query(SupportItem).order_by(SupportItem.number.desc()).with_for_update().first()
    item = SupportItem(
        number=(last.number if last else 0) + 1, kind=kind, title=payload.title.strip(),
        details=payload.details.strip(), product=(payload.product or "Cargora").strip()[:100],
        module=(payload.module or "").strip()[:100], priority=priority, status="open",
        tenant_id=tenant_id, job_id=job.id if job else None, job_ref=(payload.job_ref or "").strip()[:255],
        assigned_to_id=_assignee(db, payload.assigned_to_id) or default_owner_id(db),
        raised_by_id=None if raised_by else user.id, raised_by_name=(raised_by or _name(user))[:255],
        due_date=payload.due_date, source=source,
        original_text=payload.original_text.strip(),
    )
    db.add(item)
    db.flush()
    if raised_by:
        db.add(SupportItemNote(item_id=item.id, kind="created", text=f"Raised by {source}", user_name=item.raised_by_name))
    else:
        _note(db, item, user, "created", f"Raised by {source}")
    return item


# ------------------------------------------------------------------------------------ detail
@router.get("/{item_id}")
def get_item(item_id: str, db: Session = Depends(get_db), user: User = Depends(_people)) -> dict:
    item = _get(db, item_id)
    users, tenants = _names(db, [item])
    out = _row(item, users, tenants)
    out["original_text"] = item.original_text
    notes = (db.query(SupportItemNote).filter(SupportItemNote.item_id == item.id)
             .order_by(SupportItemNote.created_at, SupportItemNote.id).all())
    team = _team_ids(db, [n.user_id for n in notes])
    out["notes"] = [{
        "id": n.id, "kind": n.kind, "text": n.text, "from_status": n.from_status, "to_status": n.to_status,
        "user_name": n.user_name, "created_at": n.created_at.isoformat(),
        "to_customer": bool(n.to_customer), "by_customer": bool(n.user_id) and n.user_id not in team,
    } for n in notes]
    out["files"] = [{
        "id": f.id, "file_name": f.file_name, "content_type": f.content_type, "size": f.size,
        "user_name": f.user_name, "created_at": f.created_at.isoformat(),
    } for f in db.query(SupportItemFile).filter(SupportItemFile.item_id == item.id)
        .order_by(SupportItemFile.created_at).all()]
    job = db.get(Job, item.job_id) if item.job_id else None
    out["job"] = ({"id": job.id, "reference": job.reference, "status": job.status,
                   "erp_reason": job.erp_reason or ""} if job else None)
    return out


@router.patch("/{item_id}")
def update_item(item_id: str, payload: ItemPatch, db: Session = Depends(get_db),
                user: User = Depends(_people)) -> dict:
    item = _get(db, item_id)
    changed: list[str] = []
    sent = payload.model_dump(exclude_unset=True)
    if "kind" in sent and payload.kind:
        v = _check(payload.kind, KINDS, "Type")
        if v != item.kind:
            item.kind = v; changed.append(f"type → {v}")
    if "priority" in sent and payload.priority:
        v = _check(payload.priority, PRIORITIES, "Priority")
        if v != item.priority:
            item.priority = v; changed.append(f"priority → {v}")
    for field in ("title", "details", "product", "module"):
        if field in sent and getattr(payload, field) is not None:
            v = getattr(payload, field).strip()
            if v != getattr(item, field):
                setattr(item, field, v); changed.append(field)
    if "tenant_id" in sent or "tenant_id" in payload.clear:
        v = payload.tenant_id or None
        if v and db.get(Tenant, v) is None:
            raise HTTPException(status_code=422, detail="Unknown customer")
        if v != item.tenant_id:
            item.tenant_id = v; changed.append("customer")
    if "job_ref" in sent and payload.job_ref is not None:
        v = payload.job_ref.strip()
        if v != item.job_ref:
            job = _find_job(db, v, item.tenant_id)
            item.job_ref, item.job_id = v, job.id if job else None
            if job and not item.tenant_id:
                item.tenant_id = job.tenant_id
            changed.append("job")
    if "due_date" in sent or "due_date" in payload.clear:
        if payload.due_date != item.due_date:
            item.due_date = payload.due_date; changed.append("due date")
    newly_assigned = False
    if "assigned_to_id" in sent or "assigned_to_id" in payload.clear:
        v = _assignee(db, payload.assigned_to_id)
        if v != item.assigned_to_id:
            newly_assigned = bool(v)
            item.assigned_to_id = v
            who = _name(db.get(User, v)) if v else "nobody"
            _note(db, item, user, "assigned", f"Assigned to {who}")
    if changed:
        _note(db, item, user, "edited", "Changed " + ", ".join(changed))
    item.updated_at = datetime.now(timezone.utc)
    db.commit()
    if newly_assigned:
        _notify_assigned(item, user)
    return get_item(item.id, db, user)


@router.post("/{item_id}/status")
def set_status(item_id: str, payload: StatusIn, db: Session = Depends(get_db), user: User = Depends(_people)) -> dict:
    item = _get(db, item_id)
    new = _check(payload.status, STATUSES, "Status")
    if new == item.status:
        return get_item(item.id, db, user)
    back = _ORDER[new] < _ORDER[item.status]
    comment = payload.comment.strip()
    if back and not comment:
        raise HTTPException(status_code=422, detail="Say why it is moving back (for example: still happening on JOB-1234).")
    old = item.status
    item.status = new
    item.fixed_at = datetime.now(timezone.utc) if new == "fixed" else None
    item.archived_at = None                     # moving it (back) takes it out of the archive
    if new == "in_progress" and not item.assigned_to_id and user.role in (DEVELOPER, SUPPORT, SUPER_ADMIN):
        item.assigned_to_id = user.id          # starting work on an unassigned item takes it
    item.updated_at = datetime.now(timezone.utc)
    _note(db, item, user, "status", comment, from_status=old, to_status=new)
    db.commit()
    if back and item.assigned_to_id and item.assigned_to_id != user.id:
        _notify([item.assigned_to_id], f"{_key(item.number)} moved back to {STATUS_LABEL[new]}",
                f"{comment} - {_name(user)}", item)
    if item.from_customer and not back:
        # The customer hears it moved forward - never a move back or its reason (internal).
        from app.api.v1.customer_tickets import tell_customer
        tell_customer(db, item, f"{_key(item.number)} is fixed" if new == "fixed" else f"{_key(item.number)}: we are working on it",
                      item.title)
    return get_item(item.id, db, user)


class ArchiveIn(BaseModel):
    archived: bool = True


@router.post("/{item_id}/archive")
def archive_item(item_id: str, payload: ArchiveIn, db: Session = Depends(get_db), user: User = Depends(_people)) -> dict:
    """Archive a Fixed ticket now (it leaves the lists; Archived shows it), or bring it back to the
    Fixed list. Only Fixed tickets: an open one is still being worked on. Bringing back keeps it in
    Fixed for another ARCHIVE_AFTER_DAYS."""
    item = _get(db, item_id)
    if item.status != "fixed":
        raise HTTPException(status_code=422, detail="Only a Fixed ticket can be archived.")
    now = datetime.now(timezone.utc)
    if payload.archived:
        item.archived_at = now
        _note(db, item, user, "edited", "Archived")
    else:
        item.archived_at = None
        item.fixed_at = now
        _note(db, item, user, "edited", "Taken out of the archive")
    db.commit()
    return get_item(item.id, db, user)


@router.post("/{item_id}/comments")
def add_comment(item_id: str, payload: CommentIn, db: Session = Depends(get_db), user: User = Depends(_people)) -> dict:
    """A comment. On a ticket the customer raised, to_customer=True makes it a reply they see in
    the Cargora AI app; otherwise it is an internal note only our team sees."""
    item = _get(db, item_id)
    reply = payload.to_customer and item.from_customer
    _note(db, item, user, "comment", payload.text.strip(), to_customer=reply)
    item.updated_at = datetime.now(timezone.utc)
    db.commit()
    if reply:
        from app.api.v1.customer_tickets import tell_customer
        tell_customer(db, item, f"Cargora Support replied on {_key(item.number)}", payload.text.strip()[:200])
    return get_item(item.id, db, user)


@router.post("/{item_id}/files")
async def add_file(item_id: str, file: UploadFile = File(...), db: Session = Depends(get_db),
                   user: User = Depends(_people)) -> dict:
    item = _get(db, item_id)
    await store_file(db, item, file, user)
    return get_item(item.id, db, user)


async def store_file(db: Session, item: SupportItem, file: UploadFile, user: User) -> None:
    """Keep an uploaded screenshot / file on the item (also used by the customer tickets API)."""
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="The file is empty.")
    if len(data) > MAX_FILE_BYTES:
        raise HTTPException(status_code=400, detail="The file is larger than 15 MB.")
    name = Path(file.filename or "file").name[:200] or "file"
    path = _files_dir() / f"{uuid.uuid4().hex}{Path(name).suffix[:10]}"
    path.write_bytes(data)
    db.add(SupportItemFile(item_id=item.id, file_name=name, path=str(path),
                           content_type=(file.content_type or "").split(";")[0][:100], size=len(data),
                           user_id=user.id, user_name=_name(user)))
    item.updated_at = datetime.now(timezone.utc)
    db.commit()


@router.get("/files/{file_id}")
def get_file(file_id: str, db: Session = Depends(get_db), user: User = Depends(_people)) -> FileResponse:
    f = db.get(SupportItemFile, file_id)
    if f is None or not Path(f.path).is_file():
        raise HTTPException(status_code=404, detail="File not found")
    # A photo opens in the page; anything else (an .svg or .html could run script) still downloads.
    return FileResponse(f.path, filename=f.file_name, media_type=f.content_type or "application/octet-stream",
                        content_disposition_type="inline" if f.content_type in PHOTO_TYPES else "attachment")


# ------------------------------------------------------------------------------------ chat + voice
VOICE_LANGUAGES = ("en", "ta")                  # what the phone / web may ask for
_DEVANAGARI = re.compile(r"[\u0900-\u097F]")


@router.post("/chat/voice")
async def chat_voice(file: UploadFile = File(...), language: str = Form(""),
                     user: User = Depends(_people)) -> dict:
    return await voice_to_text(file, language, user)


async def voice_to_text(file: UploadFile, language: str, user: User) -> dict:
    """A voice note -> text (OpenAI transcription). The recording is not kept - only the text
    goes into the chat.

    language "en" or "ta" tells the model what is spoken. Without it the model guesses, and
    whisper-1 often hears Indian-accented English as Hindi and writes Hindi script - nobody on
    the desk speaks Hindi, so a guessed result in Hindi script is listened to again as English."""
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="The recording is empty. Record again.")
    if len(data) > MAX_VOICE_BYTES:
        raise HTTPException(status_code=400, detail="The recording is too long. Keep it under about 10 minutes.")
    ctype = (file.content_type or "audio/webm").split(";")[0].strip()
    ext = {"audio/mp4": ".m4a", "audio/m4a": ".m4a", "audio/x-m4a": ".m4a", "audio/aac": ".m4a",
           "audio/ogg": ".ogg", "audio/mpeg": ".mp3", "audio/wav": ".wav", "audio/webm": ".webm"}.get(ctype)
    if ext is None:      # the phone app may send a generic type - go by the file name instead
        own = Path(file.filename or "").suffix.lower()
        ext = own if own in (".m4a", ".mp4", ".ogg", ".mp3", ".wav", ".webm") else ".webm"
        ctype = {".m4a": "audio/mp4", ".mp4": "audio/mp4", ".ogg": "audio/ogg", ".mp3": "audio/mpeg",
                 ".wav": "audio/wav"}.get(ext, "audio/webm")
    lang = language.strip().lower()
    lang = lang if lang in VOICE_LANGUAGES else ""
    try:
        client = _ai_client(120)
        if client is None:
            from app.core.openai_pool import get_openai_client
            client, _key = get_openai_client(timeout=120)

        def hear(code: str) -> str:
            resp = client.audio.transcriptions.create(
                model=os.getenv("SKILL_TRANSCRIBE_MODEL", "whisper-1"),
                file=(f"note{ext}", data, ctype), prompt=_TRANSCRIBE_HINT,
                **({"language": code} if code else {}))
            return (getattr(resp, "text", "") or "").strip()

        text = hear(lang)
        if not lang and _DEVANAGARI.search(text):
            text = hear("en")
    except Exception as exc:  # noqa: BLE001
        logger.warning("support items: voice to text failed for %s", user.email, exc_info=True)
        raise HTTPException(status_code=502, detail=f"Could not turn the recording into text ({exc}). Type it instead, or try again.")
    return {"text": text}


_TRANSCRIBE_HINT = ("Software support for Cargora, Tamil and English mixed. Terms: Cargora, job, JOB, ERP, "
                    "Live IMPEX, extraction, mail intake, checklist, BL, HBL, AWB, invoice, packing list, "
                    "operator, gate keeper, Production Support, defect, requirement, SIT, production.")


def _system_prompt(db: Session) -> str:
    customers = ", ".join(t.name for t in db.query(Tenant).order_by(Tenant.name).all()) or "(none)"
    people = ", ".join(_name(u) for u in _assignable(db)) or "(none)"
    return (
        "You help Axiora's support team and developers raise ONE item for their Requirements & "
        "Defects list. Axiora's main product is Cargora: it reads shipping/customs documents that "
        "arrive by email, fills a job, and enters it into the customer's ERP (Live IMPEX). Other "
        "products: TrackContainer, iClinicalAI, MeetingClosure.\n"
        "The person writes or speaks in English, Tamil or a mix (voice turned to text, so expect "
        "spelling mistakes). Always write the draft in clear, simple English.\n\n"
        "Decide:\n"
        "- kind: 'defect' = something that should work is broken or wrong; 'requirement' = a new "
        "feature or a change to how it works. If you cannot tell, ask.\n"
        "- priority: 'blocker' = a customer's work has stopped; 'critical' = many jobs or a whole "
        "customer affected; 'high' = the person says urgent, or it keeps happening; 'medium' = "
        "default; 'low' = cosmetic / wording.\n"
        f"- module: one of {', '.join(MODULES)}.\n"
        f"- customer: one of these names if mentioned, else empty: {customers}.\n"
        "- job_ref: a job number like JOB-1A2B3C if mentioned (upper case), else empty.\n"
        f"- assign_to: one of these people only if the person asks to assign, else empty: {people}.\n"
        "- title: at most 90 characters, says what is wrong or wanted.\n"
        "- details: for a defect use the lines 'What happened:', 'Expected:', 'Where:' and "
        "'Steps:' when known; for a requirement 'What is needed:' and 'Why:'. Never invent facts "
        "that were not said - leave a line out instead.\n\n"
        "Ask a question ONLY when the item would be unclear without it (kind unclear, or what "
        "actually goes wrong unclear). One short question at a time, in simple English. Never ask "
        f"more than {MAX_QUESTIONS} questions in the whole chat. If the person asks for a change "
        "to the draft (for example 'make it critical' or 'assign to Divya'), apply it.\n\n"
        "Reply ONLY with JSON: {\"reply\": <short message shown to the person: the question, or "
        "'Here is the draft. Press Save, or tell me what to change.'>, \"ready\": <true when no "
        "question is pending>, \"draft\": {\"kind\", \"title\", \"details\", \"priority\", \"module\", "
        "\"customer\", \"job_ref\", \"assign_to\"}}. Always fill the draft with your best version so far."
    )


def ask_ai(payload: ChatIn, system: str, user: User) -> tuple[dict, int]:
    """One chat turn to the AI: the JSON it answered and how many questions it has asked so far
    (after MAX_QUESTIONS it is told to give the draft). Also used by the customer tickets API."""
    from app.core.llm import create_chat_completion_with_retry, reasoning_safe_chat_params

    msgs = [m for m in payload.messages if m.role in ("user", "assistant") and m.content.strip()][-20:]
    if not msgs or msgs[-1].role != "user":
        raise HTTPException(status_code=422, detail="Say or type what it is about.")
    asked = sum(1 for m in msgs if m.role == "assistant" and m.content.strip().endswith("?"))
    settings = get_settings()
    if not settings.openai_api_key and not os.getenv("SUPPORT_AI_OPENAI_API_KEY"):
        raise HTTPException(status_code=503, detail="The AI is not set up. Use the form instead.")
    if asked >= MAX_QUESTIONS:
        system += "\nYou have already asked enough questions: do not ask more, give the draft now with ready=true."
    model = settings.openai_model
    try:
        resp = create_chat_completion_with_retry(
            client=_ai_client(60), timeout=60, model=model,
            response_format={"type": "json_object"},
            messages=[{"role": "system", "content": system}] + [{"role": m.role, "content": m.content} for m in msgs],
            **reasoning_safe_chat_params(model, temperature=0.2, max_tokens=900),
        )
        return json.loads(resp.choices[0].message.content or "{}"), asked
    except Exception as exc:  # noqa: BLE001
        logger.warning("support items: chat failed for %s", user.email, exc_info=True)
        raise HTTPException(status_code=502, detail=f"The AI could not answer ({str(exc)[:120]}). Try again, or use the form.")


@router.post("/chat")
def chat(payload: ChatIn, db: Session = Depends(get_db), user: User = Depends(_people)) -> dict:
    """One turn of the raise-an-item chat. Returns the AI's reply, a draft card (customer, job,
    assignee matched to real records) and similar open items. Saves nothing."""
    out, asked = ask_ai(payload, _system_prompt(db), user)

    d = out.get("draft") or {}
    kind = str(d.get("kind") or "").lower()
    priority = str(d.get("priority") or "").lower()
    module = str(d.get("module") or "")
    draft = {
        "kind": kind if kind in KINDS else "defect",
        "title": str(d.get("title") or "").strip()[:300],
        "details": str(d.get("details") or "").strip(),
        "priority": priority if priority in PRIORITIES else "medium",
        "module": module if module in MODULES else "",
        "product": "Cargora", "tenant_id": None, "customer": "", "job_ref": "", "job": None,
        "assigned_to_id": None, "assigned_to": "",
    }
    cust = str(d.get("customer") or "").strip().lower()
    if cust:
        for t in db.query(Tenant).all():
            if t.name.lower() == cust or cust in t.name.lower():
                draft["tenant_id"], draft["customer"] = t.id, t.name
                break
    ref = str(d.get("job_ref") or "").strip().upper()
    if ref:
        draft["job_ref"] = ref
        job = _find_job(db, ref, draft["tenant_id"])
        if job is not None:
            t = db.get(Tenant, job.tenant_id)
            draft["job"] = {"id": job.id, "reference": job.reference, "status": job.status,
                            "erp_reason": job.erp_reason or "", "found": True}
            if not draft["tenant_id"] and t is not None:
                draft["tenant_id"], draft["customer"] = t.id, t.name
            if job.erp_reason and "ERP error:" not in draft["details"]:
                draft["details"] = (draft["details"] + f"\n\nERP error on {job.reference}: {job.erp_reason}").strip()
        else:
            draft["job"] = {"reference": ref, "found": False}
    who = str(d.get("assign_to") or "").strip().lower()
    if who:
        for u in _assignable(db):
            if who in _name(u).lower():
                draft["assigned_to_id"], draft["assigned_to"] = u.id, _name(u)
                break
    ready = bool(out.get("ready")) or asked >= MAX_QUESTIONS
    return {
        "reply": str(out.get("reply") or "").strip() or "Here is the draft. Press Save, or tell me what to change.",
        "ready": ready, "draft": draft,
        "similar": _similar(db, draft["title"], draft["details"], draft["job_ref"]) if draft["title"] else [],
    }
