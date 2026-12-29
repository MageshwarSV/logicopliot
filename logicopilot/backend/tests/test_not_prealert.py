"""Mails that are not a pre-alert make no job; follow-up mails are held as copies (28 Dec 2026)."""
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from app.core import not_prealert as np
from app.models.email_seen import EmailSeen
from app.models.job import Job, JobDocument, JobFieldValue
from app.models.pending_email import PendingEmail
from app.models.template_document import TemplateDocument
from app.models.template_group import TemplateGroup
from tests.conftest import make_tenant
from tests.test_email_puller_unclassified_pages import _fake_message, _mock_conn_with_one_message, _setup

SB = ("COCHIN CUSTOM HOUSE WILLINGDON ISLAND\nPort Code\nSB No\nSB Date\nINCOK1\n9896765\n23-DEC-26\nIEC/Br\n"
      "GSTIN/TYPE\nCB CODE\nTYPE\nINV\nITEM")
BE = "2630858\n20/07/2026\nBILL OF ENTRY FOR HOME CONSUMPTION\nPort Code\nCB CODE\nBE No\nBE Date"


def test_customs_copies_are_known_by_their_header_box():
    assert np.is_customs_copy(SB) and np.is_customs_copy(BE)
    assert not np.is_customs_copy("COMMERCIAL INVOICE\nInvoice No 123\nPort Code INMAA4\nSB No 1 SB Date 2")
    assert not np.is_customs_copy("")


def test_a_customs_page_leaves_the_invoice_slot_but_not_a_slot_of_its_own():
    meta = {"inv": {"doc_type": "Invoice"}, "sb": {"doc_type": "Custom"}}
    files = [{"name": "a.pdf", "kept_pages": ["COMMERCIAL INVOICE", SB, SB]}]
    claims = [[{"key": "inv", "pages": [1, 2]}, {"key": "sb", "pages": [3]}]]
    held = np.withhold_customs_copies(files, claims, meta)
    assert claims == [[{"key": "inv", "pages": [1]}, {"key": "sb", "pages": [3]}]]
    assert held == {0: {2: np.CUSTOMS_COPY}}


def test_left_over_files_that_look_like_an_invoice_or_packing_list():
    look = lambda name, *t: np.looks_like_shipping_paper({"name": name, "kept_pages": list(t)})  # noqa: E731
    assert look("ABIG-274017750 RAMOS LCL INV.pdf", "x") and look("ABIG_274017750_PL.pdf", "x")
    assert look("scan.pdf", "ACME LTD\nTAX INVOICE\nNo 5") and look("scan.pdf", "PACKING LIST")
    assert not look("Fenner-VGM.pdf", "VERIFIED GROSS MASS\nContainer")
    assert not look("LICENSE RENEWAL2.pdf", "Licence\nInvoice No: 12")
    assert not look("Shipping Bill-INV-437.pdf", SB, SB)


def _pull(db, mid, text, claims_for):
    from app.core.email_puller import _pull_one_mailbox

    tenant = make_tenant(db)
    group, doc = _setup(db, tenant)
    with patch("app.core.email_puller._connect", return_value=_mock_conn_with_one_message(_fake_message(mid))), \
         patch("app.core.docai.ocr_page_image", return_value={"text": text, "tokens": []}), \
         patch("app.core.classifier_sea_import.assign_documents_detailed", return_value=[claims_for(doc)]):
        _pull_one_mailbox(db, tenant_id=tenant.id, forced_group_id=group.id, mail_email="a@zoho.com",
                          mail_app_password="x", mail_host="imap.zoho.com")
    return db.query(EmailSeen).filter(EmailSeen.message_id == mid).one()


def test_a_mail_with_only_a_filed_shipping_bill_makes_no_job(db_session):
    seen = _pull(db_session, "<sb@x>", SB, lambda d: [{"key": d.id, "pages": [1, 2], "evidence": "invoice"}])
    assert seen.verdict == "no_documents" and seen.job_id is None and "not a pre-alert" in seen.note
    assert db_session.query(Job).count() == 0
    assert db_session.query(PendingEmail).filter(PendingEmail.message_id == "<sb@x>").count() == 1


def test_an_unplaced_page_headed_invoice_still_makes_a_job(db_session):
    seen = _pull(db_session, "<inv@x>", "COMMERCIAL INVOICE\nACME", lambda d: [])
    assert seen.verdict == "matched" and seen.job_id


DO_BILL = ("TAX INVOICE\nFEDEX EXPRESS TRANSPORTATION AND SUPPLY CHAIN SERVICES (I) PRIVATE LIMITED\nDescription\nHSN\n"
           "Amount\nD.O. Charges\n996719\n2600.00\nAdmin Charges\n996719\n1000.00")
DO = "FEDEX EXPRESS\nDelivery Order\nDeliver To\nD.O. No\nMAA/DO/78686\nHAwb No. 548181638873"


