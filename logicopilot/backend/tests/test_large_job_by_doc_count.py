"""A template with the large-job lane on also sends a job with many documents to the lane, not
only a mail with a big zip. 18 Dec 2026: JOB-202CB1 (170 separate PDFs, 84 invoices, through
Duplicate Emails) took a shared worker for over an hour because only zip size counted."""
from __future__ import annotations

from app.api.v1 import jobs as jobs_api
from app.core import large_job_lane
from app.models.job import Job, JobDocument
from app.models.template_document import TemplateDocument
from app.models.template_group import TemplateGroup
from tests.conftest import make_tenant


def _job(db_session, docs: int, *, lane: bool = True, limit: int = 30, tenant: str = "4S"):
    t = make_tenant(db_session, name=tenant)
    g = TemplateGroup(tenant_id=t.id, name="Air Import", status="approved", mode="Air Import",
                      large_job_lane=lane, large_doc_count=limit)
    db_session.add(g)
    db_session.commit()
    inv = TemplateDocument(tenant_id=t.id, group_id=g.id, name="Invoice")
    db_session.add(inv)
    db_session.commit()
    job = Job(tenant_id=t.id, group_id=g.id, reference="JOB-BIG", status="draft")
    db_session.add(job)
    db_session.commit()
    for i in range(docs):
        db_session.add(JobDocument(tenant_id=t.id, job_id=job.id, template_document_id=inv.id,
                                   file_path=f"uploads/{i}.pdf"))
    db_session.add(JobDocument(tenant_id=t.id, job_id=job.id, template_document_id=inv.id, file_path=None))
    db_session.commit()
    return g, job


def test_the_rule(db_session):
    g, job = _job(db_session, 30)
    assert large_job_lane.document_count(db_session, job.id) == 30          # empty slots not counted
    assert large_job_lane.is_lane_job(job, g, 30) is True
    assert large_job_lane.is_lane_job(job, g, 29) is False
    assert large_job_lane.is_lane_job(job, g) is False                       # count unknown: as before
    job.attachment_notes = {"large_job": True}
    assert large_job_lane.is_lane_job(job, g, 1) is True                     # read on the lane: as before
    g.large_job_lane = False
    assert large_job_lane.is_lane_job(job, g, 500) is False                  # lane off: never


def _started(monkeypatch):
    seen = []
    monkeypatch.setattr(large_job_lane, "request_extraction",
                        lambda db, job, is_rerun: seen.append(("lane", is_rerun)))
    monkeypatch.setattr(jobs_api, "_start_extraction_background",
                        lambda job_id, **kw: seen.append(("shared", kw.get("is_rerun"))))
    return seen


def test_a_big_job_s_extraction_goes_to_the_lane(db_session, monkeypatch):
    g, job = _job(db_session, 35)
    seen = _started(monkeypatch)
    jobs_api._begin_extraction(db_session, job)
    assert seen == [("lane", False)]


def test_a_small_job_or_a_lane_that_is_off_keeps_the_shared_workers(db_session, monkeypatch):
    g, job = _job(db_session, 12)
    seen = _started(monkeypatch)
    jobs_api._begin_extraction(db_session, job)
    g2, job2 = _job(db_session, 80, lane=False, tenant="Other")
    jobs_api._begin_extraction(db_session, job2)
    assert [s[0] for s in seen] == ["shared", "shared"]


def test_the_setting_is_saved_within_limits(client, db_session):
    from app.models.user import SUPER_ADMIN
    from tests.conftest import login, make_user

    g, _job_ = _job(db_session, 1)
    admin = make_user(db_session, role=SUPER_ADMIN, tenant=None)
    assert login(client, admin.email).status_code == 200
    url = f"/api/v1/template-groups/{g.id}/processing-settings"
    assert client.patch(url, json={"large_doc_count": 3}).status_code == 422
    r = client.patch(url, json={"large_doc_count": 40})
    assert r.status_code == 200, r.text
    assert r.json()["large_doc_count"] == 40
