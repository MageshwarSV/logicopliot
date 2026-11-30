"""Platform plans (30 Nov 2026): Monthly 8,999 / Quarterly 7,499 / Semi-Annually 6,999 / Annually
4,999 a month. A longer plan bills fee x months on the cycle's first month; the other months
carry 0 and the invoice says they are covered. A customer's negotiated monthly price (4S,
4,999 on the monthly plan) is billed as before."""
import uuid
from datetime import date, datetime, timezone
from types import SimpleNamespace

from app.core import billing
from app.core.tax_invoice import printable
from app.models.tenant_billing_config import TenantBillingConfig
from app.models.user import SUPER_ADMIN
from tests.conftest import login, make_tenant, make_user


def _cfg(plan, fee, start=None, created=date(2026, 10, 3)):
    c = TenantBillingConfig(tenant_id="t")
    c.platform_plan, c.cargora_monthly_fee, c.billing_start_date = plan, fee, start
    c.created_at = datetime(created.year, created.month, created.day, tzinfo=timezone.utc)
    return c


def test_plan_list_matches_the_price_sheet():
    plans = {p["key"]: p for p in billing.platform_plans_list()}
    assert [(p["monthly_price"], p["billed_amount"]) for p in plans.values()] == [
        (8999, 8999), (7499, 22497), (6999, 41994), (4999, 59988)]
    assert plans["quarterly"]["discount_percent"] == 16.67 and plans["annual"]["discount_percent"] == 44.45


def test_monthly_negotiated_price_bills_as_before_with_go_live_proration():
    c = _cfg("monthly", 4999.0, start="2026-10-15")                     # 4S
    assert billing._platform_fee(c, date(2026, 9, 1))[0] == 0
    oct_ = billing._platform_fee(c, date(2026, 10, 1))
    assert oct_[:3] == (round(4999 * 17 / 31, 2), 17, 31)
    assert billing._platform_fee(c, date(2026, 11, 1))[0] == 4999.0


def test_quarterly_bills_three_months_in_one_go_from_go_live():
    c = _cfg("quarterly", 7499.0, start="2026-12-10")
    assert billing._platform_fee(c, date(2026, 11, 1))[0] == 0              # before go-live
    fee, _b, _m, plan, start, end = billing._platform_fee(c, date(2026, 12, 1))
    assert (fee, plan, start, end) == (22497.0, "quarterly", date(2026, 12, 1), date(2027, 2, 28))
    for m in (date(2027, 1, 1), date(2027, 2, 1)):                       # covered
        f, *_rest, s, e = billing._platform_fee(c, m)
        assert f == 0 and (s, e) == (date(2026, 12, 1), date(2027, 2, 28))
    assert billing._platform_fee(c, date(2027, 3, 1))[0] == 22497.0       # renewal


def test_annual_without_go_live_counts_from_when_pricing_was_saved():
    c = _cfg("annual", 4999.0, created=date(2026, 11, 20))
    assert billing._platform_fee(c, date(2026, 11, 1))[0] == 59988.0
    assert billing._platform_fee(c, date(2027, 6, 1))[0] == 0
    assert billing._platform_fee(c, date(2027, 11, 1))[0] == 59988.0


def test_invoice_line_names_the_plan_and_the_months():
    settings = SimpleNamespace(sac_platform="998315", sac_usage="998313", terms=None, notes=None, bank_details=None)
    base = dict(seller={"state_code": "33"}, buyer={"state_code": "33"}, tax_mode="cgst_sgst", gst_percent=18,
                period_start="2027-01-01", period_end="2027-01-31", platform_fee_billed_days=31,
                platform_fee_month_days=31, tier1_pages=0, tier1_rate=2.5, tier1_amount=0, tier2_pages=0,
                tier2_rate=2, tier2_amount=0, not_required_pages=0, not_required_rate=1, not_required_amount=0,
                cgst_amount=0, sgst_amount=0, igst_amount=0, invoice_number="INV/2026-27/0009",
                invoice_date="2027-02-01", due_date="2027-02-01", created_at=None, subtotal=0, gst_amount=0,
                total_amount=0, status="unpaid", paid_at=None, platform_plan="quarterly",
                platform_cycle_start="2026-12-01", platform_cycle_end="2027-02-28")
    first = printable(SimpleNamespace(**{**base, "platform_fee": 22497.0}), None, settings)
    assert first["lines"][0]["description"] == "Cargora platform fee – Quarterly plan (December 2026 – February 2027)"
    covered = printable(SimpleNamespace(**{**base, "platform_fee": 0.0}), None, settings)
    assert "covered by the Quarterly plan (December 2026 – February 2027)" in covered["lines"][0]["description"]


def test_pricing_api_saves_a_plan_and_refuses_an_unknown_one(client, db_session):
    t = make_tenant(db_session, name=f"P-{uuid.uuid4().hex[:5]}")
    sa = make_user(db_session, role=SUPER_ADMIN, email=f"sa-{uuid.uuid4().hex[:6]}@example.com")
    assert login(client, sa.email).status_code == 200
    url = f"/api/v1/tenants/{t.id}/billing-config"
    got = client.get(url).json()
    assert got["platform_plan"] == "monthly" and got["cargora_monthly_fee"] == 8999 and len(got["platform_plans"]) == 4
    r = client.put(url, json={"platform_plan": "semi_annual", "cargora_monthly_fee": 6999})
    assert r.status_code == 200 and r.json()["platform_plan"] == "semi_annual"
    assert r.json()["plan_start_date"] == date.today().replace(day=1).isoformat()   # set on change
    assert client.put(url, json={"platform_plan": "triennial"}).status_code == 400


def test_special_price_holds_to_its_month_then_the_standard_price():
    c = _cfg("monthly", 4999.0, start="2026-10-15")                     # 4S: 3 more months at 4,999
    c.special_price_until = "2027-02-28"
    assert billing._platform_fee(c, date(2026, 12, 1))[0] == 4999.0
    assert billing._platform_fee(c, date(2027, 2, 1))[0] == 4999.0
    assert billing._platform_fee(c, date(2027, 3, 1))[0] == 8999.0      # standard Monthly from March
    c.platform_plan, c.plan_start_date = "annual", "2027-03-01"          # moved to the yearly plan in March
    assert billing._platform_fee(c, date(2027, 3, 1))[0] == round(4999 * 12, 2)
    assert billing._platform_fee(c, date(2027, 4, 1))[0] == 0


def test_special_price_until_is_saved_validated_and_cleared(client, db_session):
    t = make_tenant(db_session, name=f"S-{uuid.uuid4().hex[:5]}")
    sa = make_user(db_session, role=SUPER_ADMIN, email=f"sa-{uuid.uuid4().hex[:6]}@example.com")
    assert login(client, sa.email).status_code == 200
    url = f"/api/v1/tenants/{t.id}/billing-config"
    assert client.put(url, json={"cargora_monthly_fee": 4999, "special_price_until": "2027-02-28"}).json()["special_price_until"] == "2027-02-28"
    assert client.put(url, json={"special_price_until": "28-02-2027"}).status_code == 400
    assert client.put(url, json={"special_price_until": ""}).json()["special_price_until"] is None
