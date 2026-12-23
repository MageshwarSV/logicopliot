"""Printed-value check for Invoice No / Invoice Date (app/core/printed_check.py).

Cases from 4S Air Import, 23 Dec 2026: a page-picture read dropped a digit (MAA/AI/39114,
39139), added a slash (BLR/AI/4505) or turned 21.12.2026 into 12-Dec-2026; a value whose
printed form lacks a prefix (MAA/AI/39056: IY26120310 read, 26120310 printed) must stay unsure.
No AI, no database.
"""
from app.core.printed_check import (CORRECTED, NOT_CHECKED, OK, UNSURE, check, check_date,
                                    check_number, flagged, kind_of)

# A real page has more text than a scan's stray line: every sample carries this filler.
PAD = ("\nSeller: ACME ELECTRONICS MANUFACTURING CO LTD, Plot 22 Industrial Park, Shenzhen\n"
       "Buyer: SAMPLE IMPORTS INDIA PRIVATE LIMITED, Chennai 600032, Tamil Nadu, India\n"
       "Terms: FCA Shenzhen  Payment: 30 days net  Currency: USD\n")

INVOICE = PAD + """
TAX INVOICE                         Invoice No: 1182966552
Invoice Date : 21.12.2026           PO Ref: 4500123456
Ship to: NOKIA SOLUTIONS AND NETWORKS INDIA   Due date 20.01.2027
Total USD 12,450.00
"""


def test_labels_checked():
    assert kind_of("Invoice No") == "number"
    assert kind_of("invoice number") == "number"
    assert kind_of("Invoice Date") == "date"
    assert kind_of("invoice date") == "date"
    assert kind_of("HAWB No") is None
    assert check("Gross Weight", "12", INVOICE) is None


def test_number_printed_is_ok():
    assert check_number("1182966552", INVOICE).status == OK
    # spaces inside the read value do not matter
    assert check_number("1182 966552", INVOICE).status == OK


def test_number_missing_digit_corrected():
    r = check_number("118296552", INVOICE)
    assert r.status == CORRECTED
    assert r.value == "1182966552"
    assert "118296552" in r.note and "1182966552" in r.note


def test_number_wrong_digit_corrected():
    r = check_number("1182965552", INVOICE)
    assert (r.status, r.value) == (CORRECTED, "1182966552")


def test_slash_difference_uses_printed_form():
    text = "Invoice No. OP/I321323   Date 19-12-2026" + PAD
    r = check_number("OP/I/321323", text)
    assert (r.status, r.value) == (CORRECTED, "OP/I321323")


def test_prefix_only_difference_stays_unsure():
    text = "INVOICE NO 26120310  DATE 10.12.2026" + PAD
    r = check_number("IY26120310", text)
    assert r.status == UNSURE
    assert r.value == "IY26120310"


def test_number_not_on_page_unsure_kept():
    r = check_number("ZX99887766", INVOICE)
    assert (r.status, r.value) == (UNSURE, "ZX99887766")
    assert "not found" in r.note


def test_two_close_numbers_unsure():
    text = "Invoice 1182966552 Credit note 1182966553" + PAD
    r = check_number("1182966554", text)
    assert r.status == UNSURE
    assert r.value == "1182966554"


def test_scan_not_checked():
    assert check_number("1182966552", "").status == NOT_CHECKED
    assert check_number("1182966552", "   \n").value == "1182966552"
    assert check_date("21-Dec-2026", None).status == NOT_CHECKED


def test_short_number_left_alone():
    assert check_number("1234", INVOICE).status == OK


def test_date_printed_is_ok():
    assert check_date("21-Dec-2026", INVOICE).status == OK
    assert check_date("21.12.2026", INVOICE).status == OK


def test_date_day_digits_swapped_corrected_same_format():
    r = check_date("12-Dec-2026", INVOICE)
    assert (r.status, r.value) == (CORRECTED, "21-Dec-2026")


