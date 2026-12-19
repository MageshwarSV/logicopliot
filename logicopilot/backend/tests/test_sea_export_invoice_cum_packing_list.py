"""Sea Export: a page titled as an invoice AND a packing list ("EXPORT INVOICE CUM PACKING
LIST") goes into both slots, read from its picture - also a scan with no text layer, which
the keyword signature never sees (4S Sea Export, Schwing Stetter, 18-19 Dec 2026: the Packing
List slot stayed empty and the job went to Missing Documents)."""
import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from app.core.classifier_common import title_is_invoice_and_packing_list
from app.core.classifier_sea_export import (
    assign_documents_detailed,
    classify_page_image,
    classify_pages_from_images,
)

CANDIDATES = [
    {"key": "inv", "name": "INVOICE", "doc_type": "Invoice", "fields": []},
    {"key": "pl", "name": "Packing List", "doc_type": "PackingList", "fields": []},
]


@pytest.mark.parametrize("title", [
    "EXPORT INVOICE CUM PACKING LIST",
    "Commercial Invoice & Packing List",
    "INVOICE / PACKING LIST",
    "PACKING LIST CUM INVOICE",
    "TAX INVOICE-CUM-PACKING LIST",
    "Proforma Invoice and Packing Slip",
])
def test_a_title_naming_both_documents(title):
    assert title_is_invoice_and_packing_list(title)


@pytest.mark.parametrize("title", [
    "", None, "COMMERCIAL INVOICE", "PACKING LIST", "TAX INVOICE",
    "PACKING LIST - INVOICE NO 85908670", "Packing List (Invoice No. 123)",
    "PACKING LIST AGAINST INVOICE 85908670", "Packing list / Inv. Date 10.12.2026",
])
def test_a_title_naming_one_document_or_only_referring_to_an_invoice(title):
    assert not title_is_invoice_and_packing_list(title)


def _pages(tmp_path, n):
    out = []
    for i in range(1, n + 1):
        p = tmp_path / f"page_{i}.png"
        p.write_bytes(b"\x89PNG\r\n")
        out.append((i, p))
    return out


def _run(tmp_path, answers, page_texts=None):
    """answers: page_no -> (key, title) the model gives on its own."""
    def fake(filename, page_no, image_path, candidates, model, prev_key):
        key, title = answers[page_no]
        return {"key": key, "confidence": 0.95, "evidence": f"page {page_no} evidence",
                "invoice_number": "", "title": title}

    with patch("app.core.classifier_sea_export.classify_page_image", side_effect=fake):
        return classify_pages_from_images("Invoice - 85908670.pdf", _pages(tmp_path, len(answers)),
                                          CANDIDATES, "vision-model", page_texts=page_texts)


def test_a_scanned_invoice_cum_packing_list_goes_into_both_slots(tmp_path):
    # No text at all - the scan the keyword signature cannot read.
    out = _run(tmp_path, {1: ("inv", "EXPORT INVOICE CUM PACKING LIST")}, page_texts=[""])
    assert [(c["key"], c["pages"], c["source"]) for c in out] == [("inv", [1], "model"), ("pl", [1], "title")]
    assert "EXPORT INVOICE CUM PACKING LIST" in out[1]["evidence"]


def test_placed_as_the_packing_list_it_also_goes_into_the_invoice_slot(tmp_path):
    out = _run(tmp_path, {1: ("pl", "Packing List cum Invoice")})
    assert sorted((c["key"], tuple(c["pages"])) for c in out) == [("inv", (1,)), ("pl", (1,))]


def test_a_plain_invoice_or_a_packing_list_naming_its_invoice_stays_one_slot(tmp_path):
    assert [c["key"] for c in _run(tmp_path, {1: ("inv", "COMMERCIAL INVOICE")})] == ["inv"]
    assert [c["key"] for c in _run(tmp_path, {1: ("pl", "PACKING LIST - INVOICE NO 85908670")})] == ["pl"]


