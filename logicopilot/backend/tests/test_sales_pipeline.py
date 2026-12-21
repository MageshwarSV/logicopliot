"""2026-12-22: the phone Pipeline (counts, jobs, days in stage, Customers = Won + Implementation Pending, ERP
fit filter) and Me (this week's numbers)."""
from datetime import datetime, timedelta, timezone

from app.models.sales import SalesErp, SalesLead
from tests.test_sales import _sales

BASE = "/api/v1/sales"


def _soon():
    return (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()


def test_pipeline_counts_customers_and_days_in_stage(client, db_session):
    db_session.add(SalesErp(name="Live IMPEX", aliases=["Logi-Sys"], fit="ready"))
    db_session.commit()
    _sales(client, db_session)
    a = client.post(f"{BASE}/leads", json={"company": "A Co", "phone": "9840000041", "erp": "Logi-Sys", "jobs_month": 200}).json()
    b = client.post(f"{BASE}/leads", json={"company": "B Co", "phone": "9840000042", "jobs_month": 50}).json()
    c = client.post(f"{BASE}/leads", json={"company": "C Co", "phone": "9840000043"}).json()
    client.post(f"{BASE}/leads/{a['id']}/stage", json={"stage": "decision_pending"})
    client.post(f"{BASE}/leads/{b['id']}/handover", json={"price_page": 2.5, "start_date": "2027-01-05",
                                                          "streams": ["Air Import"], "setup_contact": "Elango"})
    row = db_session.get(SalesLead, a["id"])
    row.stage_at = datetime.now(timezone.utc) - timedelta(days=20)
    db_session.commit()
    p = client.get(f"{BASE}/pipeline").json()
    by = {st["stage"]: st for st in p["stages"]}
    assert by["decision_pending"]["count"] == 1 and by["decision_pending"]["jobs_month"] == 200
    assert by["decision_pending"]["leads"][0]["days_in_stage"] == 20 and by["decision_pending"]["slow"]
    assert by["new"]["count"] == 1 and p["customers"] == 1                       # implementation pending counts
    assert p["fits"]["ready"] == 1 and p["fits"]["unknown"] == 2
    p2 = client.get(f"{BASE}/pipeline?fit=ready").json()
    assert sum(st["count"] for st in p2["stages"]) == 1 and p2["customers"] == 0
    assert c["id"]


def test_my_week(client, db_session):
    _sales(client, db_session)
    lead = client.post(f"{BASE}/leads", json={"company": "W Co", "phone": "9840000051"}).json()
    url = f"{BASE}/leads/{lead['id']}/after-call"
    client.post(url, json={"result": "no_answer", "next_step": "call", "when": _soon()})
    client.post(url, json={"result": "spoke", "next_step": "demo", "when": _soon()})       # moves New -> Discussion
    w = client.get(f"{BASE}/me/week").json()
    assert (w["calls"], w["connected"], w["demos"], w["moved_forward"], w["won"]) == (2, 1, 1, 1, 0)
