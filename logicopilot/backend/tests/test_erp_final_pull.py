"""Self-learning ERP phase 2a: the final-data pull opens the job's Excel pop-up and records it,
and never presses Upload, never downloads, never saves (fake Live IMPEX in a local server)."""
import json
import threading
from http.server import ThreadingHTTPServer

import pytest

from app.core import erp_final_pull as fp
from app.models.erp_learning import ErpLearningRun
from tests import test_erp_explorer as fake

JOBDOC_X = b"""<html><body>
<div>Job Number <input id=txtJobNo value="AI-001" readonly> Importer <input name=puOrgName value="ACME SECRET LTD"></div>
<input type=button id=btnShowWinImportJob value="Import/Export Data"
       onclick="const w=document.getElementById('win'); w.style.display=''; if (window.HIDE) setTimeout(()=>w.style.display='none', 200)">
<input type=button id=TaskButtons1_dvSave value=Save onclick="fetch('/ImpDoc/ImpDoc.aspx',{method:'POST',body:'__EVENTTARGET=&btnSave=Save'})">
<div id=win style="display:none"><div id=dvPlgdefimpXLSXUpload style="cursor:pointer" onclick="openX()">Excel Import/Export</div></div>
<script>
function openX() {
  if (!confirm('You have logged in from another web portal,\\nDo you want to kill the other session ?')) return;
  const f = document.createElement('iframe'); f.src = '/Plugins/XLSXUpload/ImpUpload.aspx?FTK=1'; f.style.cssText = 'width:700px;height:300px';
  document.body.appendChild(f);
}
</script></body></html>"""
PLUGIN = b"""<html><body><form action="/Plugins/XLSXUpload/ImpUpload.aspx?FTK=1">
<input type=checkbox id=chkAll> All Sheets <input type=checkbox id=chkGen> GENERAL
<input type=file id=fuXls> <input type=button id=btnUpload value=Upload onclick="up()">
<input type=button id=btnDownload value="Download Job Data" onclick="DownloadJobData()"></form>
<script>
function up() { fetch('/Plugins/XLSXUpload/ImpUpload.aspx/UploadExcel', {method:'POST', body:'{}'}); }
function DownloadJobData() { location = '/Plugins/XLSXUpload/ImpUpload.aspx?op=JobData'; }
</script></body></html>"""


class _ErpX(fake._Erp):
    hide_menu = False

    def do_GET(self):  # noqa: N802
        path = self.path.split("?")[0]
        if path == "/ImpDoc/ImpDoc.aspx":
            fake._Erp.hits.append(("GET", self.path))
            return self._send(JOBDOC_X.replace(b"<script>", b"<script>window.HIDE=true;", 1) if _ErpX.hide_menu else JOBDOC_X)
        if path == "/Plugins/XLSXUpload/ImpUpload.aspx":
            fake._Erp.hits.append(("GET", self.path))
            return self._send(PLUGIN)
        return super().do_GET()


@pytest.fixture()
def erp_x():
    pw = pytest.importorskip("playwright.sync_api")
    try:
        with pw.sync_playwright() as p:
            p.chromium.launch().close()
    except Exception:  # noqa: BLE001
        pytest.skip("Chromium is not installed")
    fake._Erp.hits, fake._Erp.bodies = [], []
    _ErpX.hide_menu = False
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _ErpX)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def _pull(db, url, tmp_path, monkeypatch, **kw):
    monkeypatch.setattr(fp.get_settings(), "uploads_dir", str(tmp_path))
    return fp.run_final_pull(db, job_no="AI-001", url=f"{url}/Login", user="liveimpex", password="pw",
                             older_than_days=60, span_days=120, **kw)


def test_discover_records_the_popup_and_presses_nothing_in_it(db_session, erp_x, tmp_path, monkeypatch):
    r = _pull(db_session, erp_x, tmp_path, monkeypatch, accept_portal_prompt=True)
    assert r["error"] == "", r
    assert r["job"]["opened"] and r["job"]["closed"] and r["logged_out"]
    assert [s["click"] for s in r["popup"]["steps"]] == ["Import/Export Data", "Excel Import/Export"]
    assert r["portal_prompt"].startswith("accepted")
    controls = [c for scr in r["popup"]["screens"] for f in scr["frames"] for c in f.get("controls", [])]
    dl = next(c for c in controls if c["caption"] == "Download Job Data")
    assert dl["id"] == "btnDownload" and "op=JobData" in dl.get("source", "")
    assert any(c["caption"] == "Upload" for c in controls)
    gets = [p for m, p in fake._Erp.hits if m == "GET"]
    posts = [p for m, p in fake._Erp.hits if m == "POST"]
    assert any(p.startswith("/Plugins/XLSXUpload/ImpUpload.aspx") for p in gets)      # the pop-up loaded
    assert not any("op=JobData" in p for p in gets)                                 # nothing downloaded
    assert not any("UploadExcel" in p for p in posts) and not any("btnSave" in b for b in fake._Erp.bodies)
    assert not any("ImpUpload" in b["url"] and b["method"] == "GET" for b in r["blocked_requests"])   # the page view passes
    text = json.dumps(r)
    assert "ACME" not in text                                                       # no field values kept
    run = db_session.get(ErpLearningRun, r["run_id"])
    assert run.kind == "pull" and run.status == "done"
    assert (tmp_path / "erp_learning" / "pull").exists()


