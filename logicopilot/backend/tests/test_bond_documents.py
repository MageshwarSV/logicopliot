"""The bond document pack: which warehouse a job is for, and where each value comes from.

Three forms are printed together for a warehoused import - a Note for Order, the transfer FORM
and a Space Certificate - and they mix three kinds of value: a customer's standing warehouse
details, what the job already knows, and the few that only exist after the bill of entry is
assessed. These tests hold the two decisions that can put the WRONG value on a customs form.
"""
from app.core import bond_documents
from app.core.bond_documents import (
    JOB_FIELDS, TYPED_FIELDS, choose_profile, consignee_from_values, pick_value)


class Warehouse:
    """Stands in for BondProfile - choose_profile reads only the code."""

    def __init__(self, warehouse_code, branch_label=""):
        self.warehouse_code = warehouse_code
        self.branch_label = branch_label


SRIPERUMBUDUR = Warehouse("CDL1R019", "Sriperumbudur")
DEVANAHALLI = Warehouse("", "Devanahalli")


def test_one_warehouse_needs_no_choosing():
    assert choose_profile([SRIPERUMBUDUR], "") is SRIPERUMBUDUR


def test_the_operators_choice_wins():
    assert choose_profile([SRIPERUMBUDUR, Warehouse("CDL1R036")], "CDL1R036").warehouse_code == "CDL1R036"


def test_two_warehouses_and_no_choice_picks_NEITHER():
    """Foxconn Hon Hai files against Sriperumbudur and against Devanahalli on DIFFERENT general
    bonds. Picking the first would print one branch's bond number on the other branch's
    declaration - the form prints blank instead, and the screen asks."""
    assert choose_profile([SRIPERUMBUDUR, DEVANAHALLI], "") is None


def test_a_choice_that_no_longer_exists_picks_nothing():
    """The warehouse was switched off, or the code was corrected. Blank, never a stand-in."""
    assert choose_profile([SRIPERUMBUDUR], "GONE") is None


def test_no_warehouse_at_all_is_not_an_error():
    assert choose_profile([], "") is None
    assert choose_profile([], "CDL1R019") is None


def test_a_blank_copy_of_a_field_never_beats_a_filled_one():
    """The HBL number is marked on the bill of lading AND copied onto the invoice and the
    packing list, and the copies often come back empty."""
    values = {"Gross Wt Unit": "", "Gross Weight Unit": "KGS"}
    assert pick_value(values, ("Gross Wt Unit", "Gross Weight Unit")) == "KGS"


def test_whitespace_only_is_blank():
    assert pick_value({"HBL No": "   "}, ("HBL No",)) == ""


def test_a_field_nothing_has_comes_back_empty_not_missing():
    assert pick_value({}, ("HBL No",)) == ""


def test_the_assessment_values_are_typed_never_read_from_the_job():
    """They come off the bill of entry after filing; the job only has the INVOICE value, and
    an invoice value printed as an assessable value is a wrong declaration."""
    for field in ("be_no", "be_date", "assessable_value", "duty_amount"):
        assert field in TYPED_FIELDS
        assert field not in JOB_FIELDS


def test_the_job_supplies_what_it_actually_knows():
    for field in ("hbl_no", "invoice_no", "invoice_date", "packages", "gross_weight"):
        assert field in JOB_FIELDS


class Value:
    """Stands in for JobFieldValue - consignee_from_values reads only these four."""

    def __init__(self, label_name, extracted_value="", corrected_value="", row_index=None):
        self.label_name = label_name
        self.extracted_value = extracted_value
        self.corrected_value = corrected_value
        self.row_index = row_index


def test_the_erp_name_is_preferred_over_the_documents():
    """One customer prints its name a dozen ways; the ERP master holds it once."""
    values = [Value("consignee_full_name", "ALLISON TRANSMISSION INDIA PVT. LTD"),
              Value("ERP Consignee Name", "ALLISON TRANSMISSION INDIA PVT LTD")]
    assert consignee_from_values(values) == "ALLISON TRANSMISSION INDIA PVT LTD"


def test_the_document_name_answers_when_the_erp_has_none():
    values = [Value("ERP Consignee Name", ""),
              Value("consignee_full_name", "TEREX INDIA PRIVATE LIMITED")]
    assert consignee_from_values(values) == "TEREX INDIA PRIVATE LIMITED"


def test_a_correction_beats_what_was_read():
    values = [Value("ERP Consignee Name", "WRONG", corrected_value="RIGHT")]
    assert consignee_from_values(values) == "RIGHT"


def test_a_line_item_is_never_the_consignee():
    """Per-line values carry a row_index and have nothing to do with who the job is for."""
    assert consignee_from_values([Value("ERP Consignee Name", "X", row_index=3)]) == ""


def test_no_consignee_is_empty_not_an_error():
    assert consignee_from_values([]) == ""


class Db:
    """Enough of a session for the two gates: the tenant switch and the warehouse lookup."""

    def __init__(self, on):
        self.on = on

    def query(self, *_a, **_k):
        return self

    def filter(self, *_a, **_k):
        return self

    def order_by(self, *_a, **_k):
        return self

    def all(self):
        return []          # this tenant has no bonded warehouse on file at all

    def scalar(self):
        return self.on


def test_the_switch_off_means_no_button_whatever_the_warehouses(monkeypatch):
    """A customer that HAS a bonded warehouse still gets nothing while the feature is off."""
    monkeypatch.setattr(bond_documents, "profiles_for",
                        lambda db, t, c: [Warehouse("CDL1R036")])
    assert bond_documents.has_profile(Db(False), "t1", "FLEX") is False


def test_the_switch_on_still_needs_a_warehouse():
    """On, but this customer has none - the pack would have no bond, warehouse or licence."""
    assert bond_documents.has_profile(Db(True), "t1", "TEREX INDIA PRIVATE LIMITED") is False


def test_on_and_a_warehouse_is_the_only_combination_that_shows_it(monkeypatch):
    monkeypatch.setattr(bond_documents, "profiles_for",
                        lambda db, t, c: [Warehouse("CDL1R036")])
    assert bond_documents.has_profile(Db(True), "t1", "FLEX") is True
