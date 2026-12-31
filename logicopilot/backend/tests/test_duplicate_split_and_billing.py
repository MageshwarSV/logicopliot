"""A duplicate Cargora makes is Cargora's mistake: held before reading where possible, never billed.

1. Mail intake: a shipment split out of a pre-alert covering several shipments is checked for its
   OWN house bill against the customer's recent jobs, before anything is downloaded or OCR'd
   (production, 18 Dec 2026: the DHL original of a pre-alert 4S had forwarded an hour earlier was
   split into the same 13 shipments and all 13 became jobs again). Its sister shipments never hold
   it, and a mail that names nothing already known still becomes a job exactly as before.
2. Billing: the pages of a job flagged possible_duplicate are not billed - also once it is deleted;
   approving it as a separate shipment bills them again. A job the ERP says already exists is the
   customer's own duplicate and stays billed.

Offline: AI and OCR are stand-ins."""
from datetime import date, datetime, timezone
from email import message_from_bytes
from email.message import EmailMessage
from unittest.mock import patch

import fitz

from app.core import prealert_shipments as ps
from app.core.billing import compute_usage, record_billable_pages, set_duplicate_pages
from app.core.email_puller import _mailbox_setup, _process_one_message
from app.models.billable_page_event import BillablePageEvent
from app.models.custom_field import CustomField
from app.models.duplicate_email import DuplicateEmail
from app.models.email_seen import EmailSeen
from app.models.job import Job, JobFieldValue
from app.models.template_document import TemplateDocument
from app.models.template_group import TemplateGroup
from tests.conftest import login, make_tenant, make_user


def _pdf(text: str) -> bytes:
    doc = fitz.open()
    doc.new_page().insert_text((72, 72), text)
    data = doc.tobytes()
    doc.close()
    return data


def _setup(db, name="Split Tenant"):
    tenant = make_tenant(db, name=name)
    group = TemplateGroup(tenant_id=tenant.id, name="Air import", status="ready", mode="Air Import")
    db.add(group)
    db.flush()
    inv = TemplateDocument(tenant_id=tenant.id, group_id=group.id, name="Invoice", doc_type="Invoice",
                           is_required=True)
    db.add(inv)
    db.add(CustomField(tenant_id=tenant.id, group_id=group.id, label_name="consignee",
                       kind="hardcoded", hardcoded_value="Test Consignee Co"))
    db.commit()
    ctx, _early = _mailbox_setup(db, tenant.id, forced_group_id=group.id)
    return tenant, group, inv, ctx


def _earlier_job(db, tenant, group, ref, hbl):
    job = Job(tenant_id=tenant.id, group_id=group.id, reference=ref, status="completed")
    db.add(job)
    db.commit()
    db.add(JobFieldValue(tenant_id=tenant.id, job_id=job.id, label_name="HBL No", extracted_value=hbl))
    db.commit()
    return job


def _split_child(hawb: str, subject: str, parent_id: str = "parent@dhl.com") -> tuple[bytes, str]:
    """One shipment of a split pre-alert, built the way prealert_shipments.split_message builds it."""
    msg = EmailMessage()
    msg["Message-ID"] = f"<{parent_id}>"
    msg["From"] = "ops@dhl.com"
    msg["Subject"] = subject
    msg.set_content("pre-alert")
    raw = ps.split_message(msg, subject, [{"hawb": hawb}], [(f"{hawb}.pdf", _pdf("invoice"))],
                           {hawb: [0]})[0]
    mid = message_from_bytes(raw)["Message-ID"].strip("<>")
    return raw, mid


def _plain(subject: str, mid: str) -> bytes:
    msg = EmailMessage()
    msg["Message-ID"] = f"<{mid}>"
    msg["From"] = "ops@agent.com"
    msg["Subject"] = subject
    msg.set_content("attached")
    msg.add_attachment(_pdf("invoice"), maintype="application", subtype="pdf", filename="INV.pdf")
    return msg.as_bytes()


def _run(db, ctx, raw, inv):
    with patch("app.core.docai.ocr_page_image", return_value={"text": "invoice", "tokens": []}) as ocr, \
         patch("app.core.classifier_air_import.assign_documents_detailed",
               side_effect=lambda prepared, c, **k: [[{"key": inv.id, "pages": [1], "evidence": "e"}] for _ in prepared]), \
         patch("app.api.v1.jobs.run_extraction"):
        result = _process_one_message(
            db, b"1", raw, ctx, mail_email=None, mail_app_password=None, mail_host=None,
            extraction_engine="ocr_gpt4o_mini", vision_engine_model="gpt-5-mini",
            custom_filter_texts=[], reexamine=False)
    return result, ocr.called


