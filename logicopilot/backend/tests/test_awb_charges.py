"""Air Import (4S, 25 Dec 2026): freight and misc charges only from a freight certificate, never the air waybill."""
import pytest

from app.core.awb_charges import clear_waybill_charges, is_waybill_page
from app.models.job import Job, JobDocument, JobFieldValue
from app.models.template_document import TemplateDocument
from app.models.template_group import TemplateGroup
from app.models.tenant import Tenant

AWB = ("Shipper's Name and Address Not Negotiable Air Waybill Issued by Issuing Carrier's Agent Accounting "
       "Information Airport of Departure Airport of Destination Handling Information Chargeable Weight "
       "Nature and Quantity of Goods Weight Charge 750.52")
CERT = "FREIGHT CERTIFICATE MAWB HAWB Chargeable Weight AIR FREIGHT 3558.80 330826 ORIGIN CHARGES 49049"
FOUR = ("Freight Amount", "Misc Charge Amount", "Frt_Currency", "Misc_Charge_Currency")


@pytest.fixture()
def world(db_session):
    db = db_session
    t = Tenant(name="4S")
    db.add(t)
    db.flush()

    def make(freight, *, mode="Air Import", on=True, status="extracting", typed=None):
        """freight: [(file name, [page texts], found_page)] in the certificate slot; waybill.pdf in the AWB slot."""
        g = TemplateGroup(tenant_id=t.id, name=mode, mode=mode, charges_need_certificate=on)
        db.add(g)
        db.flush()
        bl = TemplateDocument(tenant_id=t.id, group_id=g.id, name="Air Waybill", doc_type="BL")
        fr = TemplateDocument(tenant_id=t.id, group_id=g.id, name="Fright Certificate", doc_type="Custom")
        db.add_all([bl, fr])
        db.flush()
        job = Job(tenant_id=t.id, group_id=g.id, reference="JOB-1", status=status)
        db.add(job)
        db.flush()
        db.add(JobDocument(tenant_id=t.id, job_id=job.id, template_document_id=bl.id, original_name="waybill.pdf",
                           extracted_json={"pages": [AWB], "text": AWB}))
        for name, pages, found in freight:
            jd = JobDocument(tenant_id=t.id, job_id=job.id, template_document_id=fr.id, original_name=name,
                             extracted_json={"pages": pages, "text": "\n".join(pages)})
            db.add(jd)
            db.flush()
            for label in FOUR[:2]:
                db.add(JobFieldValue(tenant_id=t.id, job_id=job.id, template_document_id=fr.id, job_document_id=jd.id,
                                     label_name=label, extracted_value="10", found_page=found, corrected_value=typed))
        for label in FOUR[2:]:                       # computed: they belong to no one document
            db.add(JobFieldValue(tenant_id=t.id, job_id=job.id, label_name=label, extracted_value="USD"))
        db.commit()
        clear_waybill_charges(db, job)
        db.commit()
        return [(fv.label_name, fv.value) for fv in db.query(JobFieldValue).filter_by(job_id=job.id) if fv.value]
    return make


def test_the_two_kinds_of_page():
    assert is_waybill_page(AWB) and not is_waybill_page(CERT) and not is_waybill_page("") and not is_waybill_page(None)


def test_only_a_waybill_leaves_all_four_empty(world):
    assert world([("waybill.pdf", [AWB], 1)]) == []
    assert world([("master.pdf", [AWB], 1)]) == []             # another waybill, in the certificate slot alone


def test_a_certificate_of_its_own_is_taken(world):
    assert len(world([("cert.pdf", [CERT], 1)])) == 4


def test_a_certificate_page_inside_the_waybill_file_is_taken(world):
    assert len(world([("waybill.pdf", [AWB, CERT], 2)])) == 4
    assert len(world([("waybill.pdf", [CERT, AWB], 1)])) == 4
    assert world([("waybill.pdf", [CERT, AWB], 2)]) == []      # but not the figure on its waybill page


def test_beside_a_certificate_the_waybills_copy_goes(world):
    assert len(world([("cert.pdf", [CERT], 1), ("waybill.pdf", [AWB], 1)])) == 4


def test_unreadable_scan(world):
    assert world([("waybill.pdf", [""], None)]) == []
    assert len(world([("scan.pdf", [""], None)])) == 4         # not known to be a waybill: kept for a person


def test_what_it_never_touches(world):
    assert len(world([("waybill.pdf", [AWB], 1)], mode="Sea Import")) == 4
    assert len(world([("waybill.pdf", [AWB], 1)], on=False)) == 4
    assert len(world([("waybill.pdf", [AWB], 1)], status="completed")) == 4
    assert [v for k, v in world([("waybill.pdf", [AWB], 1)], typed="99") if k == "Freight Amount"] == ["99"]
