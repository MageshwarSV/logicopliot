"""Customer tickets - the Help tab of the Cargora AI app (2026-12-19).

A customer's own login (operator, manager, tenant admin) raises a ticket to Axiora's support team
by chat or voice (Tamil / English), the same way our desk does, and follows it.

What a customer can see - decided 2026-12-19:
  * Anyone in the company may raise one. They see every ticket their own company raised, never
    another company's, and never the tickets our team raised internally about them.
  * On a ticket: its status changes and only our REPLIES (comments marked to_customer) plus their
    own company's comments. Internal notes, assignee, priority, move-back reasons and edits stay
    with our team.
  * Files: the ones their own company attached.

It lands in our Tickets list (support_items.py) with from_customer = True ("From customer"), and
every support phone gets a push. A customer comment pushes the assignee (or the whole desk if
nobody has it yet).

Back to the customer (step 3, 19 Dec 2026): our Reply to customer, and the ticket moving to In
Progress or Fixed, push the Cargora AI phones of the person who raised it and of anyone from their
company who wrote on it (tell_customer). Internal notes and moving back never push.

The job on a ticket (19 Dec 2026): operators name a job by whatever number they have - Cargora's
job number, the ERP job number, the BL / AWB number or an invoice number - so find_job tries each,
and every ticket shows its job's job number and BL / AWB number (job_numbers). They then check that
job in the app's Jobs tab.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import Text, cast, func, not_, or_
from sqlalchemy.orm import Session

from app.api.v1 import support_items as si
from app.core.deps import get_db, require_role
from app.core.operator_todo import _BL_KINDS, _bl_rank, erp_no
from app.models.job import Job, JobFieldValue
from app.models.support_item import (
    KINDS, PRIORITIES, STATUSES, SupportItem, SupportItemFile, SupportItemNote, archived_condition, is_archived,
)
from app.models.tenant import Tenant
from app.models.user import MANAGER, OPERATOR, TENANT_ADMIN, User

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/customer/tickets", tags=["customer-tickets"])

_customer = require_role(OPERATOR, MANAGER, TENANT_ADMIN)
TEAM_NAME = "Cargora Support"          # how our team's replies are signed to the customer


class TicketIn(BaseModel):
    kind: str = "defect"
    title: str = Field(min_length=3, max_length=300)
    details: str = ""
    priority: str = "medium"
    module: str = ""
    job_ref: str = ""
    source: str = "chat"
    original_text: str = ""


class CommentIn(BaseModel):
    text: str = Field(min_length=1, max_length=10000)


# ------------------------------------------------------------------------------------ helpers
def _tenant(user: User) -> str:
    if not user.tenant_id:
        raise HTTPException(status_code=403, detail="This login does not belong to a company.")
    return user.tenant_id


def _own(db: Session, item_id: str, user: User) -> SupportItem:
    """The ticket, only if this customer's company raised it (else 404, so ids reveal nothing)."""
    item = db.get(SupportItem, item_id)
    if item is None or not item.from_customer or item.tenant_id != _tenant(user):
        raise HTTPException(status_code=404, detail="Ticket not found")
    return item


def _company_user_ids(db: Session, tenant_id: str) -> set:
    return {r[0] for r in db.query(User.id).filter(User.tenant_id == tenant_id).all()}


def _is_invoice_no(low: str) -> bool:
    """An invoice-number field label (lower case) - the same test as the Jobs cards' invoice number."""
    return "invoice" in low and ("no" in low or "number" in low)


def find_job(db: Session, ref: str, tenant_id: str) -> Job | None:
    """The company's job a ticket names, by any number the operator has: Cargora's job number
    (JOB-1A2B3C), the ERP job number (MAA/AI/37566/26-27), or the job's BL / AWB or invoice number.
    Only this company's jobs; a live job before an archived duplicate, then the newest."""
    ref = (ref or "").strip().upper()
    if not ref:
        return None
    job = si._find_job(db, ref, tenant_id)
    if job is not None:
        return job
    newest = (Job.archived_at.isnot(None), Job.created_at.desc())
    for j in (db.query(Job).filter(Job.tenant_id == tenant_id, cast(Job.erp_captured, Text).ilike(f"%{ref}%"))
              .order_by(*newest).limit(20).all()):
        if erp_no(j).upper() == ref:
            return j
    if len(ref) < 4:            # too short to be a BL / AWB or invoice number
        return None
    hits = (db.query(JobFieldValue).join(Job, Job.id == JobFieldValue.job_id)
            .filter(JobFieldValue.tenant_id == tenant_id, Job.tenant_id == tenant_id, JobFieldValue.row_index.is_(None),
                    or_(func.upper(func.trim(JobFieldValue.corrected_value)) == ref,
                        func.upper(func.trim(JobFieldValue.extracted_value)) == ref))
            .order_by(*newest).limit(50).all())
    for fv in hits:
        low = (fv.label_name or "").lower()
        if (fv.value or "").strip().upper() == ref and (_bl_rank(low) is not None or _is_invoice_no(low)):
            return db.get(Job, fv.job_id)
    return None


