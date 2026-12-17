"""One shipment, one job: the house bill (HBL / HAWB) check - app/core/duplicate_hbl.py.

Before a job is made, a subject number that is already a recent job's HBL holds the mail; after
extraction, a job whose HBL another job of the same customer already has is held as a possible
duplicate (never sent to the ERP by itself)."""
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from app.api.v1.jobs import run_extraction
from app.core.duplicate_hbl import job_for_subject, same_house_bill, subject_numbers
from app.core.system_settings import set_extraction_engine
from app.models.field_mark import FieldMark
from app.models.job import Job, JobDocument, JobFieldValue
from app.models.template_document import TemplateDocument
from app.models.template_group import TemplateGroup
from tests.conftest import make_tenant


def _group(db, tenant, name="Air Import"):
    g = TemplateGroup(tenant_id=tenant.id, name=name, status="approved")
    db.add(g)
    db.commit()
    db.refresh(g)
    return g


def _job(db, tenant, group, ref, hbl, *, status="extracted", days_ago=0, **kw):
    job = Job(tenant_id=tenant.id, group_id=group.id, reference=ref, status=status,
              created_at=datetime.now(timezone.utc) - timedelta(days=days_ago), **kw)
    db.add(job)
    db.commit()
    if hbl is not None:
        db.add(JobFieldValue(tenant_id=tenant.id, job_id=job.id, label_name="HBL No", extracted_value=hbl))
        db.commit()
    db.refresh(job)
    return job


# ---- subject numbers -------------------------------------------------------------------------

def test_subject_numbers_reads_unlabelled_numbers():
    assert "SEC138542304" in subject_numbers("RE: PRE-ALERT //SEC138542304")
    assert "HANR0648930" in subject_numbers("AIR PRE ALERT - HANR0648930 MOOWR")
    assert "45N0036704" in subject_numbers("FW: AWB- 45N0036704  Shipping Notice India BGL")


def test_subject_numbers_leaves_out_master_bills_words_and_short_numbers():
    nums = subject_numbers("Pre-alert MAWB :217-11539124 / ETD 16 / PRE-ALERT MOOWR")
    assert "21711539124" not in nums and "217" not in nums
    assert "MOOWR" not in nums and "16" not in nums


# ---- before the job: subject vs recent jobs' HBL ---------------------------------------------

def test_subject_naming_a_recent_jobs_hbl_finds_that_job(db_session):
    t = make_tenant(db_session)
    g = _group(db_session, t)
    orig = _job(db_session, t, g, "MAA/AI/1", "SEC-138542304")
    job, hbl = job_for_subject(db_session, t.id, "RE: PRE-ALERT // SEC138542304")
    assert job.id == orig.id and hbl == "SEC138542304"


def test_subject_check_never_crosses_customers_or_the_window(db_session):
    t1, t2 = make_tenant(db_session), make_tenant(db_session, name="Other Tenant")
    g2 = _group(db_session, t2)
    _job(db_session, t2, g2, "OTHER/1", "SEC138542304")
    assert job_for_subject(db_session, t1.id, "PRE-ALERT // SEC138542304") == (None, None)
    g1 = _group(db_session, t1)
    _job(db_session, t1, g1, "OLD/1", "HKG0947746", days_ago=40)
    assert job_for_subject(db_session, t1.id, "Pre-Alert | HKG0947746") == (None, None)


def test_a_held_possible_duplicate_is_not_an_original(db_session):
    t = make_tenant(db_session)
    g = _group(db_session, t)
    _job(db_session, t, g, "JOB-HELD", "BKK11000936", status="possible_duplicate")
    assert job_for_subject(db_session, t.id, "Pre-alert AWB: BKK11000936") == (None, None)


# ---- after extraction: same HBL ----------------------------------------------------------------

def test_a_later_job_with_the_same_hbl_is_a_duplicate_of_the_earlier(db_session):
    t = make_tenant(db_session)
    g = _group(db_session, t)
    orig = _job(db_session, t, g, "MAA/AI/38408", "HKG0947746", days_ago=1)
    new = _job(db_session, t, g, "JOB-NEW", "HKG 094 7746", status="extracting")
    assert same_house_bill(db_session, new).id == orig.id


