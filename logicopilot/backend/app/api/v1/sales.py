"""Sales portal API (2026-12-05) - Axiora's own pipeline of customs brokers to win as customers.
Only the `sales` role and the Super Admin (app/models/sales.py). Mobile-first: every step is one call.

  GET  /sales/today                       calls due, appointments today, late follow-ups (mine first)
  GET  /sales/leads                       the list (search, stage, owner), best score first
  POST /sales/leads                       add a lead by hand (a duplicate phone / company is refused, with the one we have)
  POST /sales/leads/import                many leads at once (the collecting agent, a list) - duplicates skipped
  GET  /sales/leads/{id}                  one lead with its calls, notes and meetings
  PATCH /sales/leads/{id}                 change its details
  POST /sales/leads/{id}/call             the outcome of a call (one tap) - moves the stage
  POST /sales/leads/{id}/qualify          streams (yes / no) + total jobs a month, ERP, staff, decision maker
  POST /sales/leads/{id}/appointments     book a meeting for someone
  PATCH /sales/appointments/{id}          the meeting happened (or not)
  POST /sales/leads/{id}/stage            pilot / won / lost (with a reason) by hand
  POST /sales/leads/{id}/note             a note
  GET  /sales/appointments                the calendar
  GET  /sales/team                        who can own a lead / go to a meeting
  GET  /sales/analysis                    market size, pipeline value, conversion, lost reasons
  GET  /sales/collect                     the collecting agent: is it set up, its last runs
  POST /sales/collect                     start a run (Super Admin) - Google Maps (free cap) / OpenStreetMap + websites
  POST /sales/leads/parse-pdf             read the Customs licensed-broker list PDF into rows (then import)
  GET  /sales/focus                       the phone: Focus leads in the order to work them (app/core/sales_goal.py)
  POST /sales/leads/{id}/next             the phone's one big button: book demo / owner said yes / won
  GET  /sales/goal                        the scoreboard (won / target, steps, demos this week, referrers)
  PUT  /sales/goal                        change the target, dates, who may mark Won (Super Admin)
  GET  /sales/push                        phone notifications: are they set up, the server's public key, mine on?
  POST /sales/push                        turn this phone's notifications on / off, or send it a test"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy import or_
from sqlalchemy.orm import Session, sessionmaker

from app.core.deps import get_db, require_role
from app.core import sales_collector, sales_goal, sales_push
from app.core.config import get_settings
from app.models.sales import STAGES, STREAMS, SalesActivity, SalesAppointment, SalesCollectRun, SalesLead, SalesPushSubscription
from app.models.user import SALES, SUPER_ADMIN, User

router = APIRouter(prefix="/sales", tags=["sales"])
_team = require_role(SALES, SUPER_ADMIN)
IST = ZoneInfo("Asia/Kolkata")

# The money in a lead: jobs a month x pages a job x price a page. PAGES_PER_JOB is an assumption
# until we know the customer's own documents; shown as such on the analysis page.
PAGES_PER_JOB = 10
PRICE_PER_PAGE = 2.50
OUTCOMES = ("no_answer", "busy", "call_back", "interested", "not_interested", "wrong_number")
OPEN_STAGES = ("new", "called", "qualified", "appointment", "demo", "pilot")


def _sessions(db: Session) -> sessionmaker:
    """A session factory on the same database, for work after the reply (BackgroundTasks)."""
    return sessionmaker(bind=db.get_bind(), autoflush=False)


def _name(u: User) -> str:
    return u.full_name or u.email


def company_key(name: str) -> str:
    """"M/s. ABC Logistics Pvt. Ltd." and "abc logistics private limited" are the same company."""
    s = re.sub(r"[^a-z0-9 ]", " ", (name or "").lower())
    s = re.sub(r"\b(m s|ms|pvt|private|ltd|limited|llp|the|co|company|and)\b", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def phone_key(phone: str) -> str:
    """The last 10 digits: +91 98400 12345, 098400-12345 and 9840012345 are one number."""
    d = re.sub(r"\D", "", phone or "")
    return d[-10:] if len(d) >= 10 else d


def jobs_total(lead: SalesLead) -> int:
    """The total jobs a month. Leads answered before 2026-12-05 had a number per stream: their sum."""
    if lead.jobs_month is not None:
        return lead.jobs_month
    return sum(v for v in (lead.streams or {}).values() if isinstance(v, int) and not isinstance(v, bool))


def monthly_value(lead: SalesLead) -> float:
    return round(jobs_total(lead) * PAGES_PER_JOB * PRICE_PER_PAGE, 2)


def score(lead: SalesLead) -> int:
    """Who to call first: volume (up to 50), Live IMPEX / Softlink (20 - our robot already works
    there), Air Import (10 - our templates fit), interest (hot 20 / warm 10). Lost / do-not-call = 0."""
    if lead.stage == "lost" or lead.do_not_call:
        return 0
    s = min(jobs_total(lead) // 10, 50)
    if re.search(r"impex|softlink", lead.erp or "", re.I):
        s += 20
    if (lead.streams or {}).get("Air Import"):
        s += 10
    s += {"hot": 20, "warm": 10}.get(lead.interest, 0)
    return s


def _hot_focus(lead: SalesLead, old_interest: str) -> None:
    """A lead that just became hot goes into the phone's Focus (anyone can take it out again)."""
    if lead.interest == "hot" and old_interest != "hot" and lead.stage not in ("won", "lost"):
        lead.focus = True


def _log(db: Session, lead: SalesLead, user: User, kind: str, note: str = "", outcome: str = "") -> None:
    db.add(SalesActivity(lead_id=lead.id, kind=kind, outcome=outcome, note=note, by_id=user.id, by_name=_name(user)))


def _move(db: Session, lead: SalesLead, user: User, stage: str) -> None:
    """Forward only, except won / lost (a lead never slips back by itself)."""
    if stage == lead.stage:
        return
    if stage not in ("won", "lost") and lead.stage in STAGES and STAGES.index(stage) < STAGES.index(lead.stage):
        return
    _log(db, lead, user, "stage", f"{lead.stage} -> {stage}")
    lead.stage = stage


def _aware(d: datetime) -> datetime:
    """SQLite hands back naive datetimes (stored as UTC); Postgres aware ones."""
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _iso(d: datetime | None) -> str | None:
    if d is None:
        return None
    return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).isoformat()


