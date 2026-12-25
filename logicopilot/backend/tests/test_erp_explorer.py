"""ERP Screen Map explorer, step 2a first look (app/core/erp_explorer.py). READ-ONLY: the network
guard, the already-logged-in stop, and a full run against a small fake ERP served on localhost
(skipped when Chromium is not installed)."""
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from app.core import erp_explorer as ex
from app.models.erp_screen_map import ErpMapElement, ErpMapLink, ErpMapRun, ErpMapScreen, ErpScreenMap


@pytest.mark.parametrize("method,url,logged_in,allowed", [
    ("GET", "https://erp/js/core/Login.bundle.js?v=1", False, True),
    ("POST", "https://erp/Home/ValidateUser", False, True),
    ("POST", "https://erp/api/Login/Authenticate", False, True),
    ("POST", "https://erp/Job/GetJobList", True, True),
    ("POST", "https://erp/Job/SaveJob", True, False),
    ("POST", "https://erp/api/IGM/UpdateIGMDetails", True, False),
    ("POST", "https://erp/Doc/UploadFile", True, False),
    ("POST", "https://erp/Checklist/SendMail", True, False),
    ("POST", "https://erp/Job/NewJob", True, False),
    ("POST", "https://erp/Modules/CustomClearing/Import/ImpDocList.aspx?_cb_=1", True, True),  # a folder, not an action
    ("POST", "https://erp/Import/ImportJobs", True, False),           # but "import" as the action name is blocked
    ("POST", "https://erp/Job/Save/123", True, False),
    ("GET", "https://erp/Import/JobList", True, True),              # a plain page load is fine
    ("GET", "https://erp/Job/DeleteJob?id=4", True, False),
    ("GET", "https://erp/Images/Save_24.gif", True, True),          # a toolbar picture, not an action
    ("GET", "https://erp/css/Delete.css", True, True),
    ("PUT", "https://erp/Job/Get", True, False),
    ("DELETE", "https://erp/Job/1", True, False),
    ("POST", "https://erp/api/Login/SaveLoginLog", True, False),    # after login, login words don't help
    ("POST", "https://erp/Core/HomePage/WebService/HomePageHelper.asmx/SignOut", True, True),   # own sign out
    ("POST", "https://erp/Doc/SignDocument", True, False),
])
def test_request_verdict(method, url, logged_in, allowed):
    assert ex.request_verdict(method, url, logged_in)[0] is allowed


def test_url_words_split_camel_case():
    assert {"save", "job", "details"} <= ex.url_words("https://x/Job/SaveJobDetails?mode=1")
    assert "igm" in ex.url_words("https://x/api/IGMFetch")


@pytest.mark.parametrize("text,hit", [
    ("This user is already logged in. Do you want to continue?", True),
    ("User already login from another machine", True),
    ("An active session exists for this user", True),
    ("Welcome to Logi-Sys PRO", False),
])
def test_already_logged_in_text(text, hit):
    assert bool(ex.ALREADY_LOGGED_IN.search(text)) is hit


def test_element_keys_are_unique_and_stable():
    els = [{"kind": "button", "label": "Search", "locator": {}}, {"kind": "button", "label": "Search", "locator": {}},
           {"kind": "field", "label": "IGM No", "locator": {"id": "txtIGM"}}]
    keys = [e["key"] for e in ex.element_keys(els)]
    assert keys == ["button:Search", "button:Search#2", "field:txtIGM"]


def test_missing_login_settings_stop_the_run(db_session, monkeypatch):
    m = ErpScreenMap(erp_name="Live IMPEX Pro", streams=["Air Import"], modules=["Import"])
    db_session.add(m)
    db_session.commit()
    s = ex.get_settings()
    monkeypatch.setattr(s, "liveimpex_explorer_url", "")
    with pytest.raises(RuntimeError, match="not all set"):
        ex.run_first_look(db_session, m)


