"""ERP column rule "tariff_unit_of" (4S - Sea Export, 22 Dec 2026): the SQC unit is the Indian
Customs Tariff's unit for the line's CTH. Auto ERP had filled "KGS, most used" on guide rods
(84833000 = NOS); the ERP stopped on "Warnings Found." and the entry never finished."""
from app.api.v1.erp_rules import _clean
from app.core import erp_rules as er
from app.core.auto_erp_complete import complete_for_erp, fill_job_values, fill_tariff_units, tariff_unit_labels
from app.models.customs_tariff import CustomsTariff, CustomsTariffUpload
from app.models.field_mark import FieldMark
from app.models.job import Job, JobFieldValue
from app.models.template_document import TemplateDocument
from app.models.template_group import TemplateGroup
from tests.conftest import make_tenant

UNITS = ["KGS", "NOS", "PCS", "SQM"]
CFG = {"sheets": [
    {"sheet": "ITEMS", "scope": "line", "columns": [
        {"header": "ItemSrNo", "field": "#row"}, {"header": "RITC", "field": "CTH"},
        {"header": "Quantity_Unit_Code", "field": "Quantity Unit"},
        {"header": "SQC_Quantity_Unit_Code", "field": "SQC Quantity Unit"}]},
]}
RULES = {"ITEMS|SQC_Quantity_Unit_Code": {"tariff_unit_of": "RITC"}}
TARIFF = {"84833000": "NOS", "73181500": "KGS", "85030090": "NOS", "99999999": None}


def _setup(db, rules=RULES):
    up = CustomsTariffUpload(file_name="t.xlsx")
    db.add(up)
    db.flush()
    for c, u in TARIFF.items():
        db.add(CustomsTariff(cth=c, unit=u, is_active=True, upload_id=up.id))
    t = make_tenant(db)
    g = TemplateGroup(tenant_id=t.id, name="Sea Export", status="approved", entry_mode="excel",
                      excel_config=CFG, erp_column_rules=rules)
    db.add(g)
    db.commit()
    d = TemplateDocument(tenant_id=t.id, group_id=g.id, name="Invoice")
    db.add(d)
    db.commit()
    for label in ("Quantity Unit", "SQC Quantity Unit"):
        db.add(FieldMark(tenant_id=t.id, document_id=d.id, label_name=label, x=0, y=0, width=1, height=1,
                         fixed_options=list(UNITS), ask_operator=True, ask_operator_required=True))
    job = Job(tenant_id=t.id, group_id=g.id, reference="JOB-SQC", status="extracted", auto_erp_submitted=True)
    db.add(job)
    db.commit()
    return t, g, job


def _line(db, t, job, row, cth, sqc, corrected=None):
    db.add_all([
        JobFieldValue(tenant_id=t.id, job_id=job.id, label_name="CTH", set_index=1, row_index=row, extracted_value=cth),
        JobFieldValue(tenant_id=t.id, job_id=job.id, label_name="Quantity Unit", set_index=1, row_index=row,
                      extracted_value="PCS"),
        JobFieldValue(tenant_id=t.id, job_id=job.id, label_name="SQC Quantity Unit", set_index=1, row_index=row,
                      extracted_value=sqc, corrected_value=corrected),
    ])


def _sqc(db, job, row):
    return db.query(JobFieldValue).filter_by(job_id=job.id, label_name="SQC Quantity Unit", row_index=row).one()


def test_the_rules_api_keeps_the_key():
    assert _clean({"tariff_unit_of": " RITC "}) == {"tariff_unit_of": "RITC"}


def test_the_workbook_sends_the_tariff_unit_of_each_lines_cth(db_session):
    _, _, job = _setup(db_session)
    rows = {"CTH": ["84833000", "8503.00.90", "73181500", "99999999"],
            "Quantity Unit": ["PCS", "PCS", "PCS", "PCS"],
            "SQC Quantity Unit": ["KGS", "", "KGS", "SQM"]}
    _, r, notes = complete_for_erp(db_session, job, CFG, {}, rows)
    # NOS for the guide rod and the bracket (KGS before), KGS stays on the bolt, a CTH with no
    # tariff unit keeps its valid value.
    assert r["SQC Quantity Unit"] == ["NOS", "NOS", "KGS", "SQM"]
    note = next(n for n in notes if n.startswith("SQC Quantity Unit"))
    assert "Indian Customs Tariff's unit for CTH 84833000" in note and "CTH 85030090" in note


