"""Checklist for approval: the company mailbox, approval contacts (most specific wins), sending with the
PDF (marks Checklist sent), the Excel upload and the 10-minute report (app/core/checklist_approval.py)."""
from datetime import date, datetime, timedelta, timezone

import pytest

from app.core import checklist_approval as core
from app.models.checklist_approval import ApprovalContact, ChecklistSend
from app.models.job import Job, JobFieldValue
from app.models.template_group import TemplateGroup
from app.models.user import MANAGER, OPERATOR, TENANT_ADMIN
from tests.conftest import login, make_tenant, make_user

PDF = b"%PDF-1.4 test checklist"


@pytest.fixture()
def sent(monkeypatch):
    out: list[dict] = []

    def fake(cfg, to, cc, subject, body, pdf, filename):
        out.append({"from": cfg["from"], "to": to, "cc": cc, "subject": subject, "body": body, "pdf": pdf})
        return "<test@4s.example.com>"
    monkeypatch.setattr(core, "_deliver", fake)
    return out


def _setup(db):
    t = make_tenant(db, name="4S Logistics")
    admin = make_user(db, role=TENANT_ADMIN, tenant=t, email="ta@example.com")
    g = TemplateGroup(tenant_id=t.id, name="Air import", mode="Air Import", entry_mode="excel", status="approved")
    db.add(g)
    db.commit()
    return t, admin, g


def _job(db, t, g, owner, client="ABC Industries Pvt Ltd", erp_no="MAA/AI/04512/26-27"):
    j = Job(tenant_id=t.id, group_id=g.id, reference="J1", status="completed", assigned_operator_id=owner.id,
            erp_captured={"ERP_Job_No": {"value": erp_no}}, erp_first_submitted_at=datetime.now(timezone.utc))
    db.add(j)
    db.commit()
    for label, v in (("Consignee", client), ("Invoice Number", "JBREX/02"), ("HAWB Number", "HAWB777")):
        db.add(JobFieldValue(tenant_id=t.id, job_id=j.id, label_name=label, extracted_value=v))
    db.commit()
    return j


def _mailbox(client):
    r = client.put("/api/v1/checklist-approval/settings", json={
        "from_email": "checklist@4s.example.com", "from_name": "4S Logistics", "smtp_host": "smtp.zoho.in",
        "smtp_port": 465, "password": "app-pass", "cc_default": "ops@4s.example.com",
        "cc_by_branch": {"Chennai": "maa@4s.example.com"}, "enabled": True})
    assert r.status_code == 200, r.text
    return r.json()


def test_settings_contacts_preview_and_send(client, db_session, sent):
    t, admin, g = _setup(db_session)
    priya = make_user(db_session, role=OPERATOR, tenant=t, full_name="Priya", email="priya@example.com")
    j = _job(db_session, t, g, priya)
    assert login(client, admin.email).status_code == 200
    st = _mailbox(client)
    assert st["has_password"] and "password" not in st and st["cc_by_branch"] == {"Chennai": ["maa@4s.example.com"]}

    # a general Air Import contact and a client-specific one: the client's wins
    assert client.post("/api/v1/checklist-approval/contacts", json={"stream": "Air Import", "to": "all-air@x.com"}).status_code == 200
    assert client.post("/api/v1/checklist-approval/contacts", json={"client": "ABC INDUSTRIES PRIVATE LIMITED",
                                                                    "to": "imports@abc.com", "cc": "boss@abc.com"}).status_code == 200
    assert client.post("/api/v1/checklist-approval/contacts", json={"client": "X", "to": "not-an-email"}).status_code == 400

    pv = client.get(f"/api/v1/checklist-approval/preview?job_id={j.id}").json()
    assert pv["to"] == ["imports@abc.com"]
    assert pv["cc"] == ["boss@abc.com", "ops@4s.example.com", "maa@4s.example.com"]    # contact + always + Chennai (= MAA)
    assert "MAA/AI/04512/26-27" in pv["subject"] and "JBREX/02" in pv["subject"] and "HAWB777" in pv["body"]

    client.post("/api/v1/auth/logout")
    client.cookies.clear()
    assert login(client, priya.email).status_code == 200
    r = client.post("/api/v1/checklist-approval/send", data={"job_id": j.id},
                    files={"file": ("checklist.pdf", PDF, "application/pdf")})
    assert r.status_code == 200, r.text
    assert sent[-1]["to"] == ["imports@abc.com"] and sent[-1]["from"] == "checklist@4s.example.com" and sent[-1]["pdf"] == PDF
    db_session.expire_all()
    job = db_session.get(Job, j.id)
    assert job.checklist_sent_at and job.checklist_sent_by_id == priya.id                  # the phone's Sent today
    rec = db_session.query(ChecklistSend).one()
    assert rec.status == "sent" and rec.message_id == "<test@4s.example.com>"

    bad = client.post("/api/v1/checklist-approval/send", data={"job_id": j.id},
                      files={"file": ("x.pdf", b"not a pdf", "application/pdf")})
    assert bad.status_code == 400


