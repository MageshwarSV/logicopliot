"""2026-12-22: the phone Leads list - interest / area / last contact filters, Best to call and A-Z sort, area
and source lists; Add lead's duplicate check while typing."""
from datetime import datetime, timedelta, timezone

from app.models.sales import SalesErp, SalesLead
from tests.test_sales import _sales

BASE = "/api/v1/sales"


def test_filters_and_sort(client, db_session):
    db_session.add(SalesErp(name="Live IMPEX", aliases=["Logi-Sys"], fit="ready"))
    db_session.commit()
    _sales(client, db_session)
    a = client.post(f"{BASE}/leads", json={"company": "Zeta Clearing", "phone": "9840000061", "area": "Parrys",
                                           "interest": "hot", "erp": "Logi-Sys", "source": "reference"}).json()
    b = client.post(f"{BASE}/leads", json={"company": "Alpha Shipping", "phone": "9840000062", "area": "parrys ",
                                           "interest": "cold"}).json()
    client.post(f"{BASE}/leads", json={"company": "Mid Logistics", "phone": "9840000063", "area": "Guindy"})
    row = db_session.get(SalesLead, b["id"])
    row.last_contact_at = datetime.now(timezone.utc) - timedelta(days=3)
    db_session.commit()
    names = lambda r: [x["company"] for x in r.json()["leads"]]
    assert names(client.get(f"{BASE}/leads?sort=az")) == ["Alpha Shipping", "Mid Logistics", "Zeta Clearing"]
    assert names(client.get(f"{BASE}/leads?sort=best"))[0] == "Zeta Clearing"
    assert names(client.get(f"{BASE}/leads?interest=hot")) == ["Zeta Clearing"]
    assert sorted(names(client.get(f"{BASE}/leads?area=Parrys"))) == ["Alpha Shipping", "Zeta Clearing"]
    assert "Alpha Shipping" not in names(client.get(f"{BASE}/leads?contact=never"))
    assert "Alpha Shipping" not in names(client.get(f"{BASE}/leads?contact=7"))
    r = client.get(f"{BASE}/leads").json()
    assert {x["name"]: x["count"] for x in r["areas"]}["Guindy"] == 1
    assert {x["key"] for x in r["sources"]} >= {"reference"}
    assert a["id"]


def test_lead_check_while_typing(client, db_session):
    _sales(client, db_session)
    lead = client.post(f"{BASE}/leads", json={"company": "Professional Impex Pvt Ltd", "phone": "9840000071"}).json()
    r = client.get(f"{BASE}/lead-check", params={"company": "Professional Impex"}).json()
    assert r["lead"]["id"] == lead["id"] and r["lead"]["phone_match"] is False
    assert client.get(f"{BASE}/lead-check", params={"phone": "+91 98400 00071"}).json()["lead"]["phone_match"] is True
    assert client.get(f"{BASE}/lead-check", params={"company": "Pr"}).json() == {"lead": None}
    assert client.get(f"{BASE}/lead-check", params={"company": "Another Co"}).json() == {"lead": None}
