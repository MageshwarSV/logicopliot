"""A Tenant Admin moves a user between Gate Keeper 1 (operator), Gate Keeper 2, Manager and Tenant Admin, and a
Manager works only the templates assigned to it (2026-12-06)."""
from app.models.template_group import TemplateGroup
from app.models.user import User
from app.models.user_template import assigned_group_ids
from tests.conftest import login, make_tenant, make_user


def _group(db_session, tenant, name="Sea Import"):
    g = TemplateGroup(tenant_id=tenant.id, name=name, status="approved")
    db_session.add(g)
    db_session.commit()
    db_session.refresh(g)
    return g


def test_operator_becomes_manager_only_with_templates(client, db_session):
    tenant = make_tenant(db_session)
    ta = make_user(db_session, role="tenant_admin", tenant=tenant, email="ta-rc1@example.com")
    op = make_user(db_session, role="operator", tenant=tenant, email="op-rc1@example.com")
    g = _group(db_session, tenant)
    login(client, ta.email)

    assert client.patch(f"/api/v1/users/{op.id}", json={"role": "manager"}).status_code == 400
    resp = client.patch(f"/api/v1/users/{op.id}", json={"role": "manager", "template_ids": [g.id]})
    assert resp.status_code == 200, resp.text
    db_session.expire_all()
    assert db_session.get(User, op.id).role == "manager"
    assert assigned_group_ids(db_session, op.id) == [g.id]


def test_manager_needs_at_least_one_template(client, db_session):
    tenant = make_tenant(db_session)
    ta = make_user(db_session, role="tenant_admin", tenant=tenant, email="ta-rc4@example.com")
    _group(db_session, tenant)
    login(client, ta.email)

    resp = client.post("/api/v1/users", json={"email": "mg-rc4@example.com", "password": "Password123",
                                              "full_name": "M", "role": "manager"})
    assert resp.status_code == 400


def test_manager_becomes_gk2_needs_a_mode(client, db_session):
    tenant = make_tenant(db_session)
    ta = make_user(db_session, role="tenant_admin", tenant=tenant, email="ta-rc2@example.com")
    mg = make_user(db_session, role="manager", tenant=tenant, email="mg-rc2@example.com")
    login(client, ta.email)

    assert client.patch(f"/api/v1/users/{mg.id}", json={"role": "gk2"}).status_code == 400
    resp = client.patch(f"/api/v1/users/{mg.id}", json={"role": "gk2", "modes": ["Sea Import"]})
    assert resp.status_code == 200, resp.text
    db_session.expire_all()
    u = db_session.get(User, mg.id)
    assert u.role == "gk2" and u.assigned_modes == ["Sea Import"]


def test_tenant_admin_can_make_a_manager_a_tenant_admin(client, db_session):
    """2026-12-12: a Manager / Gate Keeper can be made a Tenant Admin of the same company; its
    templates, modes and operator list no longer matter and the custom type is dropped."""
    tenant = make_tenant(db_session)
    ta = make_user(db_session, role="tenant_admin", tenant=tenant, email="ta-rc3@example.com")
    mg = make_user(db_session, role="manager", tenant=tenant, email="mg-rc3@example.com")
    mg.assigned_modes = ["Sea Import"]
    db_session.commit()
    login(client, ta.email)

    resp = client.patch(f"/api/v1/users/{mg.id}", json={"role": "tenant_admin"})
    assert resp.status_code == 200, resp.text
    db_session.expire_all()
    u = db_session.get(User, mg.id)
    assert u.role == "tenant_admin" and u.tenant_id == tenant.id and u.assigned_modes is None
    # From now on only the Super Admin changes it.
    assert client.patch(f"/api/v1/users/{mg.id}", json={"role": "manager"}).status_code == 403


def test_a_user_cannot_be_made_super_admin(client, db_session):
    tenant = make_tenant(db_session)
    ta = make_user(db_session, role="tenant_admin", tenant=tenant, email="ta-rc5@example.com")
    op = make_user(db_session, role="operator", tenant=tenant, email="op-rc5@example.com")
    login(client, ta.email)

    assert client.patch(f"/api/v1/users/{op.id}", json={"role": "super_admin"}).status_code == 400
    db_session.expire_all()
    assert db_session.get(User, op.id).role == "operator"
