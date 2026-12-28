"""What refused 13 pharma export jobs on 28 Dec 2026: district name, CTH, line unit, air sent as sea."""
from app.core import customs_tariff_jobs as tj
from app.core.dropdown_snap import snap
from app.core.excel_entry import _rows_for_plan
from app.core.export_ports import safe_fill_ports
from app.models.job import JobFieldValue
from tests.test_export_ports import _job

DISTRICTS = ["507:507 - HYDERABAD", "518:518 - RANGA REDDY", "700:700 - MEDCHAL MALKAJGIRI"]


def test_a_district_spaced_another_way_is_its_code():
    assert snap("RANGAREDDY", DISTRICTS, None) == "518"
    assert snap("MEDCHAL-MALKAJGIRI", DISTRICTS, None) == "700"
    assert snap("NOWHERE", DISTRICTS, None, use_ai=False) == "NOWHERE"


def test_the_goods_words_of_an_export_line():
    assert tj._words_of({"description": "ATORVASTATIN 40MG"}) == "ATORVASTATIN 40MG"
    assert tj._words_of({"product_description": "A", "description": "B"}) == "A"
    assert tj._words_of({}) == ""


def _plan():
    sea = {"options": [{"label": "Mumbai", "code": "INBOM1"}]}
    air = {"options": [{"label": "Mumbai", "code": "INBOM4"}, {"label": "Hyderabad", "code": "INHYD4"}]}
    return {"sheet": "GENERAL", "header_row": 1, "scope": "job", "columns": [
        {"header": "TransportMode", "value": "S", "by_mode": {"A": {"value": "A"}}},
        {"header": "CustomHouseCode", "field": "PORT OF LOADING", "ai_map": sea, "by_mode": {"A": {"ai_map": air}}}]}


def test_an_air_job_goes_as_air_and_a_sea_job_as_sea():
    row = lambda mode, port: _rows_for_plan(_plan(), {"Transport Mode Code": mode, "PORT OF LOADING": port}, {})[0]
    assert row("A", "Mumbai") == ["A", "INBOM4"]
    assert row("A", "Hyderabad") == ["A", "INHYD4"]
    assert row("S", "Mumbai") == ["S", "INBOM1"]
    assert row("", "Mumbai") == ["S", "INBOM1"]


def _lines(db, job, units):
    for i, u in enumerate(units, 1):
        for label, v in (("quantity", "5"), ("Quantity Unit", u)):
            db.add(JobFieldValue(tenant_id=job.tenant_id, job_id=job.id, label_name=label, row_index=i, extracted_value=v))
    db.commit()


def _units(db, job):
    return [fv.value for fv in db.query(JobFieldValue).filter_by(job_id=job.id, label_name="Quantity Unit")
            .order_by(JobFieldValue.row_index)]


def test_a_line_without_a_unit_takes_the_other_lines_and_is_shown(db_session):
    job = _job(db_session, disch="USNYC", dest="USNYC", printed="New York", printed_dest="New York")
    _lines(db_session, job, ["SET", "", "SET"])
    items = []
    safe_fill_ports(db_session, job, items)
    assert _units(db_session, job) == ["SET", "SET", "SET"]
    assert [(i["label"], i["status"]) for i in items] == [("Quantity Unit", "confirm")]


def test_no_unit_anywhere_is_numbers(db_session):
    job = _job(db_session, disch="USNYC", dest="USNYC", printed="New York", printed_dest="New York")
    _lines(db_session, job, ["", ""])
    safe_fill_ports(db_session, job, [])
    assert _units(db_session, job) == ["NOS", "NOS"]


def test_an_import_is_left_alone(db_session):
    imp = _job(db_session, disch="USNYC", dest="USNYC", printed="New York", mode="Sea Import")
    _lines(db_session, imp, [""])
    assert safe_fill_ports(db_session, imp, []) == []
    assert _units(db_session, imp) == [""]


def test_an_air_job_does_not_take_the_sea_ports_first_choice(db_session):
    from app.core.auto_erp_complete import _Fields
    from app.models.field_mark import FieldMark
    from app.models.template_document import TemplateDocument
    from app.models.template_group import TemplateGroup

    job = _job(db_session, disch="USNYC", dest="USNYC", printed="New York")
    group = db_session.get(TemplateGroup, job.group_id)
    group.excel_config = {"sheets": [_plan()]}
    doc = TemplateDocument(group_id=group.id, tenant_id=job.tenant_id, name="Invoice")
    db_session.add(doc)
    db_session.flush()
    db_session.add(FieldMark(tenant_id=job.tenant_id, document_id=doc.id, label_name="PORT OF LOADING", page_number=1,
                             x=0, y=0, width=1, height=1, fixed_options=["Chennai (INMAA1)", "Mumbai (INBOM1)"]))
    mode = JobFieldValue(tenant_id=job.tenant_id, job_id=job.id, label_name="Transport Mode Code", extracted_value="S")
    db_session.add(mode)
    db_session.commit()
    assert "PORT OF LOADING" in _Fields(db_session, job).options
    mode.extracted_value = "A"
    db_session.commit()
    assert "PORT OF LOADING" not in _Fields(db_session, job).options