def test_different_hbl_or_another_customer_is_not_a_duplicate(db_session):
    t, t2 = make_tenant(db_session), make_tenant(db_session, name="Other Tenant")
    g, g2 = _group(db_session, t), _group(db_session, t2)
    _job(db_session, t, g, "A", "HKG0947746", days_ago=1)
    _job(db_session, t2, g2, "B", "HKG0947999", days_ago=1)
    new = _job(db_session, t2, g2, "JOB-NEW", "HKG0947746", status="extracting")
    assert same_house_bill(db_session, new) is None


def test_two_copies_read_together_the_first_mail_keeps_the_job(db_session):
    t = make_tenant(db_session)
    g = _group(db_session, t)
    first = _job(db_session, t, g, "JOB-FIRST", "HANR0648930", status="extracting", days_ago=0.01)
    later = _job(db_session, t, g, "JOB-LATER", "HANR0648930")   # finished reading first
    assert same_house_bill(db_session, first) is None
    db_session.refresh(later)
    assert later.status == "possible_duplicate" and later.duplicate_of_job_id == first.id


def test_a_later_job_already_in_the_erp_keeps_it_and_the_first_is_held(db_session):
    t = make_tenant(db_session)
    g = _group(db_session, t)
    first = _job(db_session, t, g, "JOB-FIRST", "HANR0648930", status="extracting", days_ago=0.01)
    later = _job(db_session, t, g, "MAA/AI/2", "HANR0648930", status="completed",
                 erp_submitted_at=datetime.now(timezone.utc))
    assert same_house_bill(db_session, first).id == later.id


def test_a_job_approved_as_separate_or_re_read_is_not_held_again(db_session):
    t = make_tenant(db_session)
    g = _group(db_session, t)
    orig = _job(db_session, t, g, "A", "HKG0947746", days_ago=1)
    approved = _job(db_session, t, g, "B", "HKG0947746", duplicate_of_job_id=orig.id)
    assert same_house_bill(db_session, approved) is None
    rerun = _job(db_session, t, g, "C", "HKG0947746", extraction_is_rerun=True)
    assert same_house_bill(db_session, rerun) is None


# ---- end to end through run_extraction -------------------------------------------------------

def _template(db, tenant):
    g = _group(db, tenant)
    tdoc = TemplateDocument(tenant_id=tenant.id, group_id=g.id, name="HAWB", doc_type="HAWB")
    db.add(tdoc)
    db.commit()
    db.refresh(tdoc)
    for i, label in enumerate(("HBL No", "Invoice No")):
        db.add(FieldMark(tenant_id=tenant.id, document_id=tdoc.id, label_name=label,
                         page_number=1, x=0.1, y=0.1 + i * 0.1, width=0.2, height=0.05))
    db.commit()
    return g, tdoc


def _extract(db, tenant, g, tdoc, ref, values):
    job = Job(tenant_id=tenant.id, group_id=g.id, reference=ref, status="extracting")
    db.add(job)
    db.commit()
    db.add(JobDocument(tenant_id=tenant.id, job_id=job.id, template_document_id=tdoc.id,
                       file_path="fake/does-not-exist.pdf", page_count=1))
    db.commit()
    set_extraction_engine(db, "ocr_gpt4o_mini")
    text = " ".join(f"{k}: {v}" for k, v in values.items())
    with patch("app.api.v1.jobs.get_page_ocr", return_value={"layout_text": text, "text": text}), \
         patch("app.api.v1.jobs.extract_document_fields", return_value=values):
        run_extraction(db, job)
    db.refresh(job)
    return job


def test_run_extraction_holds_a_second_job_for_the_same_house_bill(db_session):
    t = make_tenant(db_session)
    g, tdoc = _template(db_session, t)
    first = _extract(db_session, t, g, tdoc, "JOB-1", {"HBL No": "BKK11000936", "Invoice No": "INV-1"})
    assert first.status == "extracted"
    # Different invoice wording, so the content checksum differs - the HBL still catches it.
    second = _extract(db_session, t, g, tdoc, "JOB-2", {"HBL No": "BKK-11000936", "Invoice No": "INV 1 rev"})
    assert second.status == "possible_duplicate"
    assert second.duplicate_of_job_id == first.id
    third = _extract(db_session, t, g, tdoc, "JOB-3", {"HBL No": "BKK11000950", "Invoice No": "INV-2"})
    assert third.status == "extracted"
