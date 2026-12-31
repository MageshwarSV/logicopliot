"""One shipment, one job: the house bill (HBL / HAWB) check - app/core/duplicate_hbl.py.

Before a job is made, a subject number that is already a recent job's HBL holds the mail; after
extraction, a job whose HBL another job of the same customer already has is held as a possible
duplicate (never sent to the ERP by itself)."""
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from app.api.v1.jobs import run_extraction
from app.core.duplicate_hbl import (is_master_awb, job_for_subject, job_house_bills, same_house_bill,
                                    same_shipment_in_erp, subject_numbers)
from app.core.system_settings import set_extraction_engine
from app.models.erp_job_register import ErpJobRegister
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


# ---- the last gate before the ERP --------------------------------------------------------------

from app.api.v1.jobs import _run_gk2_submission  # noqa: E402
from app.core.duplicate_hbl import erp_block_reason, same_shipment_in_erp  # noqa: E402
from app.core.failure_codes import classify  # noqa: E402


def _vals(db, tenant, job, **labels):
    for label, value in labels.items():
        db.add(JobFieldValue(tenant_id=tenant.id, job_id=job.id, label_name=label.replace("_", " "),
                             extracted_value=value))
    db.commit()


def test_a_job_whose_house_bill_is_already_in_the_erp_is_never_entered(db_session):
    t = make_tenant(db_session)
    g = _group(db_session, t)
    _job(db_session, t, g, "MAA/AI/38399/26-27", "BKK11000936", status="completed", days_ago=1)
    dup = _job(db_session, t, g, "MAA/AI/38406/26-27", "BKK-11000936", gk2_status="preparing_erp")
    _run_gk2_submission(db_session, dup.id, is_excel_entry=True)
    db_session.refresh(dup)
    assert dup.gk2_status == "failed" and dup.erp_status == "error"
    assert "MAA/AI/38399/26-27" in dup.erp_reason
    assert classify(dup.erp_reason) == "duplicate_shipment"     # never auto-retried


def test_a_house_bill_the_operator_typed_in_later_is_still_caught(db_session):
    t = make_tenant(db_session)
    g = _group(db_session, t)
    _job(db_session, t, g, "MAA/AI/1", "HKG0947746", status="completed", days_ago=1)
    dup = _job(db_session, t, g, "JOB-NEW", None)
    db_session.add(JobFieldValue(tenant_id=t.id, job_id=dup.id, label_name="HBL No",
                                 extracted_value="", corrected_value="HKG 0947746"))
    db_session.commit()
    assert erp_block_reason(db_session, dup)


def test_an_approved_separate_job_is_still_stopped_but_an_admin_allow_lets_it_go(db_session):
    from app.core.duplicate_hbl import allow_same_house_bill

    t = make_tenant(db_session)
    g = _group(db_session, t)
    orig = _job(db_session, t, g, "MAA/AI/1", "HKG0947746", status="completed", days_ago=1)
    dup = _job(db_session, t, g, "JOB-NEW", "HKG0947746", duplicate_of_job_id=orig.id)
    assert erp_block_reason(db_session, dup)
    allow_same_house_bill(dup)
    db_session.commit()
    assert erp_block_reason(db_session, dup) is None


def test_only_jobs_really_in_the_erp_count(db_session):
    t = make_tenant(db_session)
    g = _group(db_session, t)
    _job(db_session, t, g, "JOB-A", "SEC138542304", days_ago=1)                          # just extracted
    _job(db_session, t, g, "JOB-B", "SEC138542304", status="possible_duplicate", days_ago=1)
    _job(db_session, t, g, "JOB-C", "SEC138542304", erp_status="already_submitted", days_ago=1)
    new = _job(db_session, t, g, "JOB-NEW", "SEC138542304")
    assert same_shipment_in_erp(db_session, new) == (None, "")


def test_two_copies_approved_together_the_earlier_job_goes(db_session):
    t = make_tenant(db_session)
    g = _group(db_session, t)
    early = _job(db_session, t, g, "JOB-EARLY", "HANR0648930", gk2_status="preparing_erp", days_ago=0.01)
    late = _job(db_session, t, g, "JOB-LATE", "HANR0648930", gk2_status="preparing_erp")
    assert erp_block_reason(db_session, early) is None
    assert erp_block_reason(db_session, late)


