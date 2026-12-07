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

SCREENS = ("Import Job", "Tracking", "ICEGATE Communicator")
# ICEGATE Communicator's address ends in "New" (ICEGATECommunicationNew.aspx), which the standard guard blocks
# (an address with "new" could create a job). Its Search / filter posts - and only those, judged by the guard's
# own postback check of what was pressed - are let through for this one address.
SEARCH_ONLY_PAGES = ("/modules/customclearing/icegatecommunicationnew.aspx",)
MENU_PATH = {"Tracking": ("Custom Clearing", "Import"), "Import Job": ("Custom Clearing", "Import")}
# Filters set before Search, per screen: ICEGATE Communicator opens on ONE of the customer's ICEGATE IDs (4S: the
# air one); the blank first option = every ID (sea and air).
SELECTS = {"ICEGATE Communicator": {"ddlIceGateId": "-1"}}
# Import > Tracking is a stage diagram: a stage box opens the jobs at that stage
THEN_CLICK = {"Tracking": "Assessment"}
MODULE = "Customs - IMP"


def _guard_class():
    from dataclasses import dataclass
    from urllib.parse import urlparse

    from app.core import erp_explorer as ex

    @dataclass
    class ListGuard(ex.RequestGuard):
        def handle(self, route) -> None:
            req = route.request
            if req.method.upper() == "POST" and self.logged_in and \
                    urlparse(req.url).path.lower() in SEARCH_ONLY_PAGES:
                try:
                    body = req.post_data or ""
                except Exception:  # noqa: BLE001
                    body = ""
                ok, why = ex.postback_verdict(body)
                trigger = (dict(__import__("urllib.parse").parse.parse_qsl(body, keep_blank_values=True))
                           .get("__EVENTTARGET", "") if body else "")
                if ok and (not trigger or any(w in trigger.lower() for w in ("search", "filter", "page", "showall", "show_all", "lnkall", "grid", "listmode"))
                           or "btnsearch" in body.lower()):
                    if len(self.posts) < 300:
                        self.posts.append({"method": "POST", "url": ex._short_url(req.url), "allowed": True,
                                           "why": "ICEGATE Communicator search (read only)"})
                    route.continue_()
                    return
                if len(self.posts) < 300:                  # what was refused here, to see its trigger
                    self.posts.append({"method": "POST", "url": ex._short_url(req.url), "allowed": False,
                                       "why": f"ICEGATE Communicator refused: trigger={trigger!r} verdict={why!r}",
                                       "fields": sorted({k for k, _ in __import__("urllib.parse").parse.parse_qsl(body)
                                                         if not k.startswith("__")})[:40]})
            super().handle(route)

    return ListGuard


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


# The list's "From Date" filter box: the first visible text box holding today's date (dd-Mon-yyyy) - a filter,
# like the register pull's date range; nothing in a job. Live IMPEX's date box is a calendar control: what the
# server reads is its hidden <id>_hdnDate ("2026,12,8,1,56,8" = year, month, day, hour, minute, second), so
# that is set too, and the control told (its handler object, named in the box's "handler" attribute).
FROM_DATE_JS = r"""
([v, y, m, d]) => { const today = new Date().toLocaleDateString('en-GB', {day: '2-digit', month: 'short', year: 'numeric'}).replace(/ /g, '-');
  const box = [...document.querySelectorAll('input[type=text], input:not([type])')]
    .find(e => e.offsetParent !== null && e.value && e.value.toLowerCase() === today.toLowerCase());
  if (!box) return '';
  box.removeAttribute('readonly'); box.value = v;
  const hdn = document.getElementById(box.id + '_hdnDate');
  if (hdn) hdn.value = `${y},${m},${d},0,0,0`;
  const h = window[box.getAttribute('handler') || ''];
  let told = '';
  if (h) { for (const f of ['SetDate', 'setDate', 'SetValue', 'setValue', 'set_Date']) {
             if (typeof h[f] === 'function') { try { h[f](new Date(y, m - 1, d)); told = f; break; } catch (x) {} } } }
  if (hdn) hdn.value = `${y},${m},${d},0,0,0`;
  if (box.value !== v) box.value = v;
  box.dispatchEvent(new Event('change', {bubbles: true})); box.dispatchEvent(new Event('blur', {bubbles: true}));
  return (box.id || 'set') + (hdn ? '+hdn' : '') + (told ? '+' + told : ''); }
"""


def _set_from_date(page, days: int) -> str:
    from datetime import date, timedelta

    when = date.today() - timedelta(days=days)
    for pg in page.context.pages:
        for fr in pg.frames:
            try:
                got = fr.evaluate(FROM_DATE_JS, [when.strftime("%d-%b-%Y"), when.year, when.month, when.day])
                if got:
                    return f"{got}={when.isoformat()}"
            except Exception:  # noqa: BLE001
                continue
    return ""