# ------------------------------------------------------------------ fake ERP, end to end
LOGIN = b"""<html><body><div id=app></div><script>
document.getElementById('app').innerHTML = '<input type=text id=u><input type=password id=p><button id=go>Login</button>';
document.getElementById('go').onclick = async () => {
  await fetch('/Home/ValidateUser', {method:'POST'});
  const u = document.getElementById('u').value;
  if (['branch', 'notice', 'paywall', 'oldpopup', 'sessionpop', 'lastlogin'].includes(u)) {      // Live IMPEX Pro style second step on the same /Login address
    document.getElementById('app').innerHTML = '<p>Hi Cargora Mumbai,</p><select id=br><option>Bangalore</option><option>Chennai</option></select><button id=sub>Submit</button>';
    document.getElementById('sub').onclick = async () => {
      await fetch('/Login/SubmitBranch', {method:'POST'});
      const go = () => { location = '/Home?b=' + document.getElementById('br').value; };
      if (u === 'branch') return go();
      if (u !== 'notice' && u !== 'paywall') {
        // old-style pop-up: a plain fixed box, no modal classes (like Live IMPEX's reminder)
        const texts = {oldpopup: 'Subscription Reminder. Invoice has already been sent. Please make the payment.',
                       sessionpop: 'Your login is in use elsewhere. Press OK to end it.',
                       lastlogin: 'Last login: yesterday 10:42. Have a good day.'};
        const b = document.createElement('div');
        b.style.cssText = 'position:fixed;top:0;left:0;right:0;bottom:0;background:#fff;z-index:9';
        b.innerHTML = '<table><tr><td>' + texts[u] + '</td></tr><tr><td><input type=button id=okb value=OK></td></tr></table>';
        document.body.appendChild(b);
        document.getElementById('okb').onclick = async () => {
          if (u === 'sessionpop') { await fetch('/Session/End', {method:'POST'}); return; }
          go();
        };
        return;
      }
      // Live IMPEX Pro: a page-drawn "Subscription Reminder" pop-up before the home screen
      const w = document.createElement('div');
      w.className = 'ant-modal-wrap';
      w.innerHTML = '<div class=ant-modal role=dialog><b>Subscription Reminder</b><p>Invoice has already been sent.</p>'
        + '<button id=pay>Pay Now</button>' + (u === 'notice' ? '<button id=ok>OK</button>' : '') + '</div>';
      document.body.appendChild(w);
      document.getElementById('pay').onclick = () => fetch('/Billing/PayNow', {method:'POST'});
      if (u === 'notice') document.getElementById('ok').onclick = go;
    };
    return;
  }
  if (u === 'dupconfirm') {  // Live IMPEX Pro asks with a browser prompt
    if (confirm('You have logged in from another web portal,\\nDo you want to kill the other session and continue?')) {
      await fetch('/Session/Kill', {method:'POST'});
      location = '/Home';
    }
    return;
  }
  if (u === 'liveimpex') { location = '/Home2'; return; }
  if (u === 'newtab') {      // Live IMPEX Pro: the home opens in a NEW tab, the first one goes blank
    window.open('/Home', '_blank');
    location = '/Blank';
    return;
  }
  location = u === 'dup' ? '/Dup' : '/Home';
};
</script></body></html>"""
# Live IMPEX Pro, 8 Dec 2026: a maintenance notice in place of the login form; Continue leads on to it
MAINT = b"""<html><body><h2>Live Impex Pro Maintenance</h2><p>Latest update is scheduled for Live Impex Pro.
During this period user will not have the access to Live Impex Pro. Kindly bear with us.</p>
<button id=cont onclick="location='/Login'">Continue</button> <a href='/Terms'>Terms of Use</a></body></html>"""
HOME = b"""<html><head><title>Logi-Sys PRO</title></head><body>
<ul class=menu><li><a href='/Import'>Import</a></li><li><a href='/Export'>Export</a></li><li><a href='/New'>New Job</a></li></ul>
<h1>Dashboard</h1>
<div class=form-group><label for=br>Branch *</label><select id=br><option>Chennai</option><option>Bangalore</option></select></div>
<div class=form-group><label for=job>Job No</label><input id=job type=text value='SECRET-123'></div>
<button id=search>Search</button><button id=save onclick="fetch('/Job/SaveJob',{method:'POST'})">Save</button>
<table><tr><th>Job No</th><th>Importer</th></tr><tr><td>1</td><td>x</td></tr></table>
<a href='/Logout'>Logout</a>
<script>
fetch('/Job/SaveDraft', {method:'POST'});
fetch('/Job/GetJobList', {method:'POST'});
confirm('Delete old drafts?');
</script></body></html>"""
# Live IMPEX Pro style: menus are plain boxes with a hand cursor, Log out sits in a user menu.
HOME2 = b"""<html><head><title>LiveImpex Pro</title></head><body style="margin:0">
<div style="position:absolute;top:0;left:0;right:0;height:70px">
 <div style="cursor:pointer;display:inline-block;margin:10px" onclick="loadImp()">Customs - IMP</div>
 <div style="cursor:pointer;display:inline-block;margin:10px" onclick="fetch('/Job/NewJob',{method:'POST'})">New Job</div>
 <div style="cursor:pointer;position:absolute;right:10px;top:10px;width:30px;height:30px;background:#36f"
      onclick="document.getElementById('um').style.display='block'"></div>
 <div id=um style="display:none;position:absolute;right:10px;top:45px"><a href='#' onclick="signOut(); return false;">Sign Out</a></div>
</div>
<div id=side style="position:absolute;top:90px;left:0;width:250px">
 <div style="cursor:pointer">Dashboard</div><div style="cursor:pointer">Approvals</div></div>
<script>
async function signOut() {
  if (!confirm('All unsaved data shall be lost, do you want to Sign Out?')) return;
  await fetch('/Core/HomePage/WebService/HomePageHelper.asmx/SignOut', {method:'POST'});
  location = '/Logout';
}
function loadImp() {
  fetch('/Customs/GetMenu', {method:'POST'});
  document.getElementById('side').innerHTML = '<div style="cursor:pointer">Transactions</div><div style="cursor:pointer">Air Import Job</div>';
  const f = document.createElement('iframe');
  f.src = '/ImpDocList';
  f.style.cssText = 'position:absolute;left:300px;top:90px;width:900px;height:500px';
  document.body.appendChild(f);
}
</script></body></html>"""
# Live IMPEX Pro style job list (in a frame): Mode / Show / Date filters, Search, a grid.
IMPLIST = b"""<html><body>
<div>Mode <select id=ddlMode name=ddlMode><option>Both</option><option>Air</option><option>Sea</option></select>
 <form id=f1><input type=text id=dtJobs_dtrange name="dtJobs$dtrange" value="03.11.26 - 03.12.26" readonly>
 <input type=hidden id=dtJobs_hdnRangeType name="dtJobs$hdnRangeType" value="Custom">
 <input type=hidden id=dtJobs_hdnDateRangeString name="dtJobs$hdnDateRangeString" value="03.11.26 - 03.12.26">
 <input type=hidden id=dtJobs_hdnStartDate name="dtJobs$hdnStartDate" value="2026,11,3,0,0,0">
 <input type=hidden id=dtJobs_hdnEndDate name="dtJobs$hdnEndDate" value="2026,12,3,0,0,0">
 <input type=hidden id=dtJobs_hdnLastNDays name="dtJobs$hdnLastNDays" value="30">
 <input type=hidden name="ApprovalTemplate1$hdnApprovalActionType" value="DELETE"></form>
 <select id=ddlStatus><option>(All)</option><option>(Pending)</option><option>(Completed)</option><option>BE Filed</option></select>
 <select id=ddlBEType><option>All</option><option>Home</option><option>In-Bond</option><option>Ex-Bond</option></select>
 <select id=ddlIsActive><option>Both</option><option selected>Yes</option><option>No</option></select>
 <select id=ddlTrfJobStatus><option>Live Jobs</option><option>Transferred Jobs</option><option>All Jobs</option></select>
 <input type=button id=btnSearch value=Search onclick="search()"></div>
<div id=grid></div>
<script>
// a background ASP.NET-style save post: the guard must block it by what it names inside
fetch('/Modules/CustomClearing/Import/ImpDocList.aspx', {method:'POST', headers:{'Content-Type':'application/x-www-form-urlencoded'},
      body:'__EVENTTARGET=ctl00%24btnSave&__VIEWSTATE=x'});
const d = n => { const t = new Date(Date.now() - n * 864e5);
  return String(t.getDate()).padStart(2,'0') + '.' + String(t.getMonth()+1).padStart(2,'0') + '.' + String(t.getFullYear()).slice(2); };
async function search() {
  // like Live IMPEX Pro: the whole form goes, with the hidden page state hdnApprovalActionType=DELETE
  const r = await fetch('/Modules/CustomClearing/Import/ImpDocList.aspx', {method:'POST',
      headers:{'Content-Type':'application/x-www-form-urlencoded'},
      body:'__EVENTTARGET=&btnSearch=Search&ddlMode=' + document.getElementById('ddlMode').value + '&'
           + new URLSearchParams(new FormData(document.getElementById('f1'))).toString()}).catch(() => null);
  if (!r || !r.ok) return;
  const v = id => document.getElementById(id).value;
  if (v('ddlMode') !== 'Air' || v('ddlIsActive') !== 'Both') return;
  // the server reads the hidden start date, not the box; a "last 30 days" preset wins over both
  if (v('dtJobs_hdnLastNDays') || v('dtJobs_hdnStartDate').startsWith('2026,11,3,')) {
    document.getElementById('dtJobs_dtrange').value = '03.11.26 - 03.12.26'; return; }
  let h = '<table><tr><th>OL</th><th>Job No</th><th>Date</th><th>Importer</th></tr></table>'
        + '<table ondblclick="window.open(\\'/ImpDoc/ImpDoc.aspx?JobId=7\\', \\'job\\', \\'resizable=1\\')">';
  for (const [j, n] of [['AI-001', 200], ['AI-002', 90], ['AI-003', 70], ['AI-004', 10]])
    h += '<tr><td>x</td><td>' + j + '</td><td>' + d(n) + '</td><td>ACME SECRET LTD</td></tr>';
  document.getElementById('grid').innerHTML = h + '</table>';
}
</script></body></html>"""
# Live IMPEX Pro style job window: header fields, a text tab row + icon tabs, panels, a grid.
JOBDOC = b"""<html><body>
<div>Job Number <input id=txtJobNo value="AI-001" title="AI-001" readonly>
 BE No <span>4204467</span></div>
<table><tr>
 <td style="cursor:pointer" onclick="tab('g')">General</td>
 <td style="cursor:pointer" onclick="tab('i')">Invoice</td>
 <td style="cursor:pointer" onclick="tab('s')">Save</td>
 <td style="cursor:pointer" onclick="tab('b')">Bond/Cert.</td>
 <td style="cursor:pointer" onclick="tab('g')">4204467</td>
 <td><a id=impDocHeader_MainTabsLink20 title=History href="javascript:tab('h')">History</a></td>
</tr></table>
<div id=g><table><tr><td>Importer</td><td><input name=puOrgName value="ACME SECRET LTD" title="ACME SECRET LTD"></td></tr>
 <tr><td>Port of Shipment</td><td><input name=txtPort value="EZHOU"></td></tr></table>
 <span style="cursor:pointer" onclick="0">ACME SECRET LTD</span></div>
<div id=i style="display:none"><table id=dgInv><tr><td>Currency</td><td>Amount</td></tr>
 <tr><td>USD</td><td><input name="dgInv$ctl02$txtAmt" value="123.00"></td></tr></table>
 <div id=InvoiceTabs><span style="cursor:pointer" onclick="sub('im')">Main</span>
  <span style="cursor:pointer" onclick="sub('if')">Freight</span>
  <span style="cursor:pointer" onclick="sub('im')">INV 88231</span></div>
 <div id=if style="display:none"><table><tr><td>Freight Amount</td><td><input name=txtFreight value="9"></td></tr></table></div></div>
<div id=b style="display:none"><table><tr><td>Licence No</td><td><input name=txtLic value="L1"></td></tr></table></div>
<div id=h style="display:none"><table><tr><td>No of Entries :</td><td><input name=txtEntries value="3"></td></tr></table></div>
<input type=button value=Save onclick="save()"> <input type=button value=Close onclick="window.close()">
<script>
const post = (u, b, t) => fetch(u, {method:'POST', headers:{'Content-Type': t || 'application/json'}, body: b}).catch(() => 0);
function tab(x) {
  for (const id of ['g','i','h','b']) document.getElementById(id).style.display = id === x ? '' : 'none';
  if (x === 's') save();
  else post('/Modules/CustomClearing/Import/ImpDoc/ImpDoc.aspx', '__EVENTTARGET=MainTabs%24lnk' + x + '&__EVENTARGUMENT=',
            'application/x-www-form-urlencoded');
}
function sub(x) { document.getElementById('if').style.display = x === 'if' ? '' : 'none'; }
function save() { post('/Modules/CustomClearing/Import/ImpDoc/ImpDoc.aspx',
                       '__EVENTTARGET=&btnSave=Save&puOrgName=x', 'application/x-www-form-urlencoded'); }
post('/Modules/CustomClearing/Import/ImpDoc/ImpDoc.aspx/KeepAlive', '{}');
post('/Modules/CustomClearing/Import/ImpDoc/ImpDoc.aspx/IsChargeBilled', '{}');
post('/Modules/CustomClearing/Import/ImpDoc/ImpDoc.aspx/SaveDraft', '{"a":1}');
post('/attest/verify', '{}');
</script></body></html>"""
DUP = b"""<html><body><p>This user is already logged in. Continue?</p>
<button onclick="fetch('/Session/Continue',{method:'POST'})">Continue</button></body></html>"""


