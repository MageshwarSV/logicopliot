"""ERP Screen Map explorer - step 2a "first look" (2026-12-03). READ-ONLY.

Logs in to the customer's ERP with the explorer's OWN user (settings liveimpex_explorer_*, set in
the server's .env; never the robot's login), records the first screen after login (its menus,
fields, buttons, tabs, tables - labels and dropdown options only, never field values), takes a
screenshot, logs out and saves the result to the ERP Screen Map (app/core/erp_screen_map.py).

A standalone program: it does not use or change the ERP robot (app/core/browser.py, ERP scripts).

Safety, in layers:
  1. It clicks nothing except the login button and, at the end, a visible Log out / Sign out.
  2. A network guard (RequestGuard) aborts every PUT / PATCH / DELETE request, and every request
     whose address carries a word like save, update, delete, insert, submit, upload, send, sign,
     approve, generate, create, cancel ... Each blocked request is reported.
  3. Every browser dialog (alert / confirm / prompt) is dismissed (Cancel), never accepted.
  4. If the ERP says the user is already logged in elsewhere, it STOPS without pressing
     "continue" - pressing it could log out a person or the robot. Only with --end-other-session
     (a person confirmed nobody else uses this login) does it press OK on that prompt, once.
  5. One run at a time (a lock file); a time limit on the whole run.

Step 2b (walking the Air Import menus) is built after this first look shows the real menu layout.

Run on the server:  ./venv/bin/python -m app.cli erp-explore-first-look [--map-id ID]
"""
from __future__ import annotations

import fcntl
import json
import logging
import re
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from sqlalchemy.orm import Session

from app.core import erp_screen_map as esm
from app.core.config import get_settings
from app.models.erp_screen_map import ErpMapElement, ErpMapLink, ErpMapRun, ErpMapScreen, ErpScreenMap

logger = logging.getLogger(__name__)

RUN_TIME_LIMIT_S = 180
LOGIN_WAIT_MS = 30_000
VIEWPORT = {"width": 1366, "height": 850}
USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")

# Words in a request address that mean "this could change data". Matched against the address split
# into words (camelCase and punctuation), so GetJobList passes and SaveJob / UpdateIGM are blocked.
BLOCKED_REQUEST_WORDS = {
    "save", "saved", "submit", "delete", "del", "remove", "insert", "update", "upd", "upload",
    "sign", "signing", "send", "mail", "email", "approve", "reject", "generate", "create", "add",
    "cancel", "lock", "unlock", "transmit", "file", "filing", "amend", "modify", "assign", "release",
    "finalise", "finalize", "pay", "payment", "merge", "split", "restore", "archive", "sync",
    "transfer", "register", "write", "put", "patch", "copy", "duplicate", "attach", "post", "posting",
    "import", "fetch", "close", "edit", "change", "set", "reset", "clear", "new",
}
# A GET only loads a page, script or picture; it is blocked only for these clearly dangerous words.
BLOCKED_GET_WORDS = {
    "save", "submit", "delete", "del", "remove", "insert", "update", "upload", "sign", "send",
    "approve", "reject", "generate", "create", "cancel", "transmit", "filing",
}
# Pictures, styles, scripts and fonts never change data (a toolbar's Save_24.gif is only a picture).
STATIC_FILE = re.compile(r"\.(gif|png|jpe?g|svg|ico|webp|bmp|css|js|map|woff2?|ttf|eot)$", re.I)
# Paths the login itself needs (checked only before login has finished).
LOGIN_WORDS = {"login", "logon", "signin", "authenticate", "auth", "token", "session", "attest", "captcha", "verify"}

ALREADY_LOGGED_IN = re.compile(
    r"already\s+(logged|login|signed)|another\s+(session|device|location|machine)|active\s+session|"
    r"logged\s+in\s+(from|on|at)\s+(another|other)|session\s+(is\s+)?already|concurrent\s+(session|login)",
    re.I)
SIGN_OUT_PROMPT = re.compile(r"\b(sign|log)\s*-?\s*(out|off)\b|\blogout\b", re.I)
LOGOUT_TEXT = re.compile(r"^\s*(log\s*-?\s*out|sign\s*-?\s*out|logoff|log\s*off)\s*$", re.I)


# A path folder named only like a module ("/Modules/CustomClearing/Import/ImpDocList.aspx") is where a
# screen lives, not an action: such a folder is left out of the words a request is judged by.
MODULE_FOLDERS = {"import", "export", "imports", "exports"}


def url_words(url: str) -> set[str]:
    """The words of a request's path and query: 'Job/SaveJobDetails?mode=1' -> job, save, details, mode.
    A folder named only Import / Export is left out (see MODULE_FOLDERS)."""
    p = urlparse(url)
    path = "/".join(seg for seg in p.path.split("/") if seg.lower() not in MODULE_FOLDERS)
    text = f"{path} {p.query}"
    text = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", text)
    text = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1 \2", text)
    return {w for w in re.split(r"[^a-z]+", text.lower()) if w}


def request_verdict(method: str, url: str, logged_in: bool) -> tuple[bool, str]:
    """(allowed, reason). PUT / PATCH / DELETE never. GET / HEAD unless the address carries a
    clearly dangerous word (BLOCKED_GET_WORDS). POST and anything else only when the address carries
    none of the strict list (BLOCKED_REQUEST_WORDS) - strict on purpose for the first look; the
    report lists every blocked request so the list can be tuned on evidence."""
    method = (method or "GET").upper()
    if method in ("PUT", "PATCH", "DELETE"):
        return False, f"{method} is never sent"
    if method in ("GET", "HEAD") and STATIC_FILE.search(urlparse(url).path):
        return True, "static file"
    words = url_words(url)
    if {"sign", "out"} <= words or {"log", "out"} <= words or words & {"logout", "logoff", "signout"}:
        return True, "sign out"                       # ending the explorer's own session changes no data
    if not logged_in and words & LOGIN_WORDS:
        return True, "login"
    hit = sorted(words & (BLOCKED_GET_WORDS if method in ("GET", "HEAD") else BLOCKED_REQUEST_WORDS))
    if hit:
        return False, "address has " + ", ".join(hit)
    return True, ""


# Words that, as the button / event named inside a form post, mean "this would change data".
BLOCKED_POSTBACK_WORDS = {
    "save", "update", "delete", "del", "remove", "insert", "submit", "modify", "edit", "approve",
    "reject", "sign", "send", "mail", "generate", "upload", "file", "filing", "post", "cancel", "new",
    "add", "create", "lock", "close", "finalise", "finalize", "transmit", "amend", "copy", "fetch",
}
_BUTTONISH = re.compile(r"(btn|button|cmd|lnk|link|imgbtn|ibtn|action|event)", re.I)


_HIDDEN_FIELD = re.compile(r"^(hdn|hid|hf|hidden)", re.I)
_FILTER_CONTROL = re.compile(r"^(ddl|txt|dt|chk|cb|cbo|cmb|rb|rdo|lst)", re.I)
SAFE_TRIGGER_WORDS = {"search", "refresh", "find", "view", "show", "go", "filter", "clear", "reset",
                      "next", "previous", "prev", "page", "first", "last", "sort"}