def lead_out(lead: SalesLead) -> dict:
    return {
        "id": lead.id, "company": lead.company, "cb_license": lead.cb_license, "city": lead.city, "area": lead.area,
        "address": lead.address, "phone": lead.phone, "alt_phone": lead.alt_phone, "email": lead.email,
        "website": lead.website, "contact_name": lead.contact_name, "contact_role": lead.contact_role,
        "source": lead.source, "source_ref": lead.source_ref, "stage": lead.stage, "owner_id": lead.owner_id,
        "owner_name": lead.owner_name, "streams": lead.streams or {}, "jobs_month": lead.jobs_month, "focus": bool(lead.focus),
        "referred_by": lead.referred_by or "", "won_at": _iso(lead.won_at), "step": sales_goal.step_of(lead.stage), "jobs_total": jobs_total(lead), "erp": lead.erp,
        "data_entry_staff": lead.data_entry_staff, "decision_maker": lead.decision_maker, "interest": lead.interest,
        "next_action_at": _iso(lead.next_action_at), "next_action_note": lead.next_action_note,
        "lost_reason": lead.lost_reason, "do_not_call": lead.do_not_call, "notes": lead.notes, "score": lead.score,
        "monthly_value": monthly_value(lead), "created_by_name": lead.created_by_name,
        "created_at": _iso(lead.created_at), "updated_at": _iso(lead.updated_at),
    }


def appt_out(a: SalesAppointment, lead: SalesLead | None = None) -> dict:
    out = {"id": a.id, "lead_id": a.lead_id, "at": _iso(a.at), "place": a.place, "with_id": a.with_id,
           "with_name": a.with_name, "booked_by_name": a.booked_by_name, "status": a.status, "note": a.note,
           "outcome_note": a.outcome_note}
    if lead is not None:
        out.update({"company": lead.company, "phone": lead.phone, "contact_name": lead.contact_name,
                    "address": lead.address, "stage": lead.stage})
    return out


def _lead(db: Session, lead_id: str) -> SalesLead:
    lead = db.get(SalesLead, lead_id)
    if lead is None:
        raise HTTPException(status_code=404, detail="No such lead")
    return lead


def _duplicate(db: Session, company: str, phone: str, exclude: str | None = None) -> SalesLead | None:
    ck, pk = company_key(company), phone_key(phone)
    conds = []
    if ck:
        conds.append(SalesLead.company_key == ck)
    if len(pk) >= 8:
        conds.append(SalesLead.phone_key == pk)
    if not conds:
        return None
    q = db.query(SalesLead).filter(or_(*conds))
    if exclude:
        q = q.filter(SalesLead.id != exclude)
    return q.first()


def _clean_streams(streams: dict | None) -> dict:
    """{stream: yes}. A yes is true / "yes"; a number (older lists, imports) is kept as that stream's jobs."""
    out: dict = {}
    for k, v in (streams or {}).items():
        if k in STREAMS:
            if isinstance(v, bool) or (isinstance(v, str) and v.strip().lower() in ("yes", "y", "true", "no", "n", "false", "")):
                if v is True or (isinstance(v, str) and v.strip().lower() in ("yes", "y", "true")):
                    out[k] = True
                continue
            try:
                n = int(v or 0)
            except (TypeError, ValueError):
                raise HTTPException(status_code=400, detail=f"Jobs per month for {k} must be a number.")
            if n < 0:
                raise HTTPException(status_code=400, detail=f"Jobs per month for {k} cannot be negative.")
            if n:
                out[k] = n
    return out


# ------------------------------------------------------------------ leads

class LeadIn(BaseModel):
    company: str
    phone: str = ""
    cb_license: str = ""
    city: str = "Chennai"
    area: str = ""
    address: str = ""
    alt_phone: str = ""
    email: str = ""
    website: str = ""
    contact_name: str = ""
    contact_role: str = ""
    notes: str = ""
    owner_id: str | None = None
    source_ref: str = ""
    streams: dict | None = None
    jobs_month: int | None = None
    erp: str = ""
    referred_by: str = ""
    focus: bool | None = None          # not given: on for a hot or referred lead
    interest: str = ""


_SIMPLE = ("cb_license", "city", "area", "address", "alt_phone", "email", "website", "contact_name", "contact_role",
           "notes", "source_ref", "erp")


def _new_lead(db: Session, data: LeadIn, user: User, source: str) -> SalesLead:
    lead = SalesLead(company=data.company.strip()[:255], company_key=company_key(data.company), phone=data.phone.strip()[:50],
                     phone_key=phone_key(data.phone), source=source, created_by_name=_name(user))
    for k in _SIMPLE:
        setattr(lead, k, (getattr(data, k) or "").strip())
    lead.city = lead.city or "Chennai"
    lead.streams = _clean_streams(data.streams)
    lead.jobs_month = data.jobs_month if data.jobs_month and data.jobs_month > 0 else None
    lead.referred_by = (data.referred_by or "").strip()[:255]
    if lead.referred_by and source == "manual":
        lead.source = "referral"
    if data.interest in ("hot", "warm", "cold"):
        lead.interest = data.interest
    lead.focus = data.focus if data.focus is not None else (lead.interest == "hot" or bool(lead.referred_by))
    owner = db.get(User, data.owner_id) if data.owner_id else (user if user.role == SALES else None)
    if owner is not None and owner.role in (SALES, SUPER_ADMIN):
        lead.owner_id, lead.owner_name = owner.id, _name(owner)
    lead.score = score(lead)
    db.add(lead)
    db.flush()
    _log(db, lead, user, "added", f"Added ({source})")
    return lead


@router.post("/leads")
def add_lead(payload: LeadIn, db: Session = Depends(get_db), user: User = Depends(_team)) -> dict:
    """A lead added by hand: company and phone are enough. A company or phone we already have is
    refused (409) with that lead, so nobody calls the same broker twice."""
    if not payload.company.strip():
        raise HTTPException(status_code=400, detail="Give the company name.")
    dup = _duplicate(db, payload.company, payload.phone)
    if dup is not None:
        raise HTTPException(status_code=409, detail={
            "message": f"Already a lead: {dup.company}" + (f" (owned by {dup.owner_name})" if dup.owner_name else ""),
            "lead": lead_out(dup)})
    lead = _new_lead(db, payload, user, "manual")
    db.commit()
    return lead_out(lead)


class ImportIn(BaseModel):
    leads: list[LeadIn]
    source: str = "agent"


# What a later source may fill in on a lead we already have - only where it is still blank.
_FILLABLE = ("cb_license", "email", "website", "address", "area", "alt_phone", "contact_name", "contact_role", "erp",
             "referred_by")


