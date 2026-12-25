"""The spare read-only ERP login: Cargora's own ERP user that only looks (the ERP job register, the screen
explorer, Download Job Data). It never enters or saves a job.

Set in SaaS Admin > ERP Script Management > Spare login (system_settings.erp_spare_login, the password
encrypted). Until it is saved there, the server's LIVEIMPEX_EXPLORER_* settings are used, as before.

"Check": the website only writes "requested"; the ERP server (it has Chromium) logs in once, logs out and
writes the answer.
"""
from __future__ import annotations

import logging
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.core.config import get_settings

logger = logging.getLogger(__name__)

TICK_SECONDS = 10
STALE = timedelta(minutes=10)
BUSY = ("requested", "running")
NOT_SET = "The spare ERP login is not set: SaaS Admin > ERP Script Management > Spare login"
_started = False


class SpareSettings:
    """The app settings with the spare login that is in use now, under the same names
    (liveimpex_explorer_url / _user / _password / _branch). Everything else is passed on."""

    def __init__(self, base, saved: dict, password: str | None) -> None:
        self._base = base
        if saved:
            self.liveimpex_explorer_url = saved.get("url") or ""
            self.liveimpex_explorer_user = saved.get("user") or ""
            self.liveimpex_explorer_branch = saved.get("branch") or ""
            self.liveimpex_explorer_password = password or ""

    def __getattr__(self, name):
        return getattr(self._base, name)


@contextmanager
def _session(db):
    if db is not None:
        yield db
        return
    from app.db.session import SessionLocal

    own = SessionLocal()
    try:
        yield own
    finally:
        own.close()


def _columns(db):
    from app.models.system_setting import SystemSetting

    return db.query(SystemSetting.erp_spare_login, SystemSetting.erp_spare_login_password_encrypted).first()


def spare_settings(db=None) -> SpareSettings:
    """Read at every use, so a change on the screen counts from the next ERP visit, no restart."""
    from app.core.mail_crypto import decrypt_secret

    with _session(db) as s:
        got = _columns(s)
    saved, secret = (got[0] or {}, got[1]) if got else ({}, None)
    if not saved.get("user"):
        saved, secret = {}, None
    return SpareSettings(get_settings(), saved, decrypt_secret(secret) if secret else None)


def view(row) -> dict:
    """What the screen shows - never the password."""
    st = get_settings()
    saved = row.erp_spare_login or {}
    here = bool(saved.get("user"))
    return {
        "source": "saved" if here else "server" if st.liveimpex_explorer_user else "none",
        "url": saved.get("url", "") if here else st.liveimpex_explorer_url,
        "username": saved.get("user", "") if here else st.liveimpex_explorer_user,
        "branch": saved.get("branch", "") if here else st.liveimpex_explorer_branch,
        "has_password": bool(row.erp_spare_login_password_encrypted if here else st.liveimpex_explorer_password),
        "changed_by": saved.get("by", ""), "changed_at": saved.get("at"),
        "check": check_state(row),
        "reads_with": "branch" if saved.get("reads_with") == "branch" else "spare",
    }


def check_state(row) -> dict:
    got = dict(row.erp_spare_login_check or {})
    if got.get("status") in BUSY and datetime.now(timezone.utc) - datetime.fromisoformat(got["at"]) > STALE:
        got.update(status="failed", note="The check did not finish. Try again.")
    return got


def request_check(row) -> None:
    """Website side. The caller commits."""
    row.erp_spare_login_check = {"status": "requested", "at": datetime.now(timezone.utc).isoformat(), "note": ""}


def try_login(st) -> str:
    """Log in once with the spare login and log out. "" = it works, else a plain reason."""
    from playwright.sync_api import sync_playwright

    from app.core import erp_explorer as ex

    guard, state = ex.RequestGuard(), {"leaving": False}

    def _dialog(d) -> None:
        # OK only for this user's own old session (nobody else uses it) and our own sign out
        try:
            msg = d.message or ""
            ok = d.type == "confirm" and (ex.ALREADY_LOGGED_IN.search(msg) or (state["leaving"] and ex.SIGN_OUT_PROMPT.search(msg)))
            d.accept() if ok else d.dismiss()
        except Exception:  # noqa: BLE001
            pass

    # the same lock as every other use of this login: a check never cuts off a run that is going
    with ex._run_lock(Path(st.uploads_dir) / "erp_screen_map"), sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"])
        try:
            ctx = browser.new_context(viewport=ex.VIEWPORT, user_agent=ex.USER_AGENT, ignore_https_errors=True, accept_downloads=False)
            ctx.set_default_timeout(15_000)
            ctx.route("**/*", guard.handle)
            ctx.on("page", lambda p: p.on("dialog", _dialog))
            page = ctx.new_page()
            ok, why = ex.do_login(page, st.liveimpex_explorer_url, st.liveimpex_explorer_user, st.liveimpex_explorer_password,
                                  guard, branch=(st.liveimpex_explorer_branch or "").strip())
            if ok:
                state["leaving"] = True
                try:
                    ex.do_logout(ex.pick_home_page(ctx, page))
                except Exception:  # noqa: BLE001 - the login itself worked
                    logger.warning("spare login check: could not log out")
                return ""
            if why == "ALREADY_LOGGED_IN":
                return "The ERP says this user is already logged in somewhere else."
            if "authentication failed" in why.lower():
                return "The ERP refused the user ID or password."
            return f"The login did not work: {why}"[:300]
        finally:
            browser.close()


def tick(db, check=try_login) -> bool:
    """ERP server side: do a requested check."""
    from app.models.system_setting import SystemSetting

    row = db.query(SystemSetting).first()
    if row is None or check_state(row).get("status") != "requested":
        return False
    asked = row.erp_spare_login_check["at"]
    row.erp_spare_login_check = {**row.erp_spare_login_check, "status": "running"}
    db.commit()
    try:
        st = spare_settings(db)
        note = check(st) if st.liveimpex_explorer_url and st.liveimpex_explorer_user and st.liveimpex_explorer_password else NOT_SET
    except RuntimeError as exc:                  # the lock: a run is using this login now
        note = "This login is in use by another run now. Check again when it ends." if "already going" in str(exc) else str(exc)[:300]
    except Exception as exc:  # noqa: BLE001 - a plain reason on the screen, the type in the log
        logger.warning("spare login check: %s", type(exc).__name__)
        note = "The ERP could not be opened. Check the address and try again."
    db.refresh(row)
    if (row.erp_spare_login_check or {}).get("at") == asked:      # not changed again meanwhile
        row.erp_spare_login_check = {"status": "failed" if note else "ok", "at": datetime.now(timezone.utc).isoformat(), "note": note}
        db.commit()
    return True


def start() -> None:
    global _started
    if _started:
        return
    _started = True

    def loop() -> None:
        while True:
            time.sleep(TICK_SECONDS)
            try:
                with _session(None) as db:
                    tick(db)
            except Exception:  # noqa: BLE001 - the next tick tries again
                logger.exception("spare login check")

    threading.Thread(target=loop, daemon=True, name="spare-login-check").start()
