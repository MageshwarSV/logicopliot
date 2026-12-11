"""Per-customer defaults for the crate lines of a returnable-packaging table.

The table prints a material number, a container marking, a count and a price. What the crate
is called, its unit of measure and its country of origin are nowhere on the page, and for a
given customer they are the same on every shipment - so they are set once in Tenant Admin and
applied here. These tests hold the two limits that make that safe: only returnable lines are
touched, and only where the invoice printed nothing.
"""
from app.core.extraction import RETURNABLE_ROW_DESCRIPTION
from app.core.returnable_defaults import (
    apply, consignee_match_key, fill_pattern, is_returnable_row, rules_for)


class Rule:
    """Stands in for ReturnableRowDefault - apply() only ever reads these three."""

    def __init__(self, label_name, value_pattern, is_active=True, always_apply=False,
                 consignee_key=""):
        self.label_name = label_name
        self.value_pattern = value_pattern
        self.is_active = is_active
        self.always_apply = always_apply
        self.consignee_key = consignee_key


ALLISON = [
    Rule("product_description",
         "DURABLE CONTAINERS- FOR RE- EXPORT PLASTIC CRATES "
         "MATERIAL #{item_material_code}/CNTR#{Customer Part code}"),
    Rule("product quantity type", "NOS"),
    # Forced: the crate table prints no origin at all, but the row reader copies the GOODS'
    # origin onto the crate line, so the field is never empty for the cautious rule to fill.
    Rule("CountryOfOriginCode", "US", always_apply=True),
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


def test_a_value_already_there_is_not_overwritten_by_an_ordinary_rule():
    """A plain rule is for what the page does not say, so it never argues with a value that is
    already on the line."""
    rows = [crate_row(**{"product quantity type": "PCS"})]
    apply(rows, ALLISON)
    assert rows[0]["product quantity type"] == "PCS"


def test_a_forced_rule_does_overwrite():
    """JOB-579625: once the crate lines carried a material number, the reader gave three of
    them the GOODS' origin (IN) although that table prints no origin at all. Nothing on the
    page says it, so the customer's own answer has to win - but only where they asked for it."""
    rows = [crate_row(CountryOfOriginCode="IN")]
    apply(rows, ALLISON)
    assert rows[0]["CountryOfOriginCode"] == "US"


def test_a_forced_rule_still_only_touches_crate_lines():
    rows = [goods_row(CountryOfOriginCode="IN")]
    apply(rows, ALLISON)
    assert rows[0]["CountryOfOriginCode"] == "IN"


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


# One template is NOT one customer: on SIT the Sea import template's jobs carry 11 different
# consignees and Air import 28, so rules have to be pickable per customer or one customer's
# crate wording lands on another customer's declaration.
ALLISON_NAME = "ALLISON TRANSMISSION INDIA PVT LTD"
MIXED = [
    Rule("product_description", "GENERIC CRATE"),                       # every customer
    Rule("product_description", "ALLISON WORDING", consignee_key=ALLISON_NAME),
    Rule("CountryOfOriginCode", "US", always_apply=True),               # every customer
    Rule("product quantity type", "NOS", consignee_key=ALLISON_NAME),
]


def picked(consignee):
    return {r.label_name: r.value_pattern for r in rules_for(MIXED, consignee)}


def test_a_customers_own_rule_beats_the_template_wide_one():
    assert picked(ALLISON_NAME)["product_description"] == "ALLISON WORDING"


def test_another_customer_gets_the_template_wide_one():
    assert picked("NOKIA SOLUTIONS AND NETWORKS INDIA PRIVATE LIMITED")["product_description"] == "GENERIC CRATE"


def test_a_customers_own_rules_do_not_leak_to_anyone_else():
    assert "product quantity type" not in picked("NOKIA SOLUTIONS AND NETWORKS INDIA PRIVATE LIMITED")
    assert picked(ALLISON_NAME)["product quantity type"] == "NOS"


def test_a_template_wide_rule_still_reaches_every_customer():
    for who in (ALLISON_NAME, "NOKIA SOLUTIONS AND NETWORKS INDIA PRIVATE LIMITED", ""):
        assert picked(who)["CountryOfOriginCode"] == "US"


def test_a_job_with_no_consignee_gets_only_the_template_wide_rules():
    """The consignee field can come back empty; that must not hand it some other customer's
    wording."""
    assert picked("") == {"product_description": "GENERIC CRATE", "CountryOfOriginCode": "US"}


def test_the_consignee_is_matched_whatever_case_it_was_typed_in():
    assert picked(ALLISON_NAME.title())["product_description"] == "ALLISON WORDING"


def test_the_same_company_spelled_two_ways_shares_one_rule():
    """This template's own jobs carry both spellings; a rule written against one that quietly
    did nothing on the other is the failure this guards."""
    assert picked("ALLISON TRANSMISSION INDIA PVT.LTD.")["product_description"] == "ALLISON WORDING"
    assert picked("  Allison  Transmission  India  Pvt Ltd ")["product_description"] == "ALLISON WORDING"


def test_the_company_form_words_are_levelled():
    """Production carries the same company both ways - "BUCCI INDUSTRIES INDIA PRIVATE LIMITED"
    and "BUCCI INDUSTRIES INDIA PVT LTD", Flextronics in four forms, and the ERP's run-together
    "PRIVATELIMITED". Two names differing ONLY in how the company form is spelt are one
    company; nothing else could be."""
    same = [
        ("BUCCI INDUSTRIES INDIA PRIVATE LIMITED", "BUCCI INDUSTRIES INDIA PVT LTD"),
        ("CET POWER SOLUTIONS INDIA PRIVATE LIMITED", "CET POWER SOLUTIONS INDIA PVT LTD"),
        ("FLEXTRONICS TECHNOLOGIES (INDIA) PRIVATELIMITED",
         "FLEXTRONICS TECHNOLOGIES (INDIA) PVT LTD"),
    ]
    for a, b in same:
        assert consignee_match_key(a) == consignee_match_key(b), (a, b)


def test_two_genuinely_different_names_are_never_merged():
    """FLOWSERVE and FLOWERVE both appear on production - one is a misreading - and the SEZ
    unit is its own consignee. Guessing either way would put a customer's wording on somebody
    else's declaration."""
    assert consignee_match_key("FLOWSERVE INDIA") != consignee_match_key("FLOWERVE INDIA")
    assert consignee_match_key("FOXCONN TECHNOLOGY (INDIA) PRIVATE LIMITED") !=         consignee_match_key("FOXCONN TECHNOLOGY INDIA PVT LTD (SEZ)")


def test_the_document_s_own_consignee_label_is_one_of_the_names_tried():
    """ERP Consignee Name is picked by an operator, so during extraction it is usually still
    empty and the document's own spelling is all the job has. One name missing the rule is
    not the customer missing the rule - see apply_to_job, which tries them all."""
    from app.core.returnable_defaults import _CONSIGNEE_LABELS

    assert "Consignee" in _CONSIGNEE_LABELS
    assert "ERP Consignee Name" in _CONSIGNEE_LABELS
    # the ERP's own name still answers first where it exists
    assert _CONSIGNEE_LABELS[0] == "ERP Consignee Name"


def test_a_rule_is_found_by_the_name_it_was_written_against():
    """The live case: the rules say PVT LTD, the document says (EOU)."""
    rule = type("R", (), {"label_name": "product_description", "value_pattern": "CRATE",
                          "consignee_key": "ALLISON TRANSMISSION INDIA PVT LTD",
                          "always_apply": True})()
    assert rules_for([rule], "ALLISON TRANSMISSION INDIA PVT LTD")
    assert not rules_for([rule], "ALLISON TRANSMISSION INDIA (EOU)")


def test_the_documents_own_spelling_still_names_the_company():
    """The crate rules are keyed on the ERP name, which is COMPUTED and does not exist yet
    while the rows are being read - the document offers only "ALLISON TRANSMISSION INDIA
    (EOU)". consignee_match_key rightly treats an EOU unit as its own consignee when deciding
    whose wording goes on a line; that is the wrong test for "do this customer's invoices
    print case breakdowns", which is a fact about the paperwork."""
    from app.core.returnable_defaults import names_the_same_company as same
    key = "ALLISON TRANSMISSION INDIA PVT LTD"
    assert same("ALLISON TRANSMISSION INDIA (EOU)", key)
    assert same("ALLISON TRANSMISSION INDIA PVT LTD", key)
    assert same("Allison Transmission India Pvt. Ltd.", key)
    # and never somebody else - these are the customers the unscoped rule would have harmed
    assert not same("NOKIA SOLUTIONS AND NETWORKS INDIA", key)
    assert not same("JUNIPER NETWORKS SOLUTION INDIA PVT", key)
    assert not same("TEREX INDIA PRIVATE LIMITED", key)
    assert not same("FOXCONN TECHNOLOGY (INDIA) PRIVATE LIMITED", key)
    assert not same("", key)
    assert not same("ALLISON", key)          # one word is not a company


def test_the_invoices_own_shipper_name_counts_too():
    """The consignee labels are all COMPUTED on these jobs and carry no document, so none of
    them exists while the invoice's rows are being read - which is why the case-breakdown
    guard quietly did nothing on production while working on SIT, where a previous run had
    left the computed values behind for job_consignee to find. The invoice itself says
    "Allison Transmission", and says it at the right moment."""
    from app.core.returnable_defaults import names_the_same_company as same
    key = "ALLISON TRANSMISSION INDIA PVT LTD"
    assert same("Allison Transmission", key)        # two words, the whole start of the name
    assert not same("Allison", key)                 # one word is not a company
    assert not same("NOKIA SOLUTIONS AND NETWORKS INDIA", key)
    assert not same("TEREX INDIA PRIVATE LIMITED", key)


class _CrateRule:
    consignee_key = "ALLISON TRANSMISSION INDIA PVT LTD"


def test_who_drops_a_line_with_no_price():
    """A line with no unit price and no amount is not goods - but only for a customer whose
    invoices actually print such lines.

    Measured on production, 11 Dec 2026: the same rule applied to EVERYONE would drop 57 rows,
    and the biggest shares are real goods that merely lost their price in the read - 20 on
    Foxconn ("DIODE TVS 26V 600W"), 9 on Auto CNC, 3 on Juniper ("550W COMPACT AC AFO POWER
    SUPPLY"). Nokia's own share is ONE row, "PRODUCT CONFIGURATION ITEM", across 445 jobs and
    4,981 lines.
    """
    from app.core.returnable_defaults import drops_unpriced_lines

    # Nokia, by name - its Air Import invoice says "Nokia Solutions and Networks Oy"
    assert drops_unpriced_lines(["Nokia Solutions and Networks Oy"], [])
    assert drops_unpriced_lines(["NOKIA SOLUTIONS AND NETWORKS INDIA"], [])
    # Allison, by its crate rules rather than by name
    assert drops_unpriced_lines(["Allison Transmission"], [_CrateRule()])
    # ...and NOT once those rules are gone: the crate table was the reason
    assert not drops_unpriced_lines(["Allison Transmission"], [])
    # everyone else keeps every line
    for other in ("FOXCONN TECHNOLOGY (INDIA) PRIVATE LIMITED",
                  "Juniper Networks Solution India Pvt",
                  "AUTO CNC MACHINING LTD",
                  "TEREX INDIA PRIVATE LIMITED",
                  "SEG AUTOMOTIVE INDIA PRIVATE LIMITED"):
        assert not drops_unpriced_lines([other], []), other
    # a single word is never a company, and a nameless document decides nothing
    assert not drops_unpriced_lines(["Nokia"], [])
    assert not drops_unpriced_lines([""], [])
    assert not drops_unpriced_lines([], [_CrateRule()])