def postback_verdict(body: str) -> tuple[bool, str]:
    """(allowed, reason) for a form post's body. Looks only at the event target / argument and at
    fields named like buttons (btnSave=Save), never at the typed values of ordinary fields.

    The TRIGGER is what was pressed: __EVENTTARGET, else a submitted button field. When the trigger is
    clearly safe - a filter box (ddlMode, dtJobs$dtrange ...) or a Search / Refresh button - hidden
    page-state fields are not read as the action (Live IMPEX Pro posts hdnApprovalActionType=DELETE
    on every search), except a hidden *event* field (the toolbar's hdnEventID), which a toolbar
    button fills before it posts. Any other trigger gets the strict check of every button-like field."""
    from urllib.parse import parse_qsl

    if not body or "=" not in body[:2000]:
        return True, ""
    try:
        pairs = parse_qsl(body, keep_blank_values=True)
    except Exception:  # noqa: BLE001
        return True, ""

    def words_of(text: str) -> set[str]:
        return url_words("/" + re.sub(r"[$:.]", "/", text))

    target = arg = ""
    buttons: list[tuple[str, str]] = []   # visible button-like fields (name, value)
    hidden: list[tuple[str, str]] = []    # hidden button-like fields (name, value)
    for k, v in pairs:
        if k == "__EVENTTARGET":
            target = v
        elif k == "__EVENTARGUMENT":
            arg = v
        elif k.startswith("__"):
            continue
        else:
            last = k.rsplit("$", 1)[-1]
            if _BUTTONISH.search(last):
                (hidden if _HIDDEN_FIELD.match(last) else buttons).append((last, v))

    def strict(items: list[str]) -> tuple[bool, str]:
        words: set[str] = set()
        for n in items:
            words |= words_of(n)
        hit = sorted(words & BLOCKED_POSTBACK_WORDS)
        return (False, "form post names " + ", ".join(hit)) if hit else (True, "")

    def button_items(fields: list[tuple[str, str]]) -> list[str]:
        out: list[str] = []
        for name, v in fields:
            out.append(name)
            if len(v) < 40:
                out.append(v)
        return out

    def trigger_safe() -> bool:
        if target:
            last = target.rsplit("$", 1)[-1]
            if words_of(target) & BLOCKED_POSTBACK_WORDS or words_of(arg) & BLOCKED_POSTBACK_WORDS:
                return False
            if not (_FILTER_CONTROL.match(last) or words_of(last) & SAFE_TRIGGER_WORDS):
                return False
        elif not buttons:
            return False
        for name, v in buttons:   # every visible button sent must itself be a safe one
            w = words_of(name) | (words_of(v) if len(v) < 40 else set())
            if w & BLOCKED_POSTBACK_WORDS or not (w & SAFE_TRIGGER_WORDS):
                return False
        return True

    if trigger_safe():
        events = [(n, v) for n, v in hidden if "event" in n.lower() and v.strip()]
        return strict(button_items(events))
    return strict(([target, arg] if target or arg else []) + button_items(buttons) + button_items(hidden))


@dataclass
class RequestGuard:
    """Playwright route handler: aborts unsafe requests and keeps a log of every non-GET request
    (method and address only - never bodies) for the run report.

    It also reads INSIDE a form post: in an ASP.NET page (Live IMPEX Pro) Save and a tab click go to
    the same address and only the posted button differs, so postback_verdict() checks it.
    block_posts_on: address words of a screen where EVERY post is blocked (the first look inside a
    job), so nothing can be sent there before a person has seen what the screen asks for."""

    logged_in: bool = False
    blocked: list[dict] = field(default_factory=list)
    posts: list[dict] = field(default_factory=list)
    block_posts_on: set = field(default_factory=set)

    def handle(self, route) -> None:
        req = route.request
        allowed, reason = request_verdict(req.method, req.url, self.logged_in)
        if allowed and req.method.upper() not in ("GET", "HEAD"):
            if self.block_posts_on and url_words(req.url) & self.block_posts_on:
                allowed, reason = False, "every post is blocked on this screen (first look)"
            else:
                try:
                    body = req.post_data or ""
                except Exception:  # noqa: BLE001 - a binary body is not a form post
                    body = ""
                allowed, reason = postback_verdict(body)
        short = _short_url(req.url)
        if req.method.upper() != "GET" and len(self.posts) < 300:
            self.posts.append({"method": req.method, "url": short, "allowed": allowed})
        if allowed:
            route.continue_()
        else:
            self.blocked.append({"method": req.method, "url": short, "why": reason})
            route.abort()


def _short_url(url: str) -> str:
    p = urlparse(url)
    return (p.path + ("?" + p.query if p.query else ""))[:300]


