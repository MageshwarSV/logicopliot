"""One invoice must not be cut in two by numbers that are not its invoice number, and a packing
list's first page must not also become an invoice.

Production JOB-639C32 (Sea Export, an Indian export invoice, 2026-12-04): one 5-page invoice
landed as THREE invoice documents.
  - Page 1 prints "Invoice No :  <number>" with "ACK No : <e-invoice ack>" two rows under it.
    The two-word rule looked UNDER the label first and took the ACK number.
  - Pages 2-5 print no invoice number; under their title "EXPORT INVOICE" runs the line
    "... ARN No.<letter of undertaking no> ...". The one-word rule took the ARN number.
  The two numbers differed, so the splitter cut after page 1.
  - The packing list's page 1 repeats the invoice header, carried the Invoice keyword signature
    and was placed as an extra invoice.

The fix is deliberately narrow: a number printed straight after ANOTHER identifier's label (ACK,
ARN, IRN, LUT, GSTIN, PAN, IEC, EORI) is never an invoice number. Checked on 1,710 real
invoice/packing-list pages: only 12 read differently, all to their real number. A broader rule
(titles never labels, right before below) changed 137 - Avnet, Masimo and others print their
real number right under "Tax Invoice" / "COMMERCIAL INVOICE".

The layouts below are made up, shaped like those pages (no real customer data).
"""
from app.core.classifier_common import headed_packing_list_only
from app.core.doc_sets import invoice_number_from_tokens, split_claim_pages_by_invoice_number


def _tok(text, x0, y0, w=0.05, h=0.008):
    return {"text": text, "x0": x0, "y0": y0, "x1": x0 + w, "y1": y0 + h}


def _title(y=0.02):
    return [_tok("EXPORT", 0.40, y, 0.10, 0.014), _tok("INVOICE", 0.51, y, 0.10, 0.014),
            # the letter-of-undertaking line under the title, on every page
            _tok("undertaking", 0.38, y + 0.02, 0.07), _tok("ARN", 0.45, y + 0.02, 0.03),
            _tok("No.AD1234567890123", 0.485, y + 0.02, 0.13), _tok("Dated", 0.62, y + 0.02, 0.03)]


def _header_page(number="77001234"):
    """Page 1: the title, then an inline label/value block - label, colon, value far right -
    with other labels' rows under it."""
    return _title() + [
        _tok("Invoice", 0.450, 0.072, 0.043), _tok("No", 0.497, 0.072, 0.017), _tok(":", 0.517, 0.072, 0.005),
        _tok(number, 0.656, 0.072, 0.055),
        _tok("Invoice", 0.450, 0.087, 0.043), _tok("Date", 0.498, 0.087, 0.027), _tok(":", 0.529, 0.087, 0.005),
        _tok("27/11/2026", 0.660, 0.087, 0.062),
        _tok("IRN", 0.450, 0.100, 0.020), _tok("No", 0.476, 0.100, 0.017), _tok(":", 0.496, 0.100, 0.005),
        _tok("6b4e0875" * 8, 0.509, 0.100, 0.40),
        _tok("ACK", 0.451, 0.117, 0.027), _tok("No", 0.482, 0.117, 0.018), _tok(":", 0.503, 0.117, 0.005),
        _tok("998877665544332", 0.528, 0.115, 0.095),
    ]


def _continuation_page():
    """Pages 2-5: the title and the item table - no invoice number printed anywhere."""
    return _title() + [_tok("Qty", 0.20, 0.06), _tok("35", 0.20, 0.08), _tok("NOS", 0.25, 0.08)]


# ---- another identifier's number is never the invoice number --------------------------------

def test_the_ack_number_under_the_label_is_skipped_and_the_real_number_read():
    assert invoice_number_from_tokens("Invoice", _header_page()) == "77001234"


def test_the_arn_number_under_the_title_is_not_an_invoice_number():
    assert invoice_number_from_tokens("Invoice", _continuation_page()) is None


def test_other_identifier_labels_are_skipped_too():
    for label in ("GSTIN", "PAN", "IEC", "EORI", "LUT", "IRN"):
        page = [_tok("Invoice", 0.10, 0.10), _tok("No", 0.16, 0.10),
                _tok(label, 0.10, 0.115, 0.04), _tok(":", 0.145, 0.115, 0.005), _tok("29AABCA2140B1ZE", 0.155, 0.115, 0.10)]
        assert invoice_number_from_tokens("Invoice", page) is None, label


