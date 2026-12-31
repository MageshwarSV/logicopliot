"""A blank of the paper an export's ERP column reads, filled from the other paper (JOB-E873F4, JOB-1E8DBD)."""
import pytest

from app.core.export_ports import _country_of_address, fill_ports
from app.models.erp_job_register import ErpJobRegister
from app.models.job import Job, JobFieldValue
from app.models.template_document import TemplateDocument
from app.models.template_group import TemplateGroup
from tests.conftest import make_tenant

INV, PL = "INVOICE", "Packing List"
COLS = [("Consignee_name", "CONSIGNEE NAME", INV), ("Consignee_address", "CONSIGNEE ADDRESS", INV),
        ("Consignee_Country_Code", "Consignee Country Code", None),
        ("Discharge_Port_Code", "Discharge Port Code", None),
        ("Discharge_Country_Code", "Discharge Country", INV),
        ("Destination_Country_Code", "country_of_final_destination", INV),
        ("Gross_Weight", "gross weight", PL), ("Net_Weight", "net weight", PL),
        ("Weight_Unit_Code", "Gross Weight Unit", PL)]


def _job(db, inv, pl, extra=(), mode="Sea Export", more_invoices=()):
    t = make_tenant(db)
    cols = [{"header": h, "field": f, **({"from_document": d} if d else {})} for h, f, d in COLS]
    cols.append({"header": "Destination_Port_Code", "field": "Destination Port Code",
                 "transform": "code_in_brackets", "fallback_fields": ["Port of Destination"]})
    g = TemplateGroup(tenant_id=t.id, name="Export", status="approved", mode=mode, entry_mode="excel",
                      excel_config={"sheets": [{"sheet": "GENERAL", "columns": cols}]})
    db.add(g)
    db.flush()
    docs = {n: TemplateDocument(tenant_id=t.id, group_id=g.id, name=n, doc_type=n.replace(" ", "")) for n in (INV, PL)}
    db.add_all(docs.values())
    job = Job(tenant_id=t.id, group_id=g.id, reference="JOB-X", status="extracted")
    db.add(job)
    db.flush()
    for n, vals in ((INV, inv), (PL, pl), *((INV, m) for m in more_invoices)):
        for label, v in vals.items():
            db.add(JobFieldValue(tenant_id=t.id, job_id=job.id, label_name=label, extracted_value=v,
                                 template_document_id=docs[n].id))
    for label, v in {"Discharge Port Code": None, "Destination Port Code": "", "Consignee Country Code": "",
                     **dict(extra)}.items():
        db.add(JobFieldValue(tenant_id=t.id, job_id=job.id, label_name=label, extracted_value=v))
    for i, p in enumerate(("(FRSHM) Sausheim", "(FRSHM) Sausheim", "(FRLEH) Le Havre", "(USCHI) Chicago")):
        db.add(ErpJobRegister(tenant_id=t.id, erp_job_no=f"S/{i}", job_type="Export", trans_mode="Sea",
                              party_name="X", dest_port=p))
    db.commit()
    db.docs = docs
    return job


def _own(db, job, label, paper=None):
    q = db.query(JobFieldValue).filter_by(job_id=job.id, label_name=label)
    return (q.filter_by(template_document_id=db.docs[paper].id) if paper else q).first().value


W = {"gross weight": "499.880", "net weight": "461.880", "Gross Weight Unit": "KGS"}
NONE = dict.fromkeys(W)


def test_the_invoices_weight_goes_into_the_packing_lists_blank(db_session):
    job, items = _job(db_session, W, NONE), []
    fill_ports(db_session, job, items)
    assert [_own(db_session, job, f, PL) for f in W] == list(W.values())
    assert {i["label"]: i["status"] for i in items if i["label"] in W} == dict.fromkeys(W, "confirm")


def test_a_weight_the_packing_list_has_is_left_alone(db_session):
    job = _job(db_session, W, {"gross weight": "510", "net weight": "470", "Gross Weight Unit": "KGS"})
    fill_ports(db_session, job, [])
    assert _own(db_session, job, "gross weight", PL) == "510"


@pytest.mark.parametrize("other", [W, NONE])
def test_one_of_several_invoices_is_not_the_whole_weight(db_session, other):
    job = _job(db_session, W, NONE, more_invoices=[other])
    fill_ports(db_session, job, [])
    assert not _own(db_session, job, "gross weight", PL)


@pytest.mark.parametrize("inv, pl", [({**W, "Gross Weight Unit": "LBS"}, {**NONE, "Gross Weight Unit": "KGS"}),
                                     ({**W, "gross weight": "0"}, NONE)])
def test_a_weight_in_another_unit_or_no_figure_is_not_taken(db_session, inv, pl):
    job = _job(db_session, inv, pl)
    fill_ports(db_session, job, [])
    assert not _own(db_session, job, "gross weight", PL)


RANE = {"CONSIGNEE NAME": "Stellantis Auto SAS", "CONSIGNEE ADDRESS": "TSA 97832, 62971 ARRAS CEDEX 9, FRANCE",
        "Discharge Country": "BE", "country_of_final_destination": "FR"}


def test_the_rane_job_goes_in(db_session):
    job = _job(db_session, dict.fromkeys(RANE), RANE, {"Port of Destination": "Sausheim"})
    fill_ports(db_session, job, [])
    assert [_own(db_session, job, f, INV) for f in RANE] == list(RANE.values())
    assert _own(db_session, job, "Consignee Country Code") == "FR"
    assert _own(db_session, job, "Destination Port Code") == "FRSHM"


def test_no_address_beside_another_partys_name(db_session):
    job = _job(db_session, {**dict.fromkeys(RANE), "CONSIGNEE NAME": "Someone Else"}, RANE)
    fill_ports(db_session, job, [])
    assert not _own(db_session, job, "CONSIGNEE ADDRESS", INV)


def test_a_town_of_another_country_gets_no_code(db_session):
    job = _job(db_session, dict.fromkeys(RANE), {**RANE, "country_of_final_destination": "DE"},
               {"Port of Destination": "Sausheim"})
    fill_ports(db_session, job, [])
    assert not _own(db_session, job, "Destination Port Code")


def test_an_import_is_never_touched(db_session):
    job = _job(db_session, W, NONE, mode="Sea Import")
    assert fill_ports(db_session, job, []) == [] and not _own(db_session, job, "gross weight", PL)


def test_a_state_is_not_a_country():
    assert _country_of_address("1 Main St, Los Angeles, CA") == ""
    assert _country_of_address("Atlanta, Georgia") == ""
    assert _country_of_address("Dallas, USA") == "US" and _country_of_address("Pune, India") == ""
