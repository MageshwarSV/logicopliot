"""A quantity column printed in KPC is thousands of pieces.

The rule used to find that only by searching the document's TEXT. A scanned invoice has no
text layer, so it never fired there - MAA/AI/39219 (Flextronics Air Import, 24 Dec 2026) read
'30.000 KPC @ 0.510000 = 15.30' perfectly off the page image and still stored 30 @ 0.51.
Both readings multiply out to 15.30, so nothing downstream could tell them apart.

These tests pin the row's OWN unit as the first thing looked at, and the old text path as it
was for documents whose rows carry no unit.
"""
from app.core.extraction import PIECES_CODE, kilo_piece_rows

UNIT = "product quantity type"


def row(q, p, a, unit=None):
    r = {"item_quantity": q, "item_unit_price": p, "product_amount": a}
    if unit is not None:
        r[UNIT] = unit
    return r


def test_the_scanned_invoice_that_started_this():
    """No text at all - exactly what a page-image read gives us."""
    rows = [row("30.0", "0.51", "15.30", "KPC"), row("50.0", "0.51", "25.50", "KPC")]
    notes = kilo_piece_rows(rows, "")
    assert len(notes) == 2
    assert [r["item_quantity"] for r in rows] == ["30000", "50000"]
    assert [r["item_unit_price"] for r in rows] == ["0.00051", "0.00051"]
    # 30000 x 0.00051 is still 15.30 - the line reconciles after, as it did before.
    assert [r["product_amount"] for r in rows] == ["15.30", "25.50"]


def test_the_unit_becomes_pieces_so_kpc_never_reaches_the_erp():
    rows = [row("30.0", "0.51", "15.30", "KPC")]
    kilo_piece_rows(rows, "")
    assert rows[0][UNIT] == PIECES_CODE


def test_running_twice_does_not_multiply_by_a_million():
    rows = [row("30.0", "0.51", "15.30", "KPC")]
    kilo_piece_rows(rows, "")
    kilo_piece_rows(rows, "")
    assert rows[0]["item_quantity"] == "30000"


def test_the_spellings_a_page_actually_uses():
    for printed in ("KPC", "kpc", "KPCS", "K PCS", "KPC."):
        rows = [row("30.0", "0.51", "15.30", printed)]
        kilo_piece_rows(rows, "")
        assert rows[0]["item_quantity"] == "30000", printed


def test_an_ordinary_unit_is_left_alone():
    for printed in ("PCS", "NOS", "KGS", "SET", ""):
        rows = [row("30.0", "0.51", "15.30", printed)]
        assert kilo_piece_rows(rows, "") == []
        assert rows[0]["item_quantity"] == "30.0"
        assert rows[0][UNIT] == printed


def test_a_line_that_does_not_add_up_is_not_converted_and_says_so():
    rows = [row("30.0", "0.51", "99.99", "KPC")]
    notes = kilo_piece_rows(rows, "")
    assert rows[0]["item_quantity"] == "30.0"
    assert rows[0][UNIT] == "KPC"          # left visible on purpose
    assert "NOT converted" in notes[0]


def test_the_unit_is_found_whatever_the_template_calls_it():
    for label in ("product quantity type", "Product Quantity Type", "uom", "quantity unit"):
        r = {"item_quantity": "30.0", "item_unit_price": "0.51",
             "product_amount": "15.30", label: "KPC"}
        kilo_piece_rows([r], "")
        assert r["item_quantity"] == "30000", label
        assert r[label] == PIECES_CODE


def test_the_text_path_still_works_for_rows_with_no_unit():
    """Unchanged behaviour: a document whose rows carry no unit, read from its text."""
    text = "255.000 KPC\n0.300000\n76.50\n"
    rows = [row("255.0", "0.3", "76.50")]
    assert len(kilo_piece_rows(rows, text)) == 1
    assert rows[0]["item_quantity"] == "255000"
    assert rows[0]["item_unit_price"] == "0.0003"


def test_no_text_and_no_unit_changes_nothing():
    rows = [row("30.0", "0.51", "15.30")]
    assert kilo_piece_rows(rows, "") == []
    assert rows[0]["item_quantity"] == "30.0"


def test_the_unit_wins_over_the_text_and_the_row_is_converted_once():
    """Both paths could fire. The row must move by 1000, not by a million."""
    text = "30.000 KPC\n0.510000\n15.30\n"
    rows = [row("30.0", "0.51", "15.30", "KPC")]
    assert len(kilo_piece_rows(rows, text)) == 1
    assert rows[0]["item_quantity"] == "30000"


# JOB-95A457 read the SAME page twice and got two different prices for it. The page prints
# '150.000 KPC / 0.300000 / 45.00'; one run returned 0.300000 and the next returned 0.0003 -
# the Unit Price field's own prompt tells the reader to divide a price quoted for a BLOCK of
# units down to one unit, and KPC is such a block. The quantity stayed at 150 either way, so
# the half-done row multiplied out to 0.045 against a printed 45.00, the arithmetic guard
# refused it, and the line was left a thousandfold too small. That is the reported
# "some lines convert and some do not".
def test_a_price_already_read_per_piece_still_converts_the_quantity():
    rows = [{"item_quantity": "150", "item_unit_price": "0.0003",
             "product_amount": "45.00", "product quantity type": "KPC"}]
    notes = kilo_piece_rows(rows, "")
    assert rows[0]["item_quantity"] == "150000"
    assert rows[0]["item_unit_price"] == "0.0003"      # already right - must NOT be divided
    assert rows[0]["product_amount"] == "45.00"
    assert "only the quantity moves" in notes[0]


def test_the_whole_conversion_still_happens_when_the_price_is_as_printed():
    rows = [{"item_quantity": "150", "item_unit_price": "0.300000",
             "product_amount": "45.00", "product quantity type": "KPC"}]
    kilo_piece_rows(rows, "")
    assert rows[0]["item_quantity"] == "150000"
    assert rows[0]["item_unit_price"] == "0.0003"


def test_the_half_done_row_is_found_from_the_page_text_too():
    # no unit on the row at all - only the page says KPC
    text = "ITEM A\n150.000 KPC\n0.300000\n45.00\n"
    rows = [{"item_quantity": "150", "item_unit_price": "0.0003", "product_amount": "45.00"}]
    notes = kilo_piece_rows(rows, text)
    assert rows[0]["item_quantity"] == "150000"
    assert rows[0]["item_unit_price"] == "0.0003"
    assert "only the quantity moves" in notes[0]


def test_a_line_that_fits_neither_reading_is_still_refused():
    rows = [{"item_quantity": "150", "item_unit_price": "7.77",
             "product_amount": "45.00", "product quantity type": "KPC"}]
    notes = kilo_piece_rows(rows, "")
    assert rows[0]["item_quantity"] == "150"           # untouched
    assert rows[0]["item_unit_price"] == "7.77"
    assert "NOT converted" in notes[0]


def test_running_twice_does_not_convert_twice():
    rows = [{"item_quantity": "150", "item_unit_price": "0.0003",
             "product_amount": "45.00", "product quantity type": "KPC"}]
    kilo_piece_rows(rows, "")
    first = dict(rows[0])
    kilo_piece_rows(rows, "")
    assert rows[0] == first
