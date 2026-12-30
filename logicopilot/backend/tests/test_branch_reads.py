"""Reads on the branch logins (app/core/branch_reads.py) - without Live IMPEX: the ERP visit is replaced."""
import threading
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.core import branch_reads as br, branch_sessions as bsm, erp_final_pull, erp_redis_queue
from app.core import erp_register_pull as reg, ooc_quotation_read as oq
from app.core.erp_session import _drop, _take
from app.core.system_settings import get_system_settings
from app.models.erp_branch_session import ErpBranchSession
from app.models.erp_job_register import ErpJobRegister
from app.models.erp_script import ErpScript
from tests.conftest import login, make_tenant, make_user

NOW = datetime(2026, 12, 16, 6, 0, tzinfo=timezone.utc)
BS = {"id": "b1", "branch": "Chennai", "code": "MAA", "max_tabs": 3}


@pytest.fixture(autouse=True)
def quiet(tmp_path, monkeypatch):
    monkeypatch.setattr(bsm, "_dir", lambda: tmp_path)
    monkeypatch.setattr(erp_redis_queue, "queue_depth", lambda: {"waiting": 0})
    monkeypatch.setattr(bsm, "live_state", lambda _id, _branch=None: ({"cookies": []}, "https://erp.example/Home.aspx"))
    return tmp_path


def tab(folder, k):
    return _take(str(folder / f"branch_b1.tab{k}.lock"), wait_seconds=0)


def turn(alone, **k):
    return br.Turn(BS, alone=alone, wait_s=0, sleep=lambda _s: None, **k)


def world(db, *branches):
    t = make_tenant(db, name="4S")
    sc = ErpScript(tenant_id=t.id, name="S", url="https://erp.example/Login")
    db.add(sc)
    db.flush()
    for name, on in branches:
        db.add(ErpBranchSession(tenant_id=t.id, branch=name, login_script_id=sc.id, enabled=on, max_tabs=3))
    get_system_settings(db).erp_spare_login = {"reads_with": "branch"}
    db.commit()
    return t


def job(db, t, no, **k):
    db.add(ErpJobRegister(**{**dict(tenant_id=t.id, erp_job_no=no, job_type="Import", be_sb_no="5", job_date=date(2026, 12, 10),
                                    report="pending", pending_for="Duty Paid"), **k}))
    db.commit()


def test_an_entry_on_the_login_or_in_the_queue_goes_first(quiet, monkeypatch):
    entry = tab(quiet, 2)
    assert turn(True).take() is False and turn(False).take() is False
    _drop(entry)
    monkeypatch.setattr(erp_redis_queue, "queue_depth", lambda: {"waiting": 1})
    assert turn(True).take() is False


def test_alone_holds_every_tab_and_the_other_leaves_them_for_entries(quiet):
    t = turn(True)
    assert t.take() and all(tab(quiet, k) is None for k in range(3))
    t.release()
    t = turn(False)
    assert t.take()
    free = [g for g in (tab(quiet, k) for k in range(3)) if g]
    assert len(free) == 2
    [_drop(g) for g in free]
    t.release()


def test_between_two_pieces_a_waiting_entry_gets_in(quiet):
    got = []
    t = br.Turn(BS, alone=True, wait_s=0, sleep=lambda _s: got.append(tab(quiet, 0)))
    assert t.take()
    assert t.again() is False and got[0] is not None      # the entry took a tab; the read stepped aside
    _drop(got[0])


def test_only_jobs_a_live_branch_login_lists_are_queued(db_session):
    t = world(db_session, ("Chennai", True), ("Chennai FTWZ", False))
    job(db_session, t, "MAA/AI/00001/26-27")
    job(db_session, t, "FTWZ/AI/00002/26-27")
    assert [r.erp_job_no for r in oq.queue(db_session, t.id, NOW)] == ["MAA/AI/00001/26-27"]
    get_system_settings(db_session).erp_spare_login = None
    db_session.commit()
    assert len(oq.queue(db_session, t.id, NOW)) == 2       # with the spare login: as before


def test_a_busy_login_uses_no_try_and_login_failures_are_forgiven(db_session, monkeypatch):
    t = world(db_session, ("Chennai", True))
    job(db_session, t, "MAA/AI/00001/26-27", quotation_tries=3, quotation_next_at=NOW + timedelta(days=1),
        quotation_error="RuntimeError: Login failed: Still on the login page")

    def busy(*_a, **_k):
        raise br.NotNow("busy")
    monkeypatch.setattr(oq, "_read_on_branch", busy)
    out = oq.run(db_session, t.id, now=NOW)
    row = db_session.query(ErpJobRegister).one()
    assert (out["jobs"], out["later"], out["failed"], row.quotation_tries, row.quotation_next_at) == (1, 1, 0, 0, None)


