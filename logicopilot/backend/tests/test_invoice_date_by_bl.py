"""app/core/invoice_date_by_bl.py: a two-way invoice date is settled by the house bill's date (MAA/SI/04635)."""
from datetime import date, datetime, timezone
from uuid import uuid4

import pytest

from app.core import invoice_date_by_bl as b
from app.models.job import Job, JobDocument, JobFieldValue
from app.models.template_document import TemplateDocument
from app.models.template_group import TemplateGroup
from tests.conftest import make_tenant

BILL = date(2026, 12, 24)
SEA, AIR = "Sea Import", "Air Import"


def test_a_date_months_before_the_bill_is_turned_round():
    assert b.settle("12-Oct-2026", BILL, SEA, "Cust Code : 10/12/2026") == "10-Dec-2026"
    assert b.settle("2026-10-12", BILL, AIR) == "2026-12-10"            # written back in the form it came in


def test_a_date_after_the_bill_is_turned_round():
    assert b.settle("11-Dec-2026", date(2026, 11, 22), SEA) == "12-Nov-2026"


@pytest.mark.parametrize("text, number", [
    ("Date: 11/12/2026  shipped 12 Nov 2026", ""),      # written out
    ("Date: 11/12/2026  2026-11-12", ""),
    ("Nov. 12, 2026", ""),
    ("Date: 11/12/2026", "WZ20261112CN"),               # in the invoice number
    ("Date: 11/12/2026  due 11/25/2026", ""),           # the page prints the month first
])
def test_a_date_the_page_proves_is_kept(text, number):
    far = date(2027, 1, 1)                              # 50 days after 12 Nov, 21 after 11 Dec
    assert b.settle("12-Nov-2026", far, SEA, text, number) == "12-Nov-2026"
    assert b.settle("12-Nov-2026", far, SEA, "Date: 11/12/2026") == "11-Dec-2026"


def test_sea_allows_an_older_invoice_than_air():
    bill = date(2026, 12, 15)                           # 33 days after 12 Nov (MAA/SI/04363)
    assert b.settle("12-Nov-2026", bill, SEA) == "12-Nov-2026"
    assert b.settle("12-Nov-2026", bill, AIR) == "11-Dec-2026"


def test_left_alone():
    assert b.settle("10-Dec-2026", BILL, SEA) == "10-Dec-2026"          # already near the bill
    assert b.settle("25-Jun-2026", BILL, SEA) == "25-Jun-2026"          # one way to read it
    assert b.settle("05-May-2026", BILL, SEA) == "05-May-2026"
    assert b.settle("03-Feb-2026", BILL, SEA) == "03-Feb-2026"          # neither reading is near
    assert b.settle("12-Oct-2026", None, SEA) == "12-Oct-2026"          # no bill
    assert b.settle("12-Oct-2026", BILL, "Sea Export") == "12-Oct-2026"
    assert b.settle("", BILL, SEA) == "" and b.settle(None, BILL, SEA) is None
    assert b.settle("not a date", BILL, SEA) == "not a date"


def test_the_bill_is_used_only_when_it_is_certain():
    came = date(2026, 12, 14)
    assert b.bill_day(["24-Dec-2026"], came) == BILL
    assert b.bill_day(["10-Dec-2026"], came) == date(2026, 12, 10)      # 12 Oct cannot be this job's bill
    assert b.bill_day(["11-Dec-2026"], came) is None                    # 12 Nov could be
    assert b.bill_day(["10-Dec-2026"], None) is None
    assert b.bill_day(["24-Dec-2026", "20-Dec-2026"], came) is None     # two bills
    assert b.bill_day(["24-Dec-2026", "24-Dec-2026"], came) == BILL
    assert b.bill_day([None, "", "x"], came) is None


def _job(db, mode=SEA, bill="24-Dec-2026", text="Cust Code : 10/12/2026", **date_kw):
    t = make_tenant(db, name=f"T{uuid4()}")
    g = TemplateGroup(tenant_id=t.id, name="Import", status="approved", mode=mode, entry_mode="excel")
    db.add(g)
    db.commit()
    job = Job(tenant_id=t.id, group_id=g.id, reference="JOB-D1", status="extracting",
              created_at=datetime(2026, 12, 28, tzinfo=timezone.utc))
    inv = TemplateDocument(tenant_id=t.id, group_id=g.id, name="Invoice")
    db.add_all([job, inv])
    db.commit()
    d = JobDocument(tenant_id=t.id, job_id=job.id, template_document_id=inv.id, page_count=1, extracted_json={"text": text})
    db.add(d)
    db.commit()
    db.add_all([JobFieldValue(tenant_id=t.id, job_id=job.id, job_document_id=doc, label_name=label, extracted_value=v, **kw)
                for doc, label, v, kw in ((d.id, "Invoice Date", "12-Oct-2026", date_kw), (d.id, "Invoice No", "4101249331", {}),
                                          (None, "HBL Date", bill, {}))])
    db.commit()
    return job


def _date(db, job):
    return db.query(JobFieldValue).filter(JobFieldValue.job_id == job.id, JobFieldValue.label_name == "Invoice Date").one()


def test_a_job_is_put_right_and_marked_to_check(db_session):
    job = _job(db_session)
    assert b.safe_apply(db_session, job, SEA) == 1
    fv = _date(db_session, job)
    assert fv.value == "10-Dec-2026" and fv.value_source == b.SOURCE and "24-Dec-2026" in fv.source_note
    assert b.safe_apply(db_session, job, SEA) == 0                      # a second run changes nothing


def test_a_job_is_left_alone(db_session):
    for job, mode in ((_job(db_session, corrected_value="12-Oct-2026"), SEA), (_job(db_session, bill=""), SEA),
                      (_job(db_session), "Air Export"), (_job(db_session, text="Date 12 Oct 2026"), SEA)):
        assert b.safe_apply(db_session, job, mode) == 0
        assert _date(db_session, job).value == "12-Oct-2026" and _date(db_session, job).value_source is None


def test_a_failure_never_stops_the_extraction(db_session, monkeypatch):
    job = _job(db_session)
    monkeypatch.setattr(b, "apply", lambda *a: 1 / 0)
    assert b.safe_apply(db_session, job, SEA) == 0
    assert _date(db_session, job).value == "12-Oct-2026"