def test_no_contact_operator_types_it_and_it_is_remembered(client, db_session, sent):
    t, admin, g = _setup(db_session)
    priya = make_user(db_session, role=OPERATOR, tenant=t, full_name="Priya", email="priya2@example.com")
    j = _job(db_session, t, g, priya, client="Prime Components Ltd", erp_no="MAA/AI/04600/26-27")
    assert login(client, admin.email).status_code == 200
    _mailbox(client)
    client.post("/api/v1/auth/logout")
    client.cookies.clear()
    assert login(client, priya.email).status_code == 200
    assert client.get(f"/api/v1/checklist-approval/preview?job_id={j.id}").json()["needs_contact"]
    r = client.post("/api/v1/checklist-approval/send", data={"job_id": j.id},
                    files={"file": ("c.pdf", PDF, "application/pdf")})
    assert r.status_code == 400 and "type the email" in r.json()["detail"]
    r = client.post("/api/v1/checklist-approval/send", data={"job_id": j.id, "to": "ap@prime.com", "remember": "true"},
                    files={"file": ("c.pdf", PDF, "application/pdf")})
    assert r.status_code == 200
    c = db_session.query(ApprovalContact).one()
    assert c.client == "Prime Components Ltd" and c.to_emails == ["ap@prime.com"] and c.source == "extension"


def test_sending_off_and_operator_cannot_change_settings(client, db_session, sent):
    t, admin, g = _setup(db_session)
    priya = make_user(db_session, role=OPERATOR, tenant=t, full_name="Priya", email="priya3@example.com")
    j = _job(db_session, t, g, priya)
    assert login(client, priya.email).status_code == 200
    r = client.post("/api/v1/checklist-approval/send", data={"job_id": j.id}, files={"file": ("c.pdf", PDF, "application/pdf")})
    assert r.status_code == 400 and "switched off" in r.json()["detail"]
    assert client.put("/api/v1/checklist-approval/settings", json={"enabled": True}).status_code == 403


def test_switching_on_needs_the_mailbox(client, db_session):
    t, admin, g = _setup(db_session)
    assert login(client, admin.email).status_code == 200
    r = client.put("/api/v1/checklist-approval/settings", json={"enabled": True})
    assert r.status_code == 400 and "password" in r.json()["detail"]


