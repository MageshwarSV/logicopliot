"""Returnable packaging per SITE, not just per customer.

Allison ship crates from Bangalore and not from Chennai, under ONE ERP consignee name
("ALLISON TRANSMISSION INDIA PVT LTD"). Only the importer branch tells the two apart -
"ORAGADAM" is the Chennai plant - so Chennai was declaring crates it does not ship.
"""
from app.core.returnable_defaults import (
    may_skip_once_branch_known, rules_for, skips_crates,
)

ALLISON = "ALLISON TRANSMISSION INDIA PVT LTD"


class R:
    """A stand-in for ReturnableRowDefault - the matchers take plain objects."""
    def __init__(self, consignee="", branch="", label="", value="", skip=False, active=True):
        self.consignee_key, self.branch_key = consignee, branch
        self.label_name, self.value_pattern = label, value
        self.skip_rows, self.is_active, self.always_apply = skip, active, True


WORDING = [
    R(ALLISON, "", "product_description", "DURABLE CONTAINERS"),
    R(ALLISON, "", "product quantity type", "NOS"),
]
NO_CRATES_AT_CHENNAI = R(ALLISON, "ORAGADAM", skip=True)


# ---- the rule the customer asked for -----------------------------------------------------

def test_chennai_declares_no_crates():
    assert skips_crates(WORDING + [NO_CRATES_AT_CHENNAI], ALLISON, "ORAGADAM") is True


def test_bangalore_still_declares_them():
    """The whole point: only Chennai is named, so every other site is untouched."""
    assert skips_crates(WORDING + [NO_CRATES_AT_CHENNAI], ALLISON, "BANGALORE") is False
    assert len(rules_for(WORDING + [NO_CRATES_AT_CHENNAI], ALLISON, "BANGALORE")) == 2


def test_another_customer_at_the_same_branch_is_untouched():
    assert skips_crates(WORDING + [NO_CRATES_AT_CHENNAI], "FLOWSERVE INDIA", "ORAGADAM") is False


def test_the_branch_is_matched_the_forgiving_way():
    for spelling in ("ORAGADAM", "oragadam", " Oragadam "):
        assert skips_crates([R(ALLISON, "ORAGADAM", skip=True)], ALLISON, spelling) is True


def test_a_stopped_rule_does_nothing():
    assert skips_crates([R(ALLISON, "ORAGADAM", skip=True, active=False)], ALLISON, "ORAGADAM") is False


# ---- holding the wording back until the branch is known ----------------------------------

def test_an_unknown_branch_is_held_back_when_a_site_might_skip():
    """Renaming first would be a trap: once a line reads "DURABLE CONTAINERS" the marker is
    gone and it can never be recognised as a crate again."""
    assert may_skip_once_branch_known(WORDING + [NO_CRATES_AT_CHENNAI], ALLISON) is True


def test_nothing_is_held_back_for_a_customer_with_no_skip_rule():
    assert may_skip_once_branch_known(WORDING, ALLISON) is False


# ---- every template written before branches existed is unchanged -------------------------

def test_rules_with_no_branch_still_apply_everywhere():
    for branch in ("", "ORAGADAM", "BANGALORE", "anything"):
        assert len(rules_for(WORDING, ALLISON, branch)) == 2


def test_a_branch_rule_beats_the_customer_wide_one_for_that_field():
    special = R(ALLISON, "BANGALORE", "product_description", "BANGALORE CRATES")
    picked = {r.label_name: r for r in rules_for(WORDING + [special], ALLISON, "BANGALORE")}
    assert picked["product_description"].value_pattern == "BANGALORE CRATES"
    picked_chn = {r.label_name: r for r in rules_for(WORDING + [special], ALLISON, "ORAGADAM")}
    assert picked_chn["product_description"].value_pattern == "DURABLE CONTAINERS"


def test_a_skip_rule_is_never_mistaken_for_a_field_rule():
    assert rules_for([NO_CRATES_AT_CHENNAI], ALLISON, "ORAGADAM") == []
