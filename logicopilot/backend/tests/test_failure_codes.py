"""Self-healing level 2: failure codes from the run's own words, safe retry of temporary failures."""
from datetime import datetime, timedelta, timezone

from app.core import failure_codes as fc
from app.core.support_alerts import set_config
from app.models.erp_job_register import ErpJobRegister
from app.models.job import Job
from app.models.template_group import TemplateGroup
from tests.conftest import make_tenant

NOW = datetime(2026, 12, 7, 10, 0, tzinfo=timezone.utc)
STUCK = "The web-entry got stuck and couldn't finish. Nothing on screen said why - check the screenshot below."


def test_codes_from_real_production_texts():
    assert fc.classify("The ERP would not accept this entry, so NONE of the data went in. The ERP says: “INVOICES Invoice_No”") == "value_rejected"
    assert fc.classify(STUCK, "The quotation search screen is open, but the results list is empty") == "quotation_not_found"
    assert fc.classify(STUCK, "the ERP warned, “The Entity detail is being modified. Please update”") == "popup"
    assert fc.classify(STUCK, "The new job is open on the Entity tab") == "robot_stuck"
    assert fc.classify("No ERP login is set up for the Chennai FTWZ branch.") == "no_login_setup"
    assert fc.classify("The branch's ERP login dropped during the entry.") == "login_dropped"
    assert fc.classify("The marked success check ('Saved') never came through - not saved?") == "not_confirmed"
    assert fc.classify("") == "other"
    assert fc.is_temporary("popup") and not fc.is_temporary("value_rejected") and not fc.is_temporary("not_confirmed")


def _failed_job(db, reason, diagnosis=None, *, ref="JOB-F1", failed=NOW - timedelta(minutes=15), **kw):
    t = make_tenant(db, name=f"T {ref}")
    g = TemplateGroup(tenant_id=t.id, name="Air import", status="approved")
    db.add(g)
    db.commit()
    j = Job(tenant_id=t.id, group_id=g.id, reference=ref, status="extracted", gk2_status="failed",
            gk2_skipped=True, erp_failed_at=failed, erp_reason=reason, erp_diagnosis=diagnosis, **kw)
    db.add(j)
    db.commit()
    set_config(db, None, None, None, [t.id])
    fc.code_failed_jobs(db, now=NOW)
    db.refresh(j)
    return j


def test_temporary_failure_is_retried_at_most_twice(db_session):
    j = _failed_job(db_session, "The branch's ERP login dropped during the entry.")
    assert j.failure_code == "login_dropped"
    sent = []
    assert fc.retry_temporary(db_session, now=NOW, submit=lambda db, job: sent.append(job.id)) == ["retried JOB-F1"]
    # the retry failed again a little later: second try only after the 10-minute wait
    j.erp_failed_at = NOW + timedelta(minutes=1)
    db_session.commit()
    assert fc.retry_temporary(db_session, now=NOW + timedelta(minutes=5), submit=lambda db, job: sent.append(job.id)) == []
    assert fc.retry_temporary(db_session, now=NOW + timedelta(minutes=12), submit=lambda db, job: sent.append(job.id)) == ["retried JOB-F1"]
    j.erp_failed_at = NOW + timedelta(minutes=13)
    db_session.commit()
    assert fc.retry_temporary(db_session, now=NOW + timedelta(hours=1), submit=lambda db, job: sent.append(job.id)) == []
    assert sent == [j.id, j.id]


def test_data_failure_is_never_retried(db_session):
    _failed_job(db_session, "The ERP would not accept this entry, so NONE of the data went in.")
    assert fc.retry_temporary(db_session, now=NOW, submit=lambda db, job: None) == []


def test_never_retried_when_the_job_is_in_the_erp(db_session):
    j = _failed_job(db_session, STUCK, "nothing", erp_captured={"ERP_Job_No": "MAA/AI/1/26-27"})
    assert fc.retry_temporary(db_session, now=NOW, submit=lambda db, job: None) == []
    k = _failed_job(db_session, STUCK, "nothing", ref="JOB-F2")
    db_session.add(ErpJobRegister(tenant_id=k.tenant_id, erp_job_no="MAA/AI/2/26-27", cargora_job_id=k.id))
    db_session.commit()
    assert fc.retry_temporary(db_session, now=NOW, submit=lambda db, job: None) == []
    assert j.failure_code == "robot_stuck"


def test_counts_per_code(db_session):
    _failed_job(db_session, STUCK, "results list is empty, quotation", ref="JOB-F3")
    rows = {r["code"]: r["count"] for r in fc.counts(db_session, 7)}
    assert rows.get("quotation_not_found") == 1


def test_a_job_that_went_through_loses_its_code(db_session):
    j = _failed_job(db_session, "Completed - 1 step(s) failed along the way but the run recovered", ref="JOB-F4")
    j.gk2_status = "submitted"
    db_session.commit()
    fc.code_failed_jobs(db_session, now=NOW)
    db_session.refresh(j)
    assert j.failure_code is None
