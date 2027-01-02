"""A resubmit that stops early must not lose the job's ERP number (5WAY job 290, 2 Jan 2027): without
it the next try goes "+ New" in the ERP and the shipment is filed twice."""
from types import SimpleNamespace

from app.api.v1.jobs import persist_run_outcome
from app.core import erp_resubmit
from tests.test_persist_run_outcome_gk2_status import _make_job

UPDATES = SimpleNamespace(id="s", url="", steps=[{"action": "if_else", "cond": "has_value", "field_label": "ERP_Job_No",
                                                  "then_steps": [], "else_steps": []}])
NEW_ONLY = SimpleNamespace(id="s", url="", steps=[{"action": "click", "selector": "#a"}])


def _v(val, kind="value"):
    return {"label": "x", "value": val, "kind": kind}


IN_ERP = {"ERP_Job_No": _v("290"), "ERP_Job_Date": _v("02/01/2027"), "ERP_File_Ref": _v("JOB-55C583"),
          "ERP Checklist": _v("checklist/a.pdf", "document"), "erp_success_screenshot": _v("", "image")}
SHOT = {"erp_failure_screenshot": _v("", "image")}


def _run(db_session, script, result, before=IN_ERP):
    job = _make_job(db_session, reference="290")
    job.erp_captured = dict(before)
    db_session.commit()
    persist_run_outcome(db_session, job, script=script, result={"log": [], **result})
    return job


def test_failed_resubmit_keeps_the_number_and_stays_failed(db_session):
    job = _run(db_session, UPDATES, {"status": "failed", "captured": dict(SHOT)})
    assert erp_resubmit.erp_job_no(job) == "290" and job.status == "failed"
    assert job.erp_captured["ERP_File_Ref"]["value"] == "JOB-55C583"
    assert "ERP Checklist" in job.erp_captured and "erp_success_screenshot" not in job.erp_captured


def test_old_number_is_no_proof_that_this_run_worked(db_session):
    job = _run(db_session, UPDATES, {"status": "ok", "captured": dict(SHOT)})
    assert job.status == "failed" and erp_resubmit.erp_job_no(job) == "290"
    assert "ERP Checklist" not in job.erp_captured


def test_good_resubmit_uses_what_it_read(db_session):
    job = _run(db_session, UPDATES, {"status": "ok", "captured": {"ERP_Job_No": _v("290"), "ERP_Job_Date": _v("03/01/2027")}})
    assert job.status == "completed" and job.erp_captured["ERP_Job_Date"]["value"] == "03/01/2027"


def test_other_scripts_are_as_before(db_session):
    job = _run(db_session, NEW_ONLY, {"status": "failed", "captured": dict(SHOT)})
    assert erp_resubmit.erp_job_no(job) == ""


def test_first_entry_that_fails_has_no_number(db_session):
    job = _run(db_session, UPDATES, {"status": "failed", "captured": dict(SHOT)}, before={})
    assert erp_resubmit.erp_job_no(job) == "" and job.status == "failed"