def test_no_house_bill_master_bill_and_invoice_together_decide(db_session):
    t = make_tenant(db_session)
    g = _group(db_session, t)
    orig = _job(db_session, t, g, "MAA/AI/9", None, status="completed", days_ago=1)
    _vals(db_session, t, orig, MAWB_Number="176-31078832", Invoice_No="INV-77")
    same = _job(db_session, t, g, "JOB-S", None)
    _vals(db_session, t, same, MAWB_Number="17631078832", Invoice_No="inv 77")
    other_inv = _job(db_session, t, g, "JOB-O", None)
    _vals(db_session, t, other_inv, MAWB_Number="176-31078832", Invoice_No="INV-78")
    assert erp_block_reason(db_session, same)
    assert erp_block_reason(db_session, other_inv) is None      # same master, different shipment


def test_another_customers_job_never_blocks(db_session):
    t, t2 = make_tenant(db_session), make_tenant(db_session, name="Other Tenant")
    g, g2 = _group(db_session, t), _group(db_session, t2)
    _job(db_session, t2, g2, "X/1", "HKG0947746", status="completed", days_ago=1)
    new = _job(db_session, t, g, "JOB-NEW", "HKG0947746")
    assert erp_block_reason(db_session, new) is None


def test_only_an_admin_can_allow_a_same_shipment_job(client, db_session):
    from tests.conftest import login, make_user

    t = make_tenant(db_session)
    g = _group(db_session, t)
    job = _job(db_session, t, g, "JOB-NEW", "HKG0947746")
    admin = make_user(db_session, role="tenant_admin", tenant=t, email="same-ship-ta@example.com")
    op = make_user(db_session, role="operator", tenant=t, email="same-ship-op@example.com")
    r = login(client, op.email)
    assert r.status_code == 200, r.text
    assert client.post(f"/api/v1/jobs/{job.id}/allow-same-shipment").status_code == 403
    login(client, admin.email)
    assert client.post(f"/api/v1/jobs/{job.id}/allow-same-shipment").status_code == 200
    db_session.refresh(job)
    assert "same_house_bill_ok" in (job.accepted_verifications or [])


# ---- the job ITSELF already in the ERP ---------------------------------------------------------

from app.core.duplicate_hbl import erp_job_number, reread_block_reason  # noqa: E402


def _in_erp_job(db, t, g, ref="MAA/AI/38302/26-27", **kw):
    now = datetime.now(timezone.utc)
    return _job(db, t, g, ref, "KULA2605514", completed_at=now, erp_first_submitted_at=now, **kw)


def test_a_job_entered_into_the_erp_knows_its_erp_number(db_session):
    t = make_tenant(db_session)
    g = _group(db_session, t)
    assert erp_job_number(db_session, _in_erp_job(db_session, t, g)) == "MAA/AI/38302/26-27"
    captured = _job(db_session, t, g, "JOB-ABC123", None,
                    erp_captured={"ERP_Job_No": {"value": "MAA/AI/1/26-27"}})
    assert erp_job_number(db_session, captured) == "MAA/AI/1/26-27"
    # never entered (placeholder name, nothing captured) - or finished without an ERP entry
    assert erp_job_number(db_session, _job(db_session, t, g, "JOB-ABC124", None)) is None
    assert erp_job_number(db_session, _job(db_session, t, g, "JOB-ABC125", None,
                                           completed_at=datetime.now(timezone.utc))) is None


def test_a_job_already_in_the_erp_cannot_be_read_again(client, db_session):
    from tests.conftest import login, make_user

    t = make_tenant(db_session)
    g = _group(db_session, t)
    job = _in_erp_job(db_session, t, g)
    admin = make_user(db_session, role="tenant_admin", tenant=t, email="reread-ta@example.com")
    login(client, admin.email)
    r = client.post(f"/api/v1/jobs/{job.id}/extract")
    assert r.status_code == 409 and "Already in the ERP as MAA/AI/38302/26-27" in r.json()["detail"]
    db_session.refresh(job)
    assert job.status == "extracted"                  # untouched
    assert reread_block_reason(db_session, job)