class _Erp(BaseHTTPRequestHandler):
    hits: list = []
    bodies: list = []

    def _send(self, body: bytes):
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):  # noqa: N802
        _Erp.hits.append(("GET", self.path))
        if self.path.startswith("/Logout"):
            self.send_response(302)
            self.send_header("Location", "/Login")
            self.end_headers()
            return
        if "maint=1" in self.path:
            self._send(MAINT)
            return
        self._send({"/Home": HOME, "/Home2": HOME2, "/ImpDocList": IMPLIST, "/Dup": DUP, "/ImpDoc/ImpDoc.aspx": JOBDOC, "/Blank": b"<html><body></body></html>"}.get(self.path.split("?")[0], LOGIN))

    def do_POST(self):  # noqa: N802
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n).decode(errors="ignore") if n else ""
        _Erp.hits.append(("POST", self.path))
        _Erp.bodies.append(body)
        self._send(b"{}")

    def log_message(self, *a):
        pass


@pytest.fixture()
def fake_erp():
    pw = pytest.importorskip("playwright.sync_api")
    try:
        with pw.sync_playwright() as p:
            p.chromium.launch().close()
    except Exception:  # noqa: BLE001
        pytest.skip("Chromium is not installed")
    _Erp.hits = []
    _Erp.bodies = []
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Erp)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def _map(db):
    m = ErpScreenMap(erp_name="Live IMPEX Pro", site_label="fake", streams=["Air Import"], modules=["Import"])
    db.add(m)
    db.commit()
    return m


