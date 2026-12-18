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


def _checked_jobs(db_session):
    """Extracted jobs with a cross-document check (matching / mismatching / accepted) and a
    self-checking AI field, on a template with a Shipment Type."""
    from app.models.cross_doc_link import CrossDocLink
    from app.models.custom_field import CustomField
    from app.models.field_mark import FieldMark
    from app.models.job import JobFieldValue
    from app.models.job_event import JobEvent

    t, admin = _jobs(db_session)
    g = db_session.query(TemplateGroup).filter(TemplateGroup.tenant_id == t.id).one()
    bl = TemplateDocument(tenant_id=t.id, group_id=g.id, name="BL")
    db_session.add(bl)
    db_session.commit()
    inv = db_session.query(TemplateDocument).filter(TemplateDocument.name == "Invoice").one()
    marks = [FieldMark(tenant_id=t.id, document_id=d.id, label_name="HBL No", page_number=1,
                       x=0.1, y=0.1, width=0.1, height=0.1) for d in (bl, inv)]
    db_session.add_all(marks)
    cf = CustomField(tenant_id=t.id, group_id=g.id, label_name="Amount Verification", kind="ai")
    db_session.add(cf)
    db_session.commit()
    db_session.add(CrossDocLink(tenant_id=t.id, group_id=g.id, source_mark_id=marks[0].id,
                                target_mark_id=marks[1].id))
    for i, (a, b, verdict) in enumerate([("MSKU1234567", "MSKU1234567", "MATCH - ok"),
                                         ("MSKU1234567", "HLCU9988776", "MATCH - ok"),
                                         ("MSKU1234567", "MSKU1234567", "MISMATCH - off"),
                                         (None, "OOLU5544332", None)]):
        job = Job(tenant_id=t.id, group_id=g.id, reference=f"CHK-{i}", status="extracted")
        db_session.add(job)
        db_session.commit()
        for m, v in ((marks[0], a), (marks[1], b)):
            if v:
                db_session.add(JobFieldValue(tenant_id=t.id, job_id=job.id, mark_id=m.id,
                                             label_name="HBL No", extracted_value=v))
        db_session.add(JobEvent(tenant_id=t.id, job_id=job.id, status="ok", stage="ERP Entry"))
        if verdict:
            db_session.add(JobFieldValue(tenant_id=t.id, job_id=job.id, custom_field_id=cf.id,
                                         label_name=cf.label_name, extracted_value=verdict))
    db_session.commit()
    return t, admin


def test_the_list_s_stages_come_from_one_light_read_not_one_full_read_per_job(client, db_session):
    """18 Dec 2026: each list refresh read ALL columns of ALL values of every extracted job on the
    page, one job at a time, to work out its stage (~17% of the database traffic)."""
    from app.api.v1 import jobs as jobs_api

    from app.models.job import JobFieldValue

    t, admin = _checked_jobs(db_session)
    plain = TemplateGroup(tenant_id=t.id, name="Air Import", status="approved", mode="Air Import")
    db_session.add(plain)
    db_session.commit()
    unchecked = Job(tenant_id=t.id, group_id=plain.id, reference="NOCHK", status="extracted")
    db_session.add(unchecked)
    db_session.commit()
    db_session.add(JobFieldValue(tenant_id=t.id, job_id=unchecked.id, label_name="HBL No", extracted_value="X"))
    db_session.commit()
    one_by_one = {j.reference: jobs_api._job_stage(db_session, j)               # the old way
                  for j in db_session.query(Job).filter(Job.tenant_id == t.id).all()}
    assert one_by_one["CHK-0"] == one_by_one["CHK-3"] == "ERP Submission"    # nothing blocks
    assert one_by_one["CHK-1"] == one_by_one["CHK-2"] == "Data Validation"      # mismatch, self-check
    db_session.expire_all()
    assert login(client, admin.email).status_code == 200
    seen: list[str] = []
    engine = db_session.get_bind()

    read_for: list = []

    def before(conn, cursor, statement, params, context, executemany):
        seen.append(" ".join(statement.split()))
        flat = " ".join(statement.split())
        if "FROM job_field_values WHERE job_field_values.job_id IN" in flat and "row_index IS NULL" not in flat:
            read_for.extend(params or ())

    event.listen(engine, "before_cursor_execute", before)
    try:
        got = client.get("/api/v1/jobs", params={"limit": 25, "offset": 0})
    finally:
        event.remove(engine, "before_cursor_execute", before)
    assert got.status_code == 200, got.text
    assert {j["reference"]: j["stage"] for j in got.json()} == one_by_one
    per_job = [s for s in seen if s.endswith("WHERE job_field_values.job_id = ?")]
    assert per_job == []
    assert unchecked.id not in read_for            # a template with no checks: values never read
    assert len([s for s in seen if "FROM field_marks WHERE field_marks.id IN" in s]) == 1   # once, not per job


def test_badge_counts_are_counted_by_the_database_and_still_agree(client, db_session, monkeypatch):
    t, admin = _checked_jobs(db_session)
    for j in db_session.query(Job).filter(Job.reference.in_(["JOB-1", "CHK-3"])).all():
        j.status, j.gk2_status = "completed", "submitted"
    db_session.commit()
    assert login(client, admin.email).status_code == 200
    seen, stop = _watch(db_session)
    try:
        plain = client.get("/api/v1/jobs/category-counts").json()
    finally:
        stop()
    filtered = client.get("/api/v1/jobs/category-counts", params={"shipment_type": "Sea Import"}).json()
    assert plain == filtered                                       # the filtered path is the old one
    assert plain["submitted"] == 2 and plain["failed"] >= 1
    loads = [s for s in seen if s.lstrip().startswith("SELECT jobs.") and "count(" not in s]
    for sql in loads:
        assert "jobs.ai_submitted_at" not in sql.split("FROM")[0], sql[:300]   # only light columns