def test_a_job_already_in_the_erp_is_never_entered_again(db_session):
    t = make_tenant(db_session)
    g = _group(db_session, t)
    job = _in_erp_job(db_session, t, g, gk2_status="preparing_erp")
    _run_gk2_submission(db_session, job.id, is_excel_entry=True)
    db_session.refresh(job)
    assert job.gk2_status == "failed" and "already there as MAA/AI/38302/26-27" in job.erp_reason
    assert classify(job.erp_reason) == "duplicate_shipment"


# ---- a job holding only the waybill written from a mail's text (19 Dec 2026) --------------------

def _doc(db, tenant, group, job, name):
    td = db.query(TemplateDocument).filter_by(group_id=group.id).first()
    if td is None:
        td = TemplateDocument(tenant_id=tenant.id, group_id=group.id, name="Invoice", doc_type="Invoice")
        db.add(td)
        db.commit()
    db.add(JobDocument(tenant_id=tenant.id, job_id=job.id, template_document_id=td.id,
                       original_name=name, page_count=1, file_index=0))
    db.commit()


def test_a_real_pre_alert_is_not_held_for_an_earlier_waybill_only_job(db_session):
    t = make_tenant(db_session)
    g = _group(db_session, t)
    empty = _job(db_session, t, g, "JOB-EA4E34", "8733123722", days_ago=0.01)
    _doc(db_session, t, g, empty, "AWB_8733123722.pdf")
    real = _job(db_session, t, g, "JOB-ABB4E0", "8733123722", status="extracting")
    _doc(db_session, t, g, real, "8733123722.pdf")
    _doc(db_session, t, g, real, "commercial invoice 4512736659.pdf")
    assert same_house_bill(db_session, real) is None
    db_session.refresh(empty)
    assert empty.status == "possible_duplicate" and empty.duplicate_of_job_id == real.id


def test_an_earlier_job_with_documents_or_worked_on_stays_the_original(db_session):
    t = make_tenant(db_session)
    g = _group(db_session, t)
    orig = _job(db_session, t, g, "JOB-ORIG", "5563507305", days_ago=0.01)
    _doc(db_session, t, g, orig, "invoice.pdf")
    new = _job(db_session, t, g, "JOB-NEW", "5563507305", status="extracting")
    _doc(db_session, t, g, new, "invoice copy.pdf")
    assert same_house_bill(db_session, new).id == orig.id

    worked = _job(db_session, t, g, "JOB-WORKED", "7417692715", days_ago=0.01,
                  review_started_at=datetime.now(timezone.utc))
    _doc(db_session, t, g, worked, "AWB_7417692715.pdf")
    new2 = _job(db_session, t, g, "JOB-NEW2", "7417692715", status="extracting")
    _doc(db_session, t, g, new2, "invoice.pdf")
    assert same_house_bill(db_session, new2).id == worked.id


def test_two_waybill_only_jobs_keep_the_old_rule(db_session):
    t = make_tenant(db_session)
    g = _group(db_session, t)
    first = _job(db_session, t, g, "JOB-A", "1847114032", days_ago=0.01)
    _doc(db_session, t, g, first, "AWB_1847114032.pdf")
    second = _job(db_session, t, g, "JOB-B", "1847114032", status="extracting")
    _doc(db_session, t, g, second, "AWB_1847114032.pdf")
    assert same_house_bill(db_session, second).id == first.id


def test_the_subject_check_skips_an_untouched_waybill_only_job(db_session):
    t = make_tenant(db_session)
    g = _group(db_session, t)
    empty = _job(db_session, t, g, "JOB-EMPTY", "8033684584")
    _doc(db_session, t, g, empty, "AWB_8033684584.pdf")
    subject = "Today Landing - DHL AWB No - CARGO - 8033684584 - SALCOMP"
    assert job_for_subject(db_session, t.id, subject) == (None, None)
    _doc(db_session, t, g, empty, "8033684584-976-CAN-CAN.pdf")
    assert job_for_subject(db_session, t.id, subject)[0].id == empty.id


# ---- several houses under one master air waybill (23 Dec 2026) -----------------------------------

def _add_hbl(db, job, value):
    db.add(JobFieldValue(tenant_id=job.tenant_id, job_id=job.id, label_name="HBL No", extracted_value=value))
    db.commit()


