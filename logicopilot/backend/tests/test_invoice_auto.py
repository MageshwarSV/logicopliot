"""Invoice mails that go by themselves: raised and mailed after the month, a receipt after "paid", each once,
only from the moment it is switched on - and the billing month's turn, without a gap or an overlap."""
from datetime import date, datetime, timedelta, timezone

import pytest

from app.core import billing, invoice_auto as ia, invoice_email as ie
from app.models.invoice import Invoice
from app.models.invoice_settings import SINGLETON_ID, InvoiceSettings
from app.models.manual_invoice import ManualInvoice
from app.models.tenant_billing_config import TenantBillingConfig
from app.models.user import SAAS_FINANCE, SUPER_ADMIN
from tests.conftest import login, make_tenant, make_user

IST = billing.IST


def test_months_meet_exactly_and_turn_at_india_midnight_from_the_cutover():
    months = [date(2026, 11, 1), date(2026, 12, 1), date(2027, 1, 1), date(2027, 2, 1), date(2027, 3, 1)]
    for a, b in zip(months, months[1:]):
        assert billing._month_bounds(a)[1] == billing._month_bounds(b)[0]
    assert billing._month_bounds(date(2027, 2, 1))[0] == datetime(2027, 2, 1, tzinfo=IST)
    assert billing._month_bounds(date(2026, 12, 1))[1] == datetime(2027, 1, 1, tzinfo=timezone.utc)
    assert billing.billing_today(datetime(2027, 2, 1, 0, 29, tzinfo=IST)) == date(2027, 1, 31)
    assert billing.billing_today(datetime(2027, 2, 1, 0, 30, tzinfo=IST)) == date(2027, 2, 1)
    assert billing.billing_today(datetime(2027, 1, 1, 0, 30, tzinfo=IST)) == date(2026, 12, 31)


@pytest.fixture
def world(client, db_session, monkeypatch):
    ia._next_try.clear(); ia._went.clear()
    t = make_tenant(db_session, name="Acme")
    t.billing_email, t.billing_email_cc = "ap@acme.in", "cfo@acme.in"
    now = datetime.now(timezone.utc)
    s = InvoiceSettings(id=SINGLETON_ID, seller_name="AXIORA LABS", email_cc="accounts@axioralabs.ai",
                        email_from="sales@axioralabs.ai", due_rule="next_month_first",
                        auto_invoice_since=(now - timedelta(days=1)).isoformat(timespec="seconds"),
                        auto_receipt_since=(now - timedelta(days=1)).isoformat(timespec="seconds"))
    db_session.add(s)
    db_session.commit()
    make_user(db_session, role=SUPER_ADMIN, email="root@x.com")
    make_user(db_session, role=SAAS_FINANCE, email="fin@x.com")
    login(client, "fin@x.com")
    sent = []
    monkeypatch.setattr(ie, "mail_configured", lambda: True)
    monkeypatch.setattr(ie, "render_pdf", lambda *a: b"%PDF invoice")
    monkeypatch.setattr(ie, "html_pdf", lambda page: page.encode())
    monkeypatch.setattr(ie, "deliver", lambda *a, **k: sent.append(a))
    return t, s, sent, now


def _manual(db, t, **kw):
    inv = ManualInvoice(**{**dict(tenant_id=t.id, status="issued", invoice_number="INV/2026-27/0009", invoice_date="2026-12-01",
                                  due_date="2027-01-01", period_label="Setup", lines=[], gst_percent=18,
                                  subtotal=100, gst_amount=18, total_amount=118), **kw})
    db.add(inv)
    db.commit()
    return inv


def test_the_month_before_is_raised_and_mailed_once(db_session, world, monkeypatch):
    t, s, sent, _ = world
    this = datetime.now(timezone.utc).date().replace(day=1)
    before = (this - timedelta(days=1)).replace(day=1)
    c = TenantBillingConfig(tenant_id=t.id, billing_start_date=before.isoformat())
    c.created_at = datetime(before.year, before.month, 1, tzinfo=timezone.utc)
    db_session.add(c)
    db_session.commit()
    monkeypatch.setattr(billing, "billing_today", lambda now=None: this.replace(day=2))
    assert ia.run_once(db_session) == 1 and ia.run_once(db_session) == 0
    inv = db_session.query(Invoice).filter(Invoice.tenant_id == t.id).one()
    assert inv.period_start == before.isoformat() and inv.emailed_at and inv.emailed_to.startswith("ap@acme.in")
    _sender, to, cc, subject, _body, pdf, _name = sent[0]
    assert to == ["ap@acme.in"] and cc == ["cfo@acme.in", "accounts@axioralabs.ai"]
    assert inv.invoice_number in subject and pdf == b"%PDF invoice"


