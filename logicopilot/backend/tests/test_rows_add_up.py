"""The document checks the read: line amounts against the total the document prints.

Nothing had checked a row read since Document AI's table row count went away with
OCR_ENGINE=pdftext (7 Dec 2026). The invoice prints its own total and extraction already
pulls it out, so the check is free - and on production it separates the 622 jobs whose lines
add up from the 13 that silently filed part of an invoice.
"""
from app.core.extraction import (
    closer_to_total,
    document_total,
    rows_fall_short,
    rows_value,
)


def _line(amount):
    return {"product_description": "PART", "product_amount": amount}


def test_the_lines_are_added_up_however_the_amount_is_printed():
    rows = [_line("1,024.00"), _line("903.00"), _line("$ 22.62")]
    assert round(rows_value(rows), 2) == 1949.62


def test_a_line_with_no_amount_is_worth_nothing_and_never_raises():
    assert rows_value([_line(None), _line(""), _line("n/a")]) == 0.0
    assert rows_value([]) == 0.0
    assert rows_value(None) == 0.0


def test_the_printed_total_is_read_off_the_job():
    assert document_total({"Product Value": "295,981.85"}) == 295981.85
    assert document_total({}) == 0.0
    assert document_total({"Product Value": ""}) == 0.0


def test_a_read_that_reaches_the_printed_total_is_not_short():
    values = {"Product Value": "1000.00"}
    assert not rows_fall_short([_line("1000.00")], values)
    assert not rows_fall_short([_line("980.00")], values)      # 2% out is rounding, not loss


def test_a_read_that_misses_half_the_invoice_is_short():
    """JOB-835CE0: 17 lines worth 147,802 against the 295,982 its invoice prints."""
    assert rows_fall_short([_line("147802.54")], {"Product Value": "295981.85"})


def test_a_document_printing_no_total_can_never_be_short():
    """Nothing to be short OF. Guessing a total would condemn perfectly good reads."""
    assert not rows_fall_short([], {})
    assert not rows_fall_short([_line("5.00")], {"Product Value": "0"})


def test_the_read_nearer_the_printed_total_wins():
    values = {"Product Value": "1000.00"}
    poor = [_line("10.00")]
    good = [_line("990.00")]
    assert closer_to_total(poor, good, values) is good
    assert closer_to_total(good, poor, values) is good


def test_overshooting_the_total_is_not_rewarded():
    """A read running past the printed total has begun inventing or double-counting."""
    values = {"Product Value": "1000.00"}
    right = [_line("1000.00")]
    doubled = [_line("1000.00"), _line("1000.00")]
    assert closer_to_total(doubled, right, values) is right
    assert closer_to_total(right, doubled, values) is right


def test_with_no_printed_total_the_fuller_read_wins():
    assert closer_to_total([_line("5.00")], [], {}) == [_line("5.00")]


def test_a_read_past_the_printed_total_is_an_overshoot():
    """JOB-2BE49C read 138% of its invoice: the packing list's rows were checked against the
    INVOICE's total, judged short, re-read page by page, and added on top."""
    from app.core.extraction import rows_overshoot
    values = {"Product Value": "1000.00"}
    assert rows_overshoot([_line("1385.00")], values)
    assert not rows_overshoot([_line("1000.00")], values)
    assert not rows_overshoot([_line("1020.00")], values)     # 2% over is rounding
    assert not rows_overshoot([_line("500.00")], values)


def test_a_document_printing_no_total_can_never_overshoot():
    from app.core.extraction import rows_overshoot
    assert not rows_overshoot([_line("99999.00")], {})


def test_the_page_by_page_rescue_is_on():
    """It carries the per-page turn and the summary-page rule, both of which only work on one
    page at a time. It is reached only when the lines fall short of the printed total."""
    from app.core.extraction import ROWS_RESCUE_PAGE_BY_PAGE
    assert ROWS_RESCUE_PAGE_BY_PAGE is True


def test_a_page_with_no_numbers_at_all_is_turned_but_a_41_percent_page_is_not():
    """A correct read of JOB-2BE49C page 1 sits at 41% - Allison prints case lines with no
    price. A sideways page is not 41% but ZERO: page 2 gave 58 rows and no numbers."""
    from app.core.extraction import ROW_TURN_FLOOR, _numeric_share
    labels = ["item_quantity", "product_description"]
    sideways = [{"product_description": "PART %d" % i, "item_quantity": None}
                for i in range(58)]
    legitimate = ([{"product_description": "PART", "item_quantity": "400"}] * 41
                  + [{"product_description": "CASE", "item_quantity": None}] * 59)
    assert _numeric_share(sideways, labels) < ROW_TURN_FLOOR
    assert _numeric_share(legitimate, labels) > ROW_TURN_FLOOR