# Records what is on the page (and each same-origin frame): labels and options, never values.
CAPTURE_JS = r"""
() => {
  const vis = el => { const r = el.getBoundingClientRect(); if (r.width < 1 || r.height < 1) return false;
    const s = getComputedStyle(el); return s.visibility !== 'hidden' && s.display !== 'none' && s.opacity !== '0'; };
  const txt = s => (s || '').replace(/\s+/g, ' ').trim().slice(0, 200);
  const first = s => txt((s || '').split('\n').map(x => x.trim()).filter(Boolean)[0] || '');
  const cssPath = el => {
    if (el.id) return '#' + CSS.escape(el.id);
    const parts = []; let e = el;
    while (e && e.nodeType === 1 && parts.length < 6) {
      let p = e.tagName.toLowerCase();
      if (e.id) { parts.unshift('#' + CSS.escape(e.id)); break; }
      const sib = e.parentElement ? [...e.parentElement.children].filter(c => c.tagName === e.tagName) : [];
      if (sib.length > 1) p += `:nth-of-type(${sib.indexOf(e) + 1})`;
      parts.unshift(p); e = e.parentElement;
    }
    return parts.join(' > ');
  };
  const labelOf = el => {
    if (el.id) { const l = document.querySelector(`label[for="${CSS.escape(el.id)}"]`); if (l && txt(l.innerText)) return txt(l.innerText); }
    const al = el.getAttribute('aria-label'); if (al) return txt(al);
    const lb = el.getAttribute('aria-labelledby');
    if (lb) { const l = document.getElementById(lb.split(' ')[0]); if (l && txt(l.innerText)) return txt(l.innerText); }
    const fi = el.closest('.ant-form-item, .form-group, .field, .form-field');
    if (fi) { const l = fi.querySelector('label, .ant-form-item-label'); if (l && !l.contains(el) && txt(l.innerText)) return txt(l.innerText); }
    const td = el.closest('td');
    if (td && td.previousElementSibling && txt(td.previousElementSibling.innerText)) return txt(td.previousElementSibling.innerText);
    return txt(el.getAttribute('placeholder') || el.getAttribute('title') || el.getAttribute('name') || '');
  };
  const sectionOf = el => {
    const s = el.closest('fieldset, .ant-card, .panel, .card, .ant-collapse-item, section, .ant-modal');
    if (!s) return '';
    const h = s.querySelector('legend, .ant-card-head-title, .panel-heading, .card-header, .ant-collapse-header, .ant-modal-title, h1, h2, h3, h4');
    return h ? first(h.innerText) : '';
  };
  const required = (el, label) => !!(el.required || el.getAttribute('aria-required') === 'true'
    || el.closest('.ant-form-item')?.querySelector('.ant-form-item-required')
    || /\*\s*$/.test(label) || /\b(mandatory|required)\b/i.test(el.className || ''));
  const out = []; const seen = new Set();
  const areaOf = el => {
    const r = el.getBoundingClientRect();
    if (r.top < 85 && r.height < 90) return 'Top bar';
    if (r.left < 300 && r.width < 320) return 'Side menu';
    return '';
  };
  const add = (el, kind, extra = {}) => {
    if (seen.has(el)) return; seen.add(el);
    const label = extra.label !== undefined ? extra.label : labelOf(el);
    el.setAttribute('data-cx', String(out.length));        // this run only: lets the explorer click it
    out.push({ kind, tag: el.tagName.toLowerCase(), label, section: sectionOf(el) || areaOf(el), cx: String(out.length),
      input_type: (el.getAttribute('type') || el.getAttribute('role') || '').toLowerCase(),
      mandatory: !!extra.mandatory, read_only: !!(el.readOnly || el.disabled || el.getAttribute('aria-disabled') === 'true'),
      options: extra.options || [],
      locator: { id: el.id || '', name: el.getAttribute('name') || '', css: cssPath(el), text: extra.text || '' } });
  };
  // menus and tabs first, so a menu link is not also counted as a plain link
  document.querySelectorAll('[role=menuitem], .ant-menu-item, .ant-menu-submenu-title, nav a, .menu a, .navbar a, .sidebar a, li.menu-item > a, .dropdown-menu a')
    .forEach(el => { if (vis(el)) { const t = first(el.innerText) || txt(el.title); if (t) add(el, 'menu', { label: t, text: t }); } });
  document.querySelectorAll('[role=tab], .ant-tabs-tab, .nav-tabs a, .tab-header li')
    .forEach(el => { if (vis(el)) { const t = first(el.innerText); if (t) add(el, 'tab', { label: t, text: t }); } });
  document.querySelectorAll('input, select, textarea').forEach(el => {
    if (!vis(el)) return;
    const t = (el.getAttribute('type') || '').toLowerCase();
    if (t === 'hidden' || t === 'password') return;
    if (['submit', 'button', 'image', 'reset'].includes(t)) { const l = txt(el.value || el.title); add(el, 'button', { label: l, text: l }); return; }
    let kind = 'field', options = [];
    const label = labelOf(el);
    if (el.tagName === 'SELECT') { kind = 'dropdown'; options = [...el.options].map(o => txt(o.text)).filter(Boolean).slice(0, 300); }
    else if (t === 'checkbox' || t === 'radio') kind = 'checkbox';
    else if (t === 'date' || el.closest('.ant-picker')) kind = 'date';
    else if (el.closest('.ant-select') || el.getAttribute('role') === 'combobox') kind = 'dropdown';
    add(el, kind, { label, mandatory: required(el, label), options });
  });
  document.querySelectorAll('button, [role=button], a.btn, .ant-btn').forEach(el => {
    if (!vis(el)) return; const t = first(el.innerText) || txt(el.getAttribute('aria-label') || el.title);
    add(el, 'button', { label: t, text: t });
  });
  document.querySelectorAll('a[href]').forEach(el => { if (vis(el)) { const t = first(el.innerText) || txt(el.title); if (t) add(el, 'link', { label: t, text: t }); } });
  // ERPs that draw menus as plain boxes (Live IMPEX Pro): anything with a click handler or a hand
  // cursor and a short text. Children first, so the innermost element with the text is kept.
  const all = [...document.querySelectorAll('body *')].reverse();
  for (const el of all) {
    if (seen.has(el) || ['SCRIPT', 'STYLE', 'HTML', 'BODY', 'svg', 'path', 'IFRAME'].includes(el.tagName)) continue;
    if (!(el.hasAttribute('onclick') || getComputedStyle(el).cursor === 'pointer') || !vis(el)) continue;
    const t = first(el.innerText) || txt(el.getAttribute('title') || el.getAttribute('aria-label'));
    if (!t || t.length > 60) continue;
    if ([...el.querySelectorAll('[data-cx]')].length) continue;   // a child already holds this text
    add(el, 'menu', { label: t, text: t });
  }
  document.querySelectorAll('table, .ant-table').forEach(el => {
    if (!vis(el)) return;
    const heads = [...el.querySelectorAll('th')].map(th => first(th.innerText)).filter(Boolean).slice(0, 60);
    if (!heads.length) return;
    add(el, 'grid', { label: heads.slice(0, 4).join(' / '), options: heads });
  });
  const heads = [...document.querySelectorAll('h1, h2, h3, .ant-page-header-heading-title, .page-title')].filter(vis).map(h => first(h.innerText)).filter(Boolean).slice(0, 6);
  return { title: document.title || '', url: location.pathname + location.hash, headings: heads, elements: out.slice(0, 1500) };
}
"""


def element_keys(elements: list[dict]) -> list[dict]:
    """Give each captured element a stable key: kind + id / name / label (+ area for menus), with
    #2, #3 for repeats."""
    used: dict[str, int] = {}
    out = []
    for el in elements:
        loc = el.get("locator") or {}
        name = loc.get('id') or loc.get('name') or el.get('label') or loc.get('css') or '?'
        if el.get("kind") == "menu" and el.get("section") in ("Top bar", "Side menu"):
            name = f"{el['section']}/{name}"
        base = f"{el.get('kind', 'other')}:{name}"[:280]
        used[base] = used.get(base, 0) + 1
        out.append({**el, "key": base if used[base] == 1 else f"{base}#{used[base]}"})
    return out


def capture_page(page) -> dict:
    """Everything on the page and in its frames (a frame that cannot be read is listed by address)."""
    main = page.evaluate(CAPTURE_JS)
    frames = []
    for fr in page.frames:
        if fr == page.main_frame:
            continue
        try:
            got = fr.evaluate(CAPTURE_JS)
            for el in got["elements"]:
                el["locator"]["frame"] = _short_url(fr.url)
            main["elements"].extend(got["elements"])
            frames.append({"url": _short_url(fr.url), "elements": len(got["elements"])})
        except Exception as exc:  # noqa: BLE001 - cross-origin or closed frame
            frames.append({"url": _short_url(fr.url), "error": str(exc)[:120]})
    main["frames"] = frames
    main["elements"] = element_keys(main["elements"])
    return main


def page_text(page) -> str:
    try:
        return page.inner_text("body", timeout=3000)[:20000]
    except Exception:  # noqa: BLE001
        return ""


def _visible_password(page):
    loc = page.locator("input[type=password]")
    for i in range(min(loc.count(), 5)):
        if loc.nth(i).is_visible():
            return loc.nth(i)
    return None


def _on_login_url(page) -> bool:
    return urlparse(page.url).path.rstrip("/").lower().endswith(("/login", "/logon", "/signin"))


def _branch_step(page):
    """The second login step some ERPs show (Live IMPEX Pro: "Hi <user>", company, a branch
    dropdown, Submit). Returns the visible Submit button when the step is on screen, else None."""
    sub = page.locator("button:text-is('Submit'), input[type=submit][value='Submit']")
    for i in range(min(sub.count(), 5)):
        if sub.nth(i).is_visible():
            has_pick = (page.locator("[id^=react-select][id$=-input]").count() > 0
                        or page.locator("select:visible").count() > 0)
            return sub.nth(i) if has_pick else None
    return None


def _choose_branch(page, wanted: str) -> dict:
    """Read the branch list and pick `wanted` (empty = keep the one shown). Opening the list and
    picking an entry only chooses where to log in; it changes no data. Returns what it saw."""
    info: dict = {"shown": "", "options": [], "chosen": ""}
    native = page.locator("select:visible")
    if native.count():
        sel = native.first
        info["options"] = [o.strip() for o in sel.locator("option").all_inner_texts() if o.strip()][:200]
        info["shown"] = sel.evaluate("e => e.options[e.selectedIndex] ? e.options[e.selectedIndex].text : ''").strip()
        if wanted:
            match = next((o for o in info["options"] if o.lower() == wanted.lower()), None)
            if match:
                sel.select_option(label=match)
        info["chosen"] = sel.evaluate("e => e.options[e.selectedIndex] ? e.options[e.selectedIndex].text : ''").strip()
        return info
    shown = page.locator("[class*=singleValue], [class*=single-value]")
    info["shown"] = shown.first.inner_text().strip() if shown.count() else ""
    inp = page.locator("[id^=react-select][id$=-input]").first
    try:
        inp.click()                                  # opens the list (react-select)
        page.wait_for_timeout(600)
        opts = page.locator("[id^=react-select][id*=-option-], [class*=option]")
        info["options"] = [t.strip() for t in opts.all_inner_texts() if t.strip()][:200]
        match = None
        if wanted:
            for i in range(min(opts.count(), 200)):
                if opts.nth(i).inner_text().strip().lower() == wanted.lower():
                    match = opts.nth(i)
                    break
        if match is not None:
            match.click()
        else:
            page.keyboard.press("Escape")
        page.wait_for_timeout(300)
    except Exception:  # noqa: BLE001 - keep the branch shown
        pass
    info["chosen"] = shown.first.inner_text().strip() if shown.count() else info["shown"]
    return info


