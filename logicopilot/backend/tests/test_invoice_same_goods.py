"""The same goods on two numbered invoices of one job (app/core/invoice_same_goods.py)."""
from unittest.mock import patch

import pytest

from app.core.excel_entry import LINE_SET_KEY, SET_VALUES_KEY
from app.core.invoice_same_goods import same_goods_twice, same_number_misread

DUBAI, ZHUHAI = "TYCO ELECTRONICS MIDDLE EAST FZE", "Tyco Electronics (Zhuhai) Ltd."
PART = "CIS1-29-102889-01"


def _rows(*invoices):
    """(number, date, seller, [(part, pieces, money)]) per invoice -> the line-up the ERP is sent."""
    rows = {SET_VALUES_KEY: [{"Invoice No": n, "Invoice Date": d, "shipper": s} for n, d, s, _l in invoices],
            LINE_SET_KEY: [], "Customer Part code": [], "item_quantity": [], "product_amount": []}
    for i, (_n, _d, _s, lines) in enumerate(invoices, start=1):
        for part, pieces, money in lines:
            for key, value in ((LINE_SET_KEY, str(i)), ("Customer Part code", part), ("item_quantity", pieces),
                               ("product_amount", money)):
                rows[key].append(value)
    return rows


def test_the_same_goods_billed_by_two_sellers():
    """MAA/AI/39259: 170,425.80 USD went to the ERP for 85,212.90 of goods."""
    rows = _rows(("3640028658", "18-Dec-2026", DUBAI, [(PART, "3285", "85212.90")]),
                 ("3670037101", "17-Dec-2026", ZHUHAI, [(PART, "3,285", "85,212.9")]))
    said, = same_goods_twice(rows)
    assert "3640028658 and 3670037101" in said and DUBAI in said and ZHUHAI in said


def test_one_invoice_printed_four_times_and_read_four_ways_is_one_message():
    """MAA/AI/39646."""
    line = [("LOCTITE 7387", "2028", "1793.99")]
    rows = _rows(*((n, "14-Dec-2026", "Renfrewshire Electronics Limited", line) for n in (
        "REL14122026FXINCH", "REL14122026FXTNCH", "REL14122026XINCH", "REI14122026FXINCH")))
    said, = same_goods_twice(rows)
    assert all(n in said for n in ("REL14122026FXINCH", "REL14122026FXTNCH", "REL14122026XINCH", "REI14122026FXINCH"))


def test_real_invoices_for_the_same_reel_are_never_held():
    avnet, line = "Avnet Asia Pte Ltd", [("72-3383-01", "1000", "4410.00")]
    for a, b in (("1182963121", "1182963122"), ("118296455", "1182964569"), ("S18796335", "S18796338"),
                 ("23197648100", "S18796342"), ("724261800", "650144396176359708")):
        assert same_goods_twice(_rows((a, "15-Dec-2026", avnet, line), (b, "15-Dec-2026", avnet, line))) == []


def test_two_sellers_with_different_goods_or_figures_are_two_invoices():
    one = ("A100001", "17-Dec-2026", DUBAI, [(PART, "3285", "85212.90")])
    for lines in ([(PART, "3285", "85212.91")], [(PART, "3284", "85212.90")], [("OTHER-1", "3285", "85212.90")],
                  [(PART, "", "85212.90")], [(PART, "3285", "85212.90"), (PART, "1", "1.00")], []):
        assert same_goods_twice(_rows(one, ("B200002", "17-Dec-2026", ZHUHAI, lines))) == []


def test_one_company_spelt_two_ways_is_one_seller():
    line = [("CIS1-12-4965-01", "10", "119.00")]
    rows = _rows(("689959898", "10-Dec-2026", "Vishay Electronic GmbH", line),
                 ("689196877", "10-Dec-2026", "Vishay Elektronik GmbH", line))
    assert same_goods_twice(rows) == []


def test_a_job_with_one_invoice_or_no_lines_says_nothing():
    assert same_goods_twice({}) == []
    assert same_goods_twice(_rows(("A100001", "17-Dec-2026", DUBAI, [(PART, "1", "1.00")]))) == []


@pytest.mark.parametrize("a, b, same", [
    ("BAH202600000081", "BAH2026000000081", True),      # MAA/AI/38299: a zero lost
    ("REL14122026FXINCH", "REI14122026FXINCH", True),
    ("REL14122026FXINCH", "REL14122026XINCH", True),
    ("INV-1234A", "INV-1234B", False),                  # a series by its ending
    ("INV-1234", "INV-1235", False), ("INV-1234", "INV-1324", False),
    ("INV-1234", "INV-12345", False),                   # the ending again
    ("1234", "124", False), ("INV-1234", "INV 1234", False)])
def test_when_two_numbers_are_one_number_read_differently(a, b, same):
    assert same_number_misread(a, b) is same and same_number_misread(b, a) is same


def test_auto_erp_leaves_the_job_for_a_person(db_session):
    from app.core.auto_erp import maybe_auto_submit
    from tests.test_auto_erp_submission import _setup

    _t, _g, job = _setup(db_session)
    rows = _rows(("3640028658", "18-Dec-2026", DUBAI, [(PART, "3285", "85212.90")]),
                 ("3670037101", "17-Dec-2026", ZHUHAI, [(PART, "3285", "85212.90")]))
    with patch("app.api.v1.jobs.entry_values_and_rows", return_value=({}, rows)), \
            patch("app.api.v1.jobs._kick_off_real_erp_submission") as kick:
        assert maybe_auto_submit(db_session, job) is False
        assert not kick.called
    assert "3640028658 and 3670037101" in job.auto_erp_note and job.auto_erp_submitted is not True
