"""No exchange rate ever goes from Cargora into an ERP, for any customer - app/core/erp_never_sent.py."""
import openpyxl

from app.core.erp_never_sent import is_exchange_rate, strip_values
from app.core.excel_entry import build_for_job, sheet_plans

FOUR_S_STYLE = {
    "source": "blank",
    "sheets": [
        {"sheet": "GENERAL", "scope": "job", "columns": [
            {"column": "A", "header": "IMPORTER", "field": "Importer"},
            {"column": "B", "header": "EXCH_RATE", "field": "Exchange Rate"},
            {"column": "C", "header": "CURRENCY", "value": "USD"},
        ]},
        {"sheet": "EXCHANGE_RATE", "scope": "fixed", "header_row": 1, "columns": [
            {"column": "A", "header": "CURRENCY_CODE", "values": ["INR", "USD"]},
            {"column": "B", "header": "EXCHANGE_RATE", "values": ["1.000000", "[[Exchange Rate]]"]},
            {"column": "C", "header": "BANK_NAME"},
        ]},
    ],
}


def test_names_that_are_an_exchange_rate():
    for name in ("Exchange Rate", "EXCHANGE_RATE", "EXCH_RATE", "Ex. Rate", "XCHG RATE",
                 "Rate of Exchange", "ROE", "CURRENCY_EX_RATE", "ExchangeRate"):
        assert is_exchange_rate(name), name
    for name in ("INDEX_RATE", "Duty Rate", "Freight Rate", "BCD Rate", "Currency", "Rate", "PROE NO"):
        assert not is_exchange_rate(name), name


def test_an_exchange_rate_sheet_is_written_with_headers_only(tmp_path):
    out = build_for_job(FOUR_S_STYLE, {"Importer": "TVS", "Exchange Rate": "97.200000"}, {}, tmp_path)
    wb = openpyxl.load_workbook(out)
    ex = wb["EXCHANGE_RATE"]
    assert [c.value for c in ex[1]][:3] == ["CURRENCY_CODE", "EXCHANGE_RATE", "BANK_NAME"]
    assert ex.max_row == 1                                 # no INR / USD rows
    gen = wb["GENERAL"]
    assert gen["A2"].value == "TVS" and gen["C2"].value == "USD"
    assert gen["B2"].value in (None, "")                   # the rate column stays empty


def test_the_customers_own_workbook_loses_its_sample_rate_rows(tmp_path):
    tpl = tmp_path / "template.xlsx"
    wb = openpyxl.Workbook()
    wb.active.title = "GENERAL"
    wb.active.append(["IMPORTER", "EXCH_RATE", "CURRENCY"])
    ex = wb.create_sheet("EXCHANGE_RATE")
    ex.append(["CURRENCY_CODE", "EXCHANGE_RATE", "BANK_NAME"])
    ex.append(["USD", "83.10", ""])                       # a sample row in the customer's file
    wb.save(tpl)
    cfg = {**FOUR_S_STYLE, "source": "template"}
    out = build_for_job(cfg, {"Importer": "TVS", "Exchange Rate": "97.2"}, {}, tmp_path / "out", tpl)
    got = openpyxl.load_workbook(out)
    assert got["EXCHANGE_RATE"].max_row == 1
    assert got["GENERAL"]["B2"].value in (None, "")


def test_every_layout_reader_sees_the_rate_gone():
    plans = {p["sheet"]: p for p in sheet_plans(FOUR_S_STYLE)}
    assert plans["EXCHANGE_RATE"]["no_rows"] is True
    assert all(not c.get("values") and not c.get("field") for c in plans["EXCHANGE_RATE"]["columns"])
    gen = {c["header"]: c for c in plans["GENERAL"]["columns"]}
    assert not gen["EXCH_RATE"].get("field") and gen["IMPORTER"]["field"] == "Importer"


def test_values_for_an_erp_robot_carry_no_rate():
    values = {"Importer": "TVS", "Exchange Rate": "97.2", "ROE": "90"}
    rows = {"Exchange Rate": ["97.2"], "Product": ["A"], "__invoice_values__": [{"Exch Rate": "1", "Inv No": "7"}]}
    strip_values(values, rows)
    assert values == {"Importer": "TVS"}
    assert rows == {"Product": ["A"], "__invoice_values__": [{"Inv No": "7"}]}
