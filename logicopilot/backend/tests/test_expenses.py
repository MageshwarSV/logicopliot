"""Finance > Expenses (16 Dec 2026): entry + bill, repeating, the AI cost added by itself, salaries, P&L,
profit per customer, the Excel - SaaS Finance and Super Admin only."""
from datetime import date

from app.core import expenses as ex
from app.models.api_cost import TOTAL_PROJECT, ApiCostDaily, ApiCostDailyCustomer, ApiTestSpend
from app.models.expense import Expense, ExpenseCategory, RecurringExpense
from app.models.invoice import Invoice
from app.models.user import SAAS_FINANCE, TENANT_ADMIN
from tests.conftest import login, make_tenant, make_user

H = {"X-Requested-With": "XMLHttpRequest"}


def _finance(client, db_session, email="fin@x.com"):
    u = make_user(db_session, role=SAAS_FINANCE, email=email)
    assert login(client, u.email).status_code == 200


def _cat(db_session, name):
    ex.ensure_categories(db_session)
    return db_session.query(ExpenseCategory).filter(ExpenseCategory.name == name).one()


def test_only_finance_sees_expenses(client, db_session):
    t = make_tenant(db_session, name="4S")
    ta = make_user(db_session, role=TENANT_ADMIN, tenant=t, email="ta-ex@x.com")
    assert login(client, ta.email).status_code == 200
    assert client.get("/api/v1/expenses").status_code == 403
    assert client.get("/api/v1/expenses/staff/list").status_code == 403


def test_add_an_expense_with_its_bill_and_list_it(client, db_session, tmp_path, monkeypatch):
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "uploads_dir", str(tmp_path))
    _finance(client, db_session)
    cats = client.get("/api/v1/expenses/categories/list").json()
    assert {"Salary", "Page Processing Cost", "Servers & cloud", "Office rent"} <= {c["name"] for c in cats}
    rent = next(c for c in cats if c["name"] == "Office rent")
    r = client.post("/api/v1/expenses", headers=H, json={"paid_on": date.today().isoformat(), "category_id": rent["id"],
                                                          "payee": "Landlord", "amount": 20000, "gst_amount": 3600})
    assert r.status_code == 201
    eid = r.json()["id"]
    bad = client.post(f"/api/v1/expenses/{eid}/bill", headers=H, files={"file": ("x.txt", b"hello", "text/plain")})
    assert bad.status_code == 422
    ok = client.post(f"/api/v1/expenses/{eid}/bill", headers=H, files={"file": ("rent.pdf", b"%PDF-1.4 x", "application/pdf")})
    assert ok.status_code == 200 and client.get(f"/api/v1/expenses/{eid}/bill").content.startswith(b"%PDF")
    got = client.get("/api/v1/expenses").json()
    assert got["summary"]["spent"] == 20000 and got["summary"]["gst"] == 3600
    row = got["rows"][0]
    assert (row["category"], row["total"], row["has_bill"]) == ("Office rent", 23600, True)
    salary = next(c for c in cats if c["name"] == "Salary")
    assert client.post("/api/v1/expenses", headers=H, json={"paid_on": date.today().isoformat(),
                                                            "category_id": salary["id"], "amount": 1}).status_code == 400


def test_repeating_expense_is_added_once_a_month_as_pending(db_session):
    servers = _cat(db_session, "Servers & cloud")
    db_session.add(RecurringExpense(category_id=servers.id, payee="Hosting", amount=5000, gst_amount=900, day_of_month=5,
                                    start_month="2026-10"))
    db_session.commit()
    assert ex.sync_recurring(db_session, today=date(2026, 12, 4)) == 2            # Oct, Nov - Dec not due before the 5th
    assert ex.sync_recurring(db_session, today=date(2026, 12, 5)) == 1            # Dec
    assert ex.sync_recurring(db_session, today=date(2026, 12, 20)) == 0           # never twice
    rows = db_session.query(Expense).filter(Expense.source == "recurring").all()
    assert sorted(r.month for r in rows) == ["2026-10", "2026-11", "2026-12"] and {r.status for r in rows} == {"pending"}
    assert ex._spent(db_session, "2026-10", "2026-12")[0] == {}                   # pending is not spent


