"""Sales CRM API (2026-12-11; first built 2026-12-05 as the Sales portal) - Axiora's own pipeline of
customs brokers to win as Cargora customers. Not customer data: no tenant. Only the `sales` role and
the Super Admin reach it, and each sales user has a level (SalesMember):

  admin      everything, sets the team's levels (a Super Admin is always admin)
  manager / executive   the same work as an admin, without the settings

Everyone sees and changes every lead, list and number, whoever owns it (a small team - Senthil, 28 Dec 2026).
The level only guards the settings, here on every call - never only on the screen.

  GET  /sales/me                          who am I, my level
  GET  /sales/erps, POST|PUT|DELETE /sales/erps/{id}   the ERP list (admin changes; leads are re-filed); leads have erp_fit
  GET  /sales/team, PUT /sales/team/{id}  the team and their levels (admin changes)
  GET  /sales/dashboard                   KPIs, pipeline, today's work, recent leads, people
  GET  /sales/leads, POST /sales/leads    the list (filters) / add a lead (a likely duplicate is a 409 unless force)
  GET|PATCH /sales/leads/{id}             one lead with activities, demos, follow-ups, proposals, customer
  PUT|DELETE /sales/leads/{id}/pin        the lead's exact place on the map (every lead carries `geo`, core/sales_geo.py)
  POST /sales/leads/{id}/activity         a call / WhatsApp / email / meeting / note happened
  POST /sales/leads/{id}/after-call       the phone app's after-call sheet: what happened + next step (required)
  GET  /sales/today                       the phone app's Today: due now (best to call first), meetings, going cold,
                                          and today's batch of New leads to call (POST /sales/today/picks/{id}/skip)
  PUT  /sales/team/{id}/targets           the Sales admin sets a person's New leads a day
  POST /sales/leads/{id}/contacts         a person at the lead; PUT / DELETE /sales/contacts/{id}
  GET  /sales/pipeline, /sales/me/week    the phone app's Pipeline and Me; PUT /sales/me/goal my own calls a day
  GET  /sales/lead-check                  Add lead: is this company / mobile already in the CRM
  POST /sales/leads/{id}/stage            move along the pipeline (not won / lost; Implementation Pending needs the hand-over)
  POST /sales/leads/{id}/handover         hand over to Support: the customer record, a Support ticket and a push
  POST /sales/leads/{id}/won | lost       close it (won: the deal -> a SalesCustomer; lost: a reason)
  POST /sales/leads/{id}/reopen           a lost lead back to Contacted
  POST /sales/leads/{id}/demos, GET /sales/demos, PATCH /sales/demos/{id}   schedule, list, reschedule / cancel / feedback
  POST /sales/leads/{id}/followups, GET /sales/followups, PATCH /sales/followups/{id}, POST /sales/followups/{id}/done
  GET  /sales/pricing, POST /sales/leads/{id}/proposals, PATCH /sales/proposals/{id}
  GET  /sales/customers, PATCH /sales/customers/{id}
  GET  /sales/reports                     by source, person, stage; demo and lead conversion; won / lost; revenue; months
  POST /sales/leads/import, /sales/leads/parse-pdf, GET|POST /sales/collect    lists and the collecting agent
  POST /sales/leads/read-card             a visiting-card photo -> fields to check (phone app; nothing saved)
  GET|POST /sales/push                    phone notifications"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import and_, func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.core.deps import get_db, require_role
from app.core import sales_collector, sales_customer_remind, sales_push
from app.core.config import get_settings
from app.models.sales import (CALL_RESULTS, DEMO_NEEDS, KIND_STEP, NEXT_STEPS, STEP_KIND, BUSINESS_TYPES, DEMO_OUTCOMES, FOLLOWUP_KINDS, LEVELS, LOST_REASONS, ONBOARDING, OPEN_STAGES, ACTIVE_STAGES,
                              ERP_FITS, SETUP_STEPS, SOURCES, STAGES, STREAMS, SalesActivity, SalesAppointment, SalesCollectRun, SalesCustomer,
                              DAILY_NEW, PICK_LIVE, WEEKLY_TARGETS, SalesContact, SalesDailyPick, SalesErp, SalesFollowUp, SalesLead, SalesMember,
                              SalesProposal, SalesPushSubscription, SalesTarget)
from app.core import sales_erp, sales_geo
from app.models.user import SALES, SUPER_ADMIN, User

router = APIRouter(prefix="/sales", tags=["sales"])
_team = require_role(SALES, SUPER_ADMIN)
IST = ZoneInfo("Asia/Kolkata")

# The money in a lead before a proposal exists: jobs a month x pages a job x price a page.
PAGES_PER_JOB = 10
PRICE_PER_PAGE = 2.50
# Reference prices for a new proposal (the brief of 2026-12-11) - every value is editable per lead.
PRICING = {
    "plans": [{"key": "annual", "label": "Annual (billed yearly)", "platform_fee": 4999},
              {"key": "half_yearly", "label": "Half-yearly", "platform_fee": 6999},
              {"key": "monthly", "label": "Monthly", "platform_fee": 8999}],
    "price_page": 2.50,
}
PLAN_KEYS = tuple(p["key"] for p in PRICING["plans"])
STAGE_LABEL = {"new": "New", "trying": "Trying", "discussion": "Discussion", "demo_scheduled": "Demo Scheduled", "decision_pending": "Decision Pending",
               "on_hold": "On Hold", "implementation_pending": "Implementation Pending", "won": "Won", "lost": "Lost"}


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


SCORE_FIT = {"ready": (40, "ERP ready"), "coming": (20, "ERP coming"), "unknown": (10, "Ask the ERP")}
SCORE_INTEREST = {"hot": (25, "Hot"), "warm": (10, "Warm")}
SCORE_STAGE = {"decision_pending": (20, "Decision"), "demo_scheduled": (15, "Demo"), "discussion": (5, "")}
SCORED_OUT = ("lost", "won", "on_hold")


def call_score(lead: SalesLead, now: datetime | None = None) -> tuple[int, list[str]]:
    """"Best to call" (2026-12-22, Sales app spec section 7), 0-100, and why - the tags the app shows.
    ERP fit ready 40 / coming 20 / unknown 10; interest hot 25 / warm 10; stage decision 20 / demo 15 /
    discussion 5; next step due today or late 15 (only with `now`); 100+ jobs a month or 10+ data-entry
    staff 10; referral 5; 3+ calls with no answer -10. Won / lost / on hold / do-not-call: 0."""
    if lead.stage in SCORED_OUT or lead.do_not_call:
        return 0, []
    pts, why = 0, []
    for table, k in ((SCORE_FIT, lead.erp_fit or "unknown"), (SCORE_INTEREST, lead.interest), (SCORE_STAGE, lead.stage)):
        p, tag = table.get(k, (0, ""))
        pts += p
        if tag:
            why.append(tag)
    if now is not None and lead.next_action_at is not None:
        _, end = _day_bounds(now)
        due = _aware(lead.next_action_at)
        if due < end:
            pts += 15
            why.append("Late" if due < _day_bounds(now)[0] else "Due today")
    if jobs_total(lead) >= 100 or (lead.data_entry_staff or 0) >= 10:
        pts += 10
        why.append("100+ jobs" if jobs_total(lead) >= 100 else "10+ staff")
    if lead.source == "reference" or (lead.referred_by or "").strip():
        pts += 5
        why.append("Referral")
    if (lead.no_answer_count or 0) >= 3:
        pts -= 10
        why.append(f"{lead.no_answer_count} calls not picked")
    return max(0, min(pts, 100)), why


def score(lead: SalesLead) -> int:
    """The stored score (website sorting): call_score without the due-today part, which changes by the hour."""
    return call_score(lead)[0]


def _aware(d: datetime) -> datetime:
    """SQLite hands back naive datetimes (stored as UTC); Postgres aware ones."""
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _iso(d: datetime | None) -> str | None:
    if d is None:
        return None
    return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).isoformat()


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


# ------------------------------------------------------------------ who may do what

@dataclass
class Ctx:
    user: User
    level: str

    @property
    def takes_leads(self) -> bool:
        """A salesperson who works an unassigned lead becomes its owner (a super admin does not)."""
        return self.user.role == SALES

    @property
    def name(self) -> str:
        return _name(self.user)


def level_of(db: Session, user: User) -> str:
    if user.role == SUPER_ADMIN:
        return "admin"
    m = db.get(SalesMember, user.id)
    return m.level if m is not None and m.level in LEVELS else "executive"


def _ctx(db: Session = Depends(get_db), user: User = Depends(_team)) -> Ctx:
    return Ctx(user=user, level=level_of(db, user))


def _lead_for(db: Session, lead_id: str, ctx: Ctx, write: bool = False) -> SalesLead:
    """A small team, no walls: everyone sees and changes every lead, whoever owns it, and every list and number (home,
    Today, follow-ups, demos, customers, reports) is the whole team's (Senthil, 28 Dec 2026); the history says who did
    it. Writing on an unassigned lead makes the salesperson its owner; someone else's lead keeps its owner. Only the
    settings (levels, targets, ERP list, the linked customer account) are the Sales admin's."""
    lead = db.get(SalesLead, lead_id)
    if lead is None:
        raise HTTPException(status_code=404, detail="No such lead")
    if write:
        lead.updated_by_name = ctx.name
        if lead.owner_id is None and ctx.takes_leads:
            lead.owner_id, lead.owner_name = ctx.user.id, ctx.name
            _log(db, lead, ctx.user, "assign", f"{ctx.name} took this lead")
    return lead


def _member(db: Session, user_id: str | None) -> User | None:
    u = db.get(User, user_id) if user_id else None
    return u if u is not None and u.role in (SALES, SUPER_ADMIN) and u.is_active else None


def _log(db: Session, lead: SalesLead, user: User | None, kind: str, note: str = "", outcome: str = "") -> None:
    db.add(SalesActivity(lead_id=lead.id, kind=kind, outcome=outcome, note=note[:4000],
                         by_id=user.id if user else None, by_name=_name(user) if user else "Website"))


def _set_stage(db: Session, lead: SalesLead, user: User | None, stage: str, why: str = "") -> None:
    if stage == lead.stage:
        return
    _log(db, lead, user, "stage", f"{STAGE_LABEL.get(lead.stage, lead.stage)} -> {STAGE_LABEL.get(stage, stage)}"
         + (f": {why}" if why else ""))
    lead.stage, lead.stage_at = stage, datetime.now(timezone.utc)


def _advance(db: Session, lead: SalesLead, user: User | None, stage: str, why: str = "") -> None:
    """Forward only, and only while the lead is open - a demo booked late never pulls a lead back.
    A lead On Hold moves again on any new step (a call, a demo, a proposal)."""
    if lead.stage in OPEN_STAGES and (lead.stage == "on_hold" or STAGES.index(stage) > STAGES.index(lead.stage)):
        _set_stage(db, lead, user, stage, why)


def _streams_list(lead_streams: dict | list | None) -> list[str]:
    if isinstance(lead_streams, list):
        return [s for s in STREAMS if s in lead_streams]
    return [s for s in STREAMS if (lead_streams or {}).get(s)]


def _streams_in(items: list[str] | None) -> list[str]:
    bad = [s for s in (items or []) if s not in STREAMS]
    if bad:
        raise HTTPException(status_code=400, detail=f"Unknown shipment type: {bad[0]}")
    return [s for s in STREAMS if s in (items or [])]


def _money(v) -> float:
    return round(float(v or 0), 2)


def _when(d: datetime) -> str:
    return _aware(d).astimezone(IST).strftime("%d %b, %I:%M %p")


def _sync_next(db: Session, lead: SalesLead) -> None:
    """lead.next_action_at = its earliest open follow-up or planned demo (2026-12-22: a booked demo IS the
    lead's next step - no separate follow-up for it) - for lists and reminders. One planned clears the
    'nothing planned because ...' reason."""
    db.flush()
    nxt = (db.query(SalesFollowUp).filter(SalesFollowUp.lead_id == lead.id, SalesFollowUp.status == "open")
           .order_by(SalesFollowUp.due_at).first())
    demo = (db.query(SalesAppointment).filter(SalesAppointment.lead_id == lead.id, SalesAppointment.status == "planned")
            .order_by(SalesAppointment.at).first())
    if demo is not None and (nxt is None or _aware(demo.at) <= _aware(nxt.due_at)):
        lead.next_action_at, lead.next_action_note, lead.next_step_type = demo.at, "Demo", "demo"
        lead.no_followup_reason = ""
    elif nxt is None:
        lead.next_action_at, lead.next_action_note, lead.next_step_type = None, "", ""
    else:
        lead.next_action_at, lead.next_action_note = nxt.due_at, (nxt.note or nxt.kind)[:500]
        lead.next_step_type = nxt.step or KIND_STEP.get(nxt.kind, "call")
        lead.no_followup_reason = ""


def add_followup(db: Session, lead: SalesLead, by: User | None, kind: str, due_at: datetime, note: str = "",
                 owner: User | None = None, step: str = "") -> SalesFollowUp:
    """Plan a contact. The owner is the given person, else the lead's owner (none = whoever takes the lead)."""
    if kind not in FOLLOWUP_KINDS:
        raise HTTPException(status_code=400, detail="A follow-up is a call, WhatsApp, email or meeting.")
    oid, oname = (owner.id, _name(owner)) if owner else (lead.owner_id, lead.owner_name or "")
    f = SalesFollowUp(lead_id=lead.id, kind=kind, due_at=due_at, owner_id=oid, owner_name=oname, note=note.strip()[:2000],
                      created_by_name=_name(by) if by else "Website", step=step if step in NEXT_STEPS else "")
    db.add(f)
    _sync_next(db, lead)
    return f


def _next_open(db: Session, lead_ids: list[str]) -> dict[str, SalesFollowUp]:
    if not lead_ids:
        return {}
    out: dict[str, SalesFollowUp] = {}
    for f in (db.query(SalesFollowUp).filter(SalesFollowUp.lead_id.in_(lead_ids), SalesFollowUp.status == "open")
              .order_by(SalesFollowUp.due_at).all()):
        out.setdefault(f.lead_id, f)
    return out


def followup_out(f: SalesFollowUp, lead: SalesLead | None = None) -> dict:
    out = {"id": f.id, "lead_id": f.lead_id, "kind": f.kind, "due_at": _iso(f.due_at), "owner_id": f.owner_id,
           "owner_name": f.owner_name, "note": f.note, "step": f.step or KIND_STEP.get(f.kind, "call"), "status": f.status, "outcome": f.outcome,
           "next_action": f.next_action, "done_at": _iso(f.done_at), "done_by_name": f.done_by_name,
           "created_by_name": f.created_by_name, "created_at": _iso(f.created_at)}
    if lead is not None:
        out.update({"company": lead.company, "contact_name": lead.contact_name, "phone": lead.phone, "stage": lead.stage})
    return out


def lead_out(lead: SalesLead, nxt: SalesFollowUp | None = None) -> dict:
    return {
        "id": lead.id, "company": lead.company, "cb_license": lead.cb_license, "city": lead.city, "area": lead.area,
        "address": lead.address, "geo": sales_geo.place(lead), "phone": lead.phone, "alt_phone": lead.alt_phone, "email": lead.email,
        "website": lead.website, "contact_name": lead.contact_name, "contact_role": lead.contact_role,
        "business_type": lead.business_type, "source": lead.source, "source_ref": lead.source_ref, "stage": lead.stage,
        "owner_id": lead.owner_id, "owner_name": lead.owner_name, "streams": _streams_list(lead.streams),
        "jobs_month": jobs_total(lead) or None, "erp": lead.erp, "erp_id": lead.erp_id, "erp_fit": lead.erp_fit or "unknown",
        "data_entry_staff": lead.data_entry_staff, "branches": lead.branches,
        "decision_maker": lead.decision_maker, "pain_points": lead.pain_points, "interest": lead.interest,
        "referred_by": lead.referred_by or "", "notes": lead.notes, "do_not_call": lead.do_not_call,
        "lost_reason": lead.lost_reason, "lost_competitor": lead.lost_competitor, "lost_remarks": lead.lost_remarks,
        "no_followup_reason": lead.no_followup_reason, "won_at": _iso(lead.won_at),
        "next_step_type": lead.next_step_type or "", "next_step_at": _iso(lead.next_action_at),
        "last_contact_at": _iso(lead.last_contact_at), "no_answer_count": lead.no_answer_count or 0,
        "stage_at": _iso(lead.stage_at or lead.created_at),
        "next_followup": followup_out(nxt) if nxt else None, "monthly_value": monthly_value(lead),
        **dict(zip(("score", "why"), call_score(lead, datetime.now(timezone.utc)))),
        "created_by_name": lead.created_by_name, "updated_by_name": lead.updated_by_name,
        "created_at": _iso(lead.created_at), "updated_at": _iso(lead.updated_at),
    }


def demo_out(a: SalesAppointment, lead: SalesLead | None = None) -> dict:
    out = {"id": a.id, "lead_id": a.lead_id, "at": _iso(a.at), "place": a.place, "with_id": a.with_id,
           "with_name": a.with_name, "booked_by_name": a.booked_by_name, "status": a.status, "note": a.note,
           "outcome": a.outcome, "outcome_note": a.outcome_note, "demo_type": a.demo_type, "attendees": a.attendees,
           "streams": _streams_list(a.streams), "erp": a.erp, "manual_process": a.manual_process,
           "jobs_month": a.jobs_month, "pain_points": a.pain_points, "created_at": _iso(a.created_at),
           "remind": sales_customer_remind.chosen(a)}
    if lead is not None:
        out.update({"company": lead.company, "contact_name": lead.contact_name, "phone": lead.phone, "email": lead.email, "stage": lead.stage})
    return out


def proposal_out(p: SalesProposal) -> dict:
    return {"id": p.id, "lead_id": p.lead_id, "version": p.version, "plan": p.plan, "platform_fee": _money(p.platform_fee),
            "price_page": _money(p.price_page), "price_page_above": _money(p.price_page_above), "tier_pages": p.tier_pages,
            "est_pages": p.est_pages, "est_revenue": _money(p.est_revenue),
            "shared_at": p.shared_at.isoformat() if p.shared_at else None,
            "expected_close": p.expected_close.isoformat() if p.expected_close else None, "notes": p.notes,
            "created_by_name": p.created_by_name, "created_at": _iso(p.created_at)}


def customer_out(c: SalesCustomer, lead: SalesLead | None = None) -> dict:
    out = {"id": c.id, "lead_id": c.lead_id, "company": c.company, "contact_name": c.contact_name, "city": c.city,
           "streams": _streams_list(c.streams), "plan": c.plan, "platform_fee": _money(c.platform_fee),
           "price_page": _money(c.price_page), "est_revenue": _money(c.est_revenue),
           "start_date": c.start_date.isoformat() if c.start_date else None, "salesperson_id": c.salesperson_id,
           "salesperson_name": c.salesperson_name, "won_at": _iso(c.won_at), "handover_notes": c.handover_notes,
           "onboarding": c.onboarding, "tenant_id": c.tenant_id, "created_by_name": c.created_by_name,
           "handed_over_at": _iso(c.handed_over_at), "erp": c.erp, "jobs_month": c.jobs_month,
           "setup_contact": c.setup_contact, "setup_phone": c.setup_phone, "support_item_id": c.support_item_id,
           "setup": c.setup or {}}
    if lead is not None:
        out.update({"phone": lead.phone, "email": lead.email, "stage": lead.stage})
    return out


def _day_bounds(day: datetime) -> tuple[datetime, datetime]:
    start = datetime.combine(day.astimezone(IST).date(), time(0, 0), IST)
    return start, start + timedelta(days=1)