# ---- what must keep reading exactly as before ------------------------------------------------

def test_a_number_under_the_title_is_still_read():
    """Avnet prints "Tax Invoice" with its number right under it, one invoice per page, and a
    multi-invoice PDF is split on exactly that number (MAA/AI/36162: 26 invoices)."""
    page = [_tok("Tax", 0.62, 0.05, 0.04), _tok("Invoice", 0.665, 0.05, 0.06),
            _tok("1182947147", 0.62, 0.065, 0.09), _tok("Invoice", 0.62, 0.08, 0.05), _tok("Date", 0.675, 0.08, 0.03)]
    assert invoice_number_from_tokens("Invoice", page) == "1182947147"


def test_a_header_band_still_reads_the_value_under_its_label():
    """JOB-1130B4: labels in one band, values on the row below."""
    page = [_tok("Invoice", 0.02, 0.167), _tok("No:", 0.07, 0.167, 0.03),
            _tok("Invoice", 0.20, 0.167), _tok("Date:", 0.25, 0.167, 0.03),
            _tok("8667395", 0.02, 0.182), _tok("23-SEP-2026", 0.20, 0.182)]
    assert invoice_number_from_tokens("Invoice", page) == "8667395"


def test_a_one_word_label_is_still_read():
    """Allison (JOB-41EF33): "Invoice  94286287"."""
    page = [_tok("COMMERCIAL", 0.05, 0.04), _tok("INVOICE", 0.14, 0.04), _tok("AND", 0.22, 0.04),
            _tok("PACKING", 0.27, 0.04), _tok("LIST", 0.35, 0.04),
            _tok("Invoice", 0.60, 0.12), _tok("94286287", 0.72, 0.12)]
    assert invoice_number_from_tokens("Invoice", page) == "94286287"


# ---- so the one invoice stays one ----------------------------------------------------------

def test_one_five_page_invoice_is_not_cut_in_two():
    pages = {n: "" for n in range(1, 6)}
    tokens = {1: _header_page(), **{n: _continuation_page() for n in range(2, 6)}}
    assert split_claim_pages_by_invoice_number("Invoice", pages, tokens) == [[1, 2, 3, 4, 5]]


def test_two_invoices_in_one_file_are_still_split():
    pages = {n: "" for n in range(1, 5)}
    tokens = {1: _header_page("77001234"), 2: _continuation_page(),
              3: _header_page("77001299"), 4: _continuation_page()}
    assert split_claim_pages_by_invoice_number("Invoice", pages, tokens) == [[1, 2], [3, 4]]


# ---- a page headed PACKING LIST is not also an invoice ---------------------------------------

def test_a_packing_list_heading():
    assert headed_packing_list_only("PACKING LIST\nSupply meant for export ...\nInvoice No : 1")
    assert headed_packing_list_only("ACME TRADING LTD\nPACKING LIST\n...")


def test_a_combined_or_invoice_heading_is_not_packing_list_only():
    assert not headed_packing_list_only("COMMERCIAL INVOICE CUM PACKING LIST\n...")
    assert not headed_packing_list_only("INVOICE / PACKING LIST\n...")
    assert not headed_packing_list_only("EXPORT INVOICE\nPacking list attached")
    assert not headed_packing_list_only("")
    assert not headed_packing_list_only(None)


_HEADER_WORDS = ("Supply meant for Export\nInvoice No : 77001234\nInvoice Date : 27/11/2026\n"
                 "Total Invoice Value USD 182535\nHSN 90330000\nNet Weight 4171\nGross Weight 4790\n"
                 "No. of Packages 27\n")


def test_every_classifier_keeps_a_packing_list_page_a_packing_list():
    import importlib

    cands = [{"key": "inv", "name": "INVOICE", "doc_type": "Invoice"},
             {"key": "pl", "name": "Packing List", "doc_type": "PackingList"}]
    for mode in ("air_import", "air_export", "sea_import", "sea_export"):
        mod = importlib.import_module(f"app.core.classifier_{mode}")
        assert mod._page_signature_keys("PACKING LIST\n" + _HEADER_WORDS, cands) == ["pl"], mode
        # the same words headed as a combined document still give both
        both = mod._page_signature_keys("COMMERCIAL INVOICE CUM PACKING LIST\n" + _HEADER_WORDS, cands)
        assert set(both) == {"inv", "pl"}, mode
