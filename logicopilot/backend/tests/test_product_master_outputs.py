"""Product Master phase 6: where the answers go, per Shipment Type - CTH and each duty part pointed at a
column of the template's ERP Excel. Guessed from the headings, checked against the real column list,
shown next to the live Fixed Value Skills that fill a column today, and previewed on "Try a line"."""
import pytest

from app.core import fixed_value_skills as fvs
from app.core import product_lookup as pl
from app.models.fixed_value_skill import FixedValueSkill
from app.models.product_master import Product, ProductDutyTreatment, ProductMasterChange
from app.models.template_group import TemplateGroup
from app.models.user import SUPER_ADMIN
from tests.conftest import login, make_tenant, make_user

BASE = "/api/v1/product-master"
COLS = ["CTH", "Description", "BCDNotn", "BCD Sr No", "IGST_LevyNotn", "IGST_LevySlNo", "IGST_ExmpNotn", "Quantity"]


@pytest.fixture()
def air(client, db_session, monkeypatch):
    pl.clear_cache()
    tenant = make_tenant(db_session)
    g = TemplateGroup(tenant_id=tenant.id, name="4S - Air Import", mode="Air Import", status="approved")
    db_session.add(g); db_session.commit()
    monkeypatch.setattr(fvs, "excel_columns", lambda db, gid: [
        {"sheet": "Items", "column": c, "field": "", "on_screen": False, "now": ""} for c in COLS] if gid == g.id else [])
    make_user(db_session, role=SUPER_ADMIN, email="sa-out@example.com", full_name="Cargora")
    login(client, "sa-out@example.com")
    yield {"tenant": tenant, "group": g}
    pl.clear_cache()


def test_columns_guessed_saved_checked(client, db_session, air):
    t, g = air["tenant"], air["group"]
    db_session.add(FixedValueSkill(tenant_id=t.id, group_id=g.id, target="excel", excel_sheet="Items",
                                   excel_column="IGST_LevyNotn", value="1/2017", status="live"))
    db_session.commit()
    r = client.get(f"{BASE}/outputs", params={"tenant_id": t.id, "group_id": g.id}).json()
    assert r["slots"][0]["label"] == "CTH" and r["mapping"] == {} and r["mode"] == "off"
    sug = r["suggested"]
    assert sug["CTH.code"]["column"] == "CTH" and sug["BCD.notification"]["column"] == "BCDNotn"
    assert sug["BCD.serial"]["column"] == "BCD Sr No" and sug["IGST_LEVY.notification"]["column"] == "IGST_LevyNotn"
    assert sug["IGST_LEVY.serial"]["column"] == "IGST_LevySlNo" and sug["IGST_EXEMPTION.notification"]["column"] == "IGST_ExmpNotn"
    assert {c["column"]: c["fixed_skills"] for c in r["columns"]}["IGST_LevyNotn"] == 1

    bad = client.put(f"{BASE}/outputs", json={"tenant_id": t.id, "group_id": g.id,
                                              "mapping": {"BCD.notification": {"sheet": "Items", "column": "Nope"}}})
    assert bad.status_code == 400
    twice = client.put(f"{BASE}/outputs", json={"tenant_id": t.id, "group_id": g.id, "mapping": {
        "BCD.notification": {"sheet": "Items", "column": "BCDNotn"}, "SWS.notification": {"sheet": "Items", "column": "BCDNotn"}}})
    assert twice.status_code == 400 and "twice" in twice.json()["detail"]
    ok = client.put(f"{BASE}/outputs", json={"tenant_id": t.id, "group_id": g.id, "mapping": sug})
    assert ok.status_code == 200, ok.text
    again = client.get(f"{BASE}/outputs", params={"tenant_id": t.id, "group_id": g.id}).json()
    assert again["mapping"] == sug
    assert db_session.query(ProductMasterChange).filter_by(entity="output_mapping", entity_id=g.id).count() == 1
    other = make_tenant(db_session, name="Other")
    assert client.get(f"{BASE}/outputs", params={"tenant_id": other.id, "group_id": g.id}).status_code == 404


def test_try_a_line_shows_what_goes_in_each_column(client, db_session, air):
    t, g = air["tenant"], air["group"]
    p = Product(tenant_id=t.id, part_code="P1", part_key="P1", description="ONE", description_key="ONE",
                cth="85177990", importer="", importer_key="", extra={}, sources=["manual"], source="manual")
    db_session.add(p); db_session.flush()
    db_session.add(ProductDutyTreatment(tenant_id=t.id, product_id=p.id, duty_type="BCD", notification="50/2017",
                                        notification_key="50/2017", serial="368", status="active"))
    db_session.commit()
    client.put(f"{BASE}/outputs", json={"tenant_id": t.id, "group_id": g.id, "mapping": {
        "CTH.code": {"sheet": "Items", "column": "CTH"}, "BCD.notification": {"sheet": "Items", "column": "BCDNotn"},
        "BCD.serial": {"sheet": "Items", "column": "BCD Sr No"}, "IGST_LEVY.notification": {"sheet": "Items", "column": "IGST_LevyNotn"}}})
    r = client.post(f"{BASE}/lookup/try", json={"tenant_id": t.id, "group_id": g.id, "part_code": "P1"}).json()
    got = {o["column"]: o["value"] for o in r["outputs"]}
    assert got == {"CTH": "85177990", "BCDNotn": "50/2017", "BCD Sr No": "368", "IGST_LevyNotn": ""}
    assert [o["column"] for o in r["outputs"]][0] == "CTH"


def test_live_impex_item_headings_are_guessed(db_session):
    """The headings of a real Live IMPEX ITEMS sheet (4S)."""
    from app.core import product_output as po

    heads = ["InvSrNo", "ItemSrNo", "Product_Description", "CTH", "RITC", "General_Description", "Exim_Notn",
             "Exim_NotnSrNo", "Basic_Notn", "Basic_NotnSrNo", "SWS_Notn", "SWS_NotnSrNo", "IGST_LevyNotn",
             "IGST_LevyNotnSrNo", "IGST_LevyNotnFlag", "IGST_ExemptionNotnType", "IGST_ExemptionNotn",
             "IGST_ExemptionNotnSrNo", "IGST_ExemptionNotnFlag", "IGST_CompCessNotn", "IGST_CompCessNotnSrNo",
             "IGST_CompCessNotnFlag", "IGST_CompCessExemptionNotn"]
    got = {k: v["column"] for k, v in po.suggest(db_session, [{"sheet": "ITEMS", "column": h} for h in heads]).items()}
    assert got == {
        "CTH.code": "CTH", "BCD.notification": "Basic_Notn", "BCD.serial": "Basic_NotnSrNo",
        "SWS.notification": "SWS_Notn", "SWS.serial": "SWS_NotnSrNo",
        "IGST_LEVY.notification": "IGST_LevyNotn", "IGST_LEVY.serial": "IGST_LevyNotnSrNo", "IGST_LEVY.flag": "IGST_LevyNotnFlag",
        "IGST_EXEMPTION.type": "IGST_ExemptionNotnType", "IGST_EXEMPTION.notification": "IGST_ExemptionNotn",
        "IGST_EXEMPTION.serial": "IGST_ExemptionNotnSrNo", "IGST_EXEMPTION.flag": "IGST_ExemptionNotnFlag",
        "COMP_CESS.notification": "IGST_CompCessNotn", "COMP_CESS.serial": "IGST_CompCessNotnSrNo",
        "COMP_CESS.flag": "IGST_CompCessNotnFlag"}, got