def _fill_blanks(db: Session, lead: SalesLead, item: LeadIn, user: User, source: str) -> list[str]:
    """A duplicate from the agent or a list adds what we did not know (a licence number from the
    Customs list, an email from the website) - never overwrites, never touches a do-not-call lead."""
    if lead.do_not_call:
        return []
    filled = []
    if not lead.phone and item.phone.strip():
        lead.phone, lead.phone_key = item.phone.strip()[:50], phone_key(item.phone)
        filled.append("phone")
    for k in _FILLABLE:
        new = (getattr(item, k) or "").strip()
        if new and not getattr(lead, k) and not (k == "alt_phone" and phone_key(new) == lead.phone_key):
            setattr(lead, k, new)
            filled.append(k)
    if item.jobs_month and item.jobs_month > 0 and jobs_total(lead) == 0:
        lead.jobs_month = item.jobs_month
        filled.append("jobs a month")
    if item.interest in ("hot", "warm", "cold") and not lead.interest:
        lead.interest = item.interest
        _hot_focus(lead, "")
        filled.append("interest")
    if item.notes.strip() and item.notes.strip() not in (lead.notes or ""):
        lead.notes = f"{lead.notes}\n{item.notes.strip()}".strip()
        filled.append("notes")
    if filled:
        lead.score = score(lead)
        _log(db, lead, user, "note", f"Details added ({source}): {', '.join(filled)}")
    return filled


def import_rows(db: Session, items: list[LeadIn], user: User, source: str) -> dict:
    """The one import path (Import page, collecting agent): a new company is added; a duplicate
    (same company or phone, here already or earlier in the same list) only fills blank details."""
    added, updated, skipped = 0, 0, []
    for item in items:
        if not item.company.strip():
            continue
        dup = _duplicate(db, item.company, item.phone)
        if dup is not None:
            if _fill_blanks(db, dup, item, user, source):
                updated += 1
            else:
                skipped.append({"company": item.company, "same_as": dup.company})
            db.flush()
            continue
        _new_lead(db, item, user, source)
        added += 1
        db.flush()
    db.commit()
    return {"added": added, "updated": updated, "skipped": len(skipped), "skipped_list": skipped[:200]}


@router.post("/leads/import")
def import_leads(payload: ImportIn, db: Session = Depends(get_db), user: User = Depends(_team)) -> dict:
    """Many leads at once - from the collecting agent or a list (e.g. the Customs licence list:
    company + cb_license). A duplicate is never added twice; it only fills details still blank."""
    source = payload.source if payload.source in ("agent", "import") else "import"
    return import_rows(db, payload.leads, user, source)


@router.get("/leads")
def list_leads(q: str = "", stage: str = "", owner: str = "", db: Session = Depends(get_db), _u: User = Depends(_team)) -> dict:
    query = db.query(SalesLead)
    if stage == "open":
        query = query.filter(SalesLead.stage.in_(OPEN_STAGES))
    elif stage:
        query = query.filter(SalesLead.stage == stage)
    if owner == "none":
        query = query.filter(SalesLead.owner_id.is_(None))
    elif owner:
        query = query.filter(SalesLead.owner_id == owner)
    rows = query.order_by(SalesLead.score.desc(), SalesLead.created_at.desc()).limit(2000).all()
    if q.strip():
        words = q.lower().split()
        rows = [r for r in rows if all(w in f"{r.company} {r.phone} {r.contact_name} {r.area} {r.cb_license} {r.erp}".lower() for w in words)]
    counts = Counter(s for (s,) in db.query(SalesLead.stage).all())
    return {"leads": [lead_out(r) for r in rows[:500]], "total": len(rows), "stages": {s: counts.get(s, 0) for s in STAGES}}


@router.get("/leads/{lead_id}")
def get_lead(lead_id: str, db: Session = Depends(get_db), _u: User = Depends(_team)) -> dict:
    lead = _lead(db, lead_id)
    acts = db.query(SalesActivity).filter(SalesActivity.lead_id == lead.id).order_by(SalesActivity.created_at.desc()).all()
    appts = db.query(SalesAppointment).filter(SalesAppointment.lead_id == lead.id).order_by(SalesAppointment.at.desc()).all()
    return {**lead_out(lead),
            "activities": [{"id": a.id, "kind": a.kind, "outcome": a.outcome, "note": a.note, "by": a.by_name,
                            "at": _iso(a.created_at)} for a in acts],
            "appointments": [appt_out(a) for a in appts]}


class LeadPatch(BaseModel):
    company: str | None = None
    phone: str | None = None
    cb_license: str | None = None
    city: str | None = None
    area: str | None = None
    address: str | None = None
    alt_phone: str | None = None
    email: str | None = None
    website: str | None = None
    contact_name: str | None = None
    contact_role: str | None = None
    notes: str | None = None
    erp: str | None = None
    owner_id: str | None = None
    do_not_call: bool | None = None
    interest: str | None = None
    next_action_at: datetime | None = None
    next_action_note: str | None = None
    focus: bool | None = None
    referred_by: str | None = None


@router.patch("/leads/{lead_id}")
def patch_lead(lead_id: str, payload: LeadPatch, background: BackgroundTasks, db: Session = Depends(get_db),
               user: User = Depends(_team)) -> dict:
    lead = _lead(db, lead_id)
    old_owner, old_interest = lead.owner_id, lead.interest
    data = payload.model_dump(exclude_unset=True)
    if "company" in data or "phone" in data:
        dup = _duplicate(db, data.get("company", lead.company), data.get("phone", lead.phone), exclude=lead.id)
        if dup is not None:
            raise HTTPException(status_code=409, detail={"message": f"Already a lead: {dup.company}", "lead": lead_out(dup)})
    if "owner_id" in data:
        owner = db.get(User, data.pop("owner_id")) if payload.owner_id else None
        if payload.owner_id and (owner is None or owner.role not in (SALES, SUPER_ADMIN)):
            raise HTTPException(status_code=400, detail="That person is not on the sales team.")
        lead.owner_id, lead.owner_name = (owner.id, _name(owner)) if owner else (None, "")
    if "interest" in data and data["interest"] not in ("", "hot", "warm", "cold"):
        raise HTTPException(status_code=400, detail="Interest is hot, warm or cold.")
    for k, v in data.items():
        setattr(lead, k, v.strip() if isinstance(v, str) else v)
    lead.company_key, lead.phone_key = company_key(lead.company), phone_key(lead.phone)
    if data.get("do_not_call"):
        _log(db, lead, user, "note", "Marked: do not call")
    if "focus" not in data:
        _hot_focus(lead, old_interest)
    elif data["focus"] is not None:
        _log(db, lead, user, "note", "Added to Focus" if data["focus"] else "Taken out of Focus")
    lead.score = score(lead)
    db.commit()
    if lead.owner_id and lead.owner_id != old_owner and lead.owner_id != user.id:
        background.add_task(sales_push.notify_later, _sessions(db), [lead.owner_id], "A lead for you",
                            f"{_name(user)} gave you {lead.company}.", f"/sales/lead/{lead.id}", f"lead-{lead.id}")
    return lead_out(lead)