def _date_or_none(s: str | None, what: str) -> date | None:
    if not s:
        return None
    try:
        return date.fromisoformat(s)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"{what} must be a date (YYYY-MM-DD).")


def _range(date_from: str, date_to: str) -> tuple[datetime | None, datetime | None]:
    """IST calendar days -> [start, end) instants."""
    f, t = _date_or_none(date_from, "From"), _date_or_none(date_to, "To")
    start = datetime.combine(f, time(0, 0), IST) if f else None
    end = datetime.combine(t, time(0, 0), IST) + timedelta(days=1) if t else None
    return start, end


def _notify(background: BackgroundTasks, db: Session, people: list[str], title: str, body: str, url: str, tag: str) -> None:
    people = [p for p in dict.fromkeys(people) if p]
    if people:
        background.add_task(sales_push.notify_later, _sessions(db), people, title, body, url, tag)


# ------------------------------------------------------------------ ERP list (2026-12-21)

class ErpIn(BaseModel):
    name: str
    aliases: list[str] = []
    fit: str = "other"
    pitch: str = ""
    reference_customer: str = ""
    golive_days: int | None = None
    sort_order: int = 0
    demo_url: str = ""
    brochure_url: str = ""


@router.get("/erps")
def list_erps(db: Session = Depends(get_db), _c: Ctx = Depends(_ctx)) -> dict:
    """The ERP list with how many leads are on each - every team member reads it (the ERP picker, Pitch)."""
    used = Counter(e for (e,) in db.query(SalesLead.erp_id).filter(SalesLead.erp_id.isnot(None)).all())
    return {"erps": [sales_erp.erp_out(e, used.get(e.id, 0)) for e in sales_erp.all_erps(db)], "fits": list(ERP_FITS)}


def _erp_admin(ctx: Ctx) -> None:
    if ctx.level != "admin":
        raise HTTPException(status_code=403, detail="Only a Sales admin changes the ERP list.")


def _erp_save(db: Session, e: SalesErp, p: ErpIn, ctx: Ctx) -> dict:
    name = p.name.strip()[:100]
    if not name:
        raise HTTPException(status_code=400, detail="Give the ERP's name.")
    if p.fit not in ERP_FITS:
        raise HTTPException(status_code=400, detail="ERP fit is ready, coming or other.")
    if p.golive_days is not None and p.golive_days < 0:
        raise HTTPException(status_code=400, detail="Go-live days cannot be negative.")
    aliases = list(dict.fromkeys(a.strip()[:100] for a in p.aliases if a.strip() and sales_erp.key(a) != sales_erp.key(name)))
    mine = {sales_erp.key(name), *(sales_erp.key(a) for a in aliases)}
    for other in db.query(SalesErp).filter(SalesErp.id != e.id).all():
        clash = mine & {sales_erp.key(other.name), *(sales_erp.key(a) for a in (other.aliases or []))}
        if clash:
            raise HTTPException(status_code=400, detail=f"That name is already used by {other.name}.")
    e.name, e.aliases, e.fit, e.pitch = name, aliases, p.fit, p.pitch.strip()
    e.reference_customer, e.golive_days, e.sort_order = p.reference_customer.strip()[:255], p.golive_days, p.sort_order
    e.demo_url, e.brochure_url = p.demo_url.strip()[:500], p.brochure_url.strip()[:500]
    e.updated_by_name = ctx.name
    db.add(e)
    db.flush()
    moved = sales_erp.resolve_all(db)
    db.commit()
    return {**sales_erp.erp_out(e, db.query(SalesLead).filter(SalesLead.erp_id == e.id).count()), "leads_changed": moved}


@router.post("/erps")
def add_erp(p: ErpIn, db: Session = Depends(get_db), ctx: Ctx = Depends(_ctx)) -> dict:
    _erp_admin(ctx)
    return _erp_save(db, SalesErp(), p, ctx)


@router.put("/erps/{erp_id}")
def edit_erp(erp_id: str, p: ErpIn, db: Session = Depends(get_db), ctx: Ctx = Depends(_ctx)) -> dict:
    """Saving re-files every lead (a new alias picks up leads typed that way; a fit change moves them)."""
    _erp_admin(ctx)
    e = db.get(SalesErp, erp_id)
    if e is None:
        raise HTTPException(status_code=404, detail="No such ERP")
    return _erp_save(db, e, p, ctx)


@router.delete("/erps/{erp_id}")
def delete_erp(erp_id: str, db: Session = Depends(get_db), ctx: Ctx = Depends(_ctx)) -> dict:
    """Its leads keep the ERP's name as typed text (fit "other") - nothing is lost."""
    _erp_admin(ctx)
    e = db.get(SalesErp, erp_id)
    if e is None:
        raise HTTPException(status_code=404, detail="No such ERP")
    db.delete(e)
    db.flush()
    moved = sales_erp.resolve_all(db)
    db.commit()
    return {"ok": True, "leads_changed": moved}


# ------------------------------------------------------------------ me, team

@router.get("/me")
def me(db: Session = Depends(get_db), ctx: Ctx = Depends(_ctx)) -> dict:
    return {"id": ctx.user.id, "name": ctx.name, "role": ctx.user.role, "level": ctx.level, "sees_all": True,
            "meet_link": meet_link(db), **sales_customer_remind.contact(db)}


def meet_link(db: Session) -> str:
    """The team's one permanent meeting link ("" = not set)."""
    from app.core.system_settings import get_system_settings
    return (get_system_settings(db).sales_config or {}).get("meet_link", "")


class MeetLinkIn(BaseModel):
    link: str = ""
    contact_name: str | None = None      # who a customer calls to change a demo; None = as it is
    contact_phone: str | None = None
    join_name: str | None = None         # the teammate who joins every demo
    join_phone: str | None = None


@router.put("/meet-link")
def set_meet_link(payload: MeetLinkIn, db: Session = Depends(get_db), ctx: Ctx = Depends(_ctx)) -> dict:
    """The Sales admin saves the team's meeting link: every online demo booked from now on gets it, and so do the
    online demos to come that have none. A demo that has its own link keeps it."""
    from app.core.system_settings import get_system_settings
    if ctx.level != "admin":
        raise HTTPException(status_code=403, detail="Only a Sales admin can change the meeting link.")
    link = payload.link.strip()
    if link and not re.fullmatch(r"https://[^\s/]+\.[^\s/]+/\S+", link):
        raise HTTPException(status_code=400, detail="Paste the whole link, starting with https://")
    row = get_system_settings(db)
    contact = {k: v.strip()[:80] for k, v in (("contact_name", payload.contact_name), ("contact_phone", payload.contact_phone),
                                              ("join_name", payload.join_name), ("join_phone", payload.join_phone)) if v is not None}
    if any(contact.get(k) and len(re.sub(r"\D", "", contact[k])) < 10 for k in ("contact_phone", "join_phone")):
        raise HTTPException(status_code=400, detail="Enter a mobile number with 10 digits.")
    if len(re.sub(r"\D", "", contact.get("join_phone", ""))) > 13:
        raise HTTPException(status_code=400, detail="Enter one mobile number for who joins every demo.")
    row.sales_config = {**(row.sales_config or {}), "meet_link": link[:500], **contact}
    filled = 0
    if link:
        for a in db.query(SalesAppointment).filter(SalesAppointment.status == "planned", SalesAppointment.demo_type == "online",
                                                   SalesAppointment.place == "", SalesAppointment.at > datetime.now(timezone.utc)).all():
            a.place, filled = link[:500], filled + 1
    db.commit()
    return {"meet_link": link[:500], "filled": filled}


@router.get("/team")
def team(db: Session = Depends(get_db), _c: Ctx = Depends(_ctx)) -> dict:
    rows = db.query(User).filter(User.role.in_((SALES, SUPER_ADMIN)), User.is_active.is_(True)).order_by(User.full_name).all()
    targets = {t.user_id: t for t in db.query(SalesTarget).all()}
    return {"team": [{"id": u.id, "name": _name(u), "email": u.email, "role": u.role, "level": level_of(db, u),
                      "targets": targets_out(targets.get(u.id))} for u in rows]}


def targets_out(t: SalesTarget | None) -> dict:
    out = {"daily_new": t.daily_new if t is not None else DAILY_NEW}
    out.update({k: (getattr(t, k) if t is not None else v) for k, v in WEEKLY_TARGETS.items()})
    return out


def _targets(db: Session, user_id: str) -> dict:
    return targets_out(db.get(SalesTarget, user_id))


class TargetsIn(BaseModel):
    daily_new: int | None = None
    calls: int | None = None
    discussions: int | None = None
    demos: int | None = None
    decisions: int | None = None
    handovers: int | None = None


@router.put("/team/{user_id}/targets")
def set_targets(user_id: str, payload: TargetsIn, db: Session = Depends(get_db), ctx: Ctx = Depends(_ctx)) -> dict:
    """The Sales admin sets a person's numbers: New leads to call a day (0-50) and the weekly targets (0-500)."""
    if ctx.level != "admin":
        raise HTTPException(status_code=403, detail="Only the Sales admin sets targets.")
    if _member(db, user_id) is None:
        raise HTTPException(status_code=400, detail="Targets are for active sales users.")
    t = db.get(SalesTarget, user_id) or SalesTarget(user_id=user_id)
    for k, v in payload.model_dump(exclude_unset=True).items():
        if v is None or not 0 <= v <= 500:
            raise HTTPException(status_code=400, detail="A target is a number from 0 to 500.")
        if k == "daily_new" and v > 50:
            raise HTTPException(status_code=400, detail="New leads a day is at most 50.")
        setattr(t, k, v)
    db.add(t)
    db.commit()
    return team(db, ctx)


class GoalIn(BaseModel):
    daily_new: int


@router.put("/me/goal")
def set_my_goal(payload: GoalIn, db: Session = Depends(get_db), ctx: Ctx = Depends(_ctx)) -> dict:
    """My own calls a day (1-50), from the phone's Outreach. The other targets stay the Sales admin's."""
    if not 1 <= payload.daily_new <= 50:
        raise HTTPException(status_code=400, detail="Calls a day is a number from 1 to 50.")
    t = db.get(SalesTarget, ctx.user.id) or SalesTarget(user_id=ctx.user.id)
    t.daily_new = payload.daily_new
    db.add(t)
    db.commit()
    return {"daily_new": t.daily_new}


class LevelIn(BaseModel):
    level: str


@router.put("/team/{user_id}")
def set_level(user_id: str, payload: LevelIn, db: Session = Depends(get_db), ctx: Ctx = Depends(_ctx)) -> dict:
    """An admin sets a sales user's level. A Super Admin is always admin."""
    if ctx.level != "admin":
        raise HTTPException(status_code=403, detail="Only an admin can change levels.")
    if payload.level not in LEVELS:
        raise HTTPException(status_code=400, detail="Level is admin, manager or executive.")
    u = db.get(User, user_id)
    if u is None or u.role != SALES:
        raise HTTPException(status_code=400, detail="Levels are for sales users (a Super Admin is always admin).")
    m = db.get(SalesMember, user_id) or SalesMember(user_id=user_id)
    m.level = payload.level
    db.add(m)
    db.commit()
    return team(db, ctx)


# ------------------------------------------------------------------ dashboard

@router.get("/dashboard")
def dashboard(db: Session = Depends(get_db), ctx: Ctx = Depends(_ctx)) -> dict:
    """Every number from the records. The whole team's, for everyone."""
    now = datetime.now(timezone.utc)
    start, end = _day_bounds(now)
    leads = db.query(SalesLead).all()
    ids = [r.id for r in leads]
    by_id = {r.id: r for r in leads}
    demos = db.query(SalesAppointment).filter(SalesAppointment.lead_id.in_(ids)).all() if ids else []
    stage_count = Counter(r.stage for r in leads)
    pipeline = [{"stage": s, "count": stage_count.get(s, 0),
                 "monthly_value": round(sum(monthly_value(r) for r in leads if r.stage == s), 2)} for s in STAGES]

    fq = db.query(SalesFollowUp).filter(SalesFollowUp.status == "open", SalesFollowUp.due_at < end)
    open_due = [f for f in fq.order_by(SalesFollowUp.due_at).all() if f.lead_id in by_id]
    overdue = [f for f in open_due if _aware(f.due_at) < start]
    today_fu = [f for f in open_due if _aware(f.due_at) >= start]
    demos_today = sorted([a for a in demos if a.status == "planned" and start <= _aware(a.at) < end], key=lambda a: a.at)
    next_map = _next_open(db, ids)
    no_next = [r for r in leads if r.stage in OPEN_STAGES and r.id not in next_map and not r.no_followup_reason
               and not any(a.status == "planned" and a.lead_id == r.id for a in demos)]

    people: dict[str, dict] = {}
    for r in leads:
        key = r.owner_id or ""
        p = people.setdefault(key, {"id": r.owner_id, "name": r.owner_name or "Unassigned", "leads": 0, "open": 0,
                                    "demos": 0, "won": 0, "lost": 0})
        p["leads"] += 1
        p["open"] += r.stage in OPEN_STAGES
        p["won"] += r.stage == "won"
        p["lost"] += r.stage == "lost"
    for a in demos:
        lead = by_id.get(a.lead_id)
        if a.status == "done" and lead is not None:
            people.setdefault(lead.owner_id or "", {"id": lead.owner_id, "name": lead.owner_name or "Unassigned", "leads": 0,
                                                     "open": 0, "demos": 0, "won": 0, "lost": 0})["demos"] += 1
    for p in people.values():
        p["conversion"] = round(100 * p["won"] / p["leads"], 1) if p["leads"] else 0.0
    recent = sorted(leads, key=lambda r: _aware(r.created_at), reverse=True)[:8]
    upcoming = sorted([a for a in demos if a.status == "planned" and _aware(a.at) >= now], key=lambda a: _aware(a.at))[:5]
    month_start = start.replace(day=1)
    sources = Counter(r.source for r in leads if _aware(r.created_at) >= month_start)
    return {
        "kpis": {"total": len(leads), "new": stage_count.get("new", 0),
                 "demos_scheduled": sum(1 for a in demos if a.status == "planned"),
                 "demos_completed": sum(1 for a in demos if a.status == "done"),
                 "active": sum(stage_count.get(s, 0) for s in ACTIVE_STAGES),
                 "won": stage_count.get("won", 0)},
        "pipeline": pipeline,
        "today": {"calls_pending": sum(1 for f in open_due if f.kind == "call"), "demos": len(demos_today),
                  "followups_due": len(today_fu), "overdue": len(overdue),
                  "items": [followup_out(f, by_id[f.lead_id]) for f in (overdue + today_fu)[:12]],
                  "demo_items": [demo_out(a, by_id.get(a.lead_id)) for a in demos_today]},
        "no_next_step": [{"id": r.id, "company": r.company, "stage": r.stage, "owner_name": r.owner_name} for r in no_next[:20]],
        "no_next_step_count": len(no_next),
        "unassigned": sum(1 for r in leads if r.owner_id is None and r.stage in OPEN_STAGES),
        "recent": [lead_out(r, next_map.get(r.id)) for r in recent],
        "people": sorted(people.values(), key=lambda p: (-p["won"], -p["leads"])),
        "upcoming_demos": [demo_out(a, by_id.get(a.lead_id)) for a in upcoming],
        "sources_month": [{"source": s, "leads": n} for s, n in sources.most_common()],
        "level": ctx.level,
    }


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
    business_type: str = ""
    notes: str = ""
    owner_id: str | None = None
    source: str = ""
    source_ref: str = ""
    streams: dict | list | None = None
    jobs_month: int | None = None
    erp: str = ""
    data_entry_staff: int | None = None
    pain_points: str = ""
    referred_by: str = ""
    interest: str = ""
    force: bool = False                 # add although it looks like a lead we have (the person was warned)
    next_step_type: str = ""            # the phone app sends the first next step; without it: a first call today
    next_step_at: datetime | None = None


_SIMPLE = ("cb_license", "city", "area", "address", "alt_phone", "email", "website", "contact_name", "contact_role",
           "notes", "source_ref", "erp", "pain_points")


def _clean_streams_any(v: dict | list | None) -> dict:
    if isinstance(v, list):
        return {s: True for s in _streams_in(v)}
    return _clean_streams(v)


def _new_lead(db: Session, data: LeadIn, user: User, source: str, owner: User | None = None) -> SalesLead:
    lead = SalesLead(company=data.company.strip()[:255], company_key=company_key(data.company), phone=data.phone.strip()[:50],
                     phone_key=phone_key(data.phone), source=source, created_by_name=_name(user), created_by_id=user.id,
                     updated_by_name=_name(user))
    for k in _SIMPLE:
        setattr(lead, k, (getattr(data, k) or "").strip())
    lead.city = lead.city or "Chennai"
    lead.business_type = data.business_type if data.business_type in BUSINESS_TYPES else ""
    lead.streams = _clean_streams_any(data.streams)
    lead.jobs_month = data.jobs_month if data.jobs_month and data.jobs_month > 0 else None
    lead.data_entry_staff = data.data_entry_staff if data.data_entry_staff and data.data_entry_staff > 0 else None
    lead.referred_by = (data.referred_by or "").strip()[:255]
    if data.interest in ("hot", "warm", "cold"):
        lead.interest = data.interest
    if owner is not None:
        lead.owner_id, lead.owner_name = owner.id, _name(owner)
    lead.score = score(lead)
    db.add(lead)
    db.flush()
    _log(db, lead, user, "added", f"Added ({source})")
    return lead


@router.post("/leads")
def add_lead(payload: LeadIn, db: Session = Depends(get_db), ctx: Ctx = Depends(_ctx)) -> dict:
    """Company and mobile are needed. A company or mobile we already have is a 409 with that lead -
    the screen warns, and sends force=true if the person still wants a new lead. Every lead gets a
    salesperson (the one picked, or whoever adds it) and a first call today."""
    if not payload.company.strip():
        raise HTTPException(status_code=400, detail="Give the company name.")
    if len(phone_key(payload.phone)) < 10:
        raise HTTPException(status_code=400, detail="Give a 10-digit mobile number.")
    source = payload.source if payload.source in SOURCES else "other"
    owner = _member(db, payload.owner_id) if payload.owner_id else ctx.user
    if owner is None:
        raise HTTPException(status_code=400, detail="Pick a salesperson from the team.")
    dup = _duplicate(db, payload.company, payload.phone)
    if dup is not None and not payload.force:
        raise HTTPException(status_code=409, detail={
            "message": f"Looks like a lead we have: {dup.company}" + (f" (owned by {dup.owner_name})" if dup.owner_name else ""),
            "lead": lead_out(dup)})
    lead = _new_lead(db, payload, ctx.user, source, owner)
    if dup is not None:
        _log(db, lead, ctx.user, "note", f"Added although it looks like {dup.company} (warned)")
    if payload.next_step_type:
        if payload.next_step_type not in NEXT_STEPS or payload.next_step_at is None:
            raise HTTPException(status_code=400, detail="Pick the next step and when.")
        add_followup(db, lead, ctx.user, STEP_KIND[payload.next_step_type], payload.next_step_at, STEP_LABEL[payload.next_step_type],
                     owner, step=payload.next_step_type)
    else:
        add_followup(db, lead, ctx.user, "call", datetime.now(timezone.utc), "First call", owner)
    db.commit()
    return lead_out(lead, _next_open(db, [lead.id]).get(lead.id))


def _squash(s: str | None) -> str:
    return re.sub(r"[\W_]+", "", (s or "").lower())


