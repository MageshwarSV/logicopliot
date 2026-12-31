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
              "kept_pages": ["EXPORT INVOICE\nOriginal for Recipient"]},
             {"name": "CI 740.pdf", "page_images": _pages(tmp_path, [None]), "kept_pages": ["COMMERCIAL INVOICE"]}]
    inv = {"key": "inv", "pages": [1], "evidence": "keyword", "source": "signature"}
    claims = [[dict(inv)], [dict(inv)]]
    assert withhold_unread_title_pages(files, claims, TITLES) == {0: {1: "EXPORT INVOICE"}}
    assert claims == [[], [inv]]


def _rane(tmp_path, eighth=""):
    """JOB-1E8DBD: e-way bill, TAX INVOICE x 2, EXPORT INVOICE x 2 (the only paper with the price and the
    currency), packing list x 2, and a sheet of rupee values with no title - the classifier's Invoice claims."""
    titles = ["E-WAY BILL", "TAX INVOICE", "TAX INVOICE", "Export Invoice", "Export Invoice", "Packing List",
              "Packing List", eighth]
    files = [{"name": "20261230100303.pdf", "page_images": _pages(tmp_path, titles), "kept_pages": [""] * 8}]
    return files, [[{"key": "inv", "pages": [2, 3, 4, 5, 8], "evidence": "e", "source": "model"},
                    {"key": "pl", "pages": [6, 7], "evidence": "e", "source": "model"}]]


def test_an_export_invoice_that_is_the_only_invoice_is_read(tmp_path):
    files, claims = _rane(tmp_path)
    want = {0: {2: "TAX INVOICE", 3: "TAX INVOICE"}}
    assert withhold_unread_title_pages(files, claims, TITLES) == want
    assert [(c["key"], c["pages"]) for c in claims[0]] == [("inv", [4, 5]), ("pl", [6, 7])]      # not the rupee sheet
    assert withhold_unread_title_pages(files, claims, TITLES) == want      # the caller asks again for the headings


def test_it_stays_unread_when_another_page_may_be_the_invoice(tmp_path):
    from app.core.classifier_common import _TITLE_SIDECAR

    files, claims = _rane(tmp_path, "INVOICE")
    assert set(withhold_unread_title_pages(files, claims, TITLES)[0]) == {2, 3, 4, 5}
    files, claims = _rane(tmp_path)
    files[0]["kept_pages"][7] = "ACME LTD\nHyderabad\nPhone 1\nCOMMERCIAL INVOICE"      # said further down
    assert set(withhold_unread_title_pages(files, claims, TITLES)[0]) == {2, 3, 4, 5}
    files, claims = _rane(tmp_path)
    files[0]["page_images"][7][1].with_name(f"page_8.png{_TITLE_SIDECAR}").unlink()      # its title was never read
    assert set(withhold_unread_title_pages(files, claims, TITLES)[0]) == {2, 3, 4, 5}
    files, claims = _rane(tmp_path)
    files[0]["job_has_invoice"] = True
    assert set(withhold_unread_title_pages(files, claims, TITLES)[0]) == {2, 3, 4, 5}


def test_a_tax_invoice_is_never_read_even_alone(tmp_path):
    files = [{"name": "GST.pdf", "page_images": _pages(tmp_path, ["TAX INVOICE"]), "kept_pages": [""]}]
    claims = [[{"key": "inv", "pages": [1], "evidence": "e", "source": "model"}]]
    assert withhold_unread_title_pages(files, claims, TITLES) == {0: {1: "TAX INVOICE"}}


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


# ---- the unread pages leave before the files compete for a slot (JOB-B8BAD4, 29 Dec 2026) ----

SLOTS = [{"key": "inv", "name": "INVOICE", "doc_type": "Invoice", "fields": []},
         {"key": "pl", "name": "Packing List", "doc_type": "PackingList", "fields": []}]


def _annora(tmp_path):
    """The commercial invoice with its packing list in one PDF, and the scanned GST "EXPORT
    INVOICE": 3 copies and a "Terms and Conditions" page, printed "1 of 4" to "4 of 4"."""
    from app.core import page_counter

    (tmp_path / "si").mkdir()
    (tmp_path / "gst").mkdir()
    si = {"name": "SI3626403080.pdf", "kept_pages": ["COMMERCIAL INVOICE"] * 3 + ["PACKING LIST"],
          "page_images": _pages(tmp_path / "si", ["COMMERCIAL INVOICE"] * 3 + ["PACKING LIST"])}
    gst = {"name": "INV-3080.pdf", "kept_pages": [""] * 4,
           "page_images": _pages(tmp_path / "gst", ["EXPORT INVOICE"] * 3 + ["Terms and Conditions"])}
    for n, path in gst["page_images"]:
        page_counter.remember(path, f"{n} of 4")
    claims = {"SI3626403080.pdf": [{"key": "inv", "pages": [1, 2, 3], "evidence": "e", "source": "model"},
                                   {"key": "pl", "pages": [4], "evidence": "e", "source": "model"}],
              "INV-3080.pdf": [{"key": "inv", "pages": [1, 2, 3, 4], "evidence": "e", "source": "model"}]}
    return [si, gst], claims


@pytest.mark.parametrize("mode", ["air_import", "air_export", "sea_import", "sea_export"])
def test_an_unread_export_invoice_does_not_push_the_real_invoice_out(mode, tmp_path):
    clf = __import__(f"app.core.classifier_{mode}", fromlist=["x"])
    files, claims = _annora(tmp_path)

    def run(titles):
        with patch.object(clf, "classify_pages_from_images",
                          side_effect=lambda name, *a, **k: [dict(c) for c in claims[name]]):
            got = clf.assign_documents_detailed(files, SLOTS, engine="page_images", vision_model="m",
                                                per_page_vision=True, unread_titles=titles)
        return [[(c["key"], c["pages"]) for c in cl] for cl in got]

    assert run(TITLES) == [[("inv", [1, 2, 3]), ("pl", [4])], []]
    if mode != "air_import":     # there an invoice sent with its own packing list keeps its slot (9 Dec)
        assert run(None) == [[("pl", [4])], [("inv", [1, 2, 3, 4])]]      # no setting: as before


def test_the_next_page_of_an_unread_paper_goes_with_it_unless_it_has_a_title_of_its_own(tmp_path):
    from app.core import page_counter

    files, claims = _annora(tmp_path)
    per_file = [claims["SI3626403080.pdf"], claims["INV-3080.pdf"]]
    assert withhold_unread_title_pages(files, per_file, TITLES)[1][4] == "EXPORT INVOICE"
    page_counter.remember(files[1]["page_images"][3][1], "")                # by its title alone
    assert withhold_unread_title_pages(files, [[], []], TITLES)[1][4] == "EXPORT INVOICE"
    page_counter.remember(files[1]["page_images"][3][1], "4 of 4")
    remember_page_title(files[1]["page_images"][3][1], "PACKING LIST")
    per_file = [[], [{"key": "pl", "pages": [4], "evidence": "e", "source": "model"}]]
    assert 4 not in withhold_unread_title_pages(files, per_file, TITLES)[1]
    assert per_file[1][0]["pages"] == [4]
