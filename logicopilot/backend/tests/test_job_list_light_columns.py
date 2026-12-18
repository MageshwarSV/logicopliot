"""The job list, its badge counts and the notifications never pull the jobs' large columns.

18 Dec 2026: the sidebar badges (~27,000 calls a day) and the Jobs list loaded every job in full -
the reading's data and the ERP robot's log are ~75% of a job row - only to count them or show a
page of 25. That re-sent ~500 GB a day from the database server until it hit its bandwidth cap
and production stopped. The rows are the same; the large columns stay in the database.
"""
from __future__ import annotations

from sqlalchemy import event

from app.models.job import Job, JobDocument
from app.models.template_document import TemplateDocument
from app.models.template_group import TemplateGroup
from app.models.user import TENANT_ADMIN
from tests.conftest import login, make_tenant, make_user

BIG = {"log": "x" * 50_000}
BIG_LOG = ["x" * 50_000]


def _jobs(db_session):
    t = make_tenant(db_session, name="4S")
    g = TemplateGroup(tenant_id=t.id, name="Sea Import", status="approved", mode="Sea Import")
    db_session.add(g)
    db_session.commit()
    inv = TemplateDocument(tenant_id=t.id, group_id=g.id, name="Invoice", is_required=True)
    db_session.add(inv)
    db_session.commit()
    for i, (status, extra) in enumerate([("extracted", {}), ("failed", {}), ("draft", {}),
                                         ("extracted", {"gk2_status": "failed"}), ("extracted", {})]):
        job = Job(tenant_id=t.id, group_id=g.id, reference=f"JOB-{i}", status=status,
                  extracted_keyouted_data=BIG, erp_log=BIG_LOG, auto_erp_note="n" * 5000, **extra)
        db_session.add(job)
        db_session.commit()
        if i != 4:                                   # JOB-4 has no invoice: missing documents
            db_session.add(JobDocument(tenant_id=t.id, job_id=job.id, template_document_id=inv.id,
                                       file_path=f"uploads/{i}.pdf", extracted_json=BIG))
    db_session.commit()
    admin = make_user(db_session, role=TENANT_ADMIN, tenant=t)
    return t, admin


def _watch(db_session):
    seen: list[str] = []
    engine = db_session.get_bind()

    def before(conn, cursor, statement, params, context, executemany):
        if "FROM jobs" in statement or "FROM job_documents" in statement:
            seen.append(statement)

    event.listen(engine, "before_cursor_execute", before)
    return seen, lambda: event.remove(engine, "before_cursor_execute", before)


def _calls(client):
    return {
        "counts": client.get("/api/v1/jobs/category-counts").json(),
        "new": [j["reference"] for j in client.get("/api/v1/jobs", params={"limit": 25, "offset": 0, "category": "new"}).json()],
        "missing": [j["reference"] for j in client.get("/api/v1/jobs", params={"limit": 25, "offset": 0, "category": "missing"}).json()],
        "failed": sorted(j["reference"] for j in client.get("/api/v1/jobs", params={"category": "failed"}).json()),
        "all": sorted(j["reference"] for j in client.get("/api/v1/jobs").json()),
        "notifications": client.get("/api/v1/notifications").status_code,
    }


def test_badges_list_and_notifications_leave_the_large_columns_in_the_database(client, db_session, monkeypatch):
    from app.api.v1 import jobs as jobs_api

    t, admin = _jobs(db_session)
    assert login(client, admin.email).status_code == 200
    monkeypatch.setattr(jobs_api, "_LIST_DEFERRED", ())           # as before the change (jobs)
    before = _calls(client)
    monkeypatch.undo()
    seen, stop = _watch(db_session)
    try:
        after = _calls(client)
    finally:
        stop()
    assert after == before                                         # the same badges, lists and pages
    assert before["counts"]["failed"] == 2 and len(before["all"]) == 5 and before["notifications"] == 200
    assert before["missing"] == ["JOB-4"] and "JOB-0" in before["new"]
    assert seen, "the jobs table was never read"
    for sql in seen:
        assert "jobs.erp_log" not in sql and "jobs.extracted_keyouted_data" not in sql, sql[:300]
        assert "jobs.auto_erp_note" not in sql and "job_documents.extracted_json" not in sql, sql[:300]


def test_a_job_s_own_screen_still_gets_its_large_columns(client, db_session):
    t, admin = _jobs(db_session)
    assert login(client, admin.email).status_code == 200
    job = db_session.query(Job).filter(Job.reference == "JOB-0").one()
    r = client.get(f"/api/v1/jobs/{job.id}")
    assert r.status_code == 200, r.text
    db_session.expire_all()
    assert db_session.get(Job, job.id).erp_log == BIG_LOG          # untouched, still there for the job screen


def test_the_duplicate_mails_list_reads_its_jobs_once_and_light(client, db_session):
    """18 Dec 2026: the list (polled every 30 s per open tab, only to count it) loaded each held
    mail's job in full and all of its field values, one job at a time - ~20 Mbit/s."""
    from app.api.v1 import duplicate_emails as dup_api
    from app.models.duplicate_email import DuplicateEmail
    from app.models.erp_script import ErpScript
    from app.models.job import JobFieldValue

    t, admin = _jobs(db_session)
    jobs = db_session.query(Job).order_by(Job.reference).all()
    db_session.add(ErpScript(tenant_id=t.id, name="Entry", url="https://erp", status="ready",
                             template_ids=[jobs[0].group_id], branch_field="Destination"))
    for i, j in enumerate(jobs):
        db_session.add(JobFieldValue(tenant_id=t.id, job_id=j.id, label_name="Destination",
                                     extracted_value=("Chennai" if i % 2 else "Bangalore")))
        db_session.add(JobFieldValue(tenant_id=t.id, job_id=j.id, label_name="Invoice No", extracted_value="INV"))
        db_session.add(DuplicateEmail(message_id=f"<m{i}@x>", tenant_id=t.id, group_id=j.group_id,
                                      sender="a@b.com", subject=f"PRE ALERT {i}", bl_number=f"BL{i}",
                                      status="pending", original_job_id=j.id, original_reference=j.reference))
    db_session.commit()
    assert login(client, admin.email).status_code == 200
    rows = db_session.query(DuplicateEmail).all()
    one_by_one = {r.id: dup_api._original_extras(db_session, r) for r in rows}   # the old way
    db_session.expire_all()
    seen: list[str] = []
    engine = db_session.get_bind()

    def before(conn, cursor, statement, params, context, executemany):
        seen.append(" ".join(statement.split()))

    event.listen(engine, "before_cursor_execute", before)
    try:
        got = client.get("/api/v1/duplicate-emails")
    finally:
        event.remove(engine, "before_cursor_execute", before)
    assert got.status_code == 200, got.text
    by_id = {r["id"]: r for r in got.json()}
    assert len(by_id) == 5
    for rid, extras in one_by_one.items():
        assert by_id[rid]["erp_branch"] == extras["erp_branch"] and by_id[rid]["assigned_to"] == extras["assigned_to"]
    assert {r["erp_branch"] for r in by_id.values()} == {"Chennai", "Bangalore"}
    per_job = [s for s in seen if "FROM job_field_values WHERE job_field_values.job_id = ?" in s
               or "FROM jobs WHERE jobs.id = ?" in s]
    assert per_job == []                                       # one query for all, not one per mail
    assert not [s for s in seen if "jobs.erp_log" in s or "jobs.extracted_keyouted_data" in s]