def _found(r: SalesLead, q: str) -> bool:
    """The search box: every word is somewhere on the lead, or one field holds the whole text when spaces and
    signs are left out ("5ways" and "5-ways" find "5 WAYS LOGISTICS", "9840012345" finds "98400 12345")."""
    fields = (r.company, r.phone, r.contact_name, r.city, r.area, r.email, r.erp)
    text = " ".join(f or "" for f in fields).lower()
    if all(w in text for w in q.lower().split()):
        return True
    k = _squash(q)
    return len(k) >= 3 and any(k in _squash(f) for f in fields)


@router.get("/leads")
def list_leads(q: str = "", stage: str = "", owner: str = "", city: str = "", source: str = "", stream: str = "",
               erp: str = "", fit: str = "", created_from: str = "", created_to: str = "", interest: str = "",
               area: str = "", contact: str = "", sort: str = "", due: str = "",
               db: Session = Depends(get_db), ctx: Ctx = Depends(_ctx)) -> dict:
    """The lead list (website + phone). Phone filters (2026-12-22): interest (hot / warm / cold), area, contact
    (never = no contact yet, 7 / 30 = no contact in that many days); sort best (call_score) / az / recent
    (the default). areas / sources: what there is to pick, with counts."""
    query = db.query(SalesLead)
    base = query
    if stage == "open":
        query = query.filter(SalesLead.stage.in_(OPEN_STAGES))
    elif stage == "active":
        query = query.filter(SalesLead.stage.in_(ACTIVE_STAGES))
    elif stage:
        query = query.filter(SalesLead.stage == stage)
    if owner == "none":
        query = query.filter(SalesLead.owner_id.is_(None))
    elif owner == "me":
        query = query.filter(SalesLead.owner_id == ctx.user.id)
    elif owner:
        query = query.filter(SalesLead.owner_id == owner)
    if city:
        query = query.filter(SalesLead.city == city)
    if source:
        query = query.filter(SalesLead.source == source)
    if erp == "none":                      # "Not known": no ERP typed on the lead
        query = query.filter(func.trim(SalesLead.erp) == "")
    elif erp.strip():                      # typed by hand - "Live IMPEX" and "live impex" are one ERP
        query = query.filter(func.lower(func.trim(SalesLead.erp)) == erp.strip().lower())
    fit_base = query                       # the "ERP fit" counts: every other filter applied, not fit itself
    if fit in (*ERP_FITS, "unknown"):
        query = query.filter(SalesLead.erp_fit == fit)
    start, end = _range(created_from, created_to)
    if start:
        query = query.filter(SalesLead.created_at >= start)
        fit_base = fit_base.filter(SalesLead.created_at >= start)
    if end:
        query = query.filter(SalesLead.created_at < end)
        fit_base = fit_base.filter(SalesLead.created_at < end)
    fits = Counter(f for (f,) in fit_base.with_entities(SalesLead.erp_fit).all())
    rows = query.order_by(SalesLead.created_at.desc()).limit(3000).all()
    if stream:
        rows = [r for r in rows if stream in _streams_list(r.streams)]
    if interest in ("hot", "warm", "cold"):
        rows = [r for r in rows if r.interest == interest]
    if area.strip():
        rows = [r for r in rows if (r.area or "").strip().lower() == area.strip().lower()]
    now = datetime.now(timezone.utc)
    if contact == "never":
        rows = [r for r in rows if r.last_contact_at is None]
    elif contact in ("7", "30"):
        cut = now - timedelta(days=int(contact))
        rows = [r for r in rows if r.last_contact_at is None or _aware(r.last_contact_at) < cut]
    if due == "today":                 # next step due by the end of today (late ones too)
        end_today = _ist_day_end(now)
        rows = [r for r in rows if r.stage in OPEN_STAGES and r.next_action_at is not None and _aware(r.next_action_at) < end_today]
    elif due == "none":                # open, nothing planned
        rows = [r for r in rows if r.stage in OPEN_STAGES and r.next_action_at is None]
    if q.strip():
        rows = [r for r in rows if _found(r, q)]
    if sort == "best":
        rows.sort(key=lambda r: (-call_score(r, now)[0], r.company.lower()))
    elif sort == "az":
        rows.sort(key=lambda r: r.company.lower())
    shown = rows[:500]
    nxt = _next_open(db, [r.id for r in shown])
    counts = Counter(s for (s,) in base.with_entities(SalesLead.stage).all())
    cities = sorted({c for (c,) in base.with_entities(SalesLead.city).distinct().all() if c})
    erps: dict[str, str] = {}               # one entry per ERP, whatever the capitals
    for (e,) in base.with_entities(SalesLead.erp).distinct().all():
        if (e or "").strip():
            erps.setdefault(e.strip().lower(), e.strip())
    areas = Counter((a or "").strip() for (a,) in base.with_entities(SalesLead.area).all() if (a or "").strip())
    sources = Counter(x for (x,) in base.with_entities(SalesLead.source).all() if x)
    return {"leads": [lead_out(r, nxt.get(r.id)) for r in shown], "total": len(rows), "views": _view_counts(base, ctx, now),
            "map": sales_geo.map_info(),
            "areas": [{"name": a, "count": n} for a, n in areas.most_common(40)],
            "sources": [{"key": k, "count": n} for k, n in sources.most_common()],
            "stages": {s: counts.get(s, 0) for s in STAGES}, "cities": cities,
            "erps": sorted(erps.values(), key=str.lower),
            "fits": {f: fits.get(f, 0) for f in (*ERP_FITS, "unknown")}}


def _view_counts(base, ctx: Ctx, now: datetime) -> dict:
    """The website's saved-view tabs: how many leads each built-in view holds (the views are the same filters)."""
    end_today = _ist_day_end(now)
    out = {"best": 0, "due": 0, "never": 0, "mine": 0, "parrys": 0, "all": 0}
    for stage, fit, nxt_at, last, owner, area in base.with_entities(
            SalesLead.stage, SalesLead.erp_fit, SalesLead.next_action_at, SalesLead.last_contact_at,
            SalesLead.owner_id, SalesLead.area).all():
        out["all"] += 1
        out["mine"] += owner == ctx.user.id
        if stage not in OPEN_STAGES:
            continue
        out["best"] += fit == "ready"
        out["due"] += nxt_at is not None and _aware(nxt_at) < end_today
        out["never"] += last is None
        out["parrys"] += (area or "").strip().lower() == "parrys"
    return out


def _ist_day_end(now: datetime) -> datetime:
    d = _aware(now).astimezone(IST)
    return datetime(d.year, d.month, d.day, tzinfo=IST) + timedelta(days=1)


class BulkNext(BaseModel):
    step: str = "call"
    due_at: datetime | None = None      # one time for all - or spread from `start`, per_day a working day
    start: str = ""                     # YYYY-MM-DD (IST)
    per_day: int = 0
    time: str = "10:00"                 # HH:MM (IST) for the spread


class BulkIn(BaseModel):
    ids: list[str]
    owner_id: str | None = None
    stage: str = ""
    next: BulkNext | None = None
    to_phone: bool = False              # on my Today list in the phone app (a call due now, mine)


def _spread(n: int, start: str, per_day: int, at: str) -> list[datetime]:
    """n due times, per_day a working day (Monday to Saturday) from `start` (IST), at `at`."""
    try:
        d = datetime.strptime(start, "%Y-%m-%d").date() if start else datetime.now(IST).date()
        hh, mm = (int(x) for x in (at or "10:00").split(":")[:2])
    except ValueError:
        raise HTTPException(status_code=400, detail="Give the start date and time.")
    out: list[datetime] = []
    while len(out) < n:
        if d.weekday() != 6:
            out += [datetime(d.year, d.month, d.day, hh, mm, tzinfo=IST)] * min(per_day, n - len(out))
        d += timedelta(days=1)
    return out


@router.post("/leads/bulk")
def bulk_leads(payload: BulkIn, background: BackgroundTasks, db: Session = Depends(get_db), ctx: Ctx = Depends(_ctx)) -> dict:
    """The website's bulk bar and Home's "Plan first calls" (2026-12-22), on up to 500 leads: give them a salesperson,
    set one next step (the open ones are replaced - a lead has ONE next step; with start +
    per_day the calls are spread over the working days), move them to an open stage, or put them on my Today list
    in the phone app. Closed leads keep their stage and plans. Returns what changed."""
    ids = list(dict.fromkeys(payload.ids))[:500]
    if not ids:
        raise HTTPException(status_code=400, detail="Pick at least one lead.")
    owner = None
    if payload.owner_id:
        owner = _member(db, payload.owner_id)
        if owner is None:
            raise HTTPException(status_code=400, detail="Pick someone from the team.")
    if payload.stage and payload.stage not in OPEN_STAGES:
        raise HTTPException(status_code=400, detail="Use Won or Lost on the lead itself.")
    if payload.stage == "implementation_pending":
        raise HTTPException(status_code=400, detail="Implementation Pending needs the hand-over to Support - do it on each lead.")
    nxt = payload.next
    if nxt is not None:
        if nxt.step not in NEXT_STEPS:
            raise HTTPException(status_code=400, detail="Pick the next step.")
        if nxt.due_at is None and nxt.per_day <= 0:
            raise HTTPException(status_code=400, detail="Pick when.")
    leads = db.query(SalesLead).filter(SalesLead.id.in_(ids)).all()
    leads.sort(key=lambda r: ids.index(r.id))
    out = {"leads": len(leads), "assigned": 0, "planned": 0, "moved": 0, "to_phone": 0, "closed_skipped": 0}
    now = datetime.now(timezone.utc)
    open_leads = [r for r in leads if r.stage in OPEN_STAGES]
    out["closed_skipped"] = len(leads) - len(open_leads) if (nxt or payload.stage or payload.to_phone) else 0
    times = (_spread(len(open_leads), nxt.start, nxt.per_day, nxt.time) if nxt is not None and nxt.per_day > 0
             else [nxt.due_at] * len(open_leads) if nxt is not None else [])
    for lead in leads:
        lead.updated_by_name = ctx.name
        if owner is not None and lead.owner_id != owner.id:
            old = lead.owner_id
            lead.owner_id, lead.owner_name = owner.id, _name(owner)
            for f in db.query(SalesFollowUp).filter(SalesFollowUp.lead_id == lead.id, SalesFollowUp.status == "open",
                                                    or_(SalesFollowUp.owner_id == old, SalesFollowUp.owner_id.is_(None))).all():
                f.owner_id, f.owner_name = owner.id, _name(owner)
            _log(db, lead, ctx.user, "assign", f"Assigned to {_name(owner)}")
            out["assigned"] += 1
        elif lead.owner_id is None and ctx.takes_leads:
            lead.owner_id, lead.owner_name = ctx.user.id, ctx.name
    for i, lead in enumerate(open_leads):
        if payload.stage and payload.stage != lead.stage:
            _set_stage(db, lead, ctx.user, payload.stage)
            out["moved"] += 1
        if nxt is not None:
            for f in db.query(SalesFollowUp).filter(SalesFollowUp.lead_id == lead.id, SalesFollowUp.status == "open").all():
                f.status, f.outcome, f.done_at, f.done_by_name = "cancelled", "Replaced by the next step", now, ctx.name
            who = ctx.user if lead.owner_id is None else (_member(db, lead.owner_id) or ctx.user)
            f = add_followup(db, lead, ctx.user, STEP_KIND[nxt.step], times[i], STEP_LABEL[nxt.step], who, step=nxt.step)
            _log(db, lead, ctx.user, "followup", f"Next step: {STEP_LABEL[nxt.step]} on {_when(f.due_at)}")
            out["planned"] += 1
        if payload.to_phone:
            end_today = _ist_day_end(now)
            has = db.query(SalesFollowUp.id).filter(SalesFollowUp.lead_id == lead.id, SalesFollowUp.status == "open",
                                                    SalesFollowUp.owner_id == ctx.user.id,
                                                    SalesFollowUp.due_at < end_today).first()
            if not has:
                add_followup(db, lead, ctx.user, "call", now, "Sent to the phone from the website", ctx.user, step="call")
                _log(db, lead, ctx.user, "followup", f"On {ctx.name}'s phone today")
            out["to_phone"] += 1
        lead.score = score(lead)
    db.commit()
    if owner is not None and owner.id != ctx.user.id and out["assigned"]:
        _notify(background, db, [owner.id], "Leads for you", f"{ctx.name} gave you {out['assigned']} lead(s).", "/sales/leads", f"bulk-{now.timestamp():.0f}")
    return out


@router.get("/lead-check")
def lead_check(company: str = "", phone: str = "", db: Session = Depends(get_db), ctx: Ctx = Depends(_ctx)) -> dict:
    """Add lead, while typing (2026-12-22): a lead we already have with this company or mobile - "Already in
    CRM: X. Open it?"."""
    dup = _duplicate(db, company, phone) if (len(company_key(company)) >= 3 or len(phone_key(phone)) >= 10) else None
    if dup is None:
        return {"lead": None}
    return {"lead": {"id": dup.id, "company": dup.company, "owner_name": dup.owner_name,
                     "stage": dup.stage, "phone_match": len(phone_key(phone)) >= 8 and dup.phone_key == phone_key(phone)}}


@router.get("/leads/{lead_id}")
def get_lead(lead_id: str, db: Session = Depends(get_db), ctx: Ctx = Depends(_ctx)) -> dict:
    lead = _lead_for(db, lead_id, ctx)
    acts = db.query(SalesActivity).filter(SalesActivity.lead_id == lead.id).order_by(SalesActivity.created_at.desc()).all()
    demos = db.query(SalesAppointment).filter(SalesAppointment.lead_id == lead.id).order_by(SalesAppointment.at.desc()).all()
    fus = db.query(SalesFollowUp).filter(SalesFollowUp.lead_id == lead.id).order_by(SalesFollowUp.due_at.desc()).all()
    props = db.query(SalesProposal).filter(SalesProposal.lead_id == lead.id).order_by(SalesProposal.version.desc()).all()
    cust = db.query(SalesCustomer).filter(SalesCustomer.lead_id == lead.id).first()
    people = db.query(SalesContact).filter(SalesContact.lead_id == lead.id).order_by(SalesContact.created_at).all()
    erp = db.get(SalesErp, lead.erp_id) if lead.erp_id else None
    nxt = min((f for f in fus if f.status == "open"), key=lambda f: _aware(f.due_at), default=None)
    planned = next(iter(_live_demos(demos, {lead.id: lead.stage}, datetime.now(timezone.utc))), None)
    return {**lead_out(lead, nxt), "next_demo": demo_out(planned) if planned else None,
            "activities": [{"id": a.id, "kind": a.kind, "outcome": a.outcome, "note": a.note, "by": a.by_name,
                            "at": _iso(a.created_at)} for a in acts],
            "demos": [demo_out(a) for a in demos], "followups": [followup_out(f) for f in fus],
            "proposals": [proposal_out(p) for p in props], "customer": customer_out(cust) if cust else None,
            "contacts": [contact_out(p) for p in people], "erp_info": sales_erp.erp_out(erp) if erp else None,
            "pricing": PRICING}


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
    business_type: str | None = None
    notes: str | None = None
    erp: str | None = None
    data_entry_staff: int | None = None
    jobs_month: int | None = None
    branches: int | None = None
    streams: list[str] | None = None
    pain_points: str | None = None
    source: str | None = None
    owner_id: str | None = None
    do_not_call: bool | None = None
    interest: str | None = None
    referred_by: str | None = None
    no_followup_reason: str | None = None
    force: bool = False


_LABELS = {"company": "company", "phone": "mobile", "contact_name": "contact", "contact_role": "designation",
           "business_type": "business type", "jobs_month": "jobs a month", "streams": "shipment types",
           "data_entry_staff": "operators", "branches": "branches", "pain_points": "pain points", "no_followup_reason": "no follow-up reason"}


@router.patch("/leads/{lead_id}")
def patch_lead(lead_id: str, payload: LeadPatch, background: BackgroundTasks, db: Session = Depends(get_db),
               ctx: Ctx = Depends(_ctx)) -> dict:
    lead = _lead_for(db, lead_id, ctx, write=True)
    data = payload.model_dump(exclude_unset=True)
    force = data.pop("force", False)
    if "company" in data and not (data["company"] or "").strip():
        raise HTTPException(status_code=400, detail="Give the company name.")
    if "phone" in data and len(phone_key(data["phone"] or "")) < 10:
        raise HTTPException(status_code=400, detail="Give a 10-digit mobile number.")
    if ("company" in data or "phone" in data) and not force:
        dup = _duplicate(db, data.get("company", lead.company), data.get("phone", lead.phone), exclude=lead.id)
        if dup is not None:
            raise HTTPException(status_code=409, detail={"message": f"Looks like a lead we have: {dup.company}",
                                                         "lead": {"company": dup.company, "owner_name": dup.owner_name}})
    old_owner = lead.owner_id
    if "owner_id" in data:
        new_id = data.pop("owner_id")
        if new_id != lead.owner_id:
            owner = _member(db, new_id)
            if owner is None:
                raise HTTPException(status_code=400, detail="Every lead needs a salesperson from the team.")
            lead.owner_id, lead.owner_name = owner.id, _name(owner)
            for f in db.query(SalesFollowUp).filter(SalesFollowUp.lead_id == lead.id, SalesFollowUp.status == "open",
                                                    or_(SalesFollowUp.owner_id == old_owner, SalesFollowUp.owner_id.is_(None))).all():
                f.owner_id, f.owner_name = owner.id, _name(owner)
            _log(db, lead, ctx.user, "assign", f"Assigned to {_name(owner)}")
    if "interest" in data and data["interest"] not in ("", "hot", "warm", "cold"):
        raise HTTPException(status_code=400, detail="Interest is hot, warm or cold.")
    if "business_type" in data and data["business_type"] not in ("", *BUSINESS_TYPES):
        raise HTTPException(status_code=400, detail="Unknown business type.")
    if "source" in data and data["source"] not in SOURCES:
        raise HTTPException(status_code=400, detail="Unknown lead source.")
    if "streams" in data:
        lead.streams = {s: True for s in _streams_in(data.pop("streams"))}
        changed = ["shipment types"]
    else:
        changed = []
    for k in ("jobs_month", "data_entry_staff", "branches"):
        if k in data:
            v = data.pop(k)
            if v is not None and v < 0:
                raise HTTPException(status_code=400, detail="Numbers cannot be negative.")
            setattr(lead, k, v or None)
            changed.append(_LABELS[k])
    for k, v in data.items():
        new = v.strip() if isinstance(v, str) else v
        if getattr(lead, k) != new:
            setattr(lead, k, new)
            changed.append(_LABELS.get(k, k.replace("_", " ")))
    lead.company_key, lead.phone_key = company_key(lead.company), phone_key(lead.phone)
    if changed:
        _log(db, lead, ctx.user, "edit", "Changed: " + ", ".join(dict.fromkeys(changed)))
    lead.score = score(lead)
    db.commit()
    if lead.owner_id and lead.owner_id != old_owner and lead.owner_id != ctx.user.id:
        _notify(background, db, [lead.owner_id], "A lead for you", f"{ctx.name} gave you {lead.company}.",
                f"/sales/lead/{lead.id}", f"lead-{lead.id}")
    return get_lead(lead.id, db, ctx)


class PinIn(BaseModel):
    lat: float = Field(ge=6, le=38)         # India
    lng: float = Field(ge=68, le=98)


@router.put("/leads/{lead_id}/pin")
def set_pin(lead_id: str, payload: PinIn, db: Session = Depends(get_db), ctx: Ctx = Depends(_ctx)) -> dict:
    lead = _lead_for(db, lead_id, ctx, write=True)
    lead.pin_lat, lead.pin_lng = round(payload.lat, 6), round(payload.lng, 6)
    _log(db, lead, ctx.user, "edit", "Set the exact place on the map")
    db.commit()
    return lead_out(lead)


