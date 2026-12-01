"""Invoice email: due date rule, the draft's addresses and summary, sending (PDF + SMTP stubbed),
and the guards (no To, bad address, draft manual invoice, mail not set up)."""
from datetime import date

import pytest

from app.core import invoice_email as ie
from app.models.invoice_settings import SINGLETON_ID, InvoiceSettings
from app.models.manual_invoice import ManualInvoice
from app.models.user import SAAS_FINANCE
from tests.conftest import login, make_tenant, make_user


def test_due_date_is_the_first_of_next_month_by_default():
    s = InvoiceSettings(due_rule="next_month_first", due_days=0)
    assert ie.due_date_for(s, date(2026, 12, 1)) == date(2027, 1, 1)
    assert ie.due_date_for(s, date(2026, 11, 28)) == date(2026, 12, 1)
    assert ie.due_date_for(InvoiceSettings(due_rule="days", due_days=15), date(2026, 12, 1)) == date(2026, 12, 16)


def test_split_and_check_addresses():
    assert ie.split_addresses("a@x.com; b@y.in, A@x.com, c@z.co") == ["a@x.com", "b@y.in", "c@z.co"]
    named = ie.split_addresses('"Sivasakthi" <siva@axioralabs.ai>, "Senthil Pitchai" <sp@axioralabs.ai>')
    assert named == ["Sivasakthi <siva@axioralabs.ai>", "Senthil Pitchai <sp@axioralabs.ai>"]
    ie.check_addresses(named)
    with pytest.raises(ValueError):
        ie.check_addresses(["not-an-email"])


@pytest.fixture
def setup(client, db_session, monkeypatch):
    t = make_tenant(db_session, name="Acme")
    t.billing_email = "ap@acme.in"
    t.billing_email_cc = "cfo@acme.in"
    db_session.add(InvoiceSettings(id=SINGLETON_ID, seller_name="AXIORA LABS", email_cc="accounts@axioralabs.ai",
                                   email_from="sales@axioralabs.ai", email_from_name="Axiora Labs",
                                   bank_details="HDFC 123", due_rule="next_month_first"))
    inv = ManualInvoice(tenant_id=t.id, status="issued", invoice_number="INV/2026-27/0009", invoice_date="2026-12-01",
                        due_date="2027-01-01", period_label="Dec 2026", lines=[], gst_percent=18,
                        subtotal=100, gst_amount=18, total_amount=118)
    db_session.add(inv)
    db_session.commit()
    make_user(db_session, role=SAAS_FINANCE, email="fin@x.com")
    login(client, "fin@x.com")
    sent = []
    monkeypatch.setattr(ie, "mail_configured", lambda: True)
    monkeypatch.setattr(ie, "render_pdf", lambda user, kind, tid, iid: b"%PDF-1.4 test")
    monkeypatch.setattr(ie, "deliver", lambda *a, **k: sent.append((a, k)))
    return t, inv, sent


def test_draft_has_customer_to_cc_and_org_cc_and_summary(client, setup):
    t, inv, _ = setup
    d = client.get("/api/v1/finance/invoice-email/draft", params={"kind": "manual", "invoice_id": inv.id}).json()
    assert d["to"] == ["ap@acme.in"] and d["cc"] == ["cfo@acme.in", "accounts@axioralabs.ai"]
    assert "Axiora Labs" in d["from"] and "sales@axioralabs.ai" in d["from"]
    assert "INV/2026-27/0009" in d["subject"] and "₹118.00" in d["body"] and "01/01/2027" in d["body"]
    assert "HDFC 123" in d["body"] and d["filename"] == "INV-2026-27-0009.pdf"


def test_send_attaches_the_pdf_and_records_it(client, db_session, setup):
    t, inv, sent = setup
    r = client.post("/api/v1/finance/invoice-email/send", json={
        "kind": "manual", "invoice_id": inv.id, "to": ["ap@acme.in"], "cc": ['"CFO" <cfo@acme.in>', "ap@acme.in"],
        "subject": "Invoice", "body": "Please find attached."})
    assert r.status_code == 200, r.text
    (sender, to, cc, subject, body, pdf, filename), kw = sent[0]
    assert to == ["ap@acme.in"] and cc == ["CFO <cfo@acme.in>"] and pdf.startswith(b"%PDF") and filename.endswith(".pdf")
    db_session.refresh(inv)
    assert inv.emailed_at and "ap@acme.in" in inv.emailed_to


def test_send_guards(client, db_session, setup, monkeypatch):
    t, inv, sent = setup
    body = {"kind": "manual", "invoice_id": inv.id, "to": [], "cc": [], "subject": "s", "body": "b"}
    assert client.post("/api/v1/finance/invoice-email/send", json=body).status_code == 422          # no To
    body["to"] = ["bad"]
    assert client.post("/api/v1/finance/invoice-email/send", json=body).status_code == 422          # bad address
    inv.status = "draft"
    db_session.commit()
    body["to"] = ["ap@acme.in"]
    assert client.post("/api/v1/finance/invoice-email/send", json=body).status_code == 409          # a draft
    inv.status = "issued"
    db_session.commit()
    monkeypatch.setattr(ie, "mail_configured", lambda: False)
    assert client.post("/api/v1/finance/invoice-email/send", json=body).status_code == 503          # no SMTP
    assert sent == [] and inv.emailed_at is None
