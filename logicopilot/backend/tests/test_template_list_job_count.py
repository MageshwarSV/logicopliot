"""All Templates shows how many jobs each template has run (job_count on the list)."""
from app.models.job import Job
from app.models.template_group import TemplateGroup
from app.models.user import SUPER_ADMIN
from tests.conftest import login, make_tenant, make_user


def test_list_carries_each_templates_job_count(client, db_session):
    t = make_tenant(db_session)
    busy = TemplateGroup(tenant_id=t.id, name="Air Import", status="approved", mode="Air Import")
    idle = TemplateGroup(tenant_id=t.id, name="Sea Export", status="draft", mode="Sea Export")
    db_session.add_all([busy, idle])
    db_session.commit()
    for i in range(3):
        db_session.add(Job(tenant_id=t.id, group_id=busy.id, reference=f"MAA/AI/{i}", status="extracted"))
    db_session.commit()

    admin = make_user(db_session, role=SUPER_ADMIN)
    assert login(client, admin.email).status_code == 200
    rows = {r["name"]: r for r in client.get("/api/v1/template-groups").json()}

    assert rows["Air Import"]["job_count"] == 3
    assert rows["Sea Export"]["job_count"] == 0


def test_a_template_with_jobs_cannot_be_deleted_but_an_unused_one_can(client, db_session):
    t = make_tenant(db_session)
    busy = TemplateGroup(tenant_id=t.id, name="Air Import", status="approved", mode="Air Import")
    idle = TemplateGroup(tenant_id=t.id, name="Old copy", status="draft", mode="Air Import")
    db_session.add_all([busy, idle])
    db_session.commit()
    db_session.add(Job(tenant_id=t.id, group_id=busy.id, reference="MAA/AI/1", status="extracted"))
    db_session.commit()
    busy_id, idle_id = busy.id, idle.id

    admin = make_user(db_session, role=SUPER_ADMIN)
    assert login(client, admin.email).status_code == 200

    r = client.delete(f"/api/v1/template-groups/{busy_id}", headers={"X-Requested-With": "XMLHttpRequest"})
    assert r.status_code == 409
    assert "1 job" in r.json()["detail"]
    db_session.expire_all()
    assert db_session.get(TemplateGroup, busy_id) is not None
    assert db_session.query(Job).filter(Job.group_id == busy_id).count() == 1

    r = client.delete(f"/api/v1/template-groups/{idle_id}", headers={"X-Requested-With": "XMLHttpRequest"})
    assert r.status_code == 204
