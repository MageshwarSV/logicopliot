"""Pages scanned sideways / upside down are turned upright before their fields are read
(app/core/page_turn.py, 2026-12-03). Live: MAA/AI/36014's 8 sideways Vishay invoices read the
right invoice number 7 times in 24 as scanned, 24 in 24 upright.

The page is turned only when the classification AI's own "turn" answer AND a free pixel check
agree; anything else leaves the page exactly as it was."""
import random
from pathlib import Path
from unittest.mock import MagicMock, patch

import fitz
from PIL import Image, ImageDraw

from app.core import page_turn
from app.core.page_turn import (
    TURN_QUESTION, agreed_turn, lines_run, record, turn_document, turn_of, turns_for,
    turns_for_whole,
)


def _text_page(path: Path, turn_back: int = 0) -> Path:
    """A page of printed lines (rows of word-like dashes), then turned `turn_back` degrees
    counter-clockwise - i.e. it needs `turn_back` clockwise to read normally."""
    rnd = random.Random(7)
    img = Image.new("L", (850, 1100), 255)
    d = ImageDraw.Draw(img)
    for y in range(60, 1040, 22):
        x = 60
        while x < 780:
            w = rnd.randint(18, 70)
            d.rectangle([x, y, min(x + w, 790), y + 9], fill=0)
            x += w + rnd.randint(8, 14)
    if turn_back:
        img = img.rotate(turn_back, expand=True, fillcolor=255)
    img.save(path)
    return path


# ---- the pixel check ---------------------------------------------------------------------

def test_lines_across_an_upright_or_upside_down_page(tmp_path):
    assert lines_run(_text_page(tmp_path / "a.png")) == "across"
    assert lines_run(_text_page(tmp_path / "b.png", 180)) == "across"


def test_lines_up_and_down_on_a_sideways_page(tmp_path):
    assert lines_run(_text_page(tmp_path / "a.png", 90)) == "updown"
    assert lines_run(_text_page(tmp_path / "b.png", 270)) == "updown"


def test_a_blank_page_or_a_broken_file_cannot_tell(tmp_path):
    blank = tmp_path / "blank.png"
    Image.new("L", (800, 1000), 255).save(blank)
    assert lines_run(blank) is None
    broken = tmp_path / "broken.png"
    broken.write_bytes(b"\x89PNG\r\n")
    assert lines_run(broken) is None


# ---- the AI's answer is kept only when the pixel check agrees -----------------------------

def test_a_sideways_answer_is_kept_when_the_lines_run_up_and_down(tmp_path):
    side = _text_page(tmp_path / "p.png", 90)
    assert agreed_turn(90, side) == 90
    assert agreed_turn("270", side) == 270


def test_a_sideways_answer_on_an_upright_page_is_dropped(tmp_path):
    upright = _text_page(tmp_path / "p.png")
    assert agreed_turn(90, upright) == 0
    assert agreed_turn(180, upright) == 180          # upside down: lines still run across


def test_upside_down_needs_lines_across(tmp_path):
    assert agreed_turn(180, _text_page(tmp_path / "p.png", 90)) == 0


def test_no_turn_or_a_strange_answer_never_turns(tmp_path):
    side = _text_page(tmp_path / "p.png", 90)
    for answer in (0, None, "", "left", 45, 360, -1, {"x": 1}):
        assert agreed_turn(answer, side) == 0


def test_record_writes_the_turn_beside_the_picture_and_clears_it_again(tmp_path):
    side = _text_page(tmp_path / "page_3.png", 90)
    assert record(side, 90) == 90
    assert turn_of(side) == 90
    assert record(side, 0) == 0                      # a later answer of 0 removes it
    assert turn_of(side) == 0
    assert turn_of(None) == 0


def test_record_never_raises(tmp_path):
    with patch.object(page_turn, "agreed_turn", side_effect=RuntimeError("boom")):
        assert record(tmp_path / "x.png", 90) == 0


# ---- turning the job's own document -------------------------------------------------------

def _pdf(path: Path, pages: int) -> Path:
    with fitz.open() as doc:
        for _ in range(pages):
            doc.new_page(width=595, height=842)
        doc.save(path)
    return path


def test_the_pdf_pages_get_their_own_turn(tmp_path):
    pdf = _pdf(tmp_path / "Invoice.pdf", 3)
    assert turn_document(pdf, [90, 0, 270]) == 2
    with fitz.open(pdf) as doc:
        assert [p.rotation for p in doc] == [90, 0, 270]
        w, h = doc[0].get_pixmap(dpi=20).width, doc[0].get_pixmap(dpi=20).height
        assert w > h                                  # drawn turned


