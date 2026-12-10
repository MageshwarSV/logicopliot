"""The returnable-packaging table read twice - once as crates, once as products.

JOB-F48C5F carried 107 rows: 15 real products, 46 crate rows, and 46 copies of those same
crate rows that the MAIN row read returned as if they were products. The copies came back
with no description at all, so the returnable-packaging rules never recognised them and every
box on them read "not found" on the job screen - which is how an operator found this.
"""
from app.core.extraction import (
    RETURNABLE_PACKAGING_SKIP,
    _crate_repeat_key,
    drop_crate_table_repeats,
)

CRATE = "RETURNABLE PACKAGING"


def _crate(material, qty, price, amount):
    """What the crate call returns: the container count as the quantity."""
    return {"product_description": CRATE, "item_material_code": material,
            "item_quantity": qty, "item_unit_price": price, "product_amount": amount}


def _repeat(material, qty, price, amount):
    """The same line read as a product: the GOODS quantity, and no description."""
    return {"product_description": "", "item_material_code": material,
            "item_quantity": qty, "item_unit_price": price, "product_amount": amount}


def test_the_copy_goes_and_the_crate_stays():
    rows = [_repeat("29536522", "252", "161.58", "969.48"),
            _crate("29536522", "6", "161.58", "969.48")]
    kept, dropped = drop_crate_table_repeats(rows)
    assert dropped == 1
    assert kept == [_crate("29536522", "6", "161.58", "969.48")]


def test_the_quantity_is_not_part_of_the_key():
    """The one column the two reads disagree on is the quantity - 6 containers against 252
    goods. Matching on it would have found nothing, which is why a plain duplicate check
    never caught this."""
    assert (_crate_repeat_key(_crate("29536522", "6", "161.58", "969.48"))
            == _crate_repeat_key(_repeat("29536522", "252", "161.58", "969.48")))


def test_a_real_product_sharing_the_material_number_is_kept():
    """A product and its crate carry the SAME material number on this invoice. The product
    prints its own price - 31.79 against the crate's 161.58 - and its own description."""
    product = {"product_description": "PAN ASSEMBLY-OIL, DEEP SUMP",
               "item_material_code": "29536522", "item_quantity": "252",
               "item_unit_price": "31.79", "product_amount": "8011.08"}
    rows = [product, _crate("29536522", "6", "161.58", "969.48")]
    kept, dropped = drop_crate_table_repeats(rows)
    assert dropped == 0
    assert product in kept


def test_a_described_row_is_never_dropped():
    """Even where every number matches, a row that carries a goods description is a line a
    declaration can be written from and is left alone."""
    described = dict(_repeat("29536522", "252", "161.58", "969.48"),
                     product_description="SPRING ASSY - DETENT")
    kept, dropped = drop_crate_table_repeats([described, _crate("29536522", "6", "161.58", "969.48")])
    assert dropped == 0
    assert described in kept


def test_nothing_is_dropped_when_the_crate_read_came_back_empty():
    """A failed crate read must not take the main read's rows with it."""
    rows = [_repeat("29536522", "252", "161.58", "969.48"),
            _repeat("29531035", "150", "7.54", "7.54")]
    kept, dropped = drop_crate_table_repeats(rows)
    assert dropped == 0
    assert kept == rows


def test_a_row_without_a_material_number_is_left_alone():
    rows = [{"product_description": "", "item_quantity": "252",
             "item_unit_price": "161.58", "product_amount": "969.48"},
            _crate("29536522", "6", "161.58", "969.48")]
    kept, dropped = drop_crate_table_repeats(rows)
    assert dropped == 0


def test_the_numbers_are_compared_as_numbers():
    """'129.0' and '129.00' are the same amount, and the two reads format them differently."""
    rows = [_repeat("29546702", "480", "129.0", "258.0"),
            _crate("29546702", "2", "129.00", "258.00")]
    kept, dropped = drop_crate_table_repeats(rows)
    assert dropped == 1


def test_the_skip_paragraph_names_the_table_and_asks_for_the_main_one():
    assert "RETURNABLE PACKAGING" in RETURNABLE_PACKAGING_SKIP
    assert "MAIN item table" in RETURNABLE_PACKAGING_SKIP