def test_no_rule_no_change(db_session):
    _, _, job = _setup(db_session, rules=None)
    _, r, _ = complete_for_erp(db_session, job, CFG, {}, {"CTH": ["84833000"], "SQC Quantity Unit": ["KGS"]})
    assert r["SQC Quantity Unit"] == ["KGS"]


def test_a_manual_job_with_another_unit_is_stopped_before_the_erp(db_session):
    _, g, job = _setup(db_session)
    rows = {"CTH": ["84833000", "73181500", "99999999"], "SQC Quantity Unit": ["KGS", "KGS", "SQM"]}
    problems = er.check(db_session, job, g, {}, rows)
    assert len(problems) == 1
    assert problems[0]["column"] == "SQC_Quantity_Unit_Code" and problems[0]["product"] == 1
    assert problems[0]["rule"].startswith("Must be NOS")
    assert er.check(db_session, job, g, {}, {"CTH": ["84833000"], "SQC Quantity Unit": ["nos"]}) == []
    assert "Customs Tariff's unit" in er.describe(RULES["ITEMS|SQC_Quantity_Unit_Code"])


def test_the_job_screen_gets_the_tariff_unit_and_a_persons_choice_stays(db_session):
    t, _, job = _setup(db_session)
    _line(db_session, t, job, 1, "84833000", "KGS")
    _line(db_session, t, job, 2, "84833000", "", corrected="KGS")      # typed by a person
    _line(db_session, t, job, 3, "73181500", "")
    _line(db_session, t, job, 4, "", "")                               # no CTH yet
    db_session.commit()
    assert tariff_unit_labels(db_session, job) == {"SQC Quantity Unit"}
    items = []
    notes = fill_tariff_units(db_session, job, items=items)
    assert _sqc(db_session, job, 1).extracted_value == "NOS"
    assert _sqc(db_session, job, 2).value == "KGS"
    assert _sqc(db_session, job, 3).extracted_value == "KGS"
    assert _sqc(db_session, job, 4).extracted_value == ""
    assert notes and "NOS (1 line)" in notes[0] and "KGS (1 line)" in notes[0]
    assert {i["value"] for i in items} == {"NOS", "KGS"}


def test_the_other_fills_wait_for_the_tariff_unit(db_session):
    t, _, job = _setup(db_session)
    _line(db_session, t, job, 1, "84833000", "")
    _line(db_session, t, job, 2, "", "")
    db_session.commit()
    # First pass: the SQC unit is left for after the tariff step; the other unit fields fill as before.
    fill_job_values(db_session, job, skip_labels={"SQC Quantity Unit"})
    assert _sqc(db_session, job, 1).extracted_value == "" and _sqc(db_session, job, 2).extracted_value == ""
    fill_tariff_units(db_session, job)
    assert _sqc(db_session, job, 1).extracted_value == "NOS"
    # Later pass: only the SQC unit, for the line the tariff gave no unit - the other lines' unit.
    notes = fill_job_values(db_session, job, only_labels={"SQC Quantity Unit"})
    assert _sqc(db_session, job, 2).extracted_value == "NOS"
    assert all(n.startswith("SQC Quantity Unit") for n in notes)


def test_the_tariff_unit_comes_before_the_columns_own_fallback(db_session):
    # 4S's SQC column falls back to the line's Quantity Unit - that skipped the whole column before.
    cfg = {"sheets": [{**CFG["sheets"][0], "columns": [
        *CFG["sheets"][0]["columns"][:3],
        {"header": "SQC_Quantity_Unit_Code", "field": "SQC Quantity Unit", "fallback_fields": ["Quantity Unit"]}]}]}
    _, g, job = _setup(db_session)
    g.excel_config = cfg
    db_session.commit()
    rows = {"CTH": ["84833000", "99999999"], "Quantity Unit": ["PCS", "PCS"], "SQC Quantity Unit": ["", ""]}
    _, r, _ = complete_for_erp(db_session, job, cfg, {"Quantity Unit": "PCS"}, rows)
    assert r["SQC Quantity Unit"] == ["NOS", ""]      # no tariff unit: left for the fallback, as before
