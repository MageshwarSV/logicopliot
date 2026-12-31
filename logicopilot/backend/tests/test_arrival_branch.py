"""An air import read as landing at Bangalore for an importer of Chennai (BLR/AI/4640 - Flextronics, 30 Dec 2026)."""
import pytest

from app.core import arrival_branch as a
from app.core import customs_house as ch
from app.models.custom_field import CustomField
from app.models.custom_field_reference import CustomFieldReferenceValue as Ref
from app.models.erp_job_register import ErpJobRegister
from app.models.job import JobDocument, JobFieldValue
from app.models.template_document import TemplateDocument
from tests.test_auto_erp_submission import _setup

FLEX = "FLEXTRONICS TECHNOLOGIES (INDIA) PRIVATELIMITED"
SANDAVELLORE = "PLOT NO 3 PHASE 2, SIPCOT INDUSTRIAL PARK\nSANDAVELORE C VILLAGE  602106\nINDIA"
FEDEX = "INTL PRI FRT / ETD / 602106 / TN-IN / BLR / FEDEX AWB COPY- PLEASE PLACE BEHIND CONSIGNEE COPY"
CHOSEN = ("Destination", ch.LABEL)


@pytest.fixture()
def make(db_session):
    def build(*, ports=("BANGALORE", "CHENNAI"), bill=FEDEX, address=SANDAVELLORE, chennai=60, bangalore=5, party=FLEX,
              typed=None, skill=None, mode="Air Import"):
        db = db_session
        _, group, job = _setup(db, branch_field="Destination")
        group.mode = mode
        options = ["Bangalore", "Chennai", "Chennai FTWZ", "Hyderabad"]
        old = db.query(CustomField).filter_by(group_id=group.id, label_name="Destination").first()
        if old is None:
            db.add(CustomField(tenant_id=job.tenant_id, group_id=group.id, label_name="Destination", kind="hardcoded",
                               fixed_options=options))
        else:
            old.fixed_options = options
        cf = CustomField(tenant_id=job.tenant_id, group_id=group.id, label_name=ch.LABEL, kind="hardcoded",
                         is_target_value=True, lookup_key_label="port_of_entry,TransportModeCode")
        slot = TemplateDocument(tenant_id=job.tenant_id, group_id=group.id, name="Air Waybill", doc_type="BL", file_path="x")
        db.add_all([cf, slot])
        db.flush()
        for city, code in (("CHENNAI", "INMAA4"), ("BANGALORE", "INBLR4")):
            db.add(Ref(custom_field_id=cf.id, match_value_1=city, match_value_2="A", resolved_value=code))
        db.query(JobFieldValue).filter(JobFieldValue.job_id == job.id, JobFieldValue.label_name.in_(
            [*CHOSEN, "ERP Consignee Name", "port_of_entry", "TransportModeCode", a.ADDRESS])).delete()
        for n, port in enumerate(ports):
            jd = JobDocument(tenant_id=job.tenant_id, job_id=job.id, template_document_id=slot.id, original_name=f"{n}.pdf",
                             file_path=f"{n}.pdf", extracted_json={"pages": [bill]})
            db.add(jd)
            db.flush()
            db.add(JobFieldValue(tenant_id=job.tenant_id, job_id=job.id, job_document_id=jd.id, label_name="port_of_entry",
                                 extracted_value=port))
        for label, value in {"Destination": ports[0].title(), ch.LABEL: "INBLR4" if ports[0] == "BANGALORE" else "INMAA4",
                             "ERP Consignee Name": party, "TransportModeCode": "A", a.ADDRESS: address}.items():
            db.add(JobFieldValue(tenant_id=job.tenant_id, job_id=job.id, label_name=label, extracted_value=value,
                                 corrected_value=value if label == typed else None,
                                 value_source="skill" if label == skill else None))
        for at, port, count in (("MAA", "(INMAA) Chennai (ex Madras)", chennai), ("BLR", "(INBLR) Bangalore", bangalore)):
            for i in range(count):
                db.add(ErpJobRegister(tenant_id=job.tenant_id, erp_job_no=f"{at}/AI/{i}", branch=at, job_type="Import",
                                      trans_mode="Air", party_name=FLEX, dest_port=port))
        db.commit()
        return job
    return build


def _now(db, job, *labels):
    return [fv.value for lb in labels for fv in db.query(JobFieldValue).filter_by(job_id=job.id, label_name=lb)]


def test_two_waybills_that_disagree_follow_the_importers_usual_airport(db_session, make):
    job = make()
    moved = a.move(db_session, job, "Destination", "Bangalore")
    assert [(m[0], m[1]) for m in moved] == [("Destination", "Chennai"), (ch.LABEL, "INMAA4")]
    assert "60 of 65" in moved[0][2] and "please check" in moved[0][2]
    assert _now(db_session, job, *CHOSEN, "port_of_entry") == ["Chennai", "INMAA4", "CHENNAI", "CHENNAI"]


def test_one_courier_label_gives_way_to_the_consignees_pin(db_session, make):
    job = make(ports=("BANGALORE",))
    assert [m[1] for m in a.move(db_session, job, "Destination", "Bangalore")] == ["Chennai", "INMAA4"]


def test_it_works_the_other_way_round(db_session, make):
    job = make(ports=("CHENNAI",), chennai=1, bangalore=50, address="Whitefield, Bengaluru 560 066")
    assert [m[1] for m in a.move(db_session, job, "Destination", "Chennai")] == ["Bangalore", "INBLR4"]


@pytest.mark.parametrize("case", [
    {"ports": ("BANGALORE",), "bill": FEDEX + "\nAirport of Destination\nBANGALORE"},     # really landed there
    {"ports": ("BANGALORE",), "bill": "To Bengaluru, 602106"},
    {"ports": ("BANGALORE",), "bill": ""},                                               # nothing read: no proof either way
    {"ports": ("BANGALORE",), "address": "Whitefield, Bangalore 560066"},
    {"ports": ("BANGALORE",), "address": "SIPCOT Industrial Park"},                      # no PIN
    {"chennai": 15, "bangalore": 0}, {"chennai": 60, "bangalore": 20},                   # not known / uses both
    {"party": "ANOTHER IMPORTER LIMITED"},
    {"typed": "Destination"}, {"typed": ch.LABEL}, {"skill": "Destination"},             # chosen on purpose
    {"mode": "Sea Import"}, {"mode": "Air Export"},
])
def test_otherwise_nothing_changes(db_session, make, case):
    job = make(**case)
    before = _now(db_session, job, *CHOSEN, "port_of_entry")
    assert a.move(db_session, job, "Destination", "Bangalore") == []
    assert _now(db_session, job, *CHOSEN, "port_of_entry") == before


def test_history_alone_moves_nothing(db_session, make):
    """MAA/AI/39477: Terex (Hosur, Tamil Nadu) goes through Bangalore, this waybill says Chennai."""
    job = make(ports=("CHENNAI",), chennai=2, bangalore=225, address="SIPCOT, HOSUR, Tamil Nadu 635109",
               bill="CRK / BLR MAA\nAirport of Destination\nCHENNAI")
    assert a.move(db_session, job, "Destination", "Chennai") == []