def test_a_repeating_expense_can_be_every_3_months(client, db_session):
    _finance(client, db_session, "fin-q@x.com")
    servers = _cat(db_session, "Servers & cloud")
    body = {"category_id": servers.id, "payee": "SquareBrothers", "amount": 5757, "gst_amount": 1036.26,
            "day_of_month": 22, "start_month": "2027-02", "every_months": 3}
    assert client.post("/api/v1/expenses/recurring/list", headers=H, json=body | {"every_months": 2}).status_code == 400
    rid = client.post("/api/v1/expenses/recurring/list", headers=H, json=body).json()["id"]
    months = lambda: sorted(m for (m,) in db_session.query(Expense.month).filter(Expense.recurring_id == rid,
                                                                                Expense.month >= "2027-01"))
    ex.sync_recurring(db_session, today=date(2027, 2, 21))
    assert months() == []                                                         # not due yet
    ex.sync_recurring(db_session, today=date(2027, 8, 21))
    assert months() == ["2027-02", "2027-05"]
    ex.sync_recurring(db_session, today=date(2027, 8, 22))
    assert months() == ["2027-02", "2027-05", "2027-08"]
    assert client.get("/api/v1/expenses/recurring/list").json()[0]["every_months"] == 3
    # the plan changes to 1 year with the next payment (Nov 2027): the next one after it is Nov 2028
    assert client.get("/api/v1/expenses/recurring/list").json()[0]["next_month"] == "2027-11"
    url, year = f"/api/v1/expenses/recurring/list/{rid}", body | {"every_months": 12, "amount": 20000}
    assert client.patch(url, headers=H, json=year | {"start_month": "2027-08"}).status_code == 400    # added already
    assert client.patch(url, headers=H, json=year | {"start_month": "2027-11"}).status_code == 200
    db_session.expire_all()
    ex.sync_recurring(db_session, today=date(2028, 11, 21))
    assert months() == ["2027-02", "2027-05", "2027-08", "2027-11"]
    ex.sync_recurring(db_session, today=date(2028, 11, 22))
    assert months()[-1] == "2028-11"


def test_payment_reminders_and_laptops(client, db_session):
    _finance(client, db_session, "fin-due@x.com")
    cat = _cat(db_session, "Servers & cloud").id
    today = date.today()
    this, nxt = ex.ym(today), ex.add_months(ex.ym(today), 1)
    add = lambda **b: client.post("/api/v1/expenses/recurring/list", headers=H, json={
        "category_id": cat, "amount": 1000, "gst_amount": 180, "day_of_month": today.day, "start_month": this} | b).json()["id"]
    emi = add(payee="Laptop A", is_laptop=True, person=" Divya ", payments_left=2)
    add(payee="Laptop B", is_laptop=True, amount=0, gst_amount=0)                 # spare and paid for: no reminder
    get = lambda: client.get("/api/v1/expenses/due/list").json()
    rows = get()["rows"]
    assert [(r["payee"], r["month"], r["when"]) for r in rows] == [("Laptop A", this, "today"), ("Laptop A", nxt, rows[1]["when"])]
    assert get()["people"] == ["Divya"] and rows[0]["total"] == 1180
    pay = lambda m: client.post("/api/v1/expenses/due/made", headers=H, json={
        "recurring_id": emi, "month": m, "paid_on": today.isoformat(), "amount": 1000, "gst_amount": 180}).status_code
    assert pay(ex.add_months(this, 5)) == 400                                     # not the next one
    assert pay(this) == 200 and pay(this) == 400                                  # never twice
    assert pay(nxt) == 200 and get()["rows"] == []                                # paid early; the 2nd was the last
    ex.sync_recurring(db_session, today=date(today.year + 1, 12, 31))
    assert db_session.query(Expense).filter_by(recurring_id=emi).count() == 2
    got = {r["payee"]: r for r in client.get("/api/v1/expenses/recurring/list").json()}
    assert (got["Laptop A"]["person"], got["Laptop A"]["payments_left"], got["Laptop A"]["next_due"]) == ("Divya", 0, None)
    assert got["Laptop B"]["person"] == ""


