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
