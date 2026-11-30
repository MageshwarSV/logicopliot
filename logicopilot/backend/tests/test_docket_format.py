"""Which paper docket a template prints (TemplateGroup.docket_format, 30 Nov 2026).
None is the default - no docket - and it is set on Document Processing by a Super Admin."""
from app.models.job import Job
from app.models.template_group import TemplateGroup
from tests.conftest import login, make_user
from tests.test_duplicate_email_scoping import _group, _tenant


def test_a_new_template_has_no_docket(db_session):
    tenant = _tenant(db_session)
    g = TemplateGroup(tenant_id=tenant.id, name="Sea Import", status="approved", mode="Sea Import")
    db_session.add(g)
    db_session.commit()
    assert g.docket_format is None


def test_super_admin_sets_and_clears_the_docket(client, db_session):
    tenant = _tenant(db_session)
    g = _group(db_session, tenant, name="Air Export", mode="Air Export")
    sa = make_user(db_session, role="super_admin", tenant=None, email="sa-dk@example.com")
    login(client, sa.email)

    r = client.patch(f"/api/v1/template-groups/{g.id}/processing-settings", json={"docket_format": "air_export"})
    assert r.status_code == 200 and r.json()["docket_format"] == "air_export"
    assert client.patch(f"/api/v1/template-groups/{g.id}/processing-settings",
                        json={"docket_format": "yellow"}).status_code == 422
    r = client.patch(f"/api/v1/template-groups/{g.id}/processing-settings", json={"docket_format": "none"})
    assert r.json()["docket_format"] is None


def test_a_tenant_admin_cannot_set_it(client, db_session):
    tenant = _tenant(db_session)
    g = _group(db_session, tenant, name="Air Export", mode="Air Export")
    ta = make_user(db_session, role="tenant_admin", tenant=tenant, email="ta-dk@example.com")
    login(client, ta.email)
    assert client.patch(f"/api/v1/template-groups/{g.id}/processing-settings",
                        json={"docket_format": "air_export"}).status_code == 403


def test_the_job_says_which_docket_it_has(client, db_session):
    tenant = _tenant(db_session)
    g = _group(db_session, tenant, name="Sea Export", mode="Sea Export")
    g.docket_format = "sea_export"
    job = Job(tenant_id=tenant.id, group_id=g.id, reference="JOB-DK1", status="extracted")
    db_session.add(job)
    db_session.commit()
    op = make_user(db_session, role="operator", tenant=tenant, email="op-dk@example.com")
    login(client, op.email)
    assert client.get(f"/api/v1/jobs/{job.id}").json()["docket_format"] == "sea_export"