def test_its_untitled_next_page_goes_too_but_not_the_next_titled_invoice(tmp_path):
    out = _run(tmp_path, {1: ("inv", "EXPORT INVOICE CUM PACKING LIST"), 2: ("inv", ""),
                          3: ("inv", "COMMERCIAL INVOICE")})
    pl = [c for c in out if c["key"] == "pl"]
    assert [c["pages"] for c in pl] == [[1, 2]]


def test_a_template_with_no_packing_list_slot_gets_nothing_extra(tmp_path):
    def fake(filename, page_no, image_path, candidates, model, prev_key):
        return {"key": "inv", "confidence": 0.95, "evidence": "e" * 10, "invoice_number": "",
                "title": "INVOICE CUM PACKING LIST"}

    with patch("app.core.classifier_sea_export.classify_page_image", side_effect=fake):
        out = classify_pages_from_images("f.pdf", _pages(tmp_path, 1), CANDIDATES[:1], "m")
    assert [c["key"] for c in out] == ["inv"]


def test_the_mail_s_own_packing_list_file_still_wins_the_packing_list_slot(tmp_path):
    files = [{"name": "Invoice - 85908670.pdf", "page_images": _pages(tmp_path, 1), "kept_pages": [""]},
             {"name": "PL 85908670.pdf", "page_images": _pages(tmp_path, 1), "kept_pages": [""]}]
    answers = {"Invoice - 85908670.pdf": ("inv", "EXPORT INVOICE CUM PACKING LIST"),
               "PL 85908670.pdf": ("pl", "PACKING LIST")}

    def fake(filename, page_no, image_path, candidates, model, prev_key):
        key, title = answers[filename]
        return {"key": key, "confidence": 0.95, "evidence": "evidence words", "invoice_number": "",
                "title": title}

    with patch("app.core.classifier_sea_export.classify_page_image", side_effect=fake):
        claims = assign_documents_detailed(files, CANDIDATES, engine="page_images",
                                           vision_model="m", per_page_vision=True)
    assert [m["key"] for m in claims[0]] == ["inv"]
    assert [m["key"] for m in claims[1]] == ["pl"]


def test_alone_in_the_mail_it_keeps_both_slots(tmp_path):
    files = [{"name": "Invoice - 85908670.pdf", "page_images": _pages(tmp_path, 1), "kept_pages": [""]}]

    def fake(filename, page_no, image_path, candidates, model, prev_key):
        return {"key": "inv", "confidence": 0.95, "evidence": "evidence words", "invoice_number": "",
                "title": "EXPORT INVOICE CUM PACKING LIST"}

    with patch("app.core.classifier_sea_export.classify_page_image", side_effect=fake):
        claims = assign_documents_detailed(files, CANDIDATES, engine="page_images",
                                           vision_model="m", per_page_vision=True)
    assert sorted(m["key"] for m in claims[0]) == ["inv", "pl"]


def test_the_page_reader_asks_for_the_title_and_returns_it(tmp_path):
    img = tmp_path / "page_1.png"
    img.write_bytes(b"\x89PNG\r\n")
    settings = MagicMock(openai_api_key="k", vision_classification_confidence_threshold=0.5)
    resp = MagicMock()
    resp.choices = [MagicMock()]
    resp.choices[0].message.content = json.dumps({
        "key": "inv", "confidence": 0.9, "evidence": "EXPORT INVOICE CUM PACKING LIST",
        "turn": 0, "invoice_number": "85908670", "title": "EXPORT INVOICE CUM PACKING LIST"})
    with patch("app.core.classifier_sea_export.get_settings", return_value=settings), \
         patch("app.core.classifier_sea_export.image_for_ai", return_value=(b"png", 0, None)), \
         patch("app.core.classifier_sea_export.record_turn"), \
         patch("app.core.classifier_sea_export.remember_number"), \
         patch("app.core.llm.create_chat_completion_with_retry", return_value=resp) as call:
        result = classify_page_image("Invoice - 85908670.pdf", 1, img, CANDIDATES, "m", None)
    assert result["title"] == "EXPORT INVOICE CUM PACKING LIST"
    prompt = call.call_args.kwargs["messages"][0]["content"][0]["text"]
    assert '"title"' in prompt
