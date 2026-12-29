"""What a job must not send to the ERP (app/core/entry_checks.py)."""
from types import SimpleNamespace as NS

from app.core.entry_checks import containers_in, export_lines


def _inv(s, total, *lines):
    out = [NS(set_index=s, row_index=None, label_name="total_amount", value=total)]
    for r, vals in enumerate(lines, 1):
        for label, v in zip(("description", "quantity", "Rate", "Product Amount"), vals):
            out.append(NS(set_index=s, row_index=r, label_name=label, value=v))
    return out


def _whole(label, v):
    return NS(set_index=None, row_index=None, label_name=label, value=v)


def test_packing_charges_go_to_their_own_invoice_and_are_no_product():
    fvs = (_inv(1, "39600.00", ("SHIM 5MM", "40.000", "934.00000", "37360.00"), ("Packing Charges", None, None, "2240.00"))
           + _inv(2, "31400.00", ("SHIM 3MM", "40.000", "741.00000", "29640.00"), ("Packing Charges", None, None, "1760.00")))
    dead, own = export_lines(fvs + [_whole("Packing FOB Amount", "4000.00")], {1, 2})
    assert dead == {(1, 2), (2, 2)}
    assert own == {1: {"Packing FOB Amount": "2240.00"}, 2: {"Packing FOB Amount": "1760.00"}}
    # the job does not carry the charge anywhere else: the line stays, so no money is lost
    assert export_lines(fvs, {1, 2}) == (set(), {})


def test_text_under_a_garment_with_a_discount():
    fvs = (_inv(1, "930.52", ("ANORAK", "48.000", "20.46000", "982.08"), ("100PCT COTTON", "48.000", None, None))
           + _inv(2, "2486.52", ("SHIRT", "326.000", "8.05000", "2624.3")))
    dead, own = export_lines(fvs + [_whole("Discount Amount", "189.34")], {1, 2})
    assert dead == {(1, 2)}
    assert own == {1: {"Discount Amount": "51.56"}, 2: {"Discount Amount": "137.78"}}
    assert export_lines(fvs + [_whole("Discount Amount", "100.00")], {1, 2}) == (set(), {})


def test_a_product_whose_price_was_not_read_stays():
    fvs = _inv(1, "1500.00", ("FLANGE", "240", "4.64", "1113.60"), ("PIPE", "10", None, None))
    assert export_lines(fvs, {1}) == (set(), {})
    fvs = _inv(1, "1113.60", ("HEADING", None, None, None), ("FLANGE", "240.000", "4.64000", "1113.60"))
    assert export_lines(fvs, {1}) == ({(1, 1)}, {})


def test_container_number_from_the_text():
    assert containers_in("CONTAINER NO // KLFU1985114/SKR330773(40HC)") == ["KLFU1985114"]
    assert containers_in("SEGU 373685-9 seal OOLHAV9034") == ["SEGU3736859"]
    assert containers_in("KLFU1985115") == []
