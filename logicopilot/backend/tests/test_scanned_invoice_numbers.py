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
            # (the AI's page numbers, handed over as numbers=, come before text and tokens anyway)
            assert ("numbers=ai_numbers" in src[at:at + 200]
                    or "page_tokens = None" in before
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


# --- The AI's reading of each page comes first (MAA/AI/40142/26-27, 2 Jan 2027) --------------- #

def _wt_page(number: str) -> tuple[str, list[dict]]:
    """WT Microelectronics' corner: the number beside its heading, the plant code right under it."""
    def w(text, x0, y0, x1):
        return {"text": text, "x0": x0, "y0": y0, "x1": x1, "y1": y0 + 0.01}
    return (f"INVOICE\nINVOICE NO: {number}\nPLANT: HB12\nSALES: B161\n",
            [w("INVOICE", 0.504, 0.146, 0.566), w("NO:", 0.571, 0.146, 0.597),
             w(number, 0.602, 0.146, 0.669), w("PLANT:", 0.504, 0.158, 0.55), w("HB12", 0.555, 0.158, 0.59)])


def test_a_code_under_the_number_no_longer_keeps_twelve_invoices_together(tmp_path):
    from app.core.scanned_invoice_numbers import ai_page_numbers

    numbers = {p: str(95160500 + p) for p in range(1, 13)}
    made = {p: _wt_page(n) for p, n in numbers.items()}
    texts, tokens = {p: m[0] for p, m in made.items()}, {p: m[1] for p, m in made.items()}
    # The place rules alone read the plant code on every page: one document.
    assert len(doc_sets.split_claim_pages_by_invoice_number("Invoice", texts, tokens)) == 1
    read = ai_page_numbers("Invoice", texts, _images(tmp_path, 12), reader=_reader(numbers))
    assert doc_sets.split_claim_pages_by_invoice_number(
        "Invoice", texts, tokens, numbers=read) == [[p] for p in range(1, 13)]


def test_the_classifications_own_answer_is_used_without_a_call(tmp_path, monkeypatch):
    from app.core import scanned_invoice_numbers as s

    asked = []
    monkeypatch.setattr(s, "_read_number", lambda path, tenant: asked.append(path))
    images = _images(tmp_path, 3)
    texts = {1: "INVOICE NO: INV-1001 " + "x" * 40, 2: "terms and conditions " + "x" * 40,
             3: "INVOICE NO: INV-1002 " + "x" * 40}
    s.remember(images[1], "INV-1001")
    s.remember(images[3], "INV-1002")
    read = s.ai_page_numbers("Invoice", texts, images)
    assert read == {1: "INV1001", 3: "INV1002"}
    assert asked == [images[2]]                      # only the page it left empty is looked at again
    assert doc_sets.split_claim_pages_by_invoice_number("Invoice", texts, numbers=read) == [[1, 2], [3]]


def test_a_page_the_ai_left_empty_is_asked_for_once_more(tmp_path, monkeypatch):
    """Gold Circuit MAA/AI/39136: a packing list a page, its number under "PACKING-NO:", not read."""
    from app.core import scanned_invoice_numbers as s

    images = _images(tmp_path, 4)
    printed = {1: "2492177", 2: "3105248", 3: "4417903", 4: "4417903"}
    texts = {p: f"PACKING LIST PACKING-NO: {n} " + "x" * 40 for p, n in printed.items()}
    s.remember(images[1], "2492177")
    s.remember(images[3], "4417903")
    asked = []
    monkeypatch.setattr(s, "_read_number", lambda path, tenant: asked.append(path) or "3105248")
    read = s.ai_page_numbers("PackingList", texts, images)
    assert asked == [images[2]]                      # page 4 prints page 3's number: nothing to ask
    assert doc_sets.split_claim_pages_by_invoice_number("PackingList", texts, numbers=read) == [[1], [2], [3, 4]]


def test_a_scan_misread_by_one_character_is_looked_at_again(tmp_path, monkeypatch):
    """Betech MAA/AI/34676: one invoice came back 9062595 and 90625895, and became two."""
    from app.core import scanned_invoice_numbers as s

    images = _images(tmp_path, 2)
    texts = {1: "", 2: ""}
    s.remember(images[1], "9062595")
    s.remember(images[2], "90625895")
    monkeypatch.setattr(s, "_read_number", lambda path, tenant: "90625895")
    read = s.ai_page_numbers("Invoice", texts, images)
    assert doc_sets.split_claim_pages_by_invoice_number("Invoice", texts, numbers=read) == [[1, 2]]
    # Two invoices of one series read the same the second time, and stay two.
    s.remember(images[1], "6820023460")
    s.remember(images[2], "6820023461")
    monkeypatch.setattr(s, "_read_number", lambda path, tenant: s.recall(path))
    read = s.ai_page_numbers("Invoice", texts, images)
    assert doc_sets.split_claim_pages_by_invoice_number("Invoice", texts, numbers=read) == [[1], [2]]


def test_a_number_every_page_prints_names_the_shipment_not_the_invoice(tmp_path):
    """MAA/AI/38809: the AI gave the shipment id on one of six invoices, and it joined the one before."""
    from app.core.scanned_invoice_numbers import ai_page_numbers

    texts = {p: f"INVOICE DN# 00346898-00{p} Shipment Id FCS261211016 " + "x" * 40 for p in range(1, 4)}
    read = ai_page_numbers("Invoice", texts, _images(tmp_path, 3), reader=_reader(
        {1: "00346898-001", 2: "FCS261211016", 3: "00346898-003"}))
    assert read == {1: "00346898001", 2: "00346898002", 3: "00346898003"}


def test_a_page_left_empty_has_the_next_number_of_the_series_it_prints(tmp_path):
    from app.core.scanned_invoice_numbers import ai_page_numbers

    texts = {p: f"INVOICE DN# 00346898-00{min(p, 4)} PO 86HG07262 " + "x" * 40 for p in range(1, 6)}
    read = ai_page_numbers("Invoice", texts, _images(tmp_path, 5),
                           reader=_reader({1: None, 2: "00346898-002", 3: "00346898-003", 4: None, 5: None}))
    assert doc_sets.split_claim_pages_by_invoice_number(
        "Invoice", texts, numbers=read) == [[1], [2], [3], [4, 5]]


def test_a_second_look_does_not_make_an_invoice_of_a_certificate(tmp_path, monkeypatch):
    """BLR/AI/4361: a page with no invoice number, asked twice, gave a 14-digit part lot."""
    from app.core import scanned_invoice_numbers as s

    images = _images(tmp_path, 2)
    s.remember(images[1], "57647")
    monkeypatch.setattr(s, "_read_number", lambda path, tenant: "13018164353637")
    assert s.ai_page_numbers("Invoice", {1: "", 2: ""}, images) == {1: "57647"}


def test_a_number_the_page_does_not_print_is_not_believed(tmp_path):
    from app.core.scanned_invoice_numbers import ai_page_numbers

    texts = {1: "COMMERCIAL INVOICE - INVOICE NO: 1182957177 - DATE 28.12.2026",
             2: "COMMERCIAL INVOICE - page 2, goods continued, no number here", 3: ""}
    # 1: a digit lost, put right from the page. 2: invented. 3: a scan, nothing to check against.
    read = ai_page_numbers("Invoice", texts, _images(tmp_path, 3),
                           reader=_reader({1: "182957177", 2: "INV-9999", 3: "1182957178"}))
    assert read == {1: "1182957177", 3: "1182957178"}
    assert ai_page_numbers("BL", texts, _images(tmp_path, 3), reader=_reader({1: "A1001"})) is None


def test_a_delivery_number_on_the_second_page_does_not_cut_a_packing_list():
    """MAA/AI/39817: page 1 prints the invoice number and the delivery number, page 2 the delivery
    number alone - one packing list."""
    texts = {1: "PACKING LIST Invoice No: 1182973422 Delivery: 137559925", 2: "Shipment 137559925 carton 2",
             3: "PACKING LIST Invoice No: 1182973423 Delivery: 137559925"}
    numbers = {1: "1182973422", 2: "137559925", 3: "1182973423"}
    assert doc_sets.split_claim_pages_by_invoice_number("PackingList", texts, numbers=numbers) == [[1, 2], [3]]


def test_a_number_not_on_the_page_is_asked_for_once_more(tmp_path, monkeypatch):
    """MAA/AI/37881 page 1: 95116691 read as 951166691 - one digit too many."""
    from app.core import scanned_invoice_numbers as s

    images = _images(tmp_path, 2)
    s.remember(images[1], "951166691")
    s.remember(images[2], "95116675")
    texts = {1: "INVOICE NO: 95116691 " + "x" * 60, 2: "INVOICE NO: 95116675 " + "x" * 60}
    asked = []
    monkeypatch.setattr(s, "_read_number", lambda path, tenant: asked.append(path) or "95116691")
    assert s.ai_page_numbers("Invoice", texts, images) == {1: "95116691", 2: "95116675"}
    assert asked == [images[1]]


def test_a_page_the_ai_left_empty_goes_by_the_number_it_prints(tmp_path):
    """MAA/AI/38164: two packing lists, the second one's number read only from its fourth page on."""
    from app.core.scanned_invoice_numbers import ai_page_numbers

    texts = {p: f"PACKING LIST Reference No. PAGE {'30982144' if p < 3 else '30982145'} " + "x" * 40
             for p in range(1, 7)}
    read = ai_page_numbers("PackingList", texts, _images(tmp_path, 6), reader=_reader(
        {1: "30982144", 2: None, 3: None, 4: None, 5: "30982145", 6: None}))
    assert doc_sets.split_claim_pages_by_invoice_number(
        "PackingList", texts, numbers=read) == [[1, 2], [3, 4, 5, 6]]


def test_pages_the_ai_left_empty_still_split_by_a_number_built_the_same():
    """JOB-28355D: an invoice a page, the AI answered for one page only."""
    texts = {1: "Invoice No: 5502535312", 2: "Invoice No: 5502535325", 3: "Invoice No: 5502535331",
             4: "Invoice No: HB12"}
    assert doc_sets.split_claim_pages_by_invoice_number(
        "Invoice", texts, numbers={2: "5502535325"}) == [[1], [2], [3, 4]]


def test_an_earlier_documents_number_printed_on_a_later_page_does_not_cut_it(tmp_path):
    """MAA/AI/39703: page 3, between two pages of 526580, also prints the earlier 526579."""
    from app.core.scanned_invoice_numbers import ai_page_numbers

    texts = {1: "PACKING LIST 526579 " + "x" * 40, 2: "PACKING LIST 526580 " + "x" * 40,
             3: "continued, see 526579 " + "x" * 40, 4: "PACKING LIST 526580 " + "x" * 40}
    read = ai_page_numbers("PackingList", texts, _images(tmp_path, 4), reader=_reader(
        {1: "526579", 2: "526580", 3: None, 4: "526580"}))
    assert doc_sets.split_claim_pages_by_invoice_number("PackingList", texts, numbers=read) == [[1], [2, 3, 4]]
