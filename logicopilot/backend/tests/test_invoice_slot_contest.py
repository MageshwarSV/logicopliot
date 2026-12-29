"""An invoice whose number is on no other invoice of the shipment keeps the Invoice slot, in all four modes
(app/core/invoice_slot_contest.py). MAA/AI/39703, 29 Dec 2026. Synthetic data; the model call is mocked."""
from unittest.mock import patch

import pytest

from app.core import classifier_air_export, classifier_air_import, classifier_sea_export, classifier_sea_import

CANDIDATES = [
    {"key": "inv", "name": "Invoice", "doc_type": "Invoice", "fields": []},
    {"key": "pl", "name": "Packing List", "doc_type": "PackingList", "fields": []},
    {"key": "bl", "name": "Waybill", "doc_type": "BL", "fields": []},
]
MODES = [classifier_air_import, classifier_sea_import, classifier_sea_export, classifier_air_export]


def _file(name, *pages):
    return {"name": name, "text": "\n".join(pages), "image": None, "page_count": len(pages),
            "kept_pages": list(pages), "kept_tokens": [], "page_images": []}


def _run(mode, files, claims):
    claims = [[{"key": k, "pages": p, "evidence": "evidence"} for k, p in c] for c in claims]
    with patch.object(mode, "classify_document", side_effect=claims):
        return [sorted(m["key"] for m in ms) for ms in mode.assign_documents_detailed(files, CANDIDATES)]


def _invoice(number, title="COMMERCIAL INVOICE"):
    return f"{title}\nInvoice No: {number}\nTotal USD 100.00"


@pytest.mark.parametrize("mode", MODES)
def test_an_invoice_and_packing_list_with_its_own_number_is_kept(mode):
    files = [_file("a.pdf", _invoice("MES2620612436")), _file("b.pdf", _invoice("MES2620612437")),
             _file("2026039419_FLX.pdf", _invoice("2026039419", "INVOICE & PACKING LIST"))]
    got = _run(mode, files, [[("inv", [1])], [("inv", [1])], [("inv", [1]), ("pl", [1])]])
    assert "inv" in got[2] and got[0] == got[1] == ["inv"]


@pytest.mark.parametrize("mode", MODES)
def test_the_same_number_on_another_invoice_is_contested_as_before(mode):
    files = [_file("invoice.pdf", _invoice("SI3626403080")),
             _file("both.pdf", _invoice("SI3626403080", "INVOICE & PACKING LIST"))]
    assert _run(mode, files, [[("inv", [1])], [("inv", [1]), ("pl", [1])]]) == [["inv"], ["pl"]]


@pytest.mark.parametrize("mode", MODES)
def test_a_scan_named_after_the_number_is_the_same_invoice(mode):
    files = [_file("INV-3027.pdf", ""), _file("SI3626403027.pdf", _invoice("SI3626403027"))]
    assert _run(mode, files, [[("inv", [1])], [("inv", [1]), ("pl", [1])]]) == [["inv"], ["pl"]]


@pytest.mark.parametrize("mode", MODES)
def test_no_number_to_read_is_contested_as_before(mode):
    files = [_file("invoice.pdf", _invoice("SI3626403080")), _file("scan.pdf", "")]
    assert _run(mode, files, [[("inv", [1])], [("inv", [1]), ("pl", [1])]]) == [["inv"], ["pl"]]


@pytest.mark.parametrize("mode", MODES)
def test_a_pro_forma_beside_the_real_invoice_still_loses(mode):
    files = [_file("comm_inv.pdf", _invoice("9126400374")),
             _file("PRO FORMA INVOICE.pdf", _invoice("6409783842", "PRO FORMA INVOICE"))]
    assert _run(mode, files, [[("inv", [1])], [("inv", [1]), ("pl", [1])]]) == [["inv"], ["pl"]]


def test_two_copies_of_one_invoice_and_packing_list_are_kept_once():
    files = [_file("a.pdf", _invoice("MES2620612436")),
             _file("one.pdf", _invoice("2026039419", "INVOICE & PACKING LIST")),
             _file("two.pdf", _invoice("2026039419", "INVOICE & PACKING LIST"))]
    got = _run(classifier_air_import, files, [[("inv", [1])], [("inv", [1]), ("pl", [1])], [("inv", [1]), ("pl", [1])]])
    assert sum("inv" in g for g in got[1:]) == 1


def test_a_waybill_that_also_looks_like_an_invoice_still_loses():
    files = [_file("a.pdf", _invoice("MES2620612436")), _file("awb.pdf", _invoice("PENA2609384", "AIR WAYBILL"))]
    assert "inv" not in _run(classifier_air_import, files, [[("inv", [1])], [("bl", [1]), ("inv", [1])]])[1]


@pytest.mark.parametrize("mode", MODES)
def test_a_number_printed_above_its_label_is_taken_from_the_file_name(mode):
    koa = ":2026039419\n:11-Dec-2026\nINVOICE NO.\nDATE\nPAGE :1/1\nINVOICE & PACKING LIST\nUSD 1,200.00"
    files = [_file("a.pdf", _invoice("MES2620612436")), _file("2026039419_FLX+016.pdf", koa)]
    assert "inv" in _run(mode, files, [[("inv", [1])], [("inv", [1]), ("pl", [1])]])[1]


@pytest.mark.parametrize("mode", MODES)
def test_a_packing_list_with_a_number_of_its_own_is_no_extra_invoice(mode):
    files = [_file("a.pdf", _invoice("MES2620612436")),
             _file("pack.pdf", "PACKING LIST\nInvoice No: DN80004455\nCartons 4")]
    assert _run(mode, files, [[("inv", [1])], [("inv", [1]), ("pl", [1])]]) == [["inv"], ["pl"]]