def test_the_summary_page_rule_is_in_the_product_prompt_only():
    """Page 4 of JOB-2BE49C is a commodity summary; its 16 lines were read as 16 products
    worth 401,119 against an invoice of 421,119."""
    from app.core.extraction import SUMMARY_PAGES_ARE_NOT_LINE_ITEMS as RULE
    assert "SUMMARY PAGE IS NOT A TABLE OF PRODUCTS" in RULE
    assert "Return NO rows at all from such a page" in RULE


def test_both_quarter_turns_are_tried():
    """JOB-2BE49C page 2 holds HALF that invoice and only 90 reads it:
    as-is 0 rows, turned 270 0 rows, turned 90 53 rows worth 238,349.85."""
    from app.core.extraction import ROW_RETRY_TURNS
    assert 270 in ROW_RETRY_TURNS and 90 in ROW_RETRY_TURNS


def test_a_product_page_that_ends_with_a_total_is_not_a_summary():
    """The first wording of the summary rule silenced JOB-2BE49C page 2 - 53 real products
    with the invoice's grand total printed under them - taking it from 58 rows to none."""
    from app.core.extraction import SUMMARY_PAGES_ARE_NOT_LINE_ITEMS as RULE
    assert "add up to the whole document" not in RULE
    assert "STILL A PAGE OF PRODUCTS WHEN IT ENDS WITH A TOTAL" in RULE


def test_a_turn_may_not_buy_its_numbers_by_losing_lines():
    """JOB-845C0E: "12 row(s) with numbers on 100% of them, instead of 31 row(s) on 0%".
    Nineteen real lines traded away to win on a measure that counts only what is left."""
    from app.core.extraction import ROW_TURN_KEEPS_LINES as keeps
    assert 53 >= 58 * keeps          # 2BE49C page 2 - the turn that actually reads the page
    assert 28 >= 30 * keeps          # a mild loss is still a real read
    assert not 12 >= 31 * keeps      # the bad trade, now rejected
    assert 40 >= 39 * keeps          # D8E802 page 4


def test_an_empty_page_is_turned_only_during_the_rescue():
    """JOB-835CE0's rescue changed nothing - 17 rows before and 17 after - because its
    sideways page comes back EMPTY rather than numberless, and empty was never turned.
    Outside the rescue an empty page is just a page with no table on it."""
    import inspect

    from app.core.extraction import extract_document_rows_from_images, rows_page_by_page
    assert "turn_empty" in inspect.signature(extract_document_rows_from_images).parameters
    assert inspect.signature(
        extract_document_rows_from_images).parameters["turn_empty"].default is False
    assert "turn_empty=True" in inspect.getsource(rows_page_by_page)


def test_an_empty_read_does_not_score_as_perfect():
    """_numeric_share([]) is 1.0 - "nothing here to judge, never call this badly read" - which
    is right everywhere else and exactly wrong when deciding whether to keep a turned read:
    it scored an empty page perfect, so no turn could ever beat it and the turn never fired.
    JOB-835CE0's sideways page comes back empty, which is why its rescue changed nothing."""
    import inspect

    from app.core.extraction import _numeric_share, extract_document_rows_from_images
    assert _numeric_share([], ["item_quantity"]) == 1.0
    src = inspect.getsource(extract_document_rows_from_images)
    assert "if other and (not out or (" in src


def test_an_empty_page_is_asked_by_name_not_by_its_score():
    """Fixing which turned read to KEEP was not enough: the test that decides whether to turn
    at all still read `_numeric_share(out) < floor`, and for an empty page that is 1.0 < 0.05.
    So the turn never started, and JOB-835CE0 sat on 17 rows and 50% of its invoice in every
    single run."""
    from app.core.extraction import ROW_TURN_FLOOR as floor
    from app.core.extraction import _numeric_share
    labels = ["item_quantity", "product_description"]

    def fires(out, turn_empty):
        return bool((turn_empty and not out)
                    or (out and _numeric_share(out, labels) < floor))

    numberless = [{"product_description": "PART %d" % i, "item_quantity": None}
                  for i in range(58)]
    legitimate = ([{"product_description": "P", "item_quantity": "400"}] * 41
                  + [{"product_description": "CASE", "item_quantity": None}] * 59)
    assert fires([], turn_empty=True)            # 835CE0's page, inside the rescue
    assert not fires([], turn_empty=False)       # outside it, just a page with no table
    assert fires(numberless, turn_empty=True)    # 2BE49C page 2
    assert not fires(legitimate, turn_empty=True)   # a correct read is left alone


