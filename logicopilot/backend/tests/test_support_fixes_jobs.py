"""Production Support fixes any customer's job as its operator would (2026-12-22): the same job
changes, any stage, every customer - never delete, reassign or print - and each change leaves a
history line the customer can see."""
import uuid

from app.core import support_changes
from app.models.field_mark import FieldMark
from app.models.job import Job, JobFieldValue
from app.models.job_event import JobEvent
from app.models.support_activity import SupportActivity
from app.models.template_document import TemplateDocument
from app.models.template_group import TemplateGroup
from app.models.user import OPERATOR, SUPPORT, TENANT_ADMIN
from tests.conftest import login, make_tenant, make_user


def _email(p):
    return f"{p}-{uuid.uuid4().hex[:8]}@example.com"


def _job(db, status="extracted"):
    t = make_tenant(db, name=f"KCL-{uuid.uuid4().hex[:4]}")
    make_user(db, role=TENANT_ADMIN, tenant=t, email=_email("ta"))
    g = TemplateGroup(tenant_id=t.id, name="Air Import", status="approved", mode="Air Import")
    db.add(g); db.flush()
    d = TemplateDocument(tenant_id=t.id, group_id=g.id, name="INVOICE", doc_type="Invoice")
    db.add(d); db.flush()
    m = FieldMark(tenant_id=t.id, document_id=d.id, label_name="Party", page_number=1,
                  x=0.1, y=0.1, width=0.2, height=0.05)
    db.add(m); db.flush()
    j = Job(tenant_id=t.id, group_id=g.id, reference=f"JOB-{uuid.uuid4().hex[:6].upper()}", status=status,
            gk2_status="failed", gk2_skipped=True, erp_status="failed")
    db.add(j); db.flush()
    fv = JobFieldValue(tenant_id=t.id, job_id=j.id, mark_id=m.id, template_document_id=d.id,
                       label_name="Party", extracted_value="MILKY MIST DAIRY FOOD PRIVATE LIMITED")
    db.add(fv); db.commit()
    return t, j, fv


def _support(client, db):
    u = make_user(db, role=SUPPORT, email=_email("sup"), full_name="Desk One")
    assert login(client, u.email).status_code == 200
    return u


def _notes(db, job):
    db.expire_all()
    return [e.note for e in db.query(JobEvent).filter(JobEvent.job_id == job.id).all()
            if (e.note or "").startswith("Production Support")]


def test_support_corrects_a_value_on_any_customer_and_it_is_written_down(client, db_session):
    _, job, fv = _job(db_session)
    _support(client, db_session)
    r = client.patch(f"/api/v1/job-field-values/{fv.id}", json={"corrected_value": "MILKY MIST DAIRY FOOD PVT LTD"})
    assert r.status_code == 200, r.text
    assert _notes(db_session, job) == [
        "Production Support - Desk One: Party: 'MILKY MIST DAIRY FOOD PRIVATE LIMITED' -> 'MILKY MIST DAIRY FOOD PVT LTD'"]
    act = db_session.query(SupportActivity).filter(SupportActivity.job_id == job.id).one()
    assert act.kind == "fixed_job" and job.reference in act.text


def test_support_runs_operator_actions_with_one_line_each(client, db_session):
    _, job, _ = _job(db_session)
    _support(client, db_session)
    for day in ("2026-12-28", "2026-12-29"):
        r = client.patch(f"/api/v1/jobs/{job.id}/eta", json={"eta_date": day})
        assert r.status_code == 200, r.text
    # the same change twice within minutes is one line, not two
    assert _notes(db_session, job) == ["Production Support - Desk One: changed the ETA"]
    # a change that is refused leaves no line
    r = client.post(f"/api/v1/jobs/{job.id}/gk2/submit-for-approval")
    assert r.status_code >= 400
    assert _notes(db_session, job) == ["Production Support - Desk One: changed the ETA"]


def test_support_never_deletes_reassigns_or_prints(client, db_session):
    t, job, _ = _job(db_session)
    op = make_user(db_session, role=OPERATOR, tenant=t, email=_email("op"))
    _support(client, db_session)
    assert client.delete(f"/api/v1/jobs/{job.id}").status_code == 403
    assert client.patch(f"/api/v1/jobs/{job.id}/assign", json={"operator_id": op.id}).status_code == 403
    assert client.post(f"/api/v1/jobs/{job.id}/print", json={}).status_code == 403
    # Admin-only job actions stay closed too
    assert client.post(f"/api/v1/jobs/{job.id}/allow-same-shipment").status_code == 403
    assert db_session.get(Job, job.id) is not None
    assert _notes(db_session, job) == []


def test_operator_is_not_written_down_as_support(client, db_session):
    t, job, fv = _job(db_session)
    op = make_user(db_session, role=OPERATOR, tenant=t, email=_email("op"))
    assert login(client, op.email).status_code == 200
    assert client.patch(f"/api/v1/job-field-values/{fv.id}", json={"corrected_value": "X"}).status_code == 200
    assert _notes(db_session, job) == []


def test_what_each_change_is_called():
    w = support_changes.what_for
    assert w("PUT", "/api/v1/jobs/1/erp-excel/sheets") == "edited the ERP Excel"
    assert w("POST", "/api/v1/jobs/1/documents/2/upload") == "added a document"
    assert w("POST", "/api/v1/jobs/1/smart-upload") == "added a document"
    assert w("POST", "/api/v1/jobs/1/documents/approve-all") == "approved Required Details"
    assert w("POST", "/api/v1/jobs/1/verification-decision") == "accepted Cross Docs Verification"
    assert w("POST", "/api/v1/jobs/1/gk2/submit-for-approval") == "submitted the job"
    assert w("DELETE", "/api/v1/jobs/1/documents/2/pages/3") == "removed a document page"
    # written by the endpoint itself, or no change a customer would call one
    for p in ("/api/v1/job-field-values/9", "/api/v1/jobs/1/stage", "/api/v1/jobs/1/gk2/approve",
              "/api/v1/jobs/1/extract", "/api/v1/jobs/1/ruling"):
        assert w("POST", p) is None
