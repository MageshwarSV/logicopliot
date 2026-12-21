"""Template setting unread_page_titles: a page whose own printed title is one of them is kept
on the job (Unclassified, "Not read: <title>") and goes into no slot, so nothing is read from it.
Pharma packs (Sea/Air Export Pharma, SIT 21 Dec 2026): the GST "EXPORT INVOICE" (3 copies) and
"TAX INVOICE" sit beside the commercial INVOICE and were read as the same invoice twice."""
import json
from unittest.mock import MagicMock, patch

import pytest

from app.core.classifier_common import (
    remember_page_title,
    unread_title,
    withhold_unread_title_pages,
)
from app.core.classifier_sea_export import classify_page_image

TITLES = ["EXPORT INVOICE", "TAX INVOICE"]


@pytest.mark.parametrize("title,want", [
    ("EXPORT INVOICE", "EXPORT INVOICE"),
    ("Export Invoice - Original for Recipient", "EXPORT INVOICE"),
    ("TAX INVOICE", "TAX INVOICE"),
    ("  tax  invoice  ", "TAX INVOICE"),
])
def test_a_page_titled_with_an_unread_title(title, want):
    assert unread_title(title, TITLES) == want


@pytest.mark.parametrize("title", [
    "", None, "INVOICE", "COMMERCIAL INVOICE", "PACKING LIST",
    "TAX INVOICE NO: 123",                       # a field label, not a title
    "EXPORT INVOICE CUM PACKING LIST",           # the combined document - read it
])
def test_other_titles_are_read_as_before(title):
    assert unread_title(title, TITLES) is None


def _pages(tmp_path, titles_read):
    """One page picture per entry; a str entry is what the page reader saw as its title."""
    out = []
    for i, t in enumerate(titles_read, start=1):
        p = tmp_path / f"page_{i}.png"
        p.write_bytes(b"\x89PNG\r\n")
        if t is not None:
            remember_page_title(p, t)
        out.append((i, p))
    return out


def test_export_invoice_pages_leave_the_invoice_claim_and_the_real_invoice_stays(tmp_path):
    # JOB-AC7397's shape in one file: 3 copies of the EXPORT INVOICE, then the INVOICE.
    files = [{"name": "1970.pdf", "page_images": _pages(tmp_path, [None] * 4),
              "kept_pages": [" \nEXPORT INVOICE\nOriginal for Recipient\nReg.Off:",
                             "EXPORT INVOICE\nDuplicate for Transporter",
                             "EXPORT INVOICE\nTriplicate for Supplier",
                             "INVOICE\nRegn No:CIN-L24239TG1986PLC015190\nPage 1 of 1"]}]
    claims = [[{"key": "inv", "pages": [1, 2, 3, 4], "evidence": "e", "source": "model"}]]
    held = withhold_unread_title_pages(files, claims, TITLES)
    assert held == {0: {1: "EXPORT INVOICE", 2: "EXPORT INVOICE", 3: "EXPORT INVOICE"}}
    assert [(c["key"], c["pages"]) for c in claims[0]] == [("inv", [4])]


def test_a_file_that_is_only_the_export_invoice_goes_into_no_slot(tmp_path):
    files = [{"name": "INV 740.pdf", "page_images": _pages(tmp_path, [None]),
              "kept_pages": ["EXPORT INVOICE\nOriginal for Recipient"]}]
    claims = [[{"key": "inv", "pages": [1], "evidence": "keyword", "source": "signature"}]]
    assert withhold_unread_title_pages(files, claims, TITLES) == {0: {1: "EXPORT INVOICE"}}
    assert claims == [[]]


def test_a_scan_is_judged_by_the_title_the_page_reader_saw(tmp_path):
    # No text layer: the title read off the picture decides; an untitled page right after a
    # held one continues it; the INVOICE after them is read.
    files = [{"name": "scan.pdf", "page_images": _pages(tmp_path, ["TAX INVOICE", "", "INVOICE"]),
              "kept_pages": ["", "", ""]}]
    claims = [[{"key": "inv", "pages": [1, 2, 3], "evidence": "e", "source": "model"}]]
    assert withhold_unread_title_pages(files, claims, TITLES) == {0: {1: "TAX INVOICE", 2: "TAX INVOICE"}}
    assert claims[0][0]["pages"] == [3]


def test_no_setting_changes_nothing(tmp_path):
    files = [{"name": "1970.pdf", "page_images": _pages(tmp_path, ["EXPORT INVOICE"]),
              "kept_pages": ["EXPORT INVOICE"]}]
    claims = [[{"key": "inv", "pages": [1], "evidence": "e", "source": "model"}]]
    for titles in (None, [], ["  "]):
        assert withhold_unread_title_pages(files, claims, titles) == {}
    assert claims[0][0]["pages"] == [1]


def test_a_word_further_down_the_page_is_not_its_title(tmp_path):
    files = [{"name": "CI.pdf", "page_images": _pages(tmp_path, [None]),
              "kept_pages": ["INVOICE\nRegn No\nPage 1 of 1\nEXPORT INVOICE\nTAX INVOICE"]}]
    claims = [[{"key": "inv", "pages": [1], "evidence": "e", "source": "model"}]]
    assert withhold_unread_title_pages(files, claims, TITLES) == {}


def test_the_page_reader_keeps_the_title_even_for_a_page_no_slot_takes(tmp_path):
    img = tmp_path / "page_1.png"
    img.write_bytes(b"\x89PNG\r\n")
    settings = MagicMock(openai_api_key="k", vision_classification_confidence_threshold=0.5)
    resp = MagicMock()
    resp.choices = [MagicMock()]
    resp.choices[0].message.content = json.dumps({
        "key": None, "confidence": 0.9, "evidence": "a GST tax invoice", "turn": 0,
        "invoice_number": "", "title": "TAX INVOICE"})
    with patch("app.core.classifier_sea_export.get_settings", return_value=settings), \
         patch("app.core.classifier_sea_export.image_for_ai", return_value=(b"png", 0, None)), \
         patch("app.core.classifier_sea_export.record_turn"), \
         patch("app.core.classifier_sea_export.remember_number"), \
         patch("app.core.llm.create_chat_completion_with_retry", return_value=resp):
        result = classify_page_image("x.pdf", 1, img, [{"key": "inv", "name": "INVOICE", "doc_type": "Invoice"}],
                                     "m", None)
    assert result is None
    assert (tmp_path / "page_1.png.title.txt").read_text(encoding="utf-8") == "TAX INVOICE"
