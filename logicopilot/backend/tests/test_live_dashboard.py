"""Live dashboard (Tenant Admin > Live) and its TV screen links."""
from datetime import datetime, timedelta, timezone

from app.core import live_dashboard as ld
from app.models.job import Job, JobFieldValue
from app.models.template_group import TemplateGroup
from app.models.user import TENANT_ADMIN
from tests.conftest import login, make_tenant, make_user


def _setup(db):
    t = make_tenant(db)
    g = TemplateGroup(tenant_id=t.id, name="Air Import", status="approved", mode="Air Import")
    db.add(g)
    db.commit()
    now = datetime.now(timezone.utc)
    done = Job(tenant_id=t.id, group_id=g.id, reference="A", status="completed", erp_status="ok",
               erp_submitted_at=now, erp_first_submitted_at=now, gk2_status="submitted",
               erp_captured={"ERP_Job_No": {"value": "MAA/AI/1/26-27"}})
    failed = Job(tenant_id=t.id, group_id=g.id, reference="B", status="failed", erp_status="failed")
    soon = Job(tenant_id=t.id, group_id=g.id, reference="C", status="failed",
               eta_date=(now + timedelta(hours=5, minutes=30)).date().isoformat())
    db.add_all([done, failed, soon])
    db.commit()
    db.add(JobFieldValue(tenant_id=t.id, job_id=done.id, label_name="Importer Name", extracted_value="NOKIA SOLUTIONS"))
    db.commit()
    return t


def test_today_received_done_attention_and_top_clients(db_session):
    t = _setup(db_session)
    ld._cache.clear()
    out = ld.live(db_session, t.id)
    assert out["received"] == 3 and out["done"] == 1
    assert out["received_by_stream"] == {"Air Import": 3} and out["done_by_branch"] == {"MAA": 1}
    assert out["attention"]["not_entered"] == 2 and out["attention"]["arriving_soon"] == 1
    assert out["week"][-1]["received"] == 3 and out["week"][-1]["done"] == 1
    assert "top_clients" in out and "top_clients" not in ld.for_tv(out)


def test_a_tv_link_shows_counts_without_login_and_stops_when_switched_off(client, db_session):
    t = _setup(db_session)
    ld._cache.clear()
    admin = make_user(db_session, role=TENANT_ADMIN, tenant=t)
    assert login(client, admin.email).status_code == 200
    assert client.get("/api/v1/live-dashboard").json()["received"] == 3
    made = client.post("/api/v1/live-dashboard/screens", json={"name": "Floor TV"}).json()
    token = made["token"]
    client.post("/api/v1/auth/logout")
    client.cookies.clear()
    tv = client.get(f"/api/v1/public/tv/{token}")
    assert tv.status_code == 200 and tv.json()["received"] == 3 and "top_clients" not in tv.json()
    assert tv.json()["screen"] == "Floor TV"
    login(client, admin.email)
    renewed = client.post(f"/api/v1/live-dashboard/screens/{made['id']}/renew").json()
    assert client.get(f"/api/v1/public/tv/{token}").status_code == 404                  # the old link stops at once
    assert client.get(f"/api/v1/public/tv/{renewed['token']}").status_code == 200
    client.patch(f"/api/v1/live-dashboard/screens/{made['id']}", json={"enabled": False})
    assert client.get(f"/api/v1/public/tv/{renewed['token']}").status_code == 404
    listed = client.get("/api/v1/live-dashboard/screens").json()["screens"]
    assert listed[0]["name"] == "Floor TV" and "token" not in listed[0]