def test_on_new_years_day_it_is_raised_but_mailed_on_the_second(db_session, world, monkeypatch):
    t, s, sent, _ = world
    c = TenantBillingConfig(tenant_id=t.id, billing_start_date="2026-12-01")
    c.created_at = datetime(2026, 12, 1, tzinfo=timezone.utc)
    db_session.add(c)
    db_session.commit()
    day = {"is": date(2027, 1, 1)}
    monkeypatch.setattr(billing, "billing_today", lambda now=None: day["is"])
    assert ia.run_once(db_session) == 0 and sent == []
    inv = db_session.query(Invoice).filter(Invoice.tenant_id == t.id).one()
    assert inv.period_start == "2026-12-01" and inv.emailed_at is None
    day["is"] = date(2027, 1, 2)
    assert ia.run_once(db_session) == 1 and ia.run_once(db_session) == 0 and len(sent) == 1


def test_an_invoice_raised_before_it_was_switched_on_is_not_mailed(db_session, world, monkeypatch):
    t, s, sent, now = world
    this = now.date().replace(day=1)
    before = (this - timedelta(days=1)).replace(day=1)
    c = TenantBillingConfig(tenant_id=t.id, billing_start_date=before.isoformat())
    c.created_at = datetime(before.year, before.month, 1, tzinfo=timezone.utc)
    db_session.add(c)
    s.auto_invoice_since = (now + timedelta(hours=1)).isoformat(timespec="seconds")
    db_session.commit()
    monkeypatch.setattr(billing, "billing_today", lambda n=None: this)
    assert ia.run_once(db_session) == 0 and sent == []


def test_a_receipt_goes_two_minutes_after_paid_and_once(client, db_session, world):
    t, s, sent, now = world
    inv = _manual(db_session, t)
    assert client.post(f"/api/v1/finance/manual-invoices/{inv.id}/mark-paid", json={"paid": True}).status_code == 200
    db_session.expire_all()
    assert ia.run_once(db_session) == 0                                                # still time to take it back
    later = datetime.now(timezone.utc) + timedelta(minutes=3)
    assert ia.run_once(db_session, later) == 1 and ia.run_once(db_session, later) == 0
    _sender, to, _cc, subject, body, page, name = sent[0]
    assert to == ["ap@acme.in"] and "receipt" in subject.lower() and "₹118.00" in body and name.startswith("Receipt-INV")
    assert "PAYMENT RECEIPT" in page.decode() and "INV/2026-27/0009" in page.decode()
    # Taken back and paid again: a new receipt.
    client.post(f"/api/v1/finance/manual-invoices/{inv.id}/mark-paid", json={"paid": False})
    client.post(f"/api/v1/finance/manual-invoices/{inv.id}/mark-paid", json={"paid": True})
    db_session.expire_all()
    assert ia.run_once(db_session, later) == 1


def test_taken_back_in_time_or_an_old_payment_sends_nothing(client, db_session, world):
    t, s, sent, now = world
    old = (now - timedelta(days=2)).isoformat(timespec="seconds")
    _manual(db_session, t, status="paid", paid_at=old)
    inv = _manual(db_session, t, invoice_number="INV/2026-27/0010")
    client.post(f"/api/v1/finance/manual-invoices/{inv.id}/mark-paid", json={"paid": True})
    client.post(f"/api/v1/finance/manual-invoices/{inv.id}/mark-paid", json={"paid": False})
    db_session.expire_all()
    assert ia.run_once(db_session, now + timedelta(minutes=5)) == 0 and sent == []


def test_a_failure_is_told_and_tried_again(db_session, world, monkeypatch):
    t, s, sent, now = world
    t.billing_email = ""
    inv = _manual(db_session, t, status="paid", paid_at=(now - timedelta(minutes=5)).isoformat(timespec="seconds"))
    assert ia.run_once(db_session, now) == 0
    db_session.refresh(inv)
    assert "no billing email" in inv.auto_email_error and inv.receipt_emailed_at is None
    t.billing_email = "ap@acme.in"
    db_session.commit()
    assert ia.run_once(db_session, now + timedelta(minutes=1)) == 0                    # not before 10 minutes
    assert ia.run_once(db_session, now + timedelta(minutes=11)) == 1
    db_session.refresh(inv)
    assert inv.auto_email_error is None and len(sent) == 1


def test_switches(client, db_session, world, monkeypatch):
    t, s, sent, now = world
    url = "/api/v1/finance/invoice-settings"
    got = client.get(url).json()
    assert got["auto_invoice_email"] and got["auto_receipt_email"] and got["mail_ready"]
    since = s.auto_receipt_since
    assert client.put(url, json=got).status_code == 200
    db_session.refresh(s)
    assert s.auto_receipt_since == since                                               # saving again does not restart it
    assert client.put(url, json={"auto_receipt_email": False}).json()["auto_receipt_email"] is False
    monkeypatch.setattr(ie, "mail_configured", lambda: False)
    assert client.put(url, json={"auto_receipt_email": True}).status_code == 422       # no mailbox on this server (SIT)
    db_session.refresh(s)
    assert s.auto_receipt_since is None
    assert ia.run_once(db_session) == 0