def test_excel_upload_and_test_mail(client, db_session, sent):
    import io

    from openpyxl import Workbook

    t, admin, g = _setup(db_session)
    wb = Workbook()
    ws = wb.active
    ws.append(["Client", "Branch", "Shipment type", "To", "CC"])
    ws.append(["ABC Industries", "MAA, BLR", "Air Import", "a@abc.com; b@abc.com", "c@abc.com"])
    ws.append(["Bad Row", "", "", "nope", ""])
    buf = io.BytesIO()
    wb.save(buf)
    assert login(client, admin.email).status_code == 200
    r = client.post("/api/v1/checklist-approval/contacts/upload",
                    files={"file": ("contacts.xlsx", buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")})
    assert r.status_code == 200 and r.json()["saved"] == 2 and len(r.json()["problems"]) == 1
    rows = client.get("/api/v1/checklist-approval/contacts").json()["contacts"]
    assert {c["branch"] for c in rows} == {"MAA", "BLR"} and rows[0]["to"] == ["a@abc.com", "b@abc.com"]

    _mailbox(client)
    r = client.post("/api/v1/checklist-approval/settings/test", json={"to": "me@example.com"})
    assert r.json()["ok"] and sent[-1]["subject"].startswith("[TEST]") and "MAA/AI/00000" in sent[-1]["subject"]


def test_ten_minute_report(client, db_session):
    t, admin, g = _setup(db_session)
    priya = make_user(db_session, role=OPERATOR, tenant=t, full_name="Priya", email="priya5@example.com")
    now = datetime.now(timezone.utc)
    fast = _job(db_session, t, g, priya, erp_no="MAA/AI/1/26-27")
    slow = _job(db_session, t, g, priya, erp_no="MAA/AI/2/26-27")
    for j, mins in ((fast, 8), (slow, 40)):
        j.created_at = now - timedelta(minutes=60)
        j.erp_first_submitted_at = j.created_at + timedelta(minutes=3)
        j.checklist_sent_at = j.created_at + timedelta(minutes=mins)
    db_session.commit()
    mgr = make_user(db_session, role=MANAGER, tenant=t, email="mgr@example.com")
    assert login(client, mgr.email).status_code == 200
    r = client.get(f"/api/v1/checklist-approval/report?date_from={(date.today() - timedelta(days=1)).isoformat()}").json()
    o = r["overall"]
    assert o["jobs"] == 2 and o["sent"] == 2 and o["within_target"] == 1 and o["within_target_pct"] == 50
    assert o["median_to_erp_min"] == 3.0 and o["median_to_sent_min"] == 24.0
    assert r["by_operator"][0]["owner"] == "Priya"


def test_extension_preview_and_send(client, db_session, sent):
    import base64

    from app.core import erp_extension as ex

    t, admin, g = _setup(db_session)
    priya = make_user(db_session, role=OPERATOR, tenant=t, full_name="Priya", email="priya6@example.com")
    j = _job(db_session, t, g, priya, client="Prime Components Ltd", erp_no="MAA/AI/04700/26-27")
    assert login(client, admin.email).status_code == 200
    _mailbox(client)
    client.post("/api/v1/auth/logout")
    client.cookies.clear()
    ex.set_enabled(db_session, t.id, True)                    # the SaaS Admin's switch for the extension
    db_session.commit()
    _d, token = ex.new_device(db_session, priya, "Chrome", "1.2.0")
    h = {"X-Cargora-Ext-Token": token, "X-Requested-With": "cargora-erp-extension"}

    resp = client.get("/api/v1/ext/approval/preview?erp_job_no=MAA/AI/04700/26-27", headers=h)
    assert resp.status_code == 200, resp.text
    pv = resp.json()
    assert pv["needs_contact"] and pv["ready"] and pv["facts"]["client"] == "Prime Components Ltd"
    body = {"erp_job_no": "MAA/AI/04700/26-27", "to": "ap@prime.com", "remember": True, "filename": "checklist.pdf",
            "pdf_base64": "data:application/pdf;base64," + base64.b64encode(PDF).decode()}
    r = client.post("/api/v1/ext/approval/send", json=body, headers=h)
    assert r.status_code == 200, r.text
    assert sent[-1]["to"] == ["ap@prime.com"] and sent[-1]["pdf"] == PDF
    db_session.expire_all()
    assert db_session.get(Job, j.id).checklist_sent_by_id == priya.id
    assert client.get("/api/v1/ext/approval/preview?erp_job_no=MAA/AI/04700/26-27", headers=h).json()["to"] == ["ap@prime.com"]
    assert client.get("/api/v1/ext/approval/preview?erp_job_no=nothing", headers=h).status_code == 400
    assert client.get("/api/v1/ext/approval/preview?erp_job_no=MAA/AI/04700/26-27").status_code == 401
