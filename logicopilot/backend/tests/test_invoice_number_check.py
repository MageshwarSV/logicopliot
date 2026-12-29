"""app/core/invoice_number_check.py: an invoice number its packing list almost says is read again from the page."""
from uuid import uuid4

from app.core import invoice_number_check as c
from app.models.job import Job, JobDocument, JobFieldValue
from app.models.template_document import TemplateDocument
from app.models.template_group import TemplateGroup
from tests.conftest import make_tenant


def _says(*answers):
    it = iter(answers)
    return lambda: next(it)


def _never():
    raise AssertionError("the page must not be read again")


def _job(db, invoices, packing, typed=None):
    t = make_tenant(db, name=f"T{uuid4()}")
    g = TemplateGroup(tenant_id=t.id, name="Air Import", status="approved", mode="Air Import", entry_mode="excel")
    db.add(g)
    db.commit()
    job = Job(tenant_id=t.id, group_id=g.id, reference="JOB-N1", status="extracted")
    db.add(job)
    db.commit()
    for name, numbers in (("Invoice", invoices), ("Packing List", packing)):
        td = TemplateDocument(tenant_id=t.id, group_id=g.id, name=name)
        db.add(td)
        db.commit()
        for n in numbers:
            d = JobDocument(tenant_id=t.id, job_id=job.id, template_document_id=td.id, page_count=1)
            db.add(d)
            db.commit()
            db.add(JobFieldValue(tenant_id=t.id, job_id=job.id, template_document_id=td.id, job_document_id=d.id,
                                 label_name="Invoice No", extracted_value=n,
                                 corrected_value=typed if name == "Invoice" else None))
    db.commit()
    return job


def _numbers(db, job):
    return sorted(fv.value for fv in db.query(JobFieldValue).join(
        TemplateDocument, TemplateDocument.id == JobFieldValue.template_document_id).filter(
        JobFieldValue.job_id == job.id, TemplateDocument.name == "Invoice"))


def test_the_number_the_page_prints_goes_in_and_is_shown(db_session):
    job = _job(db_session, ["SOA10262190103"], ["SA0102612190103"])      # MAA/AI/39597: both misread
    assert c.check(db_session, job, reader=_says("SOA102612190103", "SOA102612190103"))
    assert _numbers(db_session, job) == ["SOA102612190103"]
    item, = c.items_for(db_session, job)
    assert item["status"] == "confirm" and "SOA10262190103" in item["how"]


def test_a_number_read_right_stays_when_the_packing_list_is_wrong(db_session):
    job = _job(db_session, ["94306627"], ["9436627"])
    assert c.check(db_session, job, reader=_says("94306627", "94306627")) == []
    assert _numbers(db_session, job) == ["94306627"] and c.items_for(db_session, job) == []


def test_numbers_that_agree_or_are_far_apart_are_never_read_again(db_session):
    for inv, pl in ((["LDM334585"], ["LDM334585"]), (["FLE26Y27D1"], ["990011"]), (["LDM334585"], []),
                    (["6819953336", "6819953337"], ["6819953336", "6819953337"]),
                    (["6819953336", "6819953337"], ["6819953337"])):
        job = _job(db_session, inv, pl)
        assert c.check(db_session, job, reader=_never) == []
        assert _numbers(db_session, job) == sorted(inv)


def test_two_copies_misread_two_ways_become_one_number(db_session):
    job = _job(db_session, ["EXEU/26-27/0635", "EXE0U/26-27/0635"], ["EXEOU/26-27/0635"])
    c.check(db_session, job, reader=lambda: "EXEOU/26-27/0635")
    assert _numbers(db_session, job) == ["EXEOU/26-27/0635"] * 2


def test_readings_that_disagree_leave_it_and_say_so(db_session):
    job = _job(db_session, ["EXOU/26-27/0632"], ["EXEOU/26-27/0632"])
    assert c.check(db_session, job, reader=_says("EXAOU/26-27/0632", "EXBOU/26-27/0632", "EXCOU/26-27/0632"))
    assert _numbers(db_session, job) == ["EXOU/26-27/0632"]
    assert "check it on the invoice" in c.items_for(db_session, job)[0]["how"]