NOTICE_CLOSE_SELECTORS = (".ant-modal-close", "[aria-label=Close]", "[aria-label=close]", "button.close",
                          ".modal-header .close", ".ant-notification-notice-close")
NOTICE_BUTTON_TEXT = re.compile(r"^\s*(ok|okay|close|later|remind me later|not now|skip|got it|dismiss|noted|"
                                r"acknowledge|i understand|x|×|✕)\s*$", re.I)
# A pop-up whose words are about the session or login is never closed by the rule alone: pressing
# its OK could log out another session. The AI is asked instead, and "already logged in" stops.
SESSION_WORDS = re.compile(r"\b(session|logged|log\s*in|login|another|other\s+(user|device|machine)|concurrent)\b", re.I)
AI_CALLS_PER_RUN = 2
IDLE_BEFORE_AI_S = 6

# Marks the top-most visible OK / Close / Later ... button (not part of a form with a password) and
# returns the words around it. Works for any pop-up style: old table pop-ups, jQuery, antd, custom.
TOPMOST_CLOSE_JS = r"""
(pattern) => {
  const re = new RegExp(pattern, 'i');
  const txt = s => (s || '').replace(/\s+/g, ' ').trim();
  document.querySelectorAll('[data-cargora-close]').forEach(e => e.removeAttribute('data-cargora-close'));
  const cands = [...document.querySelectorAll('button, input[type=button], input[type=submit], [role=button], a')];
  for (const el of cands) {
    const label = txt(el.innerText || el.value || el.getAttribute('aria-label') || '');
    if (!re.test(label)) continue;
    const r = el.getBoundingClientRect();
    if (r.width < 1 || r.height < 1) continue;
    const top = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
    if (!top || !(top === el || el.contains(top))) continue;
    const form = el.closest('form');
    if (form && form.querySelector('input[type=password]')) continue;
    let box = el.parentElement, words = '';
    for (let i = 0; box && i < 8; i++, box = box.parentElement) {
      words = txt(box.innerText);
      if (words.length > label.length + 25) break;
    }
    el.setAttribute('data-cargora-close', '1');
    return { label, words: words.slice(0, 400) };
  }
  return null;
}
"""


def ai_login_advice(png: bytes, buttons: list[str]) -> dict:
    """Ask the AI what is stopping the login. ADVICE ONLY - the caller applies the hard rules.
    Returns {"blocking", "kind", "button", "reason"}; kind is one of information_notice,
    already_logged_in, payment, error, other, none."""
    import base64

    from app.core.llm import create_chat_completion_with_retry

    resp = create_chat_completion_with_retry(
        timeout=60, model=get_settings().openai_model, temperature=0, max_tokens=400,
        response_format={"type": "json_object"},
        messages=[{"role": "system", "content": (
            "You look at a screenshot of a business web application right after a user logged in. "
            "The login has not reached the application's home screen. Say what is stopping it.\n"
            "kind: information_notice (a reminder or message that only needs to be closed), "
            "already_logged_in (the user is logged in elsewhere / another session), payment (asks to "
            "pay or renew), error (wrong password, account locked, server error), other, none.\n"
            "button: for information_notice only, the ONE button from the list that just closes the "
            "message (OK, Close, Later ...), copied exactly; otherwise null. Never choose a button "
            "that pays, renews, accepts terms, continues a session or proceeds.\n"
            'Reply with JSON only: {"blocking": true|false, "kind": "...", "button": "..."|null, "reason": "short"}')},
            {"role": "user", "content": [
                {"type": "text", "text": "Buttons on screen: " + json.dumps(buttons[:40])},
                {"type": "image_url", "image_url": {"url": "data:image/png;base64," + base64.b64encode(png).decode()}},
            ]}])
    raw = resp.choices[0].message.content or ""
    try:
        data = json.loads(raw)
    except ValueError:
        m = re.search(r"\{.*\}", raw, re.S)
        data = json.loads(m.group(0)) if m else {}
    return {"blocking": bool(data.get("blocking")), "kind": str(data.get("kind") or "other"),
            "button": data.get("button") if isinstance(data.get("button"), str) else None,
            "reason": str(data.get("reason") or "")[:200]}


def _press_marked(page) -> bool:
    loc = page.locator("[data-cargora-close]")
    if loc.count():
        loc.first.click()
        return True
    return False


def _rule_close_popup(page, notices: list[dict]) -> str:
    """The style-free rule: press a top-most OK / Close / Later button unless its pop-up talks about
    the session. Returns "pressed", "session" (left for the AI) or "" (none on screen)."""
    found = page.evaluate(TOPMOST_CLOSE_JS, NOTICE_BUTTON_TEXT.pattern)
    if not found:
        return ""
    if SESSION_WORDS.search(found["words"]) or NOTICE_NEVER.search(found["label"]):
        return "session"
    if _press_marked(page):
        notices.append({"text": found["words"], "pressed": f"button '{found['label']}'", "by": "rule"})
        return "pressed"
    return ""


def _ai_close_popup(page, notices: list[dict], report: dict | None) -> str:
    """Ask the AI (advice only) and apply the hard rules. Returns "pressed", "already_logged_in",
    or "" (nothing done)."""
    try:
        got = capture_page(page)
        buttons = [e["label"] for e in got["elements"] if e["kind"] in ("button", "link") and e["label"]]
        advice = ai_login_advice(page.screenshot(), buttons)
    except Exception as exc:  # noqa: BLE001 - the AI is a helper; without it the run just stops later
        advice = {"blocking": False, "kind": "error", "button": None, "reason": f"AI not available: {str(exc)[:120]}"}
    if report is not None:
        report.setdefault("ai_advice", []).append(advice)
    if advice["kind"] == "already_logged_in":
        return "already_logged_in"
    label = (advice.get("button") or "").strip()
    if advice["kind"] != "information_notice" or not label:
        return ""
    if not NOTICE_BUTTON_TEXT.match(label) or NOTICE_NEVER.search(label):
        notices.append({"text": advice["reason"], "pressed": f"refused AI choice '{label}'", "by": "ai"})
        return ""
    found = page.evaluate(TOPMOST_CLOSE_JS, "^\\s*" + re.escape(label) + "\\s*$")
    if found and _press_marked(page):
        notices.append({"text": found["words"], "pressed": f"button '{label}'", "by": "ai"})
        return "pressed"
    return ""


NOTICE_NEVER = re.compile(r"\b(pay|payment|renew|buy|purchase|upgrade|subscribe|continue|proceed|yes|accept|agree)\b", re.I)


def _visible_notice(page):
    """A page-drawn pop-up (not a browser dialog) on screen during login, or None."""
    loc = page.locator(".ant-modal-wrap .ant-modal, [role=dialog], [role=alertdialog], .modal.show, .modal.in, .swal2-popup, .ant-notification-notice")
    for i in range(min(loc.count(), 5)):
        if loc.nth(i).is_visible():
            return loc.nth(i)
    return None


