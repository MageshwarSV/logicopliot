"""The quotation read without fixed pauses, on a stand-in job screen in a real browser: it waits for what the next
step needs, and keeps nothing when the open screen is another job."""
import time

import pytest

from app.integrations.erp_quotation_read import quotation_step

JOB = "MAA/SI/04433/26-27"
# Entity tab -> Customer row -> Edit -> the form fills late (name first, then the address) -> Cancel
PAGE = """
<html><body><label>Job Number</label><input id="jn" value="%(no)s" disabled>
<a href="#" onclick="later(() => show('grid'));return false">Entity</a>
<div id="grid" style="display:none"><table>
<tr onclick="later(() => show('edit'))"><td>Customer</td><td>NOKIA</td><td>x</td></tr></table>
<a href="#" id="edit" style="display:none" onclick="edit(this);return false">Edit</a>
<table id="form" style="display:none"><tr><td>Name</td><td><input id="nm" type="text"></td></tr>
<tr><td>Address</td><td><select id="ad"><option></option><option>ORAGADAM (8)</option></select></td></tr></table></div>
<script>
const later = f => setTimeout(f, %(lag)s), show = i => { document.getElementById(i).style.display = ''; };
function edit(a) {
  if (a.textContent === 'Cancel') { later(() => { a.textContent = 'Edit'; window.cancelled = 1; }); return; }
  later(() => { a.textContent = 'Cancel'; show('form'); nm.value = 'NOKIA SOLUTIONS';
                later(() => { ad.selectedIndex = 1; %(swap)s }); });
}
</script></body></html>"""


@pytest.fixture(scope="module")
def browser():
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        b = pw.chromium.launch()
        yield b
        b.close()


def _read(browser, tmp_path, *, no=JOB, lag=400, swap="", fast=True):
    ctx = browser.new_context()
    page = ctx.new_page()
    page.set_content(PAGE % {"no": no, "lag": lag, "swap": swap})
    t = time.time()
    out = quotation_step(live=True, fast=fast)(page, ctx, tmp_path, "s", {"_open_job_no": JOB})
    out["took"], out["cancelled"] = time.time() - t, page.evaluate("window.cancelled || 0")
    ctx.close()
    return out


def test_it_waits_for_the_late_address_and_leaves_with_cancel(browser, tmp_path):
    out = _read(browser, tmp_path)
    assert (out["name"], out["branch"], out["branch_sno"], out["cancelled"]) == ("NOKIA SOLUTIONS", "ORAGADAM", "8", 1)
    assert "waited_long" not in out and out["took"] < 8


def test_the_careful_way_reads_the_same(browser, tmp_path):
    out = _read(browser, tmp_path, fast=False)
    assert (out["name"], out["branch"]) == ("NOKIA SOLUTIONS", "ORAGADAM")


def test_another_jobs_screen_is_never_read(browser, tmp_path, monkeypatch):
    monkeypatch.setattr("app.integrations.erp_quotation_read.WAIT_S", 1)
    out = _read(browser, tmp_path, no="MAA/SI/09999/26-27")
    assert "does not show job" in out["error"] and not out["name"] and not out["steps"]


def test_a_screen_that_becomes_another_job_keeps_nothing(browser, tmp_path):
    out = _read(browser, tmp_path, swap="jn.value = 'MAA/SI/09999/26-27';")
    assert "no longer shows" in out["error"] and not out["name"] and not out["branch"]
