"""2026-12-22: many people per lead, one decision maker; the lead's Pitch (its ERP row) and branches."""
from app.models.sales import SalesErp
from tests.test_sales import _sales

BASE = "/api/v1/sales"


def test_people_one_decision_maker_and_pitch(client, db_session):
    db_session.add(SalesErp(name="Live IMPEX", aliases=["Logi-Sys"], fit="ready", pitch="We file into Live IMPEX for 4S",
                            reference_customer="4S Logistic Solutions", golive_days=7, demo_url="https://x/demo"))
    db_session.commit()
    _sales(client, db_session)
    lead = client.post(f"{BASE}/leads", json={"company": "RCI", "phone": "9840000021", "erp": "Logi-Sys"}).json()
    url = f"{BASE}/leads/{lead['id']}/contacts"
    a = client.post(url, json={"name": "Ravi", "role": "Ops head", "phone": "9840000022"}).json()
    b = client.post(url, json={"name": "Meena", "role": "MD", "is_decision_maker": True}).json()
    assert client.post(url, json={"name": " "}).status_code == 400
    full = client.get(f"{BASE}/leads/{lead['id']}").json()
    assert [p["name"] for p in full["contacts"]] == ["Ravi", "Meena"]
    assert full["decision_maker"] == "Meena" and full["contact_name"] == "Ravi"       # blank main contact filled
    client.put(f"{BASE}/contacts/{a['id']}", json={"name": "Ravi", "role": "Ops head", "is_decision_maker": True})
    full = client.get(f"{BASE}/leads/{lead['id']}").json()
    assert {p["name"]: p["is_decision_maker"] for p in full["contacts"]} == {"Ravi": True, "Meena": False}
    assert full["decision_maker"] == "Ravi"
    assert client.delete(f"{BASE}/contacts/{a['id']}").json() == {"ok": True}
    full = client.get(f"{BASE}/leads/{lead['id']}").json()
    assert [p["name"] for p in full["contacts"]] == ["Meena"] and full["decision_maker"] == ""
    assert full["erp_info"]["pitch"].startswith("We file") and full["erp_info"]["demo_url"] == "https://x/demo"
    assert full["pricing"]["plans"]
    r = client.patch(f"{BASE}/leads/{lead['id']}", json={"branches": 3, "jobs_month": 120})
    assert r.json()["branches"] == 3 and "100+ jobs" in r.json()["why"]
    assert b["id"]


def test_change_the_next_step(client, db_session):
    from datetime import datetime, timedelta, timezone
    _sales(client, db_session)
    lead = client.post(f"{BASE}/leads", json={"company": "Step Co", "phone": "9840000031"}).json()
    fid = lead["next_followup"]["id"]
    when = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
    r = client.patch(f"{BASE}/followups/{fid}", json={"step": "demo", "due_at": when})
    assert (r.json()["step"], r.json()["kind"]) == ("demo", "meeting")
    assert client.get(f"{BASE}/leads/{lead['id']}").json()["next_step_type"] == "demo"
    assert client.patch(f"{BASE}/followups/{fid}", json={"step": "dance"}).status_code == 400
    r = client.post(f"{BASE}/leads/{lead['id']}/followups", json={"step": "send_details", "due_at": when})
    assert (r.json()["step"], r.json()["kind"]) == ("send_details", "whatsapp")
