"""The spare read-only ERP login set on the screen (app/core/spare_login.py)."""
import threading
from http.server import ThreadingHTTPServer

import pytest

from app.core import erp_explorer as ex, erp_learning_queue as lq, spare_login as sl
from app.core.config import get_settings
from app.core.mail_crypto import decrypt_secret
from app.core.system_settings import get_system_settings
from app.models.erp_branch_session import ErpBranchSession
from app.models.erp_script import ErpScript
from tests.conftest import login, make_tenant, make_user

URL = "https://erp.example/Login"


@pytest.fixture(autouse=True)
def server_login(monkeypatch):
    st = get_settings()
    for k, v in (("url", "https://old.example/Login"), ("user", "olduser"), ("password", "oldpw"), ("branch", "Mumbai")):
        monkeypatch.setattr(st, f"liveimpex_explorer_{k}", v)


@pytest.fixture()
def admin(client, db_session):
    u = make_user(db_session, role="super_admin", full_name="Admin A")
    assert login(client, u.email).status_code == 200
    return client


def put(c, **k):
    return c.put("/api/v1/erp-spare-login", json={"url": URL, "username": "spare1", "password": "pw-1", "branch": "Chennai", **k})


def test_until_saved_the_servers_login_is_used(admin, db_session):
    got = admin.get("/api/v1/erp-spare-login").json()
    assert (got["source"], got["username"], got["has_password"]) == ("server", "olduser", True) and "oldpw" not in str(got)
    assert sl.spare_settings(db_session).liveimpex_explorer_password == "oldpw"


def test_saved_login_is_used_everywhere_and_never_shown(admin, db_session):
    r = put(admin)
    assert r.status_code == 200 and "pw-1" not in r.text
    assert r.json()["source"] == "saved" and r.json()["changed_by"] == "Admin A" and r.json()["check"]["status"] == "requested"
    row = get_system_settings(db_session)
    db_session.refresh(row)
    assert row.erp_spare_login_password_encrypted != "pw-1" and decrypt_secret(row.erp_spare_login_password_encrypted) == "pw-1"
    st = sl.spare_settings(db_session)
    assert (st.liveimpex_explorer_url, st.liveimpex_explorer_user, st.liveimpex_explorer_password, st.liveimpex_explorer_branch) \
        == (URL, "spare1", "pw-1", "Chennai")
    assert st.uploads_dir == get_settings().uploads_dir                # everything else is the app's own setting
    lane = lq._lane_config(db_session)[0]
    assert (lane["user"], lane["password"], lane["branch"]) == ("spare1", "pw-1", "CHENNAI")


def test_blank_password_keeps_it_only_for_the_same_address_and_user(admin, db_session):
    assert put(admin, password="").status_code == 400                  # nothing saved here yet
    put(admin)
    assert put(admin, password="", branch="").status_code == 200
    assert sl.spare_settings(db_session).liveimpex_explorer_password == "pw-1"
    assert put(admin, password="", username="spare2").status_code == 400
    assert put(admin, password="", url="https://elsewhere.example/Login").status_code == 400   # never sent to another site


def test_a_branch_login_and_a_bad_address_are_refused(admin, db_session):
    t = make_tenant(db_session)
    db_session.add(ErpBranchSession(tenant_id=t.id, branch="Chennai", login_script_id="x", username="MAAUSER"))
    db_session.commit()
    r = put(admin, username="maauser")
    assert r.status_code == 400 and "Chennai branch login" in r.json()["detail"]
    assert put(admin, url="erp.example").status_code == 400


def test_nothing_set_starts_with_the_branch_logins_address(admin, db_session, monkeypatch):
    monkeypatch.setattr(get_settings(), "liveimpex_explorer_user", "")
    t = make_tenant(db_session)
    sc = ErpScript(tenant_id=t.id, name="S", url=URL)
    db_session.add(sc)
    db_session.flush()
    db_session.add(ErpBranchSession(tenant_id=t.id, branch="Chennai", login_script_id=sc.id))
    db_session.commit()
    got = admin.get("/api/v1/erp-spare-login").json()
    assert (got["source"], got["url"]) == ("none", URL)
    assert admin.post("/api/v1/erp-spare-login/check").status_code == 400


def test_only_the_saas_admin(client, db_session):
    t = make_tenant(db_session)
    u = make_user(db_session, role="tenant_admin", tenant=t)
    assert login(client, u.email).status_code == 200
    assert client.get("/api/v1/erp-spare-login").status_code == 403
    assert put(client).status_code == 403 and client.post("/api/v1/erp-spare-login/check").status_code == 403


def test_check_writes_the_answer(admin, db_session):
    def state():
        db_session.expire_all()
        return admin.get("/api/v1/erp-spare-login").json()["check"]
    put(admin)
    assert sl.tick(db_session, check=lambda st: "" if st.liveimpex_explorer_password == "pw-1" else "wrong login")
    assert state()["status"] == "ok" and sl.tick(db_session, check=lambda _st: 1 / 0) is False    # asked once, done once
    admin.post("/api/v1/erp-spare-login/check")
    sl.tick(db_session, check=lambda _st: "The ERP refused the user ID or password.")
    assert (state()["status"], state()["note"]) == ("failed", "The ERP refused the user ID or password.")

    def locked(_st):
        raise RuntimeError("Another explorer run is already going - try again when it ends")
    admin.post("/api/v1/erp-spare-login/check")
    sl.tick(db_session, check=locked)
    assert "in use by another run" in state()["note"]


def test_try_login_on_a_fake_erp(monkeypatch, tmp_path):
    pw = pytest.importorskip("playwright.sync_api")
    try:
        with pw.sync_playwright() as p:
            p.chromium.launch().close()
    except Exception:  # noqa: BLE001
        pytest.skip("Chromium is not installed")
    from tests.test_erp_explorer import _Erp

    _Erp.hits, _Erp.bodies = [], []
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Erp)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    st = get_settings()
    monkeypatch.setattr(st, "uploads_dir", str(tmp_path))
    for k, v in (("url", f"http://127.0.0.1:{srv.server_address[1]}/Login"), ("user", "explorer"), ("password", "pw"), ("branch", "")):
        monkeypatch.setattr(st, f"liveimpex_explorer_{k}", v)
    try:
        assert sl.try_login(st) == ""
        assert ("GET", "/Logout") in _Erp.hits and not [p for _m, p in _Erp.hits if "Save" in p]
        monkeypatch.setattr(ex, "do_login", lambda *a, **k: (False, "Still on the login page (Authentication Failed)"))
        assert sl.try_login(st) == "The ERP refused the user ID or password."
    finally:
        srv.shutdown()
