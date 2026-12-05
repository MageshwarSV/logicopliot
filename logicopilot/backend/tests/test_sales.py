"""2026-12-05: the sales portal - the `sales` role sees the sales portal only, leads are added by hand
or imported (duplicates refused), and one tap per call moves a lead along to won."""
from datetime import datetime, timedelta, timezone

from app.models.user import SALES, SUPER_ADMIN
from tests.conftest import login, make_user


def _sales(client, db, email="visha@axiora-sales.com"):
    make_user(db, role=SALES, email=email, full_name="Visha")
    login(client, email)


def test_super_admin_creates_a_sales_login_that_sees_no_customer_data(client, db_session):
    make_user(db_session, role=SUPER_ADMIN, email="sa-sales@x.com")
    login(client, "sa-sales@x.com")
    r = client.post("/api/v1/users", json={"email": "pandian@axiora-sales.com", "password": "Passw0rd!x", "full_name": "Pandian", "role": "sales"})
    assert r.status_code == 201, r.text
    assert r.json()["tenant_id"] is None
    client.post("/api/v1/auth/logout")
    login(client, "pandian@axiora-sales.com", password="Passw0rd!x")
    assert client.get("/api/v1/sales/today").status_code == 200
    for path in ("/api/v1/jobs", "/api/v1/users", "/api/v1/skills/rules", "/api/v1/tenants"):
        assert client.get(path).status_code in (403, 404), path            # never a customer's data


def test_manual_lead_and_duplicates(client, db_session):
    _sales(client, db_session)
    a = client.post("/api/v1/sales/leads", json={"company": "M/s. Sri Murugan Logistics Pvt. Ltd.", "phone": "+91 98400 12345"})
    assert a.status_code == 200 and a.json()["owner_name"] == "Visha" and a.json()["city"] == "Chennai" and a.json()["source"] == "manual"
    for dup in ({"company": "sri murugan logistics private limited"}, {"company": "Other Co", "phone": "098400-12345"}):
        r = client.post("/api/v1/sales/leads", json=dup)
        assert r.status_code == 409 and r.json()["detail"]["lead"]["id"] == a.json()["id"]
    assert client.post("/api/v1/sales/leads", json={"company": " "}).status_code == 400


def test_call_qualify_meeting_won(client, db_session):
    _sales(client, db_session)
    lead = client.post("/api/v1/sales/leads", json={"company": "Bay Cargo", "phone": "9444000001"}).json()
    lid = lead["id"]
    out = client.post(f"/api/v1/sales/leads/{lid}/call", json={"outcome": "no_answer"}).json()
    assert out["stage"] == "called" and out["next_action_note"].startswith("Call again")
    assert client.post(f"/api/v1/sales/leads/{lid}/call", json={"outcome": "call_back"}).status_code == 400   # when?
    out = client.post(f"/api/v1/sales/leads/{lid}/call", json={"outcome": "interested", "note": "owner keen"}).json()
    assert out["interest"] == "warm"
    out = client.post(f"/api/v1/sales/leads/{lid}/qualify", json={
        "streams": {"Air Import": 300, "Sea Import": "150", "Bad": 9}, "erp": "Live IMPEX", "data_entry_staff": 6,
        "decision_maker": "Mr. Kumar (MD)", "interest": "hot"}).json()
    assert out["stage"] == "qualified" and out["streams"] == {"Air Import": 300, "Sea Import": 150} and out["jobs_total"] == 450
    assert out["score"] == 45 + 20 + 10 + 20 and out["monthly_value"] == 450 * 10 * 2.5
    at = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
    appt = client.post(f"/api/v1/sales/leads/{lid}/appointments", json={"at": at, "place": "Parrys, Chennai"}).json()
    assert appt["with_name"] == "Visha" and appt["status"] == "planned"
    assert client.get(f"/api/v1/sales/leads/{lid}").json()["stage"] == "appointment"
    client.patch(f"/api/v1/sales/appointments/{appt['id']}", json={"status": "done", "outcome_note": "wants pilot", "interest": "hot"})
    assert client.get(f"/api/v1/sales/leads/{lid}").json()["stage"] == "demo"
    assert client.post(f"/api/v1/sales/leads/{lid}/stage", json={"stage": "lost"}).status_code == 400   # needs a reason
    assert client.post(f"/api/v1/sales/leads/{lid}/stage", json={"stage": "won"}).status_code == 403   # only the Won people
    make_user(db_session, role=SUPER_ADMIN, email="sa-won@x.com")
    client.post("/api/v1/auth/logout")
    login(client, "sa-won@x.com")
    out = client.post(f"/api/v1/sales/leads/{lid}/stage", json={"stage": "won"}).json()
    assert out["stage"] == "won" and out["next_action_at"] is None and out["won_at"]
    full = client.get(f"/api/v1/sales/leads/{lid}").json()
    kinds = [a["kind"] for a in full["activities"]]
    assert kinds.count("call") == 2 and "meeting" in kinds and kinds[-1] == "added"
    an = client.get("/api/v1/sales/analysis").json()
    assert an["won_value"] == 11250 and an["funnel"]["won"] == 1 and an["people"][0]["calls"] == 2
    assert client.get("/api/v1/sales/goal").json()["won"] == 1
    assert {"stream": "Air Import", "jobs": 300, "leads": 1} in an["streams"]


