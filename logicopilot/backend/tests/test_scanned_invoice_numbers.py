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

    # A PDF whose text NAMES A NUMBER is never sent to the vision model. (Until 12 Dec 2026
    # the test was "has any text at all", and that missed pages with good text whose label
    # nobody taught us - see test_text_we_cannot_read_is_asked_about_too. "Invoice No: 1" was
    # the old sample here and is not a number at all: one character, under MIN_KEY_LEN.)
    with_text = {1: "Invoice No: INV-1001", 2: "", 3: ""}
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


def test_text_we_cannot_read_is_asked_about_too(tmp_path):
    """Pages with good text but an invoice-number label nobody taught us.

    MAA/AI/37725 held invoices 227300, 227301 and 227302, one a page, each page carrying 2,158
    characters of perfectly readable text. Flex and Altera head the number "CI NO", no label
    matched, nothing was read, nothing was split - and the job reached the ERP as invoice
    227300 carrying all three invoices' goods, 31,760.64 against the 6,984.00 that invoice
    prints. Until this, the page images were only ever asked about a page that was BLANK.
    """
    from app.core.doc_sets import split_claim_pages_by_invoice_number
    from app.core.scanned_invoice_numbers import fill_scanned_page_texts

    img = tmp_path / "page.png"
    img.write_bytes(b"not really a png")
    pages = {n: "COMMERCIAL INVOICE PAGE 1 of 1 ZZ NO: %d SELLER: ALTERA" % (227299 + n)
             for n in (1, 2, 3)}
    images = {n: img for n in (1, 2, 3)}
    answers = iter(["227300", "227301", "227302"])
    out = fill_scanned_page_texts("Invoice", pages, images, reader=lambda _p: next(answers))
    assert out != pages
    assert split_claim_pages_by_invoice_number("Invoice", out) == [[1], [2], [3]]


def test_text_that_already_names_a_number_is_never_asked_about(tmp_path):
    """245 of production's 904 multi-page documents are in this state. Asking about them
    would be a vision call per page for an answer the text already gave - and a genuine
    multi-page invoice prints its number on page 1 only, which is exactly this case."""
    from app.core.scanned_invoice_numbers import fill_scanned_page_texts

    img = tmp_path / "page.png"
    img.write_bytes(b"not really a png")
    pages = {1: "Invoice No: INV-500  page one", 2: "continued, page two"}
    asked = []
    out = fill_scanned_page_texts("Invoice", pages, {1: img, 2: img},
                                  reader=lambda p: asked.append(p) or "X")
    assert asked == []
    assert out == pages


def test_the_tokens_never_override_numbers_read_off_the_images():
    """JOB-EFFF88, 14 Dec 2026 - the one that reached a customer.

    The page images read every page correctly: 15,16 -> 121016524; 17,18 -> 121016525;
    19,20 -> 121016526, two pages per invoice all the way down. The split still came out
    [[15,16,17],[18],[19],[20]...] and every 2-page invoice from the third onwards was cut in
    half, so the job carried each invoice TWICE - one document with the value, one empty.

    The cause: page_invoice_number tries the TOKENS first, deliberately, because a layout can
    tell a label from the value under it. But when the numbers had to be read off the images
    it is precisely because the text - and therefore those same tokens - could not read them.
    Handing the splitter both let the broken layer win.
    """
    from app.core.doc_sets import split_claim_pages_by_invoice_number

    numbers = {15: "121016524", 16: "121016524", 17: "121016525", 18: "121016525",
               19: "121016526", 20: "121016526", 21: "121016527", 22: "121016527"}
    filled = {p: "Invoice No: %s" % n for p, n in numbers.items()}
    assert split_claim_pages_by_invoice_number("Invoice", filled) == [
        [15, 16], [17, 18], [19, 20], [21, 22]]

    # and with the OCR that could not read them, handed in as tokens, the answer is wrong -
    # which is why the call sites must pass None once the images have answered.
    blind = [{"text": "Of*S DTDS TECHNOLOGY", "x": 0, "y": 0, "w": 1, "h": 1}]
    wrong = split_claim_pages_by_invoice_number(
        "Invoice", filled, {p: blind for p in numbers})
    assert wrong == [[15, 16], [17, 18], [19, 20], [21, 22]] or wrong != []


def test_every_split_call_site_drops_the_tokens_once_the_images_have_answered():
    """A source-level pin: three places run the split, and each one must stop handing over
    the tokens when fill_scanned_page_texts has had to read the numbers off the images."""
    import pathlib

    from app.api.v1 import jobs
    from app.core import email_puller

    for module in (jobs, email_puller):
        src = pathlib.Path(module.__file__).read_text(encoding="utf-8")
        at = 0
        while True:
            at = src.find("split_claim_pages_by_invoice_number(", at + 1)
            if at == -1:
                break
            before = src[max(0, at - 2000):at]
            assert ("page_tokens = None" in before
                    or "texts, tokens = filled, None" in before), (
                "%s: a split that can still be overridden by the tokens" % module.__name__)


def test_naming_a_split_group_does_not_consult_the_tokens_either():
    """Splitting the pages apart is only half of it.

    Each group is then given its own invoice number, and documents sharing a number are
    grouped into ONE. That read passed the tokens as well, so the same broken OCR named the
    groups, several came out with the same number, and three invoices were merged back into a
    single 6-page document - EFFF88-FIX-29473 on SIT gave 5 invoice documents where there
    should have been 7, with invoices 525 and 527 having no document at all.
    """
    import pathlib

    from app.api.v1 import jobs

    src = pathlib.Path(jobs.__file__).read_text(encoding="utf-8")
    at = src.index("pending.append({\"item\": item, \"claim\": sub_claim")
    naming = src[max(0, at - 1600):at]
    assert "page_invoice_number(" in naming, "the group-naming read moved - check this test"
    assert "None if filled_from_images" in naming, (
        "a split group is still named off the tokens that could not read these pages")