def test_master_awb_shape():
    for m in ("217-10886573", "160 13139033", "23271302475", "828-57156470", "31293077692"):
        assert is_master_awb(m), m
    for n in ("4915213280", "SEC138542369", "21710886574", "123456789012", "TPEA2673607"):
        assert not is_master_awb(n), n


def test_subject_numbers_leave_out_an_unlabelled_master_next_to_a_house():
    assert subject_numbers("RE: PRE-ALERT // SIN TO MAA // 217-10886573 // SEC138542369") == {"SEC138542369"}
    assert subject_numbers("AWB 176-68972735 pre alert") == {"17668972735"}


def test_two_houses_sharing_a_master_are_not_duplicates(db_session):
    # Vishay: 4915213281 went to the ERP; 4915213280 was archived as its copy because a freight
    # certificate page on both read the master 828-57156470 as "HBL No".
    t = make_tenant(db_session)
    g = _group(db_session, t)
    first = _job(db_session, t, g, "MAA/AI/39150", "4915213281", status="completed", days_ago=0)
    _add_hbl(db_session, first, "828-57156470")
    second = _job(db_session, t, g, "JOB-B4B1B0", "4915213280", status="extracting")
    _add_hbl(db_session, second, "828-57156470")
    assert job_house_bills(db_session, second.id) == {"4915213280"}
    assert same_house_bill(db_session, second) is None
    assert same_shipment_in_erp(db_session, second) == (None, "")


def test_a_direct_awb_known_only_by_its_master_is_still_caught(db_session):
    t = make_tenant(db_session)
    g = _group(db_session, t)
    orig = _job(db_session, t, g, "MAA/AI/1", "176-68972735", days_ago=1)
    new = _job(db_session, t, g, "JOB-NEW", "17668972735", status="extracting")
    assert same_house_bill(db_session, new).id == orig.id


# ---- the first mail came without the invoice, a later one brings it (31 Dec 2026, HEL0174769) ------

def _required(db, tenant, group):
    tds = [TemplateDocument(tenant_id=tenant.id, group_id=group.id, name=n, doc_type=n, is_required=True)
           for n in ("Invoice", "BL")]
    db.add_all(tds)
    db.commit()
    return tds


def _file(db, job, td, name):
    db.add(JobDocument(tenant_id=job.tenant_id, job_id=job.id, template_document_id=td.id, original_name=name,
                       file_path=f"uploads/{name}", page_count=1, file_index=0))
    db.commit()


def _waiting(db, **kw):
    t = make_tenant(db)
    g = _group(db, t)
    inv, bl = _required(db, t, g)
    first = _job(db, t, g, "JOB-F48DA1", "HEL0174769", days_ago=1, **kw)
    _file(db, first, bl, "HAWB.pdf")
    return t, g, inv, bl, first


def test_the_mail_with_the_invoice_takes_the_place_of_the_job_still_waiting_for_it(db_session):
    t, g, inv, bl, first = _waiting(db_session)
    real = _job(db_session, t, g, "JOB-7844ED", "HEL0174769", status="extracting")
    _file(db_session, real, bl, "HAWB copy.pdf")
    _file(db_session, real, inv, "invoice.pdf")
    assert same_house_bill(db_session, real) is None
    db_session.refresh(first)
    assert first.status == "possible_duplicate" and first.duplicate_of_job_id == real.id


def test_a_second_mail_that_lacks_the_invoice_too_is_still_the_copy(db_session):
    t, g, inv, bl, first = _waiting(db_session)
    again = _job(db_session, t, g, "JOB-AGAIN", "HEL0174769", status="extracting")
    _file(db_session, again, bl, "HAWB.pdf")
    assert same_house_bill(db_session, again).id == first.id


def test_a_complete_first_job_or_one_somebody_worked_on_keeps_the_shipment(db_session):
    t, g, inv, bl, first = _waiting(db_session)
    _file(db_session, first, inv, "invoice.pdf")
    new = _job(db_session, t, g, "JOB-NEW", "HEL0174769", status="extracting")
    _file(db_session, new, bl, "HAWB.pdf")
    _file(db_session, new, inv, "invoice.pdf")
    assert same_house_bill(db_session, new).id == first.id

    worked = _job(db_session, t, g, "JOB-WORKED", "HEL0174770", days_ago=1, review_started_at=datetime.now(timezone.utc))
    _file(db_session, worked, bl, "HAWB.pdf")
    new2 = _job(db_session, t, g, "JOB-NEW2", "HEL0174770", status="extracting")
    _file(db_session, new2, bl, "HAWB.pdf")
    _file(db_session, new2, inv, "invoice.pdf")
    assert same_house_bill(db_session, new2).id == worked.id