def _close_notice(page, notice) -> str:
    """Close an information pop-up: its X / Close first, else an OK / Later / Skip button. Never a
    button about paying, renewing, accepting or continuing. Returns what was pressed, "" if nothing."""
    for sel in NOTICE_CLOSE_SELECTORS:
        x = notice.locator(sel)
        if x.count() and x.first.is_visible():
            x.first.click()
            return f"close ({sel})"
    btns = notice.locator("button, [role=button], a.btn, .ant-btn")
    for i in range(min(btns.count(), 10)):
        b = btns.nth(i)
        try:
            t = (b.inner_text(timeout=500) or b.get_attribute("aria-label") or "").strip()
        except Exception:  # noqa: BLE001
            continue
        if b.is_visible() and NOTICE_BUTTON_TEXT.match(t) and not NOTICE_NEVER.search(t):
            b.click()
            return f"button '{t}'"
    return ""


def do_login(page, url: str, user: str, password: str, guard: RequestGuard,
             branch: str = "", report: dict | None = None) -> tuple[bool, str]:
    """Open the login page, fill the user and password, press the login button (or Enter), and
    answer a branch step when one comes (pick `branch`, empty = keep the one shown, then Submit).
    (True, "") once the browser has left the login page; (False, why) otherwise."""
    page.goto(url, wait_until="domcontentloaded", timeout=LOGIN_WAIT_MS)
    page.wait_for_selector("input[type=password]", state="visible", timeout=LOGIN_WAIT_MS)
    pwd = _visible_password(page)
    if pwd is None:
        return False, "No password box on the login page"
    users = page.locator("input:not([type]), input[type=text], input[type=email]")
    filled = False
    for i in range(min(users.count(), 10)):
        u = users.nth(i)
        if u.is_visible() and u.is_editable():
            u.fill(user)
            filled = True
            break
    if not filled:
        return False, "No user name box on the login page"
    pwd.fill(password)
    pressed = False
    for sel in ("button:has-text('Login')", "button:has-text('Log in')", "button:has-text('Sign in')",
                "input[type=submit]", "button[type=submit]", "[role=button]:has-text('Login')"):
        loc = page.locator(sel)
        if loc.count() and loc.first.is_visible():
            loc.first.click()
            pressed = True
            break
    if not pressed:
        pwd.press("Enter")
    branch_done = False
    notices: list[dict] = []
    ai_calls = 0
    last_action = time.time()
    use_ai = get_settings().erp_explorer_ai
    deadline = time.time() + LOGIN_WAIT_MS / 1000
    while time.time() < deadline:
        page.wait_for_timeout(1000)
        if ALREADY_LOGGED_IN.search(page_text(page)):
            return False, "ALREADY_LOGGED_IN"
        if report is not None and any(ALREADY_LOGGED_IN.search(d) for d in report.get("dialogs_dismissed", [])):
            return False, "ALREADY_LOGGED_IN"            # the ERP asked by a browser prompt; it was cancelled
        if _visible_password(page) is not None:
            continue
        notice = _visible_notice(page)
        if notice is not None and len(notices) < 3:
            text = re.sub(r"\s+", " ", notice.inner_text(timeout=2000) or "")[:300]
            pressed = _close_notice(page, notice)
            notices.append({"text": text, "pressed": pressed or "nothing safe to press"})
            if report is not None:
                report["notices_closed"] = notices
            if pressed:
                page.wait_for_timeout(1500)
                deadline = time.time() + LOGIN_WAIT_MS / 1000
            continue
        if len(notices) < 3:
            rule = _rule_close_popup(page, notices)
            if report is not None:
                report["notices_closed"] = notices
            if rule == "pressed":
                page.wait_for_timeout(1500)
                last_action = time.time()
                deadline = time.time() + LOGIN_WAIT_MS / 1000
                continue
        submit = None if branch_done else _branch_step(page)
        if submit is not None:
            info = _choose_branch(page, branch)
            if report is not None:
                report["branch_step"] = info
            if branch and info.get("options") and branch.lower() not in [o.lower() for o in info["options"]]:
                return False, f"Branch '{branch}' is not in the list: {', '.join(info['options'][:30])}"
            submit.click()
            branch_done = True
            last_action = time.time()
            deadline = time.time() + LOGIN_WAIT_MS / 1000
            continue
        if not _on_login_url(page):
            guard.logged_in = True
            page.wait_for_timeout(4000)          # let the home screen draw
            if ALREADY_LOGGED_IN.search(page_text(page)):
                return False, "ALREADY_LOGGED_IN"
            return True, ""
        # Stuck on the login page with nothing the rules know: ask the AI (advice only).
        if use_ai and ai_calls < AI_CALLS_PER_RUN and time.time() - last_action > IDLE_BEFORE_AI_S:
            ai_calls += 1
            last_action = time.time()
            got = _ai_close_popup(page, notices, report)
            if report is not None:
                report["notices_closed"] = notices
            if got == "already_logged_in":
                return False, "ALREADY_LOGGED_IN"
            if got == "pressed":
                page.wait_for_timeout(1500)
                deadline = time.time() + LOGIN_WAIT_MS / 1000
    msg = re.sub(r"\s+", " ", page_text(page))[:200]
    return False, f"Still on the login page after {LOGIN_WAIT_MS // 1000}s ({msg})"


COUNT_JS = "() => document.querySelectorAll('a, button, input, select, textarea, [role=menuitem], [role=button]').length"
HOME_WAIT_S = 25


def _content_count(page) -> int:
    """How many clickable / fillable things a tab shows, its frames included."""
    total = 0
    for fr in page.frames:
        try:
            total += fr.evaluate(COUNT_JS)
        except Exception:  # noqa: BLE001 - closed or cross-origin frame
            continue
    return total


def pick_home_page(ctx, page):
    """The tab that holds the ERP's home screen after login. Live IMPEX Pro opens it in a NEW tab
    (NewHomePage.aspx) and leaves the first one blank, so every open tab is checked until one shows
    real content (and keeps it for two checks), within HOME_WAIT_S. Newest tab wins a tie."""
    best, best_n, steady = page, -1, 0
    deadline = time.time() + HOME_WAIT_S
    while time.time() < deadline:
        page.wait_for_timeout(1000)
        tabs = [p for p in ctx.pages if not p.is_closed()]
        counts = [(_content_count(p), i, p) for i, p in enumerate(tabs)]
        n, _i, top = max(counts, key=lambda c: (c[0], c[1]))
        if top is best and n == best_n and n >= 5:
            steady += 1
            if steady >= 2:
                break
        else:
            steady = 0
        best, best_n = top, n
    try:
        best.bring_to_front()
        best.wait_for_load_state("load", timeout=10_000)
    except Exception:  # noqa: BLE001
        pass
    return best


USER_MENU_JS = r"""
() => {
  // The top-right user / profile control that holds Log out (Live IMPEX Pro: a round user icon).
  const W = window.innerWidth;
  let best = null, area = 1e9;
  for (const el of document.querySelectorAll('body *')) {
    const r = el.getBoundingClientRect();
    if (r.width < 8 || r.height < 8 || r.top > 90 || r.right < W - 160) continue;
    const st = getComputedStyle(el);
    if (!(el.hasAttribute('onclick') || st.cursor === 'pointer' || el.tagName === 'BUTTON' || el.tagName === 'A')) continue;
    if (r.width * r.height < area) { best = el; area = r.width * r.height; }
  }
  if (!best) return false;
  best.setAttribute('data-cargora-user', '1');
  return true;
}
"""


def _logout_click(page) -> bool:
    for fr in page.frames:
        for sel in ("a", "button", "[role=menuitem]", "[role=button]", "span", "li", "div"):
            loc = fr.locator(sel)
            for i in range(min(loc.count(), 300)):
                el = loc.nth(i)
                try:
                    if el.is_visible() and LOGOUT_TEXT.match(el.inner_text(timeout=300) or ""):
                        el.click(timeout=3000)
                        page.wait_for_timeout(2000)
                        return True
                except Exception:  # noqa: BLE001
                    continue
    return False


