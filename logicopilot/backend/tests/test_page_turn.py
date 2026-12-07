"""Pages scanned sideways / upside down are turned upright before their fields are read
(app/core/page_turn.py, 2026-12-03). Live: MAA/AI/36014's 8 sideways Vishay invoices read the
right invoice number 7 times in 24 as scanned, 24 in 24 upright.

Each check answers only what it never gets wrong: a free pixel check says sideways or not; a
sideways page is shown to the classification AI already turned a quarter, so the AI only says
upright or upside down. Anything that does not fit leaves the page exactly as it was."""
import base64
import io
import random
from pathlib import Path
from unittest.mock import MagicMock, patch

import fitz
from PIL import Image, ImageDraw

from app.core import page_turn
from app.core.page_turn import (
    TURN_QUESTION, agreed_turn, image_for_ai, lines_run, record, turn_document, turn_of,
    turns_for, turns_for_whole,
)


def _text_page(path: Path, needs: int = 0) -> Path:
    """A portrait page of printed lines (rows of word-like dashes) that needs `needs` degrees
    CLOCKWISE to read normally (it is drawn upright, then turned that far counter-clockwise)."""
    rnd = random.Random(7)
    img = Image.new("L", (850, 1100), 255)
    d = ImageDraw.Draw(img)
    for y in range(60, 1040, 22):
        x = 60
        while x < 780:
            w = rnd.randint(18, 70)
            d.rectangle([x, y, min(x + w, 790), y + 9], fill=0)
            x += w + rnd.randint(8, 14)
    if needs:
        img = img.rotate(needs, expand=True, fillcolor=255)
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


# ---- what the classification AI is shown ---------------------------------------------------

def test_an_upright_page_is_shown_to_the_ai_exactly_as_it_is(tmp_path):
    page = _text_page(tmp_path / "p.png")
    shown, pre_turn, lines = image_for_ai(page)
    assert shown == page.read_bytes() and pre_turn == 0 and lines == "across"


def test_a_sideways_page_is_shown_turned_a_quarter_clockwise(tmp_path):
    page = _text_page(tmp_path / "p.png", 90)           # 1100 x 850, lines up and down
    shown, pre_turn, lines = image_for_ai(page)
    assert pre_turn == 90 and lines == "updown"
    with Image.open(io.BytesIO(shown)) as im:
        assert im.size == (850, 1100)
        assert lines_run(page) == "updown"
    turned = tmp_path / "shown.png"
    turned.write_bytes(shown)
    assert lines_run(turned) == "across"                 # now upright (or upside down)


def test_a_broken_picture_is_shown_as_it_is(tmp_path):
    broken = tmp_path / "b.png"
    broken.write_bytes(b"\x89PNG\r\n")
    assert image_for_ai(broken) == (b"\x89PNG\r\n", 0, None)


# ---- the turn decision: the AI is trusted only on upright against upside down -------------

def test_a_sideways_page_the_ai_then_sees_upright_needs_a_quarter():
    assert agreed_turn(0, 90, "updown") == 90


def test_a_sideways_page_the_ai_then_sees_upside_down_needs_three_quarters():
    assert agreed_turn(180, 90, "updown") == 270
    assert agreed_turn("180", 90, "updown") == 270


def test_a_sideways_page_that_still_looks_sideways_to_the_ai_is_left_alone():
    assert agreed_turn(90, 90, "updown") == 0
    assert agreed_turn(270, 90, "updown") == 0


def test_an_upside_down_page_is_turned_a_half():
    assert agreed_turn(180, 0, "across") == 180


def test_an_upright_page_is_never_turned_whatever_the_ai_says():
    for answer in (0, 90, 270, None, "x"):
        assert agreed_turn(answer, 0, "across") == 0


def test_unclear_print_or_a_strange_answer_never_turns():
    for answer in (0, 90, 180, 270):
        assert agreed_turn(answer, 0, None) == 0
    for answer in (None, "", "left", 45, {"x": 1}):
        assert agreed_turn(answer, 90, "updown") == 0


def test_record_writes_the_turn_beside_the_picture_and_clears_it_again(tmp_path):
    side = _text_page(tmp_path / "page_3.png", 90)
    assert record(side, 0, 90, "updown") == 90
    assert turn_of(side) == 90
    assert record(side, 90, 90, "updown") == 0           # a later answer that does not fit clears it
    assert turn_of(side) == 0
    assert turn_of(None) == 0


def test_record_never_raises(tmp_path):
    with patch.object(page_turn, "agreed_turn", side_effect=RuntimeError("boom")):
        assert record(tmp_path / "x.png", 0, 90, "updown") == 0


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
        pix = doc[0].get_pixmap(dpi=20)
        assert pix.width > pix.height                     # drawn turned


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
    record(pages / "page_2.png", 0, 90, "updown")
    item = {"page_images": [(1, pages / "page_1.png"), (2, pages / "page_2.png"), (3, pages / "page_3.png")]}
    assert turns_for(item, [2, 3]) == [90, 0]
    assert turns_for_whole(item) == [0, 90, 0]
    assert turns_for({"page_images": []}, [1]) == [0]
    assert turns_for_whole({}) == []