class CallIn(BaseModel):
    outcome: str
    note: str = ""
    call_back_at: datetime | None = None


@router.post("/leads/{lead_id}/call")
def log_call(lead_id: str, payload: CallIn, db: Session = Depends(get_db), user: User = Depends(_team)) -> dict:
    """One tap after a call. no_answer / busy: try again tomorrow. call_back: on the given time.
    interested: next is the 5 questions. not_interested / wrong_number: lost (do-not-call stays the
    caller's choice)."""
    if payload.outcome not in OUTCOMES:
        raise HTTPException(status_code=400, detail="Unknown call outcome.")
    lead = _lead(db, lead_id)
    _log(db, lead, user, "call", payload.note.strip(), payload.outcome)
    now = datetime.now(timezone.utc)
    if lead.owner_id is None and user.role == SALES:
        lead.owner_id, lead.owner_name = user.id, _name(user)
    if payload.outcome in ("no_answer", "busy"):
        _move(db, lead, user, "called")
        tomorrow = datetime.combine(datetime.now(IST).date() + timedelta(days=1), time(11, 0), IST)
        lead.next_action_at, lead.next_action_note = tomorrow, "Call again" + (" (busy)" if payload.outcome == "busy" else " (no answer)")
    elif payload.outcome == "call_back":
        if payload.call_back_at is None:
            raise HTTPException(status_code=400, detail="When should we call back?")
        _move(db, lead, user, "called")
        lead.next_action_at, lead.next_action_note = payload.call_back_at, payload.note.strip()[:500] or "Call back"
    elif payload.outcome == "interested":
        _move(db, lead, user, "called")
        lead.interest = lead.interest or "warm"
        lead.next_action_at, lead.next_action_note = now, "Ask the 5 questions and book a meeting"
    else:
        lead.lost_reason = "Not interested" if payload.outcome == "not_interested" else "Wrong number"
        _move(db, lead, user, "lost")
        lead.next_action_at, lead.next_action_note = None, ""
    lead.score = score(lead)
    db.commit()
    return lead_out(lead)


class QualifyIn(BaseModel):
    streams: dict
    jobs_month: int | None = None
    erp: str = ""
    data_entry_staff: int | None = None
    decision_maker: str = ""
    contact_name: str | None = None
    contact_role: str | None = None
    interest: str = ""
    note: str = ""


@router.post("/leads/{lead_id}/qualify")
def qualify(lead_id: str, payload: QualifyIn, db: Session = Depends(get_db), user: User = Depends(_team)) -> dict:
    """The 5 questions: which streams (yes / no) and the total jobs a month, ERP, data-entry staff,
    decision maker, interest."""
    lead = _lead(db, lead_id)
    lead.streams = _clean_streams(payload.streams)
    if not lead.streams:
        raise HTTPException(status_code=400, detail="Pick at least one: Air Import, Air Export, Sea Import or Sea Export.")
    if payload.jobs_month is not None:
        if payload.jobs_month <= 0:
            raise HTTPException(status_code=400, detail="Total jobs a month must be more than 0.")
        lead.jobs_month = payload.jobs_month
    elif any(v is True for v in lead.streams.values()):
        raise HTTPException(status_code=400, detail="Give the total jobs a month.")
    else:
        lead.jobs_month = None              # an older screen: a number per stream
    lead.erp = payload.erp.strip()
    lead.data_entry_staff = payload.data_entry_staff
    lead.decision_maker = payload.decision_maker.strip()
    for k in ("contact_name", "contact_role"):
        if getattr(payload, k) is not None:
            setattr(lead, k, getattr(payload, k).strip())
    old_interest = lead.interest
    if payload.interest in ("hot", "warm", "cold"):
        lead.interest = payload.interest
    _hot_focus(lead, old_interest)
    summary = ", ".join(lead.streams) + f" - {jobs_total(lead)} jobs/month"
    _log(db, lead, user, "note", f"Qualified: {summary}; ERP {lead.erp or '?'}; {lead.data_entry_staff or '?'} data-entry staff"
         + (f"; {payload.note.strip()}" if payload.note.strip() else ""))
    _move(db, lead, user, "qualified")
    lead.next_action_at, lead.next_action_note = datetime.now(timezone.utc), "Book a meeting"
    lead.score = score(lead)
    db.commit()
    return lead_out(lead)


class AppointmentIn(BaseModel):
    at: datetime
    with_id: str | None = None
    place: str = ""
    note: str = ""


@router.post("/leads/{lead_id}/appointments")
def book(lead_id: str, payload: AppointmentIn, background: BackgroundTasks, db: Session = Depends(get_db),
         user: User = Depends(_team)) -> dict:
    lead = _lead(db, lead_id)
    who = db.get(User, payload.with_id) if payload.with_id else user
    if who is None or who.role not in (SALES, SUPER_ADMIN):
        raise HTTPException(status_code=400, detail="Pick who goes to the meeting.")
    a = SalesAppointment(lead_id=lead.id, at=payload.at, place=(payload.place or lead.address).strip()[:500],
                         with_id=who.id, with_name=_name(who), booked_by_name=_name(user), note=payload.note.strip())
    db.add(a)
    when = payload.at.astimezone(IST).strftime("%d %b %I:%M %p")
    _log(db, lead, user, "meeting", f"Meeting booked for {_name(who)} on {when}" + (f" - {a.note}" if a.note else ""))
    _move(db, lead, user, "appointment")
    lead.next_action_at, lead.next_action_note = payload.at, f"Meeting ({_name(who)})"
    db.commit()
    if who.id != user.id:
        background.add_task(sales_push.notify_later, _sessions(db), [who.id], "Meeting booked for you",
                            f"{lead.company}, {when}" + (f" - {a.place}" if a.place else ""), f"/sales/lead/{lead.id}",
                            f"meet-{a.id}")
    return appt_out(a, lead)


