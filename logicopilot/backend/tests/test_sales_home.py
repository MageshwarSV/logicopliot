"""2026-12-22: the website's Home (GET /sales/home) - numbers, work these first, no next step, past demos to ask about."""
from datetime import datetime, timedelta, timezone

from app.models.sales import SalesAppointment, SalesErp, SalesFollowUp, SalesLead
from tests.test_sales import _sales

BASE = "/api/v1/sales"


def test_home(client, db_session):
    db_session.add(SalesErp(name="Live IMPEX", aliases=["Logi-Sys"], fit="ready"))
    db_session.commit()
    _sales(client, db_session, level="admin")
    a = client.post(f"{BASE}/leads", json={"company": "Ready Co", "phone": "9840000091", "erp": "Logi-Sys", "interest": "hot"}).json()
    b = client.post(f"{BASE}/leads", json={"company": "Quiet Co", "phone": "9840000092", "erp": "Logi-Sys"}).json()
    for f in db_session.query(SalesFollowUp).filter(SalesFollowUp.lead_id == b["id"]).all():
        f.status = "cancelled"
    db_session.get(SalesLead, b["id"]).next_action_at = None
    db_session.add(SalesAppointment(lead_id=a["id"], at=datetime.now(timezone.utc) - timedelta(days=6), status="planned",
                                    demo_type="online", with_name="Senthil", booked_by_name="Senthil"))
    db_session.commit()
    h = client.get(f"{BASE}/home").json()
    assert h["tiles"]["ready"] == 2 and h["tiles"]["no_next"] == 1 and h["first_calls"] == 1
    assert h["work_first"][0]["company"] == "Ready Co"
    assert h["fits"]["ready"] == 2 and h["pipeline"]["new"] == 2
    assert [d["company"] for d in h["past_demos"]] == ["Ready Co"]
    assert h["month"]["leads"] == 2