def test_quotation_reads_on_the_saved_session_and_stops_after_two_errors(monkeypatch):
    seen, lost, done = {}, [], []

    def pull(_db, *, next_job, on_job_done, **k):
        seen.update(k)
        while (it := next_job()) is not None:
            on_job_done(it, {"error": "Timeout"})
        return {"error": "", "jobs": [1]}
    monkeypatch.setattr(erp_final_pull, "run_final_pull", pull)
    monkeypatch.setattr(br, "lost", lambda bs: lost.append(bs["id"]))
    rows = [SimpleNamespace(erp_job_no=f"MAA/AI/{i}/26-27", job_date=None) for i in range(5)]
    oq._read_on_branch(None, BS, "Air", rows, lambda r, jr: done.append(r), date(2026, 12, 16), turn=turn(True))
    assert len(done) == 2 and lost == ["b1"]
    assert seen["branch_session"]["url"].endswith("Home.aspx")
    assert seen["accept_portal_prompt"] is False and seen["end_other_session"] is False


def visits(monkeypatch, bad: dict, n: int):
    """The DSR's way (go_on) over n jobs; `bad` = {job index: error}. -> (browsers opened, read, failed, lost)."""
    opened, lost, good, failed = [], [], [], []

    def pull(_db, *, next_job, on_job_done, **_k):
        opened.append(1)
        jobs = []
        while (it := next_job()) is not None:
            jobs.append(it)
            on_job_done(it, {"error": bad.get(int(it["job_no"].split("/")[2]), "")})
        return {"error": "", "jobs": jobs}
    monkeypatch.setattr(erp_final_pull, "run_final_pull", pull)
    monkeypatch.setattr(br, "lost", lambda bs: lost.append(bs["id"]))
    rows = [SimpleNamespace(erp_job_no=f"MAA/SI/{i}/26-27", job_date=None) for i in range(n)]
    t = br.Turn(BS, alone=True, wait_s=0, sleep=lambda _s: None)
    oq._read_on_branch(None, BS, "Sea", rows, lambda r, jr: (failed if jr["error"] else good).append(r.erp_job_no),
                       date(2026, 12, 30), turn=t, go_on=True)
    return len(opened), len(good), len(failed), lost


def test_the_dsr_read_goes_on_after_jobs_that_do_not_open(monkeypatch, quiet):
    closed = "TargetClosedError: Target page, context or browser has been closed"
    assert visits(monkeypatch, {1: closed}, 6) == (2, 5, 1, [])                    # a fresh browser at once
    assert visits(monkeypatch, {0: closed, 1: closed}, 6) == (3, 4, 2, [])         # the first two: the rest is still read
    assert visits(monkeypatch, {2: "Timeout", 3: "Timeout"}, 6) == (2, 4, 2, [])
    assert visits(monkeypatch, {5: closed}, 6) == (1, 5, 1, [])


def test_the_dsr_read_stops_when_no_browser_reads_anything(monkeypatch, quiet):
    assert visits(monkeypatch, {i: "Timeout" for i in range(20)}, 20) == (3, 0, 6, ["b1"])


def test_branches_read_at_the_same_time_each_on_its_own_login(db_session, monkeypatch):
    t = world(db_session, ("Chennai", True), ("Bangalore", True))
    for no in ("MAA/AI/00001/26-27", "MAA/SI/00002/26-27", "BLR/AI/00003/26-27"):
        job(db_session, t, no)
    both, seen = threading.Barrier(2, timeout=10), []

    def read(_db, bs, mode, rows, on_done, _today, **_k):
        if mode == "Air":
            both.wait()                                   # passes only when both branches are in here at once
        seen.append((bs["branch"], mode))
        if bs["branch"] == "Bangalore":
            raise br.NotNow("busy")                       # one branch never stops the other
        for r in rows:
            on_done(r, {"show_me": {"name": "NOKIA " + r.erp_job_no, "branch": "ORAGADAM"}})
    monkeypatch.setattr(oq, "_read_on_branch", read)
    out = oq.run(db_session, t.id, now=NOW)
    assert (out["found"], out["later"], out["failed"]) == (2, 1, 0)
    assert [m for b, m in seen if b == "Chennai"] == ["Air", "Sea"]     # one login: one list after the other
    got = {r.erp_job_no: r.quotation for r in db_session.query(ErpJobRegister).all()}
    assert got["MAA/SI/00002/26-27"] == "NOKIA MAA/SI/00002/26-27" and got["BLR/AI/00003/26-27"] == ""