def test_a_typed_number_and_a_job_in_the_erp_are_left_alone(db_session):
    job = _job(db_session, ["EXOU/26-27/0632"], ["EXEOU/26-27/0632"], typed="EXXOU/26-27/0632")
    assert c.check(db_session, job, reader=_never) == []
    job = _job(db_session, ["EXOU/26-27/0632"], ["EXEOU/26-27/0632"])
    job.erp_status = "ok"
    assert c.check(db_session, job, reader=_never) == []


def test_a_failing_reader_changes_nothing(db_session):
    def broken():
        raise RuntimeError("no credits")
    job = _job(db_session, ["EXOU/26-27/0632"], ["EXEOU/26-27/0632"])
    c.check(db_session, job, reader=broken)
    assert _numbers(db_session, job) == ["EXOU/26-27/0632"]


def test_look_alikes_and_stray_dots():
    assert c.decide("SOA102", ["S0A102"], _says("S0A102", "S0A102")) == ("S0A102", True)
    assert c.decide("SOA102", ["SOA1O22"], _says("S0A102", "S0A102")) == ("SOA102", False)   # O or 0: ours stays
    assert c.decide("9407086", ["94307086"], _says("94.307086", "94.307086")) == ("94307086", True)
    assert c.decide("EXOU0632", ["EXEOU0632"], _says("PO4500012345", "PO4500012345")) == ("EXOU0632", True)


def _printed(text):
    return c._printed_numbers(text)


def test_the_waybill_is_asked_when_there_is_no_packing_list(db_session):
    """MAA/AI/39225: a scan prints 6820105654, read 0820105654; the waybill's text has the number."""
    job = _job(db_session, ["0820105654"], [])
    carrier = _printed("MAWB 098-1234 5678  Reference: 6820105654  22-12-2026")
    assert c.check(db_session, job, reader=_says("6820105654", "6820105654"), carrier=carrier)
    assert _numbers(db_session, job) == ["6820105654"]
    item, = c.items_for(db_session, job)
    assert item["status"] == "confirm" and "the waybill says 6820105654" in item["how"]


def test_the_waybills_number_is_never_copied(db_session):
    job = _job(db_session, ["0820105654"], [])
    assert c.check(db_session, job, reader=_says("0820105654", "0820105654"), carrier=_printed("6820105654")) == []
    assert _numbers(db_session, job) == ["0820105654"] and c.items_for(db_session, job) == []


def test_the_same_number_written_another_way_on_the_waybill_is_no_reason(db_session):
    for ours, waybill in (("164567403", "164567403DI"), ("94215265", "094215265"), ("OP/I321352", "I321352"),
                          ("6820105654", "6820105654 6820105655"), ("6820105654", ""), ("20261209-1", "2026-12-11")):
        job = _job(db_session, [ours], [])
        assert c.check(db_session, job, reader=_never, carrier=_printed(waybill)) == [], ours


def test_a_number_the_packing_list_or_another_invoice_carries_is_left_alone(db_session):
    job = _job(db_session, ["6820105654"], ["6820105654"])
    assert c.check(db_session, job, reader=_never, carrier=_printed("6820105656")) == []
    job = _job(db_session, ["6820105654", "6820105655"], [])        # the waybill names only the second one
    assert c.check(db_session, job, reader=_never, carrier=_printed("6820105655")) == []


def test_the_numbers_are_read_from_the_jobs_own_waybill(db_session, tmp_path):
    import pymupdf

    job = _job(db_session, ["0820105654"], [])
    pdf = tmp_path / "awb.pdf"
    with pymupdf.open() as d:
        d.new_page().insert_text((72, 72), "Reference: 6820105654")
        d.save(pdf)
    td = TemplateDocument(tenant_id=job.tenant_id, group_id=job.group_id, name="Air Waybill")
    db_session.add(td)
    db_session.commit()
    db_session.add_all([JobDocument(tenant_id=job.tenant_id, job_id=job.id, template_document_id=td.id, page_count=1,
                                    file_path=str(pdf)),
                        JobDocument(tenant_id=job.tenant_id, job_id=job.id, template_document_id=td.id, page_count=0)])
    db_session.commit()
    assert c.check(db_session, job, reader=lambda: "6820105654")
    assert _numbers(db_session, job) == ["6820105654"]