def test_what_is_late_due_this_week_and_later(db_session):
    cat = _cat(db_session, "Servers & cloud").id
    for name, day, start in (("late", 5, "2026-12"), ("today", 10, "2026-12"), ("week", 17, "2026-12"), ("month", 25, "2026-12"), ("later", 5, "2027-02")):
        db_session.add(RecurringExpense(category_id=cat, payee=name, amount=1, day_of_month=day, start_month=start, every_months=12))
    db_session.commit()
    now = date(2026, 12, 10)
    ex.sync_recurring(db_session, now)
    rows = {r["payee"]: r["when"] for r in ex.payments_due(db_session, now) if r["due"] < "2027-06"}
    assert rows == {"late": "overdue", "today": "today", "week": "week", "month": "month", "later": "later"}


def test_ai_cost_is_added_by_itself_each_month(db_session):
    db_session.add_all([ApiCostDaily(usage_date=date(2026, 11, 3), project_id=TOTAL_PROJECT, cost_usd=10, cost_inr=850),
                        ApiCostDaily(usage_date=date(2026, 11, 4), project_id=TOTAL_PROJECT, cost_usd=2, usd_inr_rate=85),
                        ApiCostDaily(usage_date=date(2026, 12, 1), project_id=TOTAL_PROJECT, cost_usd=1, cost_inr=90)])
    db_session.commit()
    ex.sync_ai_cost(db_session, today=date(2026, 12, 2))
    ex.sync_ai_cost(db_session, today=date(2026, 12, 2))
    ai = {e.month: e for e in db_session.query(Expense).filter(Expense.source == "ai")}
    assert set(ai) == {"2026-11", "2026-12"} and ai["2026-11"].amount == 1020 and ai["2026-12"].amount == 90
    assert ai["2026-11"].paid_on == date(2026, 11, 30) and ai["2026-11"].status == "paid"


def test_ai_cost_is_counted_once_and_our_tests_are_no_customers_cost(db_session):
    day = date(2026, 11, 3)
    t = make_tenant(db_session, "4S Logistics")
    db_session.add_all([ApiCostDaily(usage_date=day, project_id=TOTAL_PROJECT, cost_usd=10, cost_inr=900, usd_inr_rate=90),
                        ApiCostDaily(usage_date=day, project_id="a", cost_usd=6, cost_inr=540, usd_inr_rate=90),
                        ApiCostDaily(usage_date=day, project_id="b", cost_usd=4, cost_inr=360, usd_inr_rate=90),
                        ApiCostDailyCustomer(usage_date=day, tenant_id=t.id, pages_billed=30)])
    db_session.commit()
    assert ex.ai_cost_by_month(db_session, "2026-11", "2026-11") == {"2026-11": 900}
    assert ex.customer_profit(db_session, "2026-11", "2026-11")[0]["ai_cost"] == 900
    db_session.add(ApiTestSpend(usage_date=day, amount_usd=4, note="test", by_name="x"))
    db_session.commit()
    assert ex.ai_cost_by_month(db_session, "2026-11", "2026-11") == {"2026-11": 900}      # still paid to OpenAI
    assert ex.customer_profit(db_session, "2026-11", "2026-11")[0]["ai_cost"] == 540


