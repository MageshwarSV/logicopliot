"""Self-learning ERP, phase 1: learning map, connectors, difference + sorting, skill scope,
settings and cleanup. Nothing here touches the job flow or an ERP."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from openpyxl import Workbook

from app.core import erp_learning as el
from app.core import skill_scope as ss
from app.core.config import get_settings
from app.core.erp_connectors import NotSupported, get_connector, known_erps
from app.core.erp_learning_map import column_for_field, field_for_column, field_map, read_as_fields
from app.models.erp_learning import ErpCorrection, ErpJobSnapshot, ErpLearningRun, ErpValueMap

CONFIG = {"sheets": [
    {"sheet": "GENERAL", "header_row": 1, "scope": "job", "columns": [
        {"header": "Invoice No", "field": "Invoice Number"},
        {"header": "Terms", "field": "Incoterm"},
        {"header": "BE Type", "value": "H"},
        {"header": "Supplier", "field": "shipper",
         "pick_by": {"field": "Supplier Source", "options": {"shipper": "shipper"}}}]},
    {"sheet": "ITEMS", "header_row": 2, "scope": "line", "columns": [
        {"header": "ItemSrNo", "field": "#row"},
        {"header": "CTH", "field": "Product CTH"},
        {"header": "Qty", "field": "Quantity"}]},
]}


def _book(path, general_headers, general_row, items):
    wb = Workbook()
    g = wb.active
    g.title = "GENERAL"
    g.append(general_headers)
    g.append(general_row)
    it = wb.create_sheet("ITEMS")
    it.append(["Item details"])                      # a title row above the header row
    it.append(["Qty", "ItemSrNo", "CTH"])            # columns in another order than the config
    for r in items:
        it.append(r)
    it.append([None, None, None])
    it.append([99, 99, "junk after a blank row"])
    wb.save(path)


def test_field_map_kinds_and_both_directions():
    fmap = field_map(CONFIG)
    kinds = {(e["sheet"], e["header"]): e["kind"] for e in fmap}
    assert kinds[("GENERAL", "Invoice No")] == "field"
    assert kinds[("GENERAL", "BE Type")] == "literal"
    assert kinds[("GENERAL", "Supplier")] == "pick"
    assert kinds[("ITEMS", "ItemSrNo")] == "serial"
    assert column_for_field(fmap, "Product CTH")[0]["sheet"] == "ITEMS"
    assert field_for_column(fmap, "items", " cth ")["field"] == "Product CTH"
    assert field_for_column(fmap, "GENERAL", "Nope") is None


def test_read_back_by_header_not_position(tmp_path):
    p = tmp_path / "JobData_1.xlsx"
    _book(p, ["Terms", "Invoice No", "BE Type"], ["CIF", "INV-22", "H"],
          [[10.0, 1, "84733099"], [2, 2, datetime(2026, 1, 5)]])
    got = read_as_fields(p, CONFIG)
    assert got["job"] == {"Invoice Number": "INV-22", "Incoterm": "CIF"}
    assert got["lines"]["ITEMS"] == [
        {"#row": "1", "Product CTH": "84733099", "Quantity": "10"},
        {"#row": "2", "Product CTH": "2026-01-05", "Quantity": "2"}]


def test_erp_only_columns_and_sheets_are_kept(tmp_path):
    p = tmp_path / "JobData_2.xlsx"
    _book(p, ["Invoice No", "Terms", "BE Type", "AD_Code"], ["INV-22", "CIF", "H", "6390005"], [[1, 1, "8471"]])
    from openpyxl import load_workbook
    wb = load_workbook(p)
    lic = wb.create_sheet("LICENSE")
    lic.append(["LicNo", "LicDate"])
    lic.append(["0310001234", "2026-11-01"])
    wb.create_sheet("SW_CONTROL").append(["Code"])     # header only: left out
    wb.save(p)
    got = read_as_fields(p, CONFIG)
    assert got["erp_only"]["GENERAL"] == [{"BE Type": "H", "AD_Code": "6390005"}]
    assert got["erp_only"]["LICENSE"] == [{"LicNo": "0310001234", "LicDate": "2026-11-01"}]
    assert "SW_CONTROL" not in got["erp_only"] and "ITEMS" not in got["erp_only"]
    assert "AD_Code" not in got["job"]


def test_diff_includes_erp_only_work():
    sent = {"job": {}, "lines": {}, "erp_only": {"GENERAL": [{"BE Type": "H", "AD_Code": ""}]}}
    final = {"job": {}, "lines": {}, "erp_only": {"GENERAL": [{"BE Type": "H", "AD_Code": "6390005"}],
                                                  "LICENSE": [{"LicNo": "1"}, {"LicNo": "2"}]}}
    d = {(x["job_field"], x["line_key"]): x["kind"] for x in el.diff_fields(sent, final)}
    assert d == {("GENERAL|AD_Code", ""): "added", ("LICENSE|LicNo", "LICENSE#1"): "added",
                 ("LICENSE|LicNo", "LICENSE#2"): "added"}


def test_missing_sheet_reads_empty(tmp_path):
    p = tmp_path / "x.xlsx"
    wb = Workbook()
    wb.active.title = "OTHER"
    wb.save(p)
    assert read_as_fields(p, CONFIG) == {"job": {}, "lines": {"ITEMS": []}, "erp_only": {}}


def test_connectors():
    c = get_connector("liveimpex")
    assert c.name == "Live IMPEX Pro" and c.can("pull") and c.capabilities["pull"] == "excel_download"
    assert get_connector("Live IMPEX Pro").name == c.name
    assert "Live IMPEX Pro" in known_erps()
    with pytest.raises(NotSupported):
        c.pull_final("BLR/AI/1/26-27", "/tmp")
    with pytest.raises(KeyError):
        get_connector("Royal ERP")


def test_diff_fields_pairs_lines_by_serial():
    sent = {"job": {"Incoterm": "", "Invoice Number": "INV-1", "Port": "BLR"},
            "lines": {"ITEMS": [{"#row": "1", "Product CTH": "8471"}, {"#row": "2", "Product CTH": "8473"}]}}
    final = {"job": {"Incoterm": "CIF", "Invoice Number": "INV-1", "Port": ""},
             "lines": {"ITEMS": [{"#row": "2", "Product CTH": "84733099"}, {"#row": "1", "Product CTH": "8471"}]}}
    d = {(x["job_field"], x["line_key"]): x for x in el.diff_fields(sent, final)}
    assert d[("Incoterm", "")]["kind"] == "added"
    assert d[("Port", "")]["kind"] == "removed"
    assert d[("Product CTH", "ITEMS#2")] == {"job_field": "Product CTH", "sheet": "ITEMS", "line_key": "ITEMS#2",
                                             "sent": "8473", "final": "84733099", "kind": "changed"}
    assert len(d) == 3


def test_sort_business_or_format(db_session):
    def diff(s, f, kind="changed"):
        return {"sent": s, "final": f, "kind": kind}
    kw = {"erp_name": "Live IMPEX Pro", "tenant_id": "t1"}
    assert el.sort_difference(db_session, diff("abc pvt. ltd", "ABC PVT LTD"), **kw) == "format"
    assert el.sort_difference(db_session, diff("12", "12.00"), **kw) == "format"
    assert el.sort_difference(db_session, diff("12.5", "125"), **kw) == "business"
    assert el.sort_difference(db_session, diff("FOB", "CIF"), **kw) == "business"
    assert el.sort_difference(db_session, diff("", "CIF", "added"), **kw) == "business"
    assert el.sort_difference(db_session, diff("PCS", "NOS"), **kw) == "business"
    db_session.add_all([
        ErpValueMap(erp_name="Live IMPEX Pro", cargora_value="PCS", erp_value="NOS", status="confirmed"),
        ErpValueMap(erp_name="Live IMPEX Pro", tenant_id="t2", cargora_value="BLR", erp_value="INBLR4", status="confirmed"),
        ErpValueMap(erp_name="Live IMPEX Pro", cargora_value="KG", erp_value="KGS", status="suggested"),
    ])
    db_session.commit()
    assert el.sort_difference(db_session, diff("pcs", "NOS"), **kw) == "format"        # ERP product part
    assert el.sort_difference(db_session, diff("BLR", "INBLR4"), **kw) == "business"   # another broker's part
    assert el.sort_difference(db_session, diff("BLR", "INBLR4"), erp_name="Live IMPEX Pro", tenant_id="t2") == "format"
    assert el.sort_difference(db_session, diff("KG", "KGS"), **kw) == "business"       # not confirmed


def _rule(**kw):
    base = {"scope_kind": "universal", "tenant_id": None, "party_name": "", "stream": "",
            "direction": "", "mode": "", "priority": 100}
    base.update(kw)
    return SimpleNamespace(**base)


def test_skill_scope_matching_and_precedence():
    trade = _rule(name="trade")
    trade_imp = _rule(name="trade_imp", direction="Import")
    trade_air_imp = _rule(name="trade_air_imp", stream="Air Import")
    tenant = _rule(name="tenant", scope_kind="customer", tenant_id="4s")
    tenant_imp = _rule(name="tenant_imp", scope_kind="customer", tenant_id="4s", direction="import")
    tenant_stream = _rule(name="tenant_stream", scope_kind="customer", tenant_id="4s", stream="Air Import")
    importer = _rule(name="importer", scope_kind="customer", tenant_id="4s", party_name="ABC Pvt Ltd")
    other_tenant = _rule(name="other", scope_kind="customer", tenant_id="bhairav")
    export_only = _rule(name="exp", direction="Export")
    sea_only = _rule(name="sea", mode="Sea")
    rules = [trade, export_only, trade_imp, sea_only, tenant, other_tenant, trade_air_imp, tenant_stream,
             importer, tenant_imp]
    got = [r.name for r in ss.ordered(rules, tenant_id="4s", stream="Air Import", importer="abc pvt ltd")]
    assert got == ["importer", "tenant_stream", "tenant_imp", "tenant", "trade_air_imp", "trade_imp", "trade"]
    got = [r.name for r in ss.ordered(rules, tenant_id="4s", stream="Air Import", importer="XYZ")]
    assert "importer" not in got
    assert ss.split_stream("Sea Export") == ("Export", "Sea")


def test_settings_and_final_after(monkeypatch):
    st = get_settings()
    assert st.erp_learning_enabled is False
    assert el.wait_days() == {"Air Import": 2}
    sent = datetime(2026, 12, 1, 10, 0)
    assert el.final_after("Air Import", sent) == datetime(2026, 12, 3, 10, 0, tzinfo=timezone.utc)
    assert el.final_after("Sea Import", sent) is None
    monkeypatch.setattr(st, "erp_learning_wait_days", "not json")
    assert el.wait_days() == {}


def test_cleanup_removes_only_old_rows_and_files(db_session, tmp_path, monkeypatch):
    st = get_settings()
    monkeypatch.setattr(st, "uploads_dir", str(tmp_path))
    old_at = datetime.now(timezone.utc) - timedelta(days=200)
    old_file = tmp_path / "learning" / "old.xlsx"
    old_file.parent.mkdir()
    old_file.write_text("x")
    outside = tmp_path.parent / "outside_uploads.xlsx"
    outside.write_text("x")
    db_session.add_all([
        ErpJobSnapshot(tenant_id="t", job_id="j1", kind="final", file_path=str(old_file), created_at=old_at),
        ErpJobSnapshot(tenant_id="t", job_id="j2", kind="final", file_path=str(outside), created_at=old_at),
        ErpJobSnapshot(tenant_id="t", job_id="j3", kind="sent"),
        ErpCorrection(tenant_id="t", job_id="j1", created_at=old_at),
        ErpCorrection(tenant_id="t", job_id="j3"),
        ErpLearningRun(kind="compare", created_at=old_at),
    ])
    db_session.commit()
    dry = el.cleanup(db_session, dry_run=True)
    assert (dry["snapshots"], dry["corrections"], dry["runs"], dry["files"]) == (2, 1, 1, 1)
    assert db_session.query(ErpJobSnapshot).count() == 3
    el.cleanup(db_session)
    assert [s.job_id for s in db_session.query(ErpJobSnapshot).all()] == ["j3"]
    assert db_session.query(ErpCorrection).count() == 1
    assert db_session.query(ErpLearningRun).count() == 0
    assert not old_file.exists() and outside.exists()
    outside.unlink()
