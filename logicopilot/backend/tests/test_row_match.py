"""Every line of the mail gets a row of its own in the ERP's table, and Save is pressed again when the ERP
did not take it (app/core/row_match.py, `press_again`) - the Ex-Bond mail of 30 Dec 2026."""
import json
import re

import pytest

from app.core.row_match import pick

HEAD = "Inbond Invoice No.|Inv / Item Sr. No.|Balance quantity|Item Description|Exbond Quantity"
STEP = {"action": "fill", "field_label": "Qty", "row_key": "Part No", "row_column": "Exbond Quantity", "row_tick": True}


def test_which_row():
    assert pick(["10"], ["10"]) == [0]
    assert pick(["370", "586"], ["370", "586"]) == [0, 1]
    assert pick(["370", "586"], ["400", "100", "600"]) == [0, 2]   # the second row cannot take 586
    assert pick(["586", "370"], ["370", "586"]) == [1, 0]          # listed the other way round
    assert pick(["586"], ["370", "586"]) == [1]
    assert pick(["9"], ["5"]) == [0]                               # too much: the ERP itself says so
    assert pick(["1", "2"], [None, ""]) == [0, 1]
    assert pick(["1,000.5"], ["1000.500000", "2"]) == [0]
    assert pick(["78500", "39250"], ["80000"]) is None


def _run(tmp_path, rows, parts, qty, extra=None):
    pytest.importorskip("playwright")
    from app.core.browser import play_steps

    trs = "".join(f"<tr class=r><td><input type=checkbox></td><td>HF1</td><td>1 / {n}</td><td>{bal}</td><td>[{code}] TRAY"
                  f" (PLASTIC)</td><td><input class=q></td></tr>" for n, (code, bal) in enumerate(rows, 1))
    page = tmp_path / "exb.html"
    page.write_text("<table><tr><td></td>" + "".join(f"<td>{h}</td>" for h in HEAD.split("|")) + f"</tr>{trs}</table>"
                    "<button id=ok onclick=\"out.textContent=[...document.querySelectorAll('tr.r')].map((r,n)=>r.querySelector("
                    "'[type=checkbox]').checked?(n+1)+'='+r.querySelector('.q').value:'').filter(Boolean).join(' ')\">Ok</button>"
                    "<p id=out></p>", encoding="utf8")
    got = play_steps(page.as_uri(), None, [STEP, {"action": "click", "selector": "#ok"},
                                           {"action": "get_text", "selector": "#out", "capture_as": "out"}],
                     {}, headless=True, ai_scope="marked", rows={"Part No": parts, "Qty": qty})
    return got, (got["captured"].get("out") or {}).get("value")


def test_a_part_on_two_lines_fills_two_rows(tmp_path):
    got, out = _run(tmp_path, [("7QJ37-471-SD35-HF", "83.0"), ("7QJ37-466-TB6-HF", "370.0"), ("7QJ37-466-TB6-HF", "586.0")],
                    ["7QJ37-466-TB6-HF", "7QJ37-466-TB6-HF", "7QJ37-471-SD35-HF"], ["370", "586", "83"])
    assert out == "1=83 2=370 3=586", got["log"]


def test_hyphens_and_look_alikes(tmp_path):
    got, out = _run(tmp_path, [("MLB-7A-25B616HF", "16"), ("MLB-7A-25B616HF", "1"), ("118S002481", "9"), ("118S00248", "9")],
                    ["MLB-7A-25B616-HF", "MLB-7A-25B616-HF", "118S00248"], ["16", "1", "5"])
    assert out == "1=16 2=1 4=5", got["log"]


def test_more_lines_than_rows_stops_and_says_so(tmp_path):
    got, out = _run(tmp_path, [("103S00558A", "80000"), ("118S00248", "40000")], ["103S00558A"] * 2, ["78500", "39250"])
    assert got["status"] == "failed" and out is None
    assert "is on 2 lines of the mail but the ERP's table has 1 row" in json.dumps(got), got


def test_a_part_the_erp_does_not_have(tmp_path):
    got, out = _run(tmp_path, [("118S00266", "5"), ("118S00610", "5")], ["118S00266", "118S01049"], ["1", "2"])
    assert out is None and "'118S01049' is not in the ERP's table" in json.dumps(got), got


SAVE = [{"action": "click", "selector": "#s", "description": "Save", "press_again": True},
        {"action": "click", "selector": "#okbox", "description": "Ok - saved", "is_optional": True},
        {"action": "get_text", "selector": "#n", "capture_as": "No", "is_success_check": True},
        {"action": "click", "selector": "#x", "description": "Save & Close"}]


def _save(tmp_path, script, steps=SAVE):
    pytest.importorskip("playwright")
    from app.core.browser import play_steps

    page = tmp_path / "s.html"
    page.write_text("<button id=s onclick='save()'>Save</button><button id=x>Close</button><p id=n style='display:none'></p>"
                    f"<p id=c>0</p><script>let k=0;function done(){{n.textContent='MAA/SI/1';n.style.display=''}}"
                    f"function save(){{k++;c.textContent=k;{script}}}</script>", encoding="utf8")
    got = play_steps(page.as_uri(), None, [*steps, {"action": "get_text", "selector": "#c", "capture_as": "presses"}], {},
                     headless=True, ai_scope="marked")
    return got, got["captured"]["presses"]["value"], (got["captured"].get("No") or {}).get("value")


def test_save_the_erp_did_not_take_is_pressed_again(tmp_path):
    got, presses, no = _save(tmp_path, "if(k==2)done()")
    assert (presses, no) == ("2", "MAA/SI/1") and any("pressed again" in x for x in got["log"]), got["log"]


@pytest.mark.parametrize("script", ["done()", "setTimeout(done,7000)", "alert('Credit Limit exceeded');setTimeout(done,14000)"])
def test_save_the_erp_took_is_pressed_once(tmp_path, script):
    got, presses, no = _save(tmp_path, script)
    assert (presses, no) == ("1", "MAA/SI/1"), got["log"]


def test_without_the_option_nothing_changes(tmp_path):
    steps = [{k: v for k, v in s.items() if k != "press_again"} for s in SAVE]
    got, presses, _no = _save(tmp_path, "if(k==2)done()", steps)
    assert presses == "1" and not any("pressed again" in x for x in got["log"])