def test_a_delivery_order_and_its_bill_are_known_but_a_freight_bill_is_not():
    assert np.is_release_paper(DO_BILL) and np.is_release_paper(DO)
    assert not np.is_release_paper(DO_BILL + "\nAir Freight\n996531\n9000.00")
    assert not np.is_release_paper("COMMERCIAL INVOICE\nInvoice No 5\nDeliver to ACME")
    assert not np.is_release_paper("TAX INVOICE\nWidgets\n85423990\n100.00") and not np.is_release_paper("")


def test_only_release_papers_needs_no_invoice_or_packing_list_beside_them():
    meta = {"inv": {"doc_type": "Invoice"}, "awb": {"doc_type": "BL"}, "fr": {"doc_type": "Freight"}}
    bill, order = {"name": "DO_1.pdf", "kept_pages": [DO_BILL]}, {"name": "DO_2.pdf", "kept_pages": [DO]}
    as_invoice, as_freight = [{"key": "inv", "pages": [1]}], [{"key": "fr", "pages": [1]}]
    only = lambda files, claims: np.brings_only_release_papers(files, claims, meta)  # noqa: E731
    assert only([bill, order], [as_invoice, as_freight])
    assert only([bill, {"name": "023.pdf", "kept_pages": ["scan"]}], [as_invoice, [{"key": "awb", "pages": [1]}]])
    goods = {"name": "a.pdf", "kept_pages": ["ACME\nGoods 100"]}
    assert not only([bill, goods], [as_freight, as_invoice])
    assert not only([bill, goods], [as_freight, [{"key": "inv"}]])            # a claim without pages
    assert not only([bill, {"name": "CI860117.pdf", "kept_pages": [""]}], [as_invoice, []])
    assert not only([goods], [as_invoice]) and not only([], [])


def test_a_mail_with_only_a_do_charges_bill_makes_no_job(db_session):
    seen = _pull(db_session, "<do@x>", DO_BILL, lambda d: [{"key": d.id, "pages": [1, 2], "evidence": "invoice"}])
    assert seen.verdict == "no_documents" and seen.job_id is None and "Delivery Order" in seen.note
    assert db_session.query(Job).count() == 0
    assert db_session.query(PendingEmail).filter(PendingEmail.message_id == "<do@x>").count() == 1


def _shipment(db, tenant, group, ref, slots, numbers, *, hours=0, subject=None, status="extracted"):
    job = Job(tenant_id=tenant.id, group_id=group.id, reference=ref, status=status,
              created_at=datetime.now(timezone.utc) - timedelta(hours=hours))
    db.add(job)
    db.commit()
    for n, s in enumerate(slots):
        db.add(JobDocument(tenant_id=tenant.id, job_id=job.id, template_document_id=s.id, page_count=1,
                           file_index=n, file_path=f"/x/{ref}{n}.pdf"))
    for n, v in enumerate(numbers, start=1):
        db.add(JobFieldValue(tenant_id=tenant.id, job_id=job.id, label_name="invoice number", set_index=n,
                             extracted_value=v))
    if subject:
        db.add(EmailSeen(message_id=f"<{ref}>", verdict="matched", job_id=job.id, subject=subject))
    db.commit()
    db.refresh(job)
    return job


def _template(db):
    t = make_tenant(db)
    g = TemplateGroup(tenant_id=t.id, name="Pharma", status="ready")
    db.add(g)
    db.flush()
    inv = TemplateDocument(tenant_id=t.id, group_id=g.id, name="Invoice", doc_type="Invoice", order_index=0, is_required=True)
    pl = TemplateDocument(tenant_id=t.id, group_id=g.id, name="Packing List", doc_type="PackingList", order_index=1, is_required=True)
    db.add_all([inv, pl])
    db.commit()
    return t, g, inv, pl


def test_the_same_invoices_again_are_a_copy_of_the_first_job(db_session):
    t, g, inv, pl = _template(db_session)
    first = _shipment(db_session, t, g, "J1", [inv, inv, pl], ["SI3626403068", "SI3626403069"], hours=2)
    # scans whose numbers cannot be read: the subject names them
    again = _shipment(db_session, t, g, "J2", [inv, inv], [], hours=1, subject="Annora INV.NO.SI3626403068, SI3626403069")
    read = _shipment(db_session, t, g, "J3", [inv], ["SI3626403069"])
    assert np.earlier_job(db_session, again).id == first.id
    assert np.earlier_job(db_session, read).id == first.id


def test_a_new_invoice_or_a_missing_document_that_arrives_is_never_a_copy(db_session):
    t, g, inv, pl = _template(db_session)
    _shipment(db_session, t, g, "J1", [inv], ["SI3626403068"], hours=2)
    part_new = _shipment(db_session, t, g, "J2", [inv, inv], ["SI3626403068", "SI3626403070"], hours=1)
    brings_pl = _shipment(db_session, t, g, "J3", [pl], [], subject="packing list SI3626403068")
    other_named = _shipment(db_session, t, g, "J4", [inv, inv], [], subject="INV SI3626403068 and SI3626403099")
    assert np.earlier_job(db_session, part_new) is None
    assert np.earlier_job(db_session, brings_pl) is None
    assert np.earlier_job(db_session, other_named) is None
    complete = _shipment(db_session, t, g, "J5", [inv, pl], ["SI3626403068"])
    assert np.earlier_job(db_session, complete) is None
