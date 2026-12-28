"""The returnable-packaging rule must reach the crates - and nothing else.

Allison's invoice prints a second table, "DETAILS OF RETURNABLE PACKAGING", whose rows are
declarable goods; the row reader used to drop them (JOB-579625 was short 25 containers and USD
3,057). The first fix put the instruction in ROW_IS_A_PRODUCT, which every template shares, and
that was measurably worse than the bug: on SIT the live prompt read a Flex invoice identically
on 9 runs out of 9, while the same prompt carrying the paragraph swapped item_material_code and
Customer Part code on 4 of 9 runs of that same document - a rule naming a MATERIAL column and a
CONTAINER column does not stay inside its own table.

So the paragraph is not in the shared constant. It is added only where such a table is
actually expected - the customer's own Tenant Admin rules say so, or the document's own
text prints one - and these tests hold that line.
"""
from app.core.extraction import (
    RETURNABLE_PACKAGING_ROWS,
    ROW_IS_A_PRODUCT,
    _returnable_rows_rule,
)

# The real page, as it prints (JOB-579625's invoice, page 5).
ALLISON_PAGE = """
    DETAILS OF RETURNABLE PACKAGING:
Returnable packaging crates are used "On Returnable Basis" in this shipment.  Same is provided
free of cost and will be returned back to cosignor in the US.  Value of returnable crates is
given for custom purposes only.
INV ITEM   MATERIAL   QUANTITY   CONTAINER   # CONTAINERS**   PRICE   EXTENDED PRICE
000011     29535697              GM5350H     12               115.00        1,380.00
000012     29547630   5          GM5332       5               129.00          645.00
000013     29570725              GM5332H      3               129.00          387.00
TOTAL                                        25                            3,057.00
"""

# An ordinary invoice with two code columns - the shape the paragraph used to damage.
FLEX_INVOICE = """
COMMERCIAL INVOICE
Material No          Customer Part        Description                 Qty    Unit Price
CIS1-28-15031-07 A0  436GC111A            14-LAYER PRINTED CIRCUIT     500        12.40
TOTAL                                                                            6,200.00
"""


def test_an_ordinary_invoice_never_sees_the_rule():
    """The whole point: a document that prints no such table is read exactly as before."""
    assert _returnable_rows_rule(FLEX_INVOICE) == ""


def test_no_text_at_all_never_sees_the_rule():
    """A caller with no text passes None. Failing safe means the OLD behaviour (the crates are
    missed, as they always were), never an unasked-for rule on an ordinary line-item read."""
    assert _returnable_rows_rule(None) == ""
    assert _returnable_rows_rule("") == ""


def test_the_allison_page_does_see_the_rule():
    assert _returnable_rows_rule(ALLISON_PAGE) == RETURNABLE_PACKAGING_ROWS


def test_the_wording_is_matched_however_the_table_is_headed():
    for text in ("DETAILS OF RETURNABLE PACKAGING:",
                 "Returnable Crates supplied on returnable basis",
                 "RETURNABLE CONTAINERS",
                 "details of returnable packing"):
        assert _returnable_rows_rule(text) == RETURNABLE_PACKAGING_ROWS, text


def test_the_rule_is_not_in_the_shared_constant():
    """If this fails, the paragraph is back on every invoice of every template."""
    assert "RETURNABLE" not in ROW_IS_A_PRODUCT.upper()


def test_each_column_is_claimed_by_its_own_heading():
    """The crate rows were read off the wrong columns: the container marking went in as the
    material code, which is what the operator reported on JOB-579625."""
    rule = RETURNABLE_PACKAGING_ROWS
    assert "MATERIAL / PART NO column" in rule
    assert "CONTAINER" in rule and "never the crate marking" in rule
    # The crate count is the quantity because it is what multiplies PRICE into EXTENDED PRICE
    # (12 x 115.00 = 1,380.00, and the table's own TOTAL is 25 crates / 3,057.00).
    assert '"# CONTAINERS"' in rule and "is that row's quantity" in rule
    assert "never the crate row's quantity" in rule
    # ...and the main table must be left untouched by all of it.
    assert "MAIN item table is never read using this paragraph" in rule


# ------------------- the customer's own setup decides it, not the document's text (7 Dec 2026)

def test_a_configured_customer_gets_the_crate_rule_with_no_text_at_all():
    """Document AI off means a scanned invoice has NO text - the rule must still fire."""
    assert _returnable_rows_rule(None, configured=True)
    assert _returnable_rows_rule("", configured=True)
    assert _returnable_rows_rule("nothing about crates here", configured=True)


def test_the_document_text_still_decides_it_when_nobody_configured_anything():
    """Unchanged for every customer with no rules set up."""
    assert _returnable_rows_rule("DETAILS OF RETURNABLE PACKAGING:", configured=False)
    assert _returnable_rows_rule("an ordinary invoice", configured=False) == ""
    assert _returnable_rows_rule(None, configured=False) == ""


