"""Super Admin -> API Cost & Usage, and Finance -> AI Cost (the same screen; Finance can do all of it). Reads the daily records; Retry / backfill re-collects days.
See app.core.api_cost."""
from __future__ import annotations

import re
import threading
from datetime import date, datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core import ai_balance, api_cost
from app.core.deps import get_db, require_role
from app.models.api_cost import ApiTestSpend
from app.models.user import SAAS_FINANCE, SUPER_ADMIN, User

router = APIRouter(prefix="/api-cost", tags=["api-cost"])


@router.get("/daily")
def api_cost_daily(month: str, db: Session = Depends(get_db),
                   _: User = Depends(require_role(SUPER_ADMIN, SAAS_FINANCE))) -> dict:
    if not re.fullmatch(r"\d{4}-\d{2}", month):
        raise HTTPException(status_code=400, detail="month must be YYYY-MM")
    return api_cost.daily(db, month)


@router.get("/monthly")
def api_cost_monthly(db: Session = Depends(get_db), _: User = Depends(require_role(SUPER_ADMIN, SAAS_FINANCE))) -> dict:
    return api_cost.monthly(db)


@router.get("/day/{day}")
def api_cost_day(day: date, db: Session = Depends(get_db), _: User = Depends(require_role(SUPER_ADMIN, SAAS_FINANCE))) -> dict:
    return api_cost.day_detail(db, day)


class RunBody(BaseModel):
    date_from: date
    date_to: date | None = None


@router.post("/run")
def api_cost_run(body: RunBody, user: User = Depends(require_role(SUPER_ADMIN, SAAS_FINANCE))) -> dict:
    """Retry one day or backfill a range - runs in the background; the screen refreshes."""
    end = body.date_to or body.date_from
    if end < body.date_from:
        raise HTTPException(status_code=400, detail="The start date is after the end date.")
    days = [body.date_from + timedelta(days=i) for i in range((end - body.date_from).days + 1)]
    if len(days) > api_cost.MAX_MANUAL_DAYS:
        raise HTTPException(status_code=400, detail=f"At most {api_cost.MAX_MANUAL_DAYS} days at a time.")
    threading.Thread(target=api_cost.run, args=(days, "manual", user.email), daemon=True,
                     name="api-cost-manual").start()
    return {"started": True, "days": len(days)}


class CreditBody(BaseModel):
    kind: Literal["balance", "topup"]
    amount_usd: float = Field(ge=0, le=100000)


class CreditAlertsBody(BaseModel):
    low_days: int = Field(ge=1, le=60)
    day_limit_usd: float | None = Field(None, gt=0, le=100000)      # empty = twice the usual day


@router.get("/balance")
def credit(db: Session = Depends(get_db), _: User = Depends(require_role(SUPER_ADMIN, SAAS_FINANCE))) -> dict:
    return ai_balance.status(db)


@router.post("/balance")
def credit_add(body: CreditBody, db: Session = Depends(get_db),
               user: User = Depends(require_role(SUPER_ADMIN, SAAS_FINANCE))) -> dict:
    """The balance OpenAI shows now, or a top-up just paid there. No money moves here."""
    if body.kind == "topup" and not ai_balance.in_use(db):
        raise HTTPException(status_code=409, detail="Enter the balance OpenAI shows now first.")
    if body.kind == "topup" and body.amount_usd <= 0:
        raise HTTPException(status_code=400, detail="Enter the amount you added.")
    # today's cost so far, read now: only what is spent after this moment comes off the balance
    api_cost.run([datetime.now(timezone.utc).date()], "balance", user.email)
    db.expire_all()
    ai_balance.add(db, body.kind, body.amount_usd, user.full_name or user.email)
    return ai_balance.status(db)


@router.put("/balance/alerts")
def credit_alerts(body: CreditAlertsBody, db: Session = Depends(get_db),
                  _: User = Depends(require_role(SUPER_ADMIN, SAAS_FINANCE))) -> dict:
    from app.core.support_alerts import set_config

    set_config(db, None, None, ai_credit=body.model_dump())
    return ai_balance.status(db)


class TestSpendBody(BaseModel):
    usage_date: date
    amount_usd: float = Field(gt=0, le=10000)
    note: str = Field("", max_length=255)


@router.post("/test-spend")
def test_spend_add(body: TestSpendBody, db: Session = Depends(get_db),
                   user: User = Depends(require_role(SUPER_ADMIN, SAAS_FINANCE))) -> dict:
    """OpenAI money that went on our own tests that day - left out of the cost per page. No money moves."""
    if body.usage_date > datetime.now(timezone.utc).date():
        raise HTTPException(status_code=400, detail="That day has not come yet.")
    row = ApiTestSpend(usage_date=body.usage_date, amount_usd=body.amount_usd, note=body.note.strip(),
                       by_name=user.full_name or user.email)
    db.add(row)
    db.commit()
    return {"id": row.id}


@router.delete("/test-spend/{entry_id}")
def test_spend_remove(entry_id: str, db: Session = Depends(get_db),
                      _: User = Depends(require_role(SUPER_ADMIN, SAAS_FINANCE))) -> dict:
    row = db.get(ApiTestSpend, entry_id)
    if row is None:
        raise HTTPException(status_code=404, detail="That entry is no longer there.")
    db.delete(row)
    db.commit()
    return {"removed": True}


class LiveBody(BaseModel):
    date_from: date
    date_to: date


@router.post("/live")
def api_cost_live(body: LiveBody, db: Session = Depends(get_db),
                  user: User = Depends(require_role(SUPER_ADMIN, SAAS_FINANCE))) -> dict:
    """Fetch OpenAI's real cost for these days NOW (Admin API key, same calls as the live tab),
    save them as daily records, and return them with the pages billed. No schedule needed."""
    from app.core.openai_admin import OpenAIAdminAPIError
    from app.core.system_settings import get_openai_admin_key

    if body.date_to < body.date_from:
        raise HTTPException(status_code=400, detail="The start date is after the end date.")
    if (body.date_to - body.date_from).days + 1 > api_cost.MAX_LIVE_DAYS:
        raise HTTPException(status_code=400, detail=f"At most {api_cost.MAX_LIVE_DAYS} days at a time.")
    key = get_openai_admin_key(db)
    if not key:
        raise HTTPException(status_code=409, detail="No OpenAI Admin key is saved (Platform Settings), so real cost cannot be read.")
    try:
        return api_cost.live(db, body.date_from, body.date_to, key, user.email)
    except OpenAIAdminAPIError as exc:
        raise HTTPException(status_code=502, detail=f"Could not reach OpenAI: {exc}")
