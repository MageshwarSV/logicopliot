"""A document pack read as one invoice, beside the single-page invoice it repeats.

MAA/AI/37625/26-27 reached the ERP with 3 products against an invoice that has 1, because the
forwarder's "PEN - ORIGINAL 3 (FOR SHIPPER)" pack - three invoices on three pages - was read
as one invoice: header from page 1, line items from all three pages.
"""
from app.core.invoice_copies import adds_up, copies_to_leave_out, over_counts

REAL = {"id": "real", "doctype": "Invoice", "set_index": 1,
        "singles": {"Invoice No": "226931", "Product Value": "14380.80"},
        "rows": [{"product_amount": "14380.80"}]}
PACK = {"id": "pack", "doctype": "Invoice", "set_index": 1,
        "singles": {"Invoice No": "226931", "Product Value": "14380.80"},
        "rows": [{"product_amount": "14380.80"}, {"product_amount": "16178.40"},
                 {"product_amount": "15729.00"}]}


def test_the_pack_is_left_out_and_the_invoice_kept():
    assert copies_to_leave_out([REAL, PACK]) == {"pack"}


def test_a_lone_pack_is_left_alone():
    """Nothing to compare it against - the job has only this document, so its rows are all
    there is and taking them away would empty the invoice."""
    assert copies_to_leave_out([PACK]) == set()


def test_two_copies_that_both_add_up_are_left_alone():
    """The same invoice read twice - 8 jobs on production. Either is right, and the line-up
    collapses them on the line anyway."""
    other = dict(REAL, id="second")
    assert copies_to_leave_out([REAL, other]) == set()


def test_a_packing_list_is_never_weighed_against_an_invoice():
    """A packing list carries its invoice's number and prints no amounts. Compared on the
    number alone it never adds up, and its rows - which the line-up needs - would be dropped.
    Comparing on the number alone pulled in 393 production jobs; on type AND number, 2."""
    pl = {"id": "pl", "doctype": "Packing List", "set_index": 1,
          "singles": {"Invoice No": "226931"},
          "rows": [{"item_quantity": "1920"}]}
    assert copies_to_leave_out([REAL, pl]) == set()


def test_the_crate_copy_is_kept():
    """JOB-347D7E's second copy of 72G0086467.pdf prints no total of its own and holds the
    RETURNABLE PACKAGING rows. It does not add up, but it does not over-count either, and
    leaving it out would take the crates off the job."""
    crates = {"id": "crates", "doctype": "Invoice", "set_index": 1,
              "singles": {"Invoice No": "94291806"},
              "rows": [{"product_amount": "2990.00", "product_description": "DURABLE CONTAINERS"},
                       {"product_amount": "460.00", "product_description": "DURABLE CONTAINERS"}]}
    real = {"id": "real", "doctype": "Invoice", "set_index": 1,
            "singles": {"Invoice No": "94291806", "Product Value": "326537.11"},
            "rows": [{"product_amount": "266781.94"}, {"product_amount": "59755.17"}]}
    assert copies_to_leave_out([real, crates]) == set()


def test_an_invoice_read_short_is_kept():
    """The Allison invoices sat at 64% of their own total for weeks. Short is not a copy."""
    short = {"id": "short", "doctype": "Invoice", "set_index": 1,
             "singles": {"Invoice No": "226931", "Product Value": "14380.80"},
             "rows": [{"product_amount": "9000.00"}]}
    assert copies_to_leave_out([REAL, short]) == set()


def test_different_invoices_are_not_compared():
    other = dict(PACK, id="other", singles={"Invoice No": "226942", "Product Value": "16178.40"})
    assert copies_to_leave_out([REAL, other]) == set()


def test_different_invoice_slots_are_not_compared():
    far = dict(PACK, id="far", set_index=2)
    assert copies_to_leave_out([REAL, far]) == set()


def test_a_document_with_no_invoice_number_is_ignored():
    anon = dict(PACK, id="anon", singles={"Product Value": "14380.80"})
    assert copies_to_leave_out([REAL, anon]) == set()


def test_adds_up_and_over_counts():
    assert adds_up(14380.80, 14380.80)
    assert not adds_up(46288.20, 14380.80)
    assert over_counts(46288.20, 14380.80)
    assert not over_counts(9000.0, 14380.80)       # short is not over
    assert not over_counts(2990.0, 0.0)            # prints no total - cannot be judged
