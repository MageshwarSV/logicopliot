"""Two bills on one import: the house bill's number and supplier go to the ERP (app/core/house_bill.py), a page of
the freight bill is no invoice (entry_checks.freight_page_sets) - both JOB-5A3E96, 30 Dec 2026 - and a saved
description format of brackets only is no format."""
from uuid import uuid4

import pytest

from app.api.v1.jobs import _effective_composite_config, _format_says_nothing, entry_values_and_rows
from app.core.entry_checks import freight_page_sets, safe_fill_import
from app.core.house_bill import carrier_bill_value_ids
from app.models.composite_consignee_default import CompositeFieldConsigneeDefault
from app.models.custom_field import CustomField
from app.models.job import Job, JobDocument, JobFieldValue
from app.models.template_document import TemplateDocument
from app.models.template_group import TemplateGroup
from tests.conftest import make_tenant

IMPORTER = "SEG AUTOMOTIVE INDIA PRIVATE LIMITED"
HOUSE = "SEA WAYBILL\nSHAS039744\nSEG AUTOMOTIVE INDIA PRIVATE LIMITED\nConsignee\nChennai (ex Madras)"
CARRIER = "SHIPCO TRANSPORT\nBILL OF LADING\n83783599\nSCAN GLOBAL LOGISTICS (IN) PRIVATE LIMITED\nSAME AS CONSIGNEE"
LETTERHEAD = ("SCAN GLOBAL LOGISTICS (IN) PVT LTD (CHENNAI)\nNo:3, 1st Floor,, Nowroji Road, Chetpet, Chennai 600031\n"
              "GST No: 33AAHCI2876A1ZU\nhttps://www.scangl.com/contact/india/\nCUSTOMER:\n"
              "SEG AUTOMOTIVE INDIA PRIVATE LIMITED\n0000765125\nISSUE DATE: 29-12-2026\nPAYMENT TERM:\nINSEGAUTOMINKGI\n")
FREIGHT = "INVOICE DRAFT\nPage 1\n" + LETTERHEAD + "83783599\nSHAS039744\norigin surcharge per unit\n3,905.66"
PAGE_2 = "INVOICE DRAFT\nPage 2\n" + LETTERHEAD + "Kind Regards,\nThenmozhi\nAll services rendered are subject to the conditions"
INVOICE = "SHANGHAI CJ MAGNET INDUSTRY CO., LTD\nINVOICE\n26-12-1009\nSEG Automotive India Private Limited\nMAGNET\n5,720"


class _Job:
    def __init__(self, db, mode="Sea Import"):
        self.db, self.tenant = db, make_tenant(db, name=f"Tenant {uuid4()}")
        self.group = TemplateGroup(tenant_id=self.tenant.id, name=mode, mode=mode, status="approved")
        db.add(self.group)
        db.commit()
        self.slots = {}
        for name, kind in (("Bill of lading", "BL"), ("Invoice", "Invoice"), ("Fright Certificate", "Custom")):
            self.slots[name] = TemplateDocument(tenant_id=self.tenant.id, group_id=self.group.id, name=name, doc_type=kind)
            db.add(self.slots[name])
        self.job = Job(tenant_id=self.tenant.id, group_id=self.group.id, reference="JOB-T1", status="extracted")
        db.add(self.job)
        db.commit()
        self.value("ERP Consignee Name", IMPORTER)

    def paper(self, slot, text, set_index=None, name="mail.pdf"):
        jd = JobDocument(tenant_id=self.tenant.id, job_id=self.job.id, template_document_id=self.slots[slot].id,
                         file_path="fake/none.pdf", page_count=1, original_name=name, set_index=set_index,
                         extracted_json={"pages": [text]})
        self.db.add(jd)
        self.db.commit()
        return jd

    def value(self, label, value, paper=None, set_index=None, row=None, typed=None):
        fv = JobFieldValue(tenant_id=self.tenant.id, job_id=self.job.id, label_name=label, extracted_value=value,
                           corrected_value=typed, row_index=row, set_index=set_index,
                           job_document_id=paper.id if paper else None,
                           template_document_id=paper.template_document_id if paper else None)
        self.db.add(fv)
        self.db.commit()
        return fv

    @property
    def values(self):
        return self.db.query(JobFieldValue).filter(JobFieldValue.job_id == self.job.id).all()


