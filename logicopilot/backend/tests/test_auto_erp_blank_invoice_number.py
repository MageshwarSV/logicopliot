"""An invoice with no number or date must never be sent: the ERP refuses the WHOLE entry.

JOB-A83200 (18 Dec 2026) carried 40 invoices, two of them continuation pages of invoices
already on the job. The ERP answered

    INVOICES Invoice_No Invoice No. #39 : This field is mandatory
    INVOICES Invoice_No Invoice No. #40 : This field is mandatory

and nothing at all went in.
"""
from app.core.auto_erp import _invoices_missing_their_number
from app.core.excel_entry import SET_VALUES_KEY


def _rows(*invoices):
    return {SET_VALUES_KEY: list(invoices)}


def test_a_complete_line_up_is_let_through():
    rows = _rows({"Invoice No": "497514", "Invoice Date": "11-Dec-2026"},
                 {"Invoice No": "497515", "Invoice Date": "11-Dec-2026"})
    assert _invoices_missing_their_number(rows) == []


def test_an_invoice_with_no_number_is_named():
    rows = _rows({"Invoice No": "497514", "Invoice Date": "11-Dec-2026"},
                 {"Invoice No": "", "Invoice Date": "11-Dec-2026"})
    assert _invoices_missing_their_number(rows) == ["invoice #2 has no invoice number"]


def test_an_invoice_with_no_date_is_named_too():
    rows = _rows({"Invoice No": "497514", "Invoice Date": ""})
    assert _invoices_missing_their_number(rows) == ["invoice #1 (497514) has no invoice date"]


def test_the_real_job_shape_every_blank_is_reported():
    # 40 invoices, #39 and #40 blank - the two the ERP complained about
    good = [{"Invoice No": str(16654000 + i), "Invoice Date": "10-Dec-2026"} for i in range(38)]
    rows = _rows(*good,
                 {"Invoice No": "", "Invoice Date": "11-Dec-2026"},
                 {"Invoice No": "", "Invoice Date": "11-Dec-2026"})
    assert _invoices_missing_their_number(rows) == [
        "invoice #39 has no invoice number", "invoice #40 has no invoice number"]


def test_the_label_may_be_spelled_any_of_the_usual_ways():
    for label in ("Invoice No", "invoice number", "Invoice_No", "INVOICE NUMBER"):
        assert _invoices_missing_their_number(
            _rows({label: "497514", "invoice_date": "11-Dec-2026"})) == []


def test_whitespace_alone_is_not_a_number():
    assert _invoices_missing_their_number(
        _rows({"Invoice No": "   ", "Invoice Date": "11-Dec-2026"})) == [
        "invoice #1 has no invoice number"]
    assert _invoices_missing_their_number(
        _rows({"Invoice No": None, "Invoice Date": "11-Dec-2026"})) == [
        "invoice #1 has no invoice number"]


def test_a_job_with_no_invoice_sets_at_all_is_not_held():
    # a template that does not use invoice sets must be left exactly as it was
    assert _invoices_missing_their_number({}) == []
    assert _invoices_missing_their_number({SET_VALUES_KEY: []}) == []
    assert _invoices_missing_their_number({SET_VALUES_KEY: [None]}) == [
        "invoice #1 has no invoice number"]
