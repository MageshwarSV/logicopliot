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


OSM = [{"type": "node", "id": 101, "tags": {"name": "Harbour Cargo Movers", "phone": "+91 44 2590 1111", "addr:street": "Rajaji Salai",
                                            "addr:suburb": "Parrys", "addr:city": "Chennai", "website": "https://harbour.example"}},
       {"type": "way", "id": 202, "center": {}, "tags": {"name": "Bay Customs Brokers Pvt Ltd"}},           # also on Google
       {"type": "node", "id": 303, "tags": {"name": "Saravana Bhavan"}}]                                    # not the trade


def _internet(calls):
    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(str(req.url))
        if req.url.host == "overpass-api.de":
            assert b"out%3Ajson" in req.content or b"out:json" in req.content
            return httpx.Response(200, json={"elements": OSM})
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
    r = client.post("/api/v1/sales/collect", json={"areas": ["Parrys"], "terms": ["customs broker"], "sources": ["google"]})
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
    client.post("/api/v1/sales/collect", json={"areas": ["Parrys", "Guindy"], "terms": ["customs broker", "cha"], "max_searches": 1, "sources": ["google"]})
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
    assert client.post("/api/v1/sales/collect", json={"sources": ["google"]}).status_code == 400   # no key


def test_openstreetmap_needs_no_key_and_google_stops_at_the_free_month(client, db_session, internet, monkeypatch):
    from app.models.sales import SalesCollectRun

    make_user(db_session, role=SUPER_ADMIN, email="sa-osm@x.com")
    login(client, "sa-osm@x.com")
    monkeypatch.setattr(get_settings(), "google_places_api_key", "")
    assert client.post("/api/v1/sales/collect", json={}).status_code == 200          # google dropped, OSM runs
    run = client.get("/api/v1/sales/collect").json()["runs"][0]
    assert run["status"] == "done" and run["sources"] == ["osm"] and run["searches"] == 0 and run["added"] == 2, run
    harbour = client.get("/api/v1/sales/leads?q=harbour").json()["leads"][0]
    assert harbour["area"] == "Parrys" and harbour["source_ref"].startswith("https://www.openstreetmap.org/node/101")
    assert not any("places.googleapis.com" in c for c in internet)
    # The month's free Google searches are used up -> Google alone is refused, never paid for.
    monkeypatch.setattr(get_settings(), "google_places_api_key", "test-key")
    monkeypatch.setattr(get_settings(), "sales_collect_monthly_searches", 5)
    db_session.add(SalesCollectRun(status="done", started_by_name="x", areas=[], terms=[], sources=["google"], searches=5, log=[]))
    db_session.commit()
    status = client.get("/api/v1/sales/collect").json()
    assert status["used_this_month"] == 5 and status["left_this_month"] == 0
    r = client.post("/api/v1/sales/collect", json={"sources": ["google"]})
    assert r.status_code == 400 and "used up" in r.json()["detail"]


def _licence_pdf() -> bytes:
    import pymupdf

    doc = pymupdf.open()
    page = doc.new_page()
    rows = [["S.No", "Name of the Customs Broker", "CB Licence No", "Address"],
            ["1", "Bay Customs Brokers Pvt Ltd", "R-11/2019", "12 Armenian St, Chennai"],
            ["2", "Delta Clearing Agency", "R-07/2004", "Mannady, Chennai"]]
    x0, y0, widths, h = 40, 60, [40, 200, 100, 180], 24
    for r, cells in enumerate(rows):
        x = x0
        for c, w in zip(cells, widths):
            page.draw_rect(pymupdf.Rect(x, y0 + r * h, x + w, y0 + (r + 1) * h), color=(0, 0, 0), width=0.8)
            page.insert_text((x + 3, y0 + r * h + 16), c, fontsize=8)
            x += w
    return doc.tobytes()


def test_the_customs_licence_list_pdf_becomes_rows_and_fills_licences(client, db_session):
    make_user(db_session, role=SALES, email="visha-pdf@axiora-sales.com")
    login(client, "visha-pdf@axiora-sales.com")
    client.post("/api/v1/sales/leads", json={"company": "Bay Customs Brokers", "phone": "9444000009"})
    r = client.post("/api/v1/sales/leads/parse-pdf", files={"file": ("cb-list.pdf", _licence_pdf(), "application/pdf")})
    assert r.status_code == 200, r.text
    rows = r.json()["rows"]
    assert [x["company"] for x in rows] == ["Bay Customs Brokers Pvt Ltd", "Delta Clearing Agency"]
    assert rows[0]["cb_license"] == "R-11/2019" and rows[1]["address"] == "Mannady, Chennai"
    out = client.post("/api/v1/sales/leads/import", json={"source": "import", "leads": rows}).json()
    assert out == {**out, "added": 1, "updated": 1}
    bay = client.get("/api/v1/sales/leads?q=bay").json()["leads"][0]
    assert bay["cb_license"] == "R-11/2019" and bay["phone"] == "9444000009"
    bad = client.post("/api/v1/sales/leads/parse-pdf", files={"file": ("x.pdf", b"not a pdf", "application/pdf")})
    assert bad.status_code == 400


def test_import_fills_blanks_never_overwrites(client, db_session):
    make_user(db_session, role=SALES, email="visha-i@axiora-sales.com")
    login(client, "visha-i@axiora-sales.com")
    client.post("/api/v1/sales/leads", json={"company": "Alpha CHA", "phone": "9111111111", "email": "boss@alpha.example"})
    out = client.post("/api/v1/sales/leads/import", json={"source": "import", "leads": [
        {"company": "Alpha CHA Pvt Ltd", "cb_license": "22/2010", "email": "other@alpha.example"}]}).json()
    assert out["updated"] == 1 and out["added"] == 0
    lead = client.get("/api/v1/sales/leads?q=alpha").json()["leads"][0]
    assert lead["cb_license"] == "22/2010" and lead["email"] == "boss@alpha.example"


def test_a_pasted_list_fills_erp_jobs_interest_on_a_known_lead(client, db_session):
    make_user(db_session, role=SALES, email="paste-more@x.com")
    login(client, "paste-more@x.com")
    client.post("/api/v1/sales/leads/import", json={"leads": [{"company": "Babuji Jet Sea Freights Pvt Ltd", "area": "Teynampet"}]})
    out = client.post("/api/v1/sales/leads/import", json={"leads": [{
        "company": "BABUJI JET SEA FREIGHTS PVT LTD", "phone": "9840098432", "contact_name": "Mr. Shakthivel", "contact_role": "MD/CEO",
        "erp": "", "jobs_month": 100, "interest": "hot", "notes": "20-30 pages a job, up to 100"}]}).json()
    assert out["updated"] == 1
    lead = client.get("/api/v1/sales/leads", params={"q": "babuji"}).json()["leads"][0]
    assert lead["jobs_total"] == 100 and lead["interest"] == "hot" and lead["focus"] and lead["contact_role"] == "MD/CEO"
    assert "20-30 pages" in lead["notes"] and lead["phone"] == "9840098432"