class AppointmentPatch(BaseModel):
    status: str
    outcome_note: str = ""
    interest: str = ""
    at: datetime | None = None


@router.patch("/appointments/{appt_id}")
def appointment_done(appt_id: str, payload: AppointmentPatch, db: Session = Depends(get_db), user: User = Depends(_team)) -> dict:
    """done -> the lead is at "demo done"; no_show / cancelled -> the lead needs a new meeting;
    planned with a new time = moved."""
    a = db.get(SalesAppointment, appt_id)
    if a is None:
        raise HTTPException(status_code=404, detail="No such meeting")
    if payload.status not in ("planned", "done", "cancelled", "no_show"):
        raise HTTPException(status_code=400, detail="Unknown meeting status.")
    lead = _lead(db, a.lead_id)
    a.status, a.outcome_note = payload.status, payload.outcome_note.strip()
    if payload.status == "planned" and payload.at:
        a.at = payload.at
        lead.next_action_at = payload.at
        _log(db, lead, user, "meeting", f"Meeting moved to {payload.at.astimezone(IST).strftime('%d %b %I:%M %p')}")
    elif payload.status == "done":
        old_interest = lead.interest
        if payload.interest in ("hot", "warm", "cold"):
            lead.interest = payload.interest
        _hot_focus(lead, old_interest)
        _log(db, lead, user, "meeting", "Meeting done" + (f": {a.outcome_note}" if a.outcome_note else ""))
        _move(db, lead, user, "demo")
        lead.next_action_at, lead.next_action_note = datetime.now(timezone.utc) + timedelta(days=2), "Follow up after the meeting"
    else:
        _log(db, lead, user, "meeting", ("No show" if payload.status == "no_show" else "Meeting cancelled")
             + (f": {a.outcome_note}" if a.outcome_note else ""))
        lead.next_action_at, lead.next_action_note = datetime.now(timezone.utc), "Book a new meeting"
    lead.score = score(lead)
    db.commit()
    return appt_out(a, lead)


class StageIn(BaseModel):
    stage: str
    lost_reason: str = ""
    note: str = ""


@router.post("/leads/{lead_id}/stage")
def set_stage(lead_id: str, payload: StageIn, db: Session = Depends(get_db), user: User = Depends(_team)) -> dict:
    """By hand: pilot / won / lost (lost needs a reason), or back to an earlier stage to correct a slip."""
    if payload.stage not in STAGES:
        raise HTTPException(status_code=400, detail="Unknown stage.")
    lead = _lead(db, lead_id)
    if payload.stage == "lost" and not payload.lost_reason.strip():
        raise HTTPException(status_code=400, detail="Why was it lost?")
    if payload.stage == "won" and lead.stage != "won" and not sales_goal.can_mark_won(sales_goal.get_goal(db), user):
        raise HTTPException(status_code=403, detail=f"Only {_won_by_names(db)} can mark a lead Won.")
    old = lead.stage
    lead.stage = payload.stage
    if payload.stage == "won" and old != "won":
        lead.won_at, lead.focus = datetime.now(timezone.utc), False
    elif payload.stage != "won":
        lead.won_at = None
    if payload.stage == "lost":
        lead.focus = False
    lead.lost_reason = payload.lost_reason.strip() if payload.stage == "lost" else ""
    _log(db, lead, user, "stage", f"{old} -> {payload.stage}" + (f" ({lead.lost_reason})" if lead.lost_reason else "")
         + (f": {payload.note.strip()}" if payload.note.strip() else ""))
    if payload.stage in ("won", "lost"):
        lead.next_action_at, lead.next_action_note = None, ""
    lead.score = score(lead)
    db.commit()
    return lead_out(lead)


class NoteIn(BaseModel):
    note: str


@router.post("/leads/{lead_id}/note")
def add_note(lead_id: str, payload: NoteIn, db: Session = Depends(get_db), user: User = Depends(_team)) -> dict:
    lead = _lead(db, lead_id)
    if not payload.note.strip():
        raise HTTPException(status_code=400, detail="Write the note.")
    _log(db, lead, user, "note", payload.note.strip())
    db.commit()
    return get_lead(lead_id, db, user)


# ------------------------------------------------------------------ today, calendar, team

def _day_bounds(day: datetime) -> tuple[datetime, datetime]:
    start = datetime.combine(day.date(), time(0, 0), IST)
    return start, start + timedelta(days=1)


@router.get("/today")
def today(db: Session = Depends(get_db), user: User = Depends(_team)) -> dict:
    """What to do today: calls due (new leads and follow-ups up to today, mine and unowned first),
    meetings today, and follow-ups already late."""
    start, end = _day_bounds(datetime.now(IST))
    open_q = db.query(SalesLead).filter(SalesLead.stage.in_(OPEN_STAGES), SalesLead.do_not_call.is_(False))
    due = open_q.filter(SalesLead.next_action_at.isnot(None), SalesLead.next_action_at < end).all()
    late = [r for r in due if _aware(r.next_action_at) < start]
    fresh = open_q.filter(SalesLead.stage == "new", SalesLead.next_action_at.is_(None)).order_by(SalesLead.score.desc()).limit(30).all()
    mine = lambda r: (0 if r.owner_id == user.id else 1 if r.owner_id is None else 2, -r.score)   # noqa: E731
    meetings = (db.query(SalesAppointment).filter(SalesAppointment.at >= start, SalesAppointment.at < end,
                                                   SalesAppointment.status == "planned").order_by(SalesAppointment.at).all())
    leads = {r.id: r for r in db.query(SalesLead).filter(SalesLead.id.in_({m.lead_id for m in meetings})).all()} if meetings else {}
    return {"due": [lead_out(r) for r in sorted(due, key=mine) if r not in late], "late": [lead_out(r) for r in sorted(late, key=mine)],
            "new": [lead_out(r) for r in sorted(fresh, key=mine)],
            "meetings": [appt_out(m, leads.get(m.lead_id)) for m in meetings], "me": user.id}


@router.get("/appointments")
def appointments(days: int = 30, mine: bool = False, db: Session = Depends(get_db), user: User = Depends(_team)) -> dict:
    start, _ = _day_bounds(datetime.now(IST) - timedelta(days=7))
    q = db.query(SalesAppointment).filter(SalesAppointment.at >= start, SalesAppointment.at < start + timedelta(days=days + 7))
    if mine:
        q = q.filter(SalesAppointment.with_id == user.id)
    rows = q.order_by(SalesAppointment.at).all()
    leads = {r.id: r for r in db.query(SalesLead).filter(SalesLead.id.in_({a.lead_id for a in rows})).all()} if rows else {}
    return {"appointments": [appt_out(a, leads.get(a.lead_id)) for a in rows]}


