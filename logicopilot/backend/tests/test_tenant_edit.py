"""Super Admin > Tenants > Edit tenant: name (unique), head office city, address and state
(the same billing address / state the tax invoice uses). Tenant Admins cannot change these."""
import uuid

from app.models.user import SUPER_ADMIN, TENANT_ADMIN
from tests.conftest import login, make_tenant, make_user


def test_super_admin_edits_name_city_address_state(client, db_session):
    t = make_tenant(db_session, name=f"Old-{uuid.uuid4().hex[:5]}")
    other = make_tenant(db_session, name=f"Taken-{uuid.uuid4().hex[:5]}")
    sa = make_user(db_session, role=SUPER_ADMIN, email=f"sa-{uuid.uuid4().hex[:5]}@x.com")
    login(client, sa.email)
    r = client.patch(f"/api/v1/tenants/{t.id}", json={"name": "  4S Logistics Pvt Ltd ", "hq_city": "Chennai",
                                                       "billing_address": "No 53, Rowther Chambers", "billing_state_code": "33"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["name"] == "4S Logistics Pvt Ltd" and d["hq_city"] == "Chennai"
    assert d["billing_state_code"] == "33" and d["billing_state_name"] and d["billing_address"].startswith("No 53")
    assert client.patch(f"/api/v1/tenants/{t.id}", json={"name": other.name.upper()}).status_code == 409
    assert client.patch(f"/api/v1/tenants/{t.id}", json={"name": "  "}).status_code == 422
    assert client.patch(f"/api/v1/tenants/{t.id}", json={"billing_state_code": "99"}).status_code == 422
    # the tax invoice reads the same values
    bd = client.get(f"/api/v1/tenants/{t.id}/billing-details").json()
    assert bd["billing_state_code"] == "33" and bd["billing_address"].startswith("No 53")


def test_tenant_admin_cannot_change_name_or_address(client, db_session):
    t = make_tenant(db_session, name=f"T-{uuid.uuid4().hex[:5]}")
    ta = make_user(db_session, role=TENANT_ADMIN, tenant=t, email=f"ta-{uuid.uuid4().hex[:5]}@x.com")
    login(client, ta.email)
    assert client.patch(f"/api/v1/tenants/{t.id}", json={"name": "Mine"}).status_code == 403
    assert client.patch(f"/api/v1/tenants/{t.id}", json={"allowed_modes": []}).status_code == 200   # unchanged rights


def test_new_tenant_with_city_and_state(client, db_session):
    sa = make_user(db_session, role=SUPER_ADMIN, email=f"sa2-{uuid.uuid4().hex[:5]}@x.com")
    login(client, sa.email)
    r = client.post("/api/v1/tenants", json={"name": f"New-{uuid.uuid4().hex[:5]}", "hq_city": "Bengaluru", "billing_state_code": "29"})
    assert r.status_code in (200, 201), r.text
    assert r.json()["hq_city"] == "Bengaluru" and r.json()["billing_state_name"]
    assert client.post("/api/v1/tenants", json={"name": f"Bad-{uuid.uuid4().hex[:5]}", "billing_state_code": "99"}).status_code == 422
