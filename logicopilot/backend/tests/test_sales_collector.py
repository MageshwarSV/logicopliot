"""2026-12-05: the sales collecting agent - Google Maps listings of Chennai customs brokers plus their
own websites become leads (source agent); a company we have only gets its blank details filled;
robots.txt is obeyed; the run stops at the search limit; only a Super Admin starts it."""
import json

import httpx
import pytest

from app.core import sales_collector as sc
from app.core.config import get_settings
from app.models.user import SALES, SUPER_ADMIN
from tests.conftest import login, make_user


def _place(pid, name, address="12 Armenian St, Parrys, Chennai, Tamil Nadu 600001", phone="044 2522 1234", web="", status="OPERATIONAL"):
    return {"id": pid, "displayName": {"text": name}, "formattedAddress": address, "nationalPhoneNumber": phone,
            "websiteUri": web, "googleMapsUri": f"https://maps.google.com/?cid={pid}", "businessStatus": status,
            "addressComponents": [{"longText": "Parrys", "types": ["sublocality_level_1", "sublocality"]}]}


PLACES = [
    _place("p1", "Bay Customs Brokers Pvt Ltd", web="https://baycustoms.example"),
    _place("p2", "Sri Murugan Clearing Agency", phone="098400 11111"),
    _place("p3", "Hotel Sea View", web="https://seaview.example"),                                   # not the trade
    _place("p4", "Old Shipping Co", status="CLOSED_PERMANENTLY"),                                   # closed
    _place("p5", "Mumbai Freight Forwarders", address="Andheri, Mumbai, Maharashtra 400069"),       # not Chennai
    _place("p6", "Secret Logistics", phone="044 2533 9999", web="https://secret.example"),                                # robots says no
]
HOME = """<html><body><h1>Bay Customs Brokers</h1><p>Air Import and Sea Export clearance at Chennai.</p>
<a href="/contact-us">Contact</a><script>var x="ignore@script.js"</script></body></html>"""
CONTACT = """<p>Mail: <a href="mailto:ops@baycustoms.example">ops@baycustoms.example</a>, logo@2x.png</p>
<p>Call 044-2522-1234 or +91 98400 22222. CB Licence No: 11/2019</p>"""


def _internet(calls):
    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(str(req.url))
        if req.url.host == "places.googleapis.com":
            body = json.loads(req.content)
            assert req.headers["X-Goog-Api-Key"] == "test-key"
            if body.get("pageToken"):
                return httpx.Response(200, json={"places": PLACES[3:]})
            return httpx.Response(200, json={"places": PLACES[:3], "nextPageToken": "next"})
        if req.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /\n" if req.url.host == "secret.example" else "")
        if req.url.host == "baycustoms.example":
            return httpx.Response(200, html=CONTACT if "contact" in req.url.path else HOME)
        return httpx.Response(404)
    return handler


@pytest.fixture()
def internet(monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(sc, "new_client", lambda: httpx.Client(transport=httpx.MockTransport(_internet(calls))))
    monkeypatch.setattr(get_settings(), "google_places_api_key", "test-key")
    return calls


def test_read_website_takes_email_phone_services_licence():
    client = httpx.Client(transport=httpx.MockTransport(_internet([])))
    site = sc.read_website(client, "https://baycustoms.example")
    assert site["emails"] == ["ops@baycustoms.example"]
    assert "+919840022222" in site["phones"] and site["licence"] == "11/2019"
    assert site["services"] == ["Air Import", "Sea Export"]
    assert sc.read_website(client, "https://secret.example") == {"emails": [], "phones": [], "services": [], "licence": ""}


def test_a_run_adds_the_trade_and_fills_blanks_on_known_leads(client, db_session, internet):
    make_user(db_session, role=SUPER_ADMIN, email="sa-collect@x.com")
    login(client, "sa-collect@x.com")
    # Already known (from a call list) with no website / licence yet - must not be added twice.
    assert client.post("/api/v1/sales/leads", json={"company": "Sri Murugan Clearing Agency Pvt Ltd", "phone": "9840011111"}).status_code == 200
    r = client.post("/api/v1/sales/collect", json={"areas": ["Parrys"], "terms": ["customs broker"]})
    assert r.status_code == 200, r.text
    run = client.get("/api/v1/sales/collect").json()["runs"][0]
    assert run["status"] == "done", run
    assert run["searches"] == 2 and run["found"] == 3 and run["added"] == 2 and run["websites_checked"] == 2
    leads = {l["company"]: l for l in client.get("/api/v1/sales/leads?stage=").json()["leads"]}
    assert set(leads) == {"Bay Customs Brokers Pvt Ltd", "Sri Murugan Clearing Agency Pvt Ltd", "Secret Logistics"}
    bay = leads["Bay Customs Brokers Pvt Ltd"]
    assert bay["source"] == "agent" and bay["email"] == "ops@baycustoms.example" and bay["cb_license"] == "11/2019"
    assert bay["alt_phone"] == "+919840022222" and bay["area"] == "Parrys" and "Air Import" in bay["notes"]
    assert leads["Secret Logistics"]["email"] == ""                       # robots.txt said no
    known = leads["Sri Murugan Clearing Agency Pvt Ltd"]
    assert known["source"] == "manual" and known["address"].startswith("12 Armenian St")   # blanks filled
    assert not any("seaview" in c for c in internet)                      # not the trade: website never opened


def test_the_run_stops_at_the_search_limit(client, db_session, internet):
    make_user(db_session, role=SUPER_ADMIN, email="sa-cap@x.com")
    login(client, "sa-cap@x.com")
    client.post("/api/v1/sales/collect", json={"areas": ["Parrys", "Guindy"], "terms": ["customs broker", "cha"], "max_searches": 1})
    run = client.get("/api/v1/sales/collect").json()["runs"][0]
    assert run["searches"] == 1 and run["status"] == "done" and "limit" in " ".join(run["log"])


def test_only_a_super_admin_starts_it_and_only_with_a_key(client, db_session, monkeypatch):
    make_user(db_session, role=SALES, email="visha-c@axiora-sales.com")
    login(client, "visha-c@axiora-sales.com")
    monkeypatch.setattr(get_settings(), "google_places_api_key", "")
    status = client.get("/api/v1/sales/collect").json()
    assert status["configured"] is False and "Parrys" in status["areas"] and "key" not in json.dumps(status).lower().replace("google_places", "")
    assert client.post("/api/v1/sales/collect", json={}).status_code == 403
    client.post("/api/v1/auth/logout")
    make_user(db_session, role=SUPER_ADMIN, email="sa-nokey@x.com")
    login(client, "sa-nokey@x.com")
    assert client.post("/api/v1/sales/collect", json={}).status_code == 400


def test_import_fills_blanks_never_overwrites(client, db_session):
    make_user(db_session, role=SALES, email="visha-i@axiora-sales.com")
    login(client, "visha-i@axiora-sales.com")
    client.post("/api/v1/sales/leads", json={"company": "Alpha CHA", "phone": "9111111111", "email": "boss@alpha.example"})
    out = client.post("/api/v1/sales/leads/import", json={"source": "import", "leads": [
        {"company": "Alpha CHA Pvt Ltd", "cb_license": "22/2010", "email": "other@alpha.example"}]}).json()
    assert out["updated"] == 1 and out["added"] == 0
    lead = client.get("/api/v1/sales/leads?q=alpha").json()["leads"][0]
    assert lead["cb_license"] == "22/2010" and lead["email"] == "boss@alpha.example"