def test_sit_cost_is_an_expense_of_its_own_and_no_customers_cost(client, db_session, monkeypatch):
    from app.core import openai_admin, sit_ai_cost, system_settings
    from app.models.api_cost import SitAiCostDaily

    today, day = date(2026, 11, 20), date(2026, 11, 3)
    t = make_tenant(db_session, "4S Logistics")
    db_session.add_all([ApiCostDaily(usage_date=day, project_id=TOTAL_PROJECT, cost_usd=10, cost_inr=900, usd_inr_rate=90),
                        ApiCostDailyCustomer(usage_date=day, tenant_id=t.id, pages_billed=30)])
    db_session.commit()
    ex.ensure_categories(db_session)
    ex.sync_ai_cost(db_session, today)
    assert db_session.query(ExpenseCategory).filter_by(kind="ai_sit").count() == 0        # no key: nothing new
    assert sit_ai_cost.refresh(db_session, today) is None

    monkeypatch.setattr(system_settings, "get_openai_sit_admin_key", lambda db: "k")
    cost = {"2026-11-03": 2.0, "2026-11-04": 0.0}
    monkeypatch.setattr(openai_admin, "fetch_daily_costs", lambda k, a, b: dict(cost))
    sit_ai_cost.refresh(db_session, today)
    ex.sync_ai_cost(db_session, today)
    cost["2026-11-03"] = 3.0                                                              # read again: corrected, not added
    sit_ai_cost.refresh(db_session, today)
    ex.sync_ai_cost(db_session, today)
    assert db_session.query(SitAiCostDaily).count() == 1
    names = dict(db_session.query(ExpenseCategory.id, ExpenseCategory.name))
    assert sorted((names[e.category_id], e.amount) for e in db_session.query(Expense)) == [
        ("Page Processing Cost", 900), ("R&D AI Cost", 270)]
    assert ex.customer_profit(db_session, "2026-11", "2026-11")[0]["ai_cost"] == 900
    _finance(client, db_session, "fin-sit@x.com")
    sit = db_session.query(Expense).filter_by(source="ai_sit").one()
    assert client.delete(f"/api/v1/expenses/{sit.id}", headers=H).status_code == 400


def test_the_production_key_is_refused_as_the_sit_key(db_session, monkeypatch):
    import pytest

    from app.core import openai_admin, system_settings as ss

    monkeypatch.setattr(ss, "_verify_openai_admin_key", lambda k: None)
    monkeypatch.setattr(ss, "get_openai_admin_key", lambda db: "prod-key")
    monkeypatch.setattr(openai_admin, "fetch_projects", lambda k: {"p2": "x"} if k == "sit-key" else {"p1": "y"})
    for same in ("prod-key", "another-key-of-production"):
        with pytest.raises(ss.InvalidOpenAIAdminKey):
            ss.set_openai_sit_admin_key(db_session, same)
    ss.set_openai_sit_admin_key(db_session, "sit-key")
    assert ss.get_openai_sit_admin_key(db_session) == "sit-key"
    ss.clear_openai_sit_admin_key(db_session)
    assert ss.get_openai_sit_admin_key(db_session) is None