def test_the_summary_page_is_found_by_arithmetic():
    """Turning empty pages rescued the line-item pages AND resurrected the summary page with
    them - JOB-D8E802 came to 138% of its invoice. A page is only recognisable as a summary
    once you can see what the rest of the document adds up to, so leave each page out in turn
    and keep whichever leaves the sum nearest the printed total."""
    printed = 421119.28
    pages = {"p1": 182569.03, "p2": 238349.85, "p4": 401118.92, "p7": 4119.64}
    everything = sum(pages.values())
    assert everything > printed                       # 826,157 against 421,119
    best = min(pages, key=lambda k: abs(printed - (everything - pages[k])))
    assert best == "p4"                               # the commodity summary
    assert abs(printed - (everything - pages["p4"])) < 4000.0


def test_a_page_is_only_dropped_when_it_brings_the_sum_closer():
    """A document whose pages already add up is never touched - nothing to improve on."""
    printed = 1000.0
    pages = [600.0, 400.0]
    everything = sum(pages)
    assert not everything > printed
    gaps = [abs(printed - (everything - p)) for p in pages]
    assert min(gaps) > abs(printed - everything)      # dropping any page is worse


def test_a_row_carrying_only_a_language_tag_is_padding():
    """JOB-2BE49C, production, 8 Dec 2026: 44 of its 126 rows held only
    "Product Description Language: ENGLISH" - no description, no material code, no quantity,
    no price. The empty-row drop let every one through because it asked "is ANYTHING set?"
    and a language tag is something. Each would have been a line on a declaration."""
    from app.core.extraction import row_has_content
    padding = {"product_description": None, "item_material_code": None,
               "item_quantity": None, "product_amount": None,
               "Product Description Language": "ENGLISH"}
    real = dict(padding, product_description="BEARING-THRUST, ROLLER")
    sparse = {"item_quantity": "400", "Product Description Language": "ENGLISH"}
    assert not row_has_content(padding)
    assert row_has_content(real)
    assert row_has_content(sparse)       # a real value in ANY other column keeps the row
    assert not row_has_content({})
    assert not row_has_content(None)


def _fake_pages(monkey_target, pages):
    """Make rows_page_by_page return a fixed read for each page, with no API call."""
    from pathlib import Path
    order = [Path(name) for name in pages]

    def fake(image_paths, fields, *a, **kw):
        return list(pages[Path(image_paths[0]).name])

    monkey_target(fake)
    return order


def test_the_crate_page_is_dropped_because_the_invoice_can_spare_it():
    """JOB-2BE49C: pages 1 and 2 are the goods, page 7 is the returnable-crate table, which
    has no description column and whose value the crate rows already carry."""
    from app.core import extraction as ex

    priced = lambda n, amt, descr: [
        {"product_description": descr, "product_amount": "%.2f" % (amt / n)}
        for _ in range(n)]
    pages = {
        "p1.png": priced(29, 182569.03, "BEARING-THRUST, ROLLER"),
        "p2.png": priced(53, 238349.85, "HOUSING-TRANSMISSION"),
        "p7.png": [{"product_description": None, "item_material_code": "29541702",
                    "product_amount": "1056.03"} for _ in range(11)],
    }
    original = ex.extract_document_rows_from_images
    try:
        ex.extract_document_rows_from_images = (
            lambda image_paths, fields, *a, **kw: list(pages[image_paths[0].name]))
        from pathlib import Path
        out = ex.rows_page_by_page([Path(n) for n in pages], [{"label": "x"}],
                                   printed_total=421119.28)
    finally:
        ex.extract_document_rows_from_images = original
    assert len(out) == 82                       # 29 + 53, the crate page left out
    assert all(r.get("product_description") for r in out)
    assert abs(ex.rows_value(out) - 420918.88) < 1.0


def test_a_sideways_page_is_KEPT_even_with_no_descriptions():
    """The same shape of page - no descriptions - but its value is carried nowhere else.
    Dropping it took JOB-2BE49C from 100.4% of its invoice to 38% on 8 Dec 2026."""
    from pathlib import Path

    from app.core import extraction as ex

    pages = {
        "p1.png": [{"product_description": "BEARING", "product_amount": "6295.48"}
                   for _ in range(29)],
        "p2.png": [{"product_description": None, "item_material_code": "29548558",
                    "product_amount": "4497.17"} for _ in range(53)],
    }
    original = ex.extract_document_rows_from_images
    try:
        ex.extract_document_rows_from_images = (
            lambda image_paths, fields, *a, **kw: list(pages[image_paths[0].name]))
        out = ex.rows_page_by_page([Path(n) for n in pages], [{"label": "x"}],
                                   printed_total=421119.28)
    finally:
        ex.extract_document_rows_from_images = original
    assert len(out) == 82                       # BOTH pages kept - nothing can be spared
    assert ex.rows_value(out) > 400000


