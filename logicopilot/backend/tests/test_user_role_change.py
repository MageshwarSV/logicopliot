"""A Tenant Admin moves a user between Gate Keeper 1 (operator), Gate Keeper 2 and Manager (2026-12-06)."""
from app.models.user import User
from tests.conftest import login, make_tenant, make_user


def _ta(db_session, tenant, email):
    ta = make_user(db_session, role="tenant_admin", tenant=tenant, email=email)
    return ta


def test_operator_becomes_manager_and_loses_modes(client, db_session):
    tenant = make_tenant(db_session)
    ta = _ta(db_session, tenant, "ta-rc1@example.com")
    op = make_user(db_session, role="operator", tenant=tenant, email="op-rc1@example.com")
    op.assigned_modes = ["Air Import"]
    db_session.commit()
    login(client, ta.email)

    resp = client.patch(f"/api/v1/users/{op.id}", json={"role": "manager"})
    assert resp.status_code == 200, resp.text
    db_session.expire_all()
    u = db_session.get(User, op.id)
    assert u.role == "manager"
    assert not u.assigned_modes


def test_manager_becomes_gk2_needs_a_mode(client, db_session):
    tenant = make_tenant(db_session)
    ta = _ta(db_session, tenant, "ta-rc2@example.com")
    mg = make_user(db_session, role="manager", tenant=tenant, email="mg-rc2@example.com")
    login(client, ta.email)

    assert client.patch(f"/api/v1/users/{mg.id}", json={"role": "gk2"}).status_code == 400
    resp = client.patch(f"/api/v1/users/{mg.id}", json={"role": "gk2", "modes": ["Sea Import"]})
    assert resp.status_code == 200, resp.text
    db_session.expire_all()
    u = db_session.get(User, mg.id)
    assert u.role == "gk2" and u.assigned_modes == ["Sea Import"]


def test_tenant_admin_cannot_make_a_tenant_admin(client, db_session):
    tenant = make_tenant(db_session)
    ta = _ta(db_session, tenant, "ta-rc3@example.com")
    op = make_user(db_session, role="operator", tenant=tenant, email="op-rc3@example.com")
    login(client, ta.email)

    assert client.patch(f"/api/v1/users/{op.id}", json={"role": "tenant_admin"}).status_code == 400
    db_session.expire_all()
    assert db_session.get(User, op.id).role == "operator"
