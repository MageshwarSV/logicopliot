"""Duplicate jobs (possible_duplicate): left out of the job counts on Production Support and
Finance, archived by themselves when their first job is fine, restored, and brought back when the
first job is deleted - app/core/duplicate_archive.py."""
import uuid
from datetime import date, datetime, timedelta, timezone

from app.core.billing import compute_usage
from app.core.duplicate_archive import archive_if_first_job_fine, archive_waiting
from app.core.support_alerts import set_config
from app.models.job import Job
from app.models.template_group import TemplateGroup
from app.models.user import SUPPORT, TENANT_ADMIN
from tests.conftest import login, make_tenant, make_user
from tests.test_duplicate_house_bill import _extract, _template

IST = timezone(timedelta(hours=5, minutes=30))


def _email(p):
    return f"{p}-{uuid.uuid4().hex[:8]}@example.com"


def _first_and_copy(db, *, first_status="completed", first_gk2=None):
    t = make_tenant(db, name=f"4S-{uuid.uuid4().hex[:4]}")
    g = TemplateGroup(tenant_id=t.id, name="Air import", status="approved", mode="Air Import")
    db.add(g)
    db.flush()
    now = datetime.now(timezone.utc)
    first = Job(tenant_id=t.id, group_id=g.id, reference="MAA/AI/38469/26-27", status=first_status,
                gk2_status=first_gk2, ai_submitted_at=now if first_status == "completed" else None)
    db.add(first)
    db.flush()
    copy = Job(tenant_id=t.id, group_id=g.id, reference="JOB-968E2E", status="possible_duplicate",
               duplicate_of_job_id=first.id)
    db.add(copy)
    db.commit()
    return t, g, first, copy


def test_a_flagged_copy_is_archived_when_its_first_job_is_fine(db_session):
    t = make_tenant(db_session)
    g, tdoc = _template(db_session, t)
    first = _extract(db_session, t, g, tdoc, "JOB-1", {"HBL No": "1810452346", "Invoice No": "INV-1"})
    second = _extract(db_session, t, g, tdoc, "JOB-2", {"HBL No": "1810452346", "Invoice No": "INV 1 rev"})
    assert second.status == "possible_duplicate" and second.duplicate_of_job_id == first.id
    assert second.archived_at is not None
    assert "JOB-1" in second.archived_note
    assert first.archived_at is None


def test_a_copy_of_a_failed_job_stays_for_a_person(db_session):
    _t, _g, _first, copy = _first_and_copy(db_session, first_status="extracted", first_gk2="failed")
    assert archive_if_first_job_fine(db_session, copy) is False
    assert copy.archived_at is None


def test_switched_off_nothing_is_archived_by_itself_but_the_button_still_does(db_session):
    _t, _g, _first, copy = _first_and_copy(db_session)
    set_config(db_session, None, None, auto_archive_duplicates=False)
    assert archive_if_first_job_fine(db_session, copy) is False
    out = archive_waiting(db_session)
    assert out["archived"] == 1 and out["references"] == ["JOB-968E2E"]
    db_session.refresh(copy)
    assert copy.archived_at is not None


def test_archived_copy_is_off_the_jobs_list_and_comes_back_when_its_first_job_is_deleted(client, db_session):
    t, _g, first, copy = _first_and_copy(db_session, first_status="extracted")
    archive_if_first_job_fine(db_session, copy)
    db_session.commit()
    admin = make_user(db_session, role=TENANT_ADMIN, tenant=t, email=_email("ta"))
    assert login(client, admin.email).status_code == 200
    refs = {r["reference"] for r in client.get("/api/v1/jobs").json()}
    assert "MAA/AI/38469/26-27" in refs and "JOB-968E2E" not in refs

    assert client.delete(f"/api/v1/jobs/{first.id}").status_code == 204
    db_session.expire_all()
    copy = db_session.get(Job, copy.id)
    assert copy.archived_at is None and copy.status == "possible_duplicate"
    refs = {r["reference"] for r in client.get("/api/v1/jobs").json()}
    assert "JOB-968E2E" in refs


def test_production_support_counts_leave_duplicates_out_and_lists_them_apart(client, db_session):
    _t, _g, first, copy = _first_and_copy(db_session)
    archive_if_first_job_fine(db_session, copy)
    db_session.commit()
    u = make_user(db_session, role=SUPPORT, email=_email("sup"), full_name="Desk One")
    assert login(client, u.email).status_code == 200
    today = datetime.now(IST).date().isoformat()
    period = {"date_from": today, "date_to": today}

    tiles = client.get("/api/v1/support/overview", params=period).json()["tiles"]
    assert tiles["total_jobs"] == 1 and tiles["submitted"] == 1
    assert tiles["duplicate_jobs"] == 1 and tiles["duplicate_archived"] == 1 and tiles["duplicate_waiting"] == 0

    jobs = client.get("/api/v1/support/jobs", params=period).json()
    assert [r["reference"] for r in jobs["items"]] == ["MAA/AI/38469/26-27"]
    dups = client.get("/api/v1/support/jobs", params={**period, "view": "duplicates"}).json()["items"]
    assert [(r["reference"], r["duplicate_of"], r["archived"]) for r in dups] == [("JOB-968E2E", "MAA/AI/38469/26-27", True)]

    customers = client.get("/api/v1/support/customers", params=period).json()["items"]
    assert sum(c["jobs"] for c in customers) == 1

    assert client.post(f"/api/v1/support/jobs/{copy.id}/restore").status_code == 200
    dups = client.get("/api/v1/support/jobs", params={**period, "view": "duplicates"}).json()["items"]
    assert dups[0]["archived"] is False
    assert client.post(f"/api/v1/support/jobs/{copy.id}/restore").status_code == 400


def test_support_setting_switches_auto_archive(client, db_session):
    u = make_user(db_session, role=SUPPORT, email=_email("sup"))
    assert login(client, u.email).status_code == 200
    assert client.get("/api/v1/support/settings").json()["auto_archive_duplicates"] is True
    body = client.put("/api/v1/support/settings", json={"auto_archive_duplicates": False}).json()
    assert body["auto_archive_duplicates"] is False


def test_finance_job_count_leaves_duplicates_out(db_session):
    t, _g, _first, _copy = _first_and_copy(db_session)
    today = datetime.now(IST).date()
    usage = compute_usage(db_session, t.id, date(today.year, today.month, 1))
    assert usage.total_jobs == 1
