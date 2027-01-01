"""A forwarder's freight bill never sits in the Invoice slot (app/core/freight_bills.py)."""
import copy

from app.core.freight_bills import is_freight_bill, keep_out_of_invoice

CANDS = [{"key": "bl", "name": "Bill of lading", "doc_type": "BL"}, {"key": "inv", "name": "Invoice", "doc_type": "Invoice"},
         {"key": "pl", "name": "Packing List", "doc_type": "PackingList"},
         {"key": "frt", "name": "Fright Certificate", "doc_type": "Custom"}]
BILL = ("PRO FORMA TAX INVOICE\nInvoice No:\nInvoice Date: 26-Dec-26\nShipment Type: Sea Freight Import\nSAC/HSN\n"
        "International Freight - 1 40HC @ USD 3350.00/CN\n996521\nCC Fees - 2.00%\n996713\nDelivery Order Fee - 1 Shipment")
DRAFT = "PRO FORMA TAX INVOICE\nInvoice No:\nShipment Type: Sea Freight Import\nDRAFT"
GOODS = ("PRO FORMA INVOICE\nInvoice No: SNBC26EX1294\nLabel printer  800 sets  Unit Price USD 30.00\n"
         "Ocean Freight USD 200\nHandling Charges USD 10\nTHC USD 5\nInsurance USD 3")
C = lambda key, *pages: {"key": key, "pages": list(pages), "evidence": "x"}


def run(files, claims, on=True, cands=CANDS):
    claims = copy.deepcopy(claims)
    keep_out_of_invoice(files, claims, cands, on)
    return [[(m["key"], m["pages"]) for m in ms] for ms in claims]


def test_what_is_a_freight_bill():
    assert is_freight_bill(BILL)
    assert not is_freight_bill(GOODS) and not is_freight_bill(DRAFT) and not is_freight_bill("")
    assert not is_freight_bill("COMMERCIAL INVOICE\nFOB 100\nOcean Freight 20\nInsurance 1")


def test_bill_claimed_twice_stays_freight_only():
    f = [{"name": "Freight Invoice.pdf", "kept_pages": [BILL, DRAFT]}]
    assert run(f, [[C("inv", 1), C("frt", 1, 2)]]) == [[("frt", [1, 2])]]


def test_bill_claimed_only_as_invoice_moves_to_freight():
    f = [{"name": "a.pdf", "kept_pages": [BILL, DRAFT]}]
    assert run(f, [[C("inv", 1, 2)]]) == [[("frt", [1, 2])]]
    assert run(f, [[C("inv", 1, 2), {**C("frt", 1), "source": "ai_second"}]])[0][-1] == ("frt", [1, 2])


def test_goods_pro_forma_and_mixed_file_keep_the_invoice():
    assert run([{"name": "p.pdf", "kept_pages": [GOODS]}], [[C("inv", 1)]]) == [[("inv", [1])]]
    assert run([{"name": "m.pdf", "kept_pages": [GOODS, BILL]}], [[C("inv", 1, 2)]]) == [[("inv", [1]), ("frt", [2])]]


def test_scan_needs_the_title_and_the_freight_claim(tmp_path):
    from app.core.classifier_common import remember_page_title

    img = tmp_path / "page_1.png"
    remember_page_title(img, "PRO FORMA TAX INVOICE")
    f = [{"name": "s.pdf", "kept_pages": [""], "page_images": [(1, img)]}]
    assert run(f, [[C("inv", 1), C("frt", 1)]]) == [[("frt", [1])]]
    assert run(f, [[C("inv", 1)]]) == [[("inv", [1])]]


def test_off_or_no_freight_slot_changes_nothing():
    f, c = [{"name": "a.pdf", "kept_pages": [BILL]}], [[C("inv", 1)]]
    assert run(f, c, on=False) == [[("inv", [1])]]
    assert run(f, c, cands=CANDS[:3]) == [[("inv", [1])]]


def test_the_bill_does_not_push_the_real_invoice_out(monkeypatch):
    """Sea / Air, Import / Export: invoice + packing list in one page beside a freight bill."""
    from app.core import classifier_common as cc

    for mode in ("Sea Import", "Air Import", "Sea Export", "Air Export"):
        clf = cc.classifier_module(mode)
        got = {"Invoice & PL.pdf": [C("inv", 1), C("pl", 1)], "Freight Invoice.pdf": [C("inv", 1)]}
        monkeypatch.setattr(clf, "classify_pages_from_images", lambda name, *a, **k: copy.deepcopy(got[name]))
        files = [{"name": "Invoice & PL.pdf", "kept_pages": ["COMMERCIAL INVOICE & PACKING LIST"], "text": "x"},
                 {"name": "Freight Invoice.pdf", "kept_pages": [BILL], "text": BILL}]
        out = clf.assign_documents_detailed(files, CANDS, engine="page_images", per_page_vision=True,
                                            freight_bills_apart=True)
        keys = [{m["key"] for m in ms} for ms in out]
        assert keys == [{"inv", "pl"}, {"frt"}], (mode, keys)