# ---- classification asks in the call it already makes -------------------------------------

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


def _sent_picture(client) -> Image.Image:
    content = client.chat.completions.create.call_args.kwargs["messages"][0]["content"]
    url = next(p["image_url"]["url"] for p in content if p.get("type") == "image_url")
    return Image.open(io.BytesIO(base64.b64decode(url.split(",", 1)[1])))


CANDIDATES = [{"key": "inv", "name": "Invoice", "doc_type": "Invoice", "fields": []}]


def test_every_classifier_shows_a_sideways_page_turned_and_records_the_turn(tmp_path):
    import importlib

    for mode in ("air_import", "air_export", "sea_import", "sea_export"):
        mod = importlib.import_module(f"app.core.classifier_{mode}")
        img = _text_page(tmp_path / f"{mode}_page_1.png", 90)
        client = _client('{"key": "inv", "confidence": 0.95, '
                         '"evidence": "Commercial Invoice No 6819916877", "turn": 0}')
        with patch(f"app.core.classifier_{mode}.get_settings", return_value=_settings()), \
             patch("openai.OpenAI", return_value=client):
            result = mod.classify_page_image("inv.pdf", 1, img, CANDIDATES, "gpt-6-luna", None)
        assert result and result["key"] == "inv", mode          # classification unchanged
        text = next(p["text"] for p in client.chat.completions.create.call_args.kwargs["messages"][0]["content"]
                    if p.get("type") == "text")
        assert TURN_QUESTION.strip() in text, mode
        assert _sent_picture(client).size == (850, 1100), mode  # shown already turned a quarter
        assert turn_of(img) == 90, mode


def test_an_upright_page_is_sent_unchanged_and_not_turned(tmp_path):
    from app.core.classifier_air_import import classify_page_image

    img = _text_page(tmp_path / "page_1.png")
    client = _client('{"key": "inv", "confidence": 0.95, "evidence": "Commercial Invoice", "turn": 90}')
    with patch("app.core.classifier_air_import.get_settings", return_value=_settings()), \
         patch("openai.OpenAI", return_value=client):
        classify_page_image("x.pdf", 1, img, CANDIDATES, "gpt-6-luna", None)
    assert _sent_picture(client).size == (850, 1100)
    assert turn_of(img) == 0


def test_a_page_needing_three_quarters_and_an_unplaced_page_still_record_their_turn(tmp_path):
    from app.core.classifier_air_import import classify_page_image

    img = _text_page(tmp_path / "page_1.png", 270)
    # Turned a quarter for the AI it is upside down, so the AI says 180.
    client = _client('{"key": null, "confidence": 0.1, "evidence": "", "turn": 180}')
    with patch("app.core.classifier_air_import.get_settings", return_value=_settings()), \
         patch("openai.OpenAI", return_value=client):
        assert classify_page_image("x.pdf", 1, img, CANDIDATES, "gpt-6-luna", None) is None
    assert turn_of(img) == 270


def test_an_upside_down_page_is_turned_a_half(tmp_path):
    from app.core.classifier_air_import import classify_page_image

    img = _text_page(tmp_path / "page_1.png", 180)
    client = _client('{"key": "inv", "confidence": 0.95, "evidence": "Commercial Invoice", "turn": 180}')
    with patch("app.core.classifier_air_import.get_settings", return_value=_settings()), \
         patch("openai.OpenAI", return_value=client):
        classify_page_image("x.pdf", 1, img, CANDIDATES, "gpt-6-luna", None)
    assert turn_of(img) == 180


# ------------------------------- a page the pixel check cannot read (added 7 Dec 2026)

def test_an_unreadable_page_is_turned_when_the_ai_says_upside_down():
    """180 has no left or right in it, so the one thing the AI is trusted on still counts."""
    assert page_turn.agreed_turn(180, pre_turn=0, lines=None) == 180


def test_an_unreadable_page_is_left_alone_when_the_ai_claims_sideways():
    """Left against right is exactly what the AI cannot be trusted with - nothing changes."""
    assert page_turn.agreed_turn(90, pre_turn=0, lines=None) == 0
    assert page_turn.agreed_turn(270, pre_turn=0, lines=None) == 0


def test_an_unreadable_page_with_no_answer_is_left_alone():
    assert page_turn.agreed_turn(None, pre_turn=0, lines=None) == 0
    assert page_turn.agreed_turn("", pre_turn=0, lines=None) == 0
    assert page_turn.agreed_turn("sideways", pre_turn=0, lines=None) == 0


def test_the_settled_cases_are_unchanged():
    assert page_turn.agreed_turn(0, pre_turn=90, lines="updown") == 90
    assert page_turn.agreed_turn(180, pre_turn=90, lines="updown") == 270
    assert page_turn.agreed_turn(90, pre_turn=90, lines="updown") == 0
    assert page_turn.agreed_turn(180, pre_turn=0, lines="across") == 180
    assert page_turn.agreed_turn(0, pre_turn=0, lines="across") == 0
