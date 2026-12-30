"""The empty customs house code of an import (JOB-3AED8A, JOB-E18A24 - 28 Dec 2026)."""
import pytest

from app.core import customs_house as ch
from app.models.erp_job_register import ErpJobRegister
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


# ---- an export's customs house: the branch's, not the sea port on the invoice (JOB-87B7F0) ----

HETERO = "HETERO LABS LIMITED"


def _export(db, held, *, own=("INSNF6",) * 5, others=("INSNF6",) * 60, branch="HYD", options=None, mode="Sea Export",
            both=False):
    from app.models.template_group import TemplateGroup
    from tests.conftest import make_tenant

    t = make_tenant(db)
    g = TemplateGroup(tenant_id=t.id, name="Pharma", status="approved", mode=mode, entry_mode="excel",
                      excel_config={"sheets": [{"sheet": "GENERAL", "columns": [
                          {"column": "B", "header": "CustomHouseCode", "field": "Customs House Code",
                           **({"by_mode": {"A": {}}} if both else {})}]}]})
    db.add(g)
    db.commit()
    if options:
        db.add(CustomField(tenant_id=t.id, group_id=g.id, label_name="Customs House Code", fixed_options=options))
    j = Job(tenant_id=t.id, group_id=g.id, reference="JOB-H1", status="extracted")
    db.add(j)
    db.commit()
    _put(db, j, **{"ERP Consignee Name": HETERO, "Customs House Code": held})
    for i, (party, code) in enumerate([(HETERO, c) for c in own] + [("SOMEONE ELSE", c) for c in others]):
        db.add(ErpJobRegister(tenant_id=t.id, erp_job_no=f"{branch}/SE/{i:05d}/26-27", job_type="Export",
                              trans_mode="Sea", branch=branch, party_name=party, load_port=f"({code}) Some house"))
    db.commit()
    return j


def _house(db, j):
    return [fv.value for fv in db.query(JobFieldValue).filter_by(job_id=j.id, label_name="Customs House Code")]


def test_a_house_the_branch_never_uses_gives_way_to_the_exporters_usual_one(db_session):
    j, items = _export(db_session, "INNSA1"), []
    assert ch.safe_fill(db_session, j, "Hyderabad", items) and _house(db_session, j) == ["INSNF6"]
    assert items[0]["status"] == "confirm" and "5 of this exporter's 5" in items[0]["how"]


@pytest.mark.parametrize("held", [
    "Bangalore (INBLR4)",                                   # JOB-01CC13: the airport's code on a sea export
    ["Bangalore (INBLR4)", "Chennai (INMAA1)"],             # ... and another code on the packing list
    ["Bangalore (INBLR4)", "ICD BANGALORE"],                # JOB-96D1D8: the same place, without a code
])
def test_an_airport_code_on_a_sea_only_template_gives_way_too(db_session, held):
    j, items = _export(db_session, held, own=("INWFD6",) * 5, others=("INWFD6",) * 60, branch="BLR"), []
    db_session.add(ErpJobRegister(tenant_id=j.tenant_id, erp_job_no="BLR/AE/00001/26-27", job_type="Export",
                                  trans_mode="Air", branch="BLR", party_name="SOMEONE ELSE",
                                  load_port="(INBLR4) Bengaluru Air Cargo"))
    db_session.commit()
    assert ch.safe_fill(db_session, j, "Bangalore", items) and set(_house(db_session, j)) == {"INWFD6"}
    assert "for sea exports" in items[0]["how"]


@pytest.mark.parametrize("case", [
    dict(held="INSNF6", own=("INFMA6",) * 5),                                # the branch does use it
    dict(held=None),                                                         # nothing read: air or sea?
    dict(held="INNSA4", both=True),                                          # air or sea is in doubt
    dict(held=["INNSA1", "INMAA1"], both=True),
    dict(held=["Nhava Sheva (INNSA1)", "ICD HOSUR"]),                        # another place, without a code
    dict(held=["INNSA1", "INSNF6"]),                                         # one of them is the branch's
    dict(held="INNSA1", others=("INSNF6",) * 10),                            # too few jobs to say "never"
    dict(held="INNSA1", own=("INSNF6", "INFMA6", "INSNF6", "INFMA6")),       # no habit of this exporter
    dict(held="INNSA1", own=()),
    dict(held="INNSA1", branch="MUM"),                                       # another branch's jobs say nothing
    dict(held="INNSA1", mode="Sea Import"),
    dict(held="INNSA1", options=["Nhava Sheva (INNSA1)"]),                   # not a value the box can hold
])
def test_otherwise_the_house_is_left_as_it_is(db_session, case):
    j = _export(db_session, **case)
    before = _house(db_session, j)
    assert ch.safe_fill(db_session, j, "Hyderabad") == [] and _house(db_session, j) == before


def test_a_house_a_person_typed_is_never_replaced(db_session):
    j = _export(db_session, "INMAA1")
    db_session.query(JobFieldValue).filter_by(job_id=j.id, label_name="Customs House Code").one().corrected_value = "INNSA1"
    db_session.commit()
    assert ch.safe_fill(db_session, j, "Hyderabad") == [] and _house(db_session, j) == ["INNSA1"]
