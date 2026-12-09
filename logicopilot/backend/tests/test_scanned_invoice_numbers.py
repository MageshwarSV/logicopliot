"""app/core/scanned_invoice_numbers.py: a scanned PDF (no text layer - OCR_ENGINE=pdftext) holding
several invoices is split by the invoice numbers read off its page images.

MAA/AI/37327/26-27 (production, 2026-12-09): six Vishay invoices, one a page, came by mail as one
scanned PDF with no text; nothing could be read to split it, and it was filed as ONE invoice. The
vision call is replaced here by a fake reader - synthetic data only."""
from app.core import doc_sets
from app.core.scanned_invoice_numbers import fill_scanned_page_texts


def _images(tmp_path, n):
    out = {}
    for p in range(1, n + 1):
        f = tmp_path / f"page_{p}.png"
        f.write_bytes(b"png")
        out[p] = f
    return out


def _reader(numbers):
    return lambda path: numbers[int(path.stem.split("_")[1])]


def test_six_scanned_invoices_one_a_page_become_six(tmp_path):
    blank = {p: "" for p in range(1, 7)}
    numbers = {1: "6819956710", 2: "6819963479", 3: "6819956700", 4: "6819953355", 5: "6819953336", 6: "6819953337"}
    texts = fill_scanned_page_texts("Invoice", blank, _images(tmp_path, 6), reader=_reader(numbers))
    assert texts[1] == "Invoice No: 6819956710"
    assert doc_sets.split_claim_pages_by_invoice_number("Invoice", texts, {}) == [[1], [2], [3], [4], [5], [6]]


def test_a_page_with_no_number_stays_with_the_invoice_before_it(tmp_path):
    blank = {p: "" for p in range(1, 5)}
    numbers = {1: "INV-1001", 2: None, 3: "INV-1002", 4: None}       # continuation / T&C pages
    texts = fill_scanned_page_texts("Invoice", blank, _images(tmp_path, 4), reader=_reader(numbers))
    assert doc_sets.split_claim_pages_by_invoice_number("Invoice", texts, {}) == [[1, 2], [3, 4]]


def test_a_misread_letter_does_not_cut_one_invoice_in_two(tmp_path):
    # One 4-page invoice "3144318 RI" read "3144318-B1" on pages 2 and 4: one invoice.
    blank = {p: "" for p in range(1, 5)}
    numbers = {1: "3144318 RI", 2: "3144318-B1", 3: "3144318 RI", 4: "3144318 B1"}
    assert fill_scanned_page_texts("Invoice", blank, _images(tmp_path, 4), reader=_reader(numbers)) is blank
    # Two 2-page invoices, the second once read with J for I: still two, not three.
    numbers = {1: "IV6122414A", 2: "IV6122414A", 3: "JV6122445A", 4: "IV6122445A"}
    texts = fill_scanned_page_texts("Invoice", blank, _images(tmp_path, 4), reader=_reader(numbers))
    assert doc_sets.split_claim_pages_by_invoice_number("Invoice", texts, {}) == [[1, 2], [3, 4]]


def test_left_alone_unless_every_page_is_blank_and_two_numbers_differ(tmp_path):
    images = _images(tmp_path, 3)
    calls = []

    def reader(path):
        calls.append(path)
        return "INV-1001"

    # A PDF with text is never sent to the vision model.
    with_text = {1: "Invoice No: 1", 2: "", 3: ""}
    assert fill_scanned_page_texts("Invoice", with_text, images, reader=reader) is with_text
    assert calls == []
    # One number on every page: one invoice, unchanged.
    blank = {1: "", 2: "", 3: ""}
    assert fill_scanned_page_texts("Invoice", blank, images, reader=reader) is blank
    # Not an invoice / packing list slot, or a single page.
    assert fill_scanned_page_texts("BL", blank, images, reader=reader) is blank
    assert fill_scanned_page_texts("Invoice", {1: ""}, images, reader=reader) == {1: ""}


def test_a_failed_read_keeps_the_document_whole(tmp_path):
    def reader(path):
        raise RuntimeError("vision call failed")

    blank = {1: "", 2: ""}
    assert fill_scanned_page_texts("Invoice", blank, _images(tmp_path, 2), reader=reader) is blank
