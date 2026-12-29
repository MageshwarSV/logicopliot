"""One ERP user for Mumbai, Tuticorin and Cochin, one job after another (29 Dec 2026) - and every other
branch login exactly as before. No ERP and no browser: the keeper's login is replaced."""
import threading
import time
from types import SimpleNamespace

import pytest

from app.core import branch_sessions as bsm
from app.models.erp_branch_session import ErpBranchSession
from app.models.erp_script import ErpScript
from tests.conftest import login, make_tenant, make_user

STEPS = [{"action": "fill", "selector": "#txtUserId"}, {"action": "manual_entry", "field_label": "Destination"},
         {"action": "click", "selector": "#ok", "description": "Submit"}, {"action": "switch_tab", "value": "1"},
         {"action": "click", "selector": "#job"}]


@pytest.fixture(autouse=True)
def folder(tmp_path, monkeypatch):
    monkeypatch.setattr(bsm, "_dir", lambda: tmp_path)
    return tmp_path


def _world(db):
    t = make_tenant(db, name="4S")
    sc = ErpScript(tenant_id=t.id, name="S", url="https://erp.example", branch_field="Destination", steps=STEPS,
                   checkpoint_index=3)
    db.add(sc)
    db.flush()
    rows = {n: ErpBranchSession(tenant_id=t.id, branch=n, login_script_id=sc.id, enabled=True, max_tabs=6,
                                extra_branches=x) for n, x in (("Chennai", None), ("Mumbai", ["Tuticorin", "Cochin"]))}
    db.add_all(rows.values())
    db.commit()
    return t, sc, rows


def _keeper(monkeypatch, refuse=()):
    """A real keeper loop over a pretend ERP that remembers which branch it is on."""
    k = bsm._Keeper("m1", ())
    k.erp, k.logins = None, []

    def load():
        want = bsm._read(bsm._want_file("m1"))
        b = next((n for n in ("Mumbai", "Tuticorin", "Cochin") if bsm._same(n, want)), "Mumbai")
        return {"branch": b, "home": "Mumbai", "url": "", "steps": [], "values": {}, "probe": None, "has_ckpt": True}

    def do_login(plan):
        k.logins.append(plan["branch"])
        if plan["branch"] in refuse:
            return "the branch is not in the list"
        k.erp = plan["branch"]
        _save(plan["branch"])
        bsm._on_file("m1").write_text(plan["branch"])
        return None

    def _save(branch):
        import json
        bsm.session_file("m1").write_text(json.dumps({"saved_at": time.time(), "url": "u", "state": {"on": branch}}))
        return True

    monkeypatch.setattr(k, "_load", load)
    monkeypatch.setattr(k, "_login", do_login)
    monkeypatch.setattr(k, "_check", lambda plan: _save(plan["branch"]))
    real_wait = k.stop_event.wait
    monkeypatch.setattr(k.stop_event, "wait", lambda s=None: real_wait(min(s or 0.02, 0.02)))
    monkeypatch.setattr(bsm, "_set_status", lambda *a, **kw: None)
    return k


@pytest.fixture()
def fast(monkeypatch):
    real = time.sleep
    monkeypatch.setattr(bsm.time, "sleep", lambda s: real(min(s, 0.02)))


def _bs(branch):
    return {"id": "m1", "branch": branch, "max_tabs": 1, "shared": True}


def test_which_login_a_job_gets(db_session):
    _t, sc, rows = _world(db_session)
    got = lambda b: bsm.branch_for_job(db_session, sc, {"Destination": b})
    assert got("Chennai") == {"id": rows["Chennai"].id, "branch": "Chennai", "max_tabs": 6}
    assert got("TUTICORIN") == {"id": rows["Mumbai"].id, "branch": "Tuticorin", "max_tabs": 1, "shared": True}
    assert got("Mumbai")["shared"] and "missing" in got("Pune")


def test_a_branch_with_a_login_of_its_own_uses_that_one(db_session):
    t, sc, _rows = _world(db_session)
    own = ErpBranchSession(tenant_id=t.id, branch="Cochin", login_script_id=sc.id, enabled=True, max_tabs=2)
    db_session.add(own)
    db_session.commit()
    assert bsm.branch_for_job(db_session, sc, {"Destination": "Cochin"})["id"] == own.id


def test_jobs_run_one_at_a_time_each_on_its_own_branch(monkeypatch, fast):
    k = _keeper(monkeypatch)
    k.start()
    now, most, seen, guard = [0], [0], [], threading.Lock()

    def job(branch):
        def run(sess):
            with guard:
                now[0] += 1
                most[0] = max(most[0], now[0])
            time.sleep(0.02)
            seen.append((branch, sess["state"]["on"], k.erp))
            with guard:
                now[0] -= 1
            return {"status": "ok"}
        assert bsm.play_on_branch(_bs(branch), run)["status"] == "ok"

    ts = [threading.Thread(target=job, args=(b,)) for b in ("Mumbai", "Cochin", "Tuticorin", "Mumbai", "Cochin")]
    [t.start() for t in ts]
    [t.join(30) for t in ts]
    assert len(seen) == 5 and most[0] == 1
    assert all(b == s == e for b, s, e in seen)
    end = time.monotonic() + 5
    while time.monotonic() < end and bsm.live_state("m1", "Mumbai")[0] is None:
        time.sleep(0.02)
    assert bsm.live_state("m1", "Mumbai")[0] == {"on": "Mumbai"}, "idle: back on its own branch"
    k.stop()
    k.thread.join(5)