@router.get("/team")
def team(db: Session = Depends(get_db), _u: User = Depends(_team)) -> dict:
    rows = db.query(User).filter(User.role.in_((SALES, SUPER_ADMIN)), User.is_active.is_(True)).order_by(User.full_name).all()
    return {"team": [{"id": u.id, "name": _name(u), "role": u.role} for u in rows]}


# ------------------------------------------------------------------ analysis

@router.get("/analysis")
def analysis(db: Session = Depends(get_db), _u: User = Depends(_team)) -> dict:
    """Market size (qualified leads' jobs x PAGES_PER_JOB x PRICE_PER_PAGE), pipeline value per stage,
    streams and ERPs seen, calls -> meetings per person, lost reasons."""
    leads = db.query(SalesLead).all()
    by_stage: dict[str, dict] = {s: {"count": 0, "monthly_value": 0.0, "jobs": 0} for s in STAGES}
    streams: Counter = Counter()
    stream_leads: Counter = Counter()
    erps: Counter = Counter()
    lost: Counter = Counter()
    known = 0
    for r in leads:
        st = by_stage.setdefault(r.stage, {"count": 0, "monthly_value": 0.0, "jobs": 0})
        st["count"] += 1
        st["jobs"] += jobs_total(r)
        st["monthly_value"] = round(st["monthly_value"] + monthly_value(r), 2)
        for k, v in (r.streams or {}).items():
            if isinstance(v, int) and not isinstance(v, bool):
                streams[k] += v                 # jobs per stream: only older answers had them
            stream_leads[k] += 1
        if jobs_total(r):
            known += 1
        if r.erp:
            erps[r.erp.strip()] += 1
        if r.stage == "lost" and r.lost_reason:
            lost[r.lost_reason] += 1
    total_jobs = sum(jobs_total(r) for r in leads)
    avg_jobs = round(total_jobs / known) if known else 0
    acts = db.query(SalesActivity).filter(SalesActivity.kind.in_(("call", "meeting"))).all()
    people: dict[str, dict] = defaultdict(lambda: {"calls": 0, "interested": 0, "meetings_booked": 0})
    week_ago = datetime.now(timezone.utc) - timedelta(days=7)
    calls_week = 0
    for a in acts:
        p = people[a.by_name or "?"]
        if a.kind == "call":
            p["calls"] += 1
            p["interested"] += a.outcome == "interested"
            calls_week += _aware(a.created_at) >= week_ago
        elif a.note.startswith("Meeting booked"):
            p["meetings_booked"] += 1
    meetings = db.query(SalesAppointment).all()
    won = by_stage["won"]["count"]
    demos = len({m.lead_id for m in meetings if m.status == "done"})
    return {
        "assumptions": {"pages_per_job": PAGES_PER_JOB, "price_per_page": PRICE_PER_PAGE},
        "leads": len(leads), "qualified_leads": known,
        "market": {"jobs_per_month_known": total_jobs, "avg_jobs_per_lead": avg_jobs,
                   "monthly_value_known": round(total_jobs * PAGES_PER_JOB * PRICE_PER_PAGE, 2),
                   "monthly_value_estimated_all": round(avg_jobs * len(leads) * PAGES_PER_JOB * PRICE_PER_PAGE, 2)},
        "by_stage": by_stage,
        "open_pipeline_value": round(sum(by_stage[s]["monthly_value"] for s in OPEN_STAGES), 2),
        "won_value": by_stage["won"]["monthly_value"],
        "streams": [{"stream": k, "jobs": streams[k], "leads": stream_leads[k]} for k in STREAMS],
        "erps": [{"erp": k, "leads": n} for k, n in erps.most_common(10)],
        "lost_reasons": [{"reason": k, "leads": n} for k, n in lost.most_common(10)],
        "people": [{"name": k, **v} for k, v in sorted(people.items(), key=lambda x: -x[1]["calls"])],
        "funnel": {"leads": len(leads), "called": sum(1 for r in leads if r.stage != "new"),
                   "qualified": known, "meetings": len({m.lead_id for m in meetings}),
                   "demos": demos, "won": won},
        "calls_last_7_days": calls_week,
    }


# ------------------------------------------------------------------ collecting agent

def _run_out(r: SalesCollectRun) -> dict:
    return {"id": r.id, "status": r.status, "started_by": r.started_by_name, "started_at": _iso(r.created_at),
            "finished_at": _iso(r.finished_at), "areas": r.areas, "terms": r.terms, "sources": r.sources or [], "max_searches": r.max_searches,
            "searches": r.searches, "found": r.found, "websites_checked": r.websites_checked, "added": r.added,
            "updated": r.updated, "skipped": r.skipped, "error": r.error, "log": r.log or []}


@router.get("/collect")
def collect_status(db: Session = Depends(get_db), _u: User = Depends(_team)) -> dict:
    """Whether the Google key is set (never the key itself), this month's free Google searches left,
    the default areas / terms, the last runs."""
    sales_collector.mark_stale(db)
    st = get_settings()
    used = sales_collector.month_searches(db)
    runs = db.query(SalesCollectRun).order_by(SalesCollectRun.created_at.desc()).limit(10).all()
    return {"configured": bool(st.google_places_api_key), "max_searches": st.sales_collect_max_searches,
            "monthly_limit": st.sales_collect_monthly_searches, "used_this_month": used,
            "left_this_month": max(0, st.sales_collect_monthly_searches - used),
            "areas": sales_collector.CHENNAI_AREAS, "terms": sales_collector.SEARCH_TERMS, "runs": [_run_out(r) for r in runs]}


class CollectIn(BaseModel):
    areas: list[str] | None = None
    terms: list[str] | None = None
    max_searches: int | None = None
    sources: list[str] | None = None