def do_logout(page) -> bool:
    """Press a visible Log out / Sign out; if none shows, open the top-right user menu (it only
    shows a small menu) and look again. False if no log out was found."""
    if _logout_click(page):
        return True
    try:
        if page.evaluate(USER_MENU_JS):
            page.locator("[data-cargora-user]").first.click(timeout=3000)
            page.wait_for_timeout(1200)
            return _logout_click(page)
    except Exception:  # noqa: BLE001
        pass
    return False


@contextmanager
def _run_lock(folder: Path):
    folder.mkdir(parents=True, exist_ok=True)
    fh = open(folder / "explorer.lock", "w")
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        fh.close()
        raise RuntimeError("Another explorer run is already going - try again when it ends")
    try:
        yield
    finally:
        fcntl.flock(fh, fcntl.LOCK_UN)
        fh.close()


def first_look_snapshot(captured: dict, streams: list[str], module: dict | None = None) -> dict:
    """The captured home screen as a map snapshot (key "home"), plus the module screen opened from
    its top bar when there is one (key "module:<label>", linked from home)."""
    title = (captured.get("headings") or [None])[0] or captured.get("title") or "Home"
    snap = {
        "scope": "First look (home screen after login)",
        "screens": [{"key": "home", "module": "Home", "menu_path": ["Home"], "title": title,
                     "screen_type": "other", "url_pattern": captured.get("url", ""), "streams": streams,
                     "elements": _saved(captured["elements"])}],
        "links": [],
    }
    if module and module.get("captured"):
        label, got = module["label"], module["captured"]
        snap["scope"] = f"First look + module {label}"
        snap["screens"].append({"key": f"module:{label}", "module": label, "menu_path": [label], "title": label,
                                "screen_type": "other", "url_pattern": got.get("url", ""), "streams": streams,
                                "elements": _saved(got["elements"])})
        snap["links"].append({"from": "home", "to": f"module:{label}", "action": "menu", "label": label,
                              "via": module.get("via_key", "")})
    return snap


# Reads a job list's table: the header row that has "Job No" and "Date", then the rows below it
# with the same number of cells (an ERP grid often keeps its header in a separate table).
GRID_JS = r"""
() => {
  const txt = s => (s || '').replace(/\s+/g, ' ').trim();
  const rows = [...document.querySelectorAll('tr')];
  let head = null, ji = -1, di = -1, n = 0;
  for (const r of rows) {
    const cells = [...r.children].map(c => txt(c.innerText).toLowerCase());
    const j = cells.findIndex(c => c === 'job no' || c === 'job no.' || c === 'job number');
    const d = cells.findIndex(c => c === 'date' || c === 'job date');
    if (j >= 0 && d >= 0) { head = r; ji = j; di = d; n = cells.length; break; }
  }
  if (!head) return { found: false, rows: [] };
  const out = [];
  for (const r of rows) {
    if (r === head || r.children.length !== n) continue;
    if (!(head.compareDocumentPosition(r) & Node.DOCUMENT_POSITION_FOLLOWING)) continue;   // below the header only
    const cells = [...r.children].map(c => txt(c.innerText));
    if (!cells[ji] || !/\d/.test(cells[ji]) || cells[ji].length > 40) continue;
    out.push({ job_no: cells[ji], date: cells[di] });
    if (out.length >= 300) break;
  }
  return { found: true, rows: out };
}
"""
DATE_HIDDEN_JS = r"""
(e, a) => {
  // a = {text: "06.06.26 - 04.10.26", start: [2026,6,6], end: [2026,10,4]}
  const name = e.name || e.id || '';
  const cut = Math.max(name.lastIndexOf('$'), name.lastIndexOf('_'));
  if (cut <= 0) return [];
  const pre = name.slice(0, cut + 1);
  const changed = [];
  const root = e.form || document;
  for (const h of root.querySelectorAll('input[type=hidden]')) {
    const n = h.name || h.id || '';
    if (!n.startsWith(pre)) continue;
    const parts = h.value.split(',');
    if (/^\s*\d{2}\.\d{2}\.\d{2,4}\s*-\s*\d{2}\.\d{2}\.\d{2,4}\s*$/.test(h.value)) { h.value = a.text; changed.push(n); }
    else if (/^\d{4}(,\d{1,2}){2}(,\d+)*$/.test(h.value) && /(start|from|end|to)/i.test(n)) {
      // "2026,11,3,0,0,0": year, month (1-12), day, then time - keep the time part
      const d = /(start|from)/i.test(n) ? a.start : a.end;
      h.value = [d[0], d[1], d[2]].concat(parts.slice(3)).join(','); changed.push(n);
    }
    else if (/rangetype$/i.test(n) && h.value && h.value !== 'Custom') { h.value = 'Custom'; changed.push(n); }
    else if (/last\s*n|ndays|lastdays/i.test(n) && h.value) { h.value = ''; changed.push(n); }
  }
  return changed;
}
"""
DATE_FORMATS = ("%d.%m.%y", "%d.%m.%Y", "%d/%m/%Y", "%d/%m/%y", "%d-%m-%Y", "%d-%b-%Y", "%d-%b-%y", "%d %b %Y", "%Y-%m-%d")


def parse_erp_date(text: str):
    """The first date in an ERP cell ("15.08.26", "15-Aug-2026 10:30" ...), or None."""
    for token in re.findall(r"\d{1,4}[./ -](?:\d{1,2}|[A-Za-z]{3})[./ -]\d{2,4}", text or ""):
        for fmt in DATE_FORMATS:
            try:
                return datetime.strptime(token, fmt).date()
            except ValueError:
                continue
    return None


def _find_select(page, *, options_any: tuple = (), options_all: tuple = (), name_has: str = ""):
    """(frame, select) for the first visible <select>, in any frame, whose choices include ALL of
    options_all and ANY of options_any (case ignored) - or whose id / name contains name_has.
    ERP lists often have no text label in the page code (Live IMPEX Pro: ddlMode, ddlTrfJobStatus)."""
    for fr in page.frames:
        try:
            sels = fr.locator("select").all()[:60]
        except Exception:  # noqa: BLE001
            continue
        for sel in sels:
            try:
                if not sel.is_visible():
                    continue
                opts = {o.strip().lower() for o in sel.locator("option").all_inner_texts()}
                ident = ((sel.get_attribute("id") or "") + " " + (sel.get_attribute("name") or "")).lower()
                ok_all = all(o.lower() in opts for o in options_all)
                ok_any = not options_any or any(o.lower() in opts for o in options_any)
                if (options_all or options_any) and ok_all and ok_any:
                    return fr, sel
                if name_has and name_has.lower() in ident:
                    return fr, sel
            except Exception:  # noqa: BLE001
                continue
    return None, None


def _settle(page, ms: int = 1500) -> None:
    """Let a filter's own page reload finish (ASP.NET AutoPostBack: changing Mode reloads the list),
    so the next filter is not set on a page that is about to be replaced."""
    try:
        page.wait_for_load_state("networkidle", timeout=10000)
    except Exception:  # noqa: BLE001 - a page that keeps polling never goes idle
        pass
    page.wait_for_timeout(ms)


def _pick_option(sel, pattern: str, page=None) -> str:
    opts = [o.strip() for o in sel.locator("option").all_inner_texts()]
    match = next((o for o in opts if re.search(pattern, o, re.I)), None)
    if match:
        current = (sel.evaluate("e => e.options[e.selectedIndex] ? e.options[e.selectedIndex].text : ''") or "").strip()
        if current != match:
            sel.select_option(label=match)
            if page is not None:
                _settle(page)
    return match or ""


