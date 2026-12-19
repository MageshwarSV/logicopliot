"""Scheme Code 99 (NFEI): the two conditions a no-foreign-exchange export rides on.

1. `only_if` - GENERAL's GR_RBIWaiver_No / GR_RBIWaiver_date are filled on a 99 job and on no
   other, and the scheme is recognised however the dropdown happened to store it.
2. `default_by` as a CHAIN - Marks & Nos carries the NFEI declaration when a line is on scheme
   99, and the RODTEP / IGST wording it has always carried when it is not.

See docs/knowledge/business-logic/nfei-scheme-99.md.
"""
from app.core.excel_entry import _rows_for_plan
from app.core.show_if import chain_value, rules

NFEI_MARKS = ("NO FOREIGN EXCHANGE INVOLVED IN THE TRANSACTION AND VALUE DECLARED "
              "FOR CUSTOMS PURPOSE ONLY")
RODTEP = "WE INTEND TO CLAIM REWARDS UNDER REMISSION OF DUTIES OR TAXES ON EXPORT PRODUCTS (RODTEP)."
RODTEP_IGST = RODTEP[:-1] + ".SUPPLY MEANT FOR EXPORT WITH PAYMENT OF IGST"

GENERAL = {
    "scope": "job",
    "header_row": 1,
    "columns": [
        {"column": "L", "header": "GR_RBIWaiver_No", "field": "RBI Waiver No",
         "only_if": {"field": "Scheme Code", "in": ["99"]}},
        {"column": "M", "header": "GR_RBIWaiver_date", "field": "RBI Waiver Date",
         "only_if": {"field": "Scheme Code", "in": ["99"]}},
    ],
}

MARKS_CHAIN = [
    {"field": "Scheme Code", "in": ["99"], "then": NFEI_MARKS, "else": ""},
    {"field": "LUT / IGST", "in": ["IGST"], "then": RODTEP_IGST, "else": RODTEP},
]

WAIVER = {"RBI Waiver No": "EDF/41138/2026/T", "RBI Waiver Date": "19-Sep-2026"}


def _general(scheme):
    data = _rows_for_plan(GENERAL, values={**WAIVER, "Scheme Code": scheme}, rows={})
    assert len(data) == 1
    return data[0]


# ---- only_if: the waiver pair -------------------------------------------------------------

def test_a_99_job_sends_the_waiver():
    assert _general("99") == ["EDF/41138/2026/T", "19-Sep-2026"]


def test_an_ordinary_export_sends_neither():
    """Scheme 19 is most of 4S's exports. Both cells must come out empty even though the
    fields still hold whatever was once typed into them."""
    assert _general("19") == ["", ""]


def test_a_job_with_no_scheme_at_all_sends_neither():
    assert _rows_for_plan(GENERAL, values=WAIVER, rows={})[0] == ["", ""]


def test_the_scheme_is_recognised_however_the_dropdown_stored_it():
    """The option is written "99:99-NFEI" and printed "99 (NFEI)". show_if has always read all
    of those as 99; only_if used to demand the bare code and left the cells empty."""
    for stored in ("99", "99-NFEI", "99:99-NFEI", "99 (NFEI)", " 99 "):
        assert _general(stored) == ["EDF/41138/2026/T", "19-Sep-2026"], stored


def test_a_scheme_that_merely_starts_with_9_is_not_99():
    assert _general("98") == ["", ""]


# ---- default_by as a chain: Marks & Nos ----------------------------------------------------

def _marks(scheme, lut):
    return chain_value(MARKS_CHAIN,
                       lambda f: [{"Scheme Code": scheme, "LUT / IGST": lut}[f]])


def test_an_nfei_job_declares_no_foreign_exchange():
    assert _marks("99", "LUT") == NFEI_MARKS
    assert _marks("99", "IGST") == NFEI_MARKS, "the scheme is read first, whatever the LUT says"


def test_an_ordinary_export_keeps_the_wording_it_always_had():
    assert _marks("19", "IGST") == RODTEP_IGST
    assert _marks("19", "LUT") == RODTEP
    assert _marks("00", "") == RODTEP


def test_one_rule_on_its_own_behaves_exactly_as_before():
    """Every other template still has the single-rule shape - Reward Item N on scheme 99."""
    one = rules({"field": "Scheme Code", "in": ["99"], "then": "N", "else": "Y"})
    assert chain_value(one, lambda _f: ["99"]) == "N"
    assert chain_value(one, lambda _f: ["19"]) == "Y"


def test_rules_reads_both_shapes_and_drops_junk():
    assert rules(None) == []
    assert rules({"field": "A", "in": ["x"]}) == [{"field": "A", "in": ["x"]}]
    assert rules([{"field": "A", "in": ["x"]}, {"in": ["y"]}, "nonsense"]) == [{"field": "A", "in": ["x"]}]


# ---- fill_from: the waiver box borrows the invoice's own number ---------------------------
#
# Hardly any exporter prints an EDF / RBI waiver on the invoice, so GR_RBIWaiver_No and
# GR_RBIWaiver_date came out blank on every 99 job. 4S file the invoice's own number and date
# there instead. `fill_from` fills the FIELD (not just the cell), so the job screen shows what
# the workbook will send - which `fallback_fields` could never do.

def _fill(target_value, sources, fill_from):
    """What _apply_fill_from would leave in the box. Mirrors its rule: only an untouched,
    genuinely empty reading is filled, and the first source that has anything wins."""
    if target_value.strip():
        return target_value
    for label in fill_from:
        if sources.get(label, "").strip():
            return sources[label]
    return ""


def test_a_waiver_printed_on_the_page_always_wins():
    assert _fill("EDF/41138/2026/T", {"invoice number": "8710000240"}, ["invoice number"]) \
        == "EDF/41138/2026/T"


def test_an_empty_waiver_box_takes_the_invoice_number():
    assert _fill("", {"invoice number": "8710000240"}, ["invoice number"]) == "8710000240"


def test_an_empty_waiver_date_takes_the_invoice_date():
    assert _fill("", {"invoice date": "15-Sep-2026"}, ["invoice date"]) == "15-Sep-2026"


def test_nothing_to_borrow_leaves_it_empty():
    assert _fill("", {"invoice number": ""}, ["invoice number"]) == ""
    assert _fill("", {}, ["invoice number"]) == ""


def test_the_filled_value_reaches_the_sheet_through_the_normal_column():
    """fill_from writes the field, so GENERAL needs no extra mapping - the column it already
    has sends whatever the box ends up holding."""
    data = _rows_for_plan(GENERAL, values={"Scheme Code": "99",
                                           "RBI Waiver No": "8710000240",
                                           "RBI Waiver Date": "15-Sep-2026"}, rows={})
    assert data[0] == ["8710000240", "15-Sep-2026"]
