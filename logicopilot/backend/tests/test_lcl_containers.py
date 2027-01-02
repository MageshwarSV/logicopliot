"""Container Type on LCL shipments, and no container row without a container number."""
from pathlib import Path

from app.core.excel_entry import _rows_for_plan, sheet_plans
from app.core.lcl_containers import keeps_on_lcl

COLS = [{"header": "CONTAINER_NO", "field": "container_number", "column": "D"},
        {"header": "FCL_OR_LCL", "field": "Consignment Type", "column": "F", "value_map": {"FCL": "F", "LCL": "L"}},
        {"header": "TYPE", "field": "ContainerTypeCode", "column": "G"},
        {"header": "IGM_SLNO", "value": "1", "column": "A"}]


def cfg(type_extra=None, **plan):
    cols = [dict(c) for c in COLS]
    cols[2].update(type_extra or {})
    return {"sheets": [{"sheet": "CONTAINER", "scope": "line", "header_row": 1, "columns": cols, **plan}]}


def test_off_unless_the_column_asks():
    assert not keeps_on_lcl(None) and not keeps_on_lcl({}) and not keeps_on_lcl(cfg())
    assert not keeps_on_lcl(cfg({"keep_on_lcl": False}))
    assert keeps_on_lcl(cfg({"keep_on_lcl": True}))


def test_only_a_container_type_column_counts():
    c = cfg()
    c["sheets"][0]["columns"][0]["keep_on_lcl"] = True
    assert not keeps_on_lcl(c)


def test_the_extraction_reads_the_setting():
    src = Path(__file__).resolve().parents[1] / "app" / "api" / "v1" / "jobs.py"
    assert "keeps_on_lcl(group.excel_config)" in src.read_text(encoding="utf-8")


def test_row_without_a_container_number_is_not_sent():
    rows = {"container_number": ["IAAU1957394"], "ContainerTypeCode": ["45G0", ""]}
    values = {"Consignment Type": "LCL"}
    assert len(_rows_for_plan(sheet_plans(cfg())[0], values, rows)) == 2
    plan = sheet_plans(cfg(rows_only_if={"field": "container_number", "filled": True}))[0]
    assert _rows_for_plan(plan, values, rows) == [["IAAU1957394", "L", "45G0", "1"]]