def pick_jobs(page, *, mode: str = "Air", older_than_days: int = 60, span_days: int = 120, pick: int = 5,
              status: str = "") -> dict:
    """On a job list (Live IMPEX Pro Import Job): choose the mode (Air), a date range that ends
    `older_than_days` ago, the widest "Show" choice, press Search, and return the first `pick` jobs'
    number and date. Filters and a search only - no job is opened. Field values other than job number
    and date are not kept."""
    from datetime import date, timedelta

    out: dict = {"mode": "", "show": "", "status": "", "active": "", "date_range": "", "filters": {},
                 "rows_found": 0, "picked": []}
    fr, mode_sel = _find_select(page, options_all=(mode, "Sea" if mode.lower() == "air" else "Air"))
    if not fr:
        fr, mode_sel = _find_select(page, name_has="mode")
    if not fr:
        out["error"] = "no Mode filter found on the list"
        return out
    for sel in fr.locator("select").all()[:40]:
        try:
            if sel.is_visible():
                key = sel.get_attribute("id") or sel.get_attribute("name") or "?"
                out["filters"][key] = [o.strip() for o in sel.locator("option").all_inner_texts()][:40]
        except Exception:  # noqa: BLE001
            continue
    out["mode"] = _pick_option(mode_sel, rf"^\s*{re.escape(mode)}\s*$", page)
    if not out["mode"]:
        out["error"] = f"no '{mode}' choice in Mode"
        return out
    _f, show_sel = _find_select(page, options_any=("All Jobs",))
    if show_sel is not None:
        out["show"] = _pick_option(show_sel, r"^\s*all jobs\s*$", page)
    if status:
        _f, st_sel = _find_select(page, options_any=(f"({status})", status))
        if st_sel is not None:
            out["status"] = _pick_option(st_sel, rf"^\s*\(?{re.escape(status)}\)?\s*$", page)
    _f, act_sel = _find_select(page, name_has="active")
    if act_sel is not None:
        out["active"] = _pick_option(act_sel, r"^\s*both\s*$", page)
    # the date range box: the text box after the "Date" label, written like its current value
    end = date.today() - timedelta(days=older_than_days)
    start = end - timedelta(days=span_days)
    box = None
    for inp in fr.locator("input[type=text], input:not([type])").all()[:60]:
        try:
            if inp.is_visible() and re.search(r"\d{2}\.\d{2}\.\d{2}\s*-\s*\d{2}\.\d{2}\.\d{2}", inp.input_value()):
                box = inp
                break
        except Exception:  # noqa: BLE001
            continue
    if box is not None:
        value = f"{start:%d.%m.%y} - {end:%d.%m.%y}"
        try:
            box.fill(value)
        except Exception:  # noqa: BLE001 - a read-only box: set it the way its date picker would
            box.evaluate("(e, v) => { e.value = v; e.dispatchEvent(new Event('change', {bubbles: true})); }", value)
        _settle(page, 800)
        # The date control keeps its real choice in hidden fields next to the box (Live IMPEX Pro:
        # dtJobs$hdnDateRangeString holds the range, dtJobs$hdnLastNDays=30 a "last N days" preset that
        # wins over the box). Write the range there too and clear the preset - a filter in our own
        # browser, nothing is saved in the ERP.
        try:
            out["date_hidden_set"] = box.evaluate(DATE_HIDDEN_JS, {
                "text": value, "start": [start.year, start.month, start.day], "end": [end.year, end.month, end.day]})
        except Exception:  # noqa: BLE001
            out["date_hidden_set"] = []
        out["date_range"] = box.input_value()
        if out["date_range"].replace(" ", "") != value.replace(" ", ""):
            out["error"] = f"the date box did not keep the range (shows '{out['date_range']}')"
            return out
    search = fr.locator("input[type=button][value='Search'], input[type=submit][value='Search'], button:text-is('Search')")
    if not search.count() or esm.classify_action("Search", "button") != "safe":
        out["error"] = "no Search button"
        return out
    search.first.click()
    _settle(page, 3000)
    grid = fr.evaluate(GRID_JS)
    rows = grid.get("rows", [])
    out["rows_found"] = len(rows)
    if box is not None:
        try:
            out["date_range_after_search"] = box.input_value()
        except Exception:  # noqa: BLE001
            pass
    seen = sorted(d for d in (parse_erp_date(r["date"]) for r in rows) if d)
    if seen:
        out["dates_in_list"] = f"{seen[0]:%d.%m.%Y} - {seen[-1]:%d.%m.%Y}"
    if rows and not seen:
        out["date_samples"] = [r["date"] for r in rows[:3]]   # dates only: to learn the format
    old = []
    for r in rows:
        d = parse_erp_date(r["date"])
        if d is not None and d <= end:
            old.append({"job_no": r["job_no"], "date": r["date"]})
    out["picked"] = old[:pick]
    if not grid.get("found"):
        out["error"] = "no job table (Job No / Date) after Search"
    return out


def _area_labels(captured: dict, area: str) -> list[str]:
    return [e["label"] for e in captured["elements"] if e["kind"] == "menu" and e.get("section") == area][:150]


def open_module(page, ctx, captured: dict, label: str) -> dict:
    """Click ONE top-bar module entry (e.g. "Customs - IMP") and record what it shows. A module
    switch only changes which menus are shown; the entry must pass classify_action as "safe"."""
    out: dict = {"label": label, "clicked": False}
    cands = [e for e in captured["elements"] if e["kind"] == "menu" and e["label"].strip().lower() == label.strip().lower()
             and "frame" not in (e.get("locator") or {})]
    cands.sort(key=lambda e: e.get("section") != "Top bar")
    if not cands:
        out["error"] = "not found in the top bar"
        out["top_bar"] = _area_labels(captured, "Top bar")
        return out
    el = cands[0]
    if esm.classify_action(el["label"], "menu") != "safe":
        out["error"] = "the safety check did not mark it safe - not clicked"
        return out
    page.locator(f'[data-cx="{el["cx"]}"]').first.click(timeout=5000)
    out["clicked"] = True
    out["via_key"] = el["key"]
    page.wait_for_timeout(2500)
    shown = pick_home_page(ctx, page)
    got = capture_page(shown)
    out["captured"] = got
    out["url"] = _short_url(shown.url)
    out["page"] = shown
    return out


def _saved(elements: list[dict]) -> list[dict]:
    return [{k: v for k, v in el.items() if k not in ("tag", "cx")} for el in elements]


def _failure_evidence(page, folder: Path, stamp: str, report: dict) -> None:
    """When login does not finish: a screenshot and the buttons / links on screen, so the next fix
    is made from what the ERP really showed."""
    try:
        folder.mkdir(parents=True, exist_ok=True)
        shot = folder / f"{stamp}-login-failed.png"
        page.screenshot(path=str(shot), full_page=True)
        report["screenshot"] = str(shot)
        got = capture_page(page)
        report["login_screen"] = {
            "url": got.get("url"),
            "buttons": [e["label"] for e in got["elements"] if e["kind"] in ("button", "link", "menu")][:60],
            "fields": [e["label"] for e in got["elements"] if e["kind"] in ("field", "dropdown", "checkbox", "date")][:40],
        }
    except Exception as exc:  # noqa: BLE001
        report["login_screen"] = {"error": str(exc)[:200]}


def _drop_unreviewed_home(db: Session, smap: ErpScreenMap) -> None:
    """A first look replaces the previous one's home screen unless a person has reviewed it."""
    home = db.query(ErpMapScreen).filter_by(map_id=smap.id, key="home").first()
    if home and home.status != "reviewed":
        db.query(ErpMapElement).filter_by(screen_id=home.id).delete()
        db.query(ErpMapLink).filter((ErpMapLink.from_screen_id == home.id) | (ErpMapLink.to_screen_id == home.id)).delete()
        db.delete(home)
        db.flush()


