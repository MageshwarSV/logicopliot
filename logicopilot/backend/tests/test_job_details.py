"""One robot: the other tabs of an ERP job read in the quotation's visit (app/core/job_details.py) - on a stand-in job
screen in a real browser, built as Live IMPEX draws it; what is stored, which jobs are read, and that the quotation
is never touched by it."""
from datetime import date, timedelta

import pytest

from app.core import dsr, job_details as jd, ooc_quotation_read as oq
from app.integrations import erp_job_details_read as read
from app.models.bond_profile import BondProfile
from app.models.dsr import DsrProfile, ErpJobDetail
from app.models.erp_job_register import ErpJobRegister
from tests.conftest import make_tenant

JOB = "MAA/SI/00001/26-27"


def _stone(n, name, when):
    return (f'<tr><td><table><tr><td><input type="checkbox" id="dgStage_ctl{n:02d}_chkStageDate"></td><td>'
            f'<span>*</span> &nbsp;<span>{name}</span> <span>dd-MMM-yyyy HH:mm</span></td></tr></table></td><td><table><tr>'
            f'<td><input type="text" id="dgStage_ctl{n:02d}_dteStageDate" value="{when}"></td><td></td></tr></table></td></tr>')


STONES = [("BE Filed", "11-Dec-2026 18:29"), ("Assessed", "11-Dec-2026 20:52"), ("Duty Paid", "dd-mmm-yyyy hh:mm"),
          ("Out of charge", "12-Dec-2026 05:44"), ("Delivery", "dd-mmm-yyyy hh:mm")]
PAGE = f"""<html><body><table><tr><td>Job Number</td><td><input id="txtJobNo" value="{JOB}"></td></tr></table>
<a href="#" onclick="go('General')">General</a> <a href="#" onclick="go('Shipment')">Shipment</a>
<a href="#" onclick="go('Product')">Product</a> <a href="#" onclick="go('Bond')">Bond/Cert.</a>
<a href="#" onclick="go('Invoice')">Invoice</a>
<a href="#" id="x_MainTabsLink17" title="Tracking" onclick="go('Tracking')"><i>o</i></a>
<a href="#" id="x_MainTabsLink15" title="Icegate" onclick="go('Icegate')"><i>o</i></a>
<div id="General" class="t"><table><tr><td>BE No</td><td><input id="p_txtBENumber" value="1234567"></td></tr>
 <tr><td>BE Type</td><td><select id="p_ddlBEType"><option>In-Bond</option></select></td></tr>
 <tr><td>Importer</td><td><input id="p_puOrgName_txtName" value="MADE UP IMPORTS"></td></tr></table></div>
<div id="Shipment" class="t"></div><div id="Product" class="t"></div><div id="Bond" class="t"></div>
<div id="Invoice" class="t"><a href="#" onclick="document.getElementById('vt').style.display='';return false">Value Totals(Calculated)</a>
 <table id="vt" style="display:none"><tr><td>Total Assessable Value</td><td>1,000.50 INR</td></tr>
 <tr><td>Total Basic Duty</td><td>100.00 INR</td></tr><tr><td>Total SWS Duty</td><td>10.00 INR</td></tr>
 <tr><td>Total IGST</td><td>199.89 INR</td></tr><tr><td>Total Duty</td><td>310.00 INR</td></tr></table></div>
<div id="Tracking" class="t"><table><tr><td>Customer Remark</td><td><input id="p_txtCustRemark" value="CALL FIRST"></td></tr></table>
 <table><tr><td>Milestone Name</td><td>Actual Date</td></tr>{"".join(_stone(i, *s) for i, s in enumerate(STONES, 2))}</table>
 <textarea id="p_txtRemark">HELD AT CFS</textarea></div>
<div id="Icegate" class="t"><table><tr><td>Date</td><td>Trans Type</td><td>Description</td></tr>
 <tr><td>12-Dec-2026 05:49:40 AM</td><td>Out of Charge</td><td>(SKIPPED-ALREADY) ChallanNo=1 TotAmount=999</td></tr>
 <tr><td>12-Dec-2026 05:49:30 AM</td><td>Gate Pass</td><td>Gatepass received</td></tr>
 <tr><td>12-Dec-2026 05:49:23 AM</td><td>Out of Charge</td><td>Out of Charge received ChallanNo=1 TotAmount=310</td></tr></table></div>
<script>function go(t) {{ window.seen = (window.seen || []).concat(t);
 if (window.stuck && (t === 'Tracking' || t === 'Icegate')) return;
 if (t === 'Product' || t === 'Invoice') window.stuck = true;
 document.querySelectorAll('.t').forEach(d => d.style.display = d.id === t ? '' : 'none'); }} go('General'); window.seen = [];</script>
</body></html>"""


