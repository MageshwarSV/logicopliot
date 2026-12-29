"""app/core/doc_sets.py: pairing each invoice with its own packing list (and everything else
that carries a matching invoice number) by what's printed on the documents, not upload order.

No dedicated test file existed for this module before - added while root-causing a real bug:
a single-invoice job's own Invoice and Packing List got split into two FAKE sets because their
own "Invoice No"-captioned fields read two different strings, even though there was only ever
one file in each slot and so nothing to actually pair."""
from app.core.doc_sets import (
    assign_sets, describe_sets, extract_invoice_number_from_text, normalise_key, pairing_key,
    same_number,
)


def _file(fid, tid, file_index=0, key=None, name=None):
    return {"id": fid, "template_document_id": tid, "file_index": file_index, "key": key,
            "name": name or fid}


# ---- the bug this was found fixing --------------------------------------------------------

def test_one_file_per_slot_is_one_set_even_when_their_own_keys_disagree():
    """The exact live scenario: a single Invoice and a single Packing List, whose own
    'Invoice No' fields read two different strings. There is only one file in each slot, so
    there is nothing to pair - both must land in set 1, not be split into two fake sets."""
    files = [
        _file("inv1", "invoice-doc", key="ITI0626000011"),
        _file("pl1", "packing-list-doc", key="A54901"),
    ]
    assert assign_sets(files) == {"inv1": 1, "pl1": 1}


def test_one_file_per_slot_is_one_set_across_four_document_types_with_mixed_keys():
    files = [
        _file("bl1", "bl-doc", key=None),  # a Bill of Lading carries no invoice number
        _file("inv1", "invoice-doc", key="ITI0626000011"),
        _file("pl1", "packing-list-doc", key="A54901"),
        _file("fc1", "fright-cert-doc", key=None),
    ]
    assert assign_sets(files) == {"bl1": 1, "inv1": 1, "pl1": 1, "fc1": 1}


# ---- existing behavior this must not have disturbed ----------------------------------------

def test_no_keys_at_all_and_one_file_per_slot_is_still_one_set():
    files = [_file("inv1", "invoice-doc", key=None), _file("pl1", "packing-list-doc", key=None)]
    assert assign_sets(files) == {"inv1": 1, "pl1": 1}


def test_no_keys_at_all_and_multiple_invoices_still_get_distinct_sets():
    """Was `{"inv1": None, "inv2": None, "pl1": None}` - genuinely wrong: two SEPARATE invoice
    files, each uploaded on its own, collapsed onto the SAME set=None just because neither
    one's own invoice number could be read. Every per-row field (CTH, container type, ...) for
    one of them then silently lost its slot to the other, since both were "row 1 of set None".
    A file in the primary (invoice) slot is never "the whole job" the way a lone Bill of
    Lading can be, so it always gets its own set - packing-list-doc here (one file, not the
    primary slot) correctly stays unpaired, since there is genuinely no way to tell which
    invoice it belongs to."""
    files = [
        _file("inv1", "invoice-doc", 0, key=None),
        _file("inv2", "invoice-doc", 1, key=None),
        _file("pl1", "packing-list-doc", 0, key=None),
    ]
    sets = assign_sets(files)
    assert sorted(v for v in (sets["inv1"], sets["inv2"])) == [1, 2]
    assert sets["pl1"] is None


def test_an_unkeyed_invoice_among_keyed_ones_gets_its_own_set_not_none():
    # Same bug, partially keyed: the real job this was found on had 3 invoices uploaded, only
    # the first one's own invoice number read cleanly.
    files = [
        _file("inv1", "invoice-doc", 0, key="E26000505"),
        _file("inv2", "invoice-doc", 1, key=None),
        _file("inv3", "invoice-doc", 2, key=None),
        _file("pl1", "packing-list-doc", 0, key=None),
    ]
    sets = assign_sets(files)
    assert sets["inv1"] == 1
    assert sets["inv2"] is not None and sets["inv2"] != 1
    assert sets["inv3"] is not None and sets["inv3"] != 1
    assert sets["inv2"] != sets["inv3"]
    assert sets["pl1"] is None


