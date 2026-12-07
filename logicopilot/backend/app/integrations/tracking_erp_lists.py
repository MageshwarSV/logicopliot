"""Container Tracking T12 (BE status from Live IMPEX): LOOK at the list screens that show many jobs at once.

Opening a job locks it in Live IMPEX, so the BE status reader should read list screens instead. This look
opens, from the Customs - IMP menu, each given screen (default: ICEGATE Communicator, Import > Tracking,
Import Job), presses only its Search (allowed by the standard request guard, like every filter / Search /
Refresh post), and keeps a screenshot + the text of its visible lists. It never opens a job, never types,
never saves. Spare read-only login only - never a branch login, so ERP submissions are never touched - and
the same one-run-at-a-time lock as the learning run. CLI: `python -m app.cli tracking-erp-lists`.
"""
from __future__ import annotations

import re
import time
from datetime import datetime, timezone
from pathlib import Path

SCREENS = ("ICEGATE Communicator", "Tracking", "Import Job")
MODULE = "Customs - IMP"


def _click_menu(page, text: str) -> bool:
    """A real click on the visible menu entry titled / reading `text` (Live IMPEX's left menu)."""
    for pg in page.context.pages:
        for fr in pg.frames:
            for loc in (fr.locator(f'span[title="{text}"]'), fr.locator(f'[title="{text}"]'),
                        fr.get_by_text(text, exact=True)):
                try:
                    for i in range(min(loc.count(), 5)):
                        if loc.nth(i).is_visible():
                            loc.nth(i).click(timeout=5000)
                            return True
                except Exception:  # noqa: BLE001 - a frame that went away
                    continue
    return False


def _press_search(page) -> bool:
    """The list's own Search button (a filter post - read only)."""
    for pg in page.context.pages:
        for fr in pg.frames:
            try:
                loc = fr.locator("input[type=button][value='Search'], input[type=submit][value='Search'], "
                                 "button:has-text('Search')")
                for i in range(min(loc.count(), 3)):
                    if loc.nth(i).is_visible():
                        loc.nth(i).click(timeout=5000)
                        return True
            except Exception:  # noqa: BLE001
                continue
    return False


def _tables(page) -> list:
    from app.integrations.tracking_erp_look import TABLES_JS

    out = []
    for pg in page.context.pages:
        for fr in pg.frames:
            try:
                out += fr.evaluate(TABLES_JS) or []
            except Exception:  # noqa: BLE001
                continue
    return out


def look_lists(screens=SCREENS, *, branch: str = "Chennai", end_other_session: bool = False,
               headless: bool = True) -> dict:
    from playwright.sync_api import sync_playwright

    from app.core import erp_explorer as ex
    from app.core.config import get_settings

    st = get_settings()
    if not (st.liveimpex_explorer_url and st.liveimpex_explorer_user and st.liveimpex_explorer_password):
        raise RuntimeError("LIVEIMPEX_EXPLORER_URL / _USER / _PASSWORD are not all set in .env")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    folder = Path(st.uploads_dir) / "erp_learning" / "lists" / stamp
    folder.mkdir(parents=True, exist_ok=True)
    report: dict = {"folder": str(folder), "login": "", "dialogs": [], "screens": []}
    guard = ex.RequestGuard()
    with ex._run_lock(Path(st.uploads_dir) / "erp_screen_map"):      # never beside a learning / explorer run
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=headless, args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"])
            ctx = browser.new_context(viewport=ex.VIEWPORT, user_agent=ex.USER_AGENT, ignore_https_errors=True,
                                      accept_downloads=False)
            ctx.set_default_timeout(15_000)
            ctx.route("**/*", guard.handle)
            state = {"logged_in": False, "signing_out": False, "ended": False}

            def _dialog(d) -> None:
                # OK only for: the spare user's own old session at login (when asked to end it) and our own
                # sign out. Every other question is answered Cancel.
                msg = d.message or ""
                accept = (d.type == "confirm" and ((state["signing_out"] and ex.SIGN_OUT_PROMPT.search(msg)) or
                          (end_other_session and not state["logged_in"] and not state["ended"]
                           and ex.ALREADY_LOGGED_IN.search(msg))))
                if accept and ex.ALREADY_LOGGED_IN.search(msg):
                    state["ended"] = True
                report["dialogs"].append({"message": msg[:200], "answer": "ok" if accept else "cancel"})
                try:
                    d.accept() if accept else d.dismiss()
                except Exception:  # noqa: BLE001
                    pass

            ctx.on("page", lambda p: p.on("dialog", _dialog))
            page = ctx.new_page()
            page.on("dialog", _dialog)
            try:
                ok, why = ex.do_login(page, st.liveimpex_explorer_url, st.liveimpex_explorer_user,
                                      st.liveimpex_explorer_password, guard, branch=branch, report=report)
                report["login"] = "ok" if ok else why
                if not ok:
                    raise RuntimeError(f"Login failed: {why}")
                state["logged_in"] = True
                page = ex.pick_home_page(ctx, page)
                mod = ex.open_module(page, ctx, ex.capture_page(page), MODULE)
                report["module"] = {k: mod.get(k) for k in ("clicked", "error")}
                if mod.get("page") is not None:
                    page = mod["page"]
                for name in screens:
                    got: dict = {"screen": name}
                    report["screens"].append(got)
                    t0 = time.time()
                    got["clicked"] = _click_menu(page, name)
                    page.wait_for_timeout(4000)
                    if got["clicked"]:
                        got["searched"] = _press_search(page)
                        page.wait_for_timeout(8000 if got["searched"] else 1000)
                    got["windows"] = len(ctx.pages)
                    safe = re.sub(r"[^A-Za-z0-9]+", "_", name)
                    shots = []
                    for i, pg in enumerate(ctx.pages):
                        shot = folder / f"{safe}-w{i + 1}.png"
                        try:
                            pg.screenshot(path=str(shot), full_page=True)
                            shots.append(str(shot))
                        except Exception:  # noqa: BLE001
                            pass
                    got["screenshots"] = shots
                    got["tables"] = _tables(page)
                    got["seconds"] = round(time.time() - t0, 1)
            except Exception as exc:  # noqa: BLE001
                report["error"] = f"{type(exc).__name__}: {str(exc)[:300]}"
            finally:
                report["blocked"] = guard.blocked[:30]
                try:
                    if guard.logged_in:
                        state["signing_out"] = True
                        report["logged_out"] = ex.do_logout(page)
                        page.wait_for_timeout(2000)
                except Exception:  # noqa: BLE001
                    pass
                try:
                    ctx.close()
                    browser.close()
                except Exception:  # noqa: BLE001
                    pass
    return report