# ---- 1. mail intake ---------------------------------------------------------------------------

def test_a_split_shipment_an_earlier_job_already_has_is_held_before_any_page_is_read(db_session):
    tenant, group, inv, ctx = _setup(db_session)
    first = _earlier_job(db_session, tenant, group, "MAA/AI/38480/26-27", "1810452346")
    raw, _mid = _split_child("1810452346", "PRE-ALERT 18-12-2026 -- NEED CHECKLIST //1810452346")
    result, ocr_called = _run(db_session, ctx, raw, inv)
    assert result.get("duplicate") is True and not result.get("job_id")
    assert not ocr_called                                            # nothing read, nothing billed
    held = db_session.query(DuplicateEmail).filter(DuplicateEmail.bl_number == "1810452346").one()
    assert held.original_job_id == first.id                          # on Duplicate Emails to decide
    assert db_session.query(Job).filter(Job.tenant_id == tenant.id).count() == 1
    assert db_session.query(BillablePageEvent).filter(BillablePageEvent.tenant_id == tenant.id).count() == 0


def test_a_sister_shipment_s_number_in_the_subject_never_holds_a_split_shipment(db_session):
    tenant, group, inv, ctx = _setup(db_session)
    _earlier_job(db_session, tenant, group, "MAA/AI/1", "1810452346")
    # its own HAWB is new; the subject also names the sister that already has a job
    raw, _mid = _split_child("1905309486", "PRE-ALERT //1810452346 // NOKIA")
    result, ocr_called = _run(db_session, ctx, raw, inv)
    assert result.get("job_id") and not result.get("duplicate")
    assert ocr_called


def test_a_new_split_shipment_still_becomes_a_job(db_session):
    tenant, group, inv, ctx = _setup(db_session)
    raw, _mid = _split_child("2236077303", "PRE-ALERT 18-12-2026 -- NEED CHECKLIST //2236077303")
    result, _ = _run(db_session, ctx, raw, inv)
    assert result.get("job_id") and not result.get("duplicate")


def test_a_split_shipment_retried_is_not_held_by_the_job_it_made_itself(db_session):
    tenant, group, inv, ctx = _setup(db_session)
    raw, mid = _split_child("6160720495", "PRE-ALERT //6160720495")
    own = _earlier_job(db_session, tenant, group, "JOB-OWN", "6160720495")
    db_session.add(EmailSeen(message_id=mid, verdict="matched", job_id=own.id))
    db_session.commit()
    from app.core.duplicate_hbl import job_for_split_shipment

    assert job_for_split_shipment(db_session, tenant.id, "6160720495", mid) == (None, None)
    other, hbl = job_for_split_shipment(db_session, tenant.id, "6160720495", "another@mail")
    assert other.id == own.id and hbl == "6160720495"


def test_another_customer_s_job_never_holds_a_split_shipment(db_session):
    _t1, _g1, inv, ctx = _setup(db_session, name="Customer One")
    t2 = make_tenant(db_session, name="Customer Two")
    g2 = TemplateGroup(tenant_id=t2.id, name="Air import", status="ready", mode="Air Import")
    db_session.add(g2)
    db_session.commit()
    _earlier_job(db_session, t2, g2, "OTHER/1", "9481244640")
    raw, _mid = _split_child("9481244640", "PRE-ALERT //9481244640")
    result, _ = _run(db_session, ctx, raw, inv)
    assert result.get("job_id") and not result.get("duplicate")


def test_an_ordinary_mail_is_checked_exactly_as_before(db_session):
    tenant, group, inv, ctx = _setup(db_session)
    _earlier_job(db_session, tenant, group, "MAA/AI/2", "CN708610296")
    result, ocr_called = _run(db_session, ctx, _plain("Pre-Alert //CN708610296", "plain-1@agent.com"), inv)
    assert result.get("duplicate") is True and not ocr_called
    result, _ = _run(db_session, ctx, _plain("Pre-Alert //CN999999999", "plain-2@agent.com"), inv)
    assert result.get("job_id") and not result.get("duplicate")


# ---- 2. billing -------------------------------------------------------------------------------

def _billed_job(db, tenant, group, ref, pages, status="extracted", **kw):
    job = Job(tenant_id=tenant.id, group_id=group.id, reference=ref, status=status, **kw)
    db.add(job)
    db.commit()
    record_billable_pages(db, job, pages)
    db.commit()
    return job


def _pages(db, tenant) -> int:
    today = datetime.now(timezone.utc).date()
    return compute_usage(db, tenant.id, date(today.year, today.month, 1)).total_pages


