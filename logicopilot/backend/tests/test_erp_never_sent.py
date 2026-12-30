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


def test_only_a_column_that_asks_for_it_carries_a_rate_from_a_strict_currency_map(tmp_path):
    """eRoyal's bulk upload refuses an empty INVOICE_EXRATE (5WAY, 20 Dec 2026). A layout column with
    erp_needs_rate: true keeps its layout-set value (currency -> rate, strict: an unknown currency
    stays empty). A field called "exchange rate" never gets through, flag or not; nothing else changes."""
    cfg = {"source": "blank", "sheets": [{"sheet": "INVOICE", "scope": "job", "columns": [
        {"column": "A", "header": "INVOICE_CURRENCY", "field": "Currency_type"},
        {"column": "B", "header": "INVOICE_EXRATE", "field": "Currency_type", "value_map": {"USD": "93.7"},
         "value_map_strict": True, "erp_needs_rate": True},
        {"column": "C", "header": "OTHER_EXRATE", "field": "Exchange Rate", "erp_needs_rate": True},
        {"column": "D", "header": "EXCH_RATE", "field": "Currency_type", "value_map": {"USD": "93.7"}},
    ]}]}
    usd = openpyxl.load_workbook(build_for_job(cfg, {"Currency_type": "USD", "Exchange Rate": "97.2"}, {}, tmp_path / "u"))["INVOICE"]
    assert usd["B2"].value == "93.7"                       # the flagged, mapped column
    assert usd["C2"].value in (None, "")                   # a typed rate field: never
    assert usd["D2"].value in (None, "")                   # no flag: blank, as for every customer
    eur = openpyxl.load_workbook(build_for_job(cfg, {"Currency_type": "EUR"}, {}, tmp_path / "e"))["INVOICE"]
    assert eur["A2"].value == "EUR" and eur["B2"].value in (None, "")   # not in the map: empty, never a USD rate


def _export_workbook(tmp_path):
    """4S's export file as it is: sample rows on sheets no template maps."""
    wb = openpyxl.Workbook()
    wb.active.title = "GENERAL"
    wb.active.append(["EXPORTER"])
    wb.active.append(["SAMPLE EXPORTER"])
    for name, rows in {
        "STATEMENT": [["Inv_SrNo", "StatementCode"], ["1", "RD001"]],
        "E-SANCHIT": [["Inv_SrNo", "Doc_IRN", "Doc_Issuing_Party_Name"], ["1", "2026000001", "SAMPLE EXPORTER"],
                      ["1", "2026000002", "SAMPLE EXPORTER"]],
    }.items():
        ws = wb.create_sheet(name)
        for r in rows:
            ws.append(r)
    path = tmp_path / "export.xlsx"
    wb.save(path)
    return path


def _sheet(path, name):
    return [[c for c in r] for r in openpyxl.load_workbook(path)[name].iter_rows(values_only=True)]


def test_another_shipments_e_sanchit_papers_do_not_travel(tmp_path):
    general = {"sheet": "GENERAL", "scope": "job", "columns": [{"column": "A", "header": "EXPORTER", "field": "Exporter"}]}
    tpl = _export_workbook(tmp_path)
    out = build_for_job({"source": "template", "sheets": [general]}, {"Exporter": "TVS"}, {}, tmp_path / "a", tpl)
    assert _sheet(out, "E-SANCHIT") == [["Inv_SrNo", "Doc_IRN", "Doc_Issuing_Party_Name"]]   # headers stay
    assert _sheet(out, "STATEMENT") == [["Inv_SrNo", "StatementCode"], ["1", "RD001"]]       # a fixed declaration: as before
    assert _sheet(out, "GENERAL") == [["EXPORTER"], ["TVS"]]
    assert len(_sheet(tpl, "E-SANCHIT")) == 3                                                # the customer's own file is untouched
    # listed in the layout with nothing mapped: the same
    listed = {"sheet": "E-SANCHIT", "scope": "job", "columns": [{"column": "B", "header": "Doc_IRN"}]}
    out = build_for_job({"source": "template", "sheets": [general, listed]}, {"Exporter": "TVS"}, {}, tmp_path / "b", tpl)
    assert len(_sheet(out, "E-SANCHIT")) == 1


def test_a_layout_that_fills_the_e_sanchit_sheet_is_written_as_usual(tmp_path):
    cfg = {"source": "template", "sheets": [
        {"sheet": "E-SANCHIT", "scope": "job", "columns": [{"column": "B", "header": "Doc_IRN", "field": "IRN"}]}]}
    out = build_for_job(cfg, {"IRN": "2026999999"}, {}, tmp_path / "c", _export_workbook(tmp_path))
    assert _sheet(out, "E-SANCHIT")[1:] == [[None, "2026999999", None]]
