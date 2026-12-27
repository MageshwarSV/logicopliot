"""What is left of the OpenAI credit, and its two warnings (app/core/ai_balance.py)."""
from datetime import datetime, timedelta, timezone

import pytest

from app.core import ai_balance as ab, api_cost, support_alerts as sa
from app.models.api_cost import TOTAL_PROJECT, ApiCostDaily
from tests.conftest import make_tenant

NOW = datetime(2026, 12, 27, 6, 0, tzinfo=timezone.utc)
TODAY = NOW.date()


def cost(db, days_ago, usd, project=TOTAL_PROJECT, status="provisional"):
    day = TODAY - timedelta(days=days_ago)
    row = db.query(ApiCostDaily).filter_by(usage_date=day, project_id=project).first() or ApiCostDaily(usage_date=day, project_id=project)
    row.cost_usd, row.status, row.project_name, row.fetched_at = usd, status, project, NOW
    db.add(row)
    db.commit()


@pytest.fixture()
def db(db_session):
    for n in range(1, 8):
        cost(db_session, n, 4.0)
    return db_session


def test_only_what_is_spent_after_the_entry_comes_off(db):
    assert ab.status(db, NOW)["left_usd"] is None and not ab.in_use(db)
    sa.set_config(db, None, None, ai_credit={"low_days": 3, "day_limit_usd": None})
    cost(db, 0, 1.0)
    ab.add(db, "balance", 10, "S", NOW)
    assert ab.status(db, NOW)["left_usd"] == 10
    cost(db, 0, 2.5)
    s = ab.status(db, NOW)
    assert (s["left_usd"], s["days_left"], s["low"]) == (8.5, 2.1, True)
    ab.add(db, "topup", 20, "S", NOW + timedelta(minutes=5))
    s = ab.status(db, NOW)
    assert (s["left_usd"], s["low"]) == (28.5, False)
    cost(db, -1, 5.0)                                             # the next day
    assert ab.status(db, NOW + timedelta(days=1))["left_usd"] == 23.5
    ab.add(db, "balance", 3, "S", NOW + timedelta(days=1))        # corrected: starts again from there
    assert ab.status(db, NOW + timedelta(days=1))["left_usd"] == 3


def test_never_below_zero_and_a_failed_day_is_not_a_cost(db):
    cost(db, 3, 0.0, status="failed")
    assert ab.status(db, NOW)["usual_day_usd"] == 4
    ab.add(db, "balance", 1, "S", NOW)
    cost(db, 0, 9)
    assert ab.status(db, NOW)["left_usd"] == 0


def test_warnings(db):
    ab.add(db, "balance", 100, "S", NOW)
    cost(db, 0, 7.9)
    assert ab.alerts(db, NOW) == []
    cost(db, 0, 9.0)
    cost(db, 0, 8.5, project="key-7")
    (key, text), = ab.alerts(db, NOW)
    assert key == "ai_spend:2026-12-27" and "$9.00" in text and "key-7" in text
    sa.set_config(db, None, None, ai_credit={"low_days": 30, "day_limit_usd": 50})
    (key, text), = ab.alerts(db, NOW)
    assert key.startswith("ai_low:") and "$91.00" in text
    assert sa.get_config(db)["sla"] and sa.set_config(db, None, ["a@x.in"])["ai_low_days"] == 30       # other saves keep it


def test_a_new_account_is_not_warned(db_session):
    cost(db_session, 0, 30)
    assert ab.alerts(db_session, NOW) == []


def test_finished_credit_is_said_plainly(db, monkeypatch):
    from app.core import support_health

    detail = "AI unavailable - mail reading paused. Error code: 429 - {'error': {'message': 'You have no credits remaining. Add"
    monkeypatch.setattr(support_health, "components", lambda d: {"components": [{"key": "ai", "label": "AI", "status": support_health.DOWN,
                                                                               "detail": detail}], "queues": []})
    monkeypatch.setattr("app.api.v1.support._issues", lambda d: [])
    got = dict(sa.find_alerts(db, NOW))
    assert got["down:ai"].startswith("OpenAI credit is finished")


def test_api(db, client, monkeypatch):
    from app.models.user import SUPER_ADMIN, TENANT_ADMIN
    from tests.conftest import login, make_user

    monkeypatch.setattr(api_cost, "run", lambda *a, **k: {})
    make_user(db, email="root@example.com", role=SUPER_ADMIN)
    make_user(db, email="other@example.com", role=TENANT_ADMIN, tenant=make_tenant(db))
    login(client, "root@example.com")
    url = "/api/v1/api-cost/balance"
    assert client.post(url, json={"kind": "topup", "amount_usd": 5}).status_code == 409
    assert client.post(url, json={"kind": "balance", "amount_usd": -1}).status_code == 422
    assert client.post(url, json={"kind": "balance", "amount_usd": 10}).json()["left_usd"] == 10
    assert client.post(url, json={"kind": "topup", "amount_usd": 5}).json()["left_usd"] == 15
    got = client.put(url + "/alerts", json={"low_days": 5, "day_limit_usd": None}).json()
    assert got["low_days"] == 5 and got["warn_above_usd"] == 8
    login(client, "other@example.com")
    assert client.get(url).status_code == 403


def test_cost_is_read_every_hour_only_with_a_balance(db, monkeypatch):
    runs, claimed = [], set()
    monkeypatch.setattr(api_cost, "run", lambda days, kind, by=None: runs.append((kind, len(days))))
    monkeypatch.setattr(api_cost, "_claim", lambda k: not (k in claimed or claimed.add(k)))
    use = [False]
    monkeypatch.setattr(api_cost, "_balance_in_use", lambda: use[0])
    early = datetime(2026, 12, 27, 1, 0, tzinfo=timezone.utc)
    assert api_cost.tick(early) is None
    use[0] = True
    assert api_cost.tick(early + timedelta(minutes=1)) is None
    assert api_cost.tick(early + timedelta(hours=1)) == "balance" and runs == [("balance", 2)]
