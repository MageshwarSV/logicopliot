"""A page the pixel check cannot judge, called sideways by the classification AI, gets a second
look: shown turned a quarter, the AI only says upright or upside down (MAA/AI/37566, 10 Dec 2026:
4 of 8 sideways Vishay invoices measured "cannot tell" and were never turned)."""
import base64
import io
import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from PIL import Image

from app.core import page_turn


def _page(tmp_path: Path, size=(70, 100)) -> Path:
    p = tmp_path / "page_1.png"
    Image.new("RGB", size, "white").save(p)
    return p


@pytest.mark.parametrize("answer,pre,lines,want", [
    (90, 0, None, True), ("270", 0, None, True),
    (0, 0, None, False), (180, 0, None, False), (None, 0, None, False), ("x", 0, None, False),
    (90, 0, "across", False),            # the pixel check is sure the lines run across
    (270, 90, "updown", False),          # already shown turned - agreed_turn decides that case
])
def test_which_pages_get_a_second_look(answer, pre, lines, want):
    assert page_turn.wants_second_look(answer, pre, lines) is want


def test_record_turns_an_unclear_page_the_second_look_settles(tmp_path):
    p = _page(tmp_path)
    with patch.object(page_turn, "second_look", return_value=270) as look:
        assert page_turn.record(p, 90, 0, None) == 270
    look.assert_called_once_with(p)
    assert page_turn.turn_of(p) == 270


def test_record_makes_no_extra_call_for_a_clear_or_upright_page(tmp_path):
    p = _page(tmp_path)
    with patch.object(page_turn, "second_look") as look:
        assert page_turn.record(p, 0, 0, None) == 0
        assert page_turn.record(p, 90, 0, "across") == 0
        assert page_turn.record(p, 0, 90, "updown") == 90
    look.assert_not_called()


def _ai(answer):
    resp = MagicMock()
    resp.choices = [MagicMock()]
    resp.choices[0].message.content = json.dumps({"turn": answer})
    return resp


@pytest.mark.parametrize("said,turn", [(0, 90), (180, 270), ("180", 270), (90, 0), (270, 0), (None, 0)])
def test_second_look_trusts_only_upright_or_upside_down(tmp_path, said, turn):
    p = _page(tmp_path)
    settings = MagicMock(openai_api_key="k", vision_engine_model="vision-model")
    with patch("app.core.config.get_settings", return_value=settings), \
         patch("app.core.llm.create_chat_completion_with_retry", return_value=_ai(said)) as call:
        assert page_turn.second_look(p) == turn
    # The page is shown turned a quarter: a 70x100 page goes as 100x70.
    url = call.call_args.kwargs["messages"][0]["content"][1]["image_url"]["url"]
    shown = Image.open(io.BytesIO(base64.b64decode(url.split(",", 1)[1])))
    assert shown.size == (100, 70)
    assert call.call_args.kwargs["model"] == "vision-model"


def test_second_look_leaves_the_page_alone_on_any_trouble(tmp_path):
    p = _page(tmp_path)
    settings = MagicMock(openai_api_key="k", vision_engine_model="m")
    with patch("app.core.config.get_settings", return_value=settings), \
         patch("app.core.llm.create_chat_completion_with_retry", side_effect=RuntimeError("down")):
        assert page_turn.second_look(p) == 0
    with patch("app.core.config.get_settings", return_value=MagicMock(openai_api_key="")):
        assert page_turn.second_look(p) == 0