def test_first_look_reads_home_and_changes_nothing(db_session, fake_erp, tmp_path, monkeypatch):
    monkeypatch.setattr(ex.get_settings(), "uploads_dir", str(tmp_path))
    m = _map(db_session)
    report = ex.run_first_look(db_session, m, url=f"{fake_erp}/Login", user="explorer", password="pw")

    assert report["error"] == "" and report["login"] == "ok"
    posts = [p for meth, p in _Erp.hits if meth == "POST"]
    assert "/Home/ValidateUser" in posts and "/Job/GetJobList" in posts
    assert "/Job/SaveDraft" not in posts and "/Job/SaveJob" not in posts     # guard + never clicked
    assert any(b["url"] == "/Job/SaveDraft" for b in report["blocked_requests"])
    assert report["dialogs_dismissed"] == ["confirm: Delete old drafts?"]
    assert report["logged_out"] and ("GET", "/Logout") in _Erp.hits
    assert ("GET", "/New") not in _Erp.hits and ("GET", "/Import") not in _Erp.hits   # menus not opened

    home = db_session.query(ErpMapScreen).filter_by(map_id=m.id, key="home").one()
    assert home.title == "Dashboard" and home.screenshot_path and (tmp_path / "erp_screen_map").exists()
    els = {e.key: e for e in db_session.query(ErpMapElement).filter_by(screen_id=home.id)}
    assert els["dropdown:br"].mandatory and els["dropdown:br"].options == ["Chennai", "Bangalore"]
    assert els["field:job"].label == "Job No"
    by_label = {(e.kind, e.label): e for e in els.values()}
    assert by_label[("menu", "Import")].action_safety == "safe" and by_label[("menu", "New Job")].action_safety == "blocked"
    assert els["button:save"].action_safety == "blocked"
    assert not any("SECRET-123" in str(e.__dict__) for e in els.values())                 # no field values kept
    assert report["screen"]["counts"]["grid"] == 1


def test_maintenance_notice_before_the_login_form_is_passed(db_session, fake_erp, tmp_path, monkeypatch):
    monkeypatch.setattr(ex.get_settings(), "uploads_dir", str(tmp_path))
    report = ex.run_first_look(db_session, _map(db_session), url=f"{fake_erp}/Login?maint=1", user="explorer", password="pw")
    assert report["error"] == "" and report["login"] == "ok"
    assert report["before_login"][0]["pressed"] == "button 'Continue'"


def test_first_look_stops_when_already_logged_in(db_session, fake_erp, tmp_path, monkeypatch):
    monkeypatch.setattr(ex.get_settings(), "uploads_dir", str(tmp_path))
    m = _map(db_session)
    report = ex.run_first_look(db_session, m, url=f"{fake_erp}/Login", user="dup", password="pw")
    assert report["login"] == "ALREADY_LOGGED_IN" and "already logged in" in report["error"]
    assert ("POST", "/Session/Continue") not in _Erp.hits
    run = db_session.get(ErpMapRun, report["run_id"])
    assert run.status == "failed" and db_session.query(ErpMapScreen).count() == 0


