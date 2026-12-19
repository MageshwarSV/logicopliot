"""2026-12-19: customer tickets (Cargora AI app, Help tab). A customer's login raises a ticket into
our Tickets list ("From customer"); they see only their own company's customer tickets, and on
them only our replies - never internal notes, the move-back reason, the assignee or other
companies' jobs."""
import pytest

from app.api.v1 import customer_tickets as ct
from app.api.v1 import support_items as si
from app.models.job import Job
from app.models.support_item import SupportItem
from app.models.template_group import TemplateGroup
from app.models.user import DEVELOPER, MANAGER, OPERATOR, SUPPORT, TENANT_ADMIN
from tests.conftest import login, make_tenant, make_user

API = "/api/v1/customer/tickets"
DESK = "/api/v1/support/items"


@pytest.fixture(autouse=True)
def pushes(monkeypatch):
    sent = []
    monkeypatch.setattr(ct, "_push_desk", lambda item, title, body: sent.append((item.assigned_to_id, title, body)))
    monkeypatch.setattr(si, "_notify", lambda ids, title, body, item: None)
    return sent


@pytest.fixture(autouse=True)
def told(monkeypatch):
    """What reached the customer's phones: (user ids, title)."""
    out = []
    monkeypatch.setattr(ct, "_push_customer_later", lambda ids, title, body, data: out.append((set(ids), title)))
    return out


def _as(client, email):
    client.post("/api/v1/auth/logout")
    assert login(client, email).status_code == 200


def _company(db, name):
    """A tenant with its Tenant Admin (operators cannot sign in to a company with no admin)."""
    t = make_tenant(db, name=name)
    make_user(db, role=TENANT_ADMIN, tenant=t, email=f"admin@{name.split()[0].lower()}.com")
    return t


def _job(db, tenant, ref):
    g = TemplateGroup(tenant_id=tenant.id, name="Air Import", status="approved", mode="Air Import")
    db.add(g)
    db.commit()
    j = Job(tenant_id=tenant.id, group_id=g.id, reference=ref, status="extracted", erp_reason="Invoice Date is required")
    db.add(j)
    db.commit()
    return j