def test_an_ambiguous_invoice_still_gets_its_own_set_not_none():
    # inv3's key is a short-form suffix of BOTH inv1's and inv2's own numbers - genuinely
    # ambiguous which it pairs with, but it is still its OWN invoice file and must not
    # collide with either of the other two.
    files = [
        _file("inv1", "invoice-doc", 0, key="E26000505"),
        _file("inv2", "invoice-doc", 1, key="F99000505"),
        _file("inv3", "invoice-doc", 2, key="505"),
    ]
    sets = assign_sets(files)
    assert sets["inv1"] == 1
    assert sets["inv2"] == 2
    assert sets["inv3"] not in (None, 1, 2)


def test_multiple_invoices_pair_with_their_own_packing_list_by_matching_number():
    files = [
        _file("inv1", "invoice-doc", 0, key="E26000505"),
        _file("inv2", "invoice-doc", 1, key="E26000507"),
        _file("pl1", "packing-list-doc", 0, key="E26000507"),
        _file("pl2", "packing-list-doc", 1, key="E26000505"),
    ]
    sets = assign_sets(files)
    assert sets["inv1"] == sets["pl2"]  # E26000505
    assert sets["inv2"] == sets["pl1"]  # E26000507
    assert sets["inv1"] != sets["inv2"]


def test_a_short_form_number_matches_its_full_form():
    # A packing list often prints "INV NO: 505" where the invoice says "E26000505".
    files = [
        _file("inv1", "invoice-doc", key="E26000505"),
        _file("pl1", "packing-list-doc", key="505"),
    ]
    sets = assign_sets(files)
    assert sets["inv1"] == sets["pl1"]


def test_a_distinctive_number_matching_no_invoice_still_gets_its_own_set():
    """An extra packing list with no invoice of its own is a real situation, not noise - it
    gets a new set number rather than being silently dropped (see assign_sets' own docstring)."""
    files = [
        _file("inv1", "invoice-doc", 0, key="E26000505"),
        _file("inv2", "invoice-doc", 1, key="E26000507"),
        _file("pl1", "packing-list-doc", 0, key="E26000507"),
        _file("pl2", "packing-list-doc", 1, key="ZZZ999"),  # matches neither invoice
    ]
    sets = assign_sets(files)
    assert sets["inv2"] == sets["pl1"]
    assert sets["pl2"] not in (None, sets["inv1"], sets["inv2"])


def test_an_ambiguous_key_matching_two_numbers_is_left_unpaired():
    # Two full invoice numbers that happen to share a "505" suffix - a packing list keyed on
    # just "505" fits either one, so it must be left unpaired rather than guessed.
    files = [
        _file("inv1", "invoice-doc", 0, key="E26000505"),
        _file("inv2", "invoice-doc", 1, key="F99000505"),
        _file("pl1", "packing-list-doc", key="505"),
    ]
    sets = assign_sets(files)
    assert sets["pl1"] is None


def test_a_whole_job_document_with_no_key_stays_unpaired_among_multiple_invoices():
    files = [
        _file("bl1", "bl-doc", key=None),
        _file("inv1", "invoice-doc", 0, key="E26000505"),
        _file("inv2", "invoice-doc", 1, key="E26000507"),
        _file("pl1", "packing-list-doc", 0, key="E26000507"),
        _file("pl2", "packing-list-doc", 1, key="E26000505"),
    ]
    sets = assign_sets(files)
    assert sets["bl1"] is None
    assert sets["inv1"] != sets["inv2"]


# ---- pairing_key / normalise_key -------------------------------------------------------------

def test_pairing_key_finds_the_best_evidence_label():
    assert pairing_key({"Commercial Invoice No": "E26000505", "PO Number": "PO123"}) == "E26000505"


def test_pairing_key_rejects_a_key_shorter_than_the_minimum():
    assert pairing_key({"Invoice No": "12"}) is None


