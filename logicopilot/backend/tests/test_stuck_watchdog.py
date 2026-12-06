"""Self-healing level 1: the stuck-job watchdog puts a stuck job back once, then hands it to a person."""
from datetime import datetime, timedelta, timezone

from app.core import stuck_watchdog as sw
from app.core.support_alerts import set_config
from app.models.job import Job
from app.models.support_activity import SupportActivity
from app.models.template_group import TemplateGroup
from tests.conftest import make_tenant

NOW = datetime(2026, 12, 7, 10, 0, tzinfo=timezone.utc)
OLD = NOW - timedelta(hours=1)


def _setup(db, on=True):
    t = make_tenant(db)
    g = TemplateGroup(tenant_id=t.id, name="Air import", status="approved")
    db.add(g)
    db.commit()
    set_config(db, None, None, [t.id] if on else [])
    return t, g


def _job(db, t, g, **kw):
    j = Job(tenant_id=t.id, group_id=g.id, reference=kw.pop("reference", "JOB-W1"), **kw)
    db.add(j)
    db.commit()
    return j


def test_switched_off_customer_is_left_alone(db_session):
    t, g = _setup(db_session, on=False)
    _job(db_session, t, g, status="extracting", extraction_started_at=OLD)
    assert sw.check_extractions(db_session, now=NOW, requeue=lambda j: None, progress=lambda i: None, queue_waiting=lambda: 0) == []


def test_reading_stuck_is_requeued_once_then_back_to_draft(db_session):
    t, g = _setup(db_session)
    j = _job(db_session, t, g, status="extracting", extraction_started_at=OLD)
    put = []
    kw = dict(requeue=lambda job: put.append(job.id), progress=lambda i: None, queue_waiting=lambda: 0)
    assert sw.check_extractions(db_session, now=NOW, **kw) == ["requeued JOB-W1"]
    assert put == [j.id]
    assert sw.check_extractions(db_session, now=NOW + timedelta(minutes=30), **kw) == ["gave_up JOB-W1"]
    db_session.refresh(j)
    assert j.status == "draft"
    assert db_session.query(SupportActivity).filter_by(kind="auto_recover", job_id=j.id).count() == 2


def test_reading_waiting_in_a_busy_queue_is_not_touched(db_session):
    t, g = _setup(db_session)
    _job(db_session, t, g, status="extracting", extraction_started_at=OLD)
    assert sw.check_extractions(db_session, now=NOW, requeue=lambda j: None, progress=lambda i: None, queue_waiting=lambda: 3) == []


def test_frozen_reading_only_alerts(db_session):
    t, g = _setup(db_session)
    j = _job(db_session, t, g, status="extracting", extraction_started_at=OLD)
    frame = {"at": (NOW - timedelta(minutes=40)).timestamp(), "phase": "ai"}
    out = sw.check_extractions(db_session, now=NOW, requeue=lambda job: None, progress=lambda i: frame, queue_waiting=lambda: 0)
    assert out == ["hung JOB-W1"]
    db_session.refresh(j)
    assert j.status == "extracting"


def test_erp_stuck_requeued_once_then_failed(db_session):
    t, g = _setup(db_session)
    j = _job(db_session, t, g, status="extracted", gk2_status="entering_erp", erp_submitted_at=OLD)
    put = []
    kw = dict(requeue=lambda db, job: put.append(job.id), alive=lambda i: False, queued=lambda: set())
    assert sw.check_erp(db_session, now=NOW, **kw) == ["requeued JOB-W1"]
    db_session.refresh(j)
    assert j.gk2_status == "preparing_erp" and put == [j.id]
    assert sw.check_erp(db_session, now=NOW + timedelta(minutes=30), **kw) == ["gave_up JOB-W1"]
    db_session.refresh(j)
    assert j.gk2_status == "failed" and "Stopped automatically" in j.erp_reason


def test_erp_job_with_its_erp_number_is_never_run_again(db_session):
    t, g = _setup(db_session)
    j = _job(db_session, t, g, status="extracted", gk2_status="entering_erp", erp_submitted_at=OLD,
             erp_captured={"ERP_Job_No": "MAA/AI/35012/26-27"})
    put = []
    out = sw.check_erp(db_session, now=NOW, requeue=lambda db, job: put.append(job.id), alive=lambda i: False, queued=lambda: set())
    assert out == ["gave_up JOB-W1"] and put == []
    db_session.refresh(j)
    assert "already has its ERP job number" in j.erp_reason


def test_erp_running_or_queued_is_not_touched(db_session):
    t, g = _setup(db_session)
    j = _job(db_session, t, g, status="extracted", gk2_status="entering_erp", erp_submitted_at=OLD)
    assert sw.check_erp(db_session, now=NOW, requeue=lambda db, job: None, alive=lambda i: True, queued=lambda: set()) == []
    assert sw.check_erp(db_session, now=NOW, requeue=lambda db, job: None, alive=lambda i: False, queued=lambda: {j.id}) == []