def test_the_export_templates_spell_both_fields_differently():
    """JOB-34236C, Sea Export, production: 23 lines worth 78,643.48 against the 276,680.76 its
    invoice prints - and 78,643.48 is PAGE 1 TOTAL exactly, so the reader stopped after page
    one. Nothing said so, because the check only knew the IMPORT spellings: the export
    templates call the same two things "Product Amount" and "total_amount". 109 export jobs
    were never checked at all."""
    from app.core.extraction import document_total, rows_fall_short, rows_value

    export_rows = [{"Product Amount": "78643.48", "description": "COTTON KNITTED DRESS"}]
    export_values = {"total_amount": "276680.76"}
    assert rows_value(export_rows) == 78643.48
    assert document_total(export_values) == 276680.76
    assert rows_fall_short(export_rows, export_values)

    import_rows = [{"product_amount": "421119.28"}]
    import_values = {"Product Value": "421119.28"}
    assert rows_value(import_rows) == 421119.28
    assert not rows_fall_short(import_rows, import_values)


def test_the_labels_are_matched_without_regard_to_case():
    """So a template that spells one of them differently again still lands."""
    from app.core.extraction import document_total, rows_value
    assert rows_value([{"PRODUCT AMOUNT": "100.00"}]) == 100.00
    assert rows_value([{"product amount": "100.00"}]) == 100.00
    assert document_total({"TOTAL_AMOUNT": "500.00"}) == 500.00
    assert document_total({"product value": "500.00"}) == 500.00
    assert document_total({"something else": "500.00"}) == 0.0


def test_a_case_breakdown_line_is_not_a_product():
    """An Allison invoice prints one priced line per product and continuation lines under it
    carrying only the case and its quantity. JOB-F48C5F had 118 rows of which 44 were these,
    each reading "not found" in every box an operator must fill."""
    from app.core.extraction import row_has_money
    product = {"item_material_code": "29536522", "product_description": "PAN ASSEMBLY-OIL",
               "item_quantity": "252", "item_unit_price": "31.79", "product_amount": "8011.08"}
    case_line = {"item_material_code": "29536522", "product_description": None,
                 "item_quantity": None, "item_unit_price": None, "product_amount": None}
    assert row_has_money(product)
    assert not row_has_money(case_line)


def test_a_line_with_an_amount_but_no_unit_price_is_kept():
    """59 rows on production have an amount and no price. A line with real value is never
    thrown away for want of a unit price."""
    from app.core.extraction import row_has_money
    assert row_has_money({"item_unit_price": None, "product_amount": "1024.00"})
    assert row_has_money({"Rate": None, "Product Amount": "6615.00"})      # export spelling


def test_a_table_with_no_price_column_at_all_is_left_alone():
    """A Bill of Lading's container rows are numbered like line items and carry neither a
    price nor an amount. Dropping those would take the containers off the job."""
    from app.core.extraction import row_has_money
    container = {"container_number": "TEMU1234567", "container_type": "40HC",
                 "ContainerTypeCode": "42G1"}
    assert row_has_money(container)


def test_the_unpriced_rule_is_never_unconditional():
    """Applied to everyone it does real damage. Measured across production on 11 Dec 2026 it
    would drop 57 rows, and the biggest shares are real goods that merely lost their price in
    the read: 20 on FOXCONN ("DIODE TVS 26V 600W"), 9 on AUTO CNC, 3 on Juniper ("550W COMPACT
    AC AFO POWER SUPPLY"). Nothing about a row says whether a missing price means a line that
    is not goods or a product the reader fumbled - only the customer does.

    Who that is comes from returnable_defaults.drops_unpriced_lines: a customer whose Tenant
    Admin rules say they ship crates, or one named in UNPRICED_LINES_NOT_PRODUCTS. The guard
    may be widened by configuration; it may never be removed."""
    import pathlib

    from app.api.v1 import jobs
    src = pathlib.Path(jobs.__file__).read_text(encoding="utf-8")
    at_rule = src.index("_unpriced = [r for r in rows if not row_has_money(r)]")
    guard = src.rindex("if returnable_defaults.drops_unpriced_lines(", 0, at_rule)
    assert guard < at_rule, "the rule must sit INSIDE the drops_unpriced_lines guard"
    assert src.index(chr(10), guard) < at_rule, "the guard is the line right before it"