@pytest.fixture(scope="module")
def browser():
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        b = pw.chromium.launch()
        yield b
        b.close()


@pytest.fixture()
def page(browser, monkeypatch):
    from app.core import erp_explorer as ex

    monkeypatch.setattr(ex, "_settle", lambda p, ms=0: p.wait_for_timeout(20))
    ctx = browser.new_context()
    p = ctx.new_page()
    p.set_content(PAGE)
    yield p
    ctx.close()


def test_the_whole_job_is_read_from_the_screen(page):
    got = read.read_tabs(page, read.FULL, JOB)
    d = got["data"]
    assert got["missed"] == [] and d["be_no"] == "1234567"
    assert [d[k] for k in ("assessable_value", "bcd", "sws", "igst", "duty_total")] == ["1000.50", "100.00", "10.00", "199.89", "310.00"]
    assert d["milestones"] == {"BE Filed": "11-Dec-2026 18:29", "Assessed": "11-Dec-2026 20:52", "Duty Paid": "",
                               "Out of charge": "12-Dec-2026 05:44", "Delivery": ""}     # the names of the screen
    assert d["remarks"] == "HELD AT CFS" and d["customer_remark"] == "CALL FIRST"
    assert d["challan_amount"] == "310" and d["gate_pass"].startswith("12-Dec-2026")     # not the skipped message's


def test_the_light_look_opens_two_tabs_only_and_another_job_is_never_read(page):
    got = read.read_tabs(page, read.LIGHT, JOB)
    assert page.evaluate("window.seen") == ["Tracking", "Icegate"] and "be_no" not in got["data"]
    got = read.read_tabs(page, read.FULL, "MAA/SI/09999/26-27")
    assert got["data"] == {} and "does not show job" in got["error"]


def test_a_tab_whose_content_does_not_come_is_missed_not_read_as_empty(page):
    page.evaluate("window.stuck = true")           # Live IMPEX after the Invoice tab: the click is taken, nothing loads
    got = read.read_tabs(page, read.LIGHT, JOB)
    assert got["missed"] == ["Tracking", "Icegate"] and got["data"] == {}


def test_a_branch_shown_by_its_number_only_is_no_delivery_place():
    assert [dsr.place(x) for x in ("BRANCH # 1 (1)", "9 (9)", "ORAGADAM - BR-0 (0)")] == ["", "", "ORAGADAM"]


def _q(**k):
    return {"steps": [{"step": "cancel", "ok": True}], "name": "MADE UP", "branch": "CHENNAI", **k}


def test_the_quotation_is_kept_first_and_a_failure_after_it_loses_nothing(monkeypatch):
    kept = []

    def boom(*_a):
        assert kept == [JOB]                       # saved before another tab is touched
        raise RuntimeError("the window closed")
    monkeypatch.setattr(read, "read_tabs", boom)
    step = jd.visit(lambda *_a: _q(), {JOB: jd.FULL}, lambda no, got: kept.append(no))
    out = step(None, None, None, "s", {"_open_job_no": JOB})
    assert out["name"] == "MADE UP" and "error" not in out and "the window closed" in out["details"]["error"]
    # not a job that needs it, a failed quotation, an edit panel that did not close: nothing more is clicked
    for q, no in ((_q(), "OTHER"), (_q(error="x"), JOB), (_q(steps=[{"step": "cancel", "ok": False}]), JOB)):
        out = jd.visit(lambda *_a, q=q: q, {JOB: jd.FULL}, kept.append)(None, None, None, "s", {"_open_job_no": no})
        assert "details" not in out