def run_first_look(db: Session, smap: ErpScreenMap, *, url: str | None = None, user: str | None = None,
                   password: str | None = None, branch: str | None = None, end_other_session: bool = False,
                   module: str = "", jobs: dict | None = None, headless: bool = True, started_by: str = "explorer (CLI)") -> dict:
    """Step 2a. Returns the run report (also written next to the screenshot). Never raises for an
    ERP problem: a failed visit is saved as a failed run with its reason."""
    st = get_settings()
    url = url or st.liveimpex_explorer_url
    user = user or st.liveimpex_explorer_user
    password = password or st.liveimpex_explorer_password
    branch = (branch if branch is not None else st.liveimpex_explorer_branch).strip()
    if not (url and user and password):
        raise RuntimeError("LIVEIMPEX_EXPLORER_URL / _USER / _PASSWORD are not all set in .env")

    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    folder = Path(st.uploads_dir) / "erp_screen_map" / smap.id
    report: dict = {"map_id": smap.id, "started_at": stamp, "login": "", "branch_step": None, "notices_closed": [], "session_ended": [], "logged_out": False,
                    "dialogs_dismissed": [], "tabs_opened": [], "blocked_requests": [], "non_get_requests": [],
                    "frames": [], "screen": {}, "screenshot": "", "error": ""}
    guard = RequestGuard()
    started = time.time()

    from playwright.sync_api import sync_playwright

    with _run_lock(Path(st.uploads_dir) / "erp_screen_map"):
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=headless, args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"])
            ctx = browser.new_context(viewport=VIEWPORT, user_agent=USER_AGENT, ignore_https_errors=True)
            ctx.set_default_timeout(15_000)
            ctx.route("**/*", guard.handle)
            page = ctx.new_page()

            def _dismiss(d):
                # While the explorer itself signs out: OK on the ERP's "... do you want to Sign Out?"
                # (it never types data, so there is nothing unsaved to lose).
                if report.get("_signing_out") and d.type == "confirm" and SIGN_OUT_PROMPT.search(d.message or ""):
                    report["logout_confirmed"] = f"{d.type}: {d.message[:200]}"
                    try:
                        d.accept()
                    except Exception:  # noqa: BLE001
                        pass
                    return
                # Only with --end-other-session (a person confirmed nobody else uses this login),
                # and only once: OK on the ERP's "kill the other session and continue?" prompt.
                if (end_other_session and not report["session_ended"] and d.type == "confirm"
                        and ALREADY_LOGGED_IN.search(d.message or "")):
                    report["session_ended"].append(f"{d.type}: {d.message[:200]}")
                    try:
                        d.accept()
                    except Exception:  # noqa: BLE001
                        pass
                    return
                report["dialogs_dismissed"].append(f"{d.type}: {d.message[:200]}")
                try:
                    d.dismiss()
                except Exception:  # noqa: BLE001
                    pass
            page.on("dialog", _dismiss)

            def _new_tab(p):
                # An ERP may open its real home in a new tab: its pop-ups are cancelled the same way.
                report["tabs_opened"].append(_short_url(p.url or ""))
                p.on("dialog", _dismiss)
            ctx.on("page", _new_tab)
            try:
                ok, why = do_login(page, url, user, password, guard, branch=branch, report=report)
                report["login"] = "ok" if ok else why
                if not ok:
                    _failure_evidence(page, folder, stamp, report)
                    report["error"] = ("The ERP says this user is already logged in somewhere. The explorer stopped "
                                       "and did NOT end the other session. Wait for it to time out (or log it out), then run again."
                                       if why == "ALREADY_LOGGED_IN" else f"Login failed: {why}")
                else:
                    page = pick_home_page(ctx, page)
                    report["home_tab"] = _short_url(page.url)
                    if time.time() - started > RUN_TIME_LIMIT_S:
                        raise TimeoutError("time limit reached")
                    captured = capture_page(page)
                    folder.mkdir(parents=True, exist_ok=True)
                    shot = folder / f"{stamp}-home.png"
                    page.screenshot(path=str(shot), full_page=True)
                    report["screenshot"] = str(shot)
                    report["frames"] = captured.get("frames", [])
                    kinds: dict[str, int] = {}
                    for el in captured["elements"]:
                        kinds[el["kind"]] = kinds.get(el["kind"], 0) + 1
                    report["screen"] = {"title": captured.get("title"), "url": captured.get("url"),
                                        "headings": captured.get("headings"), "counts": kinds,
                                        "menus": [el["label"] for el in captured["elements"] if el["kind"] == "menu"][:200],
                                        "tabs": [el["label"] for el in captured["elements"] if el["kind"] == "tab"][:100],
                                        "buttons": [el["label"] for el in captured["elements"] if el["kind"] == "button"][:100]}
                    report["screen"]["top_bar"] = _area_labels(captured, "Top bar")
                    report["screen"]["side_menu"] = _area_labels(captured, "Side menu")
                    mod = None
                    if module:
                        mod = open_module(page, ctx, captured, module)
                        mod_shot = None
                        if mod.get("captured"):
                            mod_shot = folder / f"{stamp}-module.png"
                            mod["page"].screenshot(path=str(mod_shot), full_page=True)
                            page = mod["page"]
                        got = mod.get("captured") or {"elements": []}
                        report["module"] = {k: v for k, v in mod.items() if k not in ("captured", "page")}
                        if mod.get("captured"):
                            report["module"].update({
                                "screenshot": str(mod_shot), "frames": got.get("frames", []),
                                "top_bar": _area_labels(got, "Top bar"), "side_menu": _area_labels(got, "Side menu"),
                                "other_menus": [e["label"] for e in got["elements"] if e["kind"] == "menu"
                                                and e.get("section") not in ("Top bar", "Side menu")][:100]})
                    if jobs and mod and mod.get("captured"):
                        report["jobs"] = pick_jobs(mod["page"], **jobs)
                    _drop_unreviewed_home(db, smap)
                    run = esm.save_snapshot(db, smap, first_look_snapshot(captured, smap.streams or [], mod),
                                            source="explorer", started_by_name=started_by)
                    report["run_id"] = run.id
                    for key, path in (("home", shot), (f"module:{module}", (mod or {}).get("captured") and mod_shot)):
                        scr = db.query(ErpMapScreen).filter_by(map_id=smap.id, key=key).first()
                        if scr and path:
                            scr.screenshot_path = str(path)
                    db.commit()
            except Exception as exc:  # noqa: BLE001 - reported, never left half-done silently
                logger.exception("explorer first look failed")
                report["error"] = report["error"] or f"{type(exc).__name__}: {str(exc)[:300]}"
            finally:
                report["_signing_out"] = True
                if guard.logged_in:
                    # Always end the explorer's own session, even after an error: a session left open
                    # makes the next login ask to "kill the other session".
                    try:
                        tabs = [page] + [x for x in ctx.pages if x is not page and not x.is_closed()]
                        report["logged_out"] = any(do_logout(t) for t in tabs if not t.is_closed())
                    except Exception:  # noqa: BLE001
                        report["logged_out"] = False
                report["blocked_requests"] = guard.blocked
                report["non_get_requests"] = guard.posts
                try:
                    ctx.close()
                    browser.close()
                except Exception:  # noqa: BLE001
                    pass

    report.pop("_signing_out", None)
    if report["error"] and not report.get("run_id"):
        run = ErpMapRun(map_id=smap.id, source="explorer", scope="First look (home screen after login)",
                        status="failed", started_at=datetime.now(timezone.utc), finished_at=datetime.now(timezone.utc),
                        counts={}, blocked_skipped=len(guard.blocked), error=report["error"][:2000],
                        started_by_name=started_by)
        db.add(run)
        db.commit()
        report["run_id"] = run.id
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{stamp}-report.json").write_text(json.dumps(report, indent=2))
    return report