def _visible_text(page, text: str) -> bool:
    for pg in page.context.pages:
        for fr in pg.frames:
            try:
                loc = fr.get_by_text(text, exact=True)
                if any(loc.nth(i).is_visible() for i in range(min(loc.count(), 5))):
                    return True
            except Exception:  # noqa: BLE001
                continue
    return False


# Ready = the list shows a row (a cell with a date) or its page counter ("Page"), and no spinner (a visible
# "Loading..." text or loading image) is left.
READY_JS = r"""() => {
  const vis = e => e.offsetParent !== null;
  const spinner = [...document.querySelectorAll('img, div, span')].some(e => vis(e) && (
      (e.tagName === 'IMG' && /load|progress/i.test(e.getAttribute('src') || '')) ||
      (e.children.length === 0 && /^\s*Loading\.*\s*$/i.test(e.innerText || ''))));
  const rows = [...document.querySelectorAll('td')].some(e => vis(e) && /\d{2}[-.][A-Za-z]{3}[-.]\d{4}/.test(e.innerText || ''));
  const pager = [...document.querySelectorAll('span, td, div')].some(e => vis(e) && e.children.length === 0
      && /^\s*Page\s*$/.test(e.innerText || ''));
  return {spinner, ready: rows || pager, count: document.querySelectorAll('tr').length}; }"""


def _wait_loaded(page, max_s: int = 60) -> float:
    """Waits until the list is ready (READY_JS) AND its number of rows has stopped changing (the old list stays
    on screen while the new one loads) - in any frame of any window; seconds waited."""
    t0 = time.time()
    page.wait_for_timeout(2000)
    last, same = -1, 0
    while time.time() - t0 < max_s:
        spinner = ready = False
        count = 0
        for pg in page.context.pages:
            for fr in pg.frames:
                try:
                    got = fr.evaluate(READY_JS) or {}
                except Exception:  # noqa: BLE001
                    continue
                spinner, ready = spinner or got.get("spinner"), ready or got.get("ready")
                count += got.get("count") or 0
        same = same + 1 if count == last else 0
        last = count
        if ready and not spinner and same >= 2:
            break
        page.wait_for_timeout(2000)
    return round(time.time() - t0, 1)


def _set_selects(page, wanted: dict) -> dict:
    """A filter drop-down to the given option value (filters only - a read)."""
    done = {}
    for sel_id, value in wanted.items():
        for pg in page.context.pages:
            for fr in pg.frames:
                try:
                    loc = fr.locator(f"select#{sel_id}")
                    if loc.count() and loc.first.is_visible():
                        loc.first.select_option(value=value, timeout=5000)
                        done[sel_id] = value
                        break
                except Exception:  # noqa: BLE001
                    continue
            if sel_id in done:
                break
        page.wait_for_timeout(1500)                 # a drop-down may post back to refresh the screen
    return done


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


def _show_all(page) -> bool:
    """The list's own "Show: All" link at its foot (every row on one page - a read)."""
    for pg in page.context.pages:
        for fr in pg.frames:
            try:
                loc = fr.locator("a", has_text=re.compile(r"^\s*All\s*$"))
                for i in range(min(loc.count(), 5)):
                    if loc.nth(i).is_visible():
                        loc.nth(i).click(timeout=5000)
                        return True
            except Exception:  # noqa: BLE001
                continue
    return False


def look_lists(screens=SCREENS, *, branch: str = "Chennai", end_other_session: bool = False,
               from_days: int = 4, show_all: bool = False, headless: bool = True) -> dict:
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
    guard = _guard_class()()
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
                    for parent in MENU_PATH.get(name, ()):
                        if not _visible_text(page, name):     # open the menu above it only while it is shut
                            _click_menu(page, parent)
                            page.wait_for_timeout(1200)
                    got["clicked"] = _click_menu(page, name)
                    page.wait_for_timeout(4000)
                    if got["clicked"]:
                        if SELECTS.get(name):
                            got["selects"] = _set_selects(page, SELECTS[name])
                            _wait_loaded(page, 20)
                        if from_days:
                            got["from_date"] = _set_from_date(page, from_days)
                        got["searched"] = _press_search(page)
                        got["waited"] = _wait_loaded(page) if got["searched"] else 0
                        if show_all and got["searched"]:
                            got["show_all"] = _show_all(page)
                            if got["show_all"]:
                                got["waited"] += _wait_loaded(page)
                        if THEN_CLICK.get(name):
                            got["then"] = {THEN_CLICK[name]: _click_menu(page, THEN_CLICK[name])}
                            got["waited_then"] = _wait_loaded(page)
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
                report["allowed_searches"] = [p for p in guard.posts if p.get("why", "").startswith("ICEGATE")][:10]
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