@router.delete("/leads/{lead_id}/pin")
def clear_pin(lead_id: str, db: Session = Depends(get_db), ctx: Ctx = Depends(_ctx)) -> dict:
    lead = _lead_for(db, lead_id, ctx, write=True)
    if lead.pin_lat is not None:
        lead.pin_lat = lead.pin_lng = None
        _log(db, lead, ctx.user, "edit", "Removed the exact place on the map")
    db.commit()
    return lead_out(lead)


class ActivityIn(BaseModel):
    kind: str                            # call | whatsapp | email | meeting | note
    note: str = ""
    outcome: str = ""


@router.post("/leads/{lead_id}/activity")
def add_activity(lead_id: str, payload: ActivityIn, db: Session = Depends(get_db), ctx: Ctx = Depends(_ctx)) -> dict:
    """Something happened with the lead. A talk (a call that reached them, a meeting) moves it to Discussion; a call
    not picked moves a New lead to Trying; a WhatsApp or email sent is a contact, but not yet a talk."""
    if payload.kind not in (*FOLLOWUP_KINDS, "note"):
        raise HTTPException(status_code=400, detail="An activity is a call, WhatsApp, email, meeting or note.")
    if not payload.note.strip() and not payload.outcome.strip():
        raise HTTPException(status_code=400, detail="Write what happened.")
    lead = _lead_for(db, lead_id, ctx, write=True)
    _log(db, lead, ctx.user, payload.kind, payload.note.strip(), payload.outcome.strip()[:30])
    if payload.kind == "call" and _is_missed(payload.outcome):
        _missed(db, lead, ctx.user, attempt=not payload.outcome.strip().lower().startswith("wrong"))
    elif payload.kind in ("whatsapp", "email"):
        lead.last_contact_at = datetime.now(timezone.utc)
    elif payload.kind != "note":
        lead.last_contact_at, lead.no_answer_count = datetime.now(timezone.utc), 0
        _advance(db, lead, ctx.user, "discussion")
    db.commit()
    return get_lead(lead.id, db, ctx)


STEP_LABEL = {"call": "Call", "demo": "Demo", "meeting": "Meeting", "send_details": "Send details", "wait": "Wait for them",
              "proposal": "Send proposal"}
RESULT_LABEL = {"spoke": "Spoke", "no_answer": "Ringing – Not Picked", "busy": "Busy, call back", "wrong_number": "Wrong number",
                "not_interested": "Not interested"}
KIND_LABEL_DONE = {"whatsapp": "WhatsApp sent", "email": "Email sent", "meeting": "Met", "note": "Note"}
# A call that did not connect, as its activity says it. "no answer": the name before 28 Dec 2026, on older calls.
MISSED_CALL = ("ringing – not picked", "no answer", "busy", "wrong number")
TRIES = 3                                # this many calls in a row not reached: WhatsApp, On Hold or Lost instead


def _missed(db: Session, lead: SalesLead, user: User | None, attempt: bool = True) -> None:
    """A call that did not reach them (30 Dec 2026): not a contact. Ringing and busy count as an attempt, a wrong
    number does not. A New lead moves to Trying; any other stage stays (a lead On Hold stays on hold)."""
    if attempt:
        lead.no_answer_count = (lead.no_answer_count or 0) + 1
    if lead.stage == "new":
        _set_stage(db, lead, user, "trying")


def _is_missed(outcome: str) -> bool:
    return outcome.strip().lower().replace("_", " ").startswith(MISSED_CALL)


class RemindTo(BaseModel):
    name: str = ""
    phone: str


class DemoIn(BaseModel):
    at: datetime
    demo_type: str = "online"
    with_id: str | None = None           # conducted by (default: me)
    place: str = ""
    attendees: str = ""
    streams: list[str] = []
    erp: str = ""
    manual_process: str = ""
    jobs_month: int | None = None
    pain_points: str = ""
    note: str = ""
    remind: bool | None = None           # WhatsApp to the customer an hour before; None = as it is (off for a new one)
    remind_to: list[RemindTo] = []       # who gets it; someone new is added to the lead's People


class AfterCallIn(BaseModel):
    kind: str = "call"                   # call, or what else was done: whatsapp / email / meeting / note
    result: str = "spoke"                # CALL_RESULTS (a call); the other kinds leave it at spoke
    next_step: str = ""                  # NEXT_STEPS; "" only with wrong number / not interested, with a reason
    when: datetime | None = None
    note: str = ""
    erp: str = ""                        # asked when the lead's ERP is not known
    followup_id: str | None = None       # the follow-up this call was for (Done on Today)
    no_next_reason: str = ""
    then: str = ""                       # after TRIES attempts: "on_hold" (next_step = the call-back date) | "lost"
    seconds: int | None = None           # how long the person was away on the call (the phone app measures it)
    demo: DemoIn | None = None           # next step Demo (2026-12-22): book it - online / at their office, when, who joins
    jobs_month: int | None = None        # Outreach (2026-12-23): total jobs a month, asked after a call that connected


@router.post("/leads/{lead_id}/after-call")
def after_call(lead_id: str, payload: AfterCallIn, background: BackgroundTasks, db: Session = Depends(get_db),
               ctx: Ctx = Depends(_ctx)) -> dict:
    """The phone app's after-call sheet in one save: what happened (an activity), the next step and when (a
    follow-up - a lead is never left without one), last contact and no-answer count, and the ERP if it was
    asked. The follow-up it was for, and any open one already due, are closed with this outcome; open ones
    not yet due are cancelled - the new next step replaces them."""
    if payload.result not in CALL_RESULTS:
        raise HTTPException(status_code=400, detail="Pick what happened.")
    if payload.kind not in (*FOLLOWUP_KINDS, "note"):
        raise HTTPException(status_code=400, detail="Pick what it was.")
    is_call = payload.kind == "call"
    if not is_call:
        payload.result = "spoke"
    lead = _lead_for(db, lead_id, ctx, write=True)
    if lead.stage not in OPEN_STAGES:
        raise HTTPException(status_code=400, detail="This lead is closed.")
    ends = payload.result in ("wrong_number", "not_interested")
    if payload.then not in ("", "on_hold", "lost"):
        raise HTTPException(status_code=400, detail="After the call: On Hold or Lost.")
    if payload.then == "lost":           # closed as "no response": no next step
        payload.next_step, payload.demo, payload.no_next_reason, ends = "", None, "Lost: no response", True
    elif payload.then == "on_hold" and not payload.next_step:
        raise HTTPException(status_code=400, detail="Pick the date to call back.")
    booking = payload.next_step == "demo" and payload.demo is not None
    if booking:
        payload.when = payload.demo.at
    if payload.next_step:
        if payload.next_step not in NEXT_STEPS:
            raise HTTPException(status_code=400, detail="Pick the next step.")
        if payload.when is None:
            raise HTTPException(status_code=400, detail="Pick when.")
    elif not (ends and payload.no_next_reason.strip()):
        raise HTTPException(status_code=400, detail="Pick the next step and when - a lead always has one.")
    now = datetime.now(timezone.utc)
    said = RESULT_LABEL[payload.result] if is_call else ""
    if is_call and payload.seconds:
        said_long = f"{said} ({payload.seconds // 60}m {payload.seconds % 60}s)"
    else:
        said_long = said
    _log(db, lead, ctx.user, payload.kind, payload.note.strip(), said_long[:30])
    if payload.result in ("no_answer", "busy", "wrong_number"):
        _missed(db, lead, ctx.user, attempt=payload.result != "wrong_number")
    elif payload.kind in ("whatsapp", "email"):        # sent, not talked: the attempts stay counted
        lead.last_contact_at = now
    elif payload.kind != "note":
        lead.last_contact_at, lead.no_answer_count = now, 0
        _advance(db, lead, ctx.user, "discussion")
    if payload.erp.strip() and not (lead.erp or "").strip():
        lead.erp = payload.erp.strip()[:100]
        _log(db, lead, ctx.user, "edit", "Changed: ERP")
    if payload.jobs_month is not None:
        if not 0 < payload.jobs_month <= 1_000_000:
            raise HTTPException(status_code=400, detail="Jobs a month must be a number above 0.")
        if payload.jobs_month != lead.jobs_month:
            lead.jobs_month = payload.jobs_month
            _log(db, lead, ctx.user, "edit", "Changed: Jobs a month")
    picked = _pick_called(db, lead, ctx.user, now)
    if lead.owner_id is None and (picked or ctx.takes_leads):     # calling a lead from my batch makes it mine
        lead.owner_id, lead.owner_name = ctx.user.id, ctx.name
    outcome = " - ".join(x for x in (said or KIND_LABEL_DONE.get(payload.kind, ""), payload.note.strip()) if x)
    q = db.query(SalesFollowUp).filter(SalesFollowUp.lead_id == lead.id, SalesFollowUp.status == "open")
    for f in q.all():          # the sheet sets the lead's ONE next step: due ones are done, later ones replaced
        if f.id == payload.followup_id or _aware(f.due_at) <= now:
            f.status, f.outcome, f.done_at, f.done_by_name = "done", outcome[:2000], now, ctx.name
        else:
            f.status, f.outcome, f.done_at, f.done_by_name = "cancelled", "Replaced by the next step", now, ctx.name
    if booking:                # the demo itself is the next step (no follow-up for it)
        _book_demo(db, lead, payload.demo, ctx, background)
    elif payload.next_step:
        nf = add_followup(db, lead, ctx.user, STEP_KIND[payload.next_step], payload.when, STEP_LABEL[payload.next_step],
                          ctx.user if lead.owner_id is None else (_member(db, lead.owner_id) or ctx.user),
                          step=payload.next_step)
        _log(db, lead, ctx.user, "followup", f"Next step: {STEP_LABEL[payload.next_step]} on {_when(nf.due_at)}")
    else:
        lead.no_followup_reason = payload.no_next_reason.strip()[:500]
    if payload.then == "on_hold":
        _set_stage(db, lead, ctx.user, "on_hold", f"not reached in {lead.no_answer_count} calls" if lead.no_answer_count else "")
    elif payload.then == "lost":
        _lose(db, lead, ctx, "no_response")
    lead.updated_by_name = ctx.name
    lead.score = score(lead)
    _sync_next(db, lead)
    db.commit()
    out = get_lead(lead.id, db, ctx)
    out["suggest_whatsapp"] = payload.result in ("no_answer", "busy") and lead.no_answer_count >= TRIES
    return out


def contact_out(p: SalesContact) -> dict:
    return {"id": p.id, "lead_id": p.lead_id, "name": p.name, "role": p.role, "phone": p.phone, "email": p.email,
            "is_decision_maker": p.is_decision_maker, "added_by_name": p.added_by_name}


class ContactIn(BaseModel):
    name: str
    role: str = ""
    phone: str = ""
    email: str = ""
    is_decision_maker: bool = False


def _contact_save(db: Session, lead: SalesLead, p: SalesContact, data: ContactIn, ctx: Ctx, what: str) -> dict:
    """One decision maker per lead: marking one unmarks the others and copies the name to the lead. The lead's
    main contact is filled from the first person when it is blank."""
    if not data.name.strip():
        raise HTTPException(status_code=400, detail="Give the person's name.")
    p.name, p.role, p.phone, p.email = data.name.strip()[:255], data.role.strip()[:100], data.phone.strip()[:50], data.email.strip()[:255]
    p.is_decision_maker = data.is_decision_maker
    db.add(p)
    db.flush()
    if p.is_decision_maker:
        for o in db.query(SalesContact).filter(SalesContact.lead_id == lead.id, SalesContact.id != p.id,
                                               SalesContact.is_decision_maker.is_(True)).all():
            o.is_decision_maker = False
        lead.decision_maker = p.name
    elif (lead.decision_maker or "").strip().lower() == p.name.lower():
        lead.decision_maker = ""
    if not (lead.contact_name or "").strip():
        lead.contact_name, lead.contact_role = p.name, p.role
    _log(db, lead, ctx.user, "edit", f"{what}: {p.name}" + (" (decision maker)" if p.is_decision_maker else ""))
    lead.updated_by_name = ctx.name
    db.commit()
    return contact_out(p)


@router.get("/jobs")
def jobs_of_leads(db: Session = Depends(get_db), ctx: Ctx = Depends(_ctx)) -> dict[str, int]:
    """The jobs a month of every lead that told us - the small badge beside a company's name, on every screen."""
    return {r.id: jobs_total(r) for r in db.query(SalesLead).all() if jobs_total(r)}


class JobsIn(BaseModel):
    jobs_month: int


@router.put("/leads/{lead_id}/jobs")
def set_jobs(lead_id: str, payload: JobsIn, db: Session = Depends(get_db), ctx: Ctx = Depends(_ctx)) -> dict:
    """The average jobs a month they told us - at any stage, a customer's too."""
    lead = _lead_for(db, lead_id, ctx, write=True)
    if not 0 < payload.jobs_month <= 1_000_000:
        raise HTTPException(status_code=400, detail="Enter the jobs a month as a number.")
    if payload.jobs_month != jobs_total(lead):
        _log(db, lead, ctx.user, "note", f"Jobs a month: {jobs_total(lead) or '-'} to {payload.jobs_month}")
        lead.jobs_month = payload.jobs_month
        for c in db.query(SalesCustomer).filter(SalesCustomer.lead_id == lead.id):
            c.jobs_month = payload.jobs_month
    db.commit()
    return {"jobs_month": lead.jobs_month or jobs_total(lead)}


@router.post("/leads/{lead_id}/contacts")
def add_contact(lead_id: str, payload: ContactIn, db: Session = Depends(get_db), ctx: Ctx = Depends(_ctx)) -> dict:
    """A person at the lead (name, role, phone, email, decision maker)."""
    lead = _lead_for(db, lead_id, ctx, write=True)
    return _contact_save(db, lead, SalesContact(lead_id=lead.id, name="", added_by_name=ctx.name), payload, ctx, "Person added")


def _contact_for(db: Session, contact_id: str, ctx: Ctx) -> tuple[SalesContact, SalesLead]:
    p = db.get(SalesContact, contact_id)
    if p is None:
        raise HTTPException(status_code=404, detail="Person not found.")
    return p, _lead_for(db, p.lead_id, ctx, write=True)


@router.put("/contacts/{contact_id}")
def edit_contact(contact_id: str, payload: ContactIn, db: Session = Depends(get_db), ctx: Ctx = Depends(_ctx)) -> dict:
    p, lead = _contact_for(db, contact_id, ctx)
    return _contact_save(db, lead, p, payload, ctx, "Person changed")


@router.delete("/contacts/{contact_id}")
def delete_contact(contact_id: str, db: Session = Depends(get_db), ctx: Ctx = Depends(_ctx)) -> dict:
    p, lead = _contact_for(db, contact_id, ctx)
    if p.is_decision_maker and (lead.decision_maker or "").strip().lower() == p.name.lower():
        lead.decision_maker = ""
    _log(db, lead, ctx.user, "edit", f"Person removed: {p.name}")
    db.delete(p)
    db.commit()
    return {"ok": True}


class StageIn(BaseModel):
    stage: str
    note: str = ""


@router.post("/leads/{lead_id}/stage")
def set_stage(lead_id: str, payload: StageIn, db: Session = Depends(get_db), ctx: Ctx = Depends(_ctx)) -> dict:
    """Move an open lead to any open stage (a slip can be corrected). Won and lost have their own calls."""
    if payload.stage not in OPEN_STAGES:
        raise HTTPException(status_code=400, detail="Use Won or Lost to close a lead.")
    lead = _lead_for(db, lead_id, ctx, write=True)
    if lead.stage not in OPEN_STAGES:
        raise HTTPException(status_code=400, detail="This lead is closed. Reopen it first.")
    if payload.stage == "implementation_pending" and not _has_customer(db, lead):
        raise HTTPException(status_code=400, detail="Hand over to Support first: fill in the hand-over form (price, start date, shipment types).")
    _set_stage(db, lead, ctx.user, payload.stage, payload.note.strip())
    db.commit()
    return get_lead(lead.id, db, ctx)


def _has_customer(db: Session, lead: SalesLead) -> bool:
    return db.query(SalesCustomer.id).filter(SalesCustomer.lead_id == lead.id).first() is not None


def _same_company_customer(db: Session, lead: SalesLead) -> SalesCustomer | None:
    if not lead.company_key:
        return None
    return (db.query(SalesCustomer).join(SalesLead, SalesLead.id == SalesCustomer.lead_id)
            .filter(SalesLead.company_key == lead.company_key, SalesLead.id != lead.id).first())


class HandoverIn(BaseModel):
    price_page: float
    platform_fee: float = 0
    plan: str = ""
    start_date: str
    streams: list[str] = []
    erp: str = ""
    jobs_month: int | None = None
    setup_contact: str = ""
    setup_phone: str = ""
    notes: str = ""


def _support_ticket(db: Session, lead: SalesLead, c: SalesCustomer, user: User) -> str | None:
    """A Requirements & Defects item on the Support dashboard: set up this customer. Never fails the hand-over."""
    from app.api.v1.support_items import default_owner_id
    from app.models.support_item import SupportItem, SupportItemNote
    try:
        with db.begin_nested():
            last = db.query(SupportItem).order_by(SupportItem.number.desc()).with_for_update().first()
            lines = [f"Handed over by {_name(user)} on {_when(c.handed_over_at or datetime.now(timezone.utc))}.",
                     f"Price agreed: Rs {float(c.price_page):g} a page" + (f" + Rs {float(c.platform_fee):,.0f} a month" if c.platform_fee else ""),
                     f"Start date: {c.start_date.strftime('%d %b %Y') if c.start_date else '-'}",
                     f"Shipment types: {', '.join(c.streams or []) or '-'}",
                     f"ERP: {c.erp or '-'}", f"Jobs a month: {c.jobs_month or '-'}",
                     f"Client contact for setup: {' - '.join(x for x in (c.setup_contact, c.setup_phone) if x) or '-'}"]
            if c.handover_notes:
                lines += ["", "Notes from Sales:", c.handover_notes]
            item = SupportItem(number=(last.number if last else 0) + 1, kind="requirement", priority="high", status="open",
                               title=f"Set up new customer: {lead.company}"[:300], details="\n".join(lines),
                               module="Customer setup", raised_by_id=user.id, raised_by_name=_name(user), source="form",
                               due_date=c.start_date, assigned_to_id=default_owner_id(db))
            db.add(item)
            db.flush()
            db.add(SupportItemNote(item_id=item.id, kind="created", text="Raised by the Sales hand-over",
                                   user_id=user.id, user_name=_name(user)))
        return item.id
    except Exception:  # noqa: BLE001 - the hand-over itself must still save
        import logging
        logging.getLogger(__name__).exception("sales hand-over: could not raise the Support ticket")
        return None


