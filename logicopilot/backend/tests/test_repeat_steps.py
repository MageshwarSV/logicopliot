"""Repeat for each (every product of every invoice) and "work out the number" (app/core/repeat_steps.py)."""
import pytest

from app.core import repeat_steps as rs
from app.core.mail_table_runs import _left_after_save


@pytest.mark.parametrize("job_no,weight", [
    ("MAA/SI/04229/26-27", "422.9"), ("MAA/SI/04230/26-27", "423"), ("MAA/SI/04440/26-27", "444"),
    ("MAA/SI/04047/26-27", "404.7"), ("MAA/SI/10000/26-27", "1000"), ("4705", "470.5"),
])
def test_weight_out_of_the_job_number(job_no, weight):
    assert rs.worked_out({"take_number": 1, "divide_by": 10}, job_no) == weight


def test_other_numbers():
    assert rs.worked_out({"take_number": 2}, "MAA/SI/04440/26-27") == "26"
    assert rs.worked_out({"divide_by": 1000}, "4,050 KGS") == "4.05"
    assert rs.worked_out({}, "MAA/SI/04440/26-27") == "MAA/SI/04440/26-27"
    for bad in ({"take_number": 9}, {"take_number": 1, "divide_by": "x"}):
        with pytest.raises(ValueError):
            rs.worked_out(bad, "MAA/SI/04440/26-27")
    with pytest.raises(ValueError):
        rs.worked_out({"take_number": 1}, "New Entry")


def test_what_was_left_after_save():
    done = ["step 41 get_text ok", "step 42 click ok", "step 46 fill ok"]
    assert _left_after_save({"log": done}) is None
    assert _left_after_save({"log": ["step 5 fill: not on this screen — skipped"] + done}) is None
    said = _left_after_save({"log": done[:2] + ["step 46 fill: not on this screen — skipped, continuing"]})
    assert "by hand" in said and "step 46" in said
    assert "step 46" in _left_after_save({"log": done[:1] + ["step 46 fill FAILED: no number"]})


# The ERP's Product screen: products per invoice, Edit -> General -> Add -> number + date -> Update,
# and the rows are on the Main tab only.
ERP = """<!doctype html><html><body><iframe id=ifrmInfo srcdoc='
<select id=inv onchange="show()"><option value=1>INV-A</option><option value=6>INV-B</option></select><span id=dt></span>
<a href="javascript:void 0" id=main onclick="tab(1)">Main</a> <a href="javascript:void 0" id=gen onclick="tab(2)">General</a>
<table id=t1></table>
<div id=t2 style="display:none"><button id=add disabled onclick="box.style.display=``">Add</button>
<span id=box style="display:none"><input id=no><input id=d></span></div>
<a href="javascript:void 0" id=edit onclick="add.disabled=false">Edit</a> <a href="javascript:void 0" id=upd onclick="upd()">Update</a><p id=out></p>
<script>
const P={"INV-A":["a1"],"INV-B":["b1","b2","b3"]}, D={"INV-A":"09-Sep-2026","INV-B":"10-Sep-2026"};let cur=null;const saved=[];
const now=()=>inv.options[inv.selectedIndex].text;
function show(){dt.textContent=D[now()];t1.innerHTML=P[now()].map(p=>`<tr class="g" onclick="cur=this.innerText.trim()"><td>${p}</td></tr>`).join("");cur=null;tab(1)}
function tab(n){t1.style.display=n==1?"":"none";t2.style.display=n==2?"":"none"}
function upd(){if(MISSING&&cur=="b2")return;saved.push(now()+":"+cur+"="+no.value+"@"+d.value);no.value="";d.value="";box.style.display="none";add.disabled=true;out.textContent=saved.join(" ")}
const MISSING=false;show();</script>'></iframe>
<button id=save onclick="document.getElementById('n').textContent='MAA/SI/04229/26-27'">Save</button><p id=n></p><input id=wt></body></html>"""