def test_a_duplicate_job_s_pages_are_not_billed_even_after_it_is_deleted(db_session):
    tenant, group, _inv, _ctx = _setup(db_session, name="Bill Tenant")
    _billed_job(db_session, tenant, group, "JOB-FIRST", 5)
    copy = _billed_job(db_session, tenant, group, "JOB-COPY", 3)
    assert _pages(db_session, tenant) == 8
    copy.status = "possible_duplicate"
    set_duplicate_pages(db_session, copy.id, True)
    db_session.commit()
    assert _pages(db_session, tenant) == 5
    db_session.delete(copy)
    db_session.commit()
    assert _pages(db_session, tenant) == 5                           # the ledger row stays, unbilled


def test_pages_read_for_a_job_already_flagged_are_not_billed(db_session):
    tenant, group, _inv, _ctx = _setup(db_session, name="Bill Tenant 2")
    _billed_job(db_session, tenant, group, "JOB-DUP", 4, status="possible_duplicate")
    assert _pages(db_session, tenant) == 0


def test_approving_a_duplicate_as_a_separate_shipment_bills_its_pages(client, db_session):
    tenant, group, _inv, _ctx = _setup(db_session, name="Bill Tenant 3")
    first = _billed_job(db_session, tenant, group, "JOB-A", 2)
    copy = _billed_job(db_session, tenant, group, "JOB-B", 6, duplicate_of_job_id=first.id)
    copy.status = "possible_duplicate"
    set_duplicate_pages(db_session, copy.id, True)
    db_session.commit()
    assert _pages(db_session, tenant) == 2
    op = make_user(db_session, role="tenant_admin", tenant=tenant, email="dup-bill-ta@example.com")
    r = login(client, op.email)
    assert r.status_code == 200, r.text
    with patch("app.core.auto_erp.safe_maybe_auto_submit"):
        r = client.post(f"/api/v1/jobs/{copy.id}/duplicate-decision", json={"decision": "approve"})
    assert r.status_code == 200, r.text
    db_session.expire_all()
    assert _pages(db_session, tenant) == 8


def test_a_job_the_erp_already_has_is_the_customer_s_duplicate_and_is_billed(db_session):
    tenant, group, _inv, _ctx = _setup(db_session, name="Bill Tenant 4")
    _billed_job(db_session, tenant, group, "JOB-ERP", 7, gk2_status="already_submitted")
    assert _pages(db_session, tenant) == 7


# ---- 3. a job still waiting for its invoice, and the mail that brings it (31 Dec 2026) ----------

def _invoice_mail(subject, mid, filename):
    return _plain(subject, mid).replace(b"INV.pdf", filename.encode())


def test_a_mail_with_the_invoice_is_read_when_the_first_job_still_waits_for_it(db_session):
    tenant, group, inv, ctx = _setup(db_session)
    first = _earlier_job(db_session, tenant, group, "JOB-0C13E2", "RAF0738345")
    first.status, first.completed_at = "extracted", None
    db_session.commit()
    subject = "Pre-alert // RAF0738345 // documents"
    result, _ = _run(db_session, ctx, _invoice_mail(subject, "a@x", "HAWB.pdf"), inv)
    assert result.get("duplicate") is True                              # no invoice in it: held as before
    result, _ = _run(db_session, ctx, _invoice_mail(subject, "b@x", "RAF_Commercial Invoice_1.pdf"), inv)
    assert result.get("job_id") and not result.get("duplicate")


def test_a_labelled_bill_is_treated_the_same_and_a_finished_job_still_holds_the_mail(db_session):
    tenant, group, inv, ctx = _setup(db_session)
    first = _earlier_job(db_session, tenant, group, "JOB-3C3058", "6396094057")
    first.status, first.completed_at = "extracted", None
    db_session.add(EmailSeen(message_id="first@x", verdict="matched", job_id=first.id, sender="ops@agent.com",
                             bl_number="6396094057"))
    db_session.commit()
    subject = "PRE ALERT // HAWB No : 6396094057"
    result, _ = _run(db_session, ctx, _invoice_mail(subject, "c@x", "6396094057_Commercial Invoice_1.pdf"), inv)
    assert result.get("job_id") and not result.get("duplicate")

    first.status = "completed"
    db_session.query(Job).filter(Job.id == result["job_id"]).update({"status": "completed"})
    db_session.commit()
    result, _ = _run(db_session, ctx, _invoice_mail(subject, "d@x", "6396094057_Commercial Invoice_1.pdf"), inv)
    assert result.get("duplicate") is True
