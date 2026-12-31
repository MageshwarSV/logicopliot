"""The page counter a document prints on its own pages - app/core/page_counter.py.

Every shape here was measured on production (400 split files, 14 days, 2026-12-25), including
the three that must NOT be regrouped. The bug being fixed is MAA/AI/39165/26-27: KAMAYA's
911554364.pdf holds a 3-page invoice and a 4-page packing list that print the SAME invoice
number, and pages 2 and 4 of the packing list landed in the Invoice slot.
"""
import pytest

from app.core import page_counter as pc

INV, PL, AWB = "k_inv", "k_pl", "k_awb"
GROUPABLE = {INV, PL}


def model(key, why="the page"):
    return [(key, why, "model")]


# ------------------------------------------------------------------ parse

@pytest.mark.parametrize("printed,expected", [
    ("2 of 4", (2, 4)),
    ("Pages : 2 of 4", (2, 4)),
    ("Page 2 of 4", (2, 4)),
    ("2/4", (2, 4)),
    ("  1 OF 3 ", (1, 3)),
])
def test_the_shapes_a_page_actually_prints(printed, expected):
    assert pc.parse(printed) == expected


@pytest.mark.parametrize("printed", [
    "1 of 1",   # EVERY page of a pack of one-page invoices prints this. It groups nothing.
    "0 of 3",   # not a page number
    "5 of 4",   # a misreading, not a counter
    "2 of 99999",
    "", None, "   ", "no counter here", "Invoice 911554364",
])
def test_what_must_never_count_as_a_counter(printed):
    assert pc.parse(printed) is None


def test_one_of_one_is_ignored_so_a_pack_of_single_page_invoices_is_untouched():
    """SINA2629639 TAIYO.PDF: 160 pages, every one printing "1 of 1". Grouping by that would
    have merged 80 separate invoices into one document."""
    order = list(range(1, 11))
    counters = {n: pc.parse("1 of 1") for n in order}
    numbers = {n: f"INV-{n}" for n in order}
    assert pc.one_document_runs(order, counters, numbers) == []


# ------------------------------------------------------------------ one_document_runs

def test_the_job_that_started_this():
    """911554364.pdf: a 4-page packing list printing 1,2,3,4 of 4 - one document."""
    order = [4, 5, 6, 7]
    counters = {4: (1, 4), 5: (2, 4), 6: (3, 4), 7: (4, 4)}
    numbers = dict.fromkeys(order, "911554364")
    assert pc.one_document_runs(order, counters, numbers) == [[4, 5, 6, 7]]


def test_repeating_sequence_numbers_are_two_documents_and_are_never_merged():
    """"Packing List.pdf", invoice 9249950222: a 2-page invoice AND a 2-page packing list,
    same number, same total, pages 1,1,2,2. Merging these would be a worse bug than the one
    being fixed."""
    order = [1, 2, 3, 4]
    counters = {1: (1, 2), 2: (1, 2), 3: (2, 2), 4: (2, 2)}
    numbers = dict.fromkeys(order, "9249950222")
    assert pc.one_document_runs(order, counters, numbers) == []


def test_two_documents_back_to_back_are_two_runs():
    order = [1, 2, 3, 4, 5]
    counters = {1: (1, 3), 2: (2, 3), 3: (3, 3), 4: (1, 2), 5: (2, 2)}
    numbers = {1: "A1", 2: "A1", 3: "A1", 4: "B2", 5: "B2"}
    assert pc.one_document_runs(order, counters, numbers) == [[1, 2, 3], [4, 5]]


def test_an_incomplete_document_yields_no_run():
    order = [1, 2]
    counters = {1: (1, 4), 2: (2, 4)}
    assert pc.one_document_runs(order, counters, dict.fromkeys(order, "X")) == []


def test_a_different_invoice_number_breaks_the_run():
    order = [1, 2]
    counters = {1: (1, 2), 2: (2, 2)}
    assert pc.one_document_runs(order, counters, {1: "A", 2: "B"}) == []


