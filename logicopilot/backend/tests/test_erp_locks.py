"""Locks our own robots leave on ERP jobs (app/core/erp_locks.py)."""
from datetime import datetime, timedelta

import pytest

from app.core import branch_reads, branch_sessions, erp_locks as el

NOW = datetime(2027, 1, 2, 11, 47, tzinfo=el.IST)
URL = "https://x.liveimpex.pro/Main.aspx"


def row(job, at, user="Cargora Chennai(Chennai)", me="Cargora Chennai"):
    return {"box": f"b{job}", "user": user, "job": job, "at": at, "me": me}


def test_sweep_picks_only_our_old_locks():
    rows = [row("MAA/SI/04283/26-27", "02-Jan-2027 02:21:08"), row("MAA/AI/40142/26-27", "02-Jan-2027 11:46:57"),
            row("MAA/SI/1/26-27", "02-Jan-2027 02:00:00", user="Riya(Chennai)"), row("MAA/SI/2/26-27", "no time"),
            row("MAA/SI/3/26-27", "02-Jan-2027 02:00:00", me="")]
    assert [r["job"] for r in el.pick(rows, now=NOW)] == ["MAA/SI/04283/26-27"]


def test_after_an_entry_only_that_job():
    rows = [row("HYD/AE/1729/26-27", "02-Jan-2027 11:46:57"), row("HYD/AE/1728/26-27", "02-Jan-2027 02:00:00")]
    assert [r["job"] for r in el.pick(rows, job_no="hyd/ae/1729/26-27", now=NOW)] == ["HYD/AE/1729/26-27"]


def test_after_entry_writes_it_in_the_log_and_never_raises(monkeypatch):
    calls = []
    monkeypatch.setattr(el, "release", lambda state, url, job_no="": calls.append(job_no) or [job_no])
    res = {"status": "failed", "log": [], "captured": {"ERP_Job_No": {"value": "HYD/AE/1729/26-27"}}}
    el.after_entry({"state": {}, "url": URL}, res)
    assert calls == ["HYD/AE/1729/26-27"] and "released" in res["log"][0]
    el.after_entry({"state": {}, "url": "https://other-erp.example/x"}, res)
    el.after_entry({"state": {}, "url": URL}, {"captured": {}})
    assert len(calls) == 1

    def broken(*a, **k):
        raise RuntimeError("ERP is slow")
    monkeypatch.setattr(el, "release", broken)
    el.after_entry({"state": {}, "url": URL}, res)
    assert res["status"] == "failed" and len(res["log"]) == 1


def test_sweep_leaves_a_busy_login_alone(monkeypatch, db_session):
    from types import SimpleNamespace

    monkeypatch.setattr("app.db.session.SessionLocal", lambda: _Db([SimpleNamespace(id="a", branch="A", max_tabs=2),
                                                                     SimpleNamespace(id="b", branch="B", max_tabs=2)]))
    monkeypatch.setattr(branch_sessions, "live_state", lambda i: ({}, URL))
    monkeypatch.setattr(branch_reads, "_take_all", lambda bs: None if bs["id"] == "a" else ["tab"])
    dropped, asked = [], []
    monkeypatch.setattr(branch_reads, "_drop_all", dropped.append)
    monkeypatch.setattr(el, "release", lambda state, url, **k: asked.append(1) or ["J1"])
    assert el.sweep() == 1 and len(asked) == 1 and dropped == [["tab"]]


class _Db:
    def __init__(self, rows): self.rows = rows
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def query(self, *_): return self
    def filter(self, *_): return self
    def __iter__(self): return iter(self.rows)


PAGE = """<form action="/ClearTTS.aspx"><select id="ddlUserName"><option selected>Cargora Chennai</option></select>
<table id="dgTTS"><tr><td>h</td></tr>%s</table>
<button id="btnClear" onclick="return confirm('Do you want to release the lock of the selected tranctions?')">Unlock</button></form>"""


def test_release_on_a_page_like_the_erp(monkeypatch):
    """The real click: tick, Unlock, accept the question, and the row is gone afterwards."""
    pytest.importorskip("playwright")
    from http.server import BaseHTTPRequestHandler, HTTPServer
    import threading

    old = (datetime.now(el.IST) - timedelta(hours=2)).strftime("%d-%b-%Y %H:%M:%S")
    new = datetime.now(el.IST).strftime("%d-%b-%Y %H:%M:%S")
    jobs = {"c1_chkTrans": ("MAA/SI/1/26-27", old), "c2_chkTrans": ("MAA/SI/2/26-27", new)}

    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            for k in list(jobs):
                if f"{k}=on" in self.path:
                    del jobs[k]
            rows = "".join(f'<tr><td><input type="checkbox" id="{k}" name="{k}"></td><td>Cargora Chennai(Chennai)</td>'
                           f"<td>Import Job</td><td>{j}</td><td>{at}</td></tr>" for k, (j, at) in jobs.items())
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write((PAGE % rows).encode())

        def log_message(self, *a): pass
    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{srv.server_port}/Main.aspx"
        assert el.release({}, url) == ["MAA/SI/1/26-27"]
        assert list(jobs) == ["c2_chkTrans"]
        assert el.release({}, url, job_no="MAA/SI/2/26-27") == ["MAA/SI/2/26-27"] and not jobs
    finally:
        srv.shutdown()
