"""The ERP Branch goes to FTWZ when the paperwork says the goods land in one."""
from types import SimpleNamespace

from app.core import erp_branch_rules as rules

OPTIONS = ["Bangalore", "Chennai", "Chennai FTWZ", "Cochin", "Hyderabad", "Mumbai",
           "Tuticorin", "Visakhapatnam"]

# Straight off MAA/AI/36158/26-27's air waybill and invoice (production, 4 Dec 2026).
AWB_TEXT = """Consignee's Name and Address Consignee's Account Number
4S LOGISTIC SOLUTIONS PVT LTD
A/C ASCENTRADE INDIA PRIVATE LIMITED
ADD:J.MATADEE FREE TRADE ZONE, UNIT NO SG12 01ST FLOOR,
MANNUR VALARPURAM VILLAGE,PERAMBAKKAM ROAD,
SRIPERUMBUDUR TALUK,KANCHEEPURAM DISTRICT 602105
"""

INVOICE_TEXT = """4S Logistic solutions Pvt Ltd
A/C ASCENTRADE INDIA PRIVATE LIMITED
J.Matadee Free Trade Zone, Unit No SG12 01St Floor, Mannur Valarpuram
"""

# An ordinary import: the consignee is the importer, at its own address.
PLAIN_TEXT = """Consignee's Name and Address
BUCCI INDUSTRIES INDIA PRIVATE LIMITED
PLOT NO 34, SIPCOT INDUSTRIAL PARK, IRUNGATTUKOTTAI
SRIPERUMBUDUR, KANCHEEPURAM 602117
"""


def field(options=OPTIONS):
    return SimpleNamespace(fixed_options=options, hardcoded_value="Chennai")


# --------------------------------------------------------------- the two marks

def test_the_free_trade_zone_address_is_enough():
    assert rules.ftwz_reason("ADD:J.MATADEE FREE TRADE ZONE, UNIT NO SG12") == \
        "the consignee address names a free trade zone"


def test_the_forwarder_account_line_is_enough():
    """4S consigns to its own FTWZ unit, and the customer's own address is somewhere else."""
    text = "4S LOGISTIC SOLUTIONS PVT LTD\nA/C ASCENTRADE INDIA PRIVATE LIMITED"
    assert rules.ftwz_reason(text) == "the consignee is a 4S Logistics A/C line"


def test_free_trade_warehousing_zone_spelt_out():
    assert rules.ftwz_reason("UNIT 5, FREE TRADE WAREHOUSING ZONE, SRIPERUMBUDUR")


def test_odd_ocr_spacing_still_reads():
    assert rules.ftwz_reason("J. MATADEE  FREE  TRADE   ZONE")
    assert rules.ftwz_reason("4 S  LOGISTIC SOLUTIONS PVT LTD A / C ASCENTRADE")


def test_lower_case_reads():
    assert rules.ftwz_reason(INVOICE_TEXT)


def test_an_ordinary_import_is_not_ftwz():
    assert rules.ftwz_reason(PLAIN_TEXT) is None


def test_no_text_is_not_ftwz():
    assert rules.ftwz_reason("") is None
    assert rules.ftwz_reason(None) is None
    assert rules.ftwz_reason("   ") is None


def test_a_distant_ac_does_not_reach_back_to_the_forwarder():
    """An "A/C" far below the forwarder's name is a different thing (an account number box)."""
    text = ("4S LOGISTIC SOLUTIONS PVT LTD\n"
            "SOME OTHER LINE\nAND ANOTHER\nAND ANOTHER AGAIN\nA/C 123456")
    assert rules.ftwz_reason(text) is None


# --------------------------------------------------------------- choosing the option

def test_the_option_is_taken_from_the_template_not_written_here():
    assert rules.ftwz_option(OPTIONS) == "Chennai FTWZ"
    assert rules.ftwz_option(["Bangalore", "COIMBATORE ftwz unit"]) == "COIMBATORE ftwz unit"


def test_a_field_with_no_ftwz_option_is_left_alone():
    """Every other hardcoded field on every template - the rule must not touch them."""
    assert rules.ftwz_option(["Bangalore", "Chennai"]) is None
    assert rules.branch_for(field(["Bangalore", "Chennai"]), AWB_TEXT) is None
    assert rules.branch_for(field(None), AWB_TEXT) is None
    assert rules.branch_for(field("not a list"), AWB_TEXT) is None


# --------------------------------------------------------------- end to end

def test_the_real_air_waybill_sets_the_branch():
    assert rules.branch_for(field(), AWB_TEXT) == (
        "Chennai FTWZ", "the consignee is a 4S Logistics A/C line")


def test_the_real_invoice_sets_the_branch():
    option, _why = rules.branch_for(field(), INVOICE_TEXT)
    assert option == "Chennai FTWZ"


def test_an_ordinary_job_keeps_its_default():
    assert rules.branch_for(field(), PLAIN_TEXT) is None


def test_a_free_trade_zone_without_the_forwarder_still_fires():
    """Rule 1 alone - a customer consigned directly into an FTWZ unit."""
    text = "CONSIGNEE: WIDGET INDIA PVT LTD\nUNIT 9, ARSHIYA FREE TRADE ZONE, PANVEL"
    assert rules.branch_for(field(), text) == (
        "Chennai FTWZ", "the consignee address names a free trade zone")