def test_a_continuation_page_that_does_not_reprint_the_number_still_joins():
    """Page 3 of an invoice often does not repeat it, and a page nothing could classify never
    had one read off it at all."""
    order = [1, 2, 3]
    counters = {1: (1, 3), 2: (2, 3), 3: (3, 3)}
    assert pc.one_document_runs(order, counters, {1: "A", 2: "", 3: ""}) == [[1, 2, 3]]


def test_a_run_never_starts_anywhere_but_a_first_page():
    order = [1, 2]
    counters = {1: (2, 2), 2: (1, 2)}
    assert pc.one_document_runs(order, counters, dict.fromkeys(order, "X")) == []


def test_pages_with_no_counter_at_all_yield_nothing():
    order = [1, 2, 3]
    assert pc.one_document_runs(order, dict.fromkeys(order), dict.fromkeys(order, "X")) == []


# ------------------------------------------------------------------ repair

def test_the_packing_list_stops_being_two_invoices():
    """PL, INV, PL, INV - 2-2, and the page printing "1 of 4" is the packing list, so the
    whole document is the packing list. Exactly MAA/AI/39165."""
    order = [1, 2, 3, 4]
    keys = {1: model(PL), 2: model(INV), 3: model(PL), 4: model(INV)}
    counters = {1: (1, 4), 2: (2, 4), 3: (3, 4), 4: (4, 4)}
    out, moved = pc.repair(order, keys, counters, dict.fromkeys(order, "911554364"), GROUPABLE)
    assert [out[n][0][0] for n in order] == [PL, PL, PL, PL]
    assert sorted(moved) == [(2, INV, PL), (4, INV, PL)]


def test_one_stray_page_among_six_is_outvoted():
    """911523974.pdf: PL PL PL INV PL PL PL."""
    order = list(range(1, 8))
    keys = {n: model(INV if n == 4 else PL) for n in order}
    counters = {n: (n, 7) for n in order}
    out, moved = pc.repair(order, keys, counters, dict.fromkeys(order, "911523974"), GROUPABLE)
    assert [out[n][0][0] for n in order] == [PL] * 7
    assert moved == [(4, INV, PL)]


def test_pages_that_already_agree_are_left_exactly_as_they_are():
    order = [1, 2, 3]
    keys = {n: model(INV, f"why {n}") for n in order}
    counters = {n: (n, 3) for n in order}
    out, moved = pc.repair(order, keys, counters, dict.fromkeys(order, "A"), GROUPABLE)
    assert moved == [] and out == keys


def test_a_keyword_signature_claim_is_never_touched():
    """A combined "commercial invoice cum packing list" earns its second slot from its own
    text. That claim must survive, or the combined document loses a slot."""
    order = [1, 2]
    keys = {1: [(INV, "title", "model"), (PL, "keyword signature", "signature")],
            2: [(PL, "weights", "model"), (INV, "keyword signature", "signature")]}
    counters = {1: (1, 2), 2: (2, 2)}
    out, _ = pc.repair(order, keys, counters, dict.fromkeys(order, "A"), GROUPABLE)
    assert ("keyword signature", "signature") == out[1][1][1:]
    assert ("keyword signature", "signature") == out[2][1][1:]
    assert {k for k, _, _ in out[1]} == {INV, PL}
    assert {k for k, _, _ in out[2]} == {INV, PL}


def test_a_slot_that_is_not_a_per_invoice_document_is_never_moved():
    """An Air Waybill bound into the same file is not a candidate at all."""
    order = [1, 2, 3]
    keys = {1: model(PL), 2: model(AWB), 3: model(PL)}
    counters = {n: (n, 3) for n in order}
    out, moved = pc.repair(order, keys, counters, dict.fromkeys(order, "A"), GROUPABLE)
    assert out[2][0][0] == AWB and moved == []


def test_a_page_nothing_could_place_joins_its_own_document():
    order = [1, 2, 3]
    keys = {1: model(INV), 2: [], 3: model(INV)}
    counters = {n: (n, 3) for n in order}
    out, moved = pc.repair(order, keys, counters, {1: "A", 2: "", 3: "A"}, GROUPABLE)
    assert out[2][0][0] == INV and moved == [(2, None, INV)]