def test_nothing_to_turn_leaves_the_file_byte_for_byte(tmp_path):
    pdf = _pdf(tmp_path / "Invoice.pdf", 2)
    before = pdf.read_bytes()
    assert turn_document(pdf, [0, 0]) == 0
    assert turn_document(pdf, []) == 0
    assert pdf.read_bytes() == before


def test_a_picture_document_is_turned_itself(tmp_path):
    jpg = tmp_path / "scan.jpg"
    Image.new("RGB", (400, 600), "white").save(jpg)
    assert turn_document(jpg, [90]) == 1
    with Image.open(jpg) as im:
        assert im.size == (600, 400)


def test_a_broken_document_is_left_as_it_was(tmp_path):
    bad = tmp_path / "Invoice.pdf"
    bad.write_bytes(b"not a pdf")
    assert turn_document(bad, [90]) == 0
    assert bad.read_bytes() == b"not a pdf"


def test_turns_follow_the_attachments_original_page_numbers(tmp_path):
    pages = tmp_path / "pages"
    pages.mkdir()
    for n in (1, 2, 3):
        _text_page(pages / f"page_{n}.png", 90 if n == 2 else 0)
    record(pages / "page_2.png", 90)
    item = {"page_images": [(1, pages / "page_1.png"), (2, pages / "page_2.png"), (3, pages / "page_3.png")]}
    assert turns_for(item, [2, 3]) == [90, 0]
    assert turns_for_whole(item) == [0, 90, 0]
    assert turns_for({"page_images": []}, [1]) == [0]
    assert turns_for_whole({}) == []


# ---- classification asks for the turn in the call it already makes ------------------------

def _settings():
    s = MagicMock()
    s.openai_api_key = "fake"
    s.vision_classification_confidence_threshold = 0.85
    return s


def _client(content: str):
    resp = MagicMock()
    resp.choices = [MagicMock()]
    resp.choices[0].message.content = content
    client = MagicMock()
    client.chat.completions.create.return_value = resp
    return client


CANDIDATES = [{"key": "inv", "name": "Invoice", "doc_type": "Invoice", "fields": []}]


def test_every_classifier_asks_for_the_turn_and_records_it(tmp_path):
    import importlib

    for mode in ("air_import", "air_export", "sea_import", "sea_export"):
        mod = importlib.import_module(f"app.core.classifier_{mode}")
        img = _text_page(tmp_path / f"{mode}_page_1.png", 90)
        client = _client('{"key": "inv", "confidence": 0.95, '
                         '"evidence": "Commercial Invoice No 6819916877", "turn": 90}')
        with patch(f"app.core.classifier_{mode}.get_settings", return_value=_settings()), \
             patch("openai.OpenAI", return_value=client):
            result = mod.classify_page_image("inv.pdf", 1, img, CANDIDATES, "gpt-6-luna", None)
        assert result and result["key"] == "inv", mode          # classification unchanged
        text = next(p["text"] for p in client.chat.completions.create.call_args.kwargs["messages"][0]["content"]
                    if p.get("type") == "text")
        assert TURN_QUESTION.strip() in text, mode
        assert turn_of(img) == 90, mode


def test_an_unplaced_page_still_records_its_turn(tmp_path):
    from app.core.classifier_air_import import classify_page_image

    img = _text_page(tmp_path / "page_1.png", 270)
    client = _client('{"key": null, "confidence": 0.1, "evidence": "", "turn": 270}')
    with patch("app.core.classifier_air_import.get_settings", return_value=_settings()), \
         patch("openai.OpenAI", return_value=client):
        assert classify_page_image("x.pdf", 1, img, CANDIDATES, "gpt-6-luna", None) is None
    assert turn_of(img) == 270


def test_an_upright_page_the_ai_calls_sideways_is_not_turned(tmp_path):
    from app.core.classifier_air_import import classify_page_image

    img = _text_page(tmp_path / "page_1.png")
    client = _client('{"key": "inv", "confidence": 0.95, "evidence": "Commercial Invoice", "turn": 90}')
    with patch("app.core.classifier_air_import.get_settings", return_value=_settings()), \
         patch("openai.OpenAI", return_value=client):
        classify_page_image("x.pdf", 1, img, CANDIDATES, "gpt-6-luna", None)
    assert turn_of(img) == 0