def test_the_rule_is_still_not_unconditional():
    """One shared row prompt: an unconfigured customer with no such table is left alone, which
    is what kept ordinary product rows accurate (9 of 9 stable, vs 4 of 9 swapped when the
    rule was always on)."""
    assert _returnable_rows_rule("", False) == ""


def test_crates_expected_from_either_signal():
    from app.core.extraction import _crates_expected
    assert _crates_expected(None, configured=True)
    assert _crates_expected("DETAILS OF RETURNABLE PACKAGING:", configured=False)
    assert not _crates_expected(None, configured=False)
    assert not _crates_expected("an ordinary invoice", configured=False)


# ------------------------------------ a page that comes back without its numbers (7 Dec 2026)

def test_numeric_share_counts_rows_carrying_a_number():
    from app.core.extraction import _numeric_share
    labels = ["item_material_code", "item_quantity"]
    rows = [{"item_material_code": "29536522", "item_quantity": "252"},
            {"item_material_code": "29531035", "item_quantity": ""},
            {"item_material_code": "29546702", "item_quantity": None}]
    assert abs(_numeric_share(rows, labels) - 1 / 3) < 0.01


def test_a_table_with_no_numeric_column_is_never_called_badly_read():
    """Nothing to judge by must mean "leave it alone", never "read it again"."""
    from app.core.extraction import _numeric_share
    rows = [{"product_description": "WIDGET"}, {"product_description": "GASKET"}]
    assert _numeric_share(rows, ["product_description"]) == 1.0


def test_empty_rows_do_not_drag_the_share_down():
    from app.core.extraction import _numeric_share
    rows = [{"item_quantity": "252"}, {"item_quantity": ""}, {"item_quantity": ""}]
    # two of the three are blank ROWS, not rows missing a number
    rows = [rows[0], {}, {}]
    assert _numeric_share(rows, ["item_quantity"]) == 1.0


# ------------------------------- asking again after a poor read (7 Dec 2026)

def test_a_read_with_no_rows_is_thin():
    from app.core.extraction import rows_look_thin
    assert rows_look_thin([], ["item_quantity"])
    assert rows_look_thin([{}, {}], ["item_quantity"])


def test_a_read_whose_rows_carry_no_numbers_is_thin():
    from app.core.extraction import rows_look_thin
    rows = [{"product_description": "WIDGET", "item_quantity": ""},
            {"product_description": "GASKET", "item_quantity": None}]
    assert rows_look_thin(rows, ["product_description", "item_quantity"])


def test_a_good_read_is_not_asked_again():
    from app.core.extraction import rows_look_thin
    rows = [{"product_description": "WIDGET", "item_quantity": "252"},
            {"product_description": "GASKET", "item_quantity": "150"}]
    assert not rows_look_thin(rows, ["product_description", "item_quantity"])


def test_the_better_read_is_the_one_with_more_COMPLETE_rows():
    """A longer read full of half-filled lines is worse than a short one that is right."""
    from app.core.extraction import better_rows
    labels = ["product_description", "item_quantity"]
    short_good = [{"product_description": "A", "item_quantity": "1"},
                  {"product_description": "B", "item_quantity": "2"}]
    long_poor = [{"product_description": "A"}, {"product_description": "B"},
                 {"product_description": "C"}, {"product_description": "D"}]
    assert better_rows(long_poor, short_good, labels) is short_good
    assert better_rows(short_good, long_poor, labels) is short_good


def test_a_tie_keeps_the_first_read():
    from app.core.extraction import better_rows
    a = [{"item_quantity": "1"}]
    b = [{"item_quantity": "2"}]
    assert better_rows(a, b, ["item_quantity"]) is a


def test_an_empty_turned_read_never_replaces_real_rows():
    """JOB-D8E802, 7 Dec 2026: a turned read of nothing wiped out 57 product lines.

    Both reads of a sideways table scored ZERO complete rows - the 57 carried descriptions
    but no numbers, which is the whole reason the turned retry runs - so the two tied, and
    the tie went to the newcomer. The job finished with no products at all, only its crates.
    """
    from app.core.extraction import better_rows
    labels = ["product_description", "item_quantity"]
    real = [{"product_description": "PART-%d" % i} for i in range(57)]
    nothing = []
    assert better_rows(nothing, real, labels) is real
    assert better_rows(real, nothing, labels) is real


def test_a_shorter_numberless_read_never_replaces_a_longer_one():
    """The same tie, less extreme: both reads numberless, so keep the one with more lines."""
    from app.core.extraction import better_rows
    labels = ["product_description", "item_quantity"]
    long_read = [{"product_description": "A"}, {"product_description": "B"},
                 {"product_description": "C"}]
    short_read = [{"product_description": "A"}]
    assert better_rows(short_read, long_read, labels) is long_read
    assert better_rows(long_read, short_read, labels) is long_read