def test_a_tie_the_first_page_cannot_break_is_left_alone():
    order = [1, 2, 3, 4]
    keys = {1: model(AWB), 2: model(INV), 3: model(PL), 4: model(AWB)}
    counters = {n: (n, 4) for n in order}
    out, moved = pc.repair(order, keys, counters, dict.fromkeys(order, "A"), GROUPABLE)
    assert moved == [] and out == keys


def test_two_documents_sharing_a_number_are_repaired_apart_not_together():
    """A 3-page invoice and a 4-page packing list in one file, the invoice's page 2 misread as
    the packing list. Each document is judged on its own; neither swallows the other."""
    order = [1, 2, 3, 4, 5, 6, 7]
    keys = {1: model(INV), 2: model(PL), 3: model(INV),
            4: model(PL), 5: model(INV), 6: model(PL), 7: model(INV)}
    counters = {1: (1, 3), 2: (2, 3), 3: (3, 3),
                4: (1, 4), 5: (2, 4), 6: (3, 4), 7: (4, 4)}
    out, _ = pc.repair(order, keys, counters, dict.fromkeys(order, "911554364"), GROUPABLE)
    assert [out[n][0][0] for n in order] == [INV, INV, INV, PL, PL, PL, PL]


def test_nothing_is_changed_when_no_page_prints_a_counter():
    order = [1, 2, 3]
    keys = {1: model(PL), 2: model(INV), 3: model(PL)}
    out, moved = pc.repair(order, keys, dict.fromkeys(order), dict.fromkeys(order, "A"),
                           GROUPABLE)
    assert moved == [] and out == keys


# ------------------------------------------------------------------ the sidecar

def test_the_counter_is_kept_beside_the_picture_and_read_back(tmp_path):
    img = tmp_path / "page3.png"
    img.write_bytes(b"x")
    pc.remember(img, "2 of 4")
    assert pc.recall(img) == "2 of 4"
    pc.remember(img, "")
    assert pc.recall(img) is None


def test_keeping_a_counter_never_raises(tmp_path):
    missing = tmp_path / "no" / "such" / "page.png"
    pc.remember(missing, "1 of 2")
    assert pc.recall(missing) is None


# ---------------------------------------------- through classify_pages_from_images itself

CANDIDATES = [
    {"key": "inv", "name": "Invoice", "doc_type": "Invoice", "fields": []},
    {"key": "pl", "name": "Packing List", "doc_type": "PackingList", "fields": []},
    {"key": "bl", "name": "BL", "doc_type": "BL", "fields": []},
]


def _pages(tmp_path, n):
    out = []
    for i in range(1, n + 1):
        p = tmp_path / f"p{i}.png"
        p.write_bytes(b"x")
        out.append((i, p))
    return out


def _run(module, tmp_path, answers, counters):
    """classify_pages_from_images with the per-page call answering `answers` (page -> key or
    None) and each page's counter already kept beside its picture."""
    from unittest.mock import patch

    pages = _pages(tmp_path, len(answers))
    for (n, path) in pages:
        pc.remember(path, counters.get(n, ""))

    def fake(filename, page_no, image_path, candidates, model, prev_key):
        key = answers.get(page_no)
        if key is None:
            return None
        return {"key": key, "confidence": 0.95, "evidence": "what the page shows",
                "invoice_number": "911554364", "page_counter": counters.get(page_no, "")}

    with patch.object(module, "classify_page_image", side_effect=fake):
        return module.classify_pages_from_images("911554364.pdf", pages, CANDIDATES, "m")


