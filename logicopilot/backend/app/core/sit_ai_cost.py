"""What our test server (SIT) spends at OpenAI, for Finance > Expenses only (31 Dec 2026).

SIT has an OpenAI account of its own, so its money is not in API Cost & Usage and must never be mixed into it
(cost per page, profit per customer). A second, read-only Admin key (Platform Settings) reads that account's daily
cost into sit_ai_cost_daily; app/core/expenses.py makes one expense a month of it.
"""
import logging
from datetime import date, datetime, timezone

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

MONTHS_BACK = 2          # the same months expenses.sync_ai_cost keeps up to date


def refresh(db: Session, today: date | None = None) -> dict | None:
    """Read this month and the 2 before from SIT's OpenAI account (one free call) and save each day.
    None when no SIT key is saved. Raises when OpenAI does not answer; what was saved before stays."""
    from app.core.api_cost import usd_inr_rate
    from app.core.expenses import add_months, month_days, ym
    from app.core.openai_admin import fetch_daily_costs
    from app.core.system_settings import get_openai_sit_admin_key
    from app.models.api_cost import TOTAL_PROJECT, ApiCostDaily, SitAiCostDaily

    key = get_openai_sit_admin_key(db)
    if not key:
        return None
    today = today or datetime.now(timezone.utc).date()
    start = month_days(add_months(ym(today), -MONTHS_BACK))[0]
    costs = {date.fromisoformat(d): usd for d, usd in fetch_daily_costs(key, start, today).items()}
    have = {r.usage_date: r for r in db.query(SitAiCostDaily).filter(SitAiCostDaily.usage_date >= start)}
    # the rupee rate our own cost of that day was counted with, so both rows of a month use the same one
    rates = dict(db.query(ApiCostDaily.usage_date, ApiCostDaily.usd_inr_rate).filter(
        ApiCostDaily.project_id == TOTAL_PROJECT, ApiCostDaily.usage_date >= start, ApiCostDaily.usd_inr_rate.isnot(None)))
    for day, usd in costs.items():
        row = have.get(day)
        if row is None:
            if usd <= 0:
                continue
            row = SitAiCostDaily(usage_date=day)
            db.add(row)
        rate = rates.get(day) or row.usd_inr_rate or usd_inr_rate(day, db)[0]
        row.cost_usd, row.usd_inr_rate = round(usd, 6), rate
        row.cost_inr = round(usd * rate, 4) if rate else None
    db.commit()
    return {"days": len(costs), "usd": round(sum(costs.values()), 4)}


def by_month(db: Session, from_month: str, to_month: str) -> dict[str, float]:
    """{month: rupees} of the SIT account."""
    from app.core.expenses import month_days, ym
    from app.models.api_cost import SitAiCostDaily as S

    out: dict[str, float] = {}
    for d, inr in db.query(S.usage_date, S.cost_inr).filter(
            S.usage_date >= month_days(from_month)[0], S.usage_date <= month_days(to_month)[1]):
        out[ym(d)] = out.get(ym(d), 0.0) + float(inr or 0)
    return out
