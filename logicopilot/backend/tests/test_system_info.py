"""Super Admin dashboard: build / runtime facts - Super Admin only, no secrets."""
import uuid

from app.models.user import SUPER_ADMIN, TENANT_ADMIN
from tests.conftest import login, make_tenant, make_user


def test_system_info_for_super_admin_only(client, db_session):
    t = make_tenant(db_session, name=f"S-{uuid.uuid4().hex[:5]}")
    ta = make_user(db_session, role=TENANT_ADMIN, tenant=t, email=f"ta-{uuid.uuid4().hex[:5]}@x.com")
    login(client, ta.email)
    assert client.get("/api/v1/system-info").status_code == 403
    client.post("/api/v1/auth/logout")
    sa = make_user(db_session, role=SUPER_ADMIN, email=f"sa-{uuid.uuid4().hex[:5]}@x.com")
    login(client, sa.email)
    r = client.get("/api/v1/system-info")
    assert r.status_code == 200
    d = r.json()
    assert {"build", "migration", "process_role", "ai", "switches"} <= set(d)
    body = r.text.lower()
    assert "secret" not in body and "password" not in body and "api_key" not in body