def job_numbers(db: Session, job: Job) -> dict:
    """What a ticket shows of its job: Cargora's job number, the ERP job number once it is in the ERP,
    and the BL / AWB number - the house number first, like the Jobs cards."""
    bl: dict[int, tuple[str, str]] = {}
    for fv in db.query(JobFieldValue).filter(JobFieldValue.job_id == job.id, JobFieldValue.row_index.is_(None)).all():
        val = (fv.value or "").strip()
        rank = _bl_rank((fv.label_name or "").lower())
        if val and rank is not None and rank not in bl:
            bl[rank] = (_BL_KINDS[rank], val)
    bl_label, bl_no = bl[min(bl)] if bl else ("", "")
    return {"reference": job.reference, "erp_job_no": erp_no(job), "bl_label": bl_label, "bl_no": bl_no}


def _ticket_job(db: Session, i: SupportItem) -> dict | None:
    """The ticket's job numbers. A ticket raised before find_job (job_id empty) is looked up by the
    number typed on it, read-only."""
    job = db.get(Job, i.job_id) if i.job_id else (find_job(db, i.job_ref, i.tenant_id) if i.job_ref else None)
    return job_numbers(db, job) if job is not None and job.tenant_id == i.tenant_id else None


def _row(db: Session, i: SupportItem, user: User) -> dict:
    return {
        "id": i.id, "key": si._key(i.number), "kind": i.kind, "title": i.title, "details": i.details,
        "status": i.status, "job_ref": i.job_ref, "job": _ticket_job(db, i),
        "raised_by": i.raised_by_name, "mine": i.raised_by_id == user.id,
        "created_at": i.created_at.isoformat(), "updated_at": i.updated_at.isoformat(),
        "fixed_at": i.fixed_at.isoformat() if i.fixed_at else None, "archived": is_archived(i),
    }


def _thread(db: Session, item: SupportItem) -> list[dict]:
    """What the customer sees happen on the ticket: raised, status changes (no internal reason),
    our replies and their company's comments."""
    company = _company_user_ids(db, item.tenant_id)
    out = []
    for n in (db.query(SupportItemNote).filter(SupportItemNote.item_id == item.id)
              .order_by(SupportItemNote.created_at, SupportItemNote.id).all()):
        at = n.created_at.isoformat()
        if n.kind == "created":
            out.append({"id": n.id, "kind": "created", "text": "", "by": n.user_name, "at": at})
        elif n.kind == "status" and n.to_status:
            out.append({"id": n.id, "kind": "status", "to_status": n.to_status, "text": "", "by": TEAM_NAME, "at": at})
        elif n.kind == "comment" and n.to_customer:
            ours = n.user_id not in company
            out.append({"id": n.id, "kind": "reply" if ours else "comment", "text": n.text,
                        "by": TEAM_NAME if ours else n.user_name, "at": at})
    return out


def _detail(db: Session, item: SupportItem, user: User) -> dict:
    company = _company_user_ids(db, item.tenant_id)
    out = _row(db, item, user)
    out["thread"] = _thread(db, item)
    out["files"] = [{"id": f.id, "file_name": f.file_name, "content_type": f.content_type, "size": f.size,
                     "user_name": f.user_name, "created_at": f.created_at.isoformat()}
                    for f in db.query(SupportItemFile).filter(SupportItemFile.item_id == item.id)
                    .order_by(SupportItemFile.created_at).all() if f.user_id in company]
    return out


def _push_desk(item: SupportItem, title: str, body: str) -> None:
    """Assignee's phones, or every support phone while nobody has it. Tests replace this."""
    from app.core.support_app import push_to_users_later
    push_to_users_later([item.assigned_to_id] if item.assigned_to_id else None, title, body, {"ticket_id": item.id})


