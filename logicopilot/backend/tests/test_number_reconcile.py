"""European number format on invoices (JOB-5B0B6D): '1.450 PC  2,83  4.103,50' = 1450 x 2.83 =
4103.50 - the same model returned it as printed in one run and converted in the next."""
from app.core.extraction import number_readings, reconcile_row_numbers, reconcile_total

ROW = ("item_quantity", "item_unit_price", "product_amount")


def _settle(q, p, a):
    row = dict(zip(ROW, (q, p, a)))
    reconcile_row_numbers([row])
    return tuple(row[k] for k in ROW)


def test_european_as_printed_is_converted():
    assert _settle("1.450", "2,83", "4.103,50") == ("1450", "2.83", "4103.50")
    assert _settle("1.450", "2,83", "4103,50") == ("1450", "2.83", "4103.50")


def test_half_converted_reading_is_settled_by_the_arithmetic():
    assert _settle("1.450", "2.83", "4103.50") == ("1450", "2.83", "4103.50")
    assert _settle("1,450", "2.83", "4,103.50") == ("1450", "2.83", "4103.50")


def test_already_standard_and_real_small_quantities_are_left_alone():
    assert _settle("1450", "2.83", "4103.50") == ("1450", "2.83", "4103.50")
    assert _settle("1.450", "2.83", "4.10") == ("1.450", "2.83", "4.10")
    assert _settle("30000", "0.012000", "360.00") == ("30000", "0.012000", "360.00")


def test_codes_and_text_are_never_numbers():
    assert number_readings("8471.30.00") == []
    assert number_readings("ABC12") == []


def test_total_settled_by_the_lines_sum():
    assert reconcile_total("1.450", 1450.0) == "1450"
    assert reconcile_total("1.450", 1.45) == "1.450"
    assert reconcile_total("4.103,50", None) == "4103.50"
    assert reconcile_total("1.450", None) is None


# MAA/AI/39165 read 34 rows off a KPC invoice, converted every one of them, and still stored
# the document's own total as 7275 - because the invoice prints '7,275.000 KPC' and the comma
# makes that a ONE-WAY reading, so there was no ambiguity for the lines' sum to settle. The
# total then contradicted its own rows by a factor of a thousand. Production carries the same
# value today, and the row reading was never at fault.
def test_a_kpc_documents_own_total_follows_its_rows():
    assert reconcile_total("7,275.000", 7275000.0, kilo_pieces=True) == "7275000"


def test_the_thousandfold_reading_is_taken_only_when_the_lines_pick_it_out():
    # the lines say 7275, so the printed total already agrees with them - leave it alone
    assert reconcile_total("7,275.000", 7275.0, kilo_pieces=True) == "7275.000"
    # nothing to settle it against: never scale on the strength of the unit alone
    assert reconcile_total("7,275.000", None, kilo_pieces=True) is None
    # the lines' sum is neither reading - no answer, so the value stays as read
    assert reconcile_total("7,275.000", 99.0, kilo_pieces=True) is None


def test_a_document_with_no_kpc_on_it_is_untouched():
    assert reconcile_total("7,275.000", 7275000.0) == "7275.000"


def test_the_two_way_readings_that_already_worked_still_work():
    # '285.000' can be read two ways, and the lines' sum has always settled it. Offering the
    # thousand-fold reading as well must not turn one hit into two and lose the answer.
    assert reconcile_total("285.000", 285000.0, kilo_pieces=True) == "285000"
    assert reconcile_total("285.000", 285000.0) == "285000"
    assert reconcile_total("285.000", 285.0, kilo_pieces=True) == "285.000"
    assert reconcile_total("1.450", 1450.0, kilo_pieces=True) == "1450"
    assert reconcile_total("1.450", 1.45, kilo_pieces=True) == "1.450"


def test_a_total_that_is_not_a_number_is_still_left_alone():
    assert reconcile_total("N/A", 7275000.0, kilo_pieces=True) is None
    assert reconcile_total("", 7275000.0, kilo_pieces=True) is None
    assert reconcile_total(None, 7275000.0, kilo_pieces=True) is None


def test_an_already_converted_total_is_not_scaled_again():
    # run twice: the second pass sees 7275000, which already equals the lines' sum
    assert reconcile_total("7275000", 7275000.0, kilo_pieces=True) == "7275000"