@pytest.mark.parametrize("carrier_first", [True, False])
def test_the_bill_made_out_to_the_importer_gives_the_number(db_session, carrier_first):
    j = _Job(db_session)
    read = {}
    for which in ("carrier", "house") if carrier_first else ("house", "carrier"):
        jd = j.paper("Bill of lading", CARRIER if which == "carrier" else HOUSE)
        read[which] = [j.value("HBL No", "83783599" if which == "carrier" else "SHAS039744", jd),
                       j.value("Supplier Name", "SCAN GLOBAL" if which == "carrier" else "SHANGHAI CJ MAGNET", jd),
                       j.value("Gross Wt", "1530", jd)]
    gone = carrier_bill_value_ids(db_session, j.job, j.values)
    assert gone == {read["carrier"][0].id, read["carrier"][1].id}      # the weight is the same shipment's: kept
    values, _ = entry_values_and_rows(db_session, j.job)
    assert values["HBL No"] == "SHAS039744" and values["Supplier Name"] == "SHANGHAI CJ MAGNET"


def test_what_is_left_alone(db_session):
    # a value a person typed on the carrier's bill, and a field the house bill does not answer
    j = _Job(db_session)
    carrier, house = j.paper("Bill of lading", CARRIER), j.paper("Bill of lading", HOUSE)
    j.value("HBL No", "83783599", carrier, typed="SHAS039744")
    j.value("Supplier Name", "SCAN GLOBAL", carrier)
    j.value("HBL No", "SHAS039744", house)
    j.value("Supplier Name", "", house)
    assert carrier_bill_value_ids(db_session, j.job, j.values) == set()
    # one bill only; two house bills of one shipment; no bill naming the importer; no importer yet
    for texts, importer in (([CARRIER], True), ([HOUSE, HOUSE.replace("SHAS039744", "SHAS039745")], True),
                            ([CARRIER, "OOLU SEA WAYBILL"], True), ([CARRIER, HOUSE], False)):
        k = _Job(db_session)
        for n, text in enumerate(texts):
            k.value("HBL No", f"BILL{n}00", k.paper("Bill of lading", text))
        if not importer:
            db_session.query(JobFieldValue).filter(JobFieldValue.job_id == k.job.id,
                                                   JobFieldValue.label_name == "ERP Consignee Name").delete()
            db_session.commit()
        assert carrier_bill_value_ids(db_session, k.job, k.values) == set(), texts


def test_a_scan_gives_way_to_the_copy_that_can_be_read(db_session):
    j = _Job(db_session)
    scan = j.value("HBL No", "4168616624", j.paper("Bill of lading", ""))
    j.value("HBL No", "4158615624", j.paper("Bill of lading", HOUSE))
    assert carrier_bill_value_ids(db_session, j.job, j.values) == {scan.id}


def test_an_export_keeps_its_own_order(db_session):
    j = _Job(db_session, mode="Sea Export")
    j.value("HBL No", "83783599", j.paper("Bill of lading", CARRIER))
    assert entry_values_and_rows(db_session, j.job)[0]["HBL No"] == "83783599"


def _with_invoices(db, page_2=PAGE_2, freight=FREIGHT, second_number="0000765125"):
    j = _Job(db)
    j.value("HBL No", "SHAS039744", j.paper("Bill of lading", HOUSE))
    j.paper("Fright Certificate", freight)
    one, two = j.paper("Invoice", INVOICE, 1), j.paper("Invoice", page_2, 2)
    j.value("Invoice No", "26-12-1009", one, 1)
    j.value("Product Value", "64944.00", one, 1)
    j.value("product_description", "MAGNET", one, 1, 1)
    j.value("item_material_code", "E1M16C0013", one, 1, 1)
    j.value("Invoice No", second_number, two, 2)
    return j, two