def test_customer_raises_and_sees_only_our_replies(client, db_session, pushes, told):
    four_s = _company(db_session, "4S Logistics")
    other = _company(db_session, "Other Co")
    job = _job(db_session, four_s, "JOB-AAA111")
    _job(db_session, other, "JOB-BBB222")
    kumar = make_user(db_session, role=OPERATOR, tenant=four_s, email="op@4s.com", full_name="Kumar")
    make_user(db_session, role=MANAGER, tenant=four_s, email="mgr@4s.com", full_name="Priya")
    make_user(db_session, role=OPERATOR, tenant=other, email="op@other.com")
    make_user(db_session, role=SUPPORT, email="desk@ax.ai", full_name="Desk")
    dev = make_user(db_session, role=DEVELOPER, email="dev@ax.ai", full_name="Divya")

    _as(client, "op@4s.com")
    r = client.post(API, json={"title": "Job not going to ERP", "job_ref": "job-aaa111", "priority": "high"})
    assert r.status_code == 201, r.text
    t = r.json()
    assert t["key"] == "RD-0001" and t["status"] == "open" and t["mine"] is True
    assert pushes[-1] == (None, "New customer ticket RD-0001", "4S Logistics: Job not going to ERP")   # whole desk
    # another company's job number is not linked
    other_job = client.post(API, json={"title": "Wrong company job", "job_ref": "JOB-BBB222"}).json()

    # our desk: it is in Tickets, from the customer, on the right customer and job
    _as(client, "desk@ax.ai")
    row = next(i for i in client.get(DESK, params={"assigned": ""}).json()["items"] if i["key"] == "RD-0001")
    assert row["from_customer"] is True and row["customer"] == "4S Logistics" and row["job_id"] == job.id
    assert db_session.get(SupportItem, other_job["id"]).job_id is None
    client.patch(f"{DESK}/{t['id']}", json={"assigned_to_id": dev.id})
    client.post(f"{DESK}/{t['id']}/comments", json={"text": "Robot login was expired - internal"})
    client.post(f"{DESK}/{t['id']}/comments", json={"text": "We are fixing it, sorry for the delay.", "to_customer": True})
    assert told == [({kumar.id}, "Cargora Support replied on RD-0001")]    # the internal note told nobody
    client.post(f"{DESK}/{t['id']}/status", json={"status": "fixed"})
    assert told[-1] == ({kumar.id}, "RD-0001 is fixed")
    client.post(f"{DESK}/{t['id']}/status", json={"status": "in_progress", "comment": "still failing on JOB-AAA111 - our side"})
    assert len(told) == 2                                                    # moving back is not told

    # the manager of the same company sees it - only the reply, status changes without reasons
    _as(client, "mgr@4s.com")
    lst = client.get(API).json()
    assert {i["key"] for i in lst["items"]} == {"RD-0001", "RD-0002"} and lst["counts"]["in_progress"] == 1
    d = client.get(f"{API}/{t['id']}").json()
    texts = " ".join(x["text"] for x in d["thread"])
    assert "We are fixing it" in texts and "internal" not in texts and "our side" not in texts
    assert [x["to_status"] for x in d["thread"] if x["kind"] == "status"] == ["fixed", "in_progress"]
    assert next(x for x in d["thread"] if x["kind"] == "reply")["by"] == "Cargora Support"
    assert "assigned_to" not in d and "priority" not in d
    r = client.post(f"{API}/{t['id']}/comments", json={"text": "Still failing today"})
    assert r.status_code == 200
    last = r.json()["thread"][-1]
    assert last["kind"] == "comment" and last["by"] == "Priya" and last["text"] == "Still failing today"
    assert pushes[-1][0] == dev.id and pushes[-1][1] == "RD-0001: customer wrote"   # to the assignee

    # our desk sees the customer's comment marked as theirs
    _as(client, "desk@ax.ai")
    notes = client.get(f"{DESK}/{t['id']}").json()["notes"]
    assert next(n for n in notes if n["text"] == "Still failing today")["by_customer"] is True
    assert next(n for n in notes if n["text"].startswith("We are fixing"))["to_customer"] is True
    assert next(n for n in notes if n["text"].startswith("Robot login"))["to_customer"] is False

    # another company sees nothing, and cannot open it
    _as(client, "op@other.com")
    assert client.get(API).json()["items"] == []
    assert client.get(f"{API}/{t['id']}").status_code == 404
    assert client.post(f"{API}/{t['id']}/comments", json={"text": "x"}).status_code == 404


def test_internal_tickets_stay_internal_and_roles_are_kept_apart(client, db_session):
    four_s = _company(db_session, "4S Logistics")
    make_user(db_session, role=OPERATOR, tenant=four_s, email="op2@4s.com")
    make_user(db_session, role=SUPPORT, email="desk2@ax.ai")
    _as(client, "desk2@ax.ai")
    internal = client.post(DESK, json={"title": "Robot slow for 4S", "tenant_id": four_s.id}).json()
    assert internal["from_customer"] is False
    client.post(f"{DESK}/{internal['id']}/comments", json={"text": "x", "to_customer": True})
    assert client.get(f"{DESK}/{internal['id']}").json()["notes"][-1]["to_customer"] is False   # not a customer ticket
    assert client.get(API).status_code == 403                                                  # desk is not a customer

    _as(client, "op2@4s.com")
    assert client.get(API).json()["items"] == []                                               # our internal ticket is hidden
    assert client.get(f"{API}/{internal['id']}").status_code == 404
    assert client.get(DESK).status_code == 403                                                 # customer cannot see our list


def test_customer_chat_never_sees_other_customers(client, db_session, monkeypatch):
    four_s = _company(db_session, "4S Logistics")
    other = _company(db_session, "Secret Customer")
    _job(db_session, other, "JOB-SEC999")
    make_user(db_session, role=OPERATOR, tenant=four_s, email="op3@4s.com")
    seen = {}

    def fake_ai(payload, system, user):
        seen["system"] = system
        return {"reply": "Here is your ticket.", "ready": True,
                "draft": {"kind": "defect", "title": "Job stuck", "priority": "high", "job_ref": "JOB-SEC999"}}, 0

    monkeypatch.setattr(si, "ask_ai", fake_ai)
    _as(client, "op3@4s.com")
    r = client.post(f"{API}/chat", json={"messages": [{"role": "user", "content": "JOB-SEC999 stuck"}]})
    assert r.status_code == 200, r.text
    assert "Secret Customer" not in seen["system"] and "4S Logistics" not in seen["system"]
    assert r.json()["draft"]["job"] == {"reference": "JOB-SEC999", "found": False}            # not their job