def _push_customer_later(user_ids: list[str], title: str, body: str, data: dict) -> None:
    """Expo push to these people's Cargora AI (operator app) phones on a background thread with its
    own DB session, so a slow Expo answer never holds up our desk. Never raises."""
    import threading

    ids = [u for u in dict.fromkeys(user_ids) if u]
    if not ids:
        return

    def run() -> None:
        from app.core.operator_app import push, tokens
        from app.db.session import SessionLocal

        db = SessionLocal()
        try:
            toks = tokens(db, ids)
            if toks:
                push(db, toks, title, body, data)
        except Exception:  # noqa: BLE001
            logger.exception("customer ticket push failed")
        finally:
            db.close()

    threading.Thread(target=run, name="customer-ticket-push", daemon=True).start()


def tell_customer(db: Session, item: SupportItem, title: str, body: str) -> None:
    """Our reply / a status change reaches the customer: the person who raised the ticket and anyone
    from their company who wrote on it. Only customer tickets. Tests replace this."""
    if not item.from_customer or not item.tenant_id:
        return
    company = _company_user_ids(db, item.tenant_id)
    wrote = {n.user_id for n in db.query(SupportItemNote).filter(SupportItemNote.item_id == item.id,
                                                                 SupportItemNote.kind == "comment").all()}
    ids = [item.raised_by_id] + sorted(u for u in wrote if u in company)
    _push_customer_later([u for u in ids if u in company], title, body, {"ticket_id": item.id})


# ------------------------------------------------------------------------------------ list / read
@router.get("")
def list_tickets(status: str | None = None, mine: bool = False, archived: bool = False, db: Session = Depends(get_db),
                 user: User = Depends(_customer)) -> dict:
    """The company's tickets, newest first, with counts per status. mine=true: only the ones I raised.
    archived=true: only the Archived ones (Fixed a week ago, or archived by our team); else they are
    left out."""
    base = db.query(SupportItem).filter(SupportItem.tenant_id == _tenant(user), SupportItem.from_customer.is_(True))
    if mine:
        base = base.filter(SupportItem.raised_by_id == user.id)
    arch = archived_condition()
    archived_count = base.filter(arch).count()
    base = base.filter(arch) if archived else base.filter(not_(arch))
    counts = {s: 0 for s in STATUSES}
    for s, n in base.with_entities(SupportItem.status, func.count(SupportItem.id)).group_by(SupportItem.status).all():
        counts[s] = n
    rows = base.filter(SupportItem.status == status) if status in STATUSES else base
    return {"items": [_row(db, i, user) for i in rows.order_by(SupportItem.number.desc()).limit(500).all()],
            "counts": counts, "archived_count": archived_count}


@router.get("/files/{file_id}")
def get_file(file_id: str, db: Session = Depends(get_db), user: User = Depends(_customer)) -> FileResponse:
    f = db.get(SupportItemFile, file_id)
    if f is None:
        raise HTTPException(status_code=404, detail="File not found")
    item = _own(db, f.item_id, user)
    if f.user_id not in _company_user_ids(db, item.tenant_id) or not Path(f.path).is_file():
        raise HTTPException(status_code=404, detail="File not found")
    return FileResponse(f.path, filename=f.file_name, media_type=f.content_type or "application/octet-stream")


@router.get("/{item_id}")
def get_ticket(item_id: str, db: Session = Depends(get_db), user: User = Depends(_customer)) -> dict:
    return _detail(db, _own(db, item_id, user), user)


# ------------------------------------------------------------------------------------ write
def _make(db: Session, user: User, *, kind: str, title: str, details: str, priority: str, module: str,
          job_ref: str, source: str, original_text: str) -> SupportItem:
    """Save a customer's ticket and tell our desk's phones."""
    tenant_id = _tenant(user)
    kind = kind if kind in KINDS else "defect"
    priority = priority if priority in PRIORITIES else "medium"
    job = find_job(db, job_ref, tenant_id)       # only their own company's jobs
    last = db.query(SupportItem).order_by(SupportItem.number.desc()).with_for_update().first()
    item = SupportItem(
        number=(last.number if last else 0) + 1, kind=kind, title=title.strip()[:300],
        details=details.strip(), product="Cargora",
        module=module.strip()[:100] if module in si.MODULES else "", priority=priority, status="open",
        tenant_id=tenant_id, job_id=job.id if job else None, job_ref=(job_ref or "").strip().upper()[:255],
        raised_by_id=user.id, raised_by_name=si._name(user), assigned_to_id=si.default_owner_id(db),
        source=source if source in ("chat", "form") else "chat",
        original_text=original_text.strip(), from_customer=True,
    )
    db.add(item)
    db.flush()
    si._note(db, item, user, "created", "Raised by the customer in the Cargora AI app")
    db.commit()
    company = db.get(Tenant, tenant_id)
    logger.info("customer tickets: %s raised %s", user.email, si._key(item.number))
    _push_desk(item, f"New customer ticket {si._key(item.number)}",
               f"{company.name if company else 'Customer'}: {item.title}")
    return item