def test_page_two_of_the_freight_bill_is_no_invoice(db_session):
    j, _ = _with_invoices(db_session)
    assert freight_page_sets(db_session, j.job, j.values, {1, 2}) == {2}


def test_an_invoice_that_was_not_read_stays(db_session):
    real = INVOICE.replace("26-12-1009", "26-12-1010")
    # its own paper, even when the freight bill quotes its number
    j, _ = _with_invoices(db_session, page_2=real, freight=FREIGHT + "\n26-12-1010", second_number="26-12-1010")
    assert freight_page_sets(db_session, j.job, j.values, {1, 2}) == set()
    # the same page in both slots, a scan, and a freight paper that is not this shipment's
    for page, freight in ((FREIGHT, FREIGHT), ("", FREIGHT), (PAGE_2, FREIGHT.replace("SHAS039744", "SHAS000001"))):
        j, _ = _with_invoices(db_session, page_2=page, freight=freight)
        assert freight_page_sets(db_session, j.job, j.values, {1, 2}) == set()
    # goods or money read on it
    for label, value, row in (("Product Value", "120.00", None), ("item_material_code", "E1M", 1)):
        j, two = _with_invoices(db_session)
        j.value(label, value, two, 2, row)
        assert freight_page_sets(db_session, j.job, j.values, {1, 2}) == set()


def test_a_saved_format_of_brackets_only_is_no_format(db_session):
    brackets = [{"fixed": "[]"}, {"fixed": "()"}, {"fixed": "()"}]
    assert _format_says_nothing(brackets)
    for real in ([], None, ["product_description"], [{"fixed": "("}, "Customer Part code", {"fixed": ")"}],
                 [{"fixed": "TRAIN BRAKE PISTON ASSEMBLY - FT0012259"}]):
        assert not _format_says_nothing(real)
    j = _Job(db_session)
    cf = CustomField(tenant_id=j.tenant.id, group_id=j.group.id, label_name="Combined Description", kind="composite",
                     per_row=True, composite_source_labels=["product_description"], composite_separators=[""])
    db_session.add(cf)
    db_session.commit()
    saved = CompositeFieldConsigneeDefault(tenant_id=j.tenant.id, custom_field_id=cf.id, consignee_key=IMPORTER,
                                           source_labels=brackets, separators=[" ", " ", ","])
    db_session.add(saved)
    db_session.commit()
    assert _effective_composite_config(db_session, j.job, cf) == (["product_description"], [""])
    saved.source_labels = ["Customer Part code", "product_description"]
    db_session.commit()
    assert _effective_composite_config(db_session, j.job, cf)[0] == ["Customer Part code", "product_description"]


def test_a_drawback_number_is_sent_as_the_erp_lists_it(db_session):
    """JOB-8998F9, 30 Dec 2026: "DBK SLNo 761699" on the invoice, 761699B in the ERP's master. JOB-1E8DBD, 31 Dec:
    870811 had never been sent before, so it went without its letter and was refused."""
    j = _Job(db_session, mode="Sea Export")
    earlier = Job(tenant_id=j.tenant.id, group_id=j.group.id, reference="MAA/SE/1", status="completed", gk2_status="submitted")
    db_session.add(earlier)
    db_session.commit()
    for row, taken in ((1, "761699B"), (2, "8483")):                        # 8483 went in as printed
        db_session.add(JobFieldValue(tenant_id=j.tenant.id, job_id=earlier.id, label_name="DBK_Sr_No", row_index=row,
                                     corrected_value=taken))
    lines = [j.value("DBK_Sr_No", v, set_index=1, row=i, typed=t) for i, (v, t) in enumerate(
        (("761699", None), ("870811", None), ("761699", "761699A"), ("8483", None), ("6804B", None), ("", None)), 1)]
    db_session.commit()
    items = []
    assert len(safe_fill_import(db_session, j.job, items)) == 2 and len(items) == 1
    assert [fv.value or "" for fv in lines] == ["761699B", "870811B", "761699A", "8483", "6804B", ""]