def test_fixed_tickets_move_to_archived(client, db_session):
    """A Fixed ticket stays in Fixed for ARCHIVE_AFTER_DAYS, then is in Archived (desk and customer);
    Archive moves it at once; moving it back or the customer writing on it brings it out again."""
    from datetime import datetime, timedelta, timezone

    four_s = _company(db_session, "4S Logistics")
    make_user(db_session, role=OPERATOR, tenant=four_s, email="op9@4s.com")
    make_user(db_session, role=SUPPORT, email="desk9@ax.ai")
    _as(client, "op9@4s.com")
    a = client.post(API, json={"title": "Old fixed problem"}).json()
    b = client.post(API, json={"title": "Fixed today"}).json()
    c = client.post(API, json={"title": "Still open"}).json()

    _as(client, "desk9@ax.ai")
    assert client.post(f"{DESK}/{c['id']}/archive", json={"archived": True}).status_code == 422   # not Fixed
    for t in (a, b):
        client.post(f"{DESK}/{t['id']}/status", json={"status": "fixed"})
    old = db_session.get(SupportItem, a["id"])
    old.fixed_at = datetime.now(timezone.utc) - timedelta(days=8)
    db_session.commit()

    lst = client.get(DESK, params={"assigned": ""}).json()
    assert {i["title"] for i in lst["items"]} == {"Fixed today", "Still open"} and lst["archived_count"] == 1
    assert lst["counts"]["fixed"] == 1
    arc = client.get(DESK, params={"assigned": "", "archived": True}).json()
    assert [i["title"] for i in arc["items"]] == ["Old fixed problem"] and arc["items"][0]["archived"] is True

    assert client.post(f"{DESK}/{b['id']}/archive", json={"archived": True}).json()["archived"] is True
    assert client.get(DESK, params={"assigned": ""}).json()["archived_count"] == 2
    assert client.post(f"{DESK}/{b['id']}/archive", json={"archived": False}).json()["archived"] is False

    _as(client, "op9@4s.com")
    assert {i["title"] for i in client.get(API).json()["items"]} == {"Fixed today", "Still open"}
    assert [i["title"] for i in client.get(API, params={"archived": True}).json()["items"]] == ["Old fixed problem"]
    client.post(f"{API}/{a['id']}/comments", json={"text": "Still wrong today"})               # back out of the archive
    assert "Old fixed problem" in {i["title"] for i in client.get(API).json()["items"]}

    _as(client, "desk9@ax.ai")
    client.post(f"{DESK}/{b['id']}/archive", json={"archived": True})
    client.post(f"{DESK}/{b['id']}/status", json={"status": "open", "comment": "came back"})       # moving back clears it
    assert db_session.get(SupportItem, b["id"]).archived_at is None


