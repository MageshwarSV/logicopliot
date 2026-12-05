"""The sales team's goal and the phone "Focus" queue (2026-12-05).

The phone shows one lead at a time and four steps only:
  Hot / Referral  (stage new, called, qualified)  -> Book demo
  Demo            (appointment, demo)              -> Owner said yes
  Confirm         (pilot)                          -> Won - only the people in SalesGoal.won_by
                                                      (nobody listed = the Super Admin)
  Won             counts toward the goal when won_at is inside the goal's dates
Next lead: a demo today or overdue, then Confirm (closest to money), then Demo, then referrals, then hot."""
from __future__ import annotations

import math
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.models.sales import SalesAppointment, SalesGoal, SalesLead

IST = ZoneInfo("Asia/Kolkata")
STEP_OF = {"new": "hot", "called": "hot", "qualified": "hot", "appointment": "demo", "demo": "demo",
           "pilot": "confirm", "won": "won", "lost": "lost"}


def step_of(stage: str) -> str:
    return STEP_OF.get(stage, "hot")


def is_referral(lead: SalesLead) -> bool:
    return lead.source == "referral" or bool(lead.referred_by)


def get_goal(db: Session) -> SalesGoal:
    g = db.query(SalesGoal).order_by(SalesGoal.created_at).first()
    if g is None:                     # a fresh database (tests): a 30-day goal from today
        today = datetime.now(IST).date()
        g = SalesGoal(target=10, start_date=today, end_date=today + timedelta(days=29), won_by=[])
        db.add(g)
        db.commit()
    return g


def can_mark_won(goal: SalesGoal, user) -> bool:
    if goal.won_by:
        return user.id in goal.won_by
    return user.role == "super_admin"


def _utc(d: date, end: bool = False) -> datetime:
    day = d + timedelta(days=1) if end else d
    return datetime.combine(day, time.min, tzinfo=IST).astimezone(timezone.utc)


def _aware(d: datetime) -> datetime:
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def won_in_goal(db: Session, goal: SalesGoal) -> int:
    return db.query(SalesLead).filter(SalesLead.stage == "won", SalesLead.won_at >= _utc(goal.start_date),
                                      SalesLead.won_at < _utc(goal.end_date, end=True)).count()


def week_bounds(now: datetime) -> tuple[datetime, datetime]:
    d = now.astimezone(IST).date()
    monday = d - timedelta(days=d.weekday())
    return _utc(monday), _utc(monday + timedelta(days=6), end=True)


def status(db: Session, now: datetime | None = None) -> dict:
    """The scoreboard: won / target, days left, the four steps, demos this week, referrers."""
    now = now or datetime.now(timezone.utc)
    goal = get_goal(db)
    today = now.astimezone(IST).date()
    won = won_in_goal(db, goal)
    steps = {"hot": 0, "demo": 0, "confirm": 0, "won": won}
    refs: dict[str, dict] = {}
    for r in db.query(SalesLead).filter(SalesLead.do_not_call.is_(False)).all():
        st = step_of(r.stage)
        if st in ("demo", "confirm") or (st == "hot" and r.focus):
            steps[st] += 1
        if r.referred_by:
            x = refs.setdefault(r.referred_by, {"name": r.referred_by, "referred": 0, "won": 0})
            x["referred"] += 1
            x["won"] += int(r.stage == "won")
    ws, we = week_bounds(now)
    demos_week = db.query(SalesAppointment).filter(SalesAppointment.status == "done", SalesAppointment.at >= ws,
                                                   SalesAppointment.at < we).count()
    total_days = (goal.end_date - goal.start_date).days + 1
    weeks = max(1, math.ceil(total_days / 7))
    days_left = total_days if today < goal.start_date else max(0, (goal.end_date - today).days + 1)
    return {"target": goal.target, "start_date": goal.start_date.isoformat(), "end_date": goal.end_date.isoformat(),
            "days_left": days_left, "started": today >= goal.start_date, "won": won, "steps": steps,
            "demos_this_week": demos_week, "demos_week_target": math.ceil(goal.target * 2 / weeks),
            "won_by": list(goal.won_by or []),
            "referrers": sorted(refs.values(), key=lambda x: (-x["won"], -x["referred"]))}


def queue(db: Session, now: datetime | None = None) -> list[tuple[SalesLead, SalesAppointment | None]]:
    """The Focus leads in the order to work them, each with its next planned demo (if any).
    A lead at Confirm is always in the queue, focus or not - it is closest to money."""
    now = now or datetime.now(timezone.utc)
    end_today = _utc(now.astimezone(IST).date(), end=True)
    leads = db.query(SalesLead).filter(SalesLead.do_not_call.is_(False), SalesLead.stage.notin_(("won", "lost")),
                                       (SalesLead.focus.is_(True)) | (SalesLead.stage == "pilot")).all()
    appts: dict[str, SalesAppointment] = {}
    if leads:
        for a in (db.query(SalesAppointment).filter(SalesAppointment.lead_id.in_([r.id for r in leads]),
                                                    SalesAppointment.status == "planned").order_by(SalesAppointment.at).all()):
            appts.setdefault(a.lead_id, a)

    def rank(r: SalesLead) -> tuple:
        a = appts.get(r.id)
        at = _aware(a.at) if a is not None else None
        if at is not None and at < end_today:
            p = 0
        elif r.stage == "pilot":
            p = 1
        elif step_of(r.stage) == "demo":
            p = 2
        elif is_referral(r):
            p = 3
        else:
            p = 4
        return (p, at.timestamp() if at else 9e12, -(r.score or 0))

    return [(r, appts.get(r.id)) for r in sorted(leads, key=rank)]