@router.post("/leads/{lead_id}/handover")
def handover(lead_id: str, payload: HandoverIn, background: BackgroundTasks, db: Session = Depends(get_db),
             ctx: Ctx = Depends(_ctx)) -> dict:
    """Hand over to Support (2026-12-22) - sales' finish line: the agreed price, start date, shipment types, ERP,
    jobs a month, the client's person for the setup and notes. Makes the customer record (the same one Won uses;
    never a second for the lead or the company), moves the lead to Implementation Pending, closes its open
    follow-ups, and tells Support: a ticket on the Support dashboard and a push to the Support phones."""
    lead = _lead_for(db, lead_id, ctx, write=True)
    if lead.stage not in OPEN_STAGES:
        raise HTTPException(status_code=400, detail="This lead is closed.")
    if _has_customer(db, lead):
        raise HTTPException(status_code=409, detail="Already handed over to Support.")
    same = _same_company_customer(db, lead)
    if same is not None:
        raise HTTPException(status_code=409, detail=f"{same.company} is already a customer (by {same.salesperson_name or 'someone'}).")
    if payload.price_page <= 0:
        raise HTTPException(status_code=400, detail="Give the price agreed a page.")
    if payload.platform_fee < 0:
        raise HTTPException(status_code=400, detail="The platform fee cannot be below zero.")
    if payload.plan and payload.plan not in PLAN_KEYS:
        raise HTTPException(status_code=400, detail="Pick the plan.")
    start = _date_or_none(payload.start_date, "Start date")
    if start is None:
        raise HTTPException(status_code=400, detail="Give the start date.")
    streams = _streams_in(payload.streams)
    if not streams:
        raise HTTPException(status_code=400, detail="Pick the shipment types they start with.")
    if not payload.setup_contact.strip():
        raise HTTPException(status_code=400, detail="Who at the client helps Support with the setup?")
    now = datetime.now(timezone.utc)
    if payload.erp.strip() and not (lead.erp or "").strip():
        lead.erp = payload.erp.strip()[:100]
    jobs = payload.jobs_month if payload.jobs_month and payload.jobs_month > 0 else (jobs_total(lead) or None)
    if jobs and not lead.jobs_month:
        lead.jobs_month = jobs
    rev = payload.platform_fee + (jobs or 0) * PAGES_PER_JOB * payload.price_page
    c = SalesCustomer(lead_id=lead.id, company=lead.company, contact_name=lead.contact_name, city=lead.city, streams=streams,
                      plan=payload.plan, platform_fee=payload.platform_fee, price_page=payload.price_page, est_revenue=round(rev, 2),
                      start_date=start, salesperson_id=lead.owner_id or ctx.user.id, salesperson_name=lead.owner_name or ctx.name,
                      won_at=now, handed_over_at=now, handover_notes=payload.notes.strip(), created_by_name=ctx.name,
                      erp=(payload.erp.strip() or lead.erp or "")[:100], jobs_month=jobs,
                      setup_contact=payload.setup_contact.strip()[:255], setup_phone=payload.setup_phone.strip()[:50])
    db.add(c)
    db.flush()
    c.support_item_id = _support_ticket(db, lead, c, ctx.user)
    for f in db.query(SalesFollowUp).filter(SalesFollowUp.lead_id == lead.id, SalesFollowUp.status == "open").all():
        f.status, f.outcome, f.done_at, f.done_by_name = "cancelled", "Handed over to Support", now, ctx.name
    _set_stage(db, lead, ctx.user, "implementation_pending",
               f"handed over to Support - Rs {payload.price_page:g}/page, starts {start.strftime('%d %b %Y')}")
    _sync_next(db, lead)
    lead.no_followup_reason = "Handed over to Support for the setup"
    lead.score = score(lead)
    db.commit()
    from app.core.support_app import push_to_users_later
    push_to_users_later(None, "New customer to set up", f"{lead.company} - starts {start.strftime('%d %b')}, from {ctx.name}",
                        {"ticket_id": c.support_item_id} if c.support_item_id else {})
    tell = [u.id for u in db.query(User).filter(User.role.in_((SALES, SUPER_ADMIN)), User.is_active.is_(True)).all() if u.id != ctx.user.id]
    _notify(background, db, tell, "Handed over to Support", f"{lead.company} - by {ctx.name}", f"/sales/lead/{lead.id}", f"handover-{lead.id}")
    return get_lead(lead.id, db, ctx)


class WonIn(BaseModel):
    plan: str = "annual"
    platform_fee: float = 0
    price_page: float = 0
    est_revenue: float = 0
    start_date: str
    streams: list[str] = []
    handover_notes: str = ""


@router.post("/leads/{lead_id}/won")
def mark_won(lead_id: str, payload: WonIn, background: BackgroundTasks, db: Session = Depends(get_db),
             ctx: Ctx = Depends(_ctx)) -> dict:
    """Close as Won with the agreed deal - it becomes a customer record for onboarding (never a second
    one for the same lead or company). Open follow-ups are closed; the history stays."""
    lead = _lead_for(db, lead_id, ctx, write=True)
    if lead.stage == "won":
        raise HTTPException(status_code=400, detail="Already won.")
    if payload.plan not in PLAN_KEYS:
        raise HTTPException(status_code=400, detail="Pick the plan.")
    if payload.platform_fee <= 0 or payload.price_page <= 0:
        raise HTTPException(status_code=400, detail="Give the agreed platform fee and price a page.")
    start = _date_or_none(payload.start_date, "Start date")
    if start is None:
        raise HTTPException(status_code=400, detail="Give the subscription start date.")
    streams = _streams_in(payload.streams)
    if not streams:
        raise HTTPException(status_code=400, detail="Pick the shipment types they are starting with.")
    c = db.query(SalesCustomer).filter(SalesCustomer.lead_id == lead.id).first()     # made at the hand-over
    same = _same_company_customer(db, lead) if c is None else None
    if same is not None:
        raise HTTPException(status_code=409, detail=f"{same.company} is already a customer (won by {same.salesperson_name or 'someone'}).")
    now = datetime.now(timezone.utc)
    rev = payload.est_revenue if payload.est_revenue > 0 else payload.platform_fee + jobs_total(lead) * PAGES_PER_JOB * payload.price_page
    if c is None:
        c = SalesCustomer(lead_id=lead.id, company=lead.company, contact_name=lead.contact_name, city=lead.city, won_at=now,
                          salesperson_id=lead.owner_id, salesperson_name=lead.owner_name, created_by_name=ctx.name)
        db.add(c)
    elif c.handed_over_at is None:
        c.won_at = now
    c.streams, c.plan, c.platform_fee, c.price_page, c.est_revenue = streams, payload.plan, payload.platform_fee, payload.price_page, round(rev, 2)
    c.start_date = start
    if payload.handover_notes.strip():
        c.handover_notes = "\n\n".join(x for x in (c.handover_notes, payload.handover_notes.strip()) if x)
    for f in db.query(SalesFollowUp).filter(SalesFollowUp.lead_id == lead.id, SalesFollowUp.status == "open").all():
        f.status, f.outcome, f.done_at, f.done_by_name = "cancelled", "Lead won", now, ctx.name
    _set_stage(db, lead, ctx.user, "won", f"{payload.plan}, Rs {payload.platform_fee:,.0f}/month + Rs {payload.price_page:g}/page, "
               f"starts {start.isoformat()}")
    lead.won_at, lead.lost_reason, lead.no_followup_reason = now, "", ""
    _sync_next(db, lead)
    db.commit()
    tell = [u.id for u in db.query(User).filter(User.role.in_((SALES, SUPER_ADMIN)), User.is_active.is_(True)).all() if u.id != ctx.user.id]
    _notify(background, db, tell, "New customer!", f"{lead.company} signed - won by {lead.owner_name or ctx.name}.",
            f"/sales/lead/{lead.id}", f"won-{lead.id}")
    return get_lead(lead.id, db, ctx)


class LostIn(BaseModel):
    reason: str
    competitor: str = ""
    remarks: str = ""


def _lose(db: Session, lead: SalesLead, ctx: Ctx, reason: str, competitor: str = "", remarks: str = "") -> None:
    """Close a lead as lost: its open follow-ups and planned demos are cancelled."""
    now = datetime.now(timezone.utc)
    for f in db.query(SalesFollowUp).filter(SalesFollowUp.lead_id == lead.id, SalesFollowUp.status == "open").all():
        f.status, f.outcome, f.done_at, f.done_by_name = "cancelled", "Lead lost", now, ctx.name
    for a in db.query(SalesAppointment).filter(SalesAppointment.lead_id == lead.id, SalesAppointment.status == "planned").all():
        a.status, a.outcome_note = "cancelled", "Lead lost"
    lead.lost_reason, lead.lost_competitor, lead.lost_remarks = reason, competitor.strip()[:255], remarks.strip()
    _set_stage(db, lead, ctx.user, "lost", reason.replace("_", " ") + (f" - {lead.lost_remarks}" if lead.lost_remarks else ""))
    lead.no_followup_reason = ""


@router.post("/leads/{lead_id}/lost")
def mark_lost(lead_id: str, payload: LostIn, db: Session = Depends(get_db), ctx: Ctx = Depends(_ctx)) -> dict:
    if payload.reason not in LOST_REASONS:
        raise HTTPException(status_code=400, detail="Pick why it was lost.")
    if payload.reason == "other" and not payload.remarks.strip():
        raise HTTPException(status_code=400, detail="Say why in the remarks.")
    lead = _lead_for(db, lead_id, ctx, write=True)
    if lead.stage == "won":
        raise HTTPException(status_code=400, detail="This lead is a customer - it cannot be marked lost here.")
    _lose(db, lead, ctx, payload.reason, payload.competitor, payload.remarks)
    _sync_next(db, lead)
    db.commit()
    return get_lead(lead.id, db, ctx)


@router.post("/leads/{lead_id}/reopen")
def reopen(lead_id: str, db: Session = Depends(get_db), ctx: Ctx = Depends(_ctx)) -> dict:
    """A lost lead back to Contacted, with a call today."""
    lead = _lead_for(db, lead_id, ctx, write=True)
    if lead.stage != "lost":
        raise HTTPException(status_code=400, detail="Only a lost lead can be reopened.")
    _set_stage(db, lead, ctx.user, "discussion", "reopened")
    lead.lost_reason = lead.lost_competitor = lead.lost_remarks = ""
    add_followup(db, lead, ctx.user, "call", datetime.now(timezone.utc), "Reopened - call again")
    db.commit()
    return get_lead(lead.id, db, ctx)


# ------------------------------------------------------------------ demos

def _demo_fields(a: SalesAppointment, p: DemoIn) -> None:
    if p.demo_type not in ("online", "in_person"):
        raise HTTPException(status_code=400, detail="A demo is online or in person.")
    a.demo_type, a.attendees = p.demo_type, p.attendees.strip()[:500]
    a.streams, a.erp = _streams_in(p.streams), p.erp.strip()[:100]
    a.manual_process, a.pain_points, a.note = p.manual_process.strip(), p.pain_points.strip(), p.note.strip()
    a.jobs_month = p.jobs_month if p.jobs_month and p.jobs_month > 0 else None


def _set_remind(db: Session, lead: SalesLead, a: SalesAppointment, p: DemoIn, ctx: Ctx) -> None:
    """Who at the customer gets the WhatsApp an hour before."""
    if p.remind is None:
        return
    if not p.remind:
        a.remind = None
        return
    to: dict[str, dict] = {}
    for x in p.remind_to[:10]:
        if not 10 <= len(re.sub(r"\D", "", x.phone)) <= 13:
            raise HTTPException(status_code=400, detail=f"Enter one WhatsApp number with 10 digits{f' for {x.name.strip()}' if x.name.strip() else ''}.")
        to.setdefault(sales_customer_remind.wa_number(x.phone)[-10:], {"name": x.name.strip()[:60], "phone": x.phone.strip()[:40]})
    if not to:
        raise HTTPException(status_code=400, detail="Choose who gets the WhatsApp reminder, or switch the reminder off.")
    known = {sales_customer_remind.wa_number(k["phone"])[-10:] for k in sales_customer_remind.people(db, lead)}
    for key, x in to.items():
        if key not in known and x["name"]:
            db.add(SalesContact(lead_id=lead.id, name=x["name"], phone=x["phone"], added_by_name=ctx.name))
            _log(db, lead, ctx.user, "note", f"Person added: {x['name']}")
    a.remind = list(to.values())


def _book_demo(db: Session, lead: SalesLead, payload: DemoIn, ctx: Ctx, background: BackgroundTasks) -> SalesAppointment:
    """Book a demo (the website, the phone's lead screen and its after-call sheet): an appointment, the lead to
    Demo Scheduled, and the demo becomes the lead's next step. For an online demo `place` is the meeting link."""
    if lead.stage not in OPEN_STAGES:
        raise HTTPException(status_code=400, detail="This lead is closed.")
    who = _member(db, payload.with_id) if payload.with_id else ctx.user
    if who is None:
        raise HTTPException(status_code=400, detail="Pick who conducts the demo.")
    place = payload.place.strip() or (lead.address or "" if payload.demo_type == "in_person" else meet_link(db))
    a = SalesAppointment(lead_id=lead.id, at=payload.at, place=place.strip()[:500],
                         with_id=who.id, with_name=_name(who), booked_by_name=ctx.name, booked_by_id=ctx.user.id)
    _demo_fields(a, payload)
    _set_remind(db, lead, a, payload, ctx)
    db.add(a)
    for k in ("erp", "pain_points"):
        if getattr(a, k) and not getattr(lead, k):
            setattr(lead, k, getattr(a, k))
    if a.jobs_month and not jobs_total(lead):
        lead.jobs_month = a.jobs_month
    _log(db, lead, ctx.user, "demo", f"Demo scheduled ({a.demo_type.replace('_', ' ')}) for {_when(payload.at)} with {_name(who)}"
         + (f" - {a.note}" if a.note else ""))
    _advance(db, lead, ctx.user, "demo_scheduled")
    lead.no_followup_reason = ""
    _sync_next(db, lead)
    if a.remind:
        db.flush()           # its id, for the WhatsApp that goes once this is saved
        background.add_task(sales_customer_remind.booked_later, _sessions(db), a.id)
    if who.id != ctx.user.id:
        _notify(background, db, [who.id], "Demo booked for you", f"{lead.company}, {_when(payload.at)}", f"/sales/lead/{lead.id}", f"demo-{a.id}")
    return a


@router.post("/leads/{lead_id}/demos")
def schedule_demo(lead_id: str, payload: DemoIn, background: BackgroundTasks, db: Session = Depends(get_db),
                  ctx: Ctx = Depends(_ctx)) -> dict:
    lead = _lead_for(db, lead_id, ctx, write=True)
    a = _book_demo(db, lead, payload, ctx, background)
    db.commit()
    return demo_out(a, lead)


@router.get("/leads/{lead_id}/reminder-people")
def reminder_people(lead_id: str, db: Session = Depends(get_db), ctx: Ctx = Depends(_ctx)) -> list[dict]:
    """Everyone at the lead with a number, to choose who gets the demo's reminder or invite."""
    return sales_customer_remind.people(db, _lead_for(db, lead_id, ctx))


class InviteIn(BaseModel):
    via: str                             # whatsapp | email
    to: str


@router.post("/demos/{demo_id}/invite")
def demo_invite(demo_id: str, payload: InviteIn, db: Session = Depends(get_db), ctx: Ctx = Depends(_ctx)) -> dict:
    """The person opened the demo's invite in their own WhatsApp / mail app (Cargora sends nothing itself): keep the
    number / email on the lead when it has none, and note it in the lead's history."""
    a = db.get(SalesAppointment, demo_id)
    lead = db.get(SalesLead, a.lead_id) if a is not None else None
    if lead is None:
        raise HTTPException(status_code=404, detail="No such demo")
    to = payload.to.strip()
    if payload.via == "whatsapp":
        if len(re.sub(r"\D", "", to)) < 10:
            raise HTTPException(status_code=400, detail="Enter a mobile number with 10 digits.")
        lead.phone = lead.phone or to[:40]
    elif payload.via == "email":
        if not re.fullmatch(r"[^@\s,;?&]+@[^@\s,;?&]+\.[^@\s,;?&]+", to):
            raise HTTPException(status_code=400, detail="Enter an email address.")
        lead.email = lead.email or to[:255]
    else:
        raise HTTPException(status_code=400, detail="WhatsApp or email.")
    _log(db, lead, ctx.user, "note", f"Demo invite for {_when(a.at)} opened in {'WhatsApp' if payload.via == 'whatsapp' else 'email'} for {to}")
    db.commit()
    return demo_out(a, lead)


@router.get("/demos")
def list_demos(view: str = "upcoming", db: Session = Depends(get_db), ctx: Ctx = Depends(_ctx)) -> dict:
    """upcoming (planned, soonest first), completed (done / no show, latest first), cancelled, all."""
    leads = {r.id: r for r in db.query(SalesLead).all()}
    q = db.query(SalesAppointment)
    if view == "upcoming":
        rows = _live_demos(q.all(), {k: r.stage for k, r in leads.items()}, datetime.now(timezone.utc))
    elif view == "completed":
        rows = q.filter(SalesAppointment.status.in_(("done", "no_show"))).order_by(SalesAppointment.at.desc()).limit(300).all()
    elif view == "cancelled":
        rows = q.filter(SalesAppointment.status == "cancelled").order_by(SalesAppointment.at.desc()).limit(300).all()
    else:
        rows = q.order_by(SalesAppointment.at.desc()).limit(500).all()
    missing = {a.lead_id for a in rows} - set(leads)
    if missing:
        leads.update({r.id: r for r in db.query(SalesLead).filter(SalesLead.id.in_(missing)).all()})
    counts = Counter(a.status for a in q.with_entities(SalesAppointment.status).all())
    return {"demos": [demo_out(a, leads.get(a.lead_id)) for a in rows],
            "counts": {"upcoming": len(rows) if view == "upcoming" else counts.get("planned", 0), "completed": counts.get("done", 0) + counts.get("no_show", 0),
                       "cancelled": counts.get("cancelled", 0)}}


class NextFollowUp(BaseModel):
    kind: str = "call"
    due_at: datetime
    note: str = ""
    owner_id: str | None = None
    step: str = ""                       # NEXT_STEPS (the phone app); sets kind


class DemoPatch(BaseModel):
    action: str                          # reschedule | cancel | feedback | edit
    at: datetime | None = None
    reason: str = ""
    outcome: str = ""
    feedback: str = ""
    details: DemoIn | None = None        # edit / feedback: the demo's fields as filled in afterwards
    next: NextFollowUp | None = None     # feedback: the follow-up to plan
    needs: list[str] = []                # feedback: what they need to decide (DEMO_NEEDS)
    decider: str = ""                    # feedback: who decides (copied to the lead's decision maker)


