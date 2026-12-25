"""Sales > Onboarding: read the branch list from the new customer's own ERP. READ ONLY, any web ERP.

Live IMPEX, eRoyal and others show a branch drop-down when a user logs in (or on the first screen after
it), holding exactly the branches that user may work in. This logs in with the login saved on the
onboarding - never the robot's, never another customer's - copies that list and logs out. It uses the
ERP explorer's login steps and request guard (app/core/erp_explorer.py), so nothing can be saved, and
it stops when the ERP says the user is already logged in somewhere.

The website only writes "requested" on the row. The ERP server, the one with Chromium, does the read.
"""
from __future__ import annotations

import logging
import re
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

logger = logging.getLogger(__name__)

TICK_SECONDS = 10
STALE = timedelta(minutes=10)                    # a read cut off by a restart
BUSY = ("requested", "running")
_PLACEHOLDER = re.compile(r"^[\s\-–.]*(select|choose|please|all)\b.*|^[\s\-–.]*$", re.I)
_started = False

# A drop-down named like a branch, on the first screen after login (label, id, name or title).
FIND_BRANCHES_JS = r"""
() => {
  for (const s of document.querySelectorAll('select')) {
    const r = s.getBoundingClientRect();
    if (r.width < 1 || r.height < 1) continue;
    const l = s.id ? document.querySelector(`label[for="${CSS.escape(s.id)}"]`) : null;
    const td = s.closest('td'), left = td && td.previousElementSibling ? td.previousElementSibling.innerText : '';
    const words = [s.id, s.name, s.title, s.getAttribute('aria-label'), l && l.innerText, left].join(' ');
    if (/branch|location/i.test(words)) return [...s.options].map(o => o.text);
  }
  return [];
}
"""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def clean(names) -> list[str]:
    """One spelling each, in the ERP's order, without "-- Select --"."""
    out: dict[str, str] = {}
    for n in names or []:
        n = " ".join(str(n or "").split())[:100]
        if not _PLACEHOLDER.match(n):
            out.setdefault(n.casefold(), n)
    return list(out.values())[:200]


def read_branches(url: str, user: str, password: str, *, headless: bool = True) -> list[str]:
    """Log in, copy the branch list, log out. Raises RuntimeError with a reason for people."""
    from playwright.sync_api import sync_playwright

    from app.core import erp_explorer as ex
    from app.core.config import get_settings

    guard, report, state = ex.RequestGuard(), {}, {"leaving": False}

    def _dialog(d) -> None:
        # OK only for our own sign out; every other question (another session ...) is answered Cancel
        try:
            leave = state["leaving"] and d.type == "confirm" and ex.SIGN_OUT_PROMPT.search(d.message or "")
            report.setdefault("dialogs_dismissed", []).append((d.message or "")[:200])
            d.accept() if leave else d.dismiss()
        except Exception:  # noqa: BLE001
            pass

    # its own lock folder: this login is nobody else's, so a learning run may go on beside it
    with ex._run_lock(Path(get_settings().uploads_dir) / "sales_onboarding"), sync_playwright() as pw:
        browser = pw.chromium.launch(headless=headless, args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"])
        try:
            ctx = browser.new_context(viewport=ex.VIEWPORT, user_agent=ex.USER_AGENT, ignore_https_errors=False, accept_downloads=False)
            ctx.set_default_timeout(15_000)
            ctx.route("**/*", guard.handle)
            ctx.on("page", lambda p: p.on("dialog", _dialog))
            page = ctx.new_page()
            ok, why = ex.do_login(page, url, user, password, guard, report=report)
            found = clean((report.get("branch_step") or {}).get("options"))
            if ok:
                page = ex.pick_home_page(ctx, page)
                for fr in page.frames if not found else ():
                    try:
                        found = clean(fr.evaluate(FIND_BRANCHES_JS))
                    except Exception:  # noqa: BLE001 - a closed or foreign frame
                        continue
                    if found:
                        break
                state["leaving"] = True
                try:
                    ex.do_logout(page)
                except Exception:  # noqa: BLE001
                    pass
            if found:
                return found
            if why == "ALREADY_LOGGED_IN":
                raise RuntimeError("The ERP says this user is already logged in. Ask that person to log out, then read again.")
            raise RuntimeError("Logged in, but no branch list was found. Type the branches." if ok
                               else "The ERP login did not work. Check the address, user ID and password.")
        finally:
            browser.close()


def request(row) -> None:
    """Website side. The caller commits."""
    row.branch_read = {"status": "requested", "at": _now().isoformat(), "note": ""}


def status_of(row) -> dict:
    """The last read as the page shows it; one that never came back counts as failed."""
    got = dict(row.branch_read or {})
    if got.get("status") in BUSY and _now() - datetime.fromisoformat(got["at"]) > STALE:
        got.update(status="failed", note="The read did not finish. Try again.")
    return got


def tick(db, read=read_branches) -> int:
    """ERP server side: do every requested read. Returns how many."""
    from app.core import sales_onboarding as onb
    from app.core.mail_crypto import decrypt_secret
    from app.core.sales_onboarding_load import put_branches
    from app.models.sales_onboarding import SalesOnboarding

    done = 0
    for (oid, got) in db.query(SalesOnboarding.id, SalesOnboarding.branch_read).all():
        if (got or {}).get("status") != "requested":
            continue
        row = db.get(SalesOnboarding, oid)
        if status_of(row)["status"] != "requested":
            continue
        done += 1
        asked = row.branch_read["at"]
        row.branch_read = {**row.branch_read, "status": "running"}
        login = (row.erp_url, row.erp_username, row.erp_password_encrypted)
        db.commit()
        names, note = [], ""
        try:
            if not all(login) or row.nda_signed_on is None:
                raise RuntimeError("Save the ERP login first.")
            names = read(login[0], login[1], decrypt_secret(login[2]))
        except RuntimeError as exc:
            note = str(exc)[:300]
        except Exception as exc:  # noqa: BLE001 - the page shows a plain reason; the type goes to the log
            logger.warning("onboarding branch read %s: %s", oid, type(exc).__name__)
            note = "The ERP could not be opened. Check the address and try again."
        db.refresh(row)
        if (row.branch_read or {}).get("at") != asked:
            continue                             # asked again, or typed by hand, meanwhile
        row.branch_read = {"status": "done" if names else "failed", "at": _now().isoformat(), "note": note}
        if names:
            put_branches(db, row, names)
            onb.run(db, row)
        db.commit()
    return done


def start() -> None:
    global _started
    if _started:
        return
    _started = True

    def loop() -> None:
        from app.db.session import SessionLocal

        while True:
            time.sleep(TICK_SECONDS)
            db = SessionLocal()
            try:
                tick(db)
            except Exception:  # noqa: BLE001 - the next tick tries again
                logger.exception("onboarding branch read")
            finally:
                db.close()

    threading.Thread(target=loop, daemon=True, name="onboarding-erp").start()
