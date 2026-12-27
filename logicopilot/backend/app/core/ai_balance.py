"""What is left of the OpenAI credit (Super Admin > API Cost & Usage). OpenAI has no call that tells the balance or buys
credit, so a person types the balance once and every top-up after it; the real cost OpenAI reports (app/core/api_cost.py,
read again every hour once a balance is there) is taken off. An estimate: OpenAI reports a cost some time after the call.

Two warnings go out with the Production Support alerts: the credit lasts less than `ai_low_days`, and one day costs far
more than usual - a leaked key shows there first."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.models.api_cost import TOTAL_PROJECT, ApiCostDaily, OpenAICredit

USUAL_DAYS = 7                   # the usual day is the average of this many finished days
SPIKE_TIMES = 2                  # no limit typed: warn at this many times the usual day...
SPIKE_FROM_USD = 1.0             # ...but never for less than this


def _aware(t: datetime) -> datetime:
    return t.replace(tzinfo=timezone.utc) if t.tzinfo is None else t


def _costs(db: Session, since: date) -> dict[date, float]:
    return {r.usage_date: r.cost_usd or 0.0 for r in db.query(ApiCostDaily).filter(
        ApiCostDaily.project_id == TOTAL_PROJECT, ApiCostDaily.usage_date >= since, ApiCostDaily.status != "failed")}


def add(db: Session, kind: str, amount_usd: float, by_name: str, now: datetime | None = None) -> OpenAICredit:
    """kind balance = this is what is there now; topup = this much was added to it."""
    now = now or datetime.now(timezone.utc)
    day = now.astimezone(timezone.utc).date()
    row = OpenAICredit(kind=kind, amount_usd=amount_usd, at=now, day=day, day_spent_usd=_costs(db, day).get(day, 0.0), by_name=by_name)
    db.add(row)
    db.commit()
    return row


def in_use(db: Session) -> bool:
    return db.query(OpenAICredit.id).filter(OpenAICredit.kind == "balance").first() is not None


def status(db: Session, now: datetime | None = None) -> dict:
    from app.core.support_alerts import get_config

    now = now or datetime.now(timezone.utc)
    today = now.astimezone(timezone.utc).date()
    cfg = get_config(db)
    recent = db.query(OpenAICredit).order_by(OpenAICredit.at.desc()).limit(6).all()
    costs = _costs(db, today - timedelta(days=USUAL_DAYS))
    finished = [v for d, v in costs.items() if d < today]
    usual = sum(finished) / len(finished) if finished else None
    limit = cfg["ai_day_limit_usd"] or (max(SPIKE_TIMES * usual, SPIKE_FROM_USD) if usual is not None else None)
    out = {"left_usd": None, "days_left": None, "since": None, "usual_day_usd": usual, "today_usd": costs.get(today, 0.0),
           "low_days": cfg["ai_low_days"], "day_limit_usd": cfg["ai_day_limit_usd"], "warn_above_usd": limit, "low": False,
           "spike": limit is not None and costs.get(today, 0.0) > limit, "read_at": None,
           "entries": [{"id": r.id, "kind": r.kind, "amount_usd": r.amount_usd, "at": _aware(r.at), "by_name": r.by_name} for r in recent]}
    read = (db.query(ApiCostDaily.fetched_at).filter(ApiCostDaily.project_id == TOTAL_PROJECT, ApiCostDaily.fetched_at.isnot(None))
            .order_by(ApiCostDaily.fetched_at.desc()).first())
    out["read_at"] = _aware(read[0]) if read else None
    base = db.query(OpenAICredit).filter(OpenAICredit.kind == "balance").order_by(OpenAICredit.at.desc()).first()
    if base is None:
        return out
    added = sum(r.amount_usd for r in db.query(OpenAICredit).filter(OpenAICredit.kind == "topup", OpenAICredit.at > base.at))
    spent = sum(max(0.0, v - base.day_spent_usd) if d == base.day else v for d, v in _costs(db, base.day).items())
    left = max(0.0, base.amount_usd + added - spent)
    days = left / usual if usual else None
    out |= {"left_usd": round(left, 2), "days_left": round(days, 1) if days is not None else None, "since": _aware(base.at),
            "low": days is not None and days < cfg["ai_low_days"]}
    return out


def alerts(db: Session, now: datetime | None = None) -> list[tuple[str, str]]:
    now = now or datetime.now(timezone.utc)
    s = status(db, now)
    out = []
    if s["low"]:
        out.append((f"ai_low:{s['entries'][0]['id']}", f"OpenAI credit is low: about ${s['left_usd']:.2f} left, enough for about "
                                                       f"{s['days_left']:g} day(s). Top up before it ends, or no mail is read."))
    if s["spike"]:
        today = now.astimezone(timezone.utc).date()
        top = (db.query(ApiCostDaily).filter(ApiCostDaily.usage_date == today, ApiCostDaily.project_id != TOTAL_PROJECT)
               .order_by(ApiCostDaily.cost_usd.desc()).first())
        usual = f", a usual day is ${s['usual_day_usd']:.2f}" if s["usual_day_usd"] is not None else ""
        most = f" Most of it: project {top.project_name} (${top.cost_usd:.2f})." if top else ""
        out.append((f"ai_spend:{today.isoformat()}", f"OpenAI cost today is ${s['today_usd']:.2f}{usual}.{most} "
                                                     "If it is not your own work, switch that key off on OpenAI."))
    return out