def test_salary_month_with_deductions_and_the_pnl(client, db_session):
    _finance(client, db_session, "fin2@x.com")
    s = client.post("/api/v1/expenses/staff/list", headers=H, json={"name": "Divya", "role_title": "Developer",
                                                                    "monthly_gross": 50000}).json()["id"]
    bad = client.post(f"/api/v1/expenses/staff/list/{s}/salary", headers=H,
                      json={"month": "2026-11", "gross": 1000, "pf": 2000, "paid_on": "2026-11-30"})
    assert bad.status_code == 400
    r = client.post(f"/api/v1/expenses/staff/list/{s}/salary", headers=H,
                    json={"month": "2026-11", "gross": 50000, "pf": 1800, "tds": 2000, "pt": 200, "paid_on": "2026-11-30"})
    assert r.json()["net"] == 46000
    client.post(f"/api/v1/expenses/staff/list/{s}/salary", headers=H,      # corrected, not added twice
                json={"month": "2026-11", "gross": 52000, "pf": 1800, "paid_on": "2026-11-30"})
    st = client.get("/api/v1/expenses/staff/list", params={"month": "2026-11"}).json()
    assert st["summary"]["paid"] == 1 and st["rows"][0]["salary"]["gross"] == 52000 and st["rows"][0]["salary"]["net"] == 50200

    t = make_tenant(db_session, name="4S Logistics")
    db_session.add(Invoice(tenant_id=t.id, invoice_number="CG-1", period_start="2026-11-01", period_end="2026-11-30",
                           platform_fee=50000, platform_fee_billed_days=30, platform_fee_month_days=30, total_jobs=1,
                           total_pages=10, tier1_rate=1, tier1_pages=10, tier1_amount=30000, tier2_rate=0, tier2_pages=0,
                           tier2_amount=0, usage_charges=30000, subtotal=80000, gst_percent=18, gst_amount=14400,
                           total_amount=94400, status="paid", paid_at="2026-11-20T10:00:00"))
    db_session.add_all([ApiCostDaily(usage_date=date(2026, 11, 3), project_id=TOTAL_PROJECT, cost_usd=10, cost_inr=900),
                        ApiCostDailyCustomer(usage_date=date(2026, 11, 3), tenant_id=t.id, pages_billed=30),
                        ApiCostDailyCustomer(usage_date=date(2026, 11, 3), tenant_id="other", pages_billed=60)])
    db_session.commit()
    rep = client.get("/api/v1/expenses/report/pnl", params={"from_month": "2026-11", "to_month": "2026-11"}).json()
    nov = rep["months"][0]
    # spent = the salary + November's AI cost, added by itself (only while it is in the last 3 months)
    ai = 900 if ex.add_months(ex.ym(date.today()), -2) <= "2026-11" else 0
    assert (nov["invoiced"], nov["collected"], nov["spent"]) == (80000, 94400, 52000 + ai)
    assert nov["profit"] == 28000 - ai
    assert (nov["invoiced_usage"], nov["invoiced_other"], nov["income_manual"]) == (80000, 0, 0)
    # the Overview's income split and entries per expense type
    assert (rep["totals"]["invoiced_usage"], rep["totals"]["invoiced_other"]) == (80000, 0)
    sal = next(c for c in rep["categories"] if c["amount"] == 52000)
    assert sal["count"] == 1 and rep["totals"]["usage_live"] == 0     # November is not this month
    four = next(c for c in rep["customers"] if c["name"] == "4S Logistics")
    assert (four["invoiced"], four["ai_cost"], four["profit"]) == (80000, 300, 79700)       # 30 of 90 pages of 900
    x = client.get("/api/v1/expenses/report/export", params={"from_month": "2026-11", "to_month": "2026-11"})
    assert x.status_code == 200 and x.content[:2] == b"PK"


def test_runway_from_the_bank_balance(client, db_session):
    _finance(client, db_session, "fin3@x.com")
    rent = _cat(db_session, "Office rent")
    today = date.today()
    for k in (1, 2, 3):
        m = ex.add_months(ex.ym(today), -k)
        db_session.add(Expense(paid_on=ex.month_days(m)[0], category_id=rent.id, amount=30000, total=30000, month=m))
    db_session.commit()
    assert client.put("/api/v1/expenses/report/cash", headers=H, json={"amount": 300000, "as_of": today.isoformat()}).status_code == 200
    rep = client.get("/api/v1/expenses/report/pnl").json()
    assert rep["runway"]["monthly_burn"] == 30000 and rep["runway"]["months"] == 10.0


def test_this_months_usage_shows_before_the_invoice(client, db_session, monkeypatch):
    _finance(client, db_session, "fin4@x.com")
    from types import SimpleNamespace
    import app.core.finance_aggregation as fa
    monkeypatch.setattr(fa, "summarize_all_tenants", lambda db, m: [SimpleNamespace(subtotal=12500.5, is_finalized=False)])
    now = ex.ym(date.today())
    rep = client.get("/api/v1/expenses/report/pnl", params={"from_month": now, "to_month": now}).json()
    assert rep["totals"]["usage_live"] == 12500.5 and rep["totals"]["invoiced"] == 0