def test_pairing_key_none_when_nothing_matches_an_invoice_label():
    assert pairing_key({"Container No": "MSCU1234567"}) is None


def test_normalise_key_strips_punctuation_and_case():
    assert normalise_key("E26/000505") == normalise_key("e26-000505") == "E26000505"


def test_describe_sets_reports_a_whole_job_document_separately():
    files = [_file("bl1", "bl-doc", key=None), _file("inv1", "invoice-doc", key="E26000505")]
    sets = {"bl1": None, "inv1": 1}
    lines = describe_sets(files, sets)
    assert any("whole job" in line for line in lines)
    assert any("set 1" in line for line in lines)


# ---- extract_invoice_number_from_text (Smart Upload's own grouping/splitting pass) ---------

def test_extract_invoice_number_reads_it_straight_off_raw_page_text():
    text = "COMMERCIAL INVOICE\nInvoice No: INV-0505\nSupplier: Acme Corp"
    assert extract_invoice_number_from_text("Invoice", text) == "INV0505"


def test_extract_invoice_number_works_for_packing_list_too():
    # A packing list names the invoice it belongs to, not a packing-list number of its own -
    # same pattern as Invoice, deliberately.
    text = "PACKING LIST\nInvoice No: INV-0505\n3 cartons"
    assert extract_invoice_number_from_text("PackingList", text) == "INV0505"


def test_extract_invoice_number_none_when_doc_type_not_groupable():
    text = "BILL OF LADING\nInvoice No: INV-0505"
    assert extract_invoice_number_from_text("BL", text) is None


def test_extract_invoice_number_none_when_nothing_matches():
    assert extract_invoice_number_from_text("Invoice", "no reference printed anywhere here") is None


def test_extract_invoice_number_none_for_too_short_a_number():
    assert extract_invoice_number_from_text("Invoice", "Invoice No: 12") is None


def test_same_number_matches_short_form_against_full_form():
    assert same_number(normalise_key("0505"), normalise_key("INV-000505"))


def test_same_number_rejects_unrelated_numbers():
    assert not same_number(normalise_key("INV-0505"), normalise_key("INV-0777"))


# ---- MAA/AI/37188/26-27 (production, 2026-12-09) -------------------------------------------

def test_pairing_key_never_takes_the_invoice_date_or_value_for_the_number():
    """Neither invoice's "Invoice No" was read; the looser pass took "Invoice Date" instead, so
    two invoices dated the same day got the same key and were merged into one set."""
    assert pairing_key({"Invoice No": None, "Invoice Date": "03-Dec-2026", "Product Value": "1161.92"}) is None
    assert pairing_key({"Invoice Value": "1161.92", "Invoice Currency": "USD"}) is None
    # A label that also says it holds the number still counts.
    assert pairing_key({"Invoice No / Date": "INV123 / 03-Dec-2026"}) == "INV12303DEC2026"
    assert pairing_key({"Supplier Invoice No": "SN20261201-076"}) == "SN20261201076"


def test_two_unnumbered_invoices_cut_from_one_pdf_get_two_sets():
    def f(fid, tid, idx, doc_type, values):
        return {"id": fid, "template_document_id": tid, "file_index": idx, "name": "8457851146.pdf",
                "doc_type": doc_type, "key": pairing_key(values)}
    files = [
        f("awb", "awb-doc", 0, "BL", {}),
        f("inv0", "invoice-doc", 0, "Invoice", {"Invoice No": None, "Invoice Date": "03-Dec-2026"}),
        f("inv1", "invoice-doc", 1, "Invoice", {"Invoice No": None, "Invoice Date": "03-Dec-2026"}),
        f("pl0", "packing-list-doc", 0, "PackingList", {"Invoice No": None}),
        f("pl1", "packing-list-doc", 1, "PackingList", {"Invoice No": None}),
    ]
    # The packing lists print no invoice number and, in this PDF, come in the opposite order to
    # the invoices - so nothing ties either to one invoice and both stay whole-job.
    assert assign_sets(files) == {"awb": None, "inv0": 1, "inv1": 2, "pl0": None, "pl1": None}


