"""classifier_air_import: an invoice that shares its PDF with its own packing list (page 1 the
invoice, page 2 the packing list) keeps the Invoice slot beside invoice-only files.

MAA/AI/37374/26-27 (production, 2026-12-09): 16 invoices - 14 sent as "invoice + packing list"
PDFs, 2 as invoice-only PDFs. The specificity rule gave the Invoice slot to the 2 and took it
from the 14, so 14 invoices sat in Unclassified and only 2 went to the ERP. The model call is
mocked; synthetic data only."""
from unittest.mock import patch

from app.core.classifier_air_import import assign_documents_detailed

CANDIDATES = [
    {"key": "inv", "name": "Invoice", "doc_type": "Invoice", "fields": []},
    {"key": "pl", "name": "Packing List", "doc_type": "PackingList", "fields": []},
    {"key": "bl", "name": "Air Waybill", "doc_type": "BL", "fields": []},
    {"key": "frt", "name": "Fright Certificate", "doc_type": "Custom", "fields": []},
]


def _file(name, pages=2):
    return {"name": name, "text": "", "image": None, "page_count": pages}


def _claim(key, pages):
    return {"key": key, "pages": pages, "evidence": "evidence"}


def _run(files, per_file_claims):
    with patch("app.core.classifier_air_import.classify_document", side_effect=per_file_claims):
        return assign_documents_detailed(files, CANDIDATES)


def test_invoices_sent_with_their_packing_list_keep_the_invoice_slot():
    files = [_file("inv_only_1.pdf"), _file("inv_only_2.pdf"),
             _file("inv_pl_1.pdf"), _file("inv_pl_2.pdf"), _file("inv_pl_3.pdf")]
    claims = [[_claim("inv", [1, 2])], [_claim("inv", [1, 2])],
              [_claim("inv", [1]), _claim("pl", [2])],
              [_claim("inv", [1]), _claim("pl", [2])],
              [_claim("inv", [1]), _claim("pl", [2])]]
    result = _run(files, claims)
    assert all(any(m["key"] == "inv" for m in ms) for ms in result), "an invoice lost the Invoice slot"
    assert all({m["key"] for m in ms} == {"inv", "pl"} for ms in result[2:])


def test_one_page_claimed_as_both_still_loses_the_invoice_slot():
    # The case the rule exists for: the SAME page read as invoice and packing list, beside a
    # file that is only an invoice - the broad claim is dropped, as before.
    files = [_file("invoice.pdf", 1), _file("ambiguous.pdf", 1)]
    claims = [[_claim("inv", [1])], [_claim("inv", [1]), _claim("pl", [1])]]
    result = _run(files, claims)
    assert [m["key"] for m in result[0]] == ["inv"]
    assert [m["key"] for m in result[1]] == ["pl"]


def test_other_slots_are_contested_exactly_as_before():
    files = [_file("freight.pdf", 1), _file("awb_and_freight.pdf")]
    claims = [[_claim("frt", [1])], [_claim("bl", [1]), _claim("frt", [2])]]
    result = _run(files, claims)
    assert [m["key"] for m in result[0]] == ["frt"]
    assert [m["key"] for m in result[1]] == ["bl"]
