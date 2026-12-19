"""The desk's Retry (and the automatic retry) can resend a FAILED Auto ERP job: its asked fields
are Auto ERP's to fill, never a person's (19-20 Dec 2026: every retry was refused with 409)."""
from unittest.mock import patch

import pytest
from fastapi import HTTPException

from app.api.v1 import jobs as J
from app.models.job import Job
from app.models.job_event import JobEvent
from app.models.template_group import TemplateGroup
from tests.conftest import make_tenant


def _job(db, **kw):
    t = make_tenant(db)
    g = TemplateGroup(tenant_id=t.id, name="Air Import", status="approved")
    db.add(g)
    db.commit()
    job = Job(tenant_id=t.id, group_id=g.id, reference="JOB-52F6C2", status="extracted", **kw)
    db.add(job)
    db.commit()
    return job


def test_a_failed_auto_erp_job_is_resent_without_a_persons_answers(db_session):
    job = _job(db_session, auto_erp_submitted=True, gk2_status="failed", gk2_skipped=True)
    with patch.object(J, "_unanswered_operator_fields", return_value=["CTH (line 1)"]) as asked, \
            patch.object(J, "_kick_off_real_erp_submission") as send:
        J._finalize_job_approval(db_session, job)
    send.assert_called_once()
    asked.assert_not_called()
    db_session.flush()
    assert db_session.query(JobEvent).filter(JobEvent.job_id == job.id,
                                             JobEvent.note.like("Retried as Auto ERP%")).count() == 1


def test_a_manual_job_still_needs_the_operators_answers(db_session):
    job = _job(db_session, auto_erp_submitted=False, gk2_status="failed", gk2_skipped=True)
    with patch.object(J, "_unanswered_operator_fields", return_value=["CTH (line 1)"]), \
            patch.object(J, "_kick_off_real_erp_submission") as send, pytest.raises(HTTPException) as err:
        J._finalize_job_approval(db_session, job)
    assert err.value.status_code == 409
    send.assert_not_called()


def test_an_auto_erp_job_not_failed_keeps_the_usual_checks(db_session):
    job = _job(db_session, auto_erp_submitted=True, gk2_status="pending")
    with patch.object(J, "_unanswered_operator_fields", return_value=["X"]), \
            patch.object(J, "_kick_off_real_erp_submission") as send, pytest.raises(HTTPException):
        J._finalize_job_approval(db_session, job)
    send.assert_not_called()