@router.post("/collect")
def collect_start(payload: CollectIn, background: BackgroundTasks, db: Session = Depends(get_db),
                  user: User = Depends(require_role(SUPER_ADMIN))) -> dict:
    """Start one run in the background (Super Admin). Google is used only with a key and only inside
    this month's free searches (SALES_COLLECT_MONTHLY_SEARCHES); OpenStreetMap is always free.
    One run at a time."""
    st = get_settings()
    sales_collector.mark_stale(db)
    if db.query(SalesCollectRun).filter(SalesCollectRun.status == "running").first():
        raise HTTPException(status_code=409, detail="A run is already going. Wait for it to finish.")
    sources = [s for s in (payload.sources or ["google", "osm"]) if s in ("google", "osm")]
    left = max(0, st.sales_collect_monthly_searches - sales_collector.month_searches(db))
    if "google" in sources and (not st.google_places_api_key or left == 0):
        if sources == ["google"]:
            raise HTTPException(status_code=400, detail=(
                "The Google Places key is not set on this server (GOOGLE_PLACES_API_KEY)." if not st.google_places_api_key
                else "This month's free Google searches are used up. Use OpenStreetMap, or wait for the 1st."))
        sources.remove("google")
    if not sources:
        raise HTTPException(status_code=400, detail="Choose Google Maps or OpenStreetMap.")
    areas = [a.strip() for a in (payload.areas or sales_collector.CHENNAI_AREAS) if a.strip()][:40]
    terms = [t.strip() for t in (payload.terms or sales_collector.SEARCH_TERMS) if t.strip()][:6]
    if "google" in sources and (not areas or not terms):
        raise HTTPException(status_code=400, detail="Choose at least one area for Google Maps.")
    cap = min(st.sales_collect_max_searches, left)
    run = SalesCollectRun(started_by_id=user.id, started_by_name=_name(user), areas=areas, terms=terms, sources=sources,
                          max_searches=max(0, min(payload.max_searches or cap, cap)) if "google" in sources else 0, log=[])
    db.add(run)
    db.commit()
    background.add_task(sales_collector.run_collection, run.id, sessionmaker(bind=db.get_bind(), autoflush=False))
    return _run_out(run)


@router.post("/leads/parse-pdf")
async def parse_pdf(file: UploadFile = File(...), _u: User = Depends(_team)) -> dict:
    """The Chennai Customs licensed-broker list (PDF) -> rows to check, then send to /leads/import.
    Nothing is saved here."""
    data = await file.read()
    if len(data) > 20_000_000:
        raise HTTPException(status_code=400, detail="The PDF is over 20 MB.")
    try:
        rows = sales_collector.parse_licence_pdf(data)
    except Exception as e:  # noqa: BLE001 - a broken or scanned PDF: say so
        raise HTTPException(status_code=400, detail=f"Could not read this PDF ({type(e).__name__}).") from e
    if not rows:
        raise HTTPException(status_code=400, detail="No table with a Name column was found in this PDF. If it is a scan, paste the list instead.")
    return {"rows": rows[:5000], "count": len(rows)}


# ---------------------------------------------------------------- phone notifications

class PushKeys(BaseModel):
    p256dh: str
    auth: str


class PushSubscriptionIn(BaseModel):
    endpoint: str
    keys: PushKeys


class PushIn(BaseModel):
    action: str                                  # subscribe | unsubscribe | test
    subscription: PushSubscriptionIn | None = None
    user_agent: str = ""


@router.get("/push")
def push_status(endpoint: str = "", db: Session = Depends(get_db), user: User = Depends(_team)) -> dict:
    """Is it set up on this server, its public key, and is this phone (endpoint) / any phone of mine on."""
    mine = db.query(SalesPushSubscription).filter(SalesPushSubscription.user_id == user.id)
    this = bool(endpoint) and mine.filter(SalesPushSubscription.endpoint_hash == sales_push.endpoint_hash(endpoint)).count() > 0
    return {"configured": sales_push.configured(), "public_key": get_settings().sales_push_vapid_public,
            "phones": mine.count(), "this_phone": this, "badge": sales_push.badge_for(db, user.id)}


@router.post("/push")
def push_action(payload: PushIn, db: Session = Depends(get_db), user: User = Depends(_team)) -> dict:
    """subscribe: keep this phone (one row per endpoint; a phone that changes hands moves to the new person).
    unsubscribe: forget it. test: send a notification to this phone now - it opens Meetings, not this page,
    so a tap shows the app really opened from the notification."""
    if not sales_push.configured():
        raise HTTPException(status_code=400, detail="Notifications are not set up on this server yet.")
    sub = payload.subscription
    if payload.action in ("subscribe", "unsubscribe", "test") and sub is None:
        raise HTTPException(status_code=400, detail="This phone's subscription is missing.")
    h = sales_push.endpoint_hash(sub.endpoint)
    row = db.query(SalesPushSubscription).filter(SalesPushSubscription.endpoint_hash == h).first()
    if payload.action == "subscribe":
        if not sub.endpoint.startswith("https://"):
            raise HTTPException(status_code=400, detail="Not a valid push address.")
        if row is None:
            row = SalesPushSubscription(endpoint=sub.endpoint, endpoint_hash=h)
            db.add(row)
        row.user_id, row.user_name = user.id, _name(user)
        row.p256dh, row.auth = sub.keys.p256dh[:255], sub.keys.auth[:64]
        row.user_agent, row.fail_count = payload.user_agent[:255], 0
        db.commit()
        return {"ok": True, "on": True}
    if payload.action == "unsubscribe":
        if row is not None and row.user_id == user.id:
            db.delete(row)
            db.commit()
        return {"ok": True, "on": False}
    if payload.action == "test":
        if row is None or row.user_id != user.id:
            raise HTTPException(status_code=400, detail="Turn notifications on for this phone first.")
        msg = {"title": "Notifications work", "body": "Tap to open your meetings.", "url": "/sales/meetings",
               "tag": "test", "badge": sales_push.badge_for(db, user.id)}
        sent, _ = sales_push.send_to(db, [row], msg)
        if not sent:
            raise HTTPException(status_code=502, detail="The phone's push service did not accept it. Turn notifications off and on again.")
        return {"ok": True, "sent": sent}
    raise HTTPException(status_code=400, detail="Action is subscribe, unsubscribe or test.")


# ---------------------------------------------------------------- phone: Focus and the goal

def _team_ids(db: Session) -> list[str]:
    return [u.id for u in db.query(User).filter(User.role.in_((SALES, SUPER_ADMIN)), User.is_active.is_(True)).all()]


def _won_by_ids(db: Session) -> list[str]:
    goal = sales_goal.get_goal(db)
    if goal.won_by:
        return list(goal.won_by)
    return [u.id for u in db.query(User).filter(User.role == SUPER_ADMIN, User.is_active.is_(True)).all()]


