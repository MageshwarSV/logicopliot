"""Add-on usage billing (23 Dec 2026): Ex-Bond ERP entries (₹ per entry) and Bond Documents pages
(3 pages a job, first save) are recorded once each, and billed only on "Usage based", from the
add-on start date, after go-live - each as its own amount in usage charges."""
from datetime import date, datetime, timezone

from app.core.billing import addon_usage, calculate_bill, default_billing_config, record_addon_use
from app.models.addon_usage import BOND_PACK, BOND_PACK_PAGES, EXBOND, AddonUsage
from tests.conftest import make_tenant

DEC = date(2026, 12, 1)


def _cfg(tid, **kw):
    c = default_billing_config(tid)
    c.billing_start_date = "2026-11-15"
    c.cargora_monthly_fee = 0.0
    for k, v in kw.items():
        setattr(c, k, v)
    return c


def _uses(db, tid):
    at = datetime(2026, 12, 10, 6, 0, tzinfo=timezone.utc)
    for i in range(3):
        assert record_addon_use(db, tenant_id=tid, kind=EXBOND, ref=f"item-{i}", at=at)
    assert record_addon_use(db, tenant_id=tid, kind=BOND_PACK, ref="job-1", quantity=BOND_PACK_PAGES, at=at)
    # a re-save / re-run never counts twice
    assert not record_addon_use(db, tenant_id=tid, kind=BOND_PACK, ref="job-1", quantity=BOND_PACK_PAGES, at=at)
    assert not record_addon_use(db, tenant_id=tid, kind=EXBOND, ref="item-0", at=at)


def test_usage_based_bills_entries_and_pages_in_usage_charges(db_session):
    t = make_tenant(db_session)
    _uses(db_session, t.id)
    assert db_session.query(AddonUsage).count() == 4
    cfg = _cfg(t.id, addon_billing="usage", addon_start_date="2026-11-15")
    got = addon_usage(db_session, cfg, DEC)
    assert got == {"exbond_entries": 3, "bond_pages": 3}
    bill = calculate_bill(cfg, 0, DEC, 0, 0, 0.0, addons=got)
    assert (bill.exbond_entries, bill.exbond_rate, bill.exbond_amount) == (3, 10.0, 30.0)
    assert (bill.bond_pages, bill.bond_page_rate, bill.bond_amount) == (3, 2.5, 7.5)
    assert bill.usage_charges == 37.5 and bill.subtotal == 37.5


def test_off_or_before_the_start_date_bills_nothing(db_session):
    t = make_tenant(db_session)
    _uses(db_session, t.id)
    assert addon_usage(db_session, _cfg(t.id), DEC) == {"exbond_entries": 0, "bond_pages": 0}
    later = _cfg(t.id, addon_billing="usage", addon_start_date="2026-12-15")
    assert addon_usage(db_session, later, DEC) == {"exbond_entries": 0, "bond_pages": 0}
    # not yet live: nothing at all, add-ons included
    cfg = _cfg(t.id, addon_billing="usage", billing_start_date=None)
    bill = calculate_bill(cfg, 0, DEC, 0, 0, 0.0, addons=addon_usage(db_session, cfg, DEC))
    assert bill.exbond_amount == 0 and bill.bond_amount == 0 and bill.usage_charges == 0


def test_a_free_rate_records_the_use_but_charges_nothing(db_session):
    t = make_tenant(db_session)
    _uses(db_session, t.id)
    cfg = _cfg(t.id, addon_billing="usage", exbond_entry_rate=0.0, bond_page_rate=0.0)
    bill = calculate_bill(cfg, 0, DEC, 0, 0, 0.0, addons=addon_usage(db_session, cfg, DEC))
    assert bill.exbond_entries == 3 and bill.exbond_amount == 0 and bill.bond_amount == 0
