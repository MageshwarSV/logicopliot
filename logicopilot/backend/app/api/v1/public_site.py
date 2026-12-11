"""Public website forms - no login.

  POST /public/demo-request   "Book a demo" on a public page (e.g. /case-studies/4s.html)

A request becomes a hot lead in the Sales CRM (source "website", unassigned until someone takes
it, with a call follow-up due now), or - when we already have the company or phone - a note and a
call follow-up on that lead, which is made hot again. The sales team (and Super Admins) get a phone notification. The visitor is never told
whether we already knew them.

Abuse guards: a hidden field a person never fills (bots do), at most PER_IP_HOUR requests from one
address an hour, and at most ALL_HOUR website requests an hour in all. The CSRF header rule
(X-Requested-With) still applies - the page sends it with fetch().
"""
from __future__ import annotations

import re
import threading
import time
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core import sales_push
from app.core.deps import get_db
from app.models.sales import SalesActivity, SalesLead
from app.models.user import SALES, SUPER_ADMIN, User

router = APIRouter(prefix="/public", tags=["public website"])

PER_IP_HOUR = 5
ALL_HOUR = 30
_hits: dict[str, list[float]] = {}
_lock = threading.Lock()


class DemoIn(BaseModel):
    name: str
    company: str
    phone: str
    email: str = ""
    city: str = ""
    jobs_month: int | None = None
    erp: str = ""
    message: str = ""
    page: str = ""
    company_site: str = ""          # hidden from people; a bot that fills it is ignored


def _ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for", "")
    return (fwd.split(",")[0].strip() if fwd else "") or (request.client.host if request.client else "")


def _allow(ip: str, now: float | None = None) -> bool:
    now = now or time.time()
    with _lock:
        recent = [t for t in _hits.get(ip, []) if now - t < 3600]
        if len(recent) >= PER_IP_HOUR:
            _hits[ip] = recent
            return False
        recent.append(now)
        _hits[ip] = recent
        return True


def _clip(s: str, n: int) -> str:
    return re.sub(r"\s+", " ", (s or "")).strip()[:n]


@router.post("/demo-request")
def demo_request(payload: DemoIn, request: Request, background: BackgroundTasks, db: Session = Depends(get_db)) -> dict:
    from app.api.v1.sales import _duplicate, add_followup, company_key, phone_key, score

    if payload.company_site.strip():
        return {"ok": True}                        # a bot: say thanks, keep nothing
    name, company, phone = _clip(payload.name, 255), _clip(payload.company, 255), _clip(payload.phone, 50)
    email = _clip(payload.email, 255)
    if not name or not company:
        raise HTTPException(status_code=400, detail="Please give your name and your company.")
    if len(re.sub(r"\D", "", phone)) < 10:
        raise HTTPException(status_code=400, detail="Please give a phone number we can call (10 digits).")
    if email and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        raise HTTPException(status_code=400, detail="That email address does not look right.")
    if not _allow(_ip(request)):
        raise HTTPException(status_code=429, detail="Thanks - we already have your request. We will call you soon.")
    hour_ago = datetime.now(timezone.utc) - timedelta(hours=1)
    if db.query(SalesActivity).filter(SalesActivity.kind == "website", SalesActivity.created_at >= hour_ago).count() >= ALL_HOUR:
        raise HTTPException(status_code=429, detail="We are getting many requests right now - please try again in an hour.")

    page = _clip(payload.page, 200)
    jobs = payload.jobs_month if payload.jobs_month and 0 < payload.jobs_month < 100000 else None
    detail = "; ".join(x for x in (
        f"{name}" + (f" <{email}>" if email else ""), f"phone {phone}",
        f"city {_clip(payload.city, 100)}" if payload.city.strip() else "",
        f"about {jobs} jobs a month" if jobs else "", f"ERP {_clip(payload.erp, 100)}" if payload.erp.strip() else "",
        f"page {page}" if page else "") if x)
    msg = _clip(payload.message, 1000)
    note = f"Asked for a demo on the website: {detail}." + (f' Message: "{msg}"' if msg else "")
    now = datetime.now(timezone.utc)

    lead = _duplicate(db, company, phone)
    if lead is None:
        lead = SalesLead(company=company, company_key=company_key(company), phone=phone, phone_key=phone_key(phone),
                         source="website", source_ref=page, created_by_name="Website", contact_name=name, email=email,
                         city=_clip(payload.city, 100) or "Chennai", erp=_clip(payload.erp, 100), jobs_month=jobs,
                         notes=msg, interest="hot")
        db.add(lead)
        db.flush()
        title = "New demo request"
    else:
        for k, v in (("contact_name", name), ("email", email), ("erp", _clip(payload.erp, 100))):
            if v and not getattr(lead, k):
                setattr(lead, k, v)
        if jobs and lead.jobs_month is None:
            lead.jobs_month = jobs
        if lead.stage not in ("won", "lost"):
            lead.interest = "hot"
        title = "Demo request from a lead we know"
    lead.score = score(lead)
    db.add(SalesActivity(lead_id=lead.id, kind="website", note=note[:4000], by_id=None, by_name="Website"))
    if lead.stage not in ("won", "lost"):
        add_followup(db, lead, None, "call", now, "Asked for a demo on the website - call today")
    db.commit()

    people = [lead.owner_id] if lead.owner_id else [
        u.id for u in db.query(User).filter(User.role.in_((SALES, SUPER_ADMIN)), User.is_active.is_(True)).all()]
    background.add_task(sales_push.notify_later, sessionmaker_for(db), people, title,
                        f"{company} - {name}, {phone}", f"/sales/lead/{lead.id}")
    return {"ok": True}


def sessionmaker_for(db: Session):
    from sqlalchemy.orm import sessionmaker
    return sessionmaker(bind=db.get_bind(), autoflush=False)


@router.get("/tv/{token}")
def tv(token: str, db: Session = Depends(get_db)) -> dict:
    """A live dashboard TV screen (no login): today's counts, no client names. A link switched off
    or renewed answers 404."""
    from app.core import live_dashboard as ld
    from app.models.dashboard_screen import DashboardScreen
    from app.models.tenant import Tenant

    s = db.query(DashboardScreen).filter(DashboardScreen.token_hash == ld.token_hash(token[:200])).first()
    if s is None or not s.enabled:
        raise HTTPException(status_code=404, detail="This screen link was switched off. Ask your Cargora admin.")
    now = datetime.now(timezone.utc)
    last = s.last_used_at if (s.last_used_at is None or s.last_used_at.tzinfo) else s.last_used_at.replace(tzinfo=timezone.utc)
    if last is None or (now - last).total_seconds() > 300:
        s.last_used_at = now
        db.commit()
    t = db.get(Tenant, s.tenant_id)
    return {**ld.for_tv(ld.live(db, s.tenant_id)), "company": t.name if t else "", "screen": s.name}
