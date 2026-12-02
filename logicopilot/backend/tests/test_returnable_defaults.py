"""Per-customer defaults for the crate lines of a returnable-packaging table.

The table prints a material number, a container marking, a count and a price. What the crate
is called, its unit of measure and its country of origin are nowhere on the page, and for a
given customer they are the same on every shipment - so they are set once in Tenant Admin and
applied here. These tests hold the two limits that make that safe: only returnable lines are
touched, and only where the invoice printed nothing.
"""
from app.core.extraction import RETURNABLE_ROW_DESCRIPTION
from app.core.returnable_defaults import apply, fill_pattern, is_returnable_row


class Rule:
    """Stands in for ReturnableRowDefault - apply() only ever reads these three."""

    def __init__(self, label_name, value_pattern, is_active=True):
        self.label_name = label_name
        self.value_pattern = value_pattern
        self.is_active = is_active


ALLISON = [
    Rule("product_description",
         "DURABLE CONTAINERS- FOR RE- EXPORT PLASTIC CRATES "
         "MATERIAL #{item_material_code}/CNTR#{Customer Part code}"),
    Rule("product quantity type", "NOS"),
    Rule("CountryOfOriginCode", "US"),
]


def crate_row(**over):
    row = {"item_material_code": "29535697", "Customer Part code": "GM5350H",
           "product_description": RETURNABLE_ROW_DESCRIPTION, "item_quantity": "12",
           "item_unit_price": "115.00", "product_amount": "1380.00",
           "product quantity type": "", "CountryOfOriginCode": ""}
    row.update(over)
    return row


def goods_row(**over):
    row = {"item_material_code": "29525021", "Customer Part code": "",
           "product_description": "ADAPTER-TRANSMISSION, REA", "item_quantity": "8",
           "item_unit_price": "4069.05", "product_amount": "32552.43",
           "product quantity type": "", "CountryOfOriginCode": "US"}
    row.update(over)
    return row


def test_a_crate_line_gets_all_three():
    rows = [crate_row()]
    assert apply(rows, ALLISON) == 3
    assert rows[0]["product_description"] == (
        "DURABLE CONTAINERS- FOR RE- EXPORT PLASTIC CRATES "
        "MATERIAL #29535697/CNTR#GM5350H")
    assert rows[0]["product quantity type"] == "NOS"
    assert rows[0]["CountryOfOriginCode"] == "US"


def test_an_ordinary_product_line_is_never_touched():
    """The whole invoice runs through this; only the crate lines may change."""
    rows = [goods_row(), crate_row()]
    before = dict(rows[0])
    apply(rows, ALLISON)
    assert rows[0] == before


def test_a_value_the_invoice_printed_is_not_overwritten():
    """A default is for what the page does not say. If the crate table ever does print an
    origin, that origin is the declaration - not the customer's standing answer."""
    rows = [crate_row(CountryOfOriginCode="CN")]
    apply(rows, ALLISON)
    assert rows[0]["CountryOfOriginCode"] == "CN"


def test_the_marker_description_is_replaced():
    """"RETURNABLE PACKAGING" is what the reader was told to write, not something printed."""
    rows = [crate_row()]
    apply(rows, ALLISON)
    assert RETURNABLE_ROW_DESCRIPTION not in rows[0]["product_description"]


def test_every_rule_reads_the_line_as_it_was_read():
    """The description rule quotes the material code; a rule that rewrites the material code
    must not change what the description comes out as, whichever order they are stored in."""
    rules = [Rule("item_material_code", "REPLACED"), *ALLISON]
    rows = [crate_row(item_material_code="")]
    apply(rows, rules)
    assert rows[0]["item_material_code"] == "REPLACED"
    assert "MATERIAL #{item_material_code}" in rows[0]["product_description"]


def test_an_inactive_rule_does_nothing():
    rows = [crate_row()]
    apply(rows, [Rule("CountryOfOriginCode", "US", is_active=False)])
    assert rows[0]["CountryOfOriginCode"] == ""


def test_no_rules_changes_nothing():
    """Every customer until someone sets one - the crate lines stay as the reader returned."""
    rows = [crate_row()]
    before = dict(rows[0])
    assert apply(rows, []) == 0
    assert rows[0] == before


def test_a_mistyped_label_is_left_visible():
    """Swallowing it would put a half-written description on a customs line with no sign of
    why; leaving it shows the admin exactly which token is wrong."""
    assert fill_pattern("CNTR#{Custmer Part code}", crate_row()) == "CNTR#{Custmer Part code}"


def test_a_label_matches_whatever_case_it_is_typed_in():
    assert fill_pattern("{customer part code}", crate_row()) == "GM5350H"


def test_a_returnable_line_is_recognised_by_the_description_the_reader_was_told_to_use():
    assert is_returnable_row(crate_row())
    assert not is_returnable_row(goods_row())
    assert is_returnable_row({"anything": "returnable packaging"})