@router.post("", status_code=201)
def create_ticket(payload: TicketIn, db: Session = Depends(get_db), user: User = Depends(_customer)) -> dict:
    item = _make(db, user, kind=payload.kind, title=payload.title, details=payload.details, priority=payload.priority,
                 module=payload.module, job_ref=payload.job_ref, source=payload.source,
                 original_text=payload.original_text)
    return _detail(db, item, user)


class QuickIn(BaseModel):
    text: str = Field("", max_length=10000)     # what they said (voice turned to text) or typed
    photos: int = Field(0, ge=0, le=20)         # how many photos the app uploads right after


@router.post("/quick", status_code=201)
def quick_ticket(payload: QuickIn, db: Session = Depends(get_db), user: User = Depends(_customer)) -> dict:
    """One tap (19 Dec 2026): voice and / or photos -> a ticket, no questions. The AI writes the title
    and details from their words in clear English (type, urgency, job number too). The AI down, or
    nothing said: the ticket still goes, with their own words or "Photo from the app". The app then
    uploads the photos to /{id}/files."""
    said = payload.text.strip()
    if not said and payload.photos <= 0:
        raise HTTPException(status_code=422, detail="Say what is wrong, or add a photo.")
    d: dict = {}
    if said:
        try:
            out, _ = si.ask_ai(si.ChatIn(messages=[{"role": "user", "content": said}]), _system_prompt()
                               + "\nThis is their only message: never ask a question. Give the draft now, "
                                 "with ready=true.", user)
            d = out.get("draft") or {}
        except HTTPException:
            d = {}          # the AI is down - their own words are the ticket
    title = str(d.get("title") or "").strip()
    details = str(d.get("details") or "").strip()
    if not title:
        first = said.splitlines()[0] if said else ""
        title = (first[:90] + ("…" if len(first) > 90 else "")) if first else "Photo from the app"
        details = said
    if len(title) < 3:
        title = f"{title} - see the photo".strip(" -") if payload.photos else f"Message: {title}"
    job_ref = str(d.get("job_ref") or "").strip().upper()
    if job_ref:
        job = find_job(db, job_ref, _tenant(user))
        if job is not None and job.tenant_id == _tenant(user) and job.erp_reason and "ERP error" not in details:
            details = (details + f"\n\nERP error on {job.reference}: {job.erp_reason}").strip()
    item = _make(db, user, kind=str(d.get("kind") or "defect").lower(), title=title, details=details,
                 priority=str(d.get("priority") or "medium").lower(), module=str(d.get("module") or ""),
                 job_ref=job_ref, source="chat", original_text=said)
    return _detail(db, item, user)


@router.post("/{item_id}/comments")
def add_comment(item_id: str, payload: CommentIn, db: Session = Depends(get_db), user: User = Depends(_customer)) -> dict:
    item = _own(db, item_id, user)
    si._note(db, item, user, "comment", payload.text.strip(), to_customer=True)
    item.updated_at = datetime.now(timezone.utc)
    if is_archived(item):
        # The customer wrote on an archived ticket ("still wrong"): back in our Fixed list, so it is seen.
        item.archived_at = None
        item.fixed_at = item.updated_at
    db.commit()
    _push_desk(item, f"{si._key(item.number)}: customer wrote", f"{si._name(user)}: {payload.text.strip()}")
    return _detail(db, item, user)


@router.post("/{item_id}/files")
async def add_file(item_id: str, file: UploadFile = File(...), db: Session = Depends(get_db),
                   user: User = Depends(_customer)) -> dict:
    item = _own(db, item_id, user)
    await si.store_file(db, item, file, user)
    return _detail(db, item, user)