def test_one_off_income_counts_as_income_on_the_day_received(client, db_session):
    _finance(client, db_session, "fin5@x.com")
    bad = client.post("/api/v1/expenses/income/list", headers=H, json={"received_on": "2026-10-05", "customer": "", "amount": 100})
    assert bad.status_code == 422
    r = client.post("/api/v1/expenses/income/list", headers=H, json={
        "received_on": "2026-10-05", "customer": "ABC Traders", "description": "One-time data clean-up",
        "amount": 20000, "gst_amount": 3600, "payment_mode": "upi"})
    assert r.status_code == 201
    iid = r.json()["id"]
    lst = client.get("/api/v1/expenses/income/list", params={"from_month": "2026-10", "to_month": "2026-10"}).json()
    assert lst["summary"] == {"count": 1, "amount": 20000, "gst": 3600, "total": 23600}
    assert lst["rows"][0]["customer"] == "ABC Traders"
    rep = client.get("/api/v1/expenses/report/pnl", params={"from_month": "2026-10", "to_month": "2026-10"}).json()
    assert rep["totals"]["income_manual"] == 20000 and rep["totals"]["invoiced"] == 20000 and rep["totals"]["collected"] == 23600
    assert rep["months"][0]["profit"] == 20000
    m = rep["months"][0]                                        # the monthly Profit & Loss shows the same split
    assert (m["invoiced_usage"], m["invoiced_other"], m["income_manual"]) == (0, 0, 20000)
    assert client.patch(f"/api/v1/expenses/income/list/{iid}", headers=H, json={
        "received_on": "2026-11-02", "customer": "ABC Traders", "amount": 15000}).status_code == 200
    oct_ = client.get("/api/v1/expenses/report/pnl", params={"from_month": "2026-10", "to_month": "2026-10"}).json()
    assert oct_["totals"]["income_manual"] == 0                                         # moved to November
    x = client.get("/api/v1/expenses/report/export", params={"from_month": "2026-11", "to_month": "2026-11"})
    assert x.status_code == 200
    assert client.delete(f"/api/v1/expenses/income/list/{iid}", headers=H).status_code == 200
    assert client.get("/api/v1/expenses/income/list", params={"from_month": "2026-11", "to_month": "2026-11"}).json()["rows"] == []


def test_only_finance_adds_income(client, db_session):
    u = make_user(db_session, role=TENANT_ADMIN, tenant=make_tenant(db_session, name="4S"), email="ta-inc@x.com")
    assert login(client, u.email).status_code == 200
    r = client.post("/api/v1/expenses/income/list", headers=H, json={"received_on": "2026-10-05", "customer": "X", "amount": 1})
    assert r.status_code == 403


def test_the_list_is_added_up_by_category(client, db_session):
    """The page shows one line per category; a click asks for that category's own expenses."""
    _finance(client, db_session, "fincat@x.com")
    rent, travel = _cat(db_session, "Office rent"), _cat(db_session, "Travel")
    d = date(2026, 10, 5)
    for c, a, g, st in ((rent, 1000, 180, "paid"), (travel, 200, 0, "paid"), (travel, 300.5, 0, "paid"), (travel, 50, 9, "pending")):
        db_session.add(Expense(paid_on=d, category_id=c.id, amount=a, gst_amount=g, total=a + g, month="2026-10", status=st))
    db_session.commit()
    p = {"from_month": "2026-10", "to_month": "2026-10"}
    got = client.get("/api/v1/expenses", params=p).json()
    assert [(g["name"], g["count"], g["amount"], g["gst"], g["pending"], g["pending_amount"]) for g in got["categories"]] == [
        ("Office rent", 1, 1000, 180, 0, 0), ("Travel", 2, 500.5, 0, 1, 59)]
    assert sum(g["amount"] for g in got["categories"]) == got["summary"]["spent"]
    one = client.get("/api/v1/expenses", params={**p, "category_id": travel.id}).json()
    assert one["total"] == 3 and one["summary"]["spent"] == 500.5 and len(one["categories"]) == 2