def test_first_look_answers_the_branch_step(db_session, fake_erp, tmp_path, monkeypatch):
    monkeypatch.setattr(ex.get_settings(), "uploads_dir", str(tmp_path))
    m = _map(db_session)
    report = ex.run_first_look(db_session, m, url=f"{fake_erp}/Login", user="branch", password="pw", branch="chennai")
    assert report["error"] == "" and report["login"] == "ok"
    assert report["branch_step"] == {"shown": "Bangalore", "options": ["Bangalore", "Chennai"], "chosen": "Chennai"}
    assert ("GET", "/Home?b=Chennai") in _Erp.hits and ("POST", "/Login/SubmitBranch") in _Erp.hits
    assert db_session.query(ErpMapScreen).filter_by(map_id=m.id, key="home").one().title == "Dashboard"


def test_first_look_branch_not_in_list_stops(db_session, fake_erp, tmp_path, monkeypatch):
    monkeypatch.setattr(ex.get_settings(), "uploads_dir", str(tmp_path))
    m = _map(db_session)
    report = ex.run_first_look(db_session, m, url=f"{fake_erp}/Login", user="branch", password="pw", branch="Delhi")
    assert "not in the list" in report["error"] and "Chennai" in report["error"]
    assert ("POST", "/Login/SubmitBranch") not in _Erp.hits


def test_a_second_first_look_replaces_an_unreviewed_home(db_session, fake_erp, tmp_path, monkeypatch):
    monkeypatch.setattr(ex.get_settings(), "uploads_dir", str(tmp_path))
    m = _map(db_session)
    for _ in range(2):
        assert ex.run_first_look(db_session, m, url=f"{fake_erp}/Login", user="explorer", password="pw")["error"] == ""
    home = db_session.query(ErpMapScreen).filter_by(map_id=m.id, key="home").one()
    assert home.status == "discovered"
    assert db_session.query(ErpMapElement).filter_by(screen_id=home.id, status="missing").count() == 0


def test_first_look_closes_an_information_notice(db_session, fake_erp, tmp_path, monkeypatch):
    monkeypatch.setattr(ex.get_settings(), "uploads_dir", str(tmp_path))
    m = _map(db_session)
    report = ex.run_first_look(db_session, m, url=f"{fake_erp}/Login", user="notice", password="pw")
    assert report["error"] == "" and report["login"] == "ok"
    assert report["notices_closed"][0]["pressed"] == "button 'OK'"
    assert "Subscription Reminder" in report["notices_closed"][0]["text"]
    assert ("POST", "/Billing/PayNow") not in _Erp.hits


def test_first_look_never_presses_pay_and_keeps_evidence(db_session, fake_erp, tmp_path, monkeypatch):
    monkeypatch.setattr(ex.get_settings(), "uploads_dir", str(tmp_path))
    monkeypatch.setattr(ex, "LOGIN_WAIT_MS", 6000)
    monkeypatch.setattr(ex.get_settings(), "erp_explorer_ai", False)
    m = _map(db_session)
    report = ex.run_first_look(db_session, m, url=f"{fake_erp}/Login", user="paywall", password="pw")
    assert "Login failed" in report["error"]
    assert report["notices_closed"][0]["pressed"] == "nothing safe to press"
    assert ("POST", "/Billing/PayNow") not in _Erp.hits
    assert report["screenshot"].endswith("-login-failed.png") and "Pay Now" in report["login_screen"]["buttons"]


def test_old_style_popup_is_closed_by_the_rule(db_session, fake_erp, tmp_path, monkeypatch):
    monkeypatch.setattr(ex.get_settings(), "uploads_dir", str(tmp_path))
    monkeypatch.setattr(ex, "ai_login_advice", lambda *a: pytest.fail("the AI must not be needed"))
    report = ex.run_first_look(db_session, _map(db_session), url=f"{fake_erp}/Login", user="oldpopup", password="pw")
    assert report["error"] == "" and report["login"] == "ok"
    assert report["notices_closed"][0]["by"] == "rule" and "Subscription Reminder" in report["notices_closed"][0]["text"]


def test_session_popup_goes_to_the_ai_and_already_logged_in_stops(db_session, fake_erp, tmp_path, monkeypatch):
    monkeypatch.setattr(ex.get_settings(), "uploads_dir", str(tmp_path))
    monkeypatch.setattr(ex, "IDLE_BEFORE_AI_S", 1)
    asked = []
    monkeypatch.setattr(ex, "ai_login_advice", lambda png, buttons: asked.append(buttons) or
                        {"blocking": True, "kind": "already_logged_in", "button": None, "reason": "in use elsewhere"})
    report = ex.run_first_look(db_session, _map(db_session), url=f"{fake_erp}/Login", user="sessionpop", password="pw")
    assert report["login"] == "ALREADY_LOGGED_IN" and "OK" in asked[0]
    assert ("POST", "/Session/End") not in _Erp.hits


def test_ai_can_close_a_notice_the_rule_left(db_session, fake_erp, tmp_path, monkeypatch):
    monkeypatch.setattr(ex.get_settings(), "uploads_dir", str(tmp_path))
    monkeypatch.setattr(ex, "IDLE_BEFORE_AI_S", 1)
    monkeypatch.setattr(ex, "ai_login_advice", lambda png, buttons:
                        {"blocking": True, "kind": "information_notice", "button": "OK", "reason": "last login note"})
    report = ex.run_first_look(db_session, _map(db_session), url=f"{fake_erp}/Login", user="lastlogin", password="pw")
    assert report["error"] == "" and report["notices_closed"][-1]["by"] == "ai"
    assert report["ai_advice"][0]["kind"] == "information_notice"


