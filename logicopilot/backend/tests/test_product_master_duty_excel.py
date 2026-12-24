"""Product Master phase 8: a line's duty notifications in the ERP Excel - the dump's value where it has
one, today's fixed value where it does not, and never over what the operator typed (25 Dec 2026)."""
import pytest

from app.api.v1.jobs import entry_values_and_rows
from app.core import product_lookup as pl
from app.core.excel_entry import LINE_COLUMNS_KEY, _rows_for_plan, sheet_plans
from app.models.custom_field import CustomField
from app.models.fixed_value_skill import FixedValueSkill
from app.models.job import Job, JobFieldValue
from app.models.product_master import Product, ProductDutyTreatment, ProductMasterSwitch, ProductOutputMapping
from app.models.template_group import TemplateGroup
from tests.conftest import make_tenant

COLS = [("CTH", "CTH"), ("Basic_Notn", ""), ("Basic_NotnSrNo", ""), ("IGST_LevyNotn", "IGST_LevyNotn"),
        ("IGST_LevyNotnSrNo", "IGST_LevyNotnSrNo")]
SLOTS = {("BCD", "notification"): "Basic_Notn", ("BCD", "serial"): "Basic_NotnSrNo",
         ("IGST_LEVY", "notification"): "IGST_LevyNotn", ("IGST_LEVY", "serial"): "IGST_LevyNotnSrNo"}


def product(db, t, part, cth, duties, sources=("upload:1",), **kw):
    p = Product(tenant_id=t.id, part_code=part, part_key=part, description=kw.get("desc", ""), description_key="",
                cth=cth, importer="", importer_key="", extra={}, sources=list(sources), source="upload")
    db.add(p); db.flush()
    for duty, no, sr in duties:
        db.add(ProductDutyTreatment(tenant_id=t.id, product_id=p.id, duty_type=duty, notification=no,
                                    notification_key=no, serial=sr, status="active"))
    return p


@pytest.fixture()
def air(db_session):
    db = db_session
    pl.clear_cache()
    t = make_tenant(db)
    g = TemplateGroup(tenant_id=t.id, name="4S - Air Import", mode="Air Import", status="approved", entry_mode="excel",
                      excel_config={"sheets": [{"sheet": "ITEMS", "scope": "line", "header_row": 1, "columns": [
                          {"header": h, "field": f} for h, f in COLS]}]})
    db.add(g); db.flush()
    db.add(CustomField(tenant_id=t.id, group_id=g.id, label_name="CTH", kind="lookup", per_row=True,
                       lookup_key_label="Customer Part code"))
    db.add(ProductMasterSwitch(tenant_id=t.id, group_id=g.id, mode="on"))
    for (duty, part), col in SLOTS.items():
        db.add(ProductOutputMapping(tenant_id=t.id, group_id=g.id, duty_type=duty, part=part,
                                    excel_sheet="ITEMS", excel_column=col))
    j = Job(tenant_id=t.id, group_id=g.id, reference="JOB-DUTY", status="review")
    db.add(j); db.flush()

    def line(i, part, cth, **typed):
        for label, v in (("Customer Part code", part), ("CTH", cth), ("IGST_LevyNotnSrNo", "")):
            db.add(JobFieldValue(tenant_id=t.id, job_id=j.id, label_name=label, extracted_value=v,
                                 corrected_value=typed.get(label), set_index=1, row_index=i))

    db.add(JobFieldValue(tenant_id=t.id, job_id=j.id, label_name="IGST_LevyNotn", extracted_value="009/2025"))
    line(0, "P1", "85322400")
    line(1, "P2", "85322400")
    line(2, "P1", "85423100")
    line(3, "P1", "85322400", IGST_LevyNotnSrNo="II999")
    product(db, t, "P1", "85322400", [("BCD", "024/2005", "24"), ("IGST_LEVY", "009/2025", "II504")])
    db.commit()
    yield {"db": db, "t": t, "g": g, "j": j}
    pl.clear_cache()


def sheet(air):
    values, rows = entry_values_and_rows(air["db"], air["j"])
    return _rows_for_plan(sheet_plans(air["g"].excel_config)[0], values, rows), rows


TODAY = ["", "", "009/2025", ""]


def test_dump_value_wins_else_today_stays(air):
    out, _ = sheet(air)
    assert out[0] == ["85322400", "024/2005", "24", "009/2025", "II504"]     # known part and CTH
    assert out[1][1:] == TODAY                                              # part not known
    assert out[2][1:] == TODAY                                              # same part, another CTH
    assert out[3] == ["85322400", "024/2005", "24", "009/2025", "II999"]    # typed IGST stays, Basic still filled


def test_a_duty_the_dump_lacks_keeps_todays_value(air):
    db = air["db"]
    db.query(ProductDutyTreatment).filter_by(duty_type="IGST_LEVY").delete(); db.commit()
    assert sheet(air)[0][0] == ["85322400", "024/2005", "24", "009/2025", ""]


@pytest.mark.parametrize("off", ["mapping", "switch"])
def test_nothing_changes_without_mapping_or_switch(air, off):
    db = air["db"]
    if off == "mapping":
        db.query(ProductOutputMapping).delete()
    else:
        db.query(ProductMasterSwitch).update({"mode": "shadow"})
    db.commit()
    out, rows = sheet(air)
    assert LINE_COLUMNS_KEY not in rows and out[0][1:] == TODAY and out[3][-1] == "II999"


def test_disagreeing_products_and_other_templates_give_nothing(air):
    db = air["db"]
    product(db, air["t"], "P1", "85322400", [("IGST_LEVY", "009/2025", "I1")])
    product(db, air["t"], "P2", "85322400", [("IGST_LEVY", "009/2025", "I1")], sources=("upload:1", "template:other"))
    db.commit()
    out, _ = sheet(air)
    assert out[0] == ["85322400", "024/2005", "24", "009/2025", ""]
    assert out[1][1:] == TODAY


def test_a_live_fixed_value_skill_keeps_its_column(air):
    db = air["db"]
    db.add(FixedValueSkill(tenant_id=air["t"].id, group_id=air["g"].id, target="excel", excel_sheet="ITEMS",
                           excel_column="IGST_LevyNotnSrNo", value="II1", status="live"))
    db.commit()
    assert (("ITEMS", "IGST_LEVYNOTNSRNO") not in sheet(air)[1][LINE_COLUMNS_KEY][0])
