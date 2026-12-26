"""2026-12-26: the leads map - a lead's place from its address, and the salesperson's own exact pin."""
from types import SimpleNamespace as NS

import pytest

from app.core.sales_geo import place
from app.models.sales import SalesActivity
from tests.test_sales import _as, _sales

BASE = "/api/v1/sales"


def _lead(**k):
    return NS(**{"id": "a1", "city": "Chennai", "area": "", "address": "", "pin_lat": None, "pin_lng": None, **k})


@pytest.mark.parametrize("lead,how,lat,lng", [
    (_lead(address="1, Linghi Chetty St, Parrys, Chennai 600001", area="Parrys"), "street", 13.0943, 80.2897),
    (_lead(area="Moore Street"), "street", 13.0940, 80.2909),
    (_lead(address="1, Beach Rd, Seethakadi Nagar, Chennai Port Trust, Chennai 600001"), "street", 13.0960, 80.2927),     # the old name of Rajaji Salai
    (_lead(address="2, 2nd Line Beach Rd, Chennai 600001"), "street", 13.0933, 80.2912),
    (_lead(area="Meenambakkam"), "area", 12.986, 80.176),
    (_lead(address="9, Some New Road, Chennai 600 017"), "pin_code", 13.041, 80.234),
    (_lead(address="Veerapuram (plus code 53HP+P52)", area="Morai"), "plus_code", 13.1793, 80.0853),
    (_lead(address="Mount (plus code X5XV+79V)"), "plus_code", 12.9981, 80.1934),        # just under the degree line
    (_lead(city="Bengaluru", area="Koramangala"), "area", 12.9335, 77.63),
    (_lead(area="Parrys", pin_lat=13.05, pin_lng=80.21), "pin", 13.05, 80.21),
])
def test_place_from_what_is_typed(lead, how, lat, lng):
    g = place(lead)
    assert g["how"] == how and abs(g["lat"] - lat) < .0018 and abs(g["lng"] - lng) < .0016


@pytest.mark.parametrize("lat,lng,zone", [(13.0943, 80.2897, "Parrys / George Town"), (13.1125, 80.2935, "Royapuram"), (12.986, 80.176, "Airport / Guindy"),
    (13.0245, 80.262, "Central / South Chennai"), (13.2044, 80.1244, "West / North Chennai"), (13.2, 77.69, "Bengaluru"), (28.6, 77.2, "")])
def test_zone_the_map_groups_it_under(lat, lng, zone):
    assert place(_lead(pin_lat=lat, pin_lng=lng))["zone"] == zone


def test_unknown_place_is_left_out_never_guessed():
    assert place(_lead()) is None                                      # only "Chennai" is not a place on a map
    assert place(_lead(address="Moorefield House")) is None            # part of a word is not the street
    assert place(_lead(city="Tuticorin", area="Parrys")) is None       # a Chennai area does not count elsewhere


def test_pin_set_removed_and_only_on_leads_you_may_change(client, db_session):
    me = _sales(client, db_session)
    lead = client.post(f"{BASE}/leads", json={"company": "Pin Cargo", "phone": "9840000081", "area": "Guindy"}).json()
    assert lead["geo"]["how"] == "area"
    r = client.put(f"{BASE}/leads/{lead['id']}/pin", json={"lat": 13.0111, "lng": 80.2222})
    assert r.json()["geo"] == {"lat": 13.0111, "lng": 80.2222, "how": "pin", "zone": "Airport / Guindy"}
    assert client.get(f"{BASE}/leads").json()["leads"][0]["geo"]["how"] == "pin"
    assert client.put(f"{BASE}/leads/{lead['id']}/pin", json={"lat": 51.5, "lng": 0.1}).status_code == 422
    assert db_session.query(SalesActivity).filter_by(lead_id=lead["id"], kind="edit").count() == 1
    _sales(client, db_session, email="other@axiora-sales.com", name="Other")
    assert client.put(f"{BASE}/leads/{lead['id']}/pin", json={"lat": 13.0, "lng": 80.0}).status_code == 403
    _as(client, me.email)
    assert client.delete(f"{BASE}/leads/{lead['id']}/pin").json()["geo"]["how"] == "area"


@pytest.mark.parametrize("q,found", [("7rays", True), ("7 rays", True), ("7-RAYS", True), ("7rayslog", True), ("9840000082", True), ("logistics rays", True),
    ("7raysx", False), ("parrys9840", False), ("...", False)])
def test_search_does_not_care_about_spaces(client, db_session, q, found):
    _sales(client, db_session)
    client.post(f"{BASE}/leads", json={"company": "7 RAYS LOGISTICS", "phone": "98400 00082", "area": "Parrys"})
    assert bool(client.get(f"{BASE}/leads", params={"q": q}).json()["leads"]) is found