def test_an_unsafe_ai_choice_is_refused(db_session, fake_erp, tmp_path, monkeypatch):
    monkeypatch.setattr(ex.get_settings(), "uploads_dir", str(tmp_path))
    monkeypatch.setattr(ex, "IDLE_BEFORE_AI_S", 1)
    monkeypatch.setattr(ex, "LOGIN_WAIT_MS", 8000)
    monkeypatch.setattr(ex, "ai_login_advice", lambda png, buttons:
                        {"blocking": True, "kind": "information_notice", "button": "Pay Now", "reason": "reminder"})
    report = ex.run_first_look(db_session, _map(db_session), url=f"{fake_erp}/Login", user="paywall", password="pw")
    assert "Login failed" in report["error"]
    assert any(n["pressed"] == "refused AI choice 'Pay Now'" for n in report["notices_closed"])
    assert ("POST", "/Billing/PayNow") not in _Erp.hits


def test_first_look_follows_the_home_that_opens_in_a_new_tab(db_session, fake_erp, tmp_path, monkeypatch):
    monkeypatch.setattr(ex.get_settings(), "uploads_dir", str(tmp_path))
    m = _map(db_session)
    report = ex.run_first_look(db_session, m, url=f"{fake_erp}/Login", user="newtab", password="pw")
    assert report["error"] == "" and report["home_tab"].startswith("/Home")
    assert "/Home" in report["tabs_opened"][0] or report["tabs_opened"]
    assert "Import" in report["screen"]["menus"] and report["logged_out"]
    assert report["dialogs_dismissed"] == ["confirm: Delete old drafts?"]          # the new tab's pop-up too
    assert "/Job/SaveDraft" not in [p for meth, p in _Erp.hits if meth == "POST"]


def test_session_prompt_is_cancelled_and_reported_at_once(db_session, fake_erp, tmp_path, monkeypatch):
    monkeypatch.setattr(ex.get_settings(), "uploads_dir", str(tmp_path))
    t0 = __import__("time").time()
    report = ex.run_first_look(db_session, _map(db_session), url=f"{fake_erp}/Login", user="dupconfirm", password="pw")
    assert report["login"] == "ALREADY_LOGGED_IN" and "did NOT end the other session" in report["error"]
    assert ("POST", "/Session/Kill") not in _Erp.hits
    assert __import__("time").time() - t0 < 20


def test_logs_out_even_when_recording_fails(db_session, fake_erp, tmp_path, monkeypatch):
    monkeypatch.setattr(ex.get_settings(), "uploads_dir", str(tmp_path))
    monkeypatch.setattr(ex, "capture_page", lambda page: (_ for _ in ()).throw(RuntimeError("boom")))
    report = ex.run_first_look(db_session, _map(db_session), url=f"{fake_erp}/Login", user="explorer", password="pw")
    assert "boom" in report["error"] and report["logged_out"] and ("GET", "/Logout") in _Erp.hits


def test_end_other_session_only_when_asked(db_session, fake_erp, tmp_path, monkeypatch):
    monkeypatch.setattr(ex.get_settings(), "uploads_dir", str(tmp_path))
    report = ex.run_first_look(db_session, _map(db_session), url=f"{fake_erp}/Login", user="dupconfirm",
                               password="pw", end_other_session=True)
    assert report["error"] == "" and report["login"] == "ok"
    assert len(report["session_ended"]) == 1 and report["dialogs_dismissed"] == ["confirm: Delete old drafts?"]
    assert ("POST", "/Session/Kill") in _Erp.hits and "/Job/SaveDraft" not in [p for m, p in _Erp.hits if m == "POST"]


def test_plain_box_menus_user_menu_logout_and_one_module(db_session, fake_erp, tmp_path, monkeypatch):
    monkeypatch.setattr(ex.get_settings(), "uploads_dir", str(tmp_path))
    m = _map(db_session)
    report = ex.run_first_look(db_session, m, url=f"{fake_erp}/Login", user="liveimpex", password="pw",
                               module="Customs - IMP")
    assert report["error"] == ""
    assert {"Customs - IMP", "New Job"} <= set(report["screen"]["top_bar"])
    assert {"Dashboard", "Approvals"} <= set(report["screen"]["side_menu"])
    assert report["module"]["clicked"] and "Air Import Job" in report["module"]["side_menu"]
    posts = [p for meth, p in _Erp.hits if meth == "POST"]
    assert "/Customs/GetMenu" in posts and "/Job/NewJob" not in posts
    assert report["logged_out"] and ("GET", "/Logout") in _Erp.hits               # through the user menu
    assert "Sign Out" in report["logout_confirmed"] and "_signing_out" not in report
    assert ("POST", "/Core/HomePage/WebService/HomePageHelper.asmx/SignOut") in _Erp.hits      # not blocked
    mod = db_session.query(ErpMapScreen).filter_by(map_id=m.id, key="module:Customs - IMP").one()
    home = db_session.query(ErpMapScreen).filter_by(map_id=m.id, key="home").one()
    assert db_session.query(ErpMapLink).filter_by(from_screen_id=home.id, to_screen_id=mod.id).count() == 1
    new_job = db_session.query(ErpMapElement).filter_by(screen_id=home.id, key="menu:Top bar/New Job").one()
    assert new_job.action_safety == "blocked"


def test_a_module_the_safety_check_blocks_is_not_clicked(db_session, fake_erp, tmp_path, monkeypatch):
    monkeypatch.setattr(ex.get_settings(), "uploads_dir", str(tmp_path))
    report = ex.run_first_look(db_session, _map(db_session), url=f"{fake_erp}/Login", user="liveimpex",
                               password="pw", module="New Job")
    assert report["module"]["clicked"] is False and "did not mark it safe" in report["module"]["error"]
    assert "/Job/NewJob" not in [p for meth, p in _Erp.hits if meth == "POST"]