@router.patch("/demos/{demo_id}")
def update_demo(demo_id: str, payload: DemoPatch, background: BackgroundTasks, db: Session = Depends(get_db),
                ctx: Ctx = Depends(_ctx)) -> dict:
    a = db.get(SalesAppointment, demo_id)
    if a is None:
        raise HTTPException(status_code=404, detail="No such demo")
    lead = db.get(SalesLead, a.lead_id)
    if lead is None:
        raise HTTPException(status_code=404, detail="No such demo")
    lead.updated_by_name = ctx.name
    if payload.action == "reschedule":
        if payload.at is None:
            raise HTTPException(status_code=400, detail="When is the demo now?")
        if a.status != "planned":
            raise HTTPException(status_code=400, detail="Only a planned demo can be moved.")
        a.at = payload.at
        _log(db, lead, ctx.user, "demo", f"Demo moved to {_when(payload.at)}" + (f" - {payload.reason.strip()}" if payload.reason.strip() else ""))
    elif payload.action == "cancel":
        if a.status != "planned":
            raise HTTPException(status_code=400, detail="Only a planned demo can be cancelled.")
        if not payload.reason.strip():
            raise HTTPException(status_code=400, detail="Why is it cancelled?")
        a.status, a.outcome_note = "cancelled", payload.reason.strip()
        _log(db, lead, ctx.user, "demo", f"Demo cancelled: {a.outcome_note}")
    elif payload.action in ("feedback", "edit"):
        if payload.details is not None:
            _demo_fields(a, payload.details)
            _set_remind(db, lead, a, payload.details, ctx)
            if "place" in payload.details.model_fields_set:
                a.place = payload.details.place.strip()[:500]
            # the form edits a planned demo's time too; it works in whole minutes
            if payload.action == "edit" and a.status == "planned" and \
                    _aware(payload.details.at).replace(second=0, microsecond=0) != _aware(a.at).replace(second=0, microsecond=0):
                a.at = payload.details.at
                _log(db, lead, ctx.user, "demo", f"Demo moved to {_when(a.at)}")
            if payload.details.with_id and payload.details.with_id != a.with_id:
                who = _member(db, payload.details.with_id)
                if who is None:
                    raise HTTPException(status_code=400, detail="Pick who conducted the demo.")
                a.with_id, a.with_name = who.id, _name(who)
        if payload.action == "feedback":
            if payload.outcome not in DEMO_OUTCOMES:
                raise HTTPException(status_code=400, detail="Pick the demo outcome.")
            bad = [n for n in payload.needs if n not in DEMO_NEEDS]
            if bad:
                raise HTTPException(status_code=400, detail="Pick what they need from the list.")
            extra = []
            if payload.needs:
                extra.append("Needs: " + ", ".join(DEMO_NEEDS[n] for n in payload.needs))
            if payload.decider.strip():
                extra.append(f"Decides: {payload.decider.strip()}")
                lead.decision_maker = payload.decider.strip()[:255]
            a.outcome = payload.outcome
            a.outcome_note = "\n".join(x for x in (payload.feedback.strip(), ". ".join(extra)) if x)
            a.status = "no_show" if payload.outcome == "no_show" else "done"
            now = datetime.now(timezone.utc)
            for f in db.query(SalesFollowUp).filter(SalesFollowUp.lead_id == lead.id, SalesFollowUp.status == "open",
                                                    SalesFollowUp.step == "demo").all():
                f.status, f.outcome, f.done_at, f.done_by_name = "done", f"Demo {payload.outcome.replace('_', ' ')}", now, ctx.name
            label = payload.outcome.replace("_", " ")
            _log(db, lead, ctx.user, "demo", f"Demo {('no show' if a.status == 'no_show' else 'done')} - {label}"
                 + (f": {a.outcome_note}" if a.outcome_note else ""), payload.outcome)
            if a.status == "done":
                _advance(db, lead, ctx.user, "decision_pending")
            for k in ("erp", "pain_points"):
                if getattr(a, k) and not getattr(lead, k):
                    setattr(lead, k, getattr(a, k))
            if payload.next is not None and lead.stage in OPEN_STAGES:
                owner = _member(db, payload.next.owner_id) if payload.next.owner_id else None
                step = payload.next.step if payload.next.step in NEXT_STEPS else ""
                kind = STEP_KIND[step] if step else payload.next.kind
                add_followup(db, lead, ctx.user, kind, payload.next.due_at, payload.next.note or STEP_LABEL.get(step, ""), owner, step=step)
    else:
        raise HTTPException(status_code=400, detail="Action is reschedule, cancel, feedback or edit.")
    _sync_next(db, lead)
    db.commit()
    return demo_out(a, lead)


# ------------------------------------------------------------------ follow-ups

class FollowUpIn(BaseModel):
    kind: str = "call"
    due_at: datetime
    note: str = ""
    owner_id: str | None = None
    step: str = ""                      # NEXT_STEPS (the phone app); sets kind


@router.post("/leads/{lead_id}/followups")
def plan_followup(lead_id: str, payload: FollowUpIn, background: BackgroundTasks, db: Session = Depends(get_db),
                  ctx: Ctx = Depends(_ctx)) -> dict:
    lead = _lead_for(db, lead_id, ctx, write=True)
    if lead.stage not in OPEN_STAGES:
        raise HTTPException(status_code=400, detail="This lead is closed.")
    owner = None
    if payload.owner_id and payload.owner_id != ctx.user.id:
        owner = _member(db, payload.owner_id)
        if owner is None:
            raise HTTPException(status_code=400, detail="Pick someone from the team.")
    owner = owner or (ctx.user if lead.owner_id is None else _member(db, lead.owner_id) or ctx.user)
    if payload.step:
        if payload.step not in NEXT_STEPS:
            raise HTTPException(status_code=400, detail="Pick the next step.")
        payload.kind = STEP_KIND[payload.step]
    f = add_followup(db, lead, ctx.user, payload.kind, payload.due_at, payload.note, owner, step=payload.step)
    _log(db, lead, ctx.user, "followup", f"{payload.kind.title()} planned for {_when(payload.due_at)} ({_name(owner)})"
         + (f" - {f.note}" if f.note else ""))
    db.commit()
    if owner.id != ctx.user.id:
        _notify(background, db, [owner.id], "Follow-up for you", f"{lead.company}, {_when(payload.due_at)}", f"/sales/lead/{lead.id}", f"fu-{f.id}")
    return followup_out(f, lead)


@router.get("/followups")
def list_followups(view: str = "today", owner: str = "", db: Session = Depends(get_db), ctx: Ctx = Depends(_ctx)) -> dict:
    """today (due today), overdue (before today, still open), upcoming (after today), completed (done /
    cancelled, latest first). Everyone's, or one person's (owner=me / an id)."""
    start, end = _day_bounds(datetime.now(timezone.utc))
    q = db.query(SalesFollowUp)
    if owner == "me":
        q = q.filter(or_(SalesFollowUp.owner_id == ctx.user.id, SalesFollowUp.owner_id.is_(None)))
    elif owner:
        q = q.filter(SalesFollowUp.owner_id == owner)
    open_q = q.filter(SalesFollowUp.status == "open")
    views = {"today": open_q.filter(SalesFollowUp.due_at >= start, SalesFollowUp.due_at < end).order_by(SalesFollowUp.due_at),
             "overdue": open_q.filter(SalesFollowUp.due_at < start).order_by(SalesFollowUp.due_at),
             "upcoming": open_q.filter(SalesFollowUp.due_at >= end).order_by(SalesFollowUp.due_at),
             "completed": q.filter(SalesFollowUp.status != "open").order_by(SalesFollowUp.done_at.desc())}
    if view not in views:
        raise HTTPException(status_code=400, detail="View is today, overdue, upcoming or completed.")
    rows = views[view].limit(500).all()
    leads = {r.id: r for r in db.query(SalesLead).filter(SalesLead.id.in_({f.lead_id for f in rows})).all()} if rows else {}
    rows = [f for f in rows if f.lead_id in leads]
    return {"followups": [followup_out(f, leads[f.lead_id]) for f in rows],
            "counts": {k: (v.count() if k != "completed" else None) for k, v in views.items()}}


PIPE_STAGES = ("new", "trying", "discussion", "demo_scheduled", "decision_pending", "implementation_pending", "on_hold", "won")
SLOW_STAGES = ("decision_pending", "implementation_pending")     # days in stage shown; over 14 = red in the app
SLOW_DAYS = 14
DISCUSSION_DAYS = 7                      # 2026-12-22: in Discussion longer than this with no demo booked = stuck


def _stuck(lead: SalesLead, days: int, demo: SalesAppointment | None, now: datetime) -> dict | None:
    """Why a lead is stuck in its stage (2026-12-22), and what moves it: Discussion 7+ days with no demo booked
    (Book demo); Demo Scheduled with the demo's time passed and no result (How did it go?); Decision /
    Implementation 14+ days. None = moving fine."""
    if lead.stage == "discussion" and days > DISCUSSION_DAYS and demo is None:
        return {"text": f"{days} days, no demo booked", "action": "book_demo"}
    if lead.stage == "demo_scheduled" and demo is not None and _aware(demo.at) <= now - DEMO_RESULT_AFTER:
        return {"text": f"Demo was {_aware(demo.at).astimezone(IST).strftime('%d %b')} - no result", "action": "demo_result",
                "demo": {"id": demo.id, "at": _iso(demo.at), "demo_type": demo.demo_type}}
    if lead.stage in SLOW_STAGES and days > SLOW_DAYS:
        return {"text": f"{days} days in this stage", "action": ""}
    return None


PAST_DEMO = ("decision_pending", "implementation_pending", "won", "lost")


def _live_demos(appts: list[SalesAppointment], stage_of: dict[str, str], now: datetime) -> list[SalesAppointment]:
    """The planned demos that still matter, soonest first (30 Dec 2026, Senthil). One whose time passed is left out - nobody
    is asked how it went - when a later demo is booked for the lead (it was rescheduled) or the lead has moved on
    past Demo. `appts` holds every demo of those leads."""
    last: dict[str, datetime] = {}
    for a in appts:
        if a.status != "cancelled":
            last[a.lead_id] = max(last.get(a.lead_id, _aware(a.at)), _aware(a.at))
    return sorted((a for a in appts if a.status == "planned" and (
        _aware(a.at) > now - DEMO_RESULT_AFTER
        or (last[a.lead_id] <= _aware(a.at) and stage_of.get(a.lead_id) not in PAST_DEMO))), key=lambda a: _aware(a.at))


def _planned_demos(db: Session, lead_ids: list[str]) -> dict[str, SalesAppointment]:
    if not lead_ids:
        return {}
    out: dict[str, SalesAppointment] = {}
    stage_of = dict(db.query(SalesLead.id, SalesLead.stage).filter(SalesLead.id.in_(lead_ids)).all())
    appts = db.query(SalesAppointment).filter(SalesAppointment.lead_id.in_(lead_ids)).all()
    for a in _live_demos(appts, stage_of, datetime.now(timezone.utc)):
        out.setdefault(a.lead_id, a)
    return out


def _stage_days(lead: SalesLead, now: datetime) -> int:
    since = lead.stage_at or lead.created_at
    return max(0, (now - _aware(since)).days) if since else 0


@router.get("/pipeline")
def pipeline(fit: str = "", db: Session = Depends(get_db), ctx: Ctx = Depends(_ctx)) -> dict:
    """The phone app's Pipeline (2026-12-22): each stage with its count, jobs a month and leads (best to call
    first, 100 a stage), days in stage, the ERP fit counts and filter, and Customers = Won + Implementation
    Pending (customers being set up are customers)."""
    now = datetime.now(timezone.utc)
    rows = db.query(SalesLead).filter(SalesLead.stage.in_(PIPE_STAGES)).all()
    fits = Counter(r.erp_fit or "unknown" for r in rows)
    custs = {r[0] for r in db.query(SalesCustomer.lead_id).all()}
    demos = _planned_demos(db, [r.id for r in rows if r.stage in ("discussion", "demo_scheduled")])
    if fit in (*ERP_FITS, "unknown"):
        rows = [r for r in rows if (r.erp_fit or "unknown") == fit]
    stages = []
    for st in PIPE_STAGES:
        here = [r for r in rows if r.stage == st]
        out = []
        for r in here:
            sc, why = call_score(r, now)
            days = _stage_days(r, now)
            out.append({"id": r.id, "company": r.company, "erp": r.erp, "erp_fit": r.erp_fit or "unknown", "interest": r.interest,
                        "owner_name": r.owner_name, "jobs_month": jobs_total(r) or None, "score": sc, "why": why,
                        "days_in_stage": days, "next_step_type": r.next_step_type or "",
                        "next_step_at": _iso(r.next_action_at), "phone": r.phone, "customer": r.id in custs,
                        "stuck": _stuck(r, days, demos.get(r.id), now)})
        out.sort(key=lambda x: (x["stuck"] is None, -x["score"], x["company"].lower()))     # stuck ones first
        stages.append({"stage": st, "count": len(here), "jobs_month": sum(jobs_total(r) for r in here),
                       "slow": st in SLOW_STAGES, "stuck": sum(1 for x in out if x["stuck"]), "leads": out[:100]})
    return {"stages": stages, "customers": sum(1 for r in rows if r.stage in ("won", "implementation_pending")),
            "fits": {f: fits.get(f, 0) for f in (*ERP_FITS, "unknown")}}


def _week_start(now: datetime) -> datetime:
    today0, _ = _day_bounds(now)
    return today0 - timedelta(days=today0.weekday())


def _moved_to(acts: list[SalesActivity], label: str) -> int:
    """Leads this person moved INTO this stage in the week (stage activities "Old -> New[: why]"), one per lead."""
    leads = set()
    for a in acts:
        if a.kind == "stage" and " -> " in a.note and a.note.split(" -> ", 1)[1].split(":")[0].strip() == label:
            leads.add(a.lead_id)
    return len(leads)


def week_progress(db: Session, ctx: Ctx, now: datetime) -> dict:
    """This week's targets (Monday, India time): {key: {"done", "target"}} - counted from what happened in the
    week (calls made, leads moved to Discussion / Decision Pending / handed over, demos booked)."""
    start = _week_start(now)
    acts = db.query(SalesActivity).filter(SalesActivity.by_id == ctx.user.id, SalesActivity.created_at >= start).all()
    demos = db.query(SalesAppointment).filter(SalesAppointment.created_at >= start,
                                              SalesAppointment.booked_by_name == ctx.name).count()
    done = {"calls": sum(1 for a in acts if a.kind == "call"), "discussions": _moved_to(acts, "Discussion"), "demos": demos,
            "decisions": _moved_to(acts, "Decision Pending"), "handovers": _moved_to(acts, "Implementation Pending")}
    want = _targets(db, ctx.user.id)
    return {k: {"done": done[k], "target": want[k]} for k in WEEKLY_TARGETS}


def _week_hint(db: Session, ctx: Ctx, prog: dict, now: datetime) -> dict | None:
    """What to do to catch up on the first target that is behind (by how far through the week we are):
    demos -> my Discussion leads with no demo booked; decisions -> my demos with no result yet; discussions ->
    today's New leads. Returns {text, action, leads: [{id, company}]} or None."""
    day = (now.astimezone(IST).weekday() + 1) / 7
    behind = [k for k in ("demos", "decisions", "discussions")
              if prog[k]["target"] and prog[k]["done"] < prog[k]["target"] * day]
    for k in behind:
        if k == "demos":
            planned = {r[0] for r in db.query(SalesAppointment.lead_id).filter(SalesAppointment.status == "planned").all()}
            rows = [l for l in db.query(SalesLead).filter(SalesLead.stage == "discussion").all() if l.id not in planned]
            if rows:
                rows.sort(key=lambda l: (l.next_step_type != "send_details", -call_score(l, now)[0]))
                asked = sum(1 for l in rows if l.next_step_type == "send_details")
                text = (f"{asked} lead{'s' if asked != 1 else ''} in Discussion said \"send details\" - book a demo with them."
                        if asked else f"{len(rows)} lead{'s' if len(rows) != 1 else ''} in Discussion with no demo booked - book one.")
                return {"text": text, "action": "book_demo", "target": "demos",
                        "leads": [{"id": l.id, "company": l.company, "phone": l.phone} for l in rows[:10]]}
        if k == "decisions":
            res = _demos_no_result(db, ctx, now)
            if res:
                return {"text": f"{len(res)} demo{'s' if len(res) != 1 else ''} with no result yet - say how {'they' if len(res) != 1 else 'it'} went.",
                        "action": "demo_result", "target": "decisions",
                        "leads": [{"id": d["lead_id"], "company": d["company"], "phone": d["phone"]} for d in res[:10]]}
        if k == "discussions":
            return {"text": "Call today's New leads - a call that connects moves the lead to Discussion.", "action": "call_new",
                    "target": "discussions", "leads": []}
    return None


@router.get("/me/week")
def my_week(db: Session = Depends(get_db), ctx: Ctx = Depends(_ctx)) -> dict:
    """The phone app's Me (2026-12-22): this week (from Monday, India time) - calls made, connected (spoke),
    demos booked, leads moved forward, won. My own work only."""
    now = datetime.now(timezone.utc)
    today0, _ = _day_bounds(now)
    start = today0 - timedelta(days=today0.weekday())
    acts = db.query(SalesActivity).filter(SalesActivity.by_id == ctx.user.id, SalesActivity.created_at >= start).all()
    calls = [a for a in acts if a.kind == "call"]
    connected = [a for a in calls if not a.outcome.lower().startswith(MISSED_CALL)]
    order = {STAGE_LABEL[st]: i for i, st in enumerate(STAGES)}
    forward = 0
    for a in acts:
        if a.kind == "stage" and " -> " in a.note:
            old, new = a.note.split(":")[0].split(" -> ", 1)
            if new.strip() not in ("Lost", "Trying") and order.get(new.strip(), -1) > order.get(old.strip(), 99):
                forward += 1
    demos = (db.query(SalesFollowUp).filter(SalesFollowUp.step == "demo", SalesFollowUp.created_at >= start,
                                            SalesFollowUp.created_by_name == ctx.name).count()
             + db.query(SalesAppointment).filter(SalesAppointment.created_at >= start,
                                                 SalesAppointment.booked_by_name == ctx.name).count())
    won = db.query(SalesLead).filter(SalesLead.won_at >= start, SalesLead.owner_id == ctx.user.id).count()
    prog = week_progress(db, ctx, now)
    return {"from": _iso(start), "calls": len(calls), "connected": len(connected), "demos": demos,
            "moved_forward": forward, "won": won, "targets": prog, "hint": _week_hint(db, ctx, prog, now)}


def _ceo_view(db: Session, now: datetime, leads: list[SalesLead], appts: list[SalesAppointment], week0: datetime) -> dict:
    """The CEO view of the Dashboard (30 Dec 2026): where the business stands and which leads need a push - the ones
    past New / Trying whose next step is late or missing, whose demo has no result, or that sit too long in a stage -
    what each person did this week, and the demos to come. Leads that are deciding or being set up have a list of
    their own."""
    today = now.astimezone(IST).date()
    live = [r for r in leads if r.stage in OPEN_STAGES]
    planned: dict[str, list[SalesAppointment]] = {}
    for a in _live_demos(appts, {r.id: r.stage for r in leads}, now):
        planned.setdefault(a.lead_id, []).append(a)

    def late_days(r: SalesLead) -> int:
        if any(_aware(a.at) > now for a in planned.get(r.id, [])):
            return 0                                 # a demo to come is the next step
        return max(0, (today - _aware(r.next_action_at).astimezone(IST).date()).days) if r.next_action_at else 0

    attention, deciding = [], []
    for r in live:
        if r.stage in ("new", "trying", "on_hold", "implementation_pending"):
            continue
        late, demos = late_days(r), planned.get(r.id, [])
        over = [a for a in demos if _aware(a.at) <= now - DEMO_RESULT_AFTER]
        stuck = _stuck(r, _stage_days(r, now), demos[0] if demos else None, now)
        why = f"{late} day{'' if late == 1 else 's'} late" if late else "No demo result" if over \
            else "No next step" if r.next_action_at is None and not demos else stuck["text"] if stuck else ""
        if why or r.stage == "decision_pending":
            notes = [f"{r.jobs_month} jobs a month"] if r.jobs_month else []
            if over:
                notes.append(f"{len(over)} demo{'' if len(over) == 1 else 's'} with no result")
            (deciding if r.stage == "decision_pending" else attention).append({"lead_id": r.id, "company": r.company, "stage": r.stage, "owner_name": r.owner_name,
                              "note": " · ".join(notes), "why": why, "late": late})
    for rows in (attention, deciding):
        rows.sort(key=lambda x: (-x["late"], x["company"].lower()))

    people: dict[str, dict] = {}

    def row(name: str) -> dict:
        return people.setdefault(name, {"name": name, "calls": 0, "connected": 0, "demos": 0, "won": 0, "lost": 0, "late": 0})

    for u in db.query(User).filter(User.role == SALES, User.is_active.is_(True)).all():
        row(_name(u))
    for a in db.query(SalesActivity).filter(SalesActivity.created_at >= week0, SalesActivity.by_id.isnot(None),
                                            SalesActivity.kind.in_(("call", "stage"))).all():
        if a.kind == "call":
            row(a.by_name)["calls"] += 1
            row(a.by_name)["connected"] += not _is_missed(a.outcome or "")
        else:
            to = a.note.split(" -> ", 1)[-1].split(":")[0].strip()
            if to in ("Won", "Lost"):
                row(a.by_name)[to.lower()] += 1
    for a in appts:
        if a.booked_by_name and a.status != "cancelled" and a.created_at is not None and _aware(a.created_at) >= week0:
            row(a.booked_by_name)["demos"] += 1
    for r in live:
        if late_days(r):
            row(r.owner_name or "Nobody")["late"] += 1

    names = {r.id: r for r in live}
    coming = [demo_out(a, names[a.lead_id])
              for a in sorted((a for a in appts if a.status == "planned" and a.lead_id in names
                               and _aware(a.at) > now - DEMO_RESULT_AFTER), key=lambda a: _aware(a.at))]
    setting = {r.id: r for r in live if r.stage == "implementation_pending"}
    setups = db.query(SalesCustomer).filter(SalesCustomer.lead_id.in_(setting)).order_by(SalesCustomer.won_at).all() if setting else []
    return {"implementation": [customer_out(c, setting[c.lead_id]) for c in setups], "deciding": deciding[:8],
            "decision_late": sum(1 for x in deciding if x["late"]), "attention": attention[:8], "attention_count": len(attention),
            "people": sorted(people.values(), key=lambda p: (-p["calls"], p["name"].lower())),
            "week_from": _iso(week0), "coming": coming[:5], "coming_count": len(coming)}