def test_ticket_finds_its_job_by_any_number_and_shows_job_and_bl(client, db_session, monkeypatch):
    """19 Dec 2026: an operator names the job by the number they have - Cargora's job number, the ERP
    job number, the BL / AWB number or an invoice number. The ticket is linked to that job (only their
    own company's) and shows its job number and BL / AWB number (house first, like the Jobs cards)."""
    from app.models.job import JobFieldValue

    four_s = _company(db_session, "4S Logistics")
    other = _company(db_session, "Other Co")
    make_user(db_session, role=OPERATOR, tenant=four_s, email="op5@4s.com")
    job = _job(db_session, four_s, "JOB-A83200")
    job.erp_captured = {"ERP_Job_No": {"value": "MAA/AI/37566/26-27"}}
    for label, value in [("Invoice No", "A2362250"), ("MAWB No", "17612345675"), ("HAWB Date", "10/12/2026"),
                         ("HAWB No", "DXB0098812")]:
        db_session.add(JobFieldValue(tenant_id=four_s.id, job_id=job.id, label_name=label, extracted_value=value))
    theirs = _job(db_session, other, "JOB-OTH111")
    db_session.add(JobFieldValue(tenant_id=other.id, job_id=theirs.id, label_name="Invoice No", extracted_value="SAME-INV-9"))
    db_session.commit()
    want = {"reference": "JOB-A83200", "erp_job_no": "MAA/AI/37566/26-27", "bl_label": "HAWB", "bl_no": "DXB0098812"}

    _as(client, "op5@4s.com")
    for ref in ["a2362250", "MAA/AI/37566/26-27", "dxb0098812", "17612345675", "job-a83200"]:
        t = client.post(API, json={"title": f"About {ref}", "job_ref": ref}).json()
        assert t["job"] == want, ref
        assert db_session.get(SupportItem, t["id"]).job_id == job.id
    assert client.post(API, json={"title": "Not ours", "job_ref": "SAME-INV-9"}).json()["job"] is None
    assert client.post(API, json={"title": "Unknown", "job_ref": "NOPE-12345"}).json()["job"] is None
    assert client.post(API, json={"title": "Too short", "job_ref": "A23"}).json()["job"] is None
    assert client.post(API, json={"title": "No job"}).json()["job"] is None
    assert next(i for i in client.get(API).json()["items"] if i["title"] == "About a2362250")["job"] == want

    # a ticket raised before (job_id empty, the invoice number typed) still shows its job - read only
    old = client.post(API, json={"title": "Raised before", "job_ref": "A2362250"}).json()
    db_session.get(SupportItem, old["id"]).job_id = None
    db_session.commit()
    assert client.get(f"{API}/{old['id']}").json()["job"] == want
    assert db_session.get(SupportItem, old["id"]).job_id is None

    # the chat finds the job by its invoice number too
    monkeypatch.setattr(si, "ask_ai", lambda payload, system, user: ({"reply": "ok", "ready": True, "draft": {
        "kind": "defect", "title": "Job failed", "job_ref": "A2362250"}}, 0))
    d = client.post(f"{API}/chat", json={"messages": [{"role": "user", "content": "A2362250 failed"}]}).json()["draft"]
    assert d["job"]["found"] is True and d["job"]["reference"] == "JOB-A83200"


def test_quick_ticket_from_voice_or_photo(client, db_session, monkeypatch, pushes):
    """One tap (19 Dec 2026): words and / or photos -> a ticket at once, no questions."""
    from fastapi import HTTPException

    t = _company(db_session, "Quick Co")
    _job(db_session, t, "JOB-QQQ111")
    make_user(db_session, role=OPERATOR, tenant=t, email="op@quick.com")
    _as(client, "op@quick.com")

    seen = []

    def fake_ai(payload, system, user):
        seen.append(system)
        return {"reply": "", "ready": True, "draft": {
            "kind": "defect", "title": "Invoice date missing on JOB-QQQ111", "details": "What happened: ERP refused.",
            "priority": "high", "module": "", "job_ref": "job-qqq111"}}, 0
    monkeypatch.setattr(si, "ask_ai", fake_ai)
    r = client.post(f"{API}/quick", json={"text": "JOB-QQQ111 la invoice date varala", "photos": 1})
    assert r.status_code == 201, r.text
    b = r.json()
    assert b["title"] == "Invoice date missing on JOB-QQQ111" and b["job_ref"] == "JOB-QQQ111"
    assert "never ask a question" in seen[0]
    item = db_session.get(SupportItem, b["id"])
    assert item.from_customer and item.priority == "high" and item.original_text == "JOB-QQQ111 la invoice date varala"
    assert "ERP error on JOB-QQQ111: Invoice Date is required" in item.details
    assert pushes and "New customer ticket" in pushes[-1][1]

    def down(payload, system, user):
        raise HTTPException(status_code=502, detail="AI down")
    monkeypatch.setattr(si, "ask_ai", down)
    r = client.post(f"{API}/quick", json={"text": "Mail not coming since morning\nplease check"})
    assert r.status_code == 201 and r.json()["title"] == "Mail not coming since morning"
    assert db_session.get(SupportItem, r.json()["id"]).details == "Mail not coming since morning\nplease check"

    r = client.post(f"{API}/quick", json={"text": "", "photos": 2})
    assert r.status_code == 201 and r.json()["title"] == "Photo from the app"
    assert client.post(f"{API}/quick", json={"text": "  ", "photos": 0}).status_code == 422
