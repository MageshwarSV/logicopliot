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
