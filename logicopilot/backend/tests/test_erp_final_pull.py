"""Self-learning ERP phase 2a: the final-data pull opens the job's Excel pop-up and records it,
and never presses Upload, never downloads, never saves (fake Live IMPEX in a local server)."""
import json
import threading
from pathlib import Path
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
<input type=button id=TaskButtons1_dvClose value=Close onclick="closeJob()">
<div id=win style="display:none"><div id=dvPlgdefimpXLSXUpload style="cursor:pointer" onclick="openX()">Excel Import/Export</div></div>
<script>
async function closeJob() {
  if (window.SAVEQ && confirm('Data has been changed. Do you want to save the changes?')) {
    await fetch('/ImpDoc/ImpDoc.aspx/SaveJob', {method:'POST', body:'{}'}); }
  if (!confirm('Are you sure you want to close the form ?')) return;
  await fetch('/ImpDoc/ImpDoc.aspx/ReleaseLock', {method:'POST', body:'{"JobId":7}'}).catch(() => 0);
  window.close();
}
function openX() {
  if (!window.NOPORTAL && !confirm('You have logged in from another web portal,\\nDo you want to kill the other session ?')) return;
  const f = document.createElement('iframe'); f.src = '/Plugins/XLSXUpload/ImpUpload.aspx?FTK=1'; f.style.cssText = 'width:700px;height:300px';
  document.body.appendChild(f);
}
</script></body></html>"""
BOND_TAB = b"""<ul class="nav-tabs"><li><a role="tab" href="#" onclick="document.getElementById('bond').style.display='';return false;">Bond/Cert.</a></li></ul>
<div id=bond style="display:none"><label for=txtBondNo>Bond No</label> <input id=txtBondNo value=""></div>
"""
PLUGIN = b"""<html><body><form action="/Plugins/XLSXUpload/ImpUpload.aspx?FTK=1">
<input type=checkbox id=chkAll> All Sheets <input type=checkbox id=chkGen> GENERAL
<input type=file id=fuXls> <input type=button id=btnUpload value=Upload onclick="up()">
<input type=button id=btnDownload value="Download Job Data" onclick="DownloadJobData()"></form>
<script>
function up() { fetch('/Plugins/XLSXUpload/ImpUpload.aspx/UploadExcel', {method:'POST', body:'{}'}); }
async function DownloadJobData() {
  const fd = new FormData(); fd.append('FormKey', 'F3008'); fd.append('JobId', '7'); fd.append('JobNo', 'AI-001');
  fd.append('TransType', 'I'); if (window.EXTRA) fd.append('UploadFile', 'x');
  const r = await fetch('/Plugins/XLSXDownload/DownloadJobData', {method: 'POST', body: fd}).catch(() => null);
  if (!r || !r.ok) { alert('Failed to download the file. Please try again.'); return; }
  const a = document.createElement('a'); a.href = URL.createObjectURL(await r.blob()); a.download = 'JobData.xlsx'; a.click();
}
</script></body></html>"""


def _xlsx() -> bytes:
    import io

    from openpyxl import Workbook
    wb = Workbook()
    g = wb.active
    g.title = "GENERAL"
    g.append(["TransportModeCode", "Importer", "AD_Code"])
    g.append(["A", "ACME SECRET LTD", "6390005"])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


class _ErpX(fake._Erp):
    no_portal = False
    hide_menu = False
    extra_field = False
    save_question = False
    bond_tab = False
    export = False

    def do_POST(self):  # noqa: N802
        if self.path.split("?")[0] == "/Plugins/XLSXDownload/DownloadJobData":
            n = int(self.headers.get("Content-Length") or 0)
            fake._Erp.bodies.append(self.rfile.read(n).decode(errors="ignore") if n else "")
            fake._Erp.hits.append(("POST", self.path))
            body = _xlsx()
            self.send_response(200)
            self.send_header("Content-Type", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        return super().do_POST()

    def do_GET(self):  # noqa: N802
        path = self.path.split("?")[0]
        if path == "/ImpDoc/ImpDoc.aspx":
            fake._Erp.hits.append(("GET", self.path))
            page = JOBDOC_X
            if _ErpX.hide_menu:
                page = page.replace(b"<script>", b"<script>window.HIDE=true;", 1)
            if _ErpX.no_portal:
                page = page.replace(b"<script>", b"<script>window.NOPORTAL=true;", 1)
            if _ErpX.save_question:
                page = page.replace(b"<script>", b"<script>window.SAVEQ=true;", 1)
            if _ErpX.bond_tab:
                page = page.replace(b"<div id=win", BOND_TAB + b"<div id=win", 1)
            if _ErpX.export:
                page = page.replace(b"dvPlgdefimpXLSXUpload", b"dvPlgdefexpXLSXUpload").replace(b"ImpUpload.aspx", b"ExpUpload.aspx")
            return self._send(page)
        if path == f"/Plugins/XLSXUpload/{'Exp' if _ErpX.export else 'Imp'}Upload.aspx":
            fake._Erp.hits.append(("GET", self.path))
            return self._send(PLUGIN.replace(b"<script>", b"<script>window.EXTRA=true;", 1) if _ErpX.extra_field else PLUGIN)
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
    _ErpX.no_portal = False
    _ErpX.extra_field = False
    _ErpX.save_question = False
    _ErpX.bond_tab = False
    _ErpX.export = False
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
    assert dl["id"] == "btnDownload" and "DownloadJobData" in dl.get("source", "")
    assert any(c["caption"] == "Upload" for c in controls)
    gets = [p for m, p in fake._Erp.hits if m == "GET"]
    posts = [p for m, p in fake._Erp.hits if m == "POST"]
    assert any(p.startswith("/Plugins/XLSXUpload/ImpUpload.aspx") for p in gets)      # the pop-up loaded
    assert not any("DownloadJobData" in p for p in posts)                           # nothing downloaded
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
    assert not any("DownloadJobData" in p or "UploadExcel" in p for m, p in fake._Erp.hits)
    assert r["job"]["closed"] and r["logged_out"]


def test_dry_click_records_what_download_would_send_and_sends_nothing(db_session, erp_x, tmp_path, monkeypatch):
    r = _pull(db_session, erp_x, tmp_path, monkeypatch, accept_portal_prompt=True, dry_click=True)
    dc = r["popup"]["dry_click"]
    assert dc["pressed"] and "DownloadJobData" in dc["handlers"]["onclick_prop"], dc
    assert any(q["path"] == "/Plugins/XLSXDownload/DownloadJobData"
               and q["body_keys"] == ["FormKey", "JobId", "JobNo", "TransType"] for q in dc["requests"]), dc
    assert not any("DownloadJobData" in p for m, p in fake._Erp.hits)               # blocked: never reached the ERP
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
             ("GET", "https://x/Plugins/XLSXUpload/ExpUpload.aspx?FTK=1", "go"),
             ("POST", "https://x/Plugins/XLSXUpload/ExpUpload.aspx/UploadExcel", "stop"),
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


def test_download_needs_a_job_number(db_session):
    with pytest.raises(ValueError):
        fp.run_final_pull(db_session, discover=False)


def _template(db):
    from app.models.template_group import TemplateGroup
    from tests.conftest import make_tenant
    t = make_tenant(db)
    g = TemplateGroup(tenant_id=t.id, name="Air import", mode="Air Import", entry_mode="excel",
                      excel_config={"sheets": [{"sheet": "GENERAL", "header_row": 1, "scope": "job", "columns": [
                          {"header": "TransportModeCode", "field": "TransportModeCode"},
                          {"header": "Importer", "field": "ERP Consignee Name"}]}]})
    db.add(g)
    db.commit()
    return t, g


def test_download_keeps_the_excel_and_saves_the_final_snapshot(db_session, erp_x, tmp_path, monkeypatch):
    from app.models.erp_learning import ErpJobSnapshot
    from app.models.job import Job
    t, g = _template(db_session)
    job = Job(tenant_id=t.id, group_id=g.id, reference="AI-001")
    db_session.add(job)
    db_session.commit()
    r = _pull(db_session, erp_x, tmp_path, monkeypatch, discover=False, accept_portal_prompt=True)
    assert r["error"] == "", r
    assert r["download"]["saved"].endswith(".xlsx") and r["download"]["bytes"] > 1000
    posts = [p for m, p in fake._Erp.hits if m == "POST"]
    assert posts.count("/Plugins/XLSXDownload/DownloadJobData") == 1
    assert not any("UploadExcel" in p for p in posts) and not any("btnSave" in b for b in fake._Erp.bodies)
    assert r["final"]["read"] and r["final"]["job_fields"] == 2 and r["final"]["erp_only_sheets"] == ["GENERAL"]
    snap = db_session.get(ErpJobSnapshot, r["final"]["snapshot_id"])
    assert snap.kind == "final" and snap.source == "pulled" and snap.job_id == job.id
    assert snap.fields["job"]["TransportModeCode"] == "A" and snap.fields["erp_only"]["GENERAL"][0]["AD_Code"] == "6390005"
    assert r["job"]["closed"] and r["logged_out"]
    assert "ACME" not in json.dumps({k: v for k, v in r.items() if k != "final"})


def test_an_export_job_is_downloaded_from_its_own_popup(db_session, erp_x, tmp_path, monkeypatch):
    _ErpX.export = True
    r = _pull(db_session, erp_x, tmp_path, monkeypatch, discover=False, accept_portal_prompt=True)
    assert r["error"] == "" and r["download"]["saved"].endswith(".xlsx"), r
    assert any(p.startswith("/Plugins/XLSXUpload/ExpUpload.aspx") for m, p in fake._Erp.hits)
    assert not any("UploadExcel" in p for m, p in fake._Erp.hits) and not any("btnSave" in b for b in fake._Erp.bodies)
    assert r["job"]["closed"]


def test_download_request_with_an_unexpected_field_is_refused(db_session, erp_x, tmp_path, monkeypatch):
    _ErpX.extra_field = True
    r = _pull(db_session, erp_x, tmp_path, monkeypatch, discover=False, accept_portal_prompt=True)
    assert "download" in r["error"] and not r["download"].get("saved")
    assert r["download"]["refused"][0]["body_keys"][-1] == "UploadFile"
    assert not any("DownloadJobData" in p for m, p in fake._Erp.hits)
    assert r["job"]["closed"] and r["logged_out"]



def test_dry_close_records_the_lock_release_and_sends_nothing(db_session, erp_x, tmp_path, monkeypatch):
    r = _pull(db_session, erp_x, tmp_path, monkeypatch, dry_close=True)
    c = r["close"]
    assert c["pressed"] and c["mode"] == "record", c
    assert any(q["path"] == "/ImpDoc/ImpDoc.aspx/ReleaseLock" for q in c["requests"]), c
    assert any("close the form" in d["message"] and d["answer"] == "ok" for d in c["dialogs"])
    assert not any("ReleaseLock" in p for m, p in fake._Erp.hits)                 # blocked
    assert r["job"]["closed"] and r["logged_out"]


def test_close_releases_the_lock_when_learned(db_session, erp_x, tmp_path, monkeypatch):
    monkeypatch.setattr(fp, "CLOSE_CALLS", {"/impdoc/impdoc.aspx/releaselock"})
    r = _pull(db_session, erp_x, tmp_path, monkeypatch)
    assert r["close"]["pressed"] and r["close"]["closed_by_erp"], r["close"]
    assert ("POST", "/ImpDoc/ImpDoc.aspx/ReleaseLock") in fake._Erp.hits
    assert r["job"]["closed"] and r["logged_out"]


def test_a_save_question_on_close_is_always_cancelled(db_session, erp_x, tmp_path, monkeypatch):
    _ErpX.save_question = True
    monkeypatch.setattr(fp, "CLOSE_CALLS", {"/impdoc/impdoc.aspx/releaselock"})
    r = _pull(db_session, erp_x, tmp_path, monkeypatch)
    answers = {d["message"][:20]: d["answer"] for d in r["close"]["dialogs"]}
    assert answers["Data has been change"] == "cancel" and answers["Are you sure you wan"] == "ok"
    assert not any("SaveJob" in p for m, p in fake._Erp.hits)
    assert ("POST", "/ImpDoc/ImpDoc.aspx/ReleaseLock") in fake._Erp.hits


def test_a_batch_uses_one_login_and_closes_every_job(db_session, erp_x, tmp_path, monkeypatch):
    monkeypatch.setattr(fp, "CLOSE_CALLS", {"/impdoc/impdoc.aspx/releaselock"})
    monkeypatch.setattr(fp.get_settings(), "uploads_dir", str(tmp_path))
    r = fp.run_final_pull(db_session, jobs=[{"job_no": "AI-001", "age_days": 200}, {"job_no": "AI-002", "age_days": 90}],
                          url=f"{erp_x}/Login", user="liveimpex", password="pw", discover=False, accept_portal_prompt=True)
    assert r["error"] == "", r
    assert [j["job_no"] for j in r["jobs"]] == ["AI-001", "AI-002"]
    assert all(j["download"]["saved"] and j["close"]["closed_by_erp"] for j in r["jobs"]), r["jobs"]
    assert all(set(j["timing"]) >= {"list", "open", "popup", "download", "close", "total"} for j in r["jobs"])
    assert all(j["list"]["found_in_list"] for j in r["jobs"])
    assert max(j["timing"]["list"] for j in r["jobs"][1:]) < 10      # no 15 s wait on the read-only date box
    assert not any("screenshot" in j["job"] for j in r["jobs"])                 # fast: none unless a job fails
    posts = [p for m, p in fake._Erp.hits if m == "POST"]
    assert posts.count("/Plugins/XLSXDownload/DownloadJobData") == 2 and posts.count("/ImpDoc/ImpDoc.aspx/ReleaseLock") == 2
    assert sum(1 for m, p in fake._Erp.hits if m == "GET" and p.startswith("/Home")) <= 2          # logged in once
    assert r["logged_out"]
    run = db_session.get(ErpLearningRun, r["run_id"])
    assert run.counts["jobs"] == 2 and run.counts["downloaded"] == 2


def test_show_me_clicks_the_path_outlines_fields_and_types_nothing(db_session, erp_x, tmp_path, monkeypatch):
    from app.core.erp_screen_tasks import show_me_step
    from app.models.erp_learning import ErpLearningRun

    monkeypatch.setattr(fp, "CLOSE_CALLS", {"/impdoc/impdoc.aspx/releaselock"})
    _ErpX.bond_tab = True
    plan = {"task": "BONDS_CERTIFICATES", "steps": ["Bond/Cert."],
            "fields": [{"header": "BondNo", "label": "Bond No", "locator": {"id": "txtBondNo"}, "value": "B-123"},
                       {"header": "Gone", "label": "Gone", "locator": {"id": "nope"}, "value": ""}]}
    r = _pull(db_session, erp_x, tmp_path, monkeypatch, discover=False, show_me=show_me_step(plan))
    assert r["error"] == "", r
    sm = r["show_me"]
    assert sm["steps"] == [{"tab": "Bond/Cert.", "clicked": True}]
    assert [f["found"] for f in sm["fields"]] == [True, False]
    assert sm["screenshots"] and Path(sm["screenshots"][0]).is_file()
    assert r["close"]["closed_by_erp"] and r["logged_out"]
    posts = [p for m, p in fake._Erp.hits if m == "POST"]
    assert not any("DownloadJobData" in p or "SaveJob" in p or p == "/ImpDoc/ImpDoc.aspx" for p in posts)
    run = db_session.get(ErpLearningRun, r["run_id"])
    assert run.kind == "show_me" and run.report["task"] == "BONDS_CERTIFICATES" and run.report["show_me"]["fields"]


def test_jobs_from_the_learning_queue_one_at_a_time_in_one_login(db_session, erp_x, tmp_path, monkeypatch):
    monkeypatch.setattr(fp, "CLOSE_CALLS", {"/impdoc/impdoc.aspx/releaselock"})
    monkeypatch.setattr(fp.get_settings(), "uploads_dir", str(tmp_path))
    waiting = [{"job_no": "AI-001", "age_days": 200, "_item": "i1"}, {"job_no": "AI-002", "age_days": 90, "_item": "i2"}]
    done = []
    r = fp.run_final_pull(db_session, url=f"{erp_x}/Login", user="liveimpex", password="pw", discover=False,
                          accept_portal_prompt=True, next_job=lambda: waiting.pop(0) if waiting else None,
                          on_job_done=lambda item, jr: done.append((item["_item"], bool(jr["download"].get("saved")),
                                                                      "final" in jr)))
    assert r["error"] == "", r
    assert done == [("i1", True, True), ("i2", True, True)]                  # told as each finished, FINAL already read
    assert sum(1 for m, p in fake._Erp.hits if m == "GET" and p.startswith("/Home")) <= 2          # logged in once
    assert r["logged_out"] and [j["job_no"] for j in r["jobs"]] == ["AI-001", "AI-002"]


def test_two_windows_share_one_login_and_a_wrong_job_is_refused(db_session, erp_x, tmp_path, monkeypatch):
    monkeypatch.setattr(fp, "CLOSE_CALLS", {"/impdoc/impdoc.aspx/releaselock"})
    monkeypatch.setattr(fp.get_settings(), "uploads_dir", str(tmp_path))
    import threading

    _ErpX.no_portal = True                     # with windows sharing a login the prompt is answered Cancel
    lock = threading.Lock()
    # the fake ERP's job window is always AI-001: the AI-002 item must be refused (another job's file)
    waiting = [{"job_no": "AI-001", "age_days": 200}, {"job_no": "AI-001", "age_days": 200},
               {"job_no": "AI-002", "age_days": 90}]
    done = []

    def next_job():
        with lock:
            return waiting.pop(0) if waiting else None

    def on_done(item, jr):
        with lock:
            done.append((item["job_no"], bool(jr["download"].get("saved")), jr["download"].get("error", "")))
    r = fp.run_final_pull(db_session, url=f"{erp_x}/Login", user="liveimpex", password="pw", discover=False,
                          accept_portal_prompt=True, next_job=next_job, on_job_done=on_done, windows=2)
    assert r["error"] == "", r
    assert sorted(d[:2] for d in done) == [("AI-001", True), ("AI-001", True), ("AI-002", False)], done
    assert any("not AI-002" in d[2] for d in done)
    assert r["window_reports"][0]["error"] == "" and len(r["jobs"]) == 3
    assert sum(1 for m, p in fake._Erp.hits if m == "GET" and p.startswith("/Home")) <= 3       # one login
    assert sum(1 for m, p in fake._Erp.hits if p.endswith("/SignOut")) == 1          # ONE logout, by the main window
    assert r["logged_out"]
