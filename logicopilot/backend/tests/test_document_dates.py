"""A document's own date read the implausible way round is swapped back; everything else is
left exactly as read (app/core/document_dates.py)."""
from datetime import date, datetime, timezone

from app.core.document_dates import is_document_date, own_number, received_day, settle_day_month

CAME_IN = date(2026, 12, 11)


def test_a_date_months_back_is_read_the_other_way_when_that_lands_just_before_the_job():
    # Printed 07-12-2026 by a supplier that writes day first; read month first.
    assert settle_day_month("Invoice Date", "12-Jul-2026", CAME_IN) == "07-Dec-2026"
    # The packing list carries the same invoice date and gets the same answer.
    assert settle_day_month("invoice_date", "12-Jul-2026", CAME_IN) == "07-Dec-2026"


def test_a_date_in_the_future_is_read_the_other_way():
    # A waybill printed 11/12/2026 meaning 12 November (month first), read day first as
    # 11 December - a month after the job came in.
    assert settle_day_month("HBL Date", "11-Dec-2026", date(2026, 11, 13)) == "12-Nov-2026"


def test_a_plausible_reading_is_never_touched():
    # Juniper prints month first: 09/02/2026 is 2 September, read so, on a job of 30 Nov.
    assert settle_day_month("Invoice Date", "02-Sep-2026", date(2026, 11, 30)) == "02-Sep-2026"
    # Day first and right.
    assert settle_day_month("Invoice Date", "07-Dec-2026", CAME_IN) == "07-Dec-2026"
    # Kamaya: 11.12.2026 is 12 November, both readings near the job - the AI's is kept.
    assert settle_day_month("Invoice Date", "12-Nov-2026", CAME_IN) == "12-Nov-2026"


def test_left_alone_when_the_other_reading_is_no_better():
    # Both readings far back: an old invoice is old either way.
    assert settle_day_month("Invoice Date", "03-Feb-2026", CAME_IN) == "03-Feb-2026"
    # Only one way to read it: a day above 12, or day and month the same.
    assert settle_day_month("Invoice Date", "25-Jun-2026", CAME_IN) == "25-Jun-2026"
    assert settle_day_month("Invoice Date", "05-May-2026", CAME_IN) == "05-May-2026"


def test_only_a_documents_own_date_is_judged():
    for label in ("ETA", "Due Date", "Licence Expiry Date", "Shipment Date", "Product Description"):
        assert settle_day_month(label, "12-Jul-2026", CAME_IN) == "12-Jul-2026"
    assert is_document_date("HAWB Date") and is_document_date("MBL Date")
    assert is_document_date("  invoice   DATE ") and not is_document_date("Invoice Number")


def test_the_value_keeps_the_form_it_came_in():
    assert settle_day_month("Invoice Date", "12-07-2026", CAME_IN) == "07-12-2026"
    assert settle_day_month("Invoice Date", "2026-07-12", CAME_IN) == "2026-12-07"


def test_nothing_to_judge_by_leaves_it_alone():
    assert settle_day_month("Invoice Date", "12-Jul-2026", None) == "12-Jul-2026"
    assert settle_day_month("Invoice Date", "", CAME_IN) == ""
    assert settle_day_month("Invoice Date", None, CAME_IN) is None
    assert settle_day_month("Invoice Date", "not a date", CAME_IN) == "not a date"


def test_received_day_is_the_utc_calendar_day():
    assert received_day(datetime(2026, 12, 11, 5, 39, tzinfo=timezone.utc)) == CAME_IN
    assert received_day(datetime(2026, 12, 11, 5, 39)) == CAME_IN
    assert received_day(None) is None


def test_the_invoices_own_number_settles_a_date_the_calendar_cannot():
    """MAA/AI/39433: "Invoice Date 12/10/2026" on FVT20261210002 is 10 December. 12 October is inside
    the 90 days too, so only the number can tell."""
    came_in = date(2026, 12, 24)
    assert settle_day_month("Invoice Date", "12-Oct-2026", came_in, "FVT20261210002") == "10-Dec-2026"
    assert settle_day_month("Invoice Date", "12-Nov-2026", came_in, "EC261211FC") == "11-Dec-2026"
    assert settle_day_month("Invoice Date", "12-Oct-2026", came_in, "P347612-20261210") == "10-Dec-2026"


def test_a_number_that_agrees_or_says_nothing_leaves_the_date_as_read():
    came_in = date(2026, 12, 24)
    for number in ("FVT20261012002", "94306627", "", None, "7720261210", "1012202612",  # not at the start of the digits
                   "20261012-20261210"):                                                # says both
        assert settle_day_month("Invoice Date", "12-Oct-2026", came_in, number) == "12-Oct-2026", number
    # Another document's date is not the invoice's.
    assert settle_day_month("HBL Date", "12-Oct-2026", came_in, "FVT20261210002") == "12-Oct-2026"
    # The other reading must be believable by itself: a date after the job came in is not.
    assert settle_day_month("Invoice Date", "12-Oct-2026", date(2026, 11, 1), "FVT20261210002") == "12-Oct-2026"


def test_own_number_finds_the_documents_invoice_number():
    assert own_number({"Invoice Date": "12-Oct-2026", "invoice_no": " FVT20261210002 "}) == "FVT20261210002"
    assert own_number({"Invoice No": "", "Commercial Invoice No.": "X1"}) == "X1"
    assert own_number({"HAWB No": "1"}) == "" and own_number({}) == "" and own_number(None) == ""