def test_a_light_look_changes_only_what_it_read(db_session):
    t = make_tenant(db_session, name="T")
    full = {"tabs": ["General", "Tracking", "Icegate"], "missed": [],
            "data": {"be_no": "1", "duty_total": "310.00", "cfs": "OLD", "milestones": {"Delivery": "12-Dec-2026 10:00"}, "remarks": "A",
                     "icegate_read": "1", "ooc_message": "12-Dec-2026"}}
    assert jd.save(db_session, t.id, JOB, full)
    assert jd.save(db_session, t.id, JOB, {"tabs": ["Tracking"], "missed": ["Icegate"], "data": {"milestones": {"Delivery": ""}}})
    got = jd.get(db_session, t.id, JOB)
    assert got["duty_total"] == "310.00" and got["milestones"] == {"Delivery": ""} and "remarks" not in got     # taken back in the ERP
    assert got["ooc_message"] == "12-Dec-2026"                                   # Icegate did not open: kept
    assert not jd.save(db_session, t.id, JOB, {"error": "closed", "data": {}}) and jd.get(db_session, t.id, JOB) == got
    jd.save(db_session, t.id, JOB, {"tabs": ["General"], "missed": ["Invoice"], "data": {"be_no": "1"}})
    assert jd.get(db_session, t.id, JOB)["duty_total"] == "310.00"               # a tab that did not open
    jd.save(db_session, t.id, JOB, {"tabs": ["General"], "missed": [], "data": {"be_no": "1"}})
    assert "cfs" not in jd.get(db_session, t.id, JOB)                            # read in full: gone in the ERP, gone here


def _world(db):
    t = make_tenant(db, name="T")
    t.bond_documents_enabled = True
    db.add(BondProfile(tenant_id=t.id, consignee_key="BONDED IMPORTS", importer_name="BONDED IMPORTS", warehouse_code="W1",
                       branch_label="W", erp_branch="1"))
    db.add(DsrProfile(tenant_id=t.id, name="A", enabled=True, customer="MADE UP", stream="Sea Import", branches=["MAA"],
                      sheets=[{"name": "LIVE"}]))
    db.add(DsrProfile(tenant_id=t.id, name="Off", enabled=False, customer="SLEEPING", stream="Sea Import", branches=["MAA"],
                      sheets=[{"name": "LIVE"}]))

    def reg(n, customer, party="X", **k):
        r = ErpJobRegister(tenant_id=t.id, erp_job_no=f"MAA/SI/{n:05d}/26-27", branch="MAA", stream="Sea Import", trans_mode="Sea",
                           job_type="Import", customer=customer, party_name=party, be_sb_no=str(1000 + n), report="pending",
                           job_date=date.today() - timedelta(days=3), **k)
        db.add(r)
        return r
    rows = [reg(1, "MADE UP LTD"), reg(2, "SLEEPING LTD"), reg(3, "Z", "BONDED IMPORTS", doc_type="In-Bond"),
            reg(4, "Z", "BONDED IMPORTS", doc_type="Home")]
    db.commit()
    return t, rows


def test_only_switched_on_dsrs_and_bonded_importers_are_read_further(db_session):
    t, rows = _world(db_session)
    assert jd.wanted(db_session, t.id, rows) == {rows[0].erp_job_no: jd.FULL, rows[2].erp_job_no: jd.BOND}
    jd.save(db_session, t.id, rows[2].erp_job_no, {"tabs": ["General"], "missed": [], "data": {"be_no": "1003", "duty_total": "5"}})
    assert rows[2].erp_job_no not in jd.wanted(db_session, t.id, rows)           # read already