def test_ci_no_is_an_invoice_number():
    """An Altera / Flex commercial invoice heads its number "CI NO", and on those pages that
    is the only thing saying which invoice it is.

    MAA/AI/37725 arrived as one three-page attachment holding invoices 227300, 227301 and
    227302. Nothing read the number, so the splitter saw no boundary, all three became ONE
    invoice - header off page 1, line items off all three - and the ERP was filed with invoice
    227300 carrying 31,760.64 of goods against the 6,984.00 it prints for itself. The customer
    found it.
    """
    from app.core.doc_sets import page_invoice_number, split_claim_pages_by_invoice_number

    pages = {n: "COMMERCIAL INVOICE PAGE 1 of 1 CI NO: %d CI DATE: 08-12-2026 SELLER: ALTERA"
                % (227299 + n) for n in (1, 2, 3)}
    assert page_invoice_number("Invoice", pages[1]) == "227300"
    assert page_invoice_number("Invoice", pages[2]) == "227301"
    assert split_claim_pages_by_invoice_number("Invoice", pages) == [[1], [2], [3]]


def test_ci_no_never_beats_a_real_invoice_no():
    """Tried AFTER the ordinary label, so a page printing both is unchanged."""
    from app.core.doc_sets import page_invoice_number

    assert page_invoice_number("Invoice", "Invoice No: INV-9981  CI NO: 227300") == "INV9981"


def test_ci_no_does_not_split_what_it_should_not():
    from app.core.doc_sets import page_invoice_number, split_claim_pages_by_invoice_number

    # the same invoice across two pages stays one document
    assert split_claim_pages_by_invoice_number(
        "Invoice", {1: "CI NO: 227300", 2: "CI NO: 227300"}) == [[1, 2]]
    # a page with no number of its own joins the invoice before it, never starts a new one
    assert split_claim_pages_by_invoice_number(
        "Invoice", {1: "CI NO: 227300", 2: "continued", 3: "CI NO: 227301"}) == [[1, 2], [3]]
    # and "CI" on its own invents nothing
    assert page_invoice_number("Invoice", "CI NO:") is None
    assert page_invoice_number("Invoice", "PACKING LIST CARTON 1 OF 3") is None


# ------------------------------------- one invoice, read two ways by the same AI

def test_one_confusable_character_is_still_the_same_invoice():
    """JOB-16C78F (production, 14 Dec 2026): one invoice, SJPE/26-27/136, printed on all four
    of its pages. It arrived as three pieces; the AI read SJP/E/26-27/136, SJPE/26-27/136 and
    SIPE/26-27/136. Punctuation was already forgiven so the first two paired, but the I-for-J
    made the third a second invoice, carrying a page subtotal of 78,643.48 as its total."""
    from app.core.doc_sets import normalise_key, same_number

    a, b, c = (normalise_key("SJP/E/26-27/136"), normalise_key("SJPE/26-27/136"),
               normalise_key("SIPE/26-27/136"))
    assert a == b == "SJPE2627136"          # punctuation, as before
    assert same_number(b, c)                # and now the J read as an I
    assert same_number(c, a)


def test_a_different_invoice_is_never_merged_by_this():
    """The whole danger of forgiving a character. Two invoices one apart in a RUN are not a
    misreading, and merging them folds one's product lines onto the other's in the ERP -
    MAA/AI/37967 carried 121016527 and 121016524 as separate invoices on one job."""
    from app.core.doc_sets import same_number

    assert not same_number("121016527", "121016524")
    assert not same_number("E26000505", "E26000506")
    assert not same_number("SJPE2627136", "SJPE2627137")
    # two characters apart is not a misreading either
    assert not same_number("SIPE2627136", "SJPE2627137")
    # and a short key is left alone: one character is most of it
    assert not same_number("I234", "J234")


