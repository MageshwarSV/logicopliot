"""28 Dec 2026: 18 jobs sat in Ready for Review with Auto ERP Submission on. 13 had no Destination
(9 of them Foxconn, always Chennai), one was read in the same second a deploy stopped the server."""
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest

from app.core import party_learning as pl
from app.core import restart_resume
from app.core.auto_erp import maybe_auto_submit
from app.models.custom_field import CustomField
from app.models.job import Job, JobFieldValue
from tests.test_auto_erp_submission import _setup

KICK = "app.api.v1.jobs._kick_off_real_erp_submission"
FOXCONN = "FOXCONN TECHNOLOGY (INDIA) PRIVATE LIMITED"


def _past(db, job, n, branch, name=FOXCONN, doc="Foxconn Technology India Pvt Ltd"):
    for i in range(n):
        j = Job(tenant_id=job.tenant_id, group_id=job.group_id, reference=f"P-{branch}-{i}", status="completed",
                gk2_status="submitted", erp_captured={"ERP_Job_No": f"MAA/AI/{i}/26-27"})
        db.add(j)
        db.flush()
        for label, v in (("consignee_full_name", doc), (pl.NAME_LABEL, name), ("Destination", branch)):
            db.add(JobFieldValue(tenant_id=job.tenant_id, job_id=j.id, label_name=label, extracted_value=v))
    db.commit()


@pytest.fixture()
def waiting(db_session):
    _, group, job = _setup(db_session, branch_field="Destination", branches=["Bangalore", "Chennai"])
    db_session.add(CustomField(tenant_id=job.tenant_id, group_id=group.id, label_name="Destination",
                               fixed_options=["Bangalore", "Chennai", "Mumbai"]))
    db_session.add(JobFieldValue(tenant_id=job.tenant_id, job_id=job.id, label_name="consignee_full_name",
                                 extracted_value="FOXCONN TECHNOLOGY(INDIA) PVT LIMITED"))
    db_session.commit()
    pl._cache.clear()
    return job


def _submit(db, job):
    with patch(KICK) as kick:
        return maybe_auto_submit(db, job), kick


def test_a_party_that_always_goes_in_at_one_branch_goes_there(db_session, waiting):
    _past(db_session, waiting, 4, "Chennai")
    sent, kick = _submit(db_session, waiting)
    assert sent and kick.called
    fv = db_session.query(JobFieldValue).filter_by(job_id=waiting.id, label_name="Destination").one()
    assert fv.extracted_value == "Chennai" and fv.corrected_value is None      # not shown as a person's choice
    row = next(i for i in waiting.auto_erp_items["items"] if i["label"] == "Destination")
    assert row["status"] == "confirm" and "4 of 4 earlier jobs" in row["how"] and row["fv_ids"] == [fv.id]


def test_a_few_other_jobs_do_not_change_the_clear_answer_but_more_do(db_session, waiting):
    _past(db_session, waiting, 19, "Chennai")
    _past(db_session, waiting, 1, "Bangalore")
    assert pl.learned_login(db_session, waiting, "Destination", ["Bangalore", "Chennai"])[0] == "Chennai"
    _past(db_session, waiting, 5, "Mumbai")
    pl._cache.clear()
    assert pl.learned_login(db_session, waiting, "Destination", ["Bangalore", "Chennai"]) == ("", "")


def test_too_little_history_still_waits_with_the_reason(db_session, waiting):
    _past(db_session, waiting, 2, "Chennai")
    sent, kick = _submit(db_session, waiting)
    assert not sent and not kick.called and "Destination is empty" in waiting.auto_erp_note


def test_a_learned_branch_that_is_not_switched_on_is_not_sent(db_session, waiting):
    _past(db_session, waiting, 4, "Mumbai")
    sent, kick = _submit(db_session, waiting)
    assert not sent and not kick.called


def _carried(db):
    seen = []
    with patch("app.api.v1.jobs.after_extraction", side_effect=lambda _db, j: seen.append(j.reference)):
        restart_resume._carry_on_finished_reads(db)
    return seen


def test_a_read_finished_just_before_a_restart_is_carried_on(db_session):
    _, _, job = _setup(db_session)
    now = datetime.now(timezone.utc)
    job.extraction_finished_at = now - timedelta(minutes=1)
    db_session.commit()
    assert _carried(db_session) == ["JOB-AUTO1"]
    for change in ({"extraction_finished_at": now - timedelta(hours=2)}, {"auto_erp_note": "held"},
                   {"auto_erp_submitted": True}, {"gk2_status": "failed"}, {"review_started_at": now},
                   {"archived_at": now}, {"erp_submitted_at": now}):
        before = {k: getattr(job, k) for k in change}
        for k, v in change.items():
            setattr(job, k, v)
        db_session.commit()
        assert _carried(db_session) == [], change
        for k, v in before.items():
            setattr(job, k, v)
        db_session.commit()


def test_a_template_without_auto_submit_is_left_alone(db_session):
    _, _, job = _setup(db_session, allowed=False)
    job.extraction_finished_at = datetime.now(timezone.utc)
    db_session.commit()
    assert _carried(db_session) == []
