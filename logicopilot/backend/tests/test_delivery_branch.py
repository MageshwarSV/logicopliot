"""A sea import landed at Chennai and delivered to Bangalore (JOB-5A3E96, JOB-CAB93D - SEG Automotive, 30 Dec 2026)."""
import pytest

from app.core import customs_house as ch
from app.core import delivery_branch as d
from app.models.custom_field import CustomField
from app.models.custom_field_reference import CustomFieldReferenceValue as Ref
from app.models.erp_job_register import ErpJobRegister
from app.models.job import JobDocument, JobFieldValue
from app.models.template_document import TemplateDocument
from tests.test_auto_erp_submission import _setup

SEG = "SEG AUTOMOTIVE INDIA PRIVATE LIMITED"
HOUSE = "Consignee\nSEG AUTOMOTIVE INDIA PRIVATE LIMITED\nPort Of Discharge\nChennai (ex Madras)\nPlace Of Delivery\nBangalore\nNo. of Originals"


def test_the_place_of_delivery_is_read_only_right_under_the_port():
    at = ["Bangalore", "Hyderabad"]
    assert d.delivered_to(HOUSE, "Chennai", at) == "Bangalore"
    assert d.delivered_to("SHANGHAI\nCHENNAI\nBANGALORE, INDIA\n2612503713", "Chennai", at) == "Bangalore"
    assert d.delivered_to("Shanghai\n\nChennai (ex Madras)\n\nBangalore\n", "Chennai", at) == "Bangalore"
    assert d.delivered_to("Port of Discharge\nChennai\nPlace of Delivery\nChennai\nBANGALORE 560100 KA India", "Chennai", at) == ""
    assert d.delivered_to("Chennai Bangalore Highway\nSriperumbudur", "Chennai", at) == ""


@pytest.fixture()
def make(db_session):
    def build(*, bill=HOUSE, at_bangalore=3, party=SEG, typed=None, mode="Sea Import"):
        db = db_session
        _, group, job = _setup(db, branch_field="Destination")
        group.mode = mode
        old = db.query(CustomField).filter_by(group_id=group.id, label_name="Destination").first()
        if old is None:
            db.add(CustomField(tenant_id=job.tenant_id, group_id=group.id, label_name="Destination", kind="hardcoded",
                               fixed_options=["Bangalore", "Chennai", "Chennai FTWZ", "Hyderabad"]))
        else:
            old.fixed_options = ["Bangalore", "Chennai", "Chennai FTWZ", "Hyderabad"]
        cf = CustomField(tenant_id=job.tenant_id, group_id=group.id, label_name=ch.LABEL, kind="hardcoded",
                         is_target_value=True, lookup_key_label="port_of_entry,TransportModeCode")
        slot = TemplateDocument(tenant_id=job.tenant_id, group_id=group.id, name="Bill of lading", doc_type="BL", file_path="x")
        db.add_all([cf, slot])
        db.flush()
        for city, code in (("CHENNAI", "INMAA1"), ("BANGALORE", "INMAA1"), ("BANGALORE", "INWFD6")):
            db.add(Ref(custom_field_id=cf.id, match_value_1=city, match_value_2="S", resolved_value=code))
        db.add(JobDocument(tenant_id=job.tenant_id, job_id=job.id, template_document_id=slot.id, original_name="b.pdf",
                           file_path="b.pdf", extracted_json={"pages": [bill]}))
        db.query(JobFieldValue).filter(JobFieldValue.job_id == job.id, JobFieldValue.label_name.in_(
            ["Destination", ch.LABEL, "ERP Consignee Name", "port_of_entry", "TransportModeCode"])).delete()
        for label, value in {"Destination": "Chennai", ch.LABEL: "INMAA1", "ERP Consignee Name": party,
                             "port_of_entry": "CHENNAI", "TransportModeCode": "S"}.items():
            db.add(JobFieldValue(tenant_id=job.tenant_id, job_id=job.id, label_name=label, extracted_value=value,
                                 corrected_value=value if label == typed else None))
        for i in range(at_bangalore):
            db.add(ErpJobRegister(tenant_id=job.tenant_id, erp_job_no=f"BLR/SI/{i}", branch="BLR", job_type="Import",
                                  trans_mode="Sea", party_name=party, dest_port="(INWFD) Bengaluru"))
        db.commit()
        return job
    return build


def _now(db, job):
    return {fv.label_name: fv.value for fv in db.query(JobFieldValue).filter_by(job_id=job.id)
            if fv.label_name in ("Destination", ch.LABEL)}


def test_delivery_bangalore_and_known_there_is_entered_at_bangalore(db_session, make):
    job = make()
    moved = d.move(db_session, job, "Destination", "Chennai")
    assert [(m[0], m[1]) for m in moved] == [("Destination", "Bangalore"), (ch.LABEL, "INWFD6")]
    assert _now(db_session, job) == {"Destination": "Bangalore", ch.LABEL: "INWFD6"}


@pytest.mark.parametrize("case", [
    {"at_bangalore": 2},                                        # FOXCONN: delivered on, but cleared at Chennai
    {"bill": HOUSE.replace("Bangalore", "Chennai")},
    {"typed": "Destination"}, {"typed": ch.LABEL},              # a person chose
    {"mode": "Air Import"}, {"mode": "Sea Export"},
])
def test_otherwise_nothing_changes(db_session, make, case):
    job = make(**case)
    assert d.move(db_session, job, "Destination", "Chennai") == []
    assert _now(db_session, job) == {"Destination": "Chennai", ch.LABEL: "INMAA1"}