def test_a_series_letter_on_the_end_is_never_forgiven():
    """Suppliers number one shipment's invoices as a series. MAA/AI/37997 carries
    RAP-E-NOL26063-A, -B, -C and -D - one invoice per letter - and across 120 days of
    production 960 pairs of invoices on a single job differ in nothing but that last
    character. Forgiving it there would merge two real invoices in the ERP."""
    from app.core.doc_sets import same_number

    assert not same_number("RAPENOL26063C", "RAPENOL26063G")   # C/G, but it is the suffix
    assert not same_number("RAPENOL26063D", "RAPENOL26063O")   # D/O, likewise
    assert not same_number("RAPENOL26063B", "RAPENOL260638")   # B/8, likewise
    # the misread that started this is INSIDE the number, not on the end
    assert same_number("SIPE2627136", "SJPE2627136")


def test_one_misread_page_no_longer_splits_an_invoice_in_two():
    """The same forgiveness where the pages are split apart, so a single bad page does not
    start a phantom second invoice halfway through one document."""
    from app.core.doc_sets import split_claim_pages_by_invoice_number

    pages = {1: "Invoice No: SJPE2627136", 2: "Invoice No: SIPE2627136",
             3: "Invoice No: SJPE2627136"}
    assert split_claim_pages_by_invoice_number("Invoice", pages) == [[1, 2, 3]]
    # a genuinely different number still splits
    pages = {1: "Invoice No: SJPE2627136", 2: "Invoice No: SJPE2627999"}
    assert split_claim_pages_by_invoice_number("Invoice", pages) == [[1], [2]]


def test_a_date_is_never_read_as_the_invoice_number():
    """MAA/AI/37997 invoice 4 held three different invoices - RAP-E-NOL26063-D, -E and -F -
    as one document. This supplier prints "180 DAYS NET FROM INVOICE RECEIPT DATE" in its
    payment terms; the layout reader found the word INVOICE in that sentence, took it for the
    label, and answered with the date - the same value on all three pages, so the splitter
    saw one unchanging number and never drew a boundary."""
    from app.core.doc_sets import _is_a_date_not_a_number

    assert _is_a_date_not_a_number("DATEDEC112026")
    assert _is_a_date_not_a_number("INVOICEDATE")
    assert _is_a_date_not_a_number("DEC112026")
    # real invoice numbers are untouched
    assert not _is_a_date_not_a_number("RAPENOL26063D")
    assert not _is_a_date_not_a_number("SJPE2627136")
    assert not _is_a_date_not_a_number("E26000505")
    assert not _is_a_date_not_a_number("INV9981")


def test_three_invoices_on_three_pages_are_split_when_the_text_can_read_them():
    """With the date gone, the three pages answer D, E and F and become three documents."""
    from app.core.doc_sets import split_claim_pages_by_invoice_number

    pages = {1: "Invoice No: RAP-E-NOL26063-D", 2: "Invoice No: RAP-E-NOL26063-E",
             3: "Invoice No: RAP-E-NOL26063-F"}
    assert split_claim_pages_by_invoice_number("Invoice", pages) == [[1], [2], [3]]


# ------------------------------- correcting the number against what the page prints

def test_a_misread_number_is_corrected_from_the_page():
    """JOB-876A95 (production, 14 Dec 2026): the model answered S26110001 for a page printing
    S261L0001 - an L taken for a 1. JOB-16C78F: SIPE/26-27/136 for SJPE/26-27/136."""
    from app.core.doc_sets import corrected_invoice_number as fix

    page = "COMMERCIAL INVOICE   Invoice No: S261L0001   Date: 11-Nov-2026"
    assert fix("S26110001", page) == "S261L0001"
    page4 = ("PAGE 2 OF 4 Exporter: Invoice No. & Date SRI JAYA PRABHA EXPORTS "
             "SJPE/26-27/136 DT.09.12.2026")
    assert fix("SIPE/26-27/136", page4) == "SJPE/26-27/136"


def test_a_number_that_is_really_printed_is_never_touched():
    from app.core.doc_sets import corrected_invoice_number as fix

    page = "COMMERCIAL INVOICE   Invoice No: S261L0001   Date: 11-Nov-2026"
    assert fix("S261L0001", page) == "S261L0001"
    # punctuation differences are not a misreading
    assert fix("S261-L0001", page) == "S261-L0001"


