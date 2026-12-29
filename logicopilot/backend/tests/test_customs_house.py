"""The empty customs house code of an import (JOB-3AED8A, JOB-E18A24 - 28 Dec 2026)."""
import pytest

from app.core import customs_house as ch
from app.models.custom_field import CustomField
from app.models.custom_field_reference import CustomFieldReferenceValue as Ref
from app.models.job import Job, JobFieldValue
from tests.test_auto_erp_submission import _setup


@pytest.fixture()
def job(db_session):
    _, group, j = _setup(db_session, branch_field="Destination")
    cf = CustomField(tenant_id=j.tenant_id, group_id=group.id, label_name=ch.LABEL, kind="hardcoded",
                     is_target_value=True, lookup_key_label="port_of_entry,TransportModeCode")
    db_session.add(cf)
    db_session.flush()
    for city, mode, code in (("CHENNAI", "A", "INMAA4"), ("CHENNAI", "S", "INENR1"), ("CHENNAI", "S", "INMAA1"),
                             ("BANGALORE", "A", "INBLR4")):
        db_session.add(Ref(custom_field_id=cf.id, match_value_1=city, match_value_2=mode, resolved_value=code))
    db_session.commit()
    return j


def _put(db, job, **values):
    for label, vs in values.items():
        for v in vs if isinstance(vs, list) else [vs]:
            db.add(JobFieldValue(tenant_id=job.tenant_id, job_id=job.id, label_name=label, extracted_value=v))
    db.commit()


def _code(db, job):
    return [fv.value for fv in db.query(JobFieldValue).filter_by(job_id=job.id, label_name=ch.LABEL)]


def test_no_port_on_the_papers_takes_the_branch(db_session, job):
    _put(db_session, job, port_of_entry="", TransportModeCode="A", CustomsHouseCode=None)
    items = []
    assert ch.fill(db_session, job, "Chennai", items) and _code(db_session, job) == ["INMAA4"]
    assert items[0]["status"] == "confirm" and items[0]["fv_ids"]


def test_a_port_in_the_second_waybills_box_comes_before_the_branch(db_session, job):
    _put(db_session, job, port_of_entry=[None, "Bangalore"], TransportModeCode="A")
    ch.fill(db_session, job, "Chennai")
    assert _code(db_session, job) == ["INBLR4"]


def test_a_code_already_there_is_never_changed(db_session, job):
    _put(db_session, job, port_of_entry="CHENNAI", TransportModeCode="A", CustomsHouseCode="INBLR4")
    assert ch.fill(db_session, job, "Chennai") == [] and _code(db_session, job) == ["INBLR4"]


def test_a_city_with_several_houses_takes_the_usual_one(db_session, job):
    for i in range(2):
        past = Job(tenant_id=job.tenant_id, group_id=job.group_id, reference=f"P{i}", status="completed",
                   gk2_status="submitted")
        db_session.add(past)
        db_session.flush()
        _put(db_session, past, CustomsHouseCode="INMAA1")
    _put(db_session, job, TransportModeCode="S")
    ch.fill(db_session, job, "Chennai")
    assert _code(db_session, job) == ["INMAA1"]


def test_unknown_city_or_mode_stays_empty(db_session, job):
    _put(db_session, job, TransportModeCode="A")
    assert ch.fill(db_session, job, "Pune") == []
    assert ch.fill(db_session, job, "") == []
    db_session.query(JobFieldValue).filter_by(job_id=job.id).delete()
    assert ch.fill(db_session, job, "Chennai") == []