@router.get("/home")
def home(db: Session = Depends(get_db), ctx: Ctx = Depends(_ctx)) -> dict:
    """The website's Home (2026-12-22, replaces the dashboard): five numbers, leads with no next step (and how
    many of those are Ready-ERP leads never called - "Plan first calls"), the best leads to work first
    (call_score), the pipeline and ERP fit of the open leads, meetings today and this week, past demos still
    marked Scheduled (ask how they went), and one line for this month. The whole
    team's numbers, for everyone."""
    now = datetime.now(timezone.utc)
    today0, today1 = _day_bounds(now)
    week0 = today0 - timedelta(days=today0.weekday())
    ist = now.astimezone(IST)
    month0 = datetime(ist.year, ist.month, 1, tzinfo=IST)
    leads = db.query(SalesLead).all()
    open_ = [r for r in leads if r.stage in OPEN_STAGES]
    customers = [r for r in leads if r.stage in ("won", "implementation_pending")]
    acts = db.query(SalesActivity).filter(SalesActivity.created_at >= week0, SalesActivity.kind == "call")
    calls = acts.all()
    ids = {r.id for r in leads}
    appts = [a for a in db.query(SalesAppointment).filter(SalesAppointment.lead_id.in_(ids)).all()] if ids else []
    by_id = {r.id: r for r in leads}
    no_next = [r for r in open_ if r.next_action_at is None]
    first_calls = [r for r in no_next if r.erp_fit == "ready" and r.last_contact_at is None]
    best = sorted((r for r in open_ if not r.do_not_call), key=lambda r: (-call_score(r, now)[0], r.company.lower()))[:8]
    nxt = _next_open(db, [r.id for r in best])
    week_end = today0 + timedelta(days=7)
    meetings = [{**demo_out(a, by_id.get(a.lead_id)), "area": by_id[a.lead_id].area if a.lead_id in by_id else ""}
                for a in sorted(appts, key=lambda a: _aware(a.at))
                if a.status == "planned" and today0 <= _aware(a.at) < week_end]
    fu_meet = (db.query(SalesFollowUp).filter(SalesFollowUp.lead_id.in_(ids), SalesFollowUp.status == "open",
                                              SalesFollowUp.step.in_(MEETING_STEPS), SalesFollowUp.due_at >= today0,
                                              SalesFollowUp.due_at < week_end).order_by(SalesFollowUp.due_at).all()) if ids else []
    for f in fu_meet:
        lead = by_id.get(f.lead_id)
        if lead is not None:
            meetings.append({"id": f"fu-{f.id}", "lead_id": f.lead_id, "at": _iso(f.due_at), "company": lead.company,
                             "status": "planned", "demo_type": "", "place": "", "note": f.note, "area": lead.area,
                             "step": f.step, "followup": True})
    meetings.sort(key=lambda m: m["at"] or "")
    live_demos = _live_demos(appts, {r.id: r.stage for r in leads}, now)
    demos = [a for a in live_demos if by_id[a.lead_id].stage in OPEN_STAGES]
    with_demo = {a.lead_id for a in demos}
    # what each morning starts with (30 Dec 2026): leads in Discussion, late first; then demos to get a result from,
    # demos to come, and leads in Demo Scheduled with no demo booked
    talking = sorted((r for r in open_ if r.stage == "discussion"),
                     key=lambda r: (r.next_action_at is None, _aware(r.next_action_at) if r.next_action_at else now, r.company.lower()))
    demo_pending = [{**demo_out(a, by_id[a.lead_id]), "over": _aware(a.at) <= now - DEMO_RESULT_AFTER} for a in demos]
    demo_pending += [{"id": "", "lead_id": r.id, "company": r.company, "at": None, "over": False}
                     for r in open_ if r.stage == "demo_scheduled" and r.id not in with_demo]
    talk_next = _next_open(db, [r.id for r in talking[:6]])
    past = [demo_out(a, by_id.get(a.lead_id)) for a in live_demos if _aware(a.at) < today0]
    fits = Counter((r.erp_fit or "unknown") for r in open_)
    won_month = [r for r in leads if r.won_at is not None and _aware(r.won_at) >= month0]
    return {
        "name": ctx.name, "team": True,
        "tiles": {
            "customers": len(customers),
            "customers_month": sum(1 for r in customers if (r.won_at is not None and _aware(r.won_at) >= month0)
                                   or (r.stage == "implementation_pending" and r.stage_at is not None and _aware(r.stage_at) >= month0)),
            "ready": sum(1 for r in open_ if r.erp_fit == "ready"), "open": len(open_), "total": len(leads),
            "calls": len(calls), "connected": sum(1 for a in calls if not (a.outcome or "").lower().startswith(MISSED_CALL)),
            "demos": sum(1 for a in appts if a.status != "cancelled" and week0 <= _aware(a.at) < week0 + timedelta(days=7)),
            "demos_booked_today": sum(1 for a in appts if a.created_at is not None and _aware(a.created_at) >= today0),
            "no_next": len(no_next),
        },
        "first_calls": len(first_calls),
        "discussion_pending": {"count": len(talking), "leads": [lead_out(r, talk_next.get(r.id)) for r in talking[:6]]},
        "demo_pending": {"count": len(demo_pending), "demos": demo_pending[:6]},
        "ceo": _ceo_view(db, now, leads, appts, week0),
        "work_first": [lead_out(r, nxt.get(r.id)) for r in best],
        "pipeline": {st: sum(1 for r in leads if r.stage == st) for st in STAGES},
        "fits": {"ready": fits.get("ready", 0), "coming": fits.get("coming", 0),
                 "other": fits.get("other", 0) + fits.get("unknown", 0)},
        "meetings": meetings[:12],
        "past_demos": past[:10],
        "month": {"leads": sum(1 for r in leads if r.created_at is not None and _aware(r.created_at) >= month0),
                  "demos": sum(1 for a in appts if a.status == "done" and _aware(a.at) >= month0),
                  "won": len(won_month),
                  "value": round(sum(float(c.est_revenue or 0) for c in db.query(SalesCustomer).filter(
                      SalesCustomer.lead_id.in_([r.id for r in won_month])).all())) if won_month else 0},
        "meetings_today": sum(1 for m in meetings if m["at"] and _aware(datetime.fromisoformat(m["at"])) < today1),
        "due_today": sum(1 for r in open_ if r.next_action_at is not None and _aware(r.next_action_at) < today1),
    }


COLD_DAYS = 14                           # a hot / warm lead with no contact this long is "going cold"
MEETING_STEPS = ("meeting", "demo")
TALK_KINDS = ("call", "meeting", "whatsapp", "email", "note")


def _mine(q, ctx: Ctx):
    """For my batch of New leads to call: my own and unassigned ones, so two people never call the same new lead."""
    return q.filter(or_(SalesLead.owner_id == ctx.user.id, SalesLead.owner_id.is_(None)))


def _ist_today(now: datetime) -> date:
    return now.astimezone(IST).date()


def _new_batch(db: Session, ctx: Ctx, now: datetime) -> tuple[list[tuple[SalesDailyPick, SalesLead]], int, int]:
    """Today's batch of never-called New leads for this person (2026-12-22): topped up to their daily_new
    (SalesTarget, default 20) from their own and unassigned New leads nobody has called, best score first (so
    Ready-ERP leads come first). A lead is held by one person a day (the partial unique index - two phones
    loading at once cannot both get it); one they skipped is not handed to them again that day. A pick whose
    lead was taken by someone else or moved on is let go (gone) and replaced. Returns (open picks with their
    leads, done today, the day's number)."""
    day = _ist_today(now)
    want = _targets(db, ctx.user.id)["daily_new"]
    mine = db.query(SalesDailyPick).filter(SalesDailyPick.day == day, SalesDailyPick.user_id == ctx.user.id).all()
    leads = {l.id: l for l in db.query(SalesLead).filter(SalesLead.id.in_({p.lead_id for p in mine})).all()} if mine else {}
    for p in mine:
        l = leads.get(p.lead_id)
        if p.status == "open" and (l is None or l.stage != "new" or l.do_not_call or l.owner_id not in (None, ctx.user.id)):
            p.status = "gone"
    live = [p for p in mine if p.status in PICK_LIVE]
    need = want - len(live)
    if need > 0:
        held = {r[0] for r in db.query(SalesDailyPick.lead_id).filter(SalesDailyPick.day == day,
                                                                      SalesDailyPick.status.in_(PICK_LIVE)).all()}
        held |= {p.lead_id for p in mine}
        _, end = _day_bounds(now)
        cands = (_mine(db.query(SalesLead), ctx)
                 .filter(SalesLead.stage == "new", SalesLead.do_not_call.is_(False), SalesLead.last_contact_at.is_(None),
                         SalesLead.no_answer_count == 0, SalesLead.phone != "",
                         SalesLead.no_followup_reason == "",      # a wrong number is not handed out again
                         or_(SalesLead.next_action_at.is_(None), SalesLead.next_action_at >= end))   # not already due today
                 .all())
        cands = sorted((l for l in cands if l.id not in held), key=lambda l: (-call_score(l, now)[0], l.company.lower()))
        for l in cands:
            if need <= 0:
                break
            p = SalesDailyPick(day=day, user_id=ctx.user.id, lead_id=l.id, status="open")
            try:
                with db.begin_nested():
                    db.add(p)
            except IntegrityError:          # another phone took it a moment ago
                continue
            leads[l.id] = l
            live.append(p)
            need -= 1
    db.commit()
    opened = [(p, leads[p.lead_id]) for p in live if p.status == "open" and p.lead_id in leads]
    opened.sort(key=lambda x: (-call_score(x[1], now)[0], x[1].company.lower()))
    return opened, sum(1 for p in live if p.status == "called"), want


def _pick_called(db: Session, lead: SalesLead, user: User, now: datetime) -> bool:
    """The lead was called / contacted from the batch: its pick is done. True if it was in today's batch."""
    n = (db.query(SalesDailyPick).filter(SalesDailyPick.day == _ist_today(now), SalesDailyPick.user_id == user.id,
                                         SalesDailyPick.lead_id == lead.id, SalesDailyPick.status == "open")
         .update({"status": "called"}, synchronize_session=False))
    return n > 0


DEMO_RESULT_AFTER = timedelta(hours=1)    # a demo still "planned" this long after its start: ask how it went


def _demos_no_result(db: Session, ctx: Ctx, now: datetime) -> list[dict]:
    """The team's booked demos whose time has passed with no result yet (2026-12-22) - Today asks "How did it go?"."""
    rows = (db.query(SalesAppointment, SalesLead).join(SalesLead, SalesLead.id == SalesAppointment.lead_id)
            .filter(SalesAppointment.status == "planned", SalesAppointment.at <= now - DEMO_RESULT_AFTER,
                    SalesLead.stage.in_(OPEN_STAGES))
            .order_by(SalesAppointment.at).all())
    ids = {l.id: l.stage for _a, l in rows}
    live = {a.id for a in _live_demos(db.query(SalesAppointment).filter(SalesAppointment.lead_id.in_(ids)).all(), ids, now)} if ids else set()
    rows = [(a, l) for a, l in rows if a.id in live]
    return [{**demo_out(a, l), "erp": l.erp, "erp_fit": l.erp_fit or "unknown", "decision_maker": l.decision_maker}
            for a, l in rows]


@router.post("/today/picks/{pick_id}/skip")
def skip_pick(pick_id: str, db: Session = Depends(get_db), ctx: Ctx = Depends(_ctx)) -> dict:
    """Skip a New lead in today's batch: it goes back to the pool (someone else may get it today, not me) and
    the batch is topped up with the next best."""
    p = db.get(SalesDailyPick, pick_id)
    if p is None or p.user_id != ctx.user.id:
        raise HTTPException(status_code=404, detail="Not in your list today.")
    if p.status == "open":
        p.status = "skipped"
        db.commit()
    return today(db, ctx)


@router.get("/today")
def today(db: Session = Depends(get_db), ctx: Ctx = Depends(_ctx)) -> dict:
    """The phone app's Today (2026-12-22): calls due now (late + today, one per lead, best to call first -
    call_score), meetings / demos today (booked demos and meeting follow-ups), and hot / warm leads going
    cold (no contact in COLD_DAYS days, the best 5 + how many). call_first = the top of the due list, with
    the last thing said on the lead (last_note) - why it is first."""
    now = datetime.now(timezone.utc)
    start, end = _day_bounds(now)
    fus = (db.query(SalesFollowUp)
           .filter(SalesFollowUp.status == "open", SalesFollowUp.due_at < end)
           .order_by(SalesFollowUp.due_at).limit(800).all())
    appts = (db.query(SalesAppointment)
             .filter(SalesAppointment.status == "planned", SalesAppointment.at >= start, SalesAppointment.at < end)
             .order_by(SalesAppointment.at).all())
    ids = {f.lead_id for f in fus} | {a.lead_id for a in appts}
    leads = {l.id: l for l in db.query(SalesLead).filter(SalesLead.id.in_(ids)).all()} if ids else {}
    first: dict[str, SalesFollowUp] = {}
    for f in fus:
        l = leads.get(f.lead_id)
        if l is not None and l.stage in OPEN_STAGES:
            first.setdefault(l.id, f)
    meetings, met = [], set()
    for a in appts:
        l = leads.get(a.lead_id)
        if l is not None and l.stage in OPEN_STAGES:
            met.add(l.id)
            meetings.append({"lead_id": l.id, "company": l.company, "at": _iso(a.at), "place": a.place or l.address,
                             "what": "Demo", "contact_name": l.contact_name, "phone": l.phone, "erp": l.erp,
                             "erp_fit": l.erp_fit or "unknown", "followup_id": None, "demo_id": a.id})
    due = []
    for lid, f in first.items():
        step = f.step or KIND_STEP.get(f.kind, "call")
        if step in MEETING_STEPS and _aware(f.due_at) >= start:
            if lid not in met:
                l = leads[lid]
                meetings.append({"lead_id": lid, "company": l.company, "at": _iso(f.due_at), "place": l.address,
                                 "what": STEP_LABEL.get(step, "Meeting"), "contact_name": l.contact_name, "phone": l.phone,
                                 "erp": l.erp, "erp_fit": l.erp_fit or "unknown", "followup_id": f.id})
            continue
        due.append(lid)
    meetings.sort(key=lambda m: m["at"] or "")
    notes: dict[str, str] = {}
    if due:
        for a in (db.query(SalesActivity).filter(SalesActivity.lead_id.in_(due), SalesActivity.kind.in_(TALK_KINDS),
                                                 SalesActivity.note != "")
                  .order_by(SalesActivity.created_at.desc()).all()):
            notes.setdefault(a.lead_id, a.note[:160])
    rows = [{**lead_out(leads[lid], first[lid]), "last_note": notes.get(lid, "")} for lid in due]
    rows.sort(key=lambda r: (-r["score"], r["next_followup"]["due_at"] or ""))
    cutoff = now - timedelta(days=COLD_DAYS)
    cold_q = (db.query(SalesLead)
              .filter(SalesLead.stage.in_([st for st in OPEN_STAGES if st != "on_hold"]),
                      SalesLead.interest.in_(("hot", "warm")), SalesLead.do_not_call.is_(False),
                      or_(SalesLead.last_contact_at < cutoff,
                          and_(SalesLead.last_contact_at.is_(None), SalesLead.created_at < cutoff))))
    cold = cold_q.all()
    cold_out = []
    for l in cold:
        since = _aware(l.last_contact_at) if l.last_contact_at else None
        cold_out.append({**lead_out(l), "cold_days": (now - since).days if since else None})
    cold_out.sort(key=lambda r: -r["score"])
    batch, done, want = _new_batch(db, ctx, now)
    results = _demos_no_result(db, ctx, now)
    no_result_ids = {d["id"] for d in results}
    meetings = [m for m in meetings if m.get("demo_id") not in no_result_ids]
    in_due = {r["id"] for r in rows}
    disc = [l for l in db.query(SalesLead).filter(SalesLead.stage == "discussion").all() if l.id not in in_due]
    dd = _planned_demos(db, [l.id for l in disc])
    stuck = []
    for l in disc:
        why = _stuck(l, _stage_days(l, now), dd.get(l.id), now)
        if why:
            stuck.append({**lead_out(l), "stuck": why})
    stuck.sort(key=lambda r: -r["score"])
    prog = week_progress(db, ctx, now)
    return {"demo_results": results, "stuck": stuck[:10], "week": {k: prog[k] for k in ("discussions", "demos", "decisions")},"call_first": rows[0] if rows else None, "due": rows, "meetings": meetings, "cold": cold_out[:5],
            "new_leads": [{**lead_out(l), "pick_id": p.id} for p, l in batch],
            "new_batch": {"done": done, "target": want},
            "done_today": _done_today(db, ctx, start, end),
            "counts": {"due": len(rows), "meetings": len(meetings), "cold": len(cold_out), "new": len(batch),
                       "demo_results": len(results), "stuck": len(stuck)}}


def _done_today(db: Session, ctx: Ctx, start: datetime, end: datetime) -> dict:
    """The Dashboard's day (2026-12-23): calls made and connected, demos booked, leads won / handed over today -
    by this person."""
    acts = db.query(SalesActivity).filter(SalesActivity.by_id == ctx.user.id, SalesActivity.created_at >= start,
                                          SalesActivity.created_at < end).all()
    calls = [a for a in acts if a.kind == "call"]
    demos = db.query(SalesAppointment).filter(SalesAppointment.created_at >= start, SalesAppointment.created_at < end,
                                              SalesAppointment.booked_by_name == ctx.name).count()
    return {"calls": len(calls), "connected": sum(1 for a in calls if (a.outcome or "").startswith(RESULT_LABEL["spoke"])),
            "demos": demos, "conversions": _moved_to(acts, "Implementation Pending") + _moved_to(acts, "Won")}


class FollowUpPatch(BaseModel):
    kind: str | None = None
    step: str | None = None             # NEXT_STEPS (the phone app's "Change"); sets kind
    due_at: datetime | None = None
    note: str | None = None
    owner_id: str | None = None
    status: str | None = None           # cancelled
    reason: str = ""


def _followup_for(db: Session, fid: str, ctx: Ctx) -> tuple[SalesFollowUp, SalesLead]:
    f = db.get(SalesFollowUp, fid)
    lead = db.get(SalesLead, f.lead_id) if f else None
    if f is None or lead is None:
        raise HTTPException(status_code=404, detail="No such follow-up")
    return f, lead


