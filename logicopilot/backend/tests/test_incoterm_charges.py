"""RD-0016: a CIF invoice takes no miscellaneous charge."""
import pytest

from app.core import incoterm_charges as c


@pytest.mark.parametrize("term,freight,misc", [
    ("CIF", False, False), ("CIP", False, False), ("DAP", False, False), ("DDP", False, False), ("CFR", False, False),
    ("FOB", True, True), ("EXW", True, True), ("FCA", True, True)])
def test_the_charges_each_term_takes(term, freight, misc):
    assert c.CHARGES_BY_INCOTERM[term] == (freight, misc)


def test_the_terms_of_invoice_field_agrees():
    assert c.CHARGES_BY_TOI == {"FOB": (True, True), "C&F": (False, False), "C & F": (False, False),
                                "CNF": (False, False), "CIF": (False, False)}