def test_it_never_invents_and_never_guesses():
    """It only checks the answer the model already gave. No text, a short number, or more than
    one candidate, and the value is handed back exactly as it came."""
    from app.core.doc_sets import corrected_invoice_number as fix

    assert fix("S26110001", "") == "S26110001"           # scanned page: nothing to check
    assert fix("S26110001", None) == "S26110001"
    assert fix("1234", "1235 printed here") == "1234"    # too short to judge
    assert fix("AB1234", "AB1235 and AB1239") == "AB1234"  # two candidates: leave it alone
    assert fix("DEC112027", "invoice DEC112026 receipt date") == "DEC112027"  # a date is not it


def test_a_dropped_character_is_restored_from_the_page():
    """One supplier's ten-digit numbers keep losing a digit: MAA/AI/38066 read 182957177 for
    1182957177, MAA/AI/38011 read 118295348 for 1182953348. The old check could never see it -
    a truncated number is always a SUBSTRING of the full one, so searching the page text for
    the value always said "yes, it is printed". Whole words, not substrings."""
    from app.core.doc_sets import corrected_invoice_number as fix

    assert fix("182957177", "Tax Invoice 1182957177 Invoice Date 10.12.2026") == "1182957177"
    assert fix("118295348", "Invoice No 1182953348 dated 02 Dec 2026") == "1182953348"
    # the full number, printed as its own word, is left exactly as it is
    assert fix("1182957177", "Tax Invoice 1182957177 Date 10.12.2026") == "1182957177"


def test_a_shorter_candidate_is_never_taken():
    """Every shorter candidate found on a real document was the wrong value. MAA/AI/37538's
    CH20262287 would have become CH2026228, and MAA/AI/37967's six real invoice numbers
    121016524-121016530 would have become 1210/65xx - something else printed on the page.
    The model losing a character is a mistake we can put right; the model reading MORE than a
    word on the page is not evidence of one."""
    from app.core.doc_sets import corrected_invoice_number as fix

    assert fix("CH20262287", "ref CH2026228 and other text") == "CH20262287"
    assert fix("121016529", "see 1210/6529 on this page") == "121016529"


def test_a_same_length_swap_must_be_a_look_alike():
    """MAA/SE/04024 would otherwise have had EXP14-2627-00371 rewritten to EXPt4-2627-00371 -
    a 1 swapped for a t, which no reader confuses."""
    from app.core.doc_sets import corrected_invoice_number as fix

    assert fix("EXP14-2627-00371", "EXPt4-2627-00371 printed here") == "EXP14-2627-00371"
    # an L read as a 1 IS a look-alike, and is corrected
    assert fix("S26110001", "Invoice No: S261L0001 Date: 11-Nov-2026") == "S261L0001"


# ---- one invoice's pages read as two invoices (failed jobs, Dec 2026) ------------------------

def _w(text, x0, y0, x1=None):
    return {"text": text, "x0": x0, "y0": y0, "x1": x1 if x1 is not None else x0 + 0.05, "y1": y0 + 0.01}


def _hash_page(code_under_title):
    """Tokyo Electron Device: the title in the middle, a party's code under it, the number in the corner."""
    return [_w("INVOICE", 0.403, 0.046, 0.503), _w("INVOICE#:", 0.757, 0.090, 0.811), _w("80221502", 0.841, 0.091),
            _w("CONSIGNEE/IMPORTER", 0.393, 0.093, 0.500), _w(code_under_title, 0.518, 0.093, 0.571),
            _w("INVOICE", 0.757, 0.109, 0.798), _w("DATE:", 0.805, 0.109, 0.834), _w("28-Dec-2026", 0.841, 0.109)]