def test_a_menu_that_closes_by_itself_still_opens_the_popup(db_session, erp_x, tmp_path, monkeypatch):
    _ErpX.hide_menu = True
    r = _pull(db_session, erp_x, tmp_path, monkeypatch, accept_portal_prompt=True)
    step = r["popup"]["steps"][1]
    assert step["clicked"] == "script" and step["element"]["onclick"] == "openX()", step
    assert any(p.startswith("/Plugins/XLSXUpload/ImpUpload.aspx") for m, p in fake._Erp.hits if m == "GET")
    assert not any("op=JobData" in p or "UploadExcel" in p for m, p in fake._Erp.hits)
    assert r["job"]["closed"] and r["logged_out"]


def test_dry_click_records_what_download_would_send_and_sends_nothing(db_session, erp_x, tmp_path, monkeypatch):
    r = _pull(db_session, erp_x, tmp_path, monkeypatch, accept_portal_prompt=True, dry_click=True)
    dc = r["popup"]["dry_click"]
    assert dc["pressed"] and "DownloadJobData" in dc["handlers"]["onclick_prop"], dc
    assert any(q["path"] == "/Plugins/XLSXUpload/ImpUpload.aspx" and q["query_keys"] == ["op"] for q in dc["requests"]), dc
    assert not any("op=JobData" in p for m, p in fake._Erp.hits)                    # blocked: never reached the ERP
    assert not any("UploadExcel" in p for m, p in fake._Erp.hits)
    assert r["job"]["closed"] and r["logged_out"] and r["error"] == ""


def test_empty_job_no_opens_the_lists_first_job(db_session, erp_x, tmp_path, monkeypatch):
    monkeypatch.setattr(fp.get_settings(), "uploads_dir", str(tmp_path))
    r = fp.run_final_pull(db_session, url=f"{erp_x}/Login", user="liveimpex", password="pw",
                          older_than_days=60, span_days=120)
    assert r["error"] == "" and r["job_no"] == r["list"]["jobs_seen"][0] and r["job"]["closed"]


def test_portal_prompt_is_cancelled_unless_asked(db_session, erp_x, tmp_path, monkeypatch):
    r = _pull(db_session, erp_x, tmp_path, monkeypatch)
    assert r["portal_prompt"] == ""
    assert any(d["answer"] == "cancel" and "web portal" in d["message"] for d in r["dialogs"])
    assert not any(p.startswith("/Plugins/") for m, p in fake._Erp.hits)
    assert r["job"]["closed"] and r["logged_out"]


def test_pull_guard_allows_only_the_popup_page_view():
    class _Route:
        def __init__(self, method, url):
            self.request = type("R", (), {"method": method, "url": url, "post_data": "{}"})()
            self.done = ""

        def continue_(self):
            self.done = "go"

        def abort(self):
            self.done = "stop"
    g = fp.PullGuard(fp.ex.JobScreenGuard(fp.ex.RequestGuard(logged_in=True)))
    cases = [("GET", "https://x/Plugins/XLSXUpload/ImpUpload.aspx?FTK=1", "go"),
             ("POST", "https://x/Plugins/XLSXUpload/ImpUpload.aspx?FTK=1", "stop"),
             ("POST", "https://x/Plugins/XLSXUpload/ImpUpload.aspx/UploadExcel", "stop"),
             ("GET", "https://x/Plugins/XLSXUpload/DoUpload.aspx", "stop"),
             ("GET", "https://x/Modules/ImpDoc/ImpDoc.aspx", "go")]
    for method, url, want in cases:
        r = _Route(method, url)
        g.handle(r)
        assert r.done == want, (method, url)


def test_describe_request_keeps_names_not_values():
    body = ('------B\r\nContent-Disposition: form-data; name="JobId"\r\n\r\n3001796\r\n'
            '------B\r\nContent-Disposition: form-data; name="Sheets"\r\n\r\nGENERAL,ITEMS\r\n------B--')
    req = type("R", (), {"method": "POST", "url": "https://x/Plugins/XLSXDownload/DownloadJobData",
                         "headers": {"content-type": "multipart/form-data; boundary=----B"}, "post_data": body})()
    d = fp.describe_request(req)
    assert d["body_keys"] == ["JobId", "Sheets"] and "3001796" not in json.dumps(d)


def test_download_mode_is_not_built_yet(db_session):
    with pytest.raises(NotImplementedError):
        fp.run_final_pull(db_session, job_no="x", discover=False)