def test_date_month_name_first_on_page():
    text = "Inv_date Dec,21,2026  Invoice # 77881" + PAD
    assert check_date("21-Dec-2026", text).status == OK
    r = check_date("12-Dec-2026", text)
    assert (r.status, r.value) == (CORRECTED, "21-Dec-2026")


def test_date_unrelated_unsure():
    r = check_date("03-Mar-2026", INVOICE)
    assert (r.status, r.value) == (UNSURE, "03-Mar-2026")


def test_date_label_breaks_a_tie():
    text = "Order date 22.11.2026\nInvoice Date: 21.12.2026\nShipped 11.12.2026" + PAD
    r = check_date("12-12-2026", text)
    # 22.11? no. 21.12 (day digits) and 11.12 (one digit) are both close; the one after the
    # Invoice Date label wins.
    assert (r.status, r.value) == (CORRECTED, "21-12-2026")


def test_date_no_date_on_page_unsure():
    assert check_date("21-Dec-2026", "INVOICE 1182966552 TOTAL 100" + PAD).status == UNSURE


def test_flagged_reads_job_notes():
    notes = {"printed_check": {
        "d1|Invoice No": {"status": CORRECTED, "label": "Invoice No", "note": "x"},
        "d2|Invoice No": {"status": NOT_CHECKED, "label": "Invoice No"},
        "d3|Invoice Date": {"status": UNSURE, "label": "Invoice Date", "note": "y"},
    }, "held": True}
    assert [e["status"] for e in flagged(notes)] == [CORRECTED, UNSURE]
    assert flagged(None) == [] and flagged({}) == []


class _Job:
    reference = "JOB-TEST"

    def __init__(self):
        self.attachment_notes = {"held": True}


class _Doc:
    def __init__(self, i, s=1):
        self.id, self.set_index = i, s


def test_job_hook_keeps_entry_and_clears_it_on_a_good_reread():
    from app.api.v1.jobs import _printed_check

    job = _Job()
    assert _printed_check(job, _Doc("d1"), "Invoice No", "118296552", INVOICE) == "1182966552"
    entry = job.attachment_notes["printed_check"]["d1|Invoice No"]
    assert entry["status"] == CORRECTED and entry["read"] == "118296552" and entry["set"] == 1
    assert job.attachment_notes["held"] is True
    # re-read: now right -> the entry goes
    assert _printed_check(job, _Doc("d1"), "Invoice No", "1182966552", INVOICE) == "1182966552"
    assert job.attachment_notes["printed_check"] == {}
    # other fields are untouched
    assert _printed_check(job, _Doc("d1"), "HAWB No", "XYZ", INVOICE) == "XYZ"


def test_almost_no_text_is_a_scan():
    # MAA/AI/39075: 84 characters of stray text on a scanned invoice
    stray = "PackageID: 1ZR08J816644886172 ShipmentID: R08J81GVGZ8  22.12.2026"
    assert check_number("UCC-QC0155", stray).status == NOT_CHECKED
    assert check_date("21-Dec-2026", stray).status == NOT_CHECKED


def test_year_first_single_digit_day():
    # JOB-F40F75: "Date:2026/12/8"
    text = "Commercial invoice\nDate:2026/12/8\nInvoice NO.:JYD20261208002" + PAD
    assert check_date("08-Dec-2026", text).status == OK


def test_labelled_invoice_date_beats_a_one_digit_neighbour():
    # MAA/AI/39139 set 31: the label's date is the fix ...
    text = "Invoice \n1182963358\nInvoice Date  16.12.2026\nPage 1 of 1\n19.12.2026" + PAD
    assert check_date("12-Dec-2026", text).value == "16-Dec-2026"
    # ... and a ship date one digit away from the read value is not, when the page labels its
    # invoice date with another date
    text = "Invoice Date: 05.12.2026\nShipped 22.12.2026" + PAD
    assert check_date("21-Dec-2026", text).status == UNSURE
