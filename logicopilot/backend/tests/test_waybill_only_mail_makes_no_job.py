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