def test_the_quotation_run_saves_both(db_session, monkeypatch):
    from app.core import erp_final_pull

    t, rows = _world(db_session)

    def pull(_db, *, next_job, on_job_done, show_me, **_k):
        while (it := next_job()) is not None:
            on_job_done(it, {"show_me": show_me(None, None, None, "s", {"_open_job_no": it["job_no"]})})
        return {"error": "", "jobs": [1]}
    monkeypatch.setattr(erp_final_pull, "run_final_pull", pull)
    monkeypatch.setattr("app.integrations.erp_quotation_read.quotation_step", lambda **_k: lambda *_a: _q())

    def tabs(_job, names, no):
        if no == rows[2].erp_job_no:
            raise RuntimeError("window gone")
        return {"tabs": ["General"], "missed": [], "data": {"be_no": "1001", "duty_total": "310.00"}}
    monkeypatch.setattr(read, "read_tabs", tabs)
    out = oq.run(db_session, t.id, daytime=False)
    assert (out["jobs"], out["found"], out["failed"], out["details"], out["details_failed"]) == (4, 4, 0, 1, 1)
    assert all(r.quotation == "MADE UP" and not r.quotation_tries for r in rows)
    assert {d.erp_job_no: bool(d.data) for d in db_session.query(ErpJobDetail).all()} == {rows[0].erp_job_no: True, rows[2].erp_job_no: False}


def test_the_night_turn_is_light_and_goes_through_the_branch_logins(db_session, monkeypatch):
    t, rows = _world(db_session)
    jd.save(db_session, t.id, rows[0].erp_job_no, {"tabs": ["General", "Tracking"], "missed": [],
                                                   "data": {"be_no": "1001", "duty_total": "310", "milestones": {"Delivery": ""}}})
    order, kinds = dsr.to_read(db_session, t.id)
    assert kinds == {rows[0].erp_job_no: jd.LIGHT} and order == [rows[0]]
    seen = []

    def on_branch(_db, bs, mode, items, on_done, _today, *, step, stop, go_on):
        assert not stop() and go_on
        seen.append((bs["branch"], mode, step.task))
        for r in items:
            on_done(r, {"show_me": {"tabs": ["Tracking"], "data": {"milestones": {"Out of charge": "12-Dec-2026 05:44"}}}})
    monkeypatch.setattr(oq, "branch_logins", lambda *_a: {"MAA": {"id": "b", "branch": "Chennai", "code": "MAA"}})
    monkeypatch.setattr(oq, "_read_on_branch", on_branch)
    monkeypatch.setattr(dsr, "in_maintenance", lambda *_a: False)
    assert dsr.run(db_session, t.id)["read"] == 1 and seen == [("Chennai", "Sea", "erp_job_details_read")]
    db_session.expire_all()
    p = db_session.query(DsrProfile).filter(DsrProfile.name == "A").one()
    assert dsr.live_jobs(db_session, p) == []                                    # the milestone says out of charge: cleared


def test_a_busy_login_marks_no_job_as_failed(db_session, monkeypatch):
    from app.core.branch_reads import NotNow

    t, rows = _world(db_session)

    def busy(*_a, **_k):
        raise NotNow("busy")
    monkeypatch.setattr(oq, "branch_logins", lambda *_a: {"MAA": {"id": "b", "branch": "Chennai", "code": "MAA"}})
    monkeypatch.setattr(oq, "_read_on_branch", busy)
    monkeypatch.setattr(dsr, "in_maintenance", lambda *_a: False)
    out = dsr.run(db_session, t.id)
    assert out["failed"] == 0 and out["left"] == 1 and "busy" in out["error"]
    assert db_session.query(ErpJobDetail).count() == 0


def test_a_job_that_did_not_open_is_read_last(db_session, monkeypatch):
    t, rows = _world(db_session)
    p = db_session.query(DsrProfile).filter(DsrProfile.name == "A").one()
    monkeypatch.setattr(dsr, "live_jobs", lambda _db, _p: rows[:3])
    jd.save(db_session, t.id, rows[0].erp_job_no, None, "TargetClosedError: gone")            # never read, failed
    jd.save(db_session, t.id, rows[1].erp_job_no, {"tabs": ["General"], "missed": [], "data": {"be_no": "1"}})
    order, _kinds = dsr.to_read(db_session, t.id, p.id)
    assert [r.erp_job_no for r in order] == [rows[2].erp_job_no, rows[1].erp_job_no, rows[0].erp_job_no]
