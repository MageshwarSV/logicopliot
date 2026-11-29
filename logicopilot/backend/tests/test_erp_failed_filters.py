"""ERP Failed Jobs: dated, ordered and counted on when the job was last SENT to the ERP (not on
arrival), and the Assigned To filter's "Unassigned" choice counts jobs with no operator."""
from datetime import datetime, timezone

from app.models.job import Job
from app.models.template_group import TemplateGroup
from tests.conftest import login, make_tenant, make_user


def _setup(db_session):
    tenant = make_tenant(db_session)
    group = TemplateGroup(tenant_id=tenant.id, name="Air Import", status="approved", mode="Air Import")
    db_session.add(group)
    db_session.commit()
    op = make_user(db_session, role="operator", tenant=tenant, email="failed-op@example.com", full_name="Jose")
    admin = make_user(db_session, role="tenant_admin", tenant=tenant, email="failed-ta@example.com")
    old_arrival = Job(  # arrived 1 Nov, failed in the ERP on 20 Nov, nobody assigned
        tenant_id=tenant.id, group_id=group.id, reference="JOB-OLDARR", status="extracted",
        gk2_status="failed", created_at=datetime(2026, 11, 1, 5, 0, tzinfo=timezone.utc),
        erp_submitted_at=datetime(2026, 11, 20, 6, 0, tzinfo=timezone.utc),
    )
    recent = Job(  # arrived and failed on 19 Nov, assigned to Jose
        tenant_id=tenant.id, group_id=group.id, reference="JOB-RECENT", status="extracted",
        gk2_status="failed", assigned_operator_id=op.id,
        created_at=datetime(2026, 11, 19, 5, 0, tzinfo=timezone.utc),
        erp_submitted_at=datetime(2026, 11, 19, 6, 0, tzinfo=timezone.utc),
    )
    db_session.add_all([old_arrival, recent])
    db_session.commit()
    return admin


def test_failed_window_is_the_erp_submission_date(client, db_session):
    admin = _setup(db_session)
    assert login(client, admin.email).status_code == 200
    r = client.get("/api/v1/jobs/category-counts", params={"date_from": "2026-11-20", "date_to": "2026-11-20"})
    assert r.status_code == 200 and r.json()["failed"] == 1
    rows = client.get("/api/v1/jobs", params={"category": "failed", "limit": 10}).json()
    assert [j["reference"] for j in rows] == ["JOB-OLDARR", "JOB-RECENT"]
    assert rows[0]["erp_submitted_at"]


def test_unassigned_filter_counts_jobs_with_no_operator(client, db_session):
    admin = _setup(db_session)
    assert login(client, admin.email).status_code == 200
    counts = lambda **p: client.get("/api/v1/jobs/category-counts", params=p).json()["failed"]
    assert counts() == 2
    assert counts(assigned_to="__unassigned__") == 1
    assert counts(assigned_to="Jose") == 1