F = ["#ifrmInfo"]
INNER = [
    {"action": "click", "selector": "#edit", "frames": F}, {"action": "click", "selector": "#gen", "frames": F},
    {"action": "click", "selector": "#add", "frames": F},
    {"action": "fill", "selector": "#no", "frames": F, "value": "[[invoice_no]]"},
    {"action": "fill", "selector": "#d", "frames": F, "value": "[[invoice_date]]"},
    {"action": "click", "selector": "#upd", "frames": F}, {"action": "click", "selector": "#main", "frames": F}]


def _steps(inner=INNER):
    return [
        {"action": "each_item", "selector": "#inv", "frames": F, "then_steps": [
            {"action": "get_text", "selector": "#inv", "frames": F, "capture_as": "invoice_no"},
            {"action": "get_text", "selector": "#dt", "frames": F, "capture_as": "invoice_date"},
            {"action": "each_item", "selector": "tr.g", "frames": F, "then_steps": inner}]},
        {"action": "get_text", "selector": "#out", "frames": F, "capture_as": "grid"},
        {"action": "click", "selector": "#save"},
        {"action": "get_text", "selector": "#n", "capture_as": "ERP_Job_No", "is_success_check": True},
        {"action": "fill", "selector": "#wt", "value": "[[ERP_Job_No]]", "take_number": 1, "divide_by": 10}]


@pytest.fixture()
def erp(tmp_path):
    pytest.importorskip("playwright")
    page = tmp_path / "erp.html"
    page.write_text(ERP, encoding="utf8")
    return page.as_uri()


def _run(url, steps):
    from app.core.browser import play_steps

    return play_steps(url, None, steps, {}, headless=True, ai_scope="marked")


def test_every_product_of_every_invoice(erp):
    got = _run(erp, _steps())
    assert got["captured"]["grid"]["value"] == (
        "INV-A:a1=INV-A@09-Sep-2026 INV-B:b1=INV-B@10-Sep-2026 "
        "INV-B:b2=INV-B@10-Sep-2026 INV-B:b3=INV-B@10-Sep-2026"), got["log"]
    assert got["captured"]["ERP_Job_No"]["value"] == "MAA/SI/04229/26-27"
    assert got["status"] == "ok" and any("worked out 422.9" in x for x in got["log"]), got["log"]
    assert _left_after_save(got) is None


def test_a_step_that_cannot_be_done_stops_before_save(erp):
    got = _run(erp, _steps([{"action": "click", "selector": "#nowhere", "frames": F, "description": "Ex-Bond Info"}] + INNER))
    assert got["status"] == "failed" and "Ex-Bond Info" in got["reason"], got
    assert "ERP_Job_No" not in got["captured"]


def test_nothing_to_repeat_for_stops_the_run(erp):
    steps = _steps()
    steps[0] = {"action": "each_item", "selector": "tr.none", "frames": F, "timeout": 1, "then_steps": INNER}
    assert "nothing to repeat for" in _run(erp, steps)["reason"]
    steps[0]["is_optional"] = True
    assert _run(erp, steps)["status"] == "ok"


def test_boxes_the_update_button_closes_do_not_stop_the_run(tmp_path, monkeypatch):
    pytest.importorskip("playwright")
    import app.core.llm as llm

    monkeypatch.setattr(llm, "ai_classify_outcome", lambda *a, **k: {})   # no answer = "blocked"
    page = tmp_path / "ship.html"
    page.write_text("<input id=a><input id=b><input id=c><button id=u onclick=\"document.querySelectorAll("
                    "'input').forEach(e=>e.disabled=true)\">Update</button><button id=x onclick=\"n.textContent"
                    "='closed'\">Close</button><p id=n>open</p>", encoding="utf8")
    steps = [{"action": "fill", "selector": "#a", "value": "1"}, {"action": "click", "selector": "#u"},
             {"action": "click", "selector": "#x"}, {"action": "get_text", "selector": "#n", "capture_as": "end"}]
    assert _run(page.as_uri(), steps)["status"] != "ok"
    steps[1]["locks_ok"] = steps[2]["locks_ok"] = True
    got = _run(page.as_uri(), steps)
    assert got["status"] == "ok" and got["captured"]["end"]["value"] == "closed", got["log"]