@pytest.mark.parametrize("name", ["air_import", "air_export", "sea_import", "sea_export"])
def test_every_classifier_puts_the_job_back_together(name, tmp_path):
    """All four carry their own copy of this call, so all four are checked. MAA/AI/39165's
    7-page file: a 3-page invoice, then a 4-page packing list with pages 2 and 4 misread."""
    module = __import__(f"app.core.classifier_{name}", fromlist=["x"])
    got = _run(
        module, tmp_path,
        answers={1: "inv", 2: "inv", 3: "inv", 4: "pl", 5: "inv", 6: "pl", 7: "inv"},
        counters={1: "1 of 3", 2: "2 of 3", 3: "3 of 3",
                  4: "1 of 4", 5: "2 of 4", 6: "3 of 4", 7: "4 of 4"})
    assert [(d["key"], d["pages"]) for d in got] == [("inv", [1, 2, 3]), ("pl", [4, 5, 6, 7])]


def test_without_the_counters_the_file_breaks_apart_exactly_as_it_did_before(tmp_path):
    """The same pages with nothing printed on them: five documents, three of them bogus
    one-page invoices. This is what the operator was shown."""
    from app.core import classifier_air_import as module
    got = _run(module, tmp_path,
               answers={1: "inv", 2: "inv", 3: "inv", 4: "pl", 5: "inv", 6: "pl", 7: "inv"},
               counters={})
    assert [(d["key"], d["pages"]) for d in got] == [
        ("inv", [1, 2, 3]), ("pl", [4]), ("inv", [5]), ("pl", [6]), ("inv", [7])]


def test_a_pack_of_separate_invoices_is_never_run_together(tmp_path):
    """"AWB 618-59174986 - Invoices.pdf": five invoices, each printing "1 of 2", "2 of 2".
    The repeated page numbers refuse the whole total - measured on production, where this
    file's guard fired."""
    from app.core import classifier_air_import as module
    got = _run(module, tmp_path,
               answers={1: "inv", 2: "inv", 3: "pl", 4: "inv", 5: "inv", 6: "inv"},
               counters={1: "1 of 2", 2: "2 of 2", 3: "1 of 2",
                         4: "2 of 2", 5: "1 of 2", 6: "2 of 2"})
    assert [(d["key"], d["pages"]) for d in got] == [
        ("inv", [1, 2]), ("pl", [3]), ("inv", [4, 5, 6])]


# ---------------------------------------------- the first page's own title (JOB-E7A385, 31 Dec 2026)

def _flowserve(titles, first=PL):
    order = [1, 2, 3]
    keys = {1: model(first), 2: model(INV), 3: model(INV)}
    out, moved = pc.repair(order, keys, {n: (n, 3) for n in order}, dict.fromkeys(order, "SBF-26-210"), GROUPABLE, titles)
    return [out[n][0][0] for n in order]


def test_a_packing_list_is_what_its_first_page_says_it_is():
    """Page 1 "PACKING LIST", pages 2 and 3 only repeat "INVOICE NO / INVOICE DATE"."""
    assert _flowserve({1: "PACKING LIST", 2: "", 3: None}) == [PL, PL, PL]
    assert _flowserve({1: "PACKING LIST", 2: "PACKING LIST", 3: "INVOICE NO SBF-26-210"}) == [PL, PL, PL]


def test_the_pages_vote_when_the_title_does_not_settle_it():
    for titles in (None, {}, {1: ""}, {1: "INVOICE CUM PACKING LIST"}, {1: "PACKING LIST", 2: "COMMERCIAL INVOICE"}):
        assert _flowserve(titles) == [INV, INV, INV]


def test_every_classifier_reads_the_title_kept_beside_the_picture(tmp_path):
    from app.core.classifier_common import remember_page_title

    for name in ("air_import", "air_export", "sea_import", "sea_export"):
        folder = tmp_path / name
        folder.mkdir()
        remember_page_title(folder / "p1.png", "PACKING LIST")
        module = __import__(f"app.core.classifier_{name}", fromlist=["x"])
        got = _run(module, folder, answers={1: "pl", 2: "inv", 3: "inv"}, counters={1: "1 of 3", 2: "2 of 3", 3: "3 of 3"})
        assert [(d["key"], d["pages"]) for d in got] == [("pl", [1, 2, 3])], name