def test_a_shipment_entered_in_the_erp_by_hand_never_gets_a_second_job(db_session):
    t, g, inv, bl, first = _waiting(db_session)
    now = datetime.now(timezone.utc)
    db_session.add(ErpJobRegister(tenant_id=t.id, erp_job_no="MAA/AI/1/26-27", job_date=now.date(),
                                  hbl_no="HEL-0174769", first_seen_at=now, last_seen_at=now))
    db_session.commit()
    new = _job(db_session, t, g, "JOB-NEW", "HEL0174769", status="extracting")
    _file(db_session, new, bl, "HAWB.pdf")
    _file(db_session, new, inv, "invoice.pdf")
    assert same_house_bill(db_session, new).id == first.id


def test_the_erp_job_is_also_recognised_by_its_invoice_number_alone(db_session):
    t, g, inv, bl, first = _waiting(db_session)
    now = datetime.now(timezone.utc)
    db_session.add(ErpJobRegister(tenant_id=t.id, erp_job_no="MAA/SI/1/26-27", job_date=now.date(),
                                  invoice_no="IDHY202611069", first_seen_at=now, last_seen_at=now))
    db_session.commit()
    new = _job(db_session, t, g, "JOB-NEW", "HEL0174769", status="extracting")
    _file(db_session, new, bl, "HAWB.pdf")
    _file(db_session, new, inv, "invoice.pdf")
    _vals(db_session, t, new, Invoice_No="IDHY-202611069")
    assert same_house_bill(db_session, new).id == first.id


def test_a_hand_entered_erp_job_saying_various_is_recognised_by_packages_and_weight(db_session):
    t, g, inv, bl, first = _waiting(db_session)
    now = datetime.now(timezone.utc)
    row = ErpJobRegister(tenant_id=t.id, erp_job_no="MAA/AI/39996/26-27", job_date=now.date(), invoice_no="Various",
                         no_of_packages="4 PKG", gross_wt="778.000 KGS", first_seen_at=now, last_seen_at=now)
    db_session.add(row)
    db_session.commit()
    new = _job(db_session, t, g, "JOB-NEW", "HEL0174769", status="extracting")
    _file(db_session, new, bl, "HAWB.pdf")
    _file(db_session, new, inv, "invoice.pdf")
    _vals(db_session, t, new, package_count="4", Gross_Wt="778.00")
    assert same_house_bill(db_session, new).id == first.id
    # the same figures on another Cargora job's ERP job, or on one older than the first mail, say nothing
    row.cargora_job_id = "another-job"
    db_session.commit()
    assert same_house_bill(db_session, new) is None


def test_a_shipment_whose_invoice_came_hours_later_is_not_entered_by_itself(db_session):
    from app.core.duplicate_hbl import may_be_entered_by_hand

    t, g, inv, bl, first = _waiting(db_session)
    new = _job(db_session, t, g, "JOB-NEW", "HEL0174769", status="extracting")
    _file(db_session, new, bl, "HAWB.pdf")
    _file(db_session, new, inv, "invoice.pdf")
    assert may_be_entered_by_hand(db_session, new) is None              # an ordinary job is not held
    assert same_house_bill(db_session, new) is None
    db_session.commit()
    assert "JOB-F48DA1" in may_be_entered_by_hand(db_session, new)
    first.created_at = new.created_at - timedelta(minutes=5)            # both mails together: nobody typed it
    db_session.commit()
    assert may_be_entered_by_hand(db_session, new) is None


def test_the_first_mail_read_last_does_not_hide_the_one_with_the_invoice(db_session):
    t, g, inv, bl, first = _waiting(db_session, status="extracting")
    later = _job(db_session, t, g, "JOB-LATER", "HEL0174769")
    _file(db_session, later, bl, "HAWB.pdf")
    _file(db_session, later, inv, "invoice.pdf")
    assert same_house_bill(db_session, first).id == later.id
    db_session.refresh(later)
    assert later.status == "extracted"