def test_not_interested_is_lost_and_today_lists_work(client, db_session):
    _sales(client, db_session)
    a = client.post("/api/v1/sales/leads", json={"company": "A Co", "phone": "9000000001"}).json()
    b = client.post("/api/v1/sales/leads", json={"company": "B Co", "phone": "9000000002"}).json()
    out = client.post(f"/api/v1/sales/leads/{a['id']}/call", json={"outcome": "not_interested"}).json()
    assert out["stage"] == "lost" and out["lost_reason"] == "Not interested" and out["score"] == 0
    today = client.get("/api/v1/sales/today").json()
    assert [x["id"] for x in today["new"]] == [b["id"]]
    soon = (datetime.now(timezone.utc) + timedelta(minutes=30)).isoformat()
    client.post(f"/api/v1/sales/leads/{b['id']}/call", json={"outcome": "call_back", "call_back_at": soon, "note": "after lunch"})
    today = client.get("/api/v1/sales/today").json()
    assert [x["id"] for x in today["due"]] == [b["id"]] and today["new"] == []


def test_import_skips_duplicates(client, db_session):
    _sales(client, db_session)
    client.post("/api/v1/sales/leads", json={"company": "Alpha Shipping", "phone": "9111111111"})
    out = client.post("/api/v1/sales/leads/import", json={"source": "agent", "leads": [
        {"company": "Alpha Shipping Pvt Ltd", "phone": ""}, {"company": "Beta Forwarders", "phone": "9222222222", "cb_license": "11/123"},
        {"company": "Beta Forwarders", "phone": "9222222222"}, {"company": "Gamma CHA", "phone": "9333333333"}]}).json()
    assert out["added"] == 2 and out["skipped"] == 2
    leads = client.get("/api/v1/sales/leads?q=beta").json()["leads"]
    assert len(leads) == 1 and leads[0]["source"] == "agent" and leads[0]["cb_license"] == "11/123"


def test_streams_are_yes_no_with_one_total(client, db_session):
    """2026-12-05: which work is yes / no; the jobs a month are one total for the firm."""
    _sales(client, db_session)
    lid = client.post("/api/v1/sales/leads", json={"company": "Yes No Co", "phone": "9000000099"}).json()["id"]
    q = lambda b: client.post(f"/api/v1/sales/leads/{lid}/qualify", json={"erp": "Live IMPEX", "decision_maker": "MD", **b})  # noqa: E731
    assert q({"streams": {}, "jobs_month": 200}).status_code == 400                                   # pick one
    assert q({"streams": {"Air Import": True}}).status_code == 400                                     # total needed
    assert q({"streams": {"Air Import": True}, "jobs_month": 0}).status_code == 400
    out = q({"streams": {"Air Import": True, "Sea Export": True, "Air Export": False}, "jobs_month": 200}).json()
    assert out["streams"] == {"Air Import": True, "Sea Export": True} and out["jobs_month"] == 200
    assert out["jobs_total"] == 200 and out["monthly_value"] == 200 * 10 * 2.5
    assert out["score"] == 20 + 20 + 10            # 200 jobs // 10, Live IMPEX, Air Import
    an = client.get("/api/v1/sales/analysis").json()
    assert {"stream": "Sea Export", "jobs": 0, "leads": 1} in an["streams"]