# ------------------------------------------------------------------------------------ chat + voice
@router.post("/chat/voice")
async def chat_voice(file: UploadFile = File(...), language: str = Form(""), user: User = Depends(_customer)) -> dict:
    """A voice note -> text, the same as our desk's (recording not kept)."""
    return await si.voice_to_text(file, language, user)


def _system_prompt() -> str:
    # No customer list and no people: a customer's chat must not learn other customers or our staff.
    return (
        "You help a staff member of a Cargora customer (a customs / freight company) report a problem or "
        "ask for a change to Axiora's support team. Cargora reads the shipping / customs documents that "
        "arrive by email, fills a job, and enters it into the company's ERP.\n"
        "The person writes or speaks in English, Tamil or a mix (voice turned to text, so expect spelling "
        "mistakes). Always write the draft in clear, simple English. Be polite and short.\n\n"
        "Decide:\n"
        "- kind: 'defect' = something that should work is broken or wrong; 'requirement' = a new feature "
        "or a change. If you cannot tell, ask.\n"
        "- priority: 'blocker' = their work has stopped; 'critical' = many jobs affected; 'high' = urgent "
        "or keeps happening; 'medium' = default; 'low' = small / wording.\n"
        f"- module: one of {', '.join(si.MODULES)}, else empty.\n"
        "- job_ref: the number they give for the job, exactly as written (upper case): Cargora's job number "
        "like JOB-1A2B3C, the ERP job number like MAA/AI/37566/26-27, or the BL / AWB or invoice number. "
        "Else empty.\n"
        "- title: at most 90 characters, says what is wrong or wanted.\n"
        "- details: for a problem use 'What happened:', 'Expected:', 'Where:' when known; for a change "
        "'What is needed:' and 'Why:'. Never invent facts - leave a line out instead.\n\n"
        "Ask a question ONLY when the ticket would be unclear without it. One short question at a time. "
        f"Never ask more than {si.MAX_QUESTIONS} questions in the whole chat. Apply any change they ask "
        "for to the draft. Never promise a time for the fix.\n\n"
        "Reply ONLY with JSON: {\"reply\": <short message: the question, or 'Here is your ticket. Press "
        "Send to support, or tell me what to change.'>, \"ready\": <true when no question is pending>, "
        "\"draft\": {\"kind\", \"title\", \"details\", \"priority\", \"module\", \"job_ref\"}}. Always fill the "
        "draft with your best version so far."
    )


@router.post("/chat")
def chat(payload: si.ChatIn, db: Session = Depends(get_db), user: User = Depends(_customer)) -> dict:
    """One turn of the customer's raise-a-ticket chat. Saves nothing. The job is looked up only
    among their own company's jobs; 'similar' lists only their company's open tickets."""
    tenant_id = _tenant(user)
    out, asked = si.ask_ai(payload, _system_prompt(), user)
    d = out.get("draft") or {}
    kind = str(d.get("kind") or "").lower()
    priority = str(d.get("priority") or "").lower()
    module = str(d.get("module") or "")
    draft = {
        "kind": kind if kind in KINDS else "defect",
        "title": str(d.get("title") or "").strip()[:300],
        "details": str(d.get("details") or "").strip(),
        "priority": priority if priority in PRIORITIES else "medium",
        "module": module if module in si.MODULES else "",
        "job_ref": "", "job": None,
    }
    ref = str(d.get("job_ref") or "").strip().upper()
    if ref:
        draft["job_ref"] = ref
        job = find_job(db, ref, tenant_id)
        draft["job"] = ({"id": job.id, "reference": job.reference, "status": job.status, "found": True}
                        if job is not None and job.tenant_id == tenant_id else {"reference": ref, "found": False})
        if job is not None and job.tenant_id == tenant_id and job.erp_reason and "ERP error" not in draft["details"]:
            draft["details"] = (draft["details"] + f"\n\nERP error on {job.reference}: {job.erp_reason}").strip()
    return {
        "reply": str(out.get("reply") or "").strip() or "Here is your ticket. Press Send to support, or tell me what to change.",
        "ready": bool(out.get("ready")) or asked >= si.MAX_QUESTIONS, "draft": draft,
        "similar": si._similar(db, draft["title"], draft["details"], draft["job_ref"], customer_of=tenant_id)
        if draft["title"] else [],
    }