@router.patch("/followups/{followup_id}")
def edit_followup(followup_id: str, payload: FollowUpPatch, db: Session = Depends(get_db), ctx: Ctx = Depends(_ctx)) -> dict:
    f, lead = _followup_for(db, followup_id, ctx)
    if f.status != "open":
        raise HTTPException(status_code=400, detail="This follow-up is already closed.")
    data = payload.model_dump(exclude_unset=True)
    if "kind" in data and data["kind"] not in FOLLOWUP_KINDS:
        raise HTTPException(status_code=400, detail="A follow-up is a call, WhatsApp, email or meeting.")
    if "owner_id" in data and data["owner_id"] != f.owner_id:
        o = _member(db, data["owner_id"])
        if o is None:
            raise HTTPException(status_code=400, detail="Pick someone from the team.")
        f.owner_id, f.owner_name = o.id, _name(o)
    if data.get("kind"):
        f.kind = data["kind"]
    if data.get("step"):
        if data["step"] not in NEXT_STEPS:
            raise HTTPException(status_code=400, detail="Pick the next step.")
        f.step, f.kind = data["step"], STEP_KIND[data["step"]]
    if data.get("step") or data.get("due_at"):
        _log(db, lead, ctx.user, "followup", f"Next step changed: {STEP_LABEL.get(f.step, f.kind.title())} on "
             f"{_when(data.get('due_at') or f.due_at)}")
    if data.get("due_at"):
        f.due_at = data["due_at"]
    if "note" in data and data["note"] is not None:
        f.note = data["note"].strip()
    if data.get("status") == "cancelled":
        if not payload.reason.strip():
            raise HTTPException(status_code=400, detail="Why is it cancelled?")
        f.status, f.outcome, f.done_at, f.done_by_name = "cancelled", payload.reason.strip(), datetime.now(timezone.utc), ctx.name
        _log(db, lead, ctx.user, "followup", f"{f.kind.title()} cancelled: {f.outcome}")
    lead.updated_by_name = ctx.name
    _sync_next(db, lead)
    db.commit()
    return followup_out(f, lead)


class FollowUpDone(BaseModel):
    outcome: str
    next: NextFollowUp | None = None
    no_next_reason: str = ""


@router.post("/followups/{followup_id}/done")
def complete_followup(followup_id: str, payload: FollowUpDone, db: Session = Depends(get_db), ctx: Ctx = Depends(_ctx)) -> dict:
    """Done, with what was discussed. An open lead must keep a next step: plan the next follow-up,
    or say why there is none (rule: every active lead has a next date or a reason)."""
    f, lead = _followup_for(db, followup_id, ctx)
    if f.status != "open":
        raise HTTPException(status_code=400, detail="This follow-up is already closed.")
    if not payload.outcome.strip():
        raise HTTPException(status_code=400, detail="Write what was discussed.")
    others = db.query(SalesFollowUp).filter(SalesFollowUp.lead_id == lead.id, SalesFollowUp.status == "open",
                                            SalesFollowUp.id != f.id).count()
    planned_demo = db.query(SalesAppointment).filter(SalesAppointment.lead_id == lead.id, SalesAppointment.status == "planned").count()
    if lead.stage in OPEN_STAGES and payload.next is None and not others and not planned_demo and not payload.no_next_reason.strip():
        raise HTTPException(status_code=400, detail="Plan the next follow-up, or say why nothing more is planned.")
    now = datetime.now(timezone.utc)
    f.status, f.outcome, f.done_at, f.done_by_name = "done", payload.outcome.strip(), now, ctx.name
    if lead.owner_id is None and ctx.takes_leads:
        lead.owner_id, lead.owner_name = ctx.user.id, ctx.name
    _log(db, lead, ctx.user, f.kind, payload.outcome.strip(), "done")
    if f.kind == "call" and _is_missed(payload.outcome):
        _missed(db, lead, ctx.user, attempt=not payload.outcome.strip().lower().startswith("wrong"))
    else:
        lead.last_contact_at, lead.no_answer_count = now, 0
        _advance(db, lead, ctx.user, "discussion")
    if payload.next is not None and lead.stage in OPEN_STAGES:
        owner = None
        if payload.next.owner_id and payload.next.owner_id != ctx.user.id:
            owner = _member(db, payload.next.owner_id)
        nf = add_followup(db, lead, ctx.user, payload.next.kind, payload.next.due_at, payload.next.note, owner or ctx.user)
        f.next_action = f"{nf.kind} on {_when(nf.due_at)}"
    elif payload.no_next_reason.strip():
        lead.no_followup_reason = payload.no_next_reason.strip()[:500]
        f.next_action = f"No next follow-up: {lead.no_followup_reason}"[:500]
    lead.updated_by_name = ctx.name
    _sync_next(db, lead)
    db.commit()
    return followup_out(f, lead)


# ------------------------------------------------------------------ commercials

@router.get("/pricing")
def pricing(_c: Ctx = Depends(_ctx)) -> dict:
    return PRICING


class ProposalIn(BaseModel):
    plan: str = "annual"
    platform_fee: float
    price_page: float                       # one rate for every page (1 Jan 2027)
    est_pages: int = 0
    shared_at: str | None = None
    expected_close: str | None = None
    notes: str = ""


def estimate(p: ProposalIn | SalesProposal) -> float:
    return round(float(p.platform_fee) + max(0, int(p.est_pages or 0)) * float(p.price_page), 2)


@router.post("/leads/{lead_id}/proposals")
def add_proposal(lead_id: str, payload: ProposalIn, db: Session = Depends(get_db), ctx: Ctx = Depends(_ctx)) -> dict:
    """A new version of the offer (older versions stay as they were). Shared -> the lead is at Decision Pending."""
    lead = _lead_for(db, lead_id, ctx, write=True)
    if lead.stage not in OPEN_STAGES:
        raise HTTPException(status_code=400, detail="This lead is closed.")
    if payload.plan not in PLAN_KEYS:
        raise HTTPException(status_code=400, detail="Pick a plan.")
    if min(payload.platform_fee, payload.price_page) < 0 or payload.est_pages < 0:
        raise HTTPException(status_code=400, detail="Prices and pages cannot be negative.")
    last = db.query(SalesProposal).filter(SalesProposal.lead_id == lead.id).order_by(SalesProposal.version.desc()).first()
    p = SalesProposal(lead_id=lead.id, version=(last.version + 1) if last else 1, plan=payload.plan,
                      platform_fee=payload.platform_fee, price_page=payload.price_page, price_page_above=payload.price_page,
                      tier_pages=0, est_pages=payload.est_pages, est_revenue=estimate(payload),
                      shared_at=_date_or_none(payload.shared_at, "Shared date"),
                      expected_close=_date_or_none(payload.expected_close, "Expected closing date"),
                      notes=payload.notes.strip(), created_by_name=ctx.name)
    db.add(p)
    _log(db, lead, ctx.user, "proposal", f"Proposal v{p.version}: {payload.plan}, Rs {payload.platform_fee:,.0f}/month, "
         f"Rs {payload.price_page:g}/page - about Rs {p.est_revenue:,.0f}/month" + (" (shared)" if p.shared_at else ""))
    if p.shared_at:
        _advance(db, lead, ctx.user, "decision_pending")
    db.commit()
    return proposal_out(p)


class ProposalPatch(BaseModel):
    shared_at: str | None = None
    expected_close: str | None = None
    notes: str | None = None


@router.patch("/proposals/{proposal_id}")
def edit_proposal(proposal_id: str, payload: ProposalPatch, db: Session = Depends(get_db), ctx: Ctx = Depends(_ctx)) -> dict:
    """Mark shared, set the expected closing date, add negotiation notes. Prices change by a new version."""
    p = db.get(SalesProposal, proposal_id)
    lead = db.get(SalesLead, p.lead_id) if p else None
    if p is None or lead is None:
        raise HTTPException(status_code=404, detail="No such proposal")
    data = payload.model_dump(exclude_unset=True)
    if "shared_at" in data:
        was = p.shared_at
        p.shared_at = _date_or_none(data["shared_at"], "Shared date")
        if p.shared_at and not was:
            _log(db, lead, ctx.user, "proposal", f"Proposal v{p.version} shared")
            _advance(db, lead, ctx.user, "decision_pending")
    if "expected_close" in data:
        p.expected_close = _date_or_none(data["expected_close"], "Expected closing date")
    if "notes" in data and data["notes"] is not None and data["notes"].strip() != p.notes:
        p.notes = data["notes"].strip()
        _log(db, lead, ctx.user, "proposal", f"Negotiation notes on v{p.version}: {p.notes[:500]}")
    lead.updated_by_name = ctx.name
    db.commit()
    return proposal_out(p)


# ------------------------------------------------------------------ customers

@router.get("/customers")
def list_customers(db: Session = Depends(get_db), ctx: Ctx = Depends(_ctx)) -> dict:
    q = db.query(SalesCustomer)
    rows = q.order_by(SalesCustomer.won_at.desc()).all()
    leads = {r.id: r for r in db.query(SalesLead).filter(SalesLead.id.in_({c.lead_id for c in rows})).all()} if rows else {}
    # a lead moved back (to Decision, say) keeps its customer record, but is not a customer now
    rows = [c for c in rows if c.lead_id in leads and leads[c.lead_id].stage in ("won", "implementation_pending")]
    tenants: list[dict] = []
    if ctx.level == "admin":
        from app.models.tenant import Tenant
        tenants = [{"id": t.id, "name": t.name} for t in db.query(Tenant).order_by(Tenant.name).all()]
    return {"customers": [customer_out(c, leads.get(c.lead_id)) for c in rows], "tenants": tenants}


class CustomerPatch(BaseModel):
    onboarding: str | None = None
    handover_notes: str | None = None
    start_date: str | None = None
    tenant_id: str | None = None
    # one step of the implementation and the date it was done (empty = not done), and what we wait for
    step: str | None = None
    on: str | None = None
    waiting_for: str | None = Field(default=None, max_length=300)


def _set_step(db: Session, c: SalesCustomer, lead: SalesLead | None, user: User, step: str, on: str | None) -> None:
    if step not in SETUP_STEPS:
        raise HTTPException(status_code=400, detail="No such implementation step.")
    setup = dict(c.setup or {})
    day = _date_or_none(on, "Date")
    if day is None:
        if step == "start" and any(k in setup for k in SETUP_STEPS if k != "start"):
            raise HTTPException(status_code=400, detail="Other steps are done already - change the start date instead.")
        setup.pop(step, None)
    else:
        if day > datetime.now(IST).date():
            raise HTTPException(status_code=400, detail="The date cannot be in the future.")
        if step != "start" and "start" not in setup:
            raise HTTPException(status_code=400, detail="Start the implementation first.")
        others = [setup[k] for k in SETUP_STEPS if k in setup and k != "start"]
        if step == "start" and any(day.isoformat() > d for d in others) or step != "start" and day.isoformat() < setup["start"]:
            raise HTTPException(status_code=400, detail="A step cannot be done before the implementation started.")
        setup[step] = day.isoformat()
        setup.pop("waiting_for", None)              # it was about the step before
    c.setup = setup
    c.onboarding = "live" if "live" in setup else "in_progress" if "start" in setup else "not_started"
    if lead is not None:
        _log(db, lead, user, "customer", f"{SETUP_STEPS[step]}: {day.strftime('%d %b %Y') if day else 'not done'}")


@router.patch("/customers/{customer_id}")
def edit_customer(customer_id: str, payload: CustomerPatch, db: Session = Depends(get_db), ctx: Ctx = Depends(_ctx)) -> dict:
    c = db.get(SalesCustomer, customer_id)
    if c is None:
        raise HTTPException(status_code=404, detail="No such customer")
    data = payload.model_dump(exclude_unset=True)
    lead = db.get(SalesLead, c.lead_id)
    if "onboarding" in data:
        if data["onboarding"] not in ONBOARDING:
            raise HTTPException(status_code=400, detail="Onboarding is not started, in progress or live.")
        if data["onboarding"] != c.onboarding and lead is not None:
            _log(db, lead, ctx.user, "customer", f"Onboarding: {data['onboarding'].replace('_', ' ')}")
        c.onboarding = data["onboarding"]
    if "handover_notes" in data and data["handover_notes"] is not None:
        c.handover_notes = data["handover_notes"].strip()
    if "start_date" in data:
        c.start_date = _date_or_none(data["start_date"], "Start date")
    if "tenant_id" in data:
        if ctx.level != "admin":
            raise HTTPException(status_code=403, detail="Only an admin links the customer account.")
        if data["tenant_id"]:
            from app.models.tenant import Tenant
            if db.get(Tenant, data["tenant_id"]) is None:
                raise HTTPException(status_code=400, detail="No such customer account.")
            taken = db.query(SalesCustomer).filter(SalesCustomer.tenant_id == data["tenant_id"], SalesCustomer.id != c.id).first()
            if taken is not None:
                raise HTTPException(status_code=409, detail=f"That account is already linked to {taken.company}.")
        c.tenant_id = data["tenant_id"] or None
    if data.get("step"):
        _set_step(db, c, lead, ctx.user, data["step"], data.get("on"))
    if data.get("waiting_for") is not None:
        c.setup = {**(c.setup or {}), "waiting_for": data["waiting_for"].strip()}
    db.commit()
    return customer_out(c, lead)


# ------------------------------------------------------------------ reports

@router.get("/reports")
def reports(date_from: str = "", date_to: str = "", db: Session = Depends(get_db), ctx: Ctx = Depends(_ctx)) -> dict:
    """Leads counted by the day they were added; wins by the day they were won; demos by their date.
    The whole team's leads, for everyone."""
    start, end = _range(date_from, date_to)

    def inside(d: datetime | None) -> bool:
        if d is None:
            return False
        d = _aware(d)
        return (start is None or d >= start) and (end is None or d < end)

    all_leads = db.query(SalesLead).all()
    leads = [r for r in all_leads if inside(r.created_at)]
    ids = [r.id for r in all_leads]
    by_id = {r.id: r for r in all_leads}
    demos = [a for a in (db.query(SalesAppointment).filter(SalesAppointment.lead_id.in_(ids)).all() if ids else []) if inside(a.at)]
    custs = [c for c in (db.query(SalesCustomer).filter(SalesCustomer.lead_id.in_(ids)).all() if ids else []) if inside(c.won_at)]
    lost = [r for r in all_leads if r.stage == "lost" and inside(r.updated_at)]

    src = Counter(r.source for r in leads)
    people: dict[str, dict] = {}
    for r in leads:
        p = people.setdefault(r.owner_name or "Unassigned", {"name": r.owner_name or "Unassigned", "leads": 0, "demos": 0, "won": 0, "lost": 0, "revenue": 0.0})
        p["leads"] += 1
    for a in demos:
        if a.status == "done":
            lead = by_id.get(a.lead_id)
            n = (lead.owner_name if lead else "") or "Unassigned"
            people.setdefault(n, {"name": n, "leads": 0, "demos": 0, "won": 0, "lost": 0, "revenue": 0.0})["demos"] += 1
    for c in custs:
        n = c.salesperson_name or "Unassigned"
        p = people.setdefault(n, {"name": n, "leads": 0, "demos": 0, "won": 0, "lost": 0, "revenue": 0.0})
        p["won"] += 1
        p["revenue"] = round(p["revenue"] + _money(c.est_revenue), 2)
    for r in lost:
        n = r.owner_name or "Unassigned"
        people.setdefault(n, {"name": n, "leads": 0, "demos": 0, "won": 0, "lost": 0, "revenue": 0.0})["lost"] += 1

    done_leads = {a.lead_id for a in demos if a.status == "done"}
    won_ids = {r.id for r in all_leads if r.stage == "won"}
    lead_ids = {r.id for r in leads}
    props = db.query(SalesProposal).filter(SalesProposal.lead_id.in_(ids)).all() if ids else []
    latest: dict[str, SalesProposal] = {}
    for p in props:
        if p.lead_id not in latest or p.version > latest[p.lead_id].version:
            latest[p.lead_id] = p
    expected = [{"lead_id": lid, "company": by_id[lid].company, "stage": by_id[lid].stage, "owner_name": by_id[lid].owner_name,
                 "est_revenue": _money(p.est_revenue), "expected_close": p.expected_close.isoformat() if p.expected_close else None}
                for lid, p in latest.items() if by_id[lid].stage in OPEN_STAGES]
    months: dict[str, dict] = {}

    def month(d: datetime) -> dict:
        k = _aware(d).astimezone(IST).strftime("%Y-%m")
        return months.setdefault(k, {"month": k, "leads": 0, "demos": 0, "won": 0, "revenue": 0.0})

    for r in leads:
        month(r.created_at)["leads"] += 1
    for a in demos:
        if a.status == "done":
            month(a.at)["demos"] += 1
    for c in custs:
        m = month(c.won_at)
        m["won"] += 1
        m["revenue"] = round(m["revenue"] + _money(c.est_revenue), 2)
    return {
        "by_source": [{"source": k, "leads": n} for k, n in src.most_common()],
        "by_person": sorted(people.values(), key=lambda p: (-p["won"], -p["leads"])),
        "pipeline": [{"stage": s, "count": sum(1 for r in leads if r.stage == s)} for s in STAGES],
        "demo_conversion": {"demos_done": len(done_leads), "won_after_demo": len(done_leads & won_ids),
                            "rate": round(100 * len(done_leads & won_ids) / len(done_leads), 1) if done_leads else 0.0},
        "lead_conversion": {"leads": len(leads), "won": len(lead_ids & won_ids),
                            "rate": round(100 * len(lead_ids & won_ids) / len(leads), 1) if leads else 0.0},
        "won_lost": {"won": len(custs), "lost": len(lost), "won_revenue": round(sum(_money(c.est_revenue) for c in custs), 2),
                     "lost_reasons": [{"reason": k, "leads": n} for k, n in Counter(r.lost_reason or "other" for r in lost).most_common()]},
        "expected_revenue": {"total": round(sum(e["est_revenue"] for e in expected), 2),
                             "leads": sorted(expected, key=lambda e: (e["expected_close"] or "9999", -e["est_revenue"]))},
        "monthly": [months[k] for k in sorted(months)],
    }


# ------------------------------------------------------------------ lists and the collecting agent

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


@router.post("/leads/read-card")
async def read_card(file: UploadFile = File(...), _u: User = Depends(_team)) -> dict:
    """A visiting-card photo (the phone app's Add lead) -> the lead's fields to check. Nothing is saved
    and the photo is not kept; Add lead then runs the usual duplicate check."""
    from app.core import sales_card

    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="The photo is empty.")
    if len(data) > sales_card.MAX_BYTES:
        raise HTTPException(status_code=400, detail="The photo is too big - take it again.")
    mime = file.content_type if (file.content_type or "").startswith("image/") else "image/jpeg"
    try:
        fields = sales_card.read_card(data, mime)
    except Exception as e:  # noqa: BLE001 - say so; the person can type it
        raise HTTPException(status_code=502, detail="Could not read the card. Try again, or type the details.") from e
    if not fields["company"] and not fields["phone"]:
        raise HTTPException(status_code=400, detail="No company or phone found on this photo. Try again, or type the details.")
    return {"fields": fields}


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
    unsubscribe: forget it. test: send a notification to this phone now - it opens Demos, not this page,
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
        msg = {"title": "Notifications work", "body": "Tap to open your demos.", "url": "/sales/demos",
               "tag": "test", "badge": sales_push.badge_for(db, user.id)}
        sent, _ = sales_push.send_to(db, [row], msg)
        if not sent:
            raise HTTPException(status_code=502, detail="The phone's push service did not accept it. Turn notifications off and on again.")
        return {"ok": True, "sent": sent}
    raise HTTPException(status_code=400, detail="Action is subscribe, unsubscribe or test.")
