"""2026-12-25: Sales > Onboarding - one login only, the ERP password never comes back, the check counts what is there."""
import pytest

from app.core.config import get_settings
from app.models.custom_field import CustomField
from app.models.custom_field_reference import CustomFieldReferenceValue as Ref
from app.models.product_master import Product
from app.models.sales_onboarding import SalesOnboarding
from app.models.template_group import TemplateGroup
from app.models.user import SUPER_ADMIN, TENANT_ADMIN
from tests.conftest import login, make_tenant, make_user
from tests.test_sales import _as, _sales

URL = "/api/v1/sales/onboarding"
OWNER = "owner@axiora-sales.com"


@pytest.fixture(autouse=True)
def _set_owner(monkeypatch):
    monkeypatch.setattr(get_settings(), "sales_onboarding_owner", OWNER)


def _start(client, db):
    _sales(client, db, email=OWNER, name="Owner")
    lead = client.post("/api/v1/sales/leads", json={"company": "New CHA", "phone": "9840000071", "erp": "Live IMPEX"}).json()
    r = client.post(URL, json={"lead_id": lead["id"]})
    assert r.status_code == 200, r.text
    return r.json()


def _step(o, key):
    return next(s for s in o["steps"] if s["key"] == key)


def test_only_the_owner(client, db_session, monkeypatch):
    o = _start(client, db_session)
    assert client.get(f"{URL}/access").json() == {"allowed": True}
    _sales(client, db_session, email="visha@axiora-sales.com", level="admin")
    make_user(db_session, role=SUPER_ADMIN, email="sa@example.com")
    calls = [("get", URL, None), ("post", URL, {"lead_id": o["lead_id"]}), ("patch", f"{URL}/{o['id']}", {}), ("post", f"{URL}/{o['id']}/check", None),
             ("put", f"{URL}/{o['id']}/login", {"url": "https://erp.example", "username": "u", "password": "p"}),
             ("delete", f"{URL}/{o['id']}/login", None), ("put", f"{URL}/{o['id']}/confirm/test", {"done": True})]
    for who in ("visha@axiora-sales.com", "sa@example.com"):
        _as(client, who)
        assert client.get(f"{URL}/access").json() == {"allowed": False}
        for verb, url, body in calls:
            assert client.request(verb, url, json=body).status_code == 404, (who, verb, url)
    t = make_tenant(db_session)
    make_user(db_session, role=TENANT_ADMIN, tenant=t, email="ta@example.com")
    _as(client, "ta@example.com")
    assert client.get(URL).status_code == 403
    _as(client, OWNER)
    monkeypatch.setattr(get_settings(), "sales_onboarding_owner", "")
    assert client.get(URL).status_code == 404 and client.get(f"{URL}/access").json() == {"allowed": False}


def test_login_needs_nda_and_password_never_returned(client, db_session):
    o = _start(client, db_session)
    body = {"url": "https://erp.example", "username": "cargora", "password": "S3cret-xyz"}
    assert client.put(f"{URL}/{o['id']}/login", json=body).status_code == 400
    client.patch(f"{URL}/{o['id']}", json={"nda_signed_on": "2026-12-25"})
    assert client.put(f"{URL}/{o['id']}/login", json={**body, "url": "http://erp.example"}).status_code == 400
    r = client.put(f"{URL}/{o['id']}/login", json=body)
    assert r.json()["has_password"] and _step(r.json(), "erp_login")["status"] == "ready"
    for text in (r.text, client.get(URL).text, client.post(f"{URL}/{o['id']}/check").text):
        assert "S3cret" not in text and "encrypted" not in text
    saved = db_session.get(SalesOnboarding, o["id"]).erp_password_encrypted
    assert saved and "S3cret" not in saved
    client.put(f"{URL}/{o['id']}/login", json={**body, "password": ""})
    db_session.expire_all()
    assert db_session.get(SalesOnboarding, o["id"]).erp_password_encrypted == saved
    assert client.patch(f"{URL}/{o['id']}", json={"nda_signed_on": None}).status_code == 400
    assert client.delete(f"{URL}/{o['id']}/login").json()["has_password"] is False


def test_check_counts_only_this_customer(client, db_session):
    o = _start(client, db_session)
    assert client.post(URL, json={"lead_id": o["lead_id"]}).status_code == 409
    assert (o["ready"], o["total"], _step(o, "parties")["detail"]) == (0, 13, "Needs the Cargora account first")
    other, mine = make_tenant(db_session, "Other"), make_tenant(db_session, "New CHA")
    for t in (other, mine):
        db_session.add(Product(tenant_id=t.id, part_code="A", part_key="a", cth="85177990"))
    db_session.add_all([Product(tenant_id=other.id, part_code="B", part_key="b"),
                        Ref(owner_tenant_id=other.id, party_kind="address", match_value_1="X", resolved_value="Y")])
    g = TemplateGroup(tenant_id=mine.id, name="Air", mode="Air Import", status="approved")
    db_session.add(g)
    db_session.flush()
    port = CustomField(tenant_id=mine.id, group_id=g.id, label_name="Shipment Port Code", kind="lookup")
    db_session.add_all([port, CustomField(tenant_id=mine.id, group_id=g.id, label_name="Destination", kind="hardcoded", hardcoded_value="Chennai")])
    db_session.flush()
    db_session.add(Ref(custom_field_id=port.id, match_value_1="Chennai", resolved_value="INMAA4"))
    db_session.commit()
    o = client.patch(f"{URL}/{o['id']}", json={"tenant_id": mine.id, "streams": ["Air Import", "Sea Import"]}).json()
    assert _step(o, "templates")["detail"] == "No live template for Sea Import"
    o = client.patch(f"{URL}/{o['id']}", json={"streams": ["Air Import"]}).json()
    assert _step(o, "templates")["status"] == "ready"
    assert _step(o, "parties")["status"] == "missing"
    assert _step(o, "products")["detail"] == "1 product"
    assert _step(o, "codes")["detail"] == "Empty: customs house codes in Air"
    assert _step(o, "robot")["detail"] == "No ready script for Air"
    assert (_step(o, "fixed_values")["status"], _step(o, "fixed_values")["detail"]) == ("confirm", "1 fixed value in the templates")
    o = client.put(f"{URL}/{o['id']}/confirm/fixed_values", json={"done": True}).json()
    assert _step(o, "fixed_values")["status"] == "ready"
    assert client.put(f"{URL}/{o['id']}/confirm/products", json={"done": True}).status_code == 400
    o = client.patch(f"{URL}/{o['id']}", json={"tenant_id": other.id}).json()
    assert _step(o, "fixed_values")["confirmed"] is None                      # another account: confirm again
    o = client.patch(f"{URL}/{o['id']}", json={"erp": "eRoyal Impex"}).json()
    assert _step(o, "quotations")["status"] == "not_needed" and o["total"] == 12
    db_session.add(TemplateGroup(tenant_id=mine.id, name="Air out", mode="Air Export", status="approved"))
    db_session.commit()
    o = client.patch(f"{URL}/{o['id']}", json={"tenant_id": mine.id, "streams": ["Air Export"]}).json()
    assert _step(o, "codes")["status"] == "not_needed"                         # export templates have no code lists
