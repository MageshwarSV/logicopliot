"""A mail that brings nothing but the waybill Cargora writes from its own text makes no job
(email_puller.only_generated_waybill) - 19 Dec 2026: DHL charges notices and replies in old
threads became 27 jobs waiting for an invoice that never comes."""
from app.core.email_puller import only_generated_waybill


def test_only_the_generated_waybill_makes_no_job():
    assert only_generated_waybill(["Air Waybill"], True) is True


def test_a_mail_that_brought_any_document_keeps_its_job():
    assert only_generated_waybill(["Air Waybill", "Invoice"], True) is False
    assert only_generated_waybill(["Fright Certificate"], False) is False
    assert only_generated_waybill(["Air Waybill"], False) is False


def test_a_resumed_job_or_one_shipment_of_a_split_mail_is_kept():
    assert only_generated_waybill(["Air Waybill"], True, resume=True) is False
    assert only_generated_waybill(["Air Waybill"], True, split_child=True) is False


SLOTS = dict(waybill_name="Air Waybill", supporting=frozenset({"Fright Certificate"}))


def test_a_charges_notice_filed_as_freight_certificate_makes_no_job():
    """20 Dec 2026: JOB-597817 - DHL's ...-CAN-CAN.pdf alone, filed in the Freight Certificate slot."""
    assert only_generated_waybill(["Air Waybill", "Fright Certificate"], True, **SLOTS) is True
    assert only_generated_waybill(["Air Waybill"], True, **SLOTS) is True


def test_an_invoice_packing_list_or_real_waybill_keeps_the_job():
    assert only_generated_waybill(["Air Waybill", "Fright Certificate", "Invoice"], True, **SLOTS) is False
    assert only_generated_waybill(["Air Waybill", "Packing List"], True, **SLOTS) is False
    # A real waybill arrived: nothing was generated - always a job (17 such jobs were completed).
    assert only_generated_waybill(["Air Waybill", "Fright Certificate"], False, **SLOTS) is False
    assert only_generated_waybill(["Air Waybill", "Fright Certificate"], True, split_child=True, **SLOTS) is False


def test_a_discarded_not_a_prealert_job_leaves_no_billed_pages(db_session):
    """Owner's decision 20 Dec 2026 (evening): a mail that is not a pre-alert is not billed."""
    from app.core.email_puller import _discard_pre_created_job
    from app.models.billable_page_event import BillablePageEvent
    from app.models.job import Job
    from app.models.template_group import TemplateGroup
    from tests.conftest import make_tenant

    t = make_tenant(db_session)
    g = TemplateGroup(tenant_id=t.id, name="Air Import", status="approved")
    db_session.add(g)
    db_session.commit()
    job = Job(tenant_id=t.id, group_id=g.id, reference="JOB-CAN001", status="extracting")
    db_session.add(job)
    db_session.commit()
    db_session.add(BillablePageEvent(tenant_id=t.id, job_id=job.id, job_reference=job.reference,
                                     shipment_type="Air Import", page_count=2))
    db_session.commit()
    jid = job.id
    _discard_pre_created_job(db_session, job, unbill=True)
    assert db_session.query(BillablePageEvent).filter(BillablePageEvent.job_id == jid).count() == 0
    assert db_session.get(Job, jid) is None


def _pull(db_session, *, split_child: bool):
    """A mail with nothing attached, on an Air Import mailbox that writes waybills from the mail text."""
    import base64
    import json
    from email.message import EmailMessage
    from unittest.mock import patch

    from app.core import prealert_shipments as ps
    from app.core.email_puller import _process_one_message
    from tests.test_email_word_attachment import _template

    group, _inv, _pl, ctx = _template(db_session, "legacy")
    group.prealert_shipments = True
    db_session.commit()
    ctx["single_group"] = group
    row = {"hawb": "2599266666"}
    m = EmailMessage()
    m["From"] = "ops@dhl.example"
    m["To"] = "airimport@cargora.example"
    m["Subject"] = "RE: Today Landing - DHL AWB No - CARGO - 2599266666 - TRUSERVE"
    m["Message-ID"] = "<reply-no-files@dhl.example>"
    if split_child:
        m[ps.SHIPMENT_HEADER] = base64.b64encode(json.dumps(row).encode()).decode("ascii")
    m.set_content("We will arrange the revised invoice.")
    with patch("app.core.prealert_shipments.read_shipments", return_value=[row]) as model, \
         patch("app.core.docai.ocr_page_image", return_value={"text": "Air Waybill", "tokens": []}), \
         patch("app.core.classifier_air_import.assign_documents_detailed",
               side_effect=lambda prepared, slots, **_k: [[] for _ in prepared]), \
         patch("app.api.v1.jobs.run_extraction"):
        result = _process_one_message(
            db_session, b"1", m.as_bytes(), ctx, mail_email=None, mail_app_password=None, mail_host=None,
            extraction_engine="gpt5_mini_vision", vision_engine_model="gpt-5-mini",
            custom_filter_texts=[], reexamine=False, split_checked=True)
    return result, model


def test_a_reply_with_nothing_attached_makes_no_job(db_session):
    """30 Dec 2026: JOB-AE4D58 - the waybill written from the text counted as an attachment."""
    from app.models.email_seen import EmailSeen
    from app.models.job import Job

    result, model = _pull(db_session, split_child=False)
    assert not result.get("job_id") and "no document attachments" in result["reason"]
    assert db_session.query(Job).count() == 0
    # "no_documents": a later mail of the thread that brings the documents still goes through.
    assert db_session.query(EmailSeen).one().verdict == "no_documents"
    model.assert_not_called()               # and no AI was asked


def test_one_shipment_of_a_split_mail_still_gets_its_waybill(db_session):
    result, _ = _pull(db_session, split_child=True)
    assert result.get("job_id"), result