def test_invoice_hash_label_is_read_before_what_stands_under_the_title():
    from app.core.doc_sets import invoice_number_from_tokens, split_claim_pages_by_invoice_number

    tokens = {1: _hash_page("B9071900Z"), 2: _hash_page("1100105442")}
    assert {invoice_number_from_tokens("Invoice", t) for t in tokens.values()} == {"80221502"}
    assert split_claim_pages_by_invoice_number("Invoice", {1: "", 2: ""}, tokens) == [[1, 2]]
    apart = [_w("Invoice", 0.70, 0.09, 0.75), _w("#", 0.755, 0.09, 0.76), _w("IV-7781", 0.78, 0.09)]
    assert invoice_number_from_tokens("Invoice", apart) == normalise_key("IV-7781")


def test_a_customers_invoice_numbers_in_a_remark_are_not_the_pages_number():
    """JOB-2969BD, page 3 of 3: "Remarks :Sansera's Invoice" / "No 491487995, 4914225207, ..."."""
    from app.core.doc_sets import invoice_number_from_tokens, split_claim_pages_by_invoice_number

    first = [_w("Invoice", 0.70, 0.10, 0.75), _w("No", 0.755, 0.10, 0.77), _w("M-2612002348", 0.79, 0.10)]
    last = [_w("Remarks", 0.061, 0.326, 0.109), _w(":Sansera's", 0.112, 0.326, 0.166), _w("Invoice", 0.169, 0.326, 0.209),
            _w("No", 0.061, 0.337, 0.078), _w("491487995,", 0.081, 0.337, 0.145), _w("4914177077,", 0.222, 0.337, 0.293)]
    assert invoice_number_from_tokens("Invoice", last) is None
    assert split_claim_pages_by_invoice_number("Invoice", {1: "", 2: ""}, {1: first, 2: last}) == [[1, 2]]


def test_a_label_stacked_in_a_narrow_heading_is_still_read():
    from app.core.doc_sets import invoice_number_from_tokens

    page = [_w("Invoice", 0.10, 0.20, 0.15), _w("No", 0.11, 0.213, 0.13), _w("26E1182", 0.10, 0.23)]
    assert invoice_number_from_tokens("Invoice", page) == "26E1182"


def _terex(counter, number=None):
    """Terex Deutschland: the title, the seller's address under it, a label only on page 1."""
    words = [_w("Commercial", 0.41, 0.05, 0.56), _w("Invoice", 0.57, 0.05, 0.68), _w("D-76669", 0.60, 0.11)]
    if number:
        words += [_w("Invoice", 0.49, 0.16, 0.53), _w("Number", 0.54, 0.16, 0.59), _w(number, 0.49, 0.17)]
    return f"Commercial Invoice Print Date: Page: 07-DEC-2026 {counter}", words


def test_page_two_of_three_is_not_a_new_invoice_for_what_stands_under_the_title():
    """JOB-DBFE25: "2 of 3" read the seller's postal code D-76669 as its invoice number."""
    from app.core.doc_sets import split_claim_pages_by_invoice_number

    pages = [_terex("1 of 3", "992704115"), _terex("2 of 3"), _terex("3 of 3"),
             _terex("1 of 2", "992704124"), _terex("2 of 2")]
    texts = {n: t for n, (t, _k) in enumerate(pages, 1)}
    tokens = {n: k for n, (_t, k) in enumerate(pages, 1)}
    assert split_claim_pages_by_invoice_number("Invoice", texts, tokens) == [[1, 2, 3], [4, 5]]
    # a number with its own label still starts a new invoice, whatever the counter says
    texts[2], tokens[2] = _terex("2 of 3", "992704999")
    assert split_claim_pages_by_invoice_number("Invoice", texts, tokens)[0] == [1]


def test_an_amount_under_the_title_is_not_the_number():
    """JOB-977138, page 2: the title "INVOICE" over the amount column."""
    from app.core.doc_sets import invoice_number_from_tokens

    page = [_w("INVOICE", 0.83, 0.03, 0.90), _w("4,562,353.91INR", 0.85, 0.07), _w("4,562,353.91", 0.85, 0.08)]
    assert invoice_number_from_tokens("Invoice", page) is None