@pytest.mark.parametrize("body,allowed", [
    ("__EVENTTARGET=ctl00%24btnSearch&__VIEWSTATE=abc&ddlMode=A", True),
    ("__EVENTTARGET=&ctl00%24cph%24btnSave=Save&txtRemarks=please+update", False),
    ("__EVENTTARGET=ctl00%24tabMain&__EVENTARGUMENT=2&txtRemarks=delete+this", True),   # typed text is ignored
    ("__EVENTTARGET=ctl00%24lnkModify", False),
    ('{"jobNo": "A1"}', True),
    # Live IMPEX Pro: every post carries the hidden page state hdnApprovalActionType=DELETE
    ("__EVENTTARGET=ddlMode&__EVENTARGUMENT=&ApprovalTemplate1%24hdnApprovalActionType=DELETE"
     "&ToolBarsCtrl1%24hdnEventID=&btnSearch=Search", True),
    ("__EVENTTARGET=&ApprovalTemplate1%24hdnApprovalActionType=DELETE&btnSearch=Search", True),
    # ...but a toolbar button that fills the hidden event field is still caught
    ("__EVENTTARGET=&ToolBarsCtrl1%24hdnEventID=Save&btnSearch=Search", False),
    # ...and with an unknown trigger hidden fields are read strictly
    ("__EVENTTARGET=ctl00%24tabMain&ApprovalTemplate1%24hdnApprovalActionType=DELETE", False),
    ("__EVENTTARGET=ddlDeleteMode&btnSearch=Search", False),
    ("__EVENTTARGET=&btnSearch=Search&btnSave=Save", False),
])
def test_postback_verdict(body, allowed):
    assert ex.postback_verdict(body)[0] is allowed


def test_pick_jobs_filters_searches_and_opens_nothing(db_session, fake_erp, tmp_path, monkeypatch):
    import json
    monkeypatch.setattr(ex.get_settings(), "uploads_dir", str(tmp_path))
    report = ex.run_first_look(db_session, _map(db_session), url=f"{fake_erp}/Login", user="liveimpex", password="pw",
                               module="Customs - IMP", jobs={"mode": "Air", "older_than_days": 60, "pick": 5})
    jobs = report["jobs"]
    assert report["error"] == "" and "error" not in jobs, jobs
    assert jobs["mode"] == "Air" and jobs["show"] == "All Jobs" and jobs["filters"]["ddlMode"] == ["Both", "Air", "Sea"]
    assert jobs["status"] == "" and jobs["active"] == "Both"                  # no status filter by default
    assert set(jobs["date_hidden_set"]) >= {"dtJobs$hdnStartDate", "dtJobs$hdnEndDate", "dtJobs$hdnLastNDays"}
    assert jobs["date_range_after_search"] == jobs["date_range"]               # the range held through Search
    assert jobs["rows_found"] == 4 and [j["job_no"] for j in jobs["picked"]] == ["AI-001", "AI-002", "AI-003"]
    assert "ACME" not in json.dumps(jobs)                                     # only job number and date kept
    assert any("btnSearch" in b for b in _Erp.bodies)                          # the search went through
    assert not any("btnSave" in b for b in _Erp.bodies)                        # the hidden save never arrived
    assert any("form post names save" in b["why"] for b in report["blocked_requests"])


def _open_job(db_session, fake_erp, tmp_path, monkeypatch, ai):
    monkeypatch.setattr(ex.get_settings(), "uploads_dir", str(tmp_path))
    monkeypatch.setattr(ex, "ai_pick_tabs", ai)
    m = _map(db_session)
    report = ex.run_first_look(db_session, m, url=f"{fake_erp}/Login", user="liveimpex", password="pw",
                               module="Customs - IMP", jobs={"mode": "Air", "older_than_days": 60, "pick": 5},
                               open_job={"job_no": "", "max_tabs": 25, "use_ai": True})
    return m, report