class _Page:
    url = "https://erp.example/Home.aspx"

    def on(self, *_a): ...
    def goto(self, *_a, **_k): ...


class _Pw:
    """Just enough of a browser: read_one_report itself is replaced."""
    opened: list = []

    def __init__(self):
        self.chromium = self

    def launch(self, **_k):
        return self

    def new_context(self, **k):
        _Pw.opened.append(k["storage_state"])
        return self

    def new_page(self):
        return _Page()

    def set_default_timeout(self, *_a): ...
    def route(self, *_a): ...
    def on(self, *_a): ...
    def close(self): ...


@pytest.fixture()
def erp(monkeypatch, tmp_path):
    import playwright.sync_api as api

    shows: dict = {}
    _Pw.opened = []

    @contextmanager
    def pw():
        yield _Pw()
    monkeypatch.setattr(api, "sync_playwright", pw)
    monkeypatch.setattr(reg.ex, "pick_home_page", lambda _c, p: p)
    monkeypatch.setattr(br, "STEP_ASIDE_S", 0)
    monkeypatch.setattr(br, "IDLE_WAIT_S", 0)
    monkeypatch.setattr(bsm, "live_state", lambda i, branch=None: (i, "https://erp.example/Home.aspx") if i in shows else (None, None))

    def one(_page, _guard, kind, lo, _hi, _folder, _w, *, on_day, pick, before, **_k):
        names = pick(shows[_Pw.opened[-1]])
        before()
        on_day(kind, lo)
        return [{"erp_job_no": n} for n in names]
    monkeypatch.setattr(reg, "read_one_report", one)

    def run(logins, **k):
        days: list = []
        out = reg.read_reports_on_branches([{"id": n, "branch": n, "max_tabs": 1} for n in logins], date(2026, 12, 25),
                                           date(2026, 12, 25), folder=tmp_path, kinds=["pending"],
                                           on_day=lambda *a: days.append(a), **k)
        return out, days
    return shows, run


def test_one_login_that_shows_every_branch_is_enough(erp):
    shows, run = erp
    shows.update(Chennai=["CHENNAI", "MUMBAI", "COCHIN"], Mumbai=["MUMBAI"])
    out, days = run(["Chennai", "Mumbai"])
    assert len(out["pending"]) == 3 and _Pw.opened == ["Chennai"] and len(days) == 1


def test_each_login_reads_its_own_branch_and_the_day_counts_at_the_last(erp):
    shows, run = erp
    shows.update(Chennai=["CHENNAI"], Mumbai=["MUMBAI"])
    out, days = run(["Chennai", "Mumbai"])
    assert len(out["pending"]) == 2 and _Pw.opened == ["Chennai", "Mumbai"] and len(days) == 1


def test_a_login_that_is_not_live_leaves_the_day_unread(erp):
    shows, run = erp
    shows.update(Chennai=["CHENNAI"])
    with pytest.raises(br.NotNow):
        run(["Chennai", "Mumbai"])
    shows["Mumbai"] = ["CHENNAI", "MUMBAI"]
    del shows["Chennai"]
    out, days = run(["Chennai", "Mumbai"])                # the other login shows it too: nothing missed
    assert len(out["pending"]) == 2 and len(days) == 1


def test_a_sign_out_is_blocked_on_a_branch_login():
    went, guard = [], SimpleNamespace(blocked=[])
    h = br.keep_signed_in(lambda r: went.append("ok"), guard)

    def route(url):
        return SimpleNamespace(request=SimpleNamespace(url=url, method="GET"), abort=lambda: went.append("blocked"))
    h(route("https://erp.example/SignOut.aspx"))
    h(route("https://erp.example/Home.aspx"))
    assert went == ["blocked", "ok"] and len(guard.blocked) == 1


def test_the_switch_is_the_saas_admins_and_outlives_a_new_login(client, db_session):
    assert client.put("/api/v1/erp-spare-login/reads-with", json={"reads_with": "branch"}).status_code == 401
    u = make_user(db_session, role="super_admin")
    login(client, u.email)
    assert client.get("/api/v1/erp-spare-login").json()["reads_with"] == "spare"
    assert client.put("/api/v1/erp-spare-login/reads-with", json={"reads_with": "branch"}).json()["reads_with"] == "branch"
    r = client.put("/api/v1/erp-spare-login", json={"url": "https://erp.example/L", "username": "s1", "password": "p"})
    assert r.json()["reads_with"] == "branch" and br.reads_with(db_session) == "branch"
