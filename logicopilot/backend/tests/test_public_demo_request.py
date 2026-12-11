"""Book a demo on a public page: a hot website lead in the Sales portal, no login needed."""
from app.api.v1 import public_site
from app.models.sales import SalesActivity, SalesLead

H = {"X-Requested-With": "XMLHttpRequest"}
BODY = {"name": "Ravi Kumar", "company": "Sample Clearing Agency Pvt Ltd", "phone": "+91 98400 12345",
        "email": "ravi@example.com", "city": "Chennai", "jobs_month": 300, "erp": "Live IMPEX",
        "message": "Air import mostly", "page": "case-studies/4s"}


def _reset():
    public_site._hits.clear()


def test_a_demo_request_becomes_a_hot_website_lead_without_login(client, db_session):
    _reset()
    r = client.post("/api/v1/public/demo-request", json=BODY, headers=H)
    assert r.status_code == 200 and r.json() == {"ok": True}
    lead = db_session.query(SalesLead).filter(SalesLead.company == BODY["company"]).one()
    assert lead.source == "website" and lead.interest == "hot" and lead.owner_id is None
    assert lead.contact_name == "Ravi Kumar" and lead.jobs_month == 300 and lead.next_action_at is not None
    act = db_session.query(SalesActivity).filter(SalesActivity.lead_id == lead.id).one()
    assert act.kind == "website" and "Air import mostly" in act.note and "case-studies/4s" in act.note


def test_a_known_company_gets_a_note_not_a_second_lead(client, db_session):
    _reset()
    client.post("/api/v1/public/demo-request", json=BODY, headers=H)
    _reset()
    again = {**BODY, "company": "SAMPLE CLEARING AGENCY PRIVATE LIMITED", "phone": "9840012345"}
    assert client.post("/api/v1/public/demo-request", json=again, headers=H).status_code == 200
    leads = db_session.query(SalesLead).filter(SalesLead.phone_key == "9840012345").all()
    assert len(leads) == 1
    assert db_session.query(SalesActivity).filter(SalesActivity.lead_id == leads[0].id, SalesActivity.kind == "website").count() == 2


def test_checks_bot_trap_and_limit(client, db_session):
    _reset()
    assert client.post("/api/v1/public/demo-request", json={**BODY, "phone": "123"}, headers=H).status_code == 400
    assert client.post("/api/v1/public/demo-request", json={**BODY, "name": " "}, headers=H).status_code == 400
    bot = {**BODY, "company": "Bot Co", "phone": "9000000001", "company_site": "http://spam"}
    assert client.post("/api/v1/public/demo-request", json=bot, headers=H).status_code == 200
    assert db_session.query(SalesLead).filter(SalesLead.company == "Bot Co").count() == 0
    codes = [client.post("/api/v1/public/demo-request", json={**BODY, "company": f"Co {i}", "phone": f"90000000{i:02d}"},
                         headers=H).status_code for i in range(10, 17)]
    assert codes.count(200) == public_site.PER_IP_HOUR and codes[-1] == 429