def test_a_branch_the_user_cannot_open_fails_that_job_only(monkeypatch, fast):
    k = _keeper(monkeypatch, refuse=("Cochin",))
    monkeypatch.setattr(bsm, "_status_note", lambda _id: "not in the list")
    real = bsm.wait_live
    monkeypatch.setattr(bsm, "wait_live", lambda i, timeout=1, branch=None: real(i, 1, branch))
    k.start()
    ran = []
    res = bsm.play_on_branch(_bs("Cochin"), lambda s: ran.append(s) or {"status": "ok"})
    assert res["status"] == "failed" and "Cochin" in res["reason"] and not ran
    assert bsm.play_on_branch(_bs("Mumbai"), lambda s: {"status": "ok", "on": s["state"]["on"]})["on"] == "Mumbai"
    k.stop()
    k.thread.join(5)


def test_a_job_never_starts_while_anything_else_is_on_the_login(monkeypatch, fast):
    with bsm.tab_slot("m1", 6), bsm.tab_slot("m1", 6):       # tabs 0 and 1
        assert bsm._whole_if_idle("m1") is None
        with bsm.tab_slot("m1", 1, wait_seconds=0.1, whole=True) as held:
            assert held is False
    with bsm.tab_slot("m1", 1, wait_seconds=0.1, whole=True) as held:
        assert held is True and bsm._whole_if_idle("m1") is None


def test_another_branch_is_never_handed_out_as_live():
    import json
    bsm.session_file("m1").write_text(json.dumps({"saved_at": time.time(), "url": "u", "state": {"x": 1}}))
    assert bsm.live_state("m1")[0] and bsm.live_state("m1", "Chennai")[0], "a login of one branch: as before"
    bsm._on_file("m1").write_text("Cochin")
    assert bsm.live_state("m1", "Cochin")[0] and bsm.live_state("m1", "Mumbai")[0] is None
    bsm.ask_branch("m1", "Tuticorin")
    assert bsm.live_state("m1", "Cochin")[0] is None and bsm.live_state("m1", "Tuticorin")[0] is None


def test_other_logins_still_run_side_by_side_and_write_no_new_files(folder, monkeypatch):
    monkeypatch.setattr(bsm, "wait_live", lambda _id: ({"s": 1}, "u"))
    both = threading.Barrier(2, timeout=5)
    out = []
    bs = {"id": "c1", "branch": "Chennai", "max_tabs": 6}
    ts = [threading.Thread(target=lambda: out.append(bsm.play_on_branch(bs, lambda s: both.wait() is not None and {"status": "ok"})))
          for _ in range(2)]
    [t.start() for t in ts]
    [t.join(10) for t in ts]
    assert [r["status"] for r in out] == ["ok", "ok"]
    assert not list(folder.glob("*.want")) and not list(folder.glob("*.on"))


def test_the_branch_must_be_picked_on_a_shared_login():
    script = SimpleNamespace(steps=STEPS, checkpoint_index=3, branch_field="Destination")
    row = SimpleNamespace(branch="Mumbai", username="u", password_encrypted=None)
    steps, values, _ = bsm.login_plan(script, row, "Cochin")
    assert values == {"Destination": "Cochin"} and not any(s.get("is_optional") for s in steps)
    steps, values, _ = bsm.login_plan(script, row)
    assert values == {"Destination": "Mumbai"} and steps[1]["is_optional"]


def test_the_screen_saves_them_and_refuses_a_clash(client, db_session):
    t, sc, rows = _world(db_session)
    make_user(db_session, role="super_admin", email="s@x.com")
    login(client, "s@x.com")
    url = f"/api/v1/erp-branch-sessions/{rows['Mumbai'].id}"
    r = client.patch(url, json={"extra_branches": [" Cochin ", "cochin", "Mumbai"]})
    assert r.status_code == 200 and r.json()["extra_branches"] == ["Cochin"]
    assert client.patch(url, json={"max_tabs": 4}).json()["extra_branches"] == ["Cochin"]
    assert client.patch(url, json={"extra_branches": ["Chennai"]}).status_code == 400
    assert client.get("/api/v1/erp-branch-sessions/names").json() == ["Chennai", "Cochin", "Mumbai"]
    assert client.patch(url, json={"extra_branches": []}).json()["extra_branches"] == []