def _won_by_names(db: Session) -> str:
    goal = sales_goal.get_goal(db)
    if not goal.won_by:
        return "the Super Admin"
    names = [_name(u) for u in db.query(User).filter(User.id.in_(goal.won_by)).all()]
    return ", ".join(names) or "the Super Admin"


@router.get("/focus")
def focus_queue(db: Session = Depends(get_db), user: User = Depends(_team)) -> dict:
    """The phone's Focus: hot / referred leads (and every lead at Confirm), in the order to work them."""
    items = []
    for lead, appt in sales_goal.queue(db):
        items.append({**lead_out(lead), "demo": appt_out(appt) if appt else None})
    return {"leads": items, "can_mark_won": sales_goal.can_mark_won(sales_goal.get_goal(db), user),
            "won_by_names": _won_by_names(db)}


class NextIn(BaseModel):
    action: str                          # demo | confirm | won
    at: datetime | None = None           # demo: when
    with_id: str | None = None           # demo: who goes (default: me)
    place: str = ""
    note: str = ""


@router.post("/leads/{lead_id}/next")
def next_step(lead_id: str, payload: NextIn, background: BackgroundTasks, db: Session = Depends(get_db),
              user: User = Depends(_team)) -> dict:
    """The phone's one big button, one step forward:
    demo     book the demo (a date is needed)                  -> step Demo
    confirm  the owner said yes (planned demos marked done)    -> step Confirm (the Won people are told)
    won      signed - only the people allowed (SalesGoal)      -> Won, counts toward the goal (everyone is told)"""
    lead = _lead(db, lead_id)
    step = sales_goal.step_of(lead.stage)
    if step in ("won", "lost"):
        raise HTTPException(status_code=400, detail=f"This lead is already {step}.")
    note = payload.note.strip()
    if payload.action == "demo":
        if payload.at is None:
            raise HTTPException(status_code=400, detail="When is the demo?")
        who = db.get(User, payload.with_id) if payload.with_id else user
        if who is None or who.role not in (SALES, SUPER_ADMIN):
            raise HTTPException(status_code=400, detail="Pick who goes to the demo.")
        a = SalesAppointment(lead_id=lead.id, at=payload.at, place=(payload.place or lead.address).strip()[:500],
                             with_id=who.id, with_name=_name(who), booked_by_name=_name(user), note=note)
        db.add(a)
        when = payload.at.astimezone(IST).strftime("%d %b %I:%M %p")
        _log(db, lead, user, "meeting", f"Demo booked for {_name(who)} on {when}" + (f" - {note}" if note else ""))
        _move(db, lead, user, "appointment")
        lead.next_action_at, lead.next_action_note = payload.at, f"Demo ({_name(who)})"
        lead.focus = True
        db.commit()
        if who.id != user.id:
            background.add_task(sales_push.notify_later, _sessions(db), [who.id], "Demo booked for you",
                                f"{lead.company}, {when}", f"/sales/lead/{lead.id}", f"meet-{a.id}")
    elif payload.action == "confirm":
        if step == "confirm":
            raise HTTPException(status_code=400, detail="Already at Confirm.")
        for a in db.query(SalesAppointment).filter(SalesAppointment.lead_id == lead.id, SalesAppointment.status == "planned").all():
            a.status, a.outcome_note = "done", note or "Owner said yes"
        _log(db, lead, user, "note", "Owner said yes - Confirm" + (f": {note}" if note else ""))
        _move(db, lead, user, "pilot")
        lead.interest, lead.focus = "hot", True
        lead.next_action_at, lead.next_action_note = datetime.now(timezone.utc) + timedelta(days=1), "Mark Won when signed"
        db.commit()
        tell = [i for i in _won_by_ids(db) if i != user.id]
        if tell:
            background.add_task(sales_push.notify_later, _sessions(db), tell, "Owner said yes",
                                f"{lead.company} is ready - mark Won when signed.", "/sales/", f"confirm-{lead.id}")
    elif payload.action == "won":
        if not sales_goal.can_mark_won(sales_goal.get_goal(db), user):
            raise HTTPException(status_code=403, detail=f"Only {_won_by_names(db)} can mark a lead Won.")
        old = lead.stage
        lead.stage, lead.lost_reason = "won", ""
        lead.won_at, lead.focus = datetime.now(timezone.utc), False
        lead.next_action_at, lead.next_action_note = None, ""
        _log(db, lead, user, "stage", f"{old} -> won" + (f": {note}" if note else ""))
        db.commit()
        goal = sales_goal.get_goal(db)
        won = sales_goal.won_in_goal(db, goal)
        tell = [i for i in _team_ids(db) if i != user.id]
        if tell:
            background.add_task(sales_push.notify_later, _sessions(db), tell, "New customer!",
                                f"{lead.company} signed - {won} of {goal.target}.", "/sales/goal", f"won-{lead.id}")
    else:
        raise HTTPException(status_code=400, detail="Action is demo, confirm or won.")
    lead.score = score(lead)
    db.commit()
    return lead_out(lead)


@router.get("/goal")
def goal_status(db: Session = Depends(get_db), user: User = Depends(_team)) -> dict:
    out = sales_goal.status(db)
    out["can_mark_won"] = sales_goal.can_mark_won(sales_goal.get_goal(db), user)
    out["won_by_names"] = _won_by_names(db)
    out["can_edit"] = user.role == SUPER_ADMIN
    return out


class GoalIn(BaseModel):
    target: int
    start_date: str
    end_date: str
    won_by: list[str] = []


@router.put("/goal")
def goal_save(payload: GoalIn, db: Session = Depends(get_db), user: User = Depends(require_role(SUPER_ADMIN))) -> dict:
    """The Super Admin sets the target, the dates and who may mark Won (nobody picked = Super Admin)."""
    from datetime import date as _date

    try:
        start, end = _date.fromisoformat(payload.start_date), _date.fromisoformat(payload.end_date)
    except ValueError:
        raise HTTPException(status_code=400, detail="Dates are YYYY-MM-DD.")
    if payload.target < 1:
        raise HTTPException(status_code=400, detail="The target must be at least 1.")
    if end < start:
        raise HTTPException(status_code=400, detail="The end date is before the start date.")
    team = set(_team_ids(db))
    if any(i not in team for i in payload.won_by):
        raise HTTPException(status_code=400, detail="Only sales team members can mark Won.")
    goal = sales_goal.get_goal(db)
    goal.target, goal.start_date, goal.end_date, goal.won_by = payload.target, start, end, list(dict.fromkeys(payload.won_by))
    db.commit()
    return goal_status(db, user)