# ---------------------------------------------------------------------------------------
# Allison Chennai (ORAGADAM) declares no returnable packaging, and 3 of 17 jobs since the
# rule went in kept their crate lines anyway. Two separate holes, both below.
# ---------------------------------------------------------------------------------------

class _Rule:
    def __init__(self, consignee_key="", branch_key="", skip_rows=True, is_active=True,
                 label_name="", value_pattern="", always_apply=False):
        self.consignee_key = consignee_key
        self.branch_key = branch_key
        self.skip_rows = skip_rows
        self.is_active = is_active
        self.label_name = label_name
        self.value_pattern = value_pattern
        self.always_apply = always_apply


_ALLISON = "ALLISON TRANSMISSION INDIA PVT LTD"


def test_a_marker_with_an_extra_word_is_still_a_crate_row():
    # JOB-57B893, 28 Dec: the reader wrote "RETURNABLE PACKAGING CRATES" and the line became
    # invisible to both the rules and the removal.
    from app.core.returnable_defaults import is_returnable_row
    assert is_returnable_row({"product_description": "RETURNABLE PACKAGING"})
    assert is_returnable_row({"product_description": "RETURNABLE PACKAGING CRATES"})
    assert is_returnable_row({"product_description": "RETURNABLE PACKAGING CRATES 29537318"})
    assert is_returnable_row({"product_description": "  returnable packaging crates  "})


def test_an_ordinary_product_line_is_still_not_a_crate_row():
    from app.core.returnable_defaults import is_returnable_row
    assert not is_returnable_row({"product_description": "ZSFP+ STACKED 2X12 RCPT ASSY"})
    assert not is_returnable_row({"product_description": "CRATES"})
    assert not is_returnable_row({"product_description": "PACKAGING"})
    assert not is_returnable_row({"product_description": ""})
    assert not is_returnable_row({})
    # the marker must START the value - not be buried in a sentence about something else
    assert not is_returnable_row(
        {"product_description": "STEEL PARTS SHIPPED IN RETURNABLE PACKAGING CRATES"})


def test_the_skip_test_tries_every_name_the_job_carries():
    # MAA/AI/39137 kept 14 crate lines and MAA/AI/39140 one: the job was filed under a name
    # the rule was not written against, so skips_crates said no - and apply_to_job, which HAS
    # always tried every name, then matched and renamed the lines beyond recognition.
    from app.core.returnable_defaults import skips_crates
    rules = [_Rule(consignee_key=_ALLISON, branch_key="ORAGADAM")]
    assert not skips_crates(rules, "ALLISON TRANSMISSION INDIA (EOU)", "ORAGADAM")
    assert skips_crates(rules, "ALLISON TRANSMISSION INDIA (EOU)", "ORAGADAM",
                        ["Allison Transmission India (EOU)", _ALLISON])
    # and with no name at all, the other names still answer
    assert skips_crates(rules, "", "ORAGADAM", [_ALLISON])


def test_the_branch_still_decides_it():
    from app.core.returnable_defaults import skips_crates
    rules = [_Rule(consignee_key=_ALLISON, branch_key="ORAGADAM")]
    # Bangalore DOES declare crates - no other name may talk it into skipping
    assert not skips_crates(rules, _ALLISON, "BANGALORE", [_ALLISON, "Allison (EOU)"])
    assert not skips_crates(rules, _ALLISON, "", [_ALLISON])


def test_another_customer_is_never_dragged_in():
    from app.core.returnable_defaults import skips_crates
    rules = [_Rule(consignee_key=_ALLISON, branch_key="ORAGADAM")]
    assert not skips_crates(rules, "FLEXTRONICS TECHNOLOGIES INDIA", "ORAGADAM",
                            ["Flextronics Technologies (India) Pvt Ltd"])


def test_an_inactive_or_non_skip_rule_still_does_nothing():
    from app.core.returnable_defaults import skips_crates
    assert not skips_crates([_Rule(consignee_key=_ALLISON, branch_key="ORAGADAM",
                                   is_active=False)], _ALLISON, "ORAGADAM", [_ALLISON])
    assert not skips_crates([_Rule(consignee_key=_ALLISON, branch_key="ORAGADAM",
                                   skip_rows=False)], _ALLISON, "ORAGADAM", [_ALLISON])


def test_the_hold_back_test_tries_every_name_too():
    from app.core.returnable_defaults import may_skip_once_branch_known
    rules = [_Rule(consignee_key=_ALLISON, branch_key="ORAGADAM")]
    assert not may_skip_once_branch_known(rules, "ALLISON TRANSMISSION INDIA (EOU)")
    assert may_skip_once_branch_known(rules, "ALLISON TRANSMISSION INDIA (EOU)", [_ALLISON])
    assert not may_skip_once_branch_known(rules, "SOMEBODY ELSE", ["ANOTHER NAME"])
    # a rule for EVERY customer still answers yes, whatever the names are
    assert may_skip_once_branch_known([_Rule(consignee_key="")], "ANYONE", [])