def test_open_job_reads_tabs_blocks_saves_and_keeps_no_values(db_session, fake_erp, tmp_path, monkeypatch):
    import json

    def no_ai(*a, **k):
        raise RuntimeError("401 - no key")
    m, report = _open_job(db_session, fake_erp, tmp_path, monkeypatch, no_ai)
    job = report["job"]
    assert report["error"] == "" and job.get("error") is None, job
    assert job["job_no"] == "AI-001" and job["opened"] and job["closed"] and report["logged_out"]
    assert job["chosen_by"].startswith("rule") and "error" in job["ai"]
    assert {"General", "Invoice", "History", "Bond/Cert."} <= set(job["tabs_chosen"])   # same-row text tabs found
    inv = next(t for t in job["tabs"] if t["label"] == "Invoice")
    assert {st["label"] for st in inv["subtabs"]} == {"Main", "Freight"}         # its own tab strip
    assert inv["subtabs_vetoed"] == 1                                         # "INV 88231" looks like data
    assert next(st for st in inv["subtabs"] if st["label"] == "Freight")["new_fields"] >= 1, [(x["label"], x.get("fields"), x.get("new_fields"), x.get("error")) for x in inv["subtabs"]]
    assert {"Save", "(label that looks like job data)"} <= set(job["tabs_vetoed"])  # an action and job data: never clicked
    paths = [p for meth, p in _Erp.hits if meth == "POST"]
    assert "/Modules/CustomClearing/Import/ImpDoc/ImpDoc.aspx/KeepAlive" in paths   # reads and heartbeat pass
    assert "/attest/verify" in paths
    assert "/Modules/CustomClearing/Import/ImpDoc/ImpDoc.aspx/SaveDraft" not in paths
    assert not any("btnSave" in b for b in _Erp.bodies)
    assert any("MainTabs%24lnki" in b for b in _Erp.bodies)                  # a tab post is allowed
    assert any("SaveDraft" in b["url"] for b in report["blocked_requests"])      # blocked (by either guard)
    screens = {s.key: s for s in db_session.query(ErpMapScreen).filter_by(map_id=m.id).all()}
    assert {"job:Customs - IMP", "job:Customs - IMP/Invoice", "job:Customs - IMP/History"} <= set(screens)
    assert screens["job:Customs - IMP"].needs_job_data and screens["job:Customs - IMP/Invoice"].screen_type == "tab"
    labels = [e.label for e in db_session.query(ErpMapElement).join(ErpMapScreen, ErpMapElement.screen_id == ErpMapScreen.id)
              .filter(ErpMapScreen.map_id == m.id, ErpMapScreen.key.like("job:%")).all()]
    assert "Importer" in labels and "Amount" in labels                         # grid field named by its column
    assert "Freight Amount" in labels and "Licence No" in labels               # sub-tab and Bond/Cert. recorded
    assert "job:Customs - IMP/Invoice/Freight" in set(screens)
    assert not any("88231" in k for k in screens)
    assert not [x for x in labels if "ACME" in x or x in ("USD", "AI-001", "4204467", "123.00")], labels
    assert not any("AI-001" in k or "JobId" in (s.url_pattern or "") for k, s in screens.items())
    assert "ACME" not in json.dumps(report) and "88231" not in json.dumps(report)


def test_pick_jobs_can_filter_by_be_type(db_session, fake_erp, tmp_path, monkeypatch):
    monkeypatch.setattr(ex.get_settings(), "uploads_dir", str(tmp_path))
    report = ex.run_first_look(db_session, _map(db_session), url=f"{fake_erp}/Login", user="liveimpex", password="pw",
                               module="Customs - IMP", jobs={"mode": "Air", "be_type": "In-Bond", "span_days": 365})
    assert report["jobs"]["be_type"] == "In-Bond" and report["jobs"]["rows_found"] == 4
    report = ex.run_first_look(db_session, _map(db_session), url=f"{fake_erp}/Login", user="liveimpex", password="pw",
                               module="Customs - IMP", jobs={"mode": "Air", "be_type": "SEZ-Q"})
    assert "no 'SEZ-Q' choice" in report["jobs"]["error"] and report["logged_out"]


def test_open_job_follows_the_ai_but_the_rules_veto(db_session, fake_erp, tmp_path, monkeypatch):
    asked = []

    def ai(png, cands, tenant_id=None):
        asked.append([c["label"] for c in cands])
        pick = [c["i"] for c in cands if c["label"] in ("Invoice", "Save", "Close")]
        return {"tabs": pick, "screen": "an import job", "notes": ""}
    m, report = _open_job(db_session, fake_erp, tmp_path, monkeypatch, ai)
    job = report["job"]
    assert asked and job["chosen_by"] == "ai" and job["ai"]["screen"] == "an import job"
    assert job["tabs_chosen"] == ["Invoice"] and "Save" in job["tabs_vetoed"]
    assert not any("btnSave" in b for b in _Erp.bodies) and job["closed"] and report["logged_out"]


@pytest.mark.parametrize("url,body,allowed", [
    ("/x/ImpDoc.aspx/KeepAlive", "{}", True),
    ("/x/ImpDoc.aspx/GetCharges", "{}", True),
    ("/x/ImpDoc.aspx/IsChargeBilled", "{}", True),
    ("/attest/verify", "{}", True),
    ("/x/ImpDoc.aspx/SaveDraft", "{}", False),
    ("/x/ImpDoc.aspx/VerifyAndSave", "{}", False),
    ("/x/ImpDoc.aspx/Issue", "{}", False),
    ("/x/ImpDoc.aspx", "__EVENTTARGET=MainTabs%24lnk3&__EVENTARGUMENT=", True),
    ("/x/ImpDoc.aspx", "__EVENTTARGET=&btnSave=Save", False),
    ("/x/ImpDoc.aspx", "__EVENTTARGET=MainTabs%24lnk3&ToolBarsCtrl1%24hdnEventID=Save", False),
    ("/x/ImpDoc.aspx", "__EVENTTARGET=ddlCustomHouse", False),       # changing a field is not looking
    ("/x/ImpDoc.aspx", '{"a": 1}', False),
])
def test_job_post_verdict(url, body, allowed):
    assert ex.job_post_verdict("https://erp" + url, body)[0] is allowed


@pytest.mark.parametrize("label,ok", [
    ("Invoice", True), ("Exch. Rate", True), ("E-Docket", True), ("4204467", False), ("Save & Close", False),
    ("LogiLENS", False), ("Credit Limit has exhausted/exceeded.", False), ("More Options", False), ("Close", False),
    ("Bond/Cert.", True), ("INV 88231", False),
])
def test_tab_allowed(label, ok):
    assert ex.tab_allowed(label) is ok


def test_onboarding_reads_the_branch_list(fake_erp, tmp_path, monkeypatch):
    """Sales > Onboarding's reader (app/core/sales_onboarding_erp.py) on the same fake ERP."""
    from app.core import sales_onboarding_erp as onb
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "uploads_dir", str(tmp_path))
    monkeypatch.setattr(get_settings(), "erp_explorer_ai", False)
    assert onb.read_branches(f"{fake_erp}/Login", "branch", "pw") == ["Bangalore", "Chennai"]
