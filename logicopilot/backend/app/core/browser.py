"""Server-side browser engine for the ERP web recorder + headless playback.

A recording session runs a real Chromium (Playwright) inside a dedicated worker
thread that owns the browser for its whole life. Requests submit callables onto the
thread's queue and wait for the result — this keeps one browser alive across many
HTTP requests without fighting FastAPI's event loop or Playwright's thread-affinity.

The frontend polls /screenshot to show the live page and relays clicks/typing by
coordinate; we capture the DOM element under the cursor to build a replayable CSS
selector. Saved steps are replayed headlessly by `play_steps`.
"""

import base64
import logging
import pathlib
import queue
import re
import threading
import uuid
import weakref

from app.core import job_papers, repeat_steps, row_match

logger = logging.getLogger(__name__)


def _page_load_timeout_ms() -> int:
    """How long to wait for an ERP page to load - ERP_PAGE_LOAD_TIMEOUT_MS, 90s by default.

    Was 45000 written out in seven places. Two production runs died on it within twenty
    minutes on 11 Dec 2026 while the same ERP was taking 61.7s and 37.8s to answer single
    clicks on another job: the site was crawling, not down. Read per call so a server can be
    changed without a deploy, and never allowed below the old 45s.
    """
    try:
        from app.core.config import get_settings

        return max(45000, int(getattr(get_settings(), "erp_page_load_timeout_ms", 90000)))
    except Exception:  # noqa: BLE001 - a missing setting must never stop an ERP run
        return 90000


# How old an abandoned browser scratch directory must be before we delete it. Long enough that
# a run in progress is never touched (a run is capped at MAX_RUN_SECONDS).
_STALE_TMP_AGE_SECONDS = 2 * 60 * 60

# How many tabs get their title read on each poll. Every tab is still listed; beyond this
# many, the URL identifies it — title() evaluates JS per tab and would stall the poll loop.
_TITLE_LIMIT = 12


def sweep_stale_browser_tmp() -> int:
    """Delete orphaned Playwright/Chromium scratch directories from /tmp. Returns how many.

    Playwright removes its own temp directory when the driver exits normally — but not when the
    process is killed, and a `pm2 restart` mid-run does exactly that. Left alone these
    accumulate silently: 289 of them built up here and helped fill a 97 GB disk to 100%, which
    took Postgres down with it. A try/finally cannot help, because SIGKILL never runs it, so
    the only reliable cleanup is sweeping stale ones before we start a new run.
    """
    import shutil
    import tempfile
    import time as _t
    from pathlib import Path

    tmp = Path(tempfile.gettempdir())
    cutoff = _t.time() - _STALE_TMP_AGE_SECONDS
    removed = 0
    for pattern in ("playwright*", "org.chromium.Chromium.scoped_dir*"):
        for path in tmp.glob(pattern):
            try:
                if path.stat().st_mtime > cutoff:
                    continue  # recent — could belong to a run happening right now
                shutil.rmtree(path, ignore_errors=True) if path.is_dir() else path.unlink(missing_ok=True)
                removed += 1
            except Exception:  # noqa: BLE001 — best effort; never break a run over cleanup
                pass
    if removed:
        logger.info("Swept %d stale browser temp dir(s) from %s", removed, tmp)
    return removed


VIEWPORT = {"width": 1280, "height": 800}
# One press of the recorder's scroll button. Just under a screen so a couple of rows stay
# visible across the jump — scrolling a whole viewport loses your place on a long ERP form.
SCROLL_STEP_PX = 600
# How long a replayed step waits for its element to appear. Generous on purpose: an ERP menu
# drawn by script after login can take a couple of seconds, and declaring it missing at 8s
# turns a slow screen into a failed replay.
REPLAY_WAIT_MS = 20000
# How long a marked success check (the ERP job-number box) is waited for before the entry is
# reported "check the ERP" - a branch login running several entries at once is slow to fill it.
SUCCESS_CHECK_WAIT_S = 60
# How long a step's "must see" text (e.g. "Excel Uploaded Successfully.") is waited for after
# that step before the entry is reported Failed. A step's own must_see_wait overrides it.
MUST_SEE_WAIT_S = 60
_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)

# JS: describe the element at a point + build a robust CSS selector.
_ELEMENT_JS = r"""
([x, y]) => {
  function css(e) {
    if (e.id) return '#' + CSS.escape(e.id);
    // aria-label/alt/title added alongside the original three: an <img> close icon with no
    // id/name/testid carries nothing functional, but its own alt/title text (or an
    // aria-label on a button) is still a far more stable identity than its position in the
    // page - and costs nothing to check first. ONLY when it actually identifies this one
    // element uniquely, though - "Close" (a title/alt every dialog's own close icon in a
    // shared window-chrome library carries identically) matched several elements on a real
    // page, and every one of the force-click/el.click()/mousedown-mouseup-click/Escape
    // attempts built on top of it "succeeded" against whichever one happened to be the
    // first visible match - the WRONG popup's close icon, not the one actually on screen -
    // while the real, visible dialog never closed. A generic attribute value is worse than
    // no attribute at all if it is not unique; the ancestor-anchored positional path below
    // at least scopes to the one container actually open right now.
    for (const a of ['name','data-testid','placeholder','aria-label','alt','title']) {
      const v = e.getAttribute && e.getAttribute(a);
      if (!v) continue;
      const cand = e.tagName.toLowerCase() + '[' + a + '="' + CSS.escape(v) + '"]';
      try {
        if (document.querySelectorAll(cand).length === 1) return cand;
      } catch (err) { /* fall through to the next candidate */ }
    }
    // nth-of-type path, anchored to the NEAREST ANCESTOR WITH AN ID if one turns up within
    // the walk (bounded depth, widened from 6 to 10 to give this a real chance of finding
    // one). Two dialogs built from the same generic template - a close "X" wrapped in its
    // own one-cell <table>, the common ASP.NET/Telerik chrome pattern - produce byte-
    // IDENTICAL unanchored nth-of-type paths from wherever the walk stops, so this selector
    // matched every lookalike icon on the page, not just the one dialog it was recorded
    // against. Found live: a recorded "Close" click on one dialog's icon worked while the
    // Super Admin tested it by hand (only that one dialog was open), then during a real job
    // run a DIFFERENT, structurally-identical icon was the first visible match instead - the
    // click still reported "ok", it just closed the wrong thing. Stopping at the nearest
    // ancestor id scopes the match to that one container instead of every page-wide
    // lookalike; when no ancestor has an id at all this produces exactly the same selector
    // as before.
    //
    // 10 still was not enough: a real DevTools-traced path on this same ERP
    // (img -> td -> tbody -> table -> td -> tr -> table -> td -> tr -> table -> tbody -> tr
    // -> td -> table -> div -> div -> #WinCommon_container) put the nearest ancestor id 16
    // levels up from the clicked image - the walk gave up at 10 and fell all the way through
    // to the exact same unanchored path this fix exists to avoid. Raised to 30: old,
    // table-heavy window-chrome markup like this one nests far deeper than a typical modern
    // page, and the cost of searching further is negligible against the cost of silently
    // falling back to an ambiguous selector again.
    let node = e, parts = [];
    while (node && node.nodeType === 1 && parts.length < 30 && node.tagName.toLowerCase() !== 'body' && node.tagName.toLowerCase() !== 'html') {
      if (node !== e && node.id) {
        parts.unshift('#' + CSS.escape(node.id));
        return parts.join(' > ');
      }
      let sel = node.tagName.toLowerCase();
      const p = node.parentNode;
      if (p && p.children) {
        const same = Array.from(p.children).filter(c => c.tagName === node.tagName);
        if (same.length > 1) sel += ':nth-of-type(' + (same.indexOf(node) + 1) + ')';
      }
      parts.unshift(sel);
      node = node.parentNode;
    }
    return parts.join(' > ');
  }
  // Best human label for an input, resolved within its own document.
  function humanLabel(e, doc) {
    try {
      const parts = [];
      if (e.id) {
        const lab = doc.querySelector('label[for="' + CSS.escape(e.id) + '"]');
        if (lab) parts.push(lab.innerText);
      }
      let p = e.closest && e.closest('label');
      if (p) parts.push(p.innerText);
      for (const a of ['aria-label','placeholder','name','title']) {
        const v = e.getAttribute && e.getAttribute(a);
        if (v) parts.push(v);
      }
      let prev = e.previousElementSibling;
      if (prev && prev.innerText) parts.push(prev.innerText);
      const cell = e.closest && e.closest('td, .form-group, .field, div');
      if (cell) {
        const lab = cell.querySelector && cell.querySelector('label, .label, th');
        if (lab && lab.innerText) parts.push(lab.innerText);
      }
      return parts.map(s => (s || '').replace(/\s+/g, ' ').trim()).filter(Boolean).join(' | ').slice(0, 160);
    } catch (err) { return ''; }
  }

  // Descend through same-origin (nested) iframes so we detect the REAL element the
  // user pointed at, not the <iframe> wrapping it. `frames` records the iframe chain
  // (top -> innermost) so playback can target the right frame.
  let doc = document, cx = x, cy = y, frames = [], guard = 0;
  let el = doc.elementFromPoint(cx, cy);
  while (el && el.tagName === 'IFRAME' && guard++ < 6) {
    let idoc = null;
    try { idoc = el.contentDocument; } catch (err) { idoc = null; }
    if (!idoc) break;  // cross-origin iframe: cannot pierce
    frames.push(css(el));
    const rect = el.getBoundingClientRect();
    const win = el.ownerDocument.defaultView;
    const st = win.getComputedStyle(el);
    cx = cx - rect.left - (parseFloat(st.borderLeftWidth) || 0) - (parseFloat(st.paddingLeft) || 0);
    cy = cy - rect.top - (parseFloat(st.borderTopWidth) || 0) - (parseFloat(st.paddingTop) || 0);
    doc = idoc;
    el = doc.elementFromPoint(cx, cy);
  }
  // A touch is not pixel-perfect, and a 1px gap between two controls returns nothing at all.
  // Feel around the point before giving up: the recorder used to record a step with an EMPTY
  // selector here, which looks like a click in the list but matches nothing on playback.
  if (!el) {
    const ring = [[0,-6],[0,6],[-6,0],[6,0],[-6,-6],[6,-6],[-6,6],[6,6],[0,-12],[0,12],[-12,0],[12,0]];
    for (const [dx, dy] of ring) {
      const probe = doc.elementFromPoint(cx + dx, cy + dy);
      if (probe && probe.tagName && probe.tagName.toLowerCase() !== 'html' &&
          probe.tagName.toLowerCase() !== 'body') { el = probe; break; }
    }
  }
  if (!el) return null;

  // Pierce OPEN shadow roots. A web component keeps its real input behind a shadow
  // boundary and elementFromPoint stops at the HOST, so touching the field used to return
  // the custom element - neither a value field nor a click target. The recorder saw nothing
  // usable for a control the user plainly pressed, which is the long-standing "touch records
  // nothing / does not match what I pressed" complaint. Playwright CSS does pierce open
  // shadow roots, so a selector built from the inner element still replays.
  let sguard = 0;
  while (el && el.shadowRoot && sguard++ < 6) {
    let inner = null;
    try { inner = el.shadowRoot.elementFromPoint(cx, cy); } catch (err) { inner = null; }
    if (!inner || inner === el) break;
    el = inner;
  }
  // A label sits in the same tree as its field, which for a shadow input is the shadow root,
  // not the document - look it up there or humanLabel finds nothing.
  try {
    const root = el.getRootNode && el.getRootNode();
    if (root && root.querySelector) doc = root;
  } catch (err) { /* keep the document we had */ }

  const tag = el.tagName.toLowerCase();
  const itype = (el.getAttribute ? (el.getAttribute('type') || '') : '').toLowerCase();
  const BUTTONISH = ['submit', 'button', 'reset', 'image'];
  // A button/submit is a CLICK target, never a value field.
  const is_button = tag === 'button' || (tag === 'input' && BUTTONISH.includes(itype));
  const is_select = tag === 'select';
  // Only text-entry inputs open the value popup; checkbox/radio/file are click targets.
  const is_input =
    (tag === 'input' || tag === 'textarea') &&
    !is_button && itype !== 'checkbox' && itype !== 'radio' && itype !== 'file';
  // A React/Vue dropdown - react-select, MUI, Chakra - is a stack of divs. The thing that
  // LOOKS like the field is a value-container, and its options live in a menu rendered
  // elsewhere with generated ids like #react-select-2-option-1 that change on every mount.
  // Recording either of those verbatim gives a step that breaks tomorrow. Resolve both back
  // to the CONTROL, and hand the option's TEXT over as the value instead of its id.
  // Is this thing actually clickable, and if so WHAT should the step target? An icon in a
  // nav bar is an <img> inside an <a>: clicking the image works, but recording the image's
  // nth-of-type path is brittle, and judging "clickable" from the tag alone calls it text.
  // Walk up to the real interactive element instead. `cursor: pointer` is the signal a site
  // uses to tell a person something is clickable, so it is the right signal here too.
  function clickableAncestor(e) {
    // TWO passes, and the order matters. `cursor: pointer` is INHERITED, so an icon inside a
    // clickable menu item reports pointer itself - a single pass returns the <img> and the
    // recorded step depends on that image's position in the markup. Look for something
    // genuinely interactive first; only if there is none does the cursor decide.
    function real(n) {
      const tg = n.tagName.toLowerCase();
      const role = (n.getAttribute && n.getAttribute('role')) || '';
      const ity = ((n.getAttribute && n.getAttribute('type')) || '').toLowerCase();
      if (tg === 'a' || tg === 'button') return true;
      if (tg === 'input' && ['submit','button','reset','image'].includes(ity)) return true;
      if (['button','menuitem','tab','link','option','checkbox','radio'].includes(role)) return true;
      if (n.onclick || (n.getAttribute && n.getAttribute('onclick'))) return true;
      if (tg === 'li' && n.closest &&
          n.closest('nav,[role=menu],[role=menubar],[class*=menu],[class*=nav]')) return true;
      return false;
    }
    let n = e, guard = 0;
    while (n && n.nodeType === 1 && guard++ < 7) {
      if (real(n)) return n;
      n = n.parentElement;
    }
    // Nothing declared itself interactive. Fall back to the cursor, but take the OUTERMOST
    // element that still shows a pointer - that is the thing a person is aiming at.
    n = e; guard = 0;
    let best = null;
    while (n && n.nodeType === 1 && guard++ < 7) {
      try {
        if (n.ownerDocument.defaultView.getComputedStyle(n).cursor === 'pointer') best = n;
        else if (best) break;
      } catch (err) {}
      n = n.parentElement;
    }
    return best;
  }
  const clickTarget = clickableAncestor(el);

  const WIDGET_CONTROL = '[class*="-control"],[class*="select__control"],.select2-selection,' +
                         '.ui-selectmenu-button,[role="combobox"],[class*="MuiSelect"],[class*="dropdown-toggle"]';
  const WIDGET_OPTION  = '[class*="-option"],[class*="select__option"],[role="option"],' +
                         '.select2-results__option,.ui-menu-item,[class*="MuiMenuItem"]';
  // A widget control almost never has an id, so css() falls back to a positional path like
  // `div > div > div > div:nth-of-type(1) > div:nth-of-type(2)` — which breaks the moment the
  // page renders one wrapper more or fewer. But these widgets DO carry a stable class:
  // react-select emits `react-select__control` (from classNamePrefix), select2 emits
  // `select2-selection`, jQuery UI `ui-selectmenu-button`. Those are hand-authored and
  // survive rebuilds, unlike the emotion hashes beside them (`css-19bb58m`), which do not.
  // Prefer the stable class, scoped to the nearest identified ancestor so a screen with
  // several dropdowns stays unambiguous.
  function widgetSelector(n) {
    const cls = (n.className || '').toString().trim().split(/\s+/).filter(Boolean);
    const stable =
      cls.find(c => !/^css-/.test(c) && /(^|[-_])control$/.test(c)) ||
      cls.find(c => /select2-selection|ui-selectmenu-button|dropdown-toggle|MuiSelect/.test(c));
    if (!stable) return css(n);
    let sel = '.' + CSS.escape(stable);
    let a = n.parentElement, guard = 0;
    while (a && guard++ < 6) {
      if (a.id) { sel = '#' + CSS.escape(a.id) + ' ' + sel; break; }
      a = a.parentElement;
    }
    return sel;
  }

  let widget_role = '', option_text = '', control_selector = '';
  const optNode = el.closest && el.closest(WIDGET_OPTION);
  if (optNode) {
    widget_role = 'option';
    option_text = (optNode.innerText || '').trim().slice(0, 120);
    // the control this menu belongs to: the only one on screen with an open menu
    const ctl = doc.querySelector('[class*="-control"],[class*="select__control"],[role="combobox"]');
    control_selector = ctl ? widgetSelector(ctl) : '';
  } else {
    const ctlNode = el.closest && el.closest(WIDGET_CONTROL);
    if (ctlNode) {
      widget_role = 'control';
      control_selector = widgetSelector(ctlNode);
    }
  }
  return {
    tag,
    selector: css(el),
    frames,
    text: (el.innerText || el.value || '').trim().slice(0, 80),
    input_type: itype,
    is_select,
    is_input,
    is_button,
    label: (is_input || is_select) ? humanLabel(el, doc) : '',
    options: is_select ? Array.from(el.options).map(o => o.textContent.trim()) : null,
    widget_role,          // '' | 'control' | 'option'
    option_text,          // when an option was touched: what it says
    control_selector,     // the stable element a step should target
    // Decided from the live page, not from the tag name.
    is_clickable: !!clickTarget,
    click_selector: css(clickTarget || el),
    click_text: clickTarget ? (clickTarget.innerText || clickTarget.getAttribute('aria-label')
                               || clickTarget.getAttribute('title') || '').trim().slice(0, 60) : '',
    // WHERE INSIDE THE ELEMENT the person pressed, as a fraction of its width and height.
    //
    // Replaying a click means clicking an element, and Playwright clicks the CENTRE of it. For
    // a table row that is the middle column - which on a results grid is often a link, so a
    // double-click meant to open the row navigated away to another site instead. Where the
    // Super Admin actually pressed was thrown away.
    //
    // A fraction rather than pixels because a grid is not the same width twice: 0.18 across
    // stays on the same column when the table is wider, where "120px from the left" does not.
    // Clamped away from the very edge, since a click exactly on a border can miss the element.
    click_fx: (() => {
      const r = (clickTarget || el).getBoundingClientRect();
      if (!r.width) return null;
      return Math.min(0.98, Math.max(0.02, (cx - r.left) / r.width));
    })(),
    click_fy: (() => {
      const r = (clickTarget || el).getBoundingClientRect();
      if (!r.height) return null;
      return Math.min(0.98, Math.max(0.02, (cy - r.top) / r.height));
    })(),
    // What the element said at the moment it was touched. A row is found again by this rather
    // than by its position in the table, so a search returning a different number of results
    // cannot open a different job.
    click_in_text: ((clickTarget || el).innerText || '').replace(/\s+/g, ' ').trim().slice(0, 120),
    // A tickbox is not a button: pressing one TOGGLES it, so replaying a recorded press against
    // a box that is already ticked turns it OFF. These select which sheets get imported, so a
    // silent un-tick is wrong data rather than a visible failure. Report what it is and the
    // state it is in NOW - before this press - so the recorder can store the state the step
    // should leave it in instead of "press this again".
    is_toggle: (() => {
      const c = clickTarget || el;
      const ty = (c.getAttribute && (c.getAttribute('type') || '')).toLowerCase();
      if (c.tagName === 'INPUT' && (ty === 'checkbox' || ty === 'radio')) return ty;
      const r = (c.getAttribute && c.getAttribute('role') || '').toLowerCase();
      return (r === 'checkbox' || r === 'radio') ? r : null;
    })(),
    checked_now: (() => {
      const c = clickTarget || el;
      if (typeof c.checked === 'boolean') return c.checked;
      const a = c.getAttribute && c.getAttribute('aria-checked');
      return a == null ? null : a === 'true';
    })(),
  };
}
"""


# JS: after typing into a type-ahead field, collect the visible suggestion strings.
# Searches both the field's own (iframe) document and the top document, since some
# autocompletes render their dropdown in either place.
_SUGGEST_JS = r"""
([x, y]) => {
  let doc = document, cx = x, cy = y, guard = 0;
  let el = doc.elementFromPoint(cx, cy);
  while (el && el.tagName === 'IFRAME' && guard++ < 6) {
    let idoc = null;
    try { idoc = el.contentDocument; } catch (e) { idoc = null; }
    if (!idoc) break;
    const r = el.getBoundingClientRect();
    const st = el.ownerDocument.defaultView.getComputedStyle(el);
    cx = cx - r.left - (parseFloat(st.borderLeftWidth) || 0) - (parseFloat(st.paddingLeft) || 0);
    cy = cy - r.top - (parseFloat(st.borderTopWidth) || 0) - (parseFloat(st.paddingTop) || 0);
    doc = idoc; el = doc.elementFromPoint(cx, cy);
  }
  const SPECIFIC = [
    '[role=option]', '[class*=option]', '[class*=result]', '[class*=suggest]',
    '.tt-suggestion', '.select2-results__option', '.ui-menu-item',
    '.dropdown-menu li', '.dropdown-item', 'ul[class*=autocomplete] li', 'li.ui-menu-item'
  ].join(',');
  function collect(d, sel) {
    const out = [], seen = new Set();
    try {
      d.querySelectorAll(sel).forEach(e => {
        const r = e.getBoundingClientRect();
        const vis = r.width > 0 && r.height > 0 && e.offsetParent !== null;
        const t = (e.innerText || e.textContent || '').replace(/\s+/g, ' ').trim();
        if (vis && t && t.length < 160 && !seen.has(t)) { seen.add(t); out.push(t); }
      });
    } catch (err) { /* ignore */ }
    return out;
  }
  let out = collect(doc, SPECIFIC);
  if (doc !== document) out = out.concat(collect(document, SPECIFIC));
  if (!out.length) { out = collect(doc, 'li'); if (doc !== document) out = out.concat(collect(document, 'li')); }
  // de-dupe preserving order
  const seen = new Set(); const res = [];
  for (const t of out) { if (!seen.has(t)) { seen.add(t); res.push(t); } }
  return res.slice(0, 15);
}
"""

# JS: enumerate every interactive/clickable element on the page (and same-origin
# iframes) — buttons, links, submit inputs, role=button, onclick handlers, selects.
# Used by "Capture events" and by the AI takeover during playback.
# JS: count editable vs locked (disabled/readonly) form fields on the page + iframes,
# plus the visible text. Used to detect "the form locked after entering a value" — the
# generic signal for a duplicate/blocked entry (no field names or messages hardcoded).
_FIELD_STATE_JS = r"""
() => {
  const SKIP = ['hidden','submit','button','reset','image','checkbox','radio','file'];
  function collect(doc) {
    let editable = 0, locked = 0, text = "";
    try {
      doc.querySelectorAll('input,select,textarea').forEach(e => {
        const t = ((e.getAttribute && e.getAttribute('type')) || '').toLowerCase();
        if (SKIP.includes(t)) return;
        const r = e.getBoundingClientRect();
        if (!(r.width > 0 && r.height > 0)) return;  // visible fields only
        editable++;
        if (e.disabled || e.readOnly || e.getAttribute('aria-disabled') === 'true') locked++;
      });
    } catch (err) { /* cross-origin */ }
    try { text = (doc.body ? doc.body.innerText : '').replace(/\s+/g, ' ').trim(); } catch (e) {}
    let ifr = [];
    try { ifr = Array.from(doc.querySelectorAll('iframe')); } catch (e) {}
    for (const f of ifr) {
      let idoc = null;
      try { idoc = f.contentDocument; } catch (e) { idoc = null; }
      if (idoc) { const s = collect(idoc); editable += s.editable; locked += s.locked; text += ' ' + s.text; }
    }
    return { editable, locked, text: text.slice(0, 1800) };
  }
  return collect(document);
}
"""


_EVENTS_JS = r"""
() => {
  function css(e) {
    if (e.id) return '#' + CSS.escape(e.id);
    // Kept identical to _ELEMENT_JS's own css() (see its comments there) - aria-label/alt/
    // title as extra identity signals ONLY when unique on the page, then an ancestor-id-
    // anchored positional path rather than an unanchored one, so a step recorded through
    // this "everything clickable" overlay is exactly as robust as one recorded by pointing
    // at a single element.
    for (const a of ['name','data-testid','placeholder','aria-label','alt','title']) {
      const v = e.getAttribute && e.getAttribute(a);
      if (!v) continue;
      const cand = e.tagName.toLowerCase() + '[' + a + '="' + CSS.escape(v) + '"]';
      try {
        if (document.querySelectorAll(cand).length === 1) return cand;
      } catch (err) { /* fall through to the next candidate */ }
    }
    let node = e, parts = [];
    while (node && node.nodeType === 1 && parts.length < 30 && node.tagName.toLowerCase() !== 'body' && node.tagName.toLowerCase() !== 'html') {
      if (node !== e && node.id) {
        parts.unshift('#' + CSS.escape(node.id));
        return parts.join(' > ');
      }
      let sel = node.tagName.toLowerCase();
      const p = node.parentNode;
      if (p && p.children) {
        const same = Array.from(p.children).filter(c => c.tagName === node.tagName);
        if (same.length > 1) sel += ':nth-of-type(' + (same.indexOf(node) + 1) + ')';
      }
      parts.unshift(sel);
      node = node.parentNode;
    }
    return parts.join(' > ');
  }
  // Everything a person can press. Checkboxes, radios and file inputs were missing, which is
  // why an import dialog - a file box and one checkbox per sheet - came back almost empty.
  const SEL = 'button, a[href], input[type=submit], input[type=button], input[type=image],' +
              'input[type=checkbox], input[type=radio], input[type=file],' +
              '[role=button], [role=menuitem], [role=option], [role=tab], select, [onclick]';
  // A dialog sits on top of a busy screen. Anything inside one is what the user is looking at,
  // so it is collected first and shown first.
  const DIALOG = '[role=dialog],[class*=modal],[class*=popup],[class*=dialog],' +
                 '[id*=Popup],[id*=popup],[id*=Modal],[id*=modal]';
  // A checkbox has no text of its own. Read its label the way a person does.
  function labelFor(e, doc) {
    const bits = [];
    try {
      if (e.id) {
        const l = doc.querySelector('label[for="' + CSS.escape(e.id) + '"]');
        if (l && l.innerText) bits.push(l.innerText);
      }
      const own = e.closest && e.closest('label');
      if (own && own.innerText) bits.push(own.innerText);
      let sib = e.nextSibling, hops = 0;
      while (sib && hops++ < 3) {
        const txt = (sib.nodeType === 3 ? sib.textContent : (sib.innerText || '')) || '';
        if (txt.trim()) { bits.push(txt); break; }
        sib = sib.nextSibling;
      }
      for (const a of ['aria-label', 'title', 'value', 'name']) {
        const v = e.getAttribute && e.getAttribute(a);
        if (v) bits.push(v);
      }
    } catch (err) { /* fall through to whatever was gathered */ }
    // The same words often arrive twice - once from label[for] and once as the next sibling -
    // which listed as "ITEMS ITEMS". Keep the first of each.
    const seenBits = new Set();
    const kept = [];
    for (const raw of bits) {
      const v = (raw || '').replace(/\s+/g, ' ').trim();
      if (!v || seenBits.has(v.toLowerCase())) continue;
      seenBits.add(v.toLowerCase());
      kept.push(v);
    }
    return kept.join(' ').slice(0, 70);
  }
  // A file box usually has no label of its own. The sentence it sits in is what a person reads
  // ("Step1: Select the appropriate .XLSX file to uploaded"), so use that rather than a blank row.
  function nearbyText(e) {
    let n = e.parentElement, guard = 0;
    while (n && guard++ < 3) {
      const txt = (n.innerText || '').replace(/\s+/g, ' ').trim();
      if (txt) return txt.slice(0, 70);
      n = n.parentElement;
    }
    return '';
  }
  const out = [], seen = new Set();
  function collect(doc, frames) {
    let els = [];
    try { els = Array.from(doc.querySelectorAll(SEL)); } catch (e) { return; }
    for (const e of els) {
      const r = e.getBoundingClientRect();
      if (!(r.width > 0 && r.height > 0 && e.offsetParent !== null)) continue;
      // offsetParent !== null only catches display:none. A closed popup that this ERP's
      // shell keeps laid out at all times (a "pick from list" dialog, present on nearly
      // every screen, only ever toggled with visibility/opacity rather than display) has a
      // real bounding box and a real offsetParent while it is closed - so it passed the
      // check above and kept getting offered to the AI as a plausible click on screens that
      // had nothing to do with it, on more than one job, at completely different points in
      // completely different runs. Its own #DBList1_BtnOk "Apply" button was the one that
      // came up both times. Playwright's own click() already refuses it ("element is not
      // visible") - matching that same check here means the AI is never even offered it.
      const cs = e.ownerDocument.defaultView.getComputedStyle(e);
      if (cs.visibility === 'hidden' || parseFloat(cs.opacity) === 0) continue;
      const tag = e.tagName.toLowerCase();
      const ity = ((e.getAttribute && e.getAttribute('type')) || '').toLowerCase();
      let text = (e.innerText || (e.getAttribute && (e.getAttribute('aria-label') || e.getAttribute('title'))) || '').replace(/\s+/g, ' ').trim().slice(0, 70);
      // A tick box, a radio or a file box says nothing about itself; read its label instead.
      if (!text || ['checkbox', 'radio', 'file'].includes(ity)) text = labelFor(e, doc) || text;
      if (!text) text = (e.value || '').replace(/\s+/g, ' ').trim().slice(0, 70);
      if (!text) text = nearbyText(e) || (ity ? ity + ' input' : tag);
      const sel = css(e);
      const key = frames.join('>') + '|' + sel + '|' + text;
      if (seen.has(key)) continue;
      seen.add(key);
      const in_dialog = !!(e.closest && e.closest(DIALOG));
      out.push({ tag, text, selector: sel, frames, input_type: ity, in_dialog });
      // Was 50, which a single ERP screen behind a modal uses up on its own - so the modal's
      // own controls never got collected. High enough now that nothing real is dropped.
      if (out.length >= 400) return;
    }
    let ifr = [];
    try { ifr = Array.from(doc.querySelectorAll('iframe')); } catch (e) { ifr = []; }
    for (const f of ifr) {
      let idoc = null;
      try { idoc = f.contentDocument; } catch (e) { idoc = null; }
      if (idoc) collect(idoc, frames.concat([css(f)]));
    }
  }
  collect(document, []);
  // What is inside the open dialog goes first: it is what the user is looking at.
  out.sort((a, b) => (b.in_dialog ? 1 : 0) - (a.in_dialog ? 1 : 0));
  return out;
}
"""


# Scroll the page by `dy` pixels (negative = up).
#
# Plain window.scrollBy is not enough for the ERPs we drive. A Logi-Sys / ASP.NET screen
# usually puts the whole form inside a fixed-height <div> with overflow-y:auto, so the
# window itself never scrolls and the button would appear dead. So: try the window, and if
# it did not actually move, scroll the largest genuinely-scrollable element on the page
# instead. Reports what moved and where it ended up so the recorder can label the step.
_SCROLL_JS = r"""
([dy]) => {
  // Collect everything on the page that can scroll, then move the biggest one that can
  // still travel the way we were asked to go.
  //
  // Guessing "the window scrolls" is wrong on most ERP screens. A Logi-Sys / ASP.NET entry
  // form is usually a fixed-height <div> with its own scrollbar, or lives inside an iframe,
  // and quite often the <body> is TALLER than the viewport while still refusing to scroll
  // because it is overflow:hidden. So we never assume - we look.
  const cands = [];
  let blocked = 0;   // frames we are not allowed to look inside (cross-origin)

  function addWindow(w, d, area) {
    try {
      const max = Math.round((d.documentElement ? d.documentElement.scrollHeight : 0) - w.innerHeight);
      if (max > 1) cands.push({
        kind: 'window', area: area, max: max,
        get: () => Math.round(w.scrollY || 0),
        set: (v) => w.scrollTo(0, v),
      });
    } catch (e) { /* cross-origin frame - not ours to scroll */ }
  }

  // Elements, shadow roots and nested frames under one root. A root is a document or a
  // shadow root - component libraries (and any web component) hide their scrollable panel
  // inside a shadow root, where a plain querySelectorAll on the document cannot see it.
  function scanRoot(root, w, area, depth) {
    if (depth > 5) return;
    let els = [];
    try { els = root.querySelectorAll('*'); } catch (e) { return; }
    for (const el of els) {
      if (el.shadowRoot) scanRoot(el.shadowRoot, w, area, depth + 1);
      const range = el.scrollHeight - el.clientHeight;
      if (range <= 4) continue;
      let st;
      // Styles must be read from the element's OWN window, not the top one.
      try { st = ((el.ownerDocument && el.ownerDocument.defaultView) || w).getComputedStyle(el); }
      catch (e) { continue; }
      if (!st || !/(auto|scroll|overlay)/.test(st.overflowY)) continue;
      const r = el.getBoundingClientRect();
      if (r.width < 40 || r.height < 40) continue;      // ignore tiny widgets
      cands.push({
        kind: 'element', area: r.width * r.height, max: Math.round(range),
        get: () => Math.round(el.scrollTop),
        set: (v) => { el.scrollTop = v; },
      });
    }
    let frames = [];
    try { frames = root.querySelectorAll('iframe,frame'); } catch (e) { frames = []; }
    for (const f of frames) {
      let fd = null, fw = null;
      try { fd = f.contentDocument; fw = f.contentWindow; } catch (e) { fd = null; }
      if (!fd || !fw) { blocked++; continue; }           // cross-origin - a wheel may still work
      const fr = f.getBoundingClientRect();
      walkDoc(fd, fw, Math.max(fr.width * fr.height, 1), depth + 1);
    }
  }

  function walkDoc(d, w, area, depth) {
    if (depth > 5) return;
    addWindow(w, d, area);
    scanRoot(d, w, area, depth);
  }

  walkDoc(document, window, window.innerWidth * window.innerHeight, 0);
  if (!cands.length) {
    return {mode: 'none', y: 0, max: 0, moved: 0, found: 0, movable: 0, blocked: blocked};
  }

  // Something already at the end cannot take us further - try those first.
  const canMove = (c) => dy > 0 ? c.get() < c.max - 1 : c.get() > 1;
  // How much of this request a container could actually absorb. An ERP page is often a
  // few pixels taller than the screen while the form itself sits in an iframe or a panel:
  // by area the outer page wins, but it can only creep a few pixels and the form never
  // moves - which reads as a dead button. Whatever can take the whole scroll goes first,
  // and area only breaks ties.
  const travel = (c) => dy > 0 ? Math.min(c.max - c.get(), Math.abs(dy))
                               : Math.min(c.get(), Math.abs(dy));
  const byUse = (a, b) => (travel(b) - travel(a)) || (b.area - a.area);
  const byArea = (a, b) => b.area - a.area;
  const movable = dy === 0 ? [] : cands.filter(canMove);
  const pool = movable.slice().sort(byUse)
      .concat(cands.filter((c) => movable.indexOf(c) < 0).sort(byArea));

  if (dy === 0) {                                  // report only, move nothing
    const t = pool[0];
    return {mode: t.kind, y: t.get(), max: t.max, moved: 0,
            found: cands.length, movable: movable.length, blocked: blocked};
  }

  // Try each in turn and VERIFY it moved. A container can look scrollable and refuse to
  // budge - most often the window itself, on a page whose <body> is tall but locked, with
  // the real scrollbar on a panel inside it. Trusting the first candidate is what made the
  // buttons appear dead; proving the movement is what makes this reliable.
  for (const t of pool) {
    const was = t.get();
    t.set(was + dy);
    const now = t.get();
    if (now !== was) {
      return {mode: t.kind, y: now, max: t.max, moved: now - was,
              found: cands.length, movable: movable.length, blocked: blocked};
    }
  }
  const t = pool[0];
  return {mode: t.kind, y: t.get(), max: t.max, moved: 0,
          found: cands.length, movable: movable.length, blocked: blocked};
}
"""


def _do_scroll(page, dy: int) -> dict:
    """Scroll the live page and give the lazy-loaded content a moment to render.

    Two attempts, because ERP screens scroll in more ways than one:
      1. Find the real scroll container in JS and move it. Handles the window, a fixed-height
         panel, and anything inside a same-origin iframe.
      2. If that shifted nothing, send a REAL mouse wheel at the middle of the screen. Some
         grids and custom scrollers only react to genuine input, and a wheel event also fires
         the page's own handlers (virtualised tables load their next rows this way).

    Never raises: a scroll that cannot happen (short page, nothing scrollable, already at the
    end) is a no-op, not a failure — failing a replay for that would be wrong.
    """
    dy = int(dy)
    try:
        res = page.evaluate(_SCROLL_JS, [dy]) or {}
    except Exception:  # noqa: BLE001
        res = {}
    if res.get("moved"):
        try:
            page.wait_for_timeout(250)  # grids and virtualised tables render on scroll
        except Exception:  # noqa: BLE001
            pass
        return res

    # Nothing moved — try a real wheel over the centre of the viewport.
    before_y = res.get("y")
    try:
        vp = page.viewport_size or VIEWPORT
        page.mouse.move(int(vp["width"] / 2), int(vp["height"] / 2))
        page.mouse.wheel(0, dy)
        page.wait_for_timeout(300)
        after = page.evaluate(_SCROLL_JS, [0]) or {}     # dy=0: report position, move nothing
        if after and after.get("y") != before_y:
            after["moved"] = (after.get("y") or 0) - (before_y or 0)
            after["via"] = "wheel"
            return after
        if after:
            res = {**res, **{k: v for k, v in after.items()
                             if k in ("found", "movable", "max", "blocked")}}
        # A cross-origin iframe cannot be read OR scrolled from JS, but the wheel is a real
        # input event and the browser delivers it regardless. We cannot measure what happened
        # inside, so take the wheel at its word rather than reporting a dead button — the
        # screenshot the caller returns will show the operator whether it moved.
        if int(res.get("blocked") or 0) > 0:
            return {**res, "mode": "frame", "moved": dy, "via": "wheel-blind"}
    except Exception:  # noqa: BLE001
        pass
    return res


def _scoped(page, frames: list | None, selector: str):
    """Resolve a locator inside the iframe chain (`frames`, top -> innermost)."""
    scope = page
    for f in frames or []:
        scope = scope.frame_locator(f)
    return scope.locator(selector)


def _settle(page, timeout: int = 8000, network_wait: int | None = None) -> None:
    """Best-effort wait for a page to finish loading/settling after an action, so the
    next screenshot shows the loaded page rather than a blank/loading frame.

    `network_wait` caps the networkidle part separately. It matters because plenty of ERPs
    hold a socket open, so networkidle NEVER fires and the wait always runs to its timeout.
    At 8s that made ticking six checkboxes in the recorder cost 48 seconds of dead time. A
    navigation is caught by domcontentloaded above, which keeps the full timeout, so the
    interactive paths can safely give networkidle a second and move on.
    """
    try:
        page.wait_for_load_state("domcontentloaded", timeout=timeout)
    except Exception:  # noqa: BLE001
        pass
    # 1.5s by default, NOT the full timeout. Waiting 8s for networkidle looked harmless until
    # it was measured on a real ERP: enterprise apps hold a socket open, so networkidle never
    # arrives and every single settle burned the whole 8 seconds. With ~29 settle points and a
    # 19-step replay that is minutes of nothing happening. The waits that actually know when
    # this ERP has finished are domcontentloaded above and _settle_postback (which reads the
    # ASP.NET async-postback flag), so this one only needs to catch a short burst of XHRs.
    # A caller that genuinely needs longer can still pass network_wait.
    # On an ASP.NET WebForms app the postback flag answers this question exactly, so waiting on
    # the network as well is paying twice for one answer - and the ERP holds a socket open, so
    # the networkidle half of that never returns early. Measured: with this and _settle_postback
    # both waiting, a step that ticked one already-visible checkbox cost 16.5s. The flag is not
    # a guess about whether the page is busy; it is the page saying so.
    if network_wait is None and _is_webforms(page):
        try:
            page.wait_for_load_state("networkidle", timeout=400)
        except Exception:  # noqa: BLE001
            pass
        _await_postback_flag(page, timeout)
        return
    try:
        page.wait_for_load_state(
            "networkidle", timeout=1500 if network_wait is None else network_wait)
    except Exception:  # noqa: BLE001 — many apps keep sockets open; don't block on it
        page.wait_for_timeout(200)


# An AI rule's answer, keyed on everything it depends on: the rule text, the values it is
# given and the options it must choose between. Two presses of "step back" re-run the same
# steps, and paying the model again for an identical question is money for nothing.
_AI_MEMO: dict[tuple, str] = {}
_AI_MEMO_MAX = 256


def resolve_ai_step(step: dict, values: dict) -> str:
    """Answer one AI-rule step, memoised. Safe to call from any thread."""
    from app.core.llm import resolve_ai_value

    prompt = step.get("prompt") or ""
    options = tuple(step.get("options") or ())
    key = (prompt, options, tuple(sorted((str(k), str(v)) for k, v in (values or {}).items())))
    if key in _AI_MEMO:
        return _AI_MEMO[key]
    answer = resolve_ai_value(prompt, values, step.get("options"))
    if len(_AI_MEMO) >= _AI_MEMO_MAX:
        _AI_MEMO.clear()
    _AI_MEMO[key] = answer
    return answer


def prefetch_ai(steps: list, values: dict, recording: bool = False) -> list:
    """Resolve the AI rules among these steps BEFORE the browser thread is entered.

    The recorder's Chromium lives on one thread that also serves the screenshot poll, so a
    model call made there freezes the live view for its whole duration. Everything an AI rule
    needs is known up front, so it is answered here and carried in on the step.

    Returns copies - the caller's steps are not modified, and a step that is not an AI rule is
    passed through untouched.

    recording=True (the recorder and its replay only): a rule step with an `example_result`
    uses that answer instead of asking the AI - e.g. the branch "Chennai" while a script is
    walked by hand. A real run never passes it, so the AI always decides there.
    """
    out = []
    for st in steps or []:
        if recording and isinstance(st, dict) and st.get("prompt") and (st.get("example_result") or "").strip():
            out.append({**st, "_resolved": st["example_result"].strip()})
        elif isinstance(st, dict) and st.get("prompt"):
            out.append({**st, "_resolved": resolve_ai_step(st, values or {})})
        else:
            out.append(st)
    return out


def _resolve_val(step: dict, values: dict) -> str:
    """Resolve a step's value (literal, [[field]] placeholder, or AI rule)."""
    if step.get("prompt"):
        # Already answered off-thread by prefetch_ai. An empty string is a real answer (the
        # model gave something that is not one of the options), so test for the KEY.
        if "_resolved" in step:
            return step["_resolved"]
        return resolve_ai_step(step, values)
    v = step.get("value") or (f"[[{step['field_label']}]]" if step.get("field_label") else None)
    if not v:
        return ""
    if v.startswith("[[") and v.endswith("]]"):
        v = values.get(v[2:-2], "")
    # "Work out the number" - an empty value (nothing to work out while recording) stays empty.
    return repeat_steps.worked_out(step, v) if v else v


def _visible_index(loc) -> tuple[int, int | None]:
    """(how many elements the selector matched, index of the first VISIBLE one or None).

    Separated out so a caller can tell the two failure modes apart: "nothing matched" and
    "several matched but every one of them is hidden". They need different messages, and the
    second must not be clicked — waiting the full click timeout on an invisible element just
    turns a clear problem into a baffling one.
    """
    try:
        n = loc.count()
    except Exception:  # noqa: BLE001
        return (0, None)
    for k in range(min(n, 10)):
        try:
            if loc.nth(k).is_visible():
                return (n, k)
        except Exception:  # noqa: BLE001
            continue
    return (n, None)


def _select_by_option(page, frames: list | None, value: str) -> str | None:
    """A NATIVE <select> that actually contains `value` as one of its options.

    For a dropdown step whose recorded path has gone stale. Safe in a way that guessing a
    text field never is: a <select> offering exactly this option is almost certainly the one
    the step meant, because no other dropdown on the page offers it. Deliberately native
    <select> only — a react-select keeps no options in the DOM until it is opened, so there
    is nothing to match on.
    """
    v = (value or "").strip()
    if not v or len(v) > 60:
        return None
    esc = v.replace("\\", "\\\\").replace('"', '\\"')
    scope = page
    for f in frames or []:
        scope = scope.frame_locator(f)
    for cand in (f'select:has(option:text-is("{esc}"))',
                 f'select:has(option[value="{esc}"])'):
        try:
            loc = scope.locator(cand)
            n, vis = _visible_index(loc)
        except Exception:  # noqa: BLE001
            continue
        if vis is not None:
            return f"{cand} >> nth={vis}"
    return None


def _one(loc):
    """Pin a locator to ONE element — the first VISIBLE match.

    A recorded selector often matches several elements: a positional path made of plain
    <div>s, or a text match that hits both a label and its container. Playwright refuses to
    act on an ambiguous locator — "strict mode violation: resolved to 5 elements" — rather
    than guess, which turns a perfectly workable step into a hard failure.

    _present() already tolerates this by waiting on `.first`, so the ACTION has to tolerate
    it too, or presence and action disagree: the check says the element is there and then
    clicking it throws.

    First *visible* rather than plain `.first`, because widgets that keep hidden copies in the
    DOM — react-select, a hidden template row, a collapsed menu — usually have the invisible
    one at index 0.
    """
    try:
        n = loc.count()
    except Exception:  # noqa: BLE001
        return loc.first
    if n <= 1:
        return loc.first
    for k in range(min(n, 10)):
        try:
            if loc.nth(k).is_visible():
                return loc.nth(k)
        except Exception:  # noqa: BLE001
            continue
    return loc.first


def _present(page, sel, frames, timeout=3000) -> bool:
    if not sel:
        return False
    loc = _scoped(page, frames, sel)
    try:
        loc.first.wait_for(state="visible", timeout=timeout)
        return True
    except Exception:  # noqa: BLE001
        pass
    # `.first` can be a HIDDEN template with the real element further down the list — a
    # react-select keeps spare copies, a grid keeps a hidden row to clone. Waiting only on
    # the first match then reports "never appeared" for something plainly on screen.
    try:
        for k in range(min(loc.count(), 10)):
            if loc.nth(k).is_visible():
                return True
    except Exception:  # noqa: BLE001
        pass
    return False


def _frame_paths(page) -> list[list]:
    """Every iframe chain on the page, innermost last, as lists of selectors.

    An ERP that keeps one window frame - Live Impex has #WinCommon_ifrmCommon - loads screen
    after screen into it, so a control recorded on the top page can turn up inside the frame on
    the next run, or the other way round. Without a way to enumerate the frames there is nothing
    to fall back to and the step just fails.
    """
    out: list[list] = []
    try:
        handles = page.query_selector_all("iframe, frame")
    except Exception:  # noqa: BLE001
        return out
    for h in handles[:12]:                      # a dozen is far more than any real screen has
        try:
            ident = h.get_attribute("id") or ""
            name = h.get_attribute("name") or ""
        except Exception:  # noqa: BLE001
            continue
        if ident:
            out.append([f"#{ident}"])
        elif name:
            out.append([f"iframe[name='{name}']"])
    return out


def _elsewhere(page, sel: str, frames: list | None, timeout: int = 1200) -> list | None:
    """Where else on the page is `sel`? Returns the frame chain that has it, or None.

    Only ever called after the recorded location has already failed, so it costs nothing on a
    normal run. It answers the case the ERP creates for itself: the screen moved into (or out
    of) the shared window frame, and the element is right there under a different chain.
    """
    tried = [list(frames or [])]
    candidates = [[]] + _frame_paths(page)       # the top page, then each frame
    for chain in candidates:
        if chain in tried:
            continue
        tried.append(chain)
        try:
            loc = _scoped(page, chain, sel)
            loc.first.wait_for(state="visible", timeout=timeout)
            return chain
        except Exception:  # noqa: BLE001
            continue
    return None


def _tab_key(url: str) -> str:
    """A tab's identity WITHOUT the query string.

    The recorded URL of a switch_tab step is a real destination but a dead literal:
    `.../ImpDoc.aspx?JobId=2945518&rpp=178752642`. The JobId belongs to the job that was
    recorded, so an exact comparison can only ever match that one job, and every other run
    fell through to picking a tab by ORDER instead. The screen is `ImpDoc.aspx`; the id is
    which job is on it. Compare the first and ignore the second.
    """
    return (url or "").split("?", 1)[0].split("#", 1)[0].rstrip("/").lower()



def _same_page(a: str, b: str) -> bool:
    """Two URLs that mean the same screen: the query string and a trailing slash differ run to
    run (session ids, &rpp=...), the path does not. Empty on either side is never a match."""
    from urllib.parse import urlsplit

    if not a or not b:
        return False
    pa, pb = urlsplit(a), urlsplit(b)
    return (pa.netloc.lower() == pb.netloc.lower()
            and pa.path.rstrip("/").lower() == pb.path.rstrip("/").lower())


def _find_tab(pages: list, want: int, target_url: str):
    """The tab a switch_tab step meant, best evidence first.

    Exact URL, then the same SCREEN regardless of which job is on it, then position. Position
    is last because tab order depends on how fast each window opened, which is not something
    the recording controls.
    """
    if target_url:
        for q in pages:
            if q.url == target_url:
                return q
        key = _tab_key(target_url)
        if key:
            same = [q for q in pages if _tab_key(q.url) == key]
            # only when it is unambiguous: two tabs on the same screen say nothing about which
            if len(same) == 1:
                return same[0]
    if 0 <= want < len(pages):
        return pages[want]
    return None


def _row_selector(page, frames: list | None, text: str) -> str | None:
    """The TABLE ROW (or cell) carrying this text - not the link inside it.

    A results grid is the one place where "find the clickable thing with this text" is the wrong
    instinct. The row's text is also the link's text, so the text fallback substituted an
    ICEGATE link for the row a double-click was meant to open, and the run left the ERP
    entirely. A row is also the one thing that must NOT be found by position: search for a
    different job, get a different number of results, and `tr:nth-of-type(2)` opens the wrong
    one silently.

    Matched on a distinctive fragment of the recorded text - a job number - rather than the
    whole cell, because a grid pads and re-orders what it shows around it.
    """
    import re

    raw = (text or "").strip()
    if not raw:
        return None
    # The most identifying thing in a grid row is a reference: MAA/SI/21355/26-27, a container
    # number, an invoice number. Prefer one of those over the whole string, which carries the
    # consignee name and whatever else the grid pads the row with.
    ref = None
    for m in re.findall(r"[A-Z0-9][A-Z0-9/-]{6,}", raw.upper()):
        if any(ch.isdigit() for ch in m):
            ref = m
            break
    needle = ref or raw.split("	")[0].strip()[:60]
    if len(needle) < 4:
        # A short value - an ERP job number like 273 - is part of too many other cells (1273,
        # 2730, a date) to find its row by "contains". Only a cell holding EXACTLY it, and only
        # when one such cell is on screen: two is a guess, and a guess opens the wrong job.
        if not needle:
            return None
        esc = needle.replace("\\", "\\\\").replace('"', '\\"')
        scope = page
        for f in frames or []:
            scope = scope.frame_locator(f)
        try:
            loc = scope.locator(f'td:text-is("{esc}")')
            seen = [k for k in range(min(loc.count(), 10)) if loc.nth(k).is_visible()]
        except Exception:  # noqa: BLE001
            return None
        return f'td:text-is("{esc}") >> nth={seen[0]}' if len(seen) == 1 else None
    esc = needle.replace("\\", "\\\\").replace('"', '\\"')
    scope = page
    for f in frames or []:
        scope = scope.frame_locator(f)
    for cand in (f'tr:has-text("{esc}")', f'td:has-text("{esc}")',
                 f'[role=row]:has-text("{esc}")'):
        try:
            loc = scope.locator(cand)
            n = min(loc.count(), 5)
        except Exception:  # noqa: BLE001
            continue
        for k in range(n):
            try:
                if loc.nth(k).is_visible():
                    return f"{cand} >> nth={k}"
            except Exception:  # noqa: BLE001
                continue
    return None


_ROW_CELL_JS = "(_body, [key, column, token, want, need, nth]) => {" + row_match.ROWS_JS + r"""
  const k = norm(key), c = norm(column);
  if (!k) return 'no value to find the row by';
  if (want !== 'tick' && !c) return 'no column';
  const rows = rowsOf(key, need);
  if (!rows.length) return 'no row holds ' + key;
  // want "rows": the balance of every row that can take a line of this part, in table order.
  // "tick" / "box": the `nth` of exactly those rows - its checkbox, or its box under the heading.
  const tickOf = (row) => [...row.querySelectorAll('input[type=checkbox]')].find(shown);
  if (want === 'tick' || (want !== 'box' && !c)) {
    const free = rows.filter(tickOf);
    if (want !== 'tick') return free.map(() => null);
    if (!free[nth]) return 'the row holding ' + key + ' has no checkbox';
    tickOf(free[nth]).setAttribute('data-cg-rowfill', token);
    return 'ok';
  }
  // the column's heading - exact text first, then a heading that contains it
  const heads = [...document.querySelectorAll('th, td')].filter(e => shown(e) && !e.querySelector('input,select,textarea'));
  const head = heads.find(e => norm(e.innerText) === c) || heads.find(e => norm(e.innerText).includes(c));
  if (!head) return 'no column headed ' + column;
  const hb = head.getBoundingClientRect();
  // the box in that row standing under the heading (by position - the header is often a
  //    table of its own above the grid)
  const boxOf = (row) => [...row.querySelectorAll('input:not([type=checkbox]):not([type=hidden]), textarea, select')]
    .find(el => { const b = el.getBoundingClientRect(), mid = b.left + b.width / 2;
                  return shown(el) && mid >= hb.left - 2 && mid <= hb.right + 2; });
  const free = rows.filter(r => boxOf(r) && (want !== 'rows+tick' || tickOf(r)));
  if (want !== 'box') {
    const bal = heads.find(e => norm(e.innerText).startsWith('balance'));
    const bb = bal && bal.getBoundingClientRect();
    return free.map(r => {
      const td = bb && [...r.children].find(x => { const q = x.getBoundingClientRect(), m = q.left + q.width / 2;
                                                  return m >= bb.left - 2 && m <= bb.right + 2; });
      const i = td && td.querySelector('input:not([type=checkbox]):not([type=hidden])');
      return td ? (i ? i.value : td.innerText).trim() : null;
    });
  }
  if (free[nth]) { boxOf(free[nth]).setAttribute('data-cg-rowfill', token); return 'ok'; }
  return 'the row holding ' + key + ' has no box under ' + column;
}"""


_ROW_LIST_JS = r"""(_body, [column]) => {
  // What the ERP's table really holds - every data row, cell by cell under its heading - so a
  // failure can say it ("the table has 1 row: ... Item Description [1B38UU500-600...]").
  const norm = (t) => (t || '').replace(/\s+/g, ' ').trim().toLowerCase();
  const c = norm(column);
  if (!c) return null;
  const shown = (el) => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const heads = [...document.querySelectorAll('th, td')].filter(e => shown(e) && !e.querySelector('input,select,textarea'));
  const head = heads.find(e => norm(e.innerText) === c) || heads.find(e => norm(e.innerText).includes(c));
  if (!head) return null;
  const hb = head.getBoundingClientRect();
  const hrow = head.closest('tr');
  const cols = [...hrow.children].filter(e => shown(e) && norm(e.innerText))
    .map(e => ({name: e.innerText.replace(/\s+/g, ' ').trim(), box: e.getBoundingClientRect(), target: e === head}));
  const out = [];
  for (const row of document.querySelectorAll('tr')) {
    if (row === hrow || !shown(row) || row.querySelector('tr')) continue;
    const boxes = [...row.querySelectorAll('input:not([type=checkbox]):not([type=hidden]), textarea, select')].filter(shown);
    if (!boxes.some(b => { const r = b.getBoundingClientRect(), m = r.left + r.width / 2;
                           return m >= hb.left - 2 && m <= hb.right + 2; })) continue;
    const parts = [];
    for (const col of cols) {
      if (col.target) continue;              // the box being filled - its own value says nothing
      const cell = [...row.children].find(td => { const r = td.getBoundingClientRect(), m = r.left + r.width / 2;
                                                  return m >= col.box.left - 2 && m <= col.box.right + 2; });
      if (!cell) continue;
      const inp = cell.querySelector('input:not([type=checkbox]):not([type=hidden]), textarea, select');
      const v = ((inp ? inp.value : cell.innerText) || '').replace(/\s+/g, ' ').trim();
      if (v) parts.push(col.name + ' ' + v);
    }
    if (parts.length) out.push(parts.join(' | ').slice(0, 400));
    if (out.length >= 15) break;
  }
  return out;
}"""


def _row_table_rows(page, frames: list | None, column: str) -> list[str]:
    """Every data row of the table under the heading `column`, as "Heading value | ..." text -
    what the ERP really holds, for a failure that names it. [] when it cannot be read."""
    if not column:
        return []
    chains = [list(frames or [])] + [[]] + _frame_paths(page)
    seen: list = []
    for chain in chains:
        if chain in seen:
            continue
        seen.append(chain)
        scope = page
        for f in chain:
            scope = scope.frame_locator(f)
        try:
            res = scope.locator("body").first.evaluate(_ROW_LIST_JS, [column], timeout=3000)
        except Exception:  # noqa: BLE001 - a frame mid-navigation
            continue
        if res is not None:
            return [str(r) for r in res]
    return []


def _row_cell_selector(page, frames: list | None, key: str, column: str,
                       want: str = "box", need: int = 1, nth: int = 0) -> tuple | None:
    """The input box in the row that HOLDS `key`, under the column headed `column`.

    For a grid whose rows are found by content, not position: Ex-Bond Details lists every item of
    the in-bond job and the one to enter is the row whose description carries the part number
    (7Q575-831-LD); its Exbond Quantity box is the one to type into. A recorded position would
    pick whatever row happens to sit there for another job.

    The column is found by its HEADING and the box by standing under it, so a grid with its
    header in a separate table above the rows (as ASP.NET grids often do) still works. The box is
    tagged with a one-off attribute and returned as a selector, with the frame chain it is in, so
    the ordinary fill (clear, type, check) does the rest. want="tick" returns the row's own
    selection checkbox instead; want="rows" / "rows+tick" the balances of every row that can take a
    line of this part. `need` lines carry the part and this one goes into the `nth` such row
    (row_match). None when nothing fits."""
    import uuid

    token = uuid.uuid4().hex[:12]
    chains = [list(frames or [])] + [[]] + _frame_paths(page)
    seen: list = []
    last = ""
    for chain in chains:
        if chain in seen:
            continue
        seen.append(chain)
        scope = page
        for f in chain:
            scope = scope.frame_locator(f)
        try:
            res = scope.locator("body").first.evaluate(
                _ROW_CELL_JS, [key, column, token, want, need, nth], timeout=3000)
        except Exception as exc:  # noqa: BLE001 - a frame mid-navigation
            last = str(exc)[:80]
            continue
        if res == "ok":
            return f'[data-cg-rowfill="{token}"]', chain
        if isinstance(res, list) and res:
            return res, chain
        last = res
    logger.info("row fill: %s", last)
    return None


def _row_fill_pairs(step: dict, values: dict, rows: dict | None = None) -> list[tuple[str, str]]:
    """(key, value) for every line a "Fill in the same row" step enters - one per row to fill.

    A BOE in an Ex-Bond mail can carry several part numbers, each with its own quantity, and every
    one of them is a row to tick and fill. The lists come, in order of preference, from the run's
    line items (`rows`, one value per line), from a value holding several lines (newline
    separated), or from the step's recording examples (`row_key_sample` / `sample`, separated by
    newlines or ";"). One value for many keys is used for each of them."""
    def many(label: str | None, example: str | None) -> list[str]:
        label = (label or "").strip()
        if label and rows and rows.get(label):
            return [str(v).strip() for v in rows[label]]
        v = (values or {}).get(label) if label else None
        if isinstance(v, (list, tuple)):
            return [str(x).strip() for x in v]
        if v not in (None, ""):
            # newline or ";" - a recording example ("30234;31397") reaches a replay as a value
            return [x.strip() for x in re.split(r"[\n;]", str(v)) if x.strip()]
        return [x.strip() for x in re.split(r"[\n;]", example or "") if x.strip()]

    keys = [k for k in many(step.get("row_key"), step.get("row_key_sample")) if k]
    vals = many(step.get("field_label"), step.get("sample")) if step.get("field_label") else (
        [str(step.get("value") or "").strip()])
    if len(vals) == 1:
        vals = vals * len(keys)
    return list(zip(keys, vals))


class RowNotFound(RuntimeError):
    """A "Fill in the same row" key that no row of the ERP's table holds - e.g. a part number an
    Ex-Bond mail lists under a BOE whose inbond job in the ERP does not have that item. Carries
    the one missing key, so the failure names it instead of every key of the step."""

    def __init__(self, key: str, column: str, found: list[str], tick: bool = False,
                 value: str = "", erp_rows: list[str] | None = None, lines: int = 1, rows: int = 0):
        self.key, self.column, self.found = key, column, found
        self.lines, self.rows = lines, rows
        self.value, self.erp_rows = value, list(erp_rows or [])
        if rows:
            what = f"{key!r} is on {lines} lines but the ERP's table has {rows} row(s) for it"
        elif tick:
            what = f"no row holding {key!r} has a checkbox to tick"
        else:
            what = f"no row holding {key!r} has a box under {column!r}"
        super().__init__(what)

    def reason(self) -> str:
        """The exact reason, with what the ERP's table really holds - the same words go to the
        screen and to the reply mail."""
        val = f" ({self.value})" if self.value else ""
        found = (f" The other {len(self.found)} row(s) were found: {', '.join(self.found)}."
                 if self.found else "")
        if self.erp_rows:
            n = len(self.erp_rows)
            has = (f" The ERP's table has {n} row{'s' if n != 1 else ''}: "
                   + " || ".join(self.erp_rows) + ".")
        else:
            has = ""
        if self.rows:
            return (f"'{self.key}' is on {self.lines} lines of the mail but the ERP's table has "
                    f"{self.rows} row{'s' if self.rows != 1 else ''} for it, so not every quantity has a "
                    f"row.{has} Check the part numbers in the mail against the record in the ERP.")
        return (f"'{self.key}' is not in the ERP's table - no row holds it, so its "
                f"'{self.column or 'row'}'{val} could not be filled.{found}{has} Check the value "
                "in the mail against the record in the ERP.")


def _row_fill_all(page, frames: list | None, step: dict, pairs: list[tuple[str, str]]) -> str:
    """Do a "Fill in the same row" step for EVERY (key, value) pair: find the row holding the
    key, tick its checkbox (row_tick), and type the value into the box under `row_column`.
    Rows are found by content each time, so their order on screen does not matter. Raises on
    the first row that cannot be found or filled - the entry must not go ahead half-done.
    Returns a short note for the log."""
    if not pairs:
        raise RuntimeError(f"no value for {step.get('row_key')!r} to find a row by")
    column = step.get("row_column") or ""
    tick = bool(step.get("row_tick"))
    # Every line gets a row of its own BEFORE anything is ticked (row_match).
    by_key: dict[str, list[int]] = {}
    for n, (key, _val) in enumerate(pairs):
        by_key.setdefault(" ".join(key.lower().split()), []).append(n)
    place: dict[int, tuple[int, int]] = {}
    found_keys: list[str] = []
    for lines in by_key.values():
        key, vals = pairs[lines[0]][0], [pairs[n][1] for n in lines]
        hit = _row_cell_selector(page, frames, key, column, want="rows+tick" if tick else "rows", need=len(lines))
        balances = hit[0] if hit else []
        at = row_match.pick(vals, balances)
        if at is None:
            raise RowNotFound(key, column, found_keys, tick=tick, value=vals[0], lines=len(lines),
                              rows=len(balances), erp_rows=_row_table_rows(page, frames, column))
        place.update({n: (r, len(lines)) for n, r in zip(lines, at)})
        found_keys.append(key)
    done = []
    for n, (key, val) in enumerate(pairs):
        nth, need = place[n]
        for want in (["tick"] if tick else []) + (["box"] if column else []):
            hit = _row_cell_selector(page, frames, key, column, want=want, need=need, nth=nth)
            if hit is None:
                raise RowNotFound(key, column, found_keys, tick=want == "tick", value=val,
                                  erp_rows=_row_table_rows(page, frames, column))
            _perform_step(page, {"action": "check" if want == "tick" else "fill",
                                 "selector": hit[0], "frames": hit[1]}, "true" if want == "tick" else val)
            _settle_postback(page, frames=hit[1])
        done.append(f"{key} = {val}" if column else key)
    what = ("ticked and filled" if step.get("row_tick") and column else
            "ticked" if step.get("row_tick") else "filled")
    return f"{what} {len(done)} row(s): " + ", ".join(done)


def _row_click_offset(page, frames: list | None, row_selector: str, needle: str) -> dict:
    """Where inside a matched ROW to click, so it lands on the cell that actually holds
    `needle` - never the row's raw centre.

    Playwright's default click targets the centre of the element's own bounding box, and a
    multi-column row is rarely that simple: the middle column is often blank (as here - a
    grid showing Name / Alias / Entity Type, matched on Name, with Alias empty), or holds
    something else entirely. A manually-recorded double-click never had this problem - the
    Super Admin's own click position was captured and is replayed exactly (see
    _click_spot) - but a row found by CONTENT, with no click ever made against it, has no
    such position to fall back on. Found live: the row highlighted (a plain onclick fired)
    but the popup never closed (the ondblclick that actually confirms the row apparently
    reads the clicked cell's own text, and the empty middle column was clicked instead).

    Returns {} (the plain centre) if the cell holding the text cannot be worked out, which
    is exactly the pre-existing fallback behaviour - this only ever narrows the target, it
    never removes the safety net.
    """
    scope = page
    for f in frames or []:
        scope = scope.frame_locator(f)
    try:
        row = scope.locator(row_selector).first
        result = row.evaluate(
            """(row, needle) => {
                const rowBox = row.getBoundingClientRect();
                if (!rowBox.width || !rowBox.height) return null;
                const upper = needle.toUpperCase();
                let best = null;
                for (const el of row.querySelectorAll('*')) {
                    if (el.children.length) continue;   // leaf nodes only - the actual cell
                    const t = (el.textContent || '').trim();
                    if (!t) continue;
                    if (t.toUpperCase().includes(upper) || upper.includes(t.toUpperCase())) {
                        best = el;
                        break;
                    }
                }
                const target = best || row;
                const box = target.getBoundingClientRect();
                return {
                    fx: (box.left + box.width / 2 - rowBox.left) / rowBox.width,
                    fy: (box.top + box.height / 2 - rowBox.top) / rowBox.height,
                };
            }""",
            needle,
            timeout=2000,
        )
        if result and 0 <= result.get("fx", -1) <= 1 and 0 <= result.get("fy", -1) <= 1:
            return {"click_fx": result["fx"], "click_fy": result["fy"]}
    except Exception:  # noqa: BLE001
        pass
    return {}


def _text_selector(page, frames: list | None, text: str) -> str | None:
    """A selector that finds a clickable element by the TEXT it was recorded with.

    Menu items and links rarely have an id, so the recorder falls back to a positional path
    like `div > div:nth-of-type(9) > div > section > div > a:nth-of-type(2)`. That says "the
    9th div, then the 2nd link" - and an ERP dashboard that renders a different number of
    widgets, or has not finished loading, moves the element out from under it. The visible
    text ("Operations") is far more stable than its position, so when the recorded selector
    no longer matches we look the element up by its words instead.

    Returns None if nothing suitable is visible, so the caller can fail as it would have.
    """
    t = (text or "").strip()
    # Anything long is a paragraph, not a label - matching on it would hit half the page.
    if not t or len(t) > 80:
        return None
    esc = t.replace("\\", "\\\\").replace('"', '\\"')
    scope = page
    for f in frames or []:
        scope = scope.frame_locator(f)
    # Exact matches first, then the label-on-an-image cases, then loose "contains" - and only
    # on things that are actually clickable, never a bare <div>, or an outer container would
    # swallow the click.
    for cand in (
        # 1. the clickable's own text is the label
        f'a:text-is("{esc}")', f'button:text-is("{esc}")',
        f'[role=button]:text-is("{esc}")', f'[role=link]:text-is("{esc}")',
        f'input[type=submit][value="{esc}"]', f'input[type=button][value="{esc}"]',
        # 2. ICON TILES / IMAGE BUTTONS. An ERP dashboard tile is an <a> wrapped round an
        #    <img>: the link holds no text at all and the words live on the image (alt/title)
        #    or in a caption beside it. Looking only for text that the clickable CONTAINS
        #    misses every one of them.
        f'a[title="{esc}"]', f'a[aria-label="{esc}"]',
        f'button[title="{esc}"]', f'button[aria-label="{esc}"]',
        f'a:has(img[alt="{esc}"])', f'a:has(img[title="{esc}"])',
        f'[onclick]:has(img[alt="{esc}"])',
        f'a:has(:text-is("{esc}"))', f'[onclick]:has(:text-is("{esc}"))',
        # clicking the image itself is fine - the event bubbles to the link around it
        f'img[alt="{esc}"]', f'img[title="{esc}"]',
        # 3. last resort: anything clickable merely containing the words
        f'a:has-text("{esc}")', f'button:has-text("{esc}")',
        f'[onclick][title="{esc}"]', f'[aria-label="{esc}"]',
    ):
        try:
            loc = scope.locator(cand)
            n = min(loc.count(), 5)
        except Exception:  # noqa: BLE001
            continue
        for k in range(n):
            try:
                if loc.nth(k).is_visible():
                    # `>> nth=` pins it to one element: without it a "contains" match with
                    # several hits raises a strict-mode error instead of clicking.
                    return f"{cand} >> nth={k}"
            except Exception:  # noqa: BLE001
                continue
    return None


_EXACT_TEXT_JS = """(t) => {
  t = (t || '').trim().replace(/\\s+/g, ' ').toLowerCase();
  if (!t) return false;
  for (const e of document.querySelectorAll('body *')) {
    const isOpt = e.tagName === 'OPTION';
    // Only the element that OWNS the words: a container holding "Chennai FTWZ" and more is
    // not a match for "Chennai", and neither is "Chennai FTWZ" itself.
    if (!isOpt && e.children.length) continue;
    const s = (e.innerText || e.textContent || '').trim().replace(/\\s+/g, ' ').toLowerCase();
    if (s !== t) continue;
    if (isOpt) return true;
    const r = e.getBoundingClientRect();
    if (r.width > 0 && r.height > 0) return true;
  }
  return false;
}"""


def _exact_text_selector(page, frames: list | None, text: str) -> str | None:
    """Last resort for Search & Click: ANY visible element whose own text is exactly `text`.

    _text_selector only looks at links and buttons. A plain list - the Change Branch popup's
    branch names - is rows of text with a click handler on the row, so it found nothing and
    the step fell through to the AI, which pressed "Close" instead. Exact text only, so a
    value never lands on a longer label that merely contains it ("Chennai" vs "Chennai FTWZ")."""
    t = (text or "").strip()
    if not t or len(t) > 80:
        return None
    esc = t.replace("\\", "\\\\").replace('"', '\\"')
    scope = page
    for f in frames or []:
        scope = scope.frame_locator(f)
    for cand in (f'option:text-is("{esc}")', f'li:text-is("{esc}")', f'td:text-is("{esc}")',
                 f'*:text-is("{esc}")'):
        try:
            loc = scope.locator(cand)
            n = min(loc.count(), 5)
        except Exception:  # noqa: BLE001
            continue
        for k in range(n):
            try:
                if cand.startswith("option") or loc.nth(k).is_visible():
                    return f"{cand} >> nth={k}"
            except Exception:  # noqa: BLE001
                continue
    return None


def _text_on_screen(page, text: str) -> bool:
    """Is there something on screen - in ANY frame - whose own text is exactly `text`?

    Exact, not "contains": the Change Branch list holds "Chennai FTWZ" but not "Chennai" when
    Chennai is the branch already in use, and a contains-match would call that found.
    Every frame is searched, so the condition needs no recorded iframe chain."""
    for fr in list(page.frames):
        try:
            if fr.evaluate(_EXACT_TEXT_JS, text):
                return True
        except Exception:  # noqa: BLE001 - a frame mid-navigation or cross-origin
            continue
    return False


def _if_condition_met(page, step: dict, val: str, timeout_s: float | None = None) -> tuple[bool, str]:
    """The test an `if_else` step makes. Three kinds (step["cond"]):

      "text"    (default) - the step's value - a data field ([[label]]) or fixed text - is
                on screen as the exact text of something;
      "element" - the step's selector is on screen;
      "has_value" - the step's data field has a value on this job (nothing on screen is read).

    Polled for a few seconds (step["timeout"], default 5): the screen the test is about is
    often still drawing - a popup that has just been opened by the step before.
    Returns (met, a sentence for the log)."""
    import time as _t

    if (step.get("cond") or "") == "has_value":
        # A JOB value, not the screen: "this job already has an ERP job number" sends the run
        # down the resubmit branch (open that ERP job and update it) instead of "+ New".
        got = (val or "").strip()
        name = step.get("field_label") or step.get("value") or "the value"
        return (True, f"{name} has a value ({got!r})") if got else (False, f"{name} is empty")
    secs = float(timeout_s if timeout_s is not None else (step.get("timeout") or 5))
    deadline = _t.monotonic() + max(0.5, secs)
    if (step.get("cond") or "text") == "element":
        sel = step.get("selector")
        if not sel:
            return False, "no element was recorded for the test"
        while True:
            if _present(page, sel, step.get("frames") or [], timeout=1000):
                return True, f"{sel!r} is on screen"
            if _t.monotonic() >= deadline:
                return False, f"{sel!r} is not on screen"
            page.wait_for_timeout(400)
    want = (val or "").strip()
    if not want:
        return False, "the value to look for is empty"
    if (step.get("match") or "").lower() == "contains":
        # The text anywhere in any frame's visible text - how the ERP's own import panels are
        # found (_rejection_in): "Warnings Found." / "Invalid Data Found" sit in a plain ASP.NET
        # panel mixed with other markup, so no single element's text is exactly the heading and
        # the exact test never saw them (production, Sea Export, 2026-12-02).
        low = " ".join(want.lower().split())
        while True:
            for sc in _scopes(page):
                try:
                    body = sc.locator("body").first.inner_text(timeout=1500) or ""
                except Exception:  # noqa: BLE001 - a frame can go away mid-read
                    continue
                if low in " ".join(body.lower().split()):
                    return True, f"{want!r} is on screen"
            if _t.monotonic() >= deadline:
                return False, f"{want!r} is not on screen"
            page.wait_for_timeout(400)
    # With an iframe chain recorded, look ONLY inside it. The Change Branch test must ask "is
    # Chennai in the popup's list?", not "is Chennai anywhere" - the page header names the
    # branch in use, and a whole-page search would find it there and call the test passed.
    frames = step.get("frames") or []
    while True:
        if (_exact_text_selector(page, frames, want) is not None) if frames else _text_on_screen(page, want):
            return True, f"{want!r} is on screen"
        if _t.monotonic() >= deadline:
            return False, f"{want!r} is not on screen"
        page.wait_for_timeout(400)


def _message_with(page, words: str, limit: int = 500) -> str:
    """The on-screen message holding these words - from them to the end of that message, in any
    frame, whitespace tidied and the popup's own button captions left off. "" when not found."""
    want = " ".join((words or "").lower().split())
    if not want:
        return ""
    for sc in _scopes(page):
        try:
            body = sc.locator("body").first.inner_text(timeout=1500) or ""
        except Exception:  # noqa: BLE001 - a frame can go away mid-read
            continue
        flat = " ".join(body.split())
        at = flat.lower().find(want)
        if at < 0:
            continue
        msg = flat[at:at + limit]
        for stop in (" Proceed", " Cancel", " OK "):
            cut = msg.find(stop)
            if cut > len(want):
                msg = msg[:cut]
        return msg.strip()
    return ""


def _reveal(page, frames, opener: dict | None, sel: str,
            timeout: int = 2500) -> dict | None:
    """Bring back a menu item whose menu has closed, by HOVERING what opened it.

    The Standard Documents list on Live Impex only exists while its button is hovered. A
    recorded press on that button is not a press that holds the list open, so by the time the
    next step looked for `#lnkCheckList` the list had gone - and the run stopped on an item a
    person can plainly see. Nothing was wrong with the selector.

    Hover, and only hover. Pressing the previous step again would also open a click-menu, but
    that step might have been Save: re-pressing it would file the entry twice. A hover cannot
    submit, cannot toggle, and cannot tick anything, so it is safe to try on any step - and if
    it does not help, the caller reports the same error it always did.
    """
    if not opener or not opener.get("selector"):
        return None
    try:
        loc = _scoped(page, opener.get("frames") or [], opener["selector"]).first
        if not loc.is_visible():
            return None
        loc.hover(timeout=timeout)
    except Exception:  # noqa: BLE001
        return None
    if _present(page, sel, frames, timeout=timeout):
        return {"selector": opener["selector"], "frames": opener.get("frames") or []}

    # Hovering did nothing, so this menu opens on a PRESS. On Live Impex the Standard Documents
    # list opens when the button is clicked and is then shut again by the postback that follows
    # it, so by the next step the item is gone - which is what "never appeared after 20s" was
    # really reporting.
    #
    # Pressing the previous step again is safe ONLY when that step is not something that
    # commits. Re-pressing Save would file the entry twice, and step 24 of this very script is
    # `#btnSaveCompleted`, so this is not hypothetical. Read what the control says and refuse
    # anything that reads like a commit; a false refusal only costs the error message we
    # already had.
    if not _is_menu_opener(loc):
        return None
    try:
        loc.click(timeout=timeout)
    except Exception:  # noqa: BLE001
        return None
    if _present(page, sel, frames, timeout=timeout):
        return {"selector": opener["selector"], "frames": opener.get("frames") or [],
                "press": True}
    return None


# Words that mean "this does something", not "this shows a list". Anything matching is never
# pressed a second time on our initiative.
_COMMITS = re.compile(
    r"\b(save|submit|send|ok|proceed|confirm|continue|approve|delete|remove|"
    r"file|post|finish|complete|yes|accept|pay|generate)\b", re.I)


def _is_menu_opener(loc) -> bool:
    """Is it safe to press this again to re-open a menu it owns?

    Judged on what the control SAYS, because that is what a person judges it on. A button
    reading "Standard Documents" opens a list; one reading "Save" does not, and pressing it
    twice files the entry twice.
    """
    try:
        words = " ".join(x for x in (
            loc.get_attribute("value") or "",
            (loc.inner_text(timeout=1500) or ""),
            loc.get_attribute("title") or "",
            loc.get_attribute("aria-label") or "",
        ) if x)[:200]
    except Exception:  # noqa: BLE001
        return False
    if not words.strip():
        return False          # nothing to judge it on - do not press
    return not _COMMITS.search(words)


def _press_held(page, opener: dict, loc, dbl: bool = False) -> None:
    """Press something inside a hover menu WITHOUT moving the pointer off the opener.

    Two shapes of hover menu exist and they behave differently. When the list sits inside the
    opener's own container, walking the pointer to an item keeps the container hovered and an
    ordinary click works. When the list is a sibling shown by `#btn:hover ~ .menu`, leaving the
    button closes the list mid-way and the click times out on an element that was there a
    moment ago - which is the shape that fails.

    So do not walk to it. Hold the opener hovered and raise the events on the item where it
    stands. mouseover/mousedown/mouseup come along too: plenty of ERP menus commit on mouseup
    rather than click, and a bare click event would do nothing on those.
    """
    _scoped(page, opener.get("frames") or [], opener["selector"]).first.hover(timeout=3000)
    target = loc.first
    for ev in ("mouseover", "mousedown", "mouseup", "click"):
        target.dispatch_event(ev)
    if dbl:
        target.dispatch_event("dblclick")


_OPEN_JS = """() => {
  const hits = [];
  // WHAT IT SAYS, first. Matching on id alone reported four toolbar divs with no text at all
  // - PopupHeader1_ToolBar, PopupHeader1_ToolBarsCtrl1_dvSave - which told us a popup was
  // there and nothing whatever about what it was asking. A popup's chrome carries no words;
  // the box floating over the page does. Highest z-index first: that is the thing on top.
  const floating = [];
  for (const el of document.querySelectorAll('div,section,form,table')) {
    const cs = getComputedStyle(el);
    if (cs.position !== 'fixed' && cs.position !== 'absolute') continue;
    const r = el.getBoundingClientRect();
    if (r.width < 150 || r.height < 50) continue;
    if (cs.visibility === 'hidden' || cs.display === 'none' || cs.opacity === '0') continue;
    const txt = (el.innerText || '').replace(/[\\s\\u00a0]+/g, ' ').trim();
    if (txt.length > 8) floating.push([Number(cs.zIndex) || 0, txt.slice(0, 140)]);
  }
  floating.sort(function (a, b) { return b[0] - a[0]; });
  for (const f of floating.slice(0, 2)) hits.push('SAYS: ' + f[1]);
  // Then the named things, for the selector a missing step could be re-recorded against.
  const sel = '[role=dialog],[role=alertdialog],[id*=alert],[id*=Alert],[id*=popup],'
            + '[id*=Popup],[id*=modal],[id*=Modal],[class*=modal],[class*=popup],'
            + '[class*=alert],[class*=dialog]';
  for (const el of document.querySelectorAll(sel)) {
    const r = el.getBoundingClientRect();
    const cs = getComputedStyle(el);
    if (!r.width || !r.height || cs.visibility === 'hidden' || cs.display === 'none') continue;
    const name = el.id || el.className || el.tagName;
    const txt = (el.innerText || '').replace(/[\\s\\u00a0]+/g, ' ').trim().slice(0, 40);
    hits.push(String(name).slice(0, 40) + (txt ? ':' + txt : ''));
    if (hits.length >= 6) break;
  }
  return hits;
}"""


def _whats_open(page) -> str:
    """What dialog-ish thing IS on screen, when the thing we wanted is not.

    A log line saying an element is "not on screen" tells you what is missing and nothing about
    what is there instead - so two runs that skip the same optional step look identical whether
    the ERP put up a different confirmation, a validation message, or nothing at all. Reading it
    off the page turns the next run into evidence rather than another guess. Best effort, in
    every frame, and never allowed to disturb the run.
    """
    seen: list = []
    try:
        for scope in [page] + list(page.frames or []):
            try:
                for item in (scope.evaluate(_OPEN_JS) or []):
                    if item and item not in seen:
                        seen.append(item)
            except Exception:  # noqa: BLE001
                continue
            if len(seen) >= 4:
                break
    except Exception:  # noqa: BLE001
        return ""
    return ("  (on screen instead: " + "; ".join(seen[:4]) + ")") if seen else            "  (nothing dialog-like is open)"


def _absent_and_settled(page, sel: str, frames: list, budget_ms: int = 15000,
                        min_ms: int = 8000) -> bool:
    """Is this element genuinely not coming - or has the page simply not finished yet?

    An OPTIONAL step is skipped when its element is not there, and that skip used to be a flat
    three-second look. Three seconds is right for a screen that never came up; it is NOT right
    for a confirmation the ERP raises AFTER a save it is still processing. Steps 23 and 24 of
    this customer's script are exactly that - a "Proceed" and an "Ok" that follow a Save - and
    a save that takes longer than three seconds had them skipped before they could appear.

    So the two cases are told apart by asking the page whether it is still working. Absent AND
    idle means it is not coming: skip at once, which is what stopped a live job sitting on step
    23 for ninety seconds. Absent WHILE the page is still posting back means wait - it may yet
    arrive. The budget is the ceiling for that waiting, not the normal cost.
    """
    import time as _t

    deadline = _t.monotonic() + budget_ms / 1000.0
    # A floor as well as a ceiling. Asking "is the page busy?" is not enough on its own: this
    # ERP's postback flag goes quiet the instant a save finishes, and the confirmation it then
    # renders arrives AFTER that. Answering on the flag alone made the skip faster than the
    # flat three seconds it replaced - 0.9s - which is the opposite of the point.
    floor = _t.monotonic() + min_ms / 1000.0
    while True:
        if _present(page, sel, frames, timeout=GLANCE_MS):
            # On screen, but DISABLED (an auto-filled dependent dropdown with nothing else to
            # choose, say) - there is nothing for an optional step to do here either, same as
            # if it had never appeared at all. A control the ERP left genuinely usable still
            # counts as present below, so a real optional pick is never skipped by mistake.
            if _disabled_now(page, sel, frames):
                return True
            return False                       # it IS there - not absent at all
        try:
            busy = bool(page.evaluate(_POSTBACK_BUSY_JS)) or page.evaluate(
                "() => document.readyState") != "complete"
        except Exception:  # noqa: BLE001 — a page that cannot answer is not a page to wait on
            busy = False
        now = _t.monotonic()
        if now >= deadline or (not busy and now >= floor):
            return True
        page.wait_for_timeout(250)


def _disabled_now(page, sel: str, frames: list) -> bool:
    """Is the recorded element on screen but DISABLED right now - a control the ERP itself has
    locked (an auto-filled dependent dropdown with nothing left to choose, say) - as opposed to
    one that simply has not appeared yet. Used only to tell an OPTIONAL step's two kinds of
    "nothing to do here" apart (see _absent_and_settled's own use of this): a non-optional step
    still times out plainly on a disabled target, which is the honest answer when a real pick
    is actually expected there.
    """
    if not sel:
        return False
    try:
        loc = _scoped(page, frames, sel)
        for k in range(min(loc.count(), 10)):
            el = loc.nth(k)
            if el.is_visible():
                return el.is_disabled()
    except Exception:  # noqa: BLE001
        pass
    return False


def _repair_selector(page, step: dict, frames: list, timeout: int = 2500) -> str | None:
    """If a click step's recorded selector is gone but we know the element's text, hand back a
    text-based selector to use instead. Only for clicks — a fill must go in the field it was
    recorded against, never in whatever happens to carry the same words."""
    if (step.get("action") or "") not in ("click", "submit", "double_click"):
        return None
    label = step.get("description") or ""
    if not label:
        return None
    if _present(page, step.get("selector"), frames, timeout=timeout):
        return None                      # the recorded selector is fine - leave it alone
    # A double-click wants the ROW, and a row's text is also its link's text - so the general
    # clickable-by-text search hands back the link and the job run walks off to another site.
    # The one action where "the thing containing these words" beats "the clickable with these
    # words". Same rule in the recorder's replay, so both paths behave the same.
    if (step.get("action") or "") == "double_click":
        row = _row_selector(page, frames, label)
        if row:
            return row
    return _text_selector(page, frames, label)


# An ERP option that ends in a short bracketed code: "ORAGADAM (3)", "3 (3)", "BRANCH # 9 (9)".
# Only a SHORT code at the very END counts, so a name like "ABC (INDIA) PVT LTD" is left whole.
_OPTION_CODE = re.compile(r"^(.*?)\s*\(\s*([\w#./-]{1,8})\s*\)$")


def _strong_pick(value: str, options: list) -> str | None:
    """The option that IS the value - never a guess. Priorities 1-3 of the dropdown rule
    (4S, 2026-11-26):

      1. exact text (spaces / case / punctuation ignored);
      2. the option's NAME is the value - "3" -> "3 (3)", "ORAGADAM" -> "ORAGADAM (3)" - then an
         option that STARTS with the value as a whole word ("3" -> "3 - MAIN (3)");
      3. the bracketed CODE is the value (several share it -> the first of those).

    Found on SOFTLINK's quotation Address list "ORAGADAM (3)", "3 (3)", "BRANCH # 9 (9)",
    "0 (0)": asked for 3, the substring rung matched BOTH 3-bearing options and "3 (3)" won only
    by being shorter. A value must win by being the option's name, not by its length.

    None when nothing is that sure; _fuzzy_pick then tries the looser rungs."""
    def norm(s: str) -> str:
        return re.sub(r"\s+", " ", str(s or "").strip().lower())

    def bare(s: str) -> str:
        return re.sub(r"\s+", " ", re.sub(r"[^\w\s]+", " ", norm(s))).strip()

    v = norm(value)
    opts = [o for o in (options or []) if o and str(o).strip()]
    if not v or not opts:
        return None
    low = [(o, norm(o)) for o in opts]
    # 1 - exact.
    for o, ol in low:
        if ol == v:
            return o
    for o, ol in low:
        if bare(ol) == bare(v):
            return o
    # 2 - the name part (the option without its trailing "(code)") is the value...
    split = []
    for o, ol in low:
        m = _OPTION_CODE.match(ol)
        split.append((o, m.group(1).strip() if m else ol, m.group(2).strip() if m else ""))
    for o, name, _code in split:
        if name and name == v:
            return o
    for o, name, _code in split:
        if name and bare(name) and bare(name) == bare(v):
            return o
    #     ...or the option starts with the value as a whole word ("3" never takes "33 (33)").
    starts = [o for o, ol in low
              if ol.startswith(v) and len(ol) > len(v) and not (ol[len(v)].isalnum() or ol[len(v)] == "_")]
    if starts:
        return min(starts, key=lambda o: len(norm(o)))
    # 3 - the bracketed code is the value. When several options share it ("ORAGADAM (8)",
    #     "SEZ ORAGADAM (8)") the first of THEM is taken (4S's choice) - before this, "8" fell
    #     to the substring rung and took "83 (83)", a different code altogether.
    by_code = [o for o, _name, code in split if code and code == v]
    if by_code:
        return by_code[0]
    return None


def _fuzzy_pick(value: str, options: list) -> str | None:
    """Best match of `value` among `options` (case-insensitive). ERP dropdowns rarely hold the
    exact extracted text, so match tolerantly - but in a fixed order of how SURE each rung is:
    _strong_pick first (exact, the option's name, starts-with, a unique code), only then
    substring -> same words -> closest by difflib ratio (>=0.6). Returns the chosen option
    string, or None if nothing is close."""
    import difflib

    strong = _strong_pick(value, options)
    if strong is not None:
        return strong

    def norm(s: str) -> str:
        # Collapse runs of whitespace and drop the punctuation ERPs sprinkle differently.
        # "SHANGHAI , CHINA" and "SHANGHAI, CHINA" are the same place; "  ultratech   cement"
        # is the same company as "ULTRATECH CEMENT". Only stripping the ends missed both.
        s = re.sub(r"\s+", " ", str(s or "").strip().lower())
        return s

    def bare(s: str) -> str:
        # Punctuation becomes a space, then the spaces collapse. Without that second step
        # "SHANGHAI , CHINA" bares to three spaces where "SHANGHAI, CHINA" bares to two, so
        # the "exact ignoring punctuation" rung below could never fire on its own example -
        # it fell through to substring and answered "SHANGHAI".
        return re.sub(r"\s+", " ", re.sub(r"[^\w\s]+", " ", norm(s))).strip()

    def toks(s: str) -> set:
        return {t for t in bare(s).split(" ") if t}

    v = norm(value)
    opts = [o for o in (options or []) if o and str(o).strip()]
    if not v or not opts:
        return None
    low = [(o, norm(o)) for o in opts]
    for o, ol in low:                       # exact, once whitespace is normalised
        if ol == v:
            return o
    for o, ol in low:                       # exact ignoring punctuation too
        if bare(ol) == bare(v):
            return o
    # Substring - but the two directions are NOT equally good. An option that CONTAINS
    # everything asked for keeps all of it; an option the value merely STARTS WITH drops the
    # rest, and for a branch the rest is the whole point.
    #
    # Found live 2026-11-24: the ERP lists "KANCHIPURAM 19 (19)" and plain "KANCHIPURAM" for
    # the same importer. Asked for "KANCHIPURAM 19" both matched - one holding it, one held by
    # it - and the old rule then scored them on closeness of LENGTH alone:
    #     "KANCHIPURAM 19 (19)"  19 chars vs 14  -> 5
    #     "KANCHIPURAM"          11 chars vs 14  -> 3   picked, wrong branch
    # The entry was filed against the wrong branch and the log said only "select ok".
    #
    # So: the options that hold the whole value first, closest length among THOSE; only when
    # none holds it do the shorter, lossy ones come into play.
    holds = [(o, ol) for o, ol in low if v in ol]
    if holds:
        return min(holds, key=lambda p: abs(len(p[1]) - len(v)))[0]
    subs = [o for o, ol in low if ol in v]
    if subs:
        return min(subs, key=lambda o: abs(len(norm(o)) - len(v)))
    holds = [(o, ol) for o, ol in low if bare(v) in bare(ol)]
    if holds:
        return min(holds, key=lambda p: abs(len(bare(p[0])) - len(bare(v))))[0]
    subs = [o for o, ol in low if bare(ol) in bare(v)]
    if subs:
        return min(subs, key=lambda o: abs(len(bare(o)) - len(bare(v))))
    # WORD OVERLAP, before falling back to character similarity. An extractor can hand back
    # the same words in another order — "españa valencia" for "VALENCIA, ESPAÑA" — which
    # scores badly character-by-character but is obviously the right option.
    vt = toks(v)
    if vt:
        scored = []
        for o, ol in low:
            ot = toks(ol)
            if not ot:
                continue
            shared = len(vt & ot)
            if shared:
                # every word of the shorter side found in the longer one == a full match
                scored.append((shared / min(len(vt), len(ot)), shared, o))
        if scored:
            scored.sort(reverse=True)
            frac, _shared, o = scored[0]
            if frac >= 0.999:
                return o
    best, best_ratio = None, 0.0            # closest by similarity
    for o, ol in low:
        r = difflib.SequenceMatcher(None, v, ol).ratio()
        if r > best_ratio:
            best, best_ratio = o, r
    return best if best_ratio >= 0.6 else None


def _select_fuzzy(loc, value: str) -> bool:
    """Pick the closest <option> in a native <select>, tolerant of ERP wording.

    Order (4S, 2026-11-26) - what the user SEES first, the hidden code only after it:
      1. the visible text exactly;
      2. a sure visible match - the option's name / starts-with / its unique bracketed code
         (_strong_pick): "3" -> "3 (3)", never "ORAGADAM (3)";
      3. the hidden option value exactly - a dropdown that shows "Transaction" but stores "T";
      4. the looser visible rungs (substring, words, spelling), then the same on hidden values.
    The hidden value used to be tried second, so two options sharing it ("ORAGADAM (3)" and
    "3 (3)" both stored as 3) went to whichever came first in the list."""
    try:                                                   # 1 - exact visible text
        loc.select_option(label=value, timeout=4000)
        return True
    except Exception:  # noqa: BLE001
        pass
    try:
        pairs = loc.evaluate("el => Array.from(el.options).map(o => [o.label || o.textContent || '', o.value])")
    except Exception:  # noqa: BLE001
        pairs = []
    sure = _strong_pick(value, [p[0] for p in pairs if p and p[0]])
    if sure:                                               # 2 - sure visible match
        try:
            loc.select_option(label=str(sure).strip(), timeout=4000)
            return True
        except Exception:  # noqa: BLE001
            pass
    try:                                                   # 3 - hidden value, exact
        loc.select_option(value=value, timeout=4000)
        return True
    except Exception:  # noqa: BLE001
        pass
    match = _fuzzy_pick(value, [p[0] for p in pairs if p and p[0]])
    if match:
        try:
            loc.select_option(label=str(match).strip(), timeout=4000)
            return True
        except Exception:  # noqa: BLE001
            pass
    vmatch = _fuzzy_pick(value, [p[1] for p in pairs if p and p[1]])
    if vmatch:
        try:
            loc.select_option(value=vmatch, timeout=4000)
            return True
        except Exception:  # noqa: BLE001
            pass
    return False


# STRICT selectors only match real autocomplete widgets — safe to keyboard-select on.
# BROAD adds generic dropdown/list containers; used only for fields the recorder already
# marked as type-aheads (where a suggestion list is expected).
_STRICT_SUGGESTION_SELECTORS = (
    ".ui-menu-item", ".ui-autocomplete li", 'ul.ui-autocomplete li', '[role="option"]',
    ".tt-suggestion", ".autocomplete-suggestion", ".select2-results__option",
    ".easy-autocomplete li", ".awesomplete li", ".typeahead li",
    # Component-library dropdowns render their options as DIVs, not <li>, with the library's
    # own class prefix. None of the jQuery-era selectors above match them, so a react-select
    # or Angular Material list looked empty and the option could never be clicked.
    '[class*="select__option"]', '[class*="-option__"]',
    "mat-option", ".mat-option", "[class*=MuiMenuItem]", "[class*=MuiAutocomplete-option]",
    ".ui-selectonemenu-item", ".ant-select-item-option", "[class*=chakra-menu__menuitem]",
    ".v-list-item", ".p-dropdown-item",
)
_BROAD_SUGGESTION_SELECTORS = _STRICT_SUGGESTION_SELECTORS + (".dropdown-menu li", ".dropdown-item", "li")


def _typeahead_candidates(page, scope, strict: bool = False):
    """Ordered (text, element) of VISIBLE type-ahead suggestions. Searches the field's own
    frame AND the top document (some widgets portal the list out of the input's frame).
    `strict` matches only real autocomplete widgets — never generic page <li> (nav menus),
    so a plain text field is never mistaken for a type-ahead."""
    selectors = _STRICT_SUGGESTION_SELECTORS if strict else _BROAD_SUGGESTION_SELECTORS
    roots = [scope] if page is scope else [scope, page]
    for root in roots:
        for css in selectors:
            try:
                loc = root.locator(css)
                n = min(loc.count(), 30)
            except Exception:  # noqa: BLE001
                continue
            cands = []
            for i in range(n):
                try:
                    el = loc.nth(i)
                    if not el.is_visible():
                        continue
                    t = (el.inner_text(timeout=400) or "").strip()
                except Exception:  # noqa: BLE001
                    continue
                if t:
                    cands.append((t, el))
            if cands:
                return cands
    return []


def _click_option_by_text(page, scope, value: str) -> bool:
    """Click a dropdown item by its visible text, wherever the widget rendered it.

    Custom dropdowns - ASP.NET WebForms, jQuery UI, select2, React - usually paint their open
    list into a container at the END of <body>, not inside the box that was clicked. A search
    scoped to the clicked element therefore finds nothing, which is why typing into the visible
    div looked like it did nothing at all. Search the whole page, most specific markup first.
    """
    needle = (value or "").strip()
    if not needle:
        return False
    exact = re.compile(r"^\s*" + re.escape(needle) + r"\s*$", re.I)
    for root in (scope, page):
        for sel in ('[role="option"]', ".dropdown-item", ".select2-results__option",
                    ".ui-menu-item", "li", "option", "a", "td", "span", "div"):
            try:
                items = root.locator(sel).filter(has_text=exact)
                count = min(items.count(), 8)
            except Exception:  # noqa: BLE001
                continue
            for i in range(count):
                item = items.nth(i)
                try:
                    if item.is_visible():
                        item.click(timeout=2500)
                        page.wait_for_timeout(250)
                        return True
                except Exception:  # noqa: BLE001
                    continue
    return False


def _control_state(loc) -> str | None:
    """What a form control currently shows — its value if it is an input, otherwise its text.

    Used to tell whether an action actually committed. A react-select style control is a
    <div>, not an <input>, so input_value() throws on it and its selection only shows as text.
    """
    try:
        return loc.input_value(timeout=800)
    except Exception:  # noqa: BLE001
        pass
    try:
        return (loc.inner_text(timeout=800) or "").strip()
    except Exception:  # noqa: BLE001
        return None


# The answer a dialog step has armed, per page: [accept?, reply text]. A LIST so the value
# can be updated in place - the listener below reads it at the moment the popup appears, so
# re-arming never has to add or remove a listener. Weak keys: a closed page drops out.
_DIALOG_ANSWERS: "weakref.WeakKeyDictionary" = weakref.WeakKeyDictionary()


# An UN-RECORDED dialog (no `dialog` step ever armed an answer for it) whose own wording
# describes losing/discarding something - accepting one of these is how a Save the ERP
# actually REJECTED got read as "close the form?" and silently thrown away: the entry
# vanished, a brand new blank form opened in its place, and the recorded script then spent
# its whole run guessing at controls on a screen that had nothing to do with the job, before
# finally giving up. Found live on two separate jobs, same wording both times.
_DESTRUCTIVE_DIALOG_WORDS = ("close", "leave", "discard", "cancel", "unsaved", "lose")


# "If this alert pops up, press X" - a `dialog` step marked optional (is_optional) is not armed
# at its position like an ordinary dialog step. It is a RULE for the whole run: whenever an
# alert whose wording matches it appears - at any point, as often as it appears - it gets the
# button that step names; when it never appears, the step simply does nothing. Built for alerts
# that never showed up while the script was recorded but do turn up on real jobs (a credit-limit
# warning for one customer, a duplicate-invoice confirm). Rules live per browser CONTEXT, so
# every tab the ERP opens is covered.
_DIALOG_RULES: "weakref.WeakKeyDictionary" = weakref.WeakKeyDictionary()

# How alike an alert's wording must be to a rule's recorded wording to count as the same alert
# when neither contains the other - the same alert usually differs only in the customer name,
# invoice number or amount it quotes. Measured on real wording: the credit-limit alert for two
# different customers scores 0.77; a different alert sharing "do you want to continue?" 0.5.
ALERT_SIMILARITY = 0.7
# ... and the same alert around a long customer name can fall under any ratio, so this too
# counts: the same opening AND the same ending, only the middle (the name, the number) differing.
ALERT_SAME_ENDS = 12


def _norm_alert(text: str | None) -> str:
    return " ".join(str(text or "").lower().split())


def alert_text_matches(expected: str | None, message: str | None) -> bool:
    """Does this alert's wording match a rule's? Empty expected text matches any alert (a
    deliberate catch-all a Super Admin can set up by clearing the wording)."""
    import difflib

    e, m = _norm_alert(expected), _norm_alert(message)
    if not e:
        return True
    if not m:
        return False
    if e in m or m in e:
        return True
    if difflib.SequenceMatcher(None, e, m).ratio() >= ALERT_SIMILARITY:
        return True
    import os.path

    head = len(os.path.commonprefix([e, m]))
    tail = len(os.path.commonprefix([e[::-1], m[::-1]]))
    return head >= ALERT_SAME_ENDS and tail >= ALERT_SAME_ENDS


def is_alert_rule(step: dict) -> bool:
    """A dialog step marked optional is an "if this alert comes" rule, not a positional arm."""
    return ((step or {}).get("action") == "dialog" and bool((step or {}).get("is_optional"))
            and not (step or {}).get("disabled"))


def _rule_from_step(step: dict, step_no: int) -> dict:
    return {
        "step_no": step_no,
        "text": step.get("description") or "",
        "accept": str(step.get("value") or "accept").strip().lower() != "dismiss",
        "reply": step.get("prompt_text") or "",
    }


def set_dialog_rules(ctx, steps: list[dict]) -> int:
    """Register every "if this alert comes" step of a script on this browser context. Returns
    how many there were, for the log."""
    rules = [_rule_from_step(st, n + 1) for n, st in enumerate(steps or []) if is_alert_rule(st)]
    try:
        _DIALOG_RULES[ctx] = rules
    except TypeError:   # not weak-referenceable (a test double) - rules simply do not apply
        return 0
    return len(rules)


def add_dialog_rule(ctx, step: dict, step_no: int) -> None:
    """One rule more, for the recorder's step-by-step replay, which reaches steps one at a time."""
    try:
        rules = _DIALOG_RULES.setdefault(ctx, [])
    except TypeError:
        return
    rules[:] = [r for r in rules if r["step_no"] != step_no] + [_rule_from_step(step, step_no)]


def matching_dialog_rule(page, message: str | None) -> dict | None:
    """The "if this alert comes" step that covers this alert, if any. Rules with wording are
    tried before a catch-all with none, so a specific answer always beats a general one."""
    try:
        rules = _DIALOG_RULES.get(page.context) if page is not None else None
    except Exception:  # noqa: BLE001 - closed page, test double: no rule
        rules = None
    for rule in sorted(rules or [], key=lambda r: not r["text"]):
        if alert_text_matches(rule["text"], message):
            return rule
    return None


def _dialog_answer(page, message: str = "", assume_pick_confirm: bool = False) -> tuple[bool, str]:
    """How the popup on this page should be answered: (accept?, text for a prompt).

    Defaults to accepting, which is what a person clicking through by hand would do and what
    keeps the page - and the recorder screenshot - from freezing on an unanswered alert. The
    one exception: a dialog whose own wording is asking permission to close/leave/discard
    something (see _DESTRUCTIVE_DIALOG_WORDS) defaults to DISMISS instead - the safe read of
    "close the form?" is "no, don't", not "sure, go ahead" - UNLESS the step that armed an
    answer was ITSELF recorded against a dialog that also talked about closing/discarding (the
    recorder genuinely saw and accepted exactly this kind of prompt here), in which case the
    recorded answer is trusted as originally intended rather than second-guessed.

    An armed answer that carries the dialog message it was ACTUALLY recorded against (see
    _arm_dialog's own `description`) is checked against this one too - found live on
    JOB-3DA007: a credit-limit warning armed "accept" early in the run (recorded for a message
    naming one customer's own credit limit), stayed armed for the rest of the run since that
    credit-limit dialog itself never actually fired, and then blindly accepted a LATER,
    completely unrelated "are you sure you want to close the form ?" popup instead of the safe
    dismiss - discarding a save the ERP had actually rejected. An arm recorded against a
    NON-destructive message must never cover for a genuinely destructive one it was never
    recorded against. An arm carrying no description at all (anything armed outside the normal
    _arm_dialog path) still wins outright exactly as before - only a real, described arm gets
    this comparison.

    assume_pick_confirm flips the destructive-wording exception back to accept: the live run
    passes it when a double_click (always a list-picker row selection here, never anything
    else) just ran - the popup confirming it wants to close right after a row was picked IS
    the pick, not a warning about losing work.

    An "if this alert comes" step (matching_dialog_rule) beats all of the above: it is a
    person's explicit choice for exactly this alert, so it is trusted as given.
    """
    rule = matching_dialog_rule(page, message)
    if rule is not None:
        return rule["accept"], rule["reply"]
    try:
        cell = _DIALOG_ANSWERS.get(page) if page is not None else None
    except TypeError:      # not weak-referenceable
        cell = None
    low = (message or "").lower()
    is_destructive = any(w in low for w in _DESTRUCTIVE_DIALOG_WORDS)
    if cell:
        armed_accept, armed_reply = bool(cell[0]), cell[1]
        if len(cell) > 2:
            armed_description = (cell[2] or "").lower()
            armed_is_destructive = any(w in armed_description for w in _DESTRUCTIVE_DIALOG_WORDS)
            if is_destructive and not armed_is_destructive:
                return assume_pick_confirm, ""
        return armed_accept, armed_reply
    if is_destructive:
        return assume_pick_confirm, ""
    return True, ""


# One DevTools session per page, reused. Opening one costs a round trip, and this is asked on
# every touch.
_CDP_SESSIONS: "weakref.WeakKeyDictionary" = weakref.WeakKeyDictionary()


def _has_click_listener(page, x: float, y: float, hops: int = 3) -> bool:
    """Does anything at this point actually listen for a click?

    Page JavaScript cannot answer this. Listeners attached with addEventListener are not
    enumerable from inside the page, so an ERP tab built as a <td> with its handler attached in
    script - no inline onclick, no cursor:pointer - looks EXACTLY like a plain data cell. The
    recorder therefore offered "Pick data" on the Entity/Shipment/Invoice tabs of a Logi-Sys
    form, as though the intent were to read a value out of them.

    The DevTools protocol can enumerate them. Bubbling means a listener on an ancestor is
    enough - clicking the child still fires it - so this only has to answer yes/no over a few
    levels, not work out which element owns the handler.

    Any failure answers False, which simply leaves the previous behaviour in place.
    """
    try:
        sess = _CDP_SESSIONS.get(page)
        if sess is None:
            sess = page.context.new_cdp_session(page)
            _CDP_SESSIONS[page] = sess
        # Resolve the same element the descriptor did, including through open shadow roots.
        expr = (
            "(() => { let el = document.elementFromPoint(%s, %s); let g = 0;"
            " while (el && el.shadowRoot && g++ < 6) {"
            "   const inner = el.shadowRoot.elementFromPoint(%s, %s);"
            "   if (!inner || inner === el) break; el = inner; }"
            " return el; })()" % (x, y, x, y)
        )
        res = sess.send("Runtime.evaluate", {"expression": expr, "returnByValue": False})
        oid = ((res or {}).get("result") or {}).get("objectId")
        if not oid:
            return False
        for _ in range(max(1, hops + 1)):
            got = sess.send("DOMDebugger.getEventListeners", {"objectId": oid, "depth": 0})
            for listener in (got or {}).get("listeners") or []:
                if listener.get("type") in ("click", "mousedown", "mouseup", "dblclick"):
                    return True
            up = sess.send("Runtime.callFunctionOn", {
                "objectId": oid,
                "functionDeclaration": "function () { return this.parentElement; }",
                "returnByValue": False,
            })
            oid = ((up or {}).get("result") or {}).get("objectId")
            if not oid:
                break
        return False
    except Exception:  # noqa: BLE001 - no DevTools, wrong browser, protocol change: say no
        return False


def _arm_dialog(page, step: dict) -> str:
    """Answer the next native alert/confirm/prompt the way this step recorded it.

    Playwright dismisses dialogs by default, so a confirm-on-submit would silently CANCEL the
    entry. The answer is armed BEFORE the click that triggers it and stays armed until another
    dialog step changes it - the same confirm often reappears once per row of a grid loop.

    Only ever ONE listener per page. page.on() adds rather than replaces, so arming twice used
    to stack handlers and the OLDEST answer won: a draft that accepts its first popup and must
    dismiss its second would accept both. Returns the verb, for the log.
    """
    accept = str(step.get("value") or "accept").strip().lower() != "dismiss"
    reply = step.get("prompt_text") or ""
    # The dialog THIS step was actually recorded against, e.g. "Credit Limit for NOKIA... has
    # exhausted" - compared against whatever dialog really fires, in _dialog_answer, so an
    # armed "accept" can never blindly override the destructive-wording safety net for some
    # LATER, unrelated dialog it was never recorded against (see that function's own comment).
    description = step.get("description") or ""
    cell = _DIALOG_ANSWERS.get(page)
    if cell is None:
        _DIALOG_ANSWERS[page] = [accept, reply, description]

        def _on_dialog(d, page=page):
            a, r = _dialog_answer(page, d.message)
            try:
                d.accept(r) if a else d.dismiss()
            except Exception:  # noqa: BLE001
                pass

        page.on("dialog", _on_dialog)
    else:
        cell[0], cell[1] = accept, reply
        if len(cell) > 2:
            cell[2] = description
        else:
            cell.append(description)
    return "accept" if accept else "dismiss"


def _read_text(loc, kind: str | None = None) -> str:
    """What an element reports as its content, honouring the step capture_kind.

    A <select> is why this cannot just be inner_text: inner_text on a dropdown returns EVERY
    option, so a captured dropdown used to store the whole list rather than what was chosen.
    kind "value" asks for what the form submits, "text" for the label shown on screen. A
    react-select style control is a <div>, so input_value() throws on it and the label is all
    there is - hence the fallbacks rather than a single read.
    """
    want = (kind or "").strip().lower()
    try:
        tag = str(loc.evaluate("e => e.tagName") or "").upper()
    except Exception:  # noqa: BLE001
        tag = ""
    if tag == "SELECT":
        try:
            if want == "value":
                return (loc.input_value(timeout=2000) or "").strip()
            return (loc.evaluate(
                """e => { const o = e.selectedOptions ? e.selectedOptions[0] : null;
                          return o ? o.text : ""; }""") or "").strip()
        except Exception:  # noqa: BLE001
            pass
    if want == "value" or tag in ("INPUT", "TEXTAREA"):
        try:
            v = (loc.input_value(timeout=2000) or "").strip()
            if v or want == "value":
                return v
        except Exception:  # noqa: BLE001
            pass
    try:
        t = (loc.inner_text(timeout=6000) or "").strip()
    except Exception:  # noqa: BLE001
        t = ""
    if t:
        return t
    try:
        return (loc.input_value(timeout=2000) or "").strip()
    except Exception:  # noqa: BLE001
        return ""


# Is this suggestion the one the widget currently has HIGHLIGHTED (the one Enter would take)?
# Every library marks it its own way - react-select "...__option--is-focused", select2
# "...--highlighted", jQuery UI "ui-state-active" (on the item or the wrapper inside it), MUI
# "Mui-focused", Ant "...-option-active", typeahead.js "tt-cursor", Angular Material
# "mat-active", Bootstrap "active" - or with a data- attribute. Deliberately NOT aria-selected:
# several libraries use that for the option that is the field's current VALUE, not the highlight.
_HIGHLIGHTED_JS = r"""
(el) => {
  const re = /(--is-focused|--highlighted|--active|ui-state-active|ui-state-focus|Mui-focused|Mui-focusVisible|-option-active|tt-cursor|mat-active|mat-mdc-option-active|p-focus|is-highlighted|(^|\s)(active|highlighted|focused|hover)(\s|$))/;
  const marked = (n) => {
    if (!n || !n.getAttribute) return false;
    if (re.test(String(n.getAttribute('class') || ''))) return true;
    for (const a of ['data-focus', 'data-focused', 'data-highlighted', 'data-active', 'data-active-item']) {
      const v = n.getAttribute(a);
      if (v !== null && v !== 'false') return true;
    }
    return false;
  };
  if (marked(el)) return true;
  for (const c of el.querySelectorAll('*')) if (marked(c)) return true;
  return false;
}
"""


def _highlighted_index(cands) -> int | None:
    """Which of these suggestions the widget has highlighted right now, or None when none is
    (or when this widget does not show its highlight in any way we can read)."""
    for i, (_text, el) in enumerate(cands):
        try:
            if el.evaluate(_HIGHLIGHTED_JS):
                return i
        except Exception:  # noqa: BLE001
            continue
    return None


def _same_option(a: str | None, b: str | None) -> bool:
    def norm(x):
        return re.sub(r"\s+", " ", str(x or "").strip().lower())
    return bool(norm(a)) and norm(a) == norm(b)


def _commit_typeahead(page, scope, loc, value: str, strict: bool = False) -> bool:
    """Select the best-matching suggestion. KEYBOARD first (arrow to the fuzzy-best item then
    Enter — fires the widget's real select handler; 'only-selected' fields ignore a plain
    click), then click that item. With strict=True, if NO real widget list is visible it does
    nothing (never blindly presses Enter on a plain field — that could submit the form).

    The option taken must be the one that was matched - not its neighbour. This used to press
    ArrowDown (position + 1) times, right for a list that highlights nothing until a key is
    pressed (jQuery UI) and one too many for a list that already highlights its first option
    when it opens (react-select, select2). On the ERP's branch box the list read "Chennai",
    "Chennai FTWZ", the job said Chennai, and the run logged in as Chennai FTWZ. So:
      1. arrows are counted from where the highlight actually IS;
      2. Enter is pressed only once the highlight is seen on the matched option - when it is
         seen on another one, the matched option is clicked instead;
      3. whatever the widget then shows is checked: if it shows a DIFFERENT option from the
         list, the list is opened again and the matched option clicked.
    """
    cands = _typeahead_candidates(page, scope, strict=strict)
    if cands:
        texts = [t for t, _ in cands]
        match = _fuzzy_pick(value, texts)
        idx = texts.index(match) if match in texts else 0
        wanted = texts[idx]
        others = [t for t in texts if not _same_option(t, wanted)]
        # What the control shows now, so we can tell whether the keyboard actually committed
        # anything. Pressing keys at a widget that ignores them raises nothing at all, so
        # "no exception" is not evidence the option was chosen — and reporting success with
        # the field still empty is worse than failing.
        before = _control_state(loc)
        committed = False
        try:
            start = _highlighted_index(cands)
            moves = idx + 1 if start is None else idx - start
            for _ in range(abs(moves)):
                loc.press("ArrowDown" if moves > 0 else "ArrowUp")
                page.wait_for_timeout(80)
            landed = _highlighted_index(cands)
            if landed is None or landed == idx:
                loc.press("Enter")
                page.wait_for_timeout(250)
                committed = _control_state(loc) != before
        except Exception:  # noqa: BLE001
            pass
        if not committed:
            try:
                # The keyboard did nothing, or was on the wrong option — click the matched one.
                cands[idx][1].click(timeout=3000)
                page.wait_for_timeout(250)
                committed = True
            except Exception:  # noqa: BLE001
                pass
        if committed:
            # 3 - the neighbour was taken after all (a highlight we could not read).
            shown = _control_state(loc)
            if any(_same_option(shown, t) for t in others):
                _repick_option(page, scope, loc, value, wanted, strict)
            return True
    if strict:
        return False   # plain field, no widget list → don't risk an Enter/submit
    try:
        loc.press("ArrowDown")   # recorded type-ahead but list not detected → take first item
        loc.press("Enter")
        return True
    except Exception:  # noqa: BLE001
        return False


def _repick_option(page, scope, loc, value: str, wanted: str, strict: bool) -> bool:
    """The widget ended up showing a different option from the one matched: open its list
    again and CLICK the matched one. Best effort - never raises."""
    try:
        loc.click(timeout=4000)
        typer = loc
        try:
            if not loc.first.evaluate(
                "e => ['INPUT','TEXTAREA'].includes(e.tagName) || e.isContentEditable"
            ):
                inner = loc.locator(
                    "input:not([type=hidden]):not([type=checkbox]):not([type=radio])")
                if inner.count() > 0:
                    typer = inner.first
        except Exception:  # noqa: BLE001
            pass
        try:
            typer.fill("")
        except Exception:  # noqa: BLE001
            pass
        typer.type(value, delay=25, timeout=8000)
        page.wait_for_timeout(600)
        for text, el in _typeahead_candidates(page, scope, strict=strict):
            if _same_option(text, wanted):
                el.click(timeout=3000)
                page.wait_for_timeout(250)
                return True
    except Exception:  # noqa: BLE001
        pass
    return False


# Wait until a document stops changing. Resolves once `ms` passes with no mutation, or at the
# hard cap - a page with a spinner or a clock never goes quiet, and a step must not hang on it.
_QUIET_JS = """
(opts) => new Promise((resolve) => {
  const quiet = opts.quiet, cap = opts.cap;
  let timer = null;
  const stop = (why) => { try { obs.disconnect(); } catch (e) {} resolve(why); };
  const obs = new MutationObserver(() => {
    if (timer) clearTimeout(timer);
    timer = setTimeout(() => stop('quiet'), quiet);
  });
  try {
    obs.observe(document.documentElement,
                {childList: true, subtree: true, attributes: true, characterData: true});
  } catch (e) { resolve('no-observer'); return; }
  timer = setTimeout(() => stop('quiet'), quiet);
  setTimeout(() => stop('cap'), cap);
})
"""


# Everything _settle_postback does INSIDE a frame shares this one budget. Deliberately small:
# it is the difference between a slow step and a job that runs out of time waiting.
_FRAME_SETTLE_BUDGET_MS = 6000


def _frame_for(page, frames):
    """The Frame a step's iframe chain points at, or None if it cannot be resolved."""
    node = page
    for sel in frames or []:
        try:
            handle = node.query_selector(sel)
            if handle is None:
                return None
            inner = handle.content_frame()
            if inner is None:
                return None
            node = inner
        except Exception:  # noqa: BLE001
            return None
    return None if node is page else node


_WEBFORMS_JS = ("() => { try { return !!(window.Sys && Sys.WebForms"
                " && Sys.WebForms.PageRequestManager); } catch (e) { return false; } }")

# An UpdatePanel says so while it is working. This is the only RELIABLE signal that a postback
# has finished: a DOM-quiet check cannot tell "nothing will change" from "the change has not
# started yet", and networkidle never arrives on an app that holds a socket open.
_POSTBACK_BUSY_JS = ("() => { try { const m = window.Sys && Sys.WebForms"
                     " && Sys.WebForms.PageRequestManager;"
                     " return m ? !!m.getInstance().get_isInAsyncPostBack() : false; }"
                     " catch (e) { return false; } }")


def _is_webforms(scope) -> bool:
    """Does this page/frame run ASP.NET WebForms, so its postback flag can be trusted?"""
    try:
        return bool(scope.evaluate(_WEBFORMS_JS))
    except Exception:  # noqa: BLE001
        return False


def _await_postback_flag(scope, budget_ms: int) -> int:
    """Wait while an async postback is in flight. Returns the milliseconds left of the budget.

    Costs nothing when nothing is posting back, which is the ordinary case - the point of
    reading the flag instead of waiting on the network is that it answers immediately.
    """
    left = int(budget_ms)
    while left > 0:
        try:
            if not scope.evaluate(_POSTBACK_BUSY_JS):
                break
        except Exception:  # noqa: BLE001
            break
        scope.wait_for_timeout(150)
        left -= 150
    return max(0, left)


def _settle_postback(page, timeout: int = 6000, frames=None) -> None:
    """Wait out an ASP.NET postback.

    A WebForms control usually calls __doPostBack on change: the whole page reloads, or an
    UpdatePanel swaps part of it over XHR. Either way the element just interacted with is
    replaced, so the next action must not start until it has finished - otherwise it lands on
    a stale node and silently does nothing.

    `frames` matters more than it looks. When the form lives in an iframe - Live Impex puts the
    whole Import Document screen inside #ifrmInfo - the TOP page is already idle, so the waits
    below return at once and the next step starts while the iframe is still rendering. That is
    what made a click on the Shipment tab report ok and leave the screen on Entity: the click
    landed, the engine simply moved on too early. Waiting on the frame's own load state is not
    enough either, because the re-render can be pure JavaScript with no network at all - so the
    frame's DOM is watched until it stops changing.
    """
    try:
        page.wait_for_load_state("domcontentloaded", timeout=timeout)
    except Exception:  # noqa: BLE001
        pass
    # This networkidle used to get the WHOLE 6s budget, and an ERP that holds a socket open
    # never fires it - so it burned all 6s, every time. A step settles TWICE, so with _settle's
    # own two waits that came to 1.5+6+1.5+6 = 15s per step. Measured on a page shaped like the
    # ERP's: 16.5s to tick one checkbox that was visible from the start.
    #
    # Where the app IS WebForms, networkidle is not the signal at all - the postback flag below
    # is, and it is authoritative - so a brief look for a burst of XHRs is enough. Where it is
    # not WebForms there is no flag to read, so that case keeps a real wait.
    webforms = _is_webforms(page)
    try:
        page.wait_for_load_state(
            "networkidle", timeout=400 if webforms else min(timeout, 1500))
    except Exception:  # noqa: BLE001
        page.wait_for_timeout(150)
    # The postback flag, on the TOP PAGE as well. It used to be read only inside an iframe, so a
    # WebForms screen whose form is NOT in a frame - which is most of them - was never asked the
    # one question that actually answers "has the postback finished", and the blind networkidle
    # above was all that stood in for it.
    if webforms:
        _await_postback_flag(page, timeout)
    if not frames:
        return
    frame = _frame_for(page, frames)
    if frame is None:
        return
    # ONE budget for all the frame work, not a timeout per wait. Four 6-second waits plus a
    # 6-second poll came to ~31s per call - and a step settles twice, so three slow steps could
    # spend a whole 180s job budget waiting. In the ordinary case every wait below returns at
    # once; this only bounds the pathological page.
    #
    # The caller's own `timeout`, not the separate _FRAME_SETTLE_BUDGET_MS constant - every
    # existing call site passes the default (6000, the same number that constant held), so
    # this changes nothing for them. A caller that deliberately asks for longer - a step that
    # just submitted an uploaded file for slow server-side validation, say - used to have that
    # ignored here even though `frames` is exactly the scope doing the actual waiting; the
    # longer budget only ever reached the top page's own wait, never the frame's.
    import time as _t

    frame_budget = timeout
    started = _t.monotonic()

    def _left() -> int:
        return max(0, frame_budget - int((_t.monotonic() - started) * 1000))

    # Same reasoning as the top page: where the frame is WebForms its flag is the answer, so
    # networkidle only needs to catch a burst; where it is not, keep a real wait.
    frame_webforms = _is_webforms(frame)
    try:
        frame.wait_for_load_state("domcontentloaded", timeout=_left())
    except Exception:  # noqa: BLE001
        pass
    if _left() > 0:
        try:
            frame.wait_for_load_state(
                "networkidle", timeout=min(400 if frame_webforms else 1500, _left()))
        except Exception:  # noqa: BLE001
            pass
    if frame_webforms:
        _await_postback_flag(frame, _left())
    # Then a short quiet window so the re-render has painted before the next step reads it -
    # capped by whatever is left of the budget rather than a fixed 1.5s.
    cap = min(1200, _left())
    if cap > 200:
        try:
            frame.evaluate(_QUIET_JS, {"quiet": 250, "cap": cap})
        except Exception:  # noqa: BLE001
            pass


def _radio_or_check_by_label(scope, value: str) -> bool:
    """Tick the radio/checkbox in a group whose label reads `value`.

    An ASP.NET RadioButtonList / CheckBoxList is a <table> of inputs each followed by a
    <label>. It looks like a dropdown to a person but there is no <select> to choose from.
    """
    needle = (value or "").strip()
    if not needle:
        return False
    exact = re.compile(r"^\s*" + re.escape(needle) + r"\s*$", re.I)
    try:
        labels = scope.locator("label").filter(has_text=exact)
        for i in range(min(labels.count(), 6)):
            lab = labels.nth(i)
            try:
                for_id = lab.get_attribute("for")
            except Exception:  # noqa: BLE001
                for_id = None
            try:
                if for_id:
                    box = scope.locator(f"#{for_id}")
                    if box.count() and box.first.is_visible():
                        box.first.check(timeout=3000)
                        return True
                if lab.is_visible():
                    lab.click(timeout=3000)
                    return True
            except Exception:  # noqa: BLE001
                continue
    except Exception:  # noqa: BLE001
        pass
    return False


def _set_choice(page, scope, loc, value: str) -> tuple[bool, str]:
    """Put `value` into whatever kind of chooser this element turns out to be.

    An ERP renders a dropdown half a dozen ways, and an ASP.NET screen often uses several at
    once: a plain <select>; a styled div wrapping a hidden <select>; a RadioButtonList table;
    a Telerik / select2 / Kendo / jQuery widget that paints its list at the end of <body>; or a
    real type-ahead input. Each needs a different gesture, and using the wrong one looks
    exactly like "nothing happened" - which is how a value silently fails to reach the ERP.

    Returns (applied, action) where `action` is the step type that should be RECORDED:
    'select' for a genuine <select>, otherwise 'autocomplete'.
    """
    # 1 - a real <select>, either this element or one wrapped inside the styled box clicked.
    target = None
    try:
        if (loc.first.evaluate("e => e.tagName") or "").upper() == "SELECT":
            target = loc.first
    except Exception:  # noqa: BLE001
        pass
    if target is None:
        try:
            inner = loc.locator("select")
            if inner.count() > 0:
                target = inner.first
        except Exception:  # noqa: BLE001
            target = None
    if target is not None:
        try:
            if _select_fuzzy(target, value):
                _settle_postback(page)
                return True, "select"
        except Exception:  # noqa: BLE001
            pass

    # 2 - a radio / checkbox list inside this container.
    try:
        if _radio_or_check_by_label(loc, value):
            _settle_postback(page)
            return True, "autocomplete"
    except Exception:  # noqa: BLE001
        pass

    # 3 - a real type-ahead input: type and let the widget commit. strict, so a blind
    #     ArrowDown+Enter can never report success on an element that ignored the typing.
    try:
        loc.click(timeout=6000)
        # WHERE to type. A div-based widget (react-select, select2, Kendo) is not itself
        # typeable — it holds a real <input> for its search box. Typing at the container
        # raises "not an <input>", which used to abort the whole attempt before the fallbacks
        # below ever ran. Find the inner input and type there.
        typer = loc
        try:
            if not loc.first.evaluate(
                "e => ['INPUT','TEXTAREA'].includes(e.tagName) || e.isContentEditable"
            ):
                inner = loc.locator(
                    "input:not([type=hidden]):not([type=checkbox]):not([type=radio])")
                if inner.count() > 0:
                    typer = inner.first
        except Exception:  # noqa: BLE001
            pass
        try:
            typer.fill("")
        except Exception:  # noqa: BLE001
            pass
        try:
            # A filtering widget (react-select, select2, Kendo) narrows its list to whatever
            # is typed. If the extracted value is punctuated or spaced differently from the
            # option — "SHANGHAI, CHINA" against "SHANGHAI , CHINA" — typing all of it filters
            # the list to NOTHING and there is no longer anything to match against. So try the
            # whole value, then progressively less of it: the first two words, then the first
            # word. A person searching that box does exactly the same.
            probes = [value]
            # strip punctuation for the shorter probes: "SHANGHAI," still filters out an
            # option written "SHANGHAI , CHINA", so probe on the bare word instead.
            words = [w for w in re.sub(r"[^\w\s]+", " ",
                     re.sub(r"\s+", " ", (value or "").strip())).split(" ") if w]
            if len(words) > 2:
                probes.append(" ".join(words[:2]))
            if len(words) > 1:
                probes.append(words[0])
            for probe in probes:
                try:
                    typer.fill("")
                except Exception:  # noqa: BLE001
                    pass
                typer.type(probe, delay=30, timeout=6000)
                page.wait_for_timeout(600)
                # match on the FULL value, even though only a prefix was typed
                if _commit_typeahead(page, scope, typer, value, strict=True):
                    _settle_postback(page)
                    return True, "autocomplete"
        except Exception:  # noqa: BLE001
            pass   # not typeable - a div-based widget, handled below
    except Exception:  # noqa: BLE001
        pass

    # 4 - custom widget: the click above opened its list somewhere else in the page.
    if _click_option_by_text(page, scope, value):
        _settle_postback(page)
        return True, "autocomplete"

    # 5 - the label may sit beside the group rather than on an input (some ASP.NET skins).
    if _radio_or_check_by_label(scope, value):
        _settle_postback(page)
        return True, "autocomplete"
    return False, "autocomplete"


_DATE_PATTERNS = (
    "%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%m/%d/%Y", "%d %b %Y", "%d %B %Y",
    "%Y/%m/%d", "%d-%b-%Y", "%d/%m/%y",
)
_MONTHS = ("january", "february", "march", "april", "may", "june", "july",
           "august", "september", "october", "november", "december")


# Finding the file input a control belongs to. An ERP rarely shows the input itself: it styles a
# button that clicks a hidden one, or draws a drop zone with the input tucked inside. Searching
# the whole page for `input[type=file]` picks the first one, which on a screen with two upload
# boxes is the wrong box - and the step still said ok.
_FIND_FILE_INPUT_JS = r"""
(el) => {
  function isFile(n) {
    return n && n.tagName === 'INPUT' && (n.getAttribute('type') || '').toLowerCase() === 'file';
  }
  function hiddenish(n) {
    try {
      const st = getComputedStyle(n);
      if (st.display === 'none' || st.visibility === 'hidden' || parseFloat(st.opacity) === 0)
        return true;
      const r = n.getBoundingClientRect();
      return r.width < 2 || r.height < 2;
    } catch (e) { return false; }
  }
  // Return the ELEMENT, not a flag. Tagging it and then looking the tag up with a page-level
  // selector only searched the top frame, so an upload inside an ERP's dialog frame timed out
  // waiting for something that was there all along.
  function mark(n) { return n; }
  if (!el) return null;
  if (isFile(el)) return mark(el);
  // inside the thing touched - a drop zone usually holds its input
  const inner = el.querySelector && el.querySelector('input[type=file]');
  if (inner) return mark(inner);
  // a <label for=...> pointing at one
  const forId = el.getAttribute && el.getAttribute('for');
  if (forId) {
    const t = document.getElementById(forId);
    if (isFile(t)) return mark(t);
  }
  // A styled button keeps its hidden input right beside it. Look at the SIBLINGS before
  // widening the search: walking out to <body> and taking the first input[type=file] in the
  // document put the file in a completely unrelated box on another part of the screen.
  for (const dir of ['previousElementSibling', 'nextElementSibling']) {
    // IMMEDIATE neighbours only. A button keeps its hidden input right beside it; scanning
    // five siblings along a flat page reached a DIFFERENT upload control entirely.
    let n = el[dir], hops = 0;
    while (n && hops++ < 2) {
      // Only a sibling that IS the input, and only a HIDDEN one. A styled button's partner
      // input is always hidden; a VISIBLE file box beside it is its own control belonging to
      // somebody else - accepting that put the workbook in the next upload box down the page.
      if (isFile(n) && hiddenish(n)) return mark(n);
      n = n[dir];
    }
  }
  // Widen a little, but never as far as <body>, and only accept a HIDDEN input: a visible one
  // is its own control belonging to somebody else.
  let n = el.parentElement, hops = 0;
  while (n && hops++ < 3 && n.tagName !== 'BODY' && n.tagName !== 'HTML') {
    const cands = n.querySelectorAll ? Array.from(n.querySelectorAll('input[type=file]')) : [];
    const hit = cands.find(hiddenish);
    if (hit) return mark(hit);
    n = n.parentElement;
  }
  return null;
}
"""


# Dropping a file on a zone that listens for drop events and has no input at all. The bytes are
# handed in as base64 because a page cannot read a path off the machine running the browser.
_DROP_FILE_JS = r"""
(el, [name, b64, mime]) => {
  if (!el) return 'no element';
  const bin = atob(b64);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  const file = new File([bytes], name, { type: mime });
  const dt = new DataTransfer();
  dt.items.add(file);
  function fire(type) {
    // dispatchEvent returns FALSE when the page called preventDefault - which is exactly how a
    // drop target says "I accept this". Without checking it, dropping on an unrelated button
    // reported success: the event was sent, nobody listened, and the step passed.
    return !el.dispatchEvent(
      new DragEvent(type, { bubbles: true, cancelable: true, dataTransfer: dt }));
  }
  fire('dragenter');
  const willTake = fire('dragover');
  const took = fire('drop');
  if (!willTake && !took) return 'ignored';
  return 'dropped';
}
"""


def _attach_file(page, loc, path: str) -> str:
    """Put `path` into whatever upload control `loc` is, and prove it arrived.

    Everything here goes through the ELEMENT HANDLE rather than a selector, because the control
    is often inside a dialog's own frame - a page-level selector cannot see it, and the first
    version of this timed out for exactly that reason.

    Returns how it was done, for the log. Raises when the file cannot be shown to have landed:
    an upload that quietly attaches nothing is the one outcome that must never pass.
    """
    import base64
    import mimetypes

    want = pathlib.Path(path).name
    handle = None
    try:
        handle = loc.element_handle(timeout=8000)
    except Exception:  # noqa: BLE001
        handle = None

    # 1. the control itself, or the input it belongs to
    if handle is not None:
        target = None
        try:
            found = handle.evaluate_handle(_FIND_FILE_INPUT_JS)
            target = found.as_element() if found else None
        except Exception:  # noqa: BLE001
            target = None
        if target is not None:
            try:
                target.set_input_files(path, timeout=15000)
                # By NAME, not by count: another step may have filled a different box earlier,
                # and "some file is present" would then pass while this one attached nothing.
                got = target.evaluate(
                    "e => (e.files && e.files.length) ? e.files[0].name : ''")
                if got == want:
                    return "set on its own file input"
            except Exception as exc:  # noqa: BLE001
                logger.info("could not set the file directly (%s); trying the other ways",
                            str(exc)[:120])

    # 2. the control opens the OS file chooser when clicked
    try:
        with page.expect_file_chooser(timeout=4000) as fc:
            loc.click(timeout=4000)
        fc.value.set_files(path)
        return "through the file chooser it opened"
    except Exception:  # noqa: BLE001
        pass

    # 3. a drop zone that only listens for drop events
    if handle is not None:
        try:
            data = base64.b64encode(pathlib.Path(path).read_bytes()).decode()
            mime = (mimetypes.guess_type(path)[0]
                    or "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
            # "ignored" means the page did not accept the drop - not a success.
            if handle.evaluate(_DROP_FILE_JS, [want, data, mime]) == "dropped":
                return "dropped onto it"
        except Exception:  # noqa: BLE001
            pass

    raise RuntimeError(
        f"nothing here would take {want}. It is not a file box, it does not open one when "
        "clicked, and it does not accept a dropped file. Record the step on the ERP's own file "
        "box or its Browse button.")


def _resolve_upload(value: str, uploads: dict | None) -> str | None:
    """Turn an upload step's value into a real path.

    The step stores WHICH document to attach, not a machine path - a script recorded on one
    server has to keep working on another. `uploads` maps the job's document names to where
    they actually landed. An absolute path is still honoured, for a fixed file the ERP always
    needs.
    """
    want = (value or "").strip()
    if not want:
        return None
    for key, path in (uploads or {}).items():
        if key.strip().lower() == want.lower() and pathlib.Path(path).exists():
            return str(path)
    for key, path in (uploads or {}).items():          # loose: "invoice" matches "Invoice.pdf"
        if want.lower() in key.strip().lower() and pathlib.Path(path).exists():
            return str(path)
    return str(want) if pathlib.Path(want).exists() else None


def _parse_date(value: str):
    """Read a date written any of the ways an ERP or a document might write it.

    Day-first is tried before month-first, matching the convention the rest of this product
    uses: 06/12/2026 is 6 December, never 12 June.
    """
    import datetime as _dt

    raw = (value or "").strip()
    if not raw:
        return None
    for fmt in _DATE_PATTERNS:
        try:
            return _dt.datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    return None


def _set_date(page, scope, loc, value: str) -> bool:
    """Put a date into a field, whether it is a plain box or a pop-up calendar.

    Most ERP date fields accept typed text. A good many do not: ASP.NET Calendar, jQuery UI
    datepicker, Bootstrap datepicker and the React pickers all render a grid of day numbers
    and mark the input readonly, so typing silently does nothing. Try typing first, verify it
    stuck, and only then open the calendar and click the day.
    """
    want = _parse_date(value)
    # A calendar-only field is READONLY on purpose. Typing into it can never work, and every
    # attempt costs Playwright's full editability timeout - seven formats blocked for three
    # minutes before the calendar was even opened. Detect it and go straight to the grid.
    typeable = True
    try:
        typeable = not loc.first.evaluate(
            "el => el.readOnly === true || el.disabled === true || el.getAttribute('readonly') !== null"
        )
    except Exception:  # noqa: BLE001
        typeable = True

    # 1 - typing, in the field's own format if we can guess it, else a few common ones.
    #     Every call is given a short explicit timeout: the default is 30s per call.
    if typeable:
        for text in ([value] if want is None else
                     [value, want.strftime("%d/%m/%Y"), want.strftime("%Y-%m-%d"),
                      want.strftime("%d-%m-%Y"), want.strftime("%d.%m.%Y"), want.strftime("%d-%b-%Y")]):
            try:
                loc.click(timeout=2000)
                loc.fill("", timeout=1500)
                loc.type(text, delay=15, timeout=2500)
                loc.press("Escape", timeout=1500)   # close any calendar the click opened
                page.wait_for_timeout(150)
                got = (loc.input_value(timeout=1500) or "").strip()
                if got and (_parse_date(got) == want if want else got == text):
                    _settle_postback(page)
                    return True
            except Exception:  # noqa: BLE001
                continue
    if want is None:
        return False

    # 2 - a real calendar. Open it, walk to the right month, click the day.
    try:
        loc.click(timeout=4000)
        page.wait_for_timeout(400)
    except Exception:  # noqa: BLE001
        return False
    target_title = f"{_MONTHS[want.month - 1]} {want.year}"
    for _ in range(24):                  # up to two years of stepping, either direction
        title = ""
        for sel in (".ui-datepicker-title", ".datepicker-switch", ".calendar-title",
                    ".react-datepicker__current-month", "[class*=PickersCalendarHeader-label]",
                    ".ant-picker-header-view", "[class*=header] [class*=title]",
                    "caption", "th[colspan]"):
            try:
                node = page.locator(sel).first
                if node.count() and node.is_visible():
                    title = (node.inner_text(timeout=1500) or "").strip().lower()
                    break
            except Exception:  # noqa: BLE001
                continue
        if not title:
            break                        # no recognisable calendar - fall through to the day click
        if target_title.startswith(title.split()[0][:3]) and str(want.year) in title:
            break
        # which way to step
        try:
            cur_year = int("".join(c for c in title if c.isdigit()) or want.year)
        except ValueError:
            cur_year = want.year
        cur_month = next((i + 1 for i, m in enumerate(_MONTHS) if m[:3] in title), want.month)
        forward = (want.year, want.month) > (cur_year, cur_month)
        moved = False
        for sel in ((".ui-datepicker-next", ".react-datepicker__navigation--next",
                     ".ant-picker-header-next-btn", "[aria-label*='Next']", ".next",
                     "[class*=next]", "[title*=Next]")
                    if forward else
                    (".ui-datepicker-prev", ".react-datepicker__navigation--previous",
                     ".ant-picker-header-prev-btn", "[aria-label*='Previous']", ".prev",
                     "[class*=prev]", "[title*=Prev]")):
            try:
                nav = page.locator(sel).first
                if nav.count() and nav.is_visible():
                    nav.click(timeout=1500)
                    page.wait_for_timeout(250)
                    moved = True
                    break
            except Exception:  # noqa: BLE001
                continue
        if not moved:
            break
    # click the day number inside the open calendar
    day = re.compile(r"^\s*0?" + str(want.day) + r"\s*$")
    # A day cell is a <td> in jQuery UI and Bootstrap, a <div> in react-datepicker, and a
    # <button> in MUI. Looking only for <td> silently found nothing on a React app.
    for sel in (".ui-datepicker-calendar td a", ".datepicker td.day",
                ".react-datepicker__day", "[class*=PickersDay-root]", ".ant-picker-cell-inner",
                "[role=gridcell] button", "[role=gridcell]", "td a", "td"):
        try:
            cells = page.locator(sel).filter(has_text=day)
            for i in range(min(cells.count(), 6)):
                cell = cells.nth(i)
                cls = (cell.get_attribute("class") or "").lower()
                # A greyed-out day belonging to the neighbouring month. Every library spells
                # it differently: old/new (Bootstrap), outside-month (react-datepicker),
                # dayOutsideMonth (MUI), cell-disabled (antd).
                if any(k in cls for k in ("old", "new", "other", "outside", "disabled", "hidden")):
                    continue
                if cell.is_visible():
                    cell.click(timeout=2000)
                    _settle_postback(page)
                    return True
        except Exception:  # noqa: BLE001
            continue
    return False


def _click_in_row(page, scope, row_text: str, control_text: str) -> bool:
    """Find the table row containing `row_text` and click `control_text` inside it.

    A GridView's Edit / Update / Select links are identical on every row, so a plain selector
    hits row 1 every time. The row has to be located by its own content first.
    """
    needle = (row_text or "").strip()
    if not needle:
        return False
    # A grid row is a <tr> in a classic table, and a div with role="row" in AG Grid, MUI
    # DataGrid and most React tables. Searching only for <tr> finds nothing on those.
    for root in (scope, page):
      for row_sel in ("tr", "[role=row]", "[class*=-row]", "[class*=table-row]"):
        try:
            rows = root.locator(row_sel).filter(has_text=needle)
            count = min(rows.count(), 10)
        except Exception:  # noqa: BLE001
            continue
        for i in range(count):
            row = rows.nth(i)
            for sel in ("a", "button", "input[type=submit]", "input[type=button]", "[role=button]"):
                try:
                    ctrl = row.locator(sel).filter(
                        has_text=re.compile(re.escape((control_text or "").strip()), re.I)
                    ) if control_text else row.locator(sel)
                    if ctrl.count() and ctrl.first.is_visible():
                        ctrl.first.click(timeout=3000)
                        _settle_postback(page)
                        return True
                except Exception:  # noqa: BLE001
                    continue
    return False


# ASP.NET validators and the summary control render their message in place rather than as a
# dialog, so a run would sail past a rejected field without noticing.
_VALIDATION_SELECTORS = (
    "[id*=ValidationSummary]", ".validation-summary-errors", "[class*=validation-summary]",
    "span[style*='color:Red']", "span[style*='color: red']", ".field-validation-error",
    ".text-danger", "[class*=error-message]", "[role=alert]",
    # React and its component libraries
    ".invalid-feedback", "[class*=Mui-error]", "[class*=MuiFormHelperText-root][class*=error]",
    ".ant-form-item-explain-error", "[class*=errorText]", "[class*=errorMessage]",
    "[class*=Toastify__toast--error]", "[data-testid*=error]", "[aria-invalid=true] ~ *",
    # A rejected import/upload (SOFTLINK's own "Invalid Data Found: Sheet/Field/Description"
    # popup is exactly this shape) is a modal dialog, not an inline validator - without these
    # it reads to the engine as "the form just locked up" instead of a concrete, nameable
    # problem the operator could fix in seconds.
    "[role=dialog]", ".modal.show .modal-body", ".modal-dialog .modal-body",
    ".ui-dialog-content", ".swal2-popup", ".swal2-html-container", ".sweet-alert",
)


def _validation_errors(page) -> list[str]:
    """Visible validation messages on the page right now, newest markup first."""
    out: list[str] = []
    for sel in _VALIDATION_SELECTORS:
        try:
            nodes = page.locator(sel)
            for i in range(min(nodes.count(), 6)):
                node = nodes.nth(i)
                if not node.is_visible():
                    continue
                txt = (node.inner_text(timeout=1200) or "").strip()
                if txt and len(txt) < 400 and txt not in out:
                    out.append(txt)
        except Exception:  # noqa: BLE001
            continue
    return out


# The ERP refuses a whole Excel import on one bad cell and says so in a modal listing
# Sheet / Field / Description. Matched on the heading alone: everything under it is the
# ERP's own wording and will differ per sheet, per field and per release.
_IMPORT_REJECTED = ("invalid data found",)


def _rejected_import_block(said: str, raw: str | None = None) -> dict:
    """The outcome an import rejection produces, written for the operator who has to fix it.

    One wording for both places it can be found - when it blocks a click mid-run, and when it
    is still sitting on screen at the end - so the job card never reads differently depending
    on which of the two noticed it.

    "validation", so persist_run_outcome reports the job as Failed (not "duplicated") and the
    failure screenshot is saved with it: the operator sees the ERP's own words AND the screen
    they came from.
    """
    return {
        "outcome": "validation",
        "reason": ("The ERP would not accept this entry, so NONE of the data went in. "
                   f"The ERP says: \u201c{said}\u201d. Correct those values on the job - or "
                   "press 'Reset to generated' if the Excel was edited by hand - then press "
                   "Retry."),
        # The ERP's whole table, every row - read by erp_rejection.build_help to tell the
        # operator which Cargora box to fix. `reason` above keeps only the first three rows.
        "rejection_text": raw or said,
    }


def _rejection_in(scope, limit: int = 1500) -> str | None:
    """The "Invalid Data Found" block's own text inside one page or frame, or None.

    Read straight off the body text rather than through a selector list. The dialog is a
    plain ASP.NET panel - it carries no role=dialog, no .modal, nothing _VALIDATION_SELECTORS
    knows to look for - so the selector route found it only by luck, and on JOB-D22706 (Air,
    production 2026-11-26) it did not find it at all.
    """
    try:
        txt = scope.locator("body").first.inner_text(timeout=1500) or ""
    except Exception:  # noqa: BLE001 - a frame can go away mid-read
        return None
    low = txt.lower()
    if "invalid data found" not in low:
        return None
    # From the heading down: everything above it is the form behind the dialog.
    return txt[low.index("invalid data found"):][:limit]


def _import_rejection_raw(page) -> str | None:
    """The ERP's "Invalid Data Found" block as it reads on screen, every row (up to 8000
    characters), for erp_rejection.build_help. None when it cannot be read."""
    try:
        for s in _scopes(page):
            txt = _rejection_in(s, limit=8000)
            if txt:
                return txt
        found = [t for t in _validation_errors(page) if any(m in t.lower() for m in _IMPORT_REJECTED)]
        return found[0] if found else None
    except Exception:  # noqa: BLE001
        return None


def _scopes(page):
    """The page and every frame in it, so a dialog inside #ifrmInfo is still seen.

    SOFTLINK renders the whole entry screen inside an iframe (#ifrmInfo), and
    `page.locator(...)` does NOT descend into one. That is the entire reason the import
    rejection went unnoticed on JOB-D22706 while the operator was looking straight at it.
    """
    out = [page]
    try:
        out.extend(f for f in (page.frames or []) if f is not None)
    except Exception:  # noqa: BLE001
        pass
    return out


def _import_rejection(page) -> str | None:
    """The ERP's own "Invalid Data Found" import dialog, summarised - or None.

    This is the single most useful error the ERP ever hands us: it names the sheet, the
    column and what the column will accept. It used to be thrown away. A click blocked by
    this dialog looked like any other unexpected screen, so the AI takeover did what it does
    with a blocker - found "Close" and pressed it. Closing it discards everything the import
    had loaded, and the run then saved a job carrying nothing but the few fields typed in by
    hand (production 2026-11-25: MAA/AI/35112, 35113 and 35118 all filed empty this way, and
    reported `ok`, because the script's ONE success check is "did a job number appear").

    Deliberately narrow: ONLY an import rejection stops the run here. Every other dialog -
    a session prompt, a confirmation, a notice - still goes to the AI exactly as before.
    """
    try:
        # The frames first - that is where this dialog actually lives - then the validation
        # selectors, which still catch an inline validator rendered into the page itself.
        found = [t for t in (_rejection_in(s) for s in _scopes(page)) if t]
        found += [t for t in _validation_errors(page)
                  if any(m in t.lower() for m in _IMPORT_REJECTED)]
        for txt in found:
            lines = [" ".join(ln.split()) for ln in txt.splitlines() if ln.strip()]
            # Drop the heading and the table's own header row; keep what names the problem.
            rows = [ln for ln in lines
                    if not any(m in ln.lower() for m in _IMPORT_REJECTED)
                    and ln.lower() not in ("sheet field description", "sheet", "field", "description")]
            summary = " | ".join(rows[:3]) or " ".join(lines)
            more = f" (and {len(rows) - 3} more)" if len(rows) > 3 else ""
            return (summary + more)[:400]
    except Exception:  # noqa: BLE001 - reading the screen must never itself end a run
        return None
    return None


# ---- MUST SEE (opt-in per step: step["must_see"]) ----------------------------------------
# After a step marked with a "must see" text, the robot waits for that text (an ERP's own
# "Excel Uploaded Successfully." popup) before going on. Not there = the entry is Failed right
# there, never clicked past. Only a step that sets must_see is ever checked, so scripts that
# don't use it (every 4S script) run exactly as before.

def _screen_has_text(page, want: str) -> bool:
    """`want` is in the visible text of the page or any of its frames (spacing/case ignored)."""
    w = " ".join((want or "").lower().split())
    if not w:
        return False
    for s in _scopes(page):
        try:
            txt = s.locator("body").first.inner_text(timeout=1500) or ""
        except Exception:  # noqa: BLE001 - a frame can go away mid-read
            continue
        if w in " ".join(txt.lower().split()):
            return True
    return False


def _error_table_text(page, limit: int = 8000) -> str | None:
    """An ERP's import-error TABLE headed by its own column names (eRoyal: TABLE_NAME /
    ERROR_DESCRIPTION / COLUMN_NAME / DATA), from the heading row down - or None.
    Read only by the must_see check; the "Invalid Data Found" path is separate."""
    for s in _scopes(page):
        try:
            txt = s.locator("body").first.inner_text(timeout=1500) or ""
        except Exception:  # noqa: BLE001
            continue
        low = txt.lower()
        if "column_name" in low and ("error_description" in low or "table_name" in low):
            k = low.index("table_name") if "table_name" in low else low.index("column_name")
            return txt[k:][:limit]
    return None


def _check_must_see(page, step: dict, idx: int, log) -> dict | None:
    """Wait for the step's must_see text. None = seen (carry on); else the block that fails
    the run - the ERP's error table when one is on screen (read into "which field to fix"
    by erp_rejection, the same as an "Invalid Data Found" rejection), else a plain reason
    and the screenshot goes to the AI as for any other failure."""
    import time as _time

    want = str(step.get("must_see") or "").strip()
    if not want:
        return None
    try:
        wait = float(step.get("must_see_wait") or MUST_SEE_WAIT_S)
    except (TypeError, ValueError):
        wait = MUST_SEE_WAIT_S
    end = _time.monotonic() + wait
    table = None
    while True:
        if _screen_has_text(page, want):
            log.append(f"step {idx + 1}: saw “{want}” - carrying on")
            return None
        table = _error_table_text(page)
        if table or _time.monotonic() >= end:
            break
        try:
            page.wait_for_timeout(1000)
        except Exception:  # noqa: BLE001 - page gone: decided below
            break
    what = step.get("description") or step.get("selector") or f"step {idx + 1}"
    if table:
        lines = [" ".join(ln.split()) for ln in table.splitlines() if ln.strip()]
        rows = [ln for ln in lines[1:] if ln.lower() not in ("ok", "close", "x")]
        said = " | ".join(rows[:3]) or " ".join(lines)
        if len(rows) > 3:
            said += f" (and {len(rows) - 3} more)"
        log.append(f"step {idx + 1} ({what}): “{want}” did not appear - the ERP shows "
                   f"an error table: {said[:400]} - STOPPED")
        return _rejected_import_block(said[:400], table)
    log.append(f"step {idx + 1} ({what}): “{want}” did not appear within {int(wait)}s "
               "- STOPPED")
    return {"outcome": "validation",
            "reason": (f"The ERP did not show “{want}” after step {idx + 1} ({what}), "
                       "so the entry is treated as failed and nothing after it was done. Check "
                       "the screenshot below, then press Retry.")}


# Dialogs that mean THE ENTRY HAS NO DATA IN IT. Unlike _IMPORT_REJECTED (a modal the ERP
# puts on the page when it refuses an Excel), these come through as BROWSER dialogs, and a
# browser dialog has to be answered or the page hangs - so they were answered, and the run
# carried on and reported success.
#
# Production 2026-11-25: MAA/AI/35112, 35113 and 35118 each filed an entry holding nothing,
# and each one reported `ok`. The ERP had said so in as many words - "No products in this
# job" - and the script pressed OK, because an alert step recorded earlier told it to:
#
#     ALERT: the ERP raised a alert - 'No products in this job' - accepted (as alert step 88 says)
#
# An "if this alert comes, press OK" step is for a question. This is not a question, it is the
# ERP reporting that the entry is empty, and no recorded answer may turn it into a success.
_EMPTY_ENTRY_ALERTS = (
    "no products in this job",
    "no products for following invoice",
    "no products for the following invoice",
)


# The words _empty_entry_block's reason always carries - how the job's record tells an entry the ERP saved
# EMPTY from one that is saved and complete (jobs.persist_run_outcome).
EMPTY_ENTRY_MARK = "NOTHING went into it"


def _empty_entry_block(said: str) -> dict:
    """The outcome an empty entry produces - written for the operator who has to fix it.

    "validation", so persist_run_outcome reports the job as Failed rather than as a duplicate,
    and the failure screenshot is saved with it (see persist_run_outcome: a non-ok run writes
    result["screenshot"] to erp-failure.png, which is what the job card shows).
    """
    return {
        "outcome": "validation",
        "reason": (f"The ERP entry was created but {EMPTY_ENTRY_MARK} - the ERP said: "
                   f"\u201c{said}\u201d. The products did not reach the ERP, so this entry "
                   "is empty and must not be used. Check the products on the job, then press "
                   "Retry - and delete the empty entry in the ERP."),
    }


def _empty_entry_alert(message) -> str | None:
    """The ERP's own words when it says the entry holds no data - or None.

    Narrow on purpose. Only an entry with NO PRODUCTS stops a run here; every other dialog -
    a credit-limit notice, a duplicate-invoice confirm, a session prompt - is answered exactly
    as it always was.
    """
    text = " ".join(str(message or "").split())
    low = text.lower()
    return text[:300] if any(m in low for m in _EMPTY_ENTRY_ALERTS) else None


def _scroll_dy(step: dict) -> int:
    """Pixels a scroll step moves: negative up, positive down. Default one screen down."""
    raw = step.get("value")
    try:
        dy = int(float(str(raw).strip()))
    except (TypeError, ValueError):
        dy = SCROLL_STEP_PX
    return dy or SCROLL_STEP_PX


# --- the complete action vocabulary -------------------------------------------------------
# Nothing else may appear in a saved step. ELEMENT_ACTIONS are executed by _perform_step,
# which is the ONE implementation shared by a real job run, the recorder replay and the
# operator step-through. CONTROL_ACTIONS move the browser or read from it rather than driving
# a recorded element, so the run loop handles them.
#
# These sets exist because `action` is a free-form string on a saved step: for a long time an
# action no path recognised fell through every branch, logged "ok", and changed nothing. A
# step that cannot be performed now raises - see the end of _perform_step.
ELEMENT_ACTIONS = frozenset({
    "autocomplete", "check", "clear", "click", "double_click", "fill", "hover", "pick_date",
    "radio", "row_action", "scroll", "select", "send_keys", "submit", "upload",
})
CONTROL_ACTIONS = frozenset({
    "ai_action", "assert_text", "dialog", "download", "get_text", "navigate", "switch_tab",
    "wait", "wait_for", "wait_gone", "wait_full_load",
})
ALL_ACTIONS = ELEMENT_ACTIONS | CONTROL_ACTIONS


# ---------------------------------------------------------------------------------------------
# THE SUCCESS SCREENSHOT. The proof an operator looks at, so it has to be the whole screen and
# it has to be readable.
#
# What was wrong with the one taken at the end of a run: `full_page=False`, which captures only
# the 1280x800 viewport, and a context with no device scale, so 1x. On a checklist or a filed
# bill of entry - long, scrollable, full of small print - that produced a soft crop of the top
# third and nothing below the fold.
#
# What this does instead:
#   full_page=True        the entire scrollable page, however long
#   scale 2              twice the pixels, so figures and stamps stay legible
#   PNG                  lossless; a JPEG would soften exactly the digits that matter
#
# No browser chrome to remove: Playwright screenshots the PAGE, so there is no address bar, no
# tabs, no window frame in it to begin with. What DOES need removing is anything this engine
# injected while driving the screen, which is why the marker attribute is stripped first.
# ---------------------------------------------------------------------------------------------

_SHOT_CLEAN_JS = r"""
() => {
  // Anything the engine marked while working. A leftover attribute is invisible, but a page
  // that styles [data-lp-upload] would show it, and the screenshot is evidence - it should
  // show the ERP's screen and nothing of ours.
  document.querySelectorAll('[data-lp-upload]').forEach(n => n.removeAttribute('data-lp-upload'));
  return true;
}
"""


def capture_success_shot(page, full_page: bool = True) -> str | None:
    """A base64 PNG of the whole page, at twice the pixel density. None if it cannot be taken.

    Never raises: a screenshot is evidence, not a step of the entry. A run that entered the data
    correctly must not be reported as failed because the picture could not be taken.
    """
    try:
        page.evaluate(_SHOT_CLEAN_JS)
    except Exception:  # noqa: BLE001
        pass
    try:
        # A tall page renders in one pass at scale 2; Playwright stitches it itself.
        png = page.screenshot(type="png", full_page=full_page, scale="device", animations="disabled")
        return base64.b64encode(png).decode()
    except Exception:  # noqa: BLE001
        logger.warning("could not take the success screenshot", exc_info=True)
        # Second try without full_page: an enormous page can exceed the image limit, and the
        # visible screen is worth more than nothing.
        try:
            png = page.screenshot(type="png", full_page=False)
            return base64.b64encode(png).decode()
        except Exception:  # noqa: BLE001
            return None


# How long to wait for a modal dimmer to lift before giving up on a covered control. An ERP
# raises one while it processes an upload or a save; they clear in a second or two when the
# work finishes, and never clear at all when a dialog is waiting for somebody.
#
# Widened from 20s to 60s after a real failure on 4S Logistics' SOFTLINK script: closing a
# Declarations popup hit the ERP's own `blueFilterDivLayer` (id "wf3") and it was STILL up
# 35+ seconds later, across several following steps. Confirmed by hand: clicking Close
# manually never shows this dimmer at all - it finishes closing instantly. The difference is
# pace, not a stuck dialog - a human naturally pauses between steps (reading, moving the
# mouse), giving whatever background work raises this dimmer time to quietly finish before
# they ever reach the click it would otherwise block; the recorded script reaches the same
# click in well under a second and catches that same work still running. 60s costs nothing on
# the ordinary, unblocked path (_blocker returns instantly when nothing covers the target) and
# only adds patience to the one case that needed it.
# The launch flags for every browser this app opens, in ONE place so the recorder and a real
# job can never be started differently.
#
#   --no-sandbox             the app runs as root on the box; Chromium will not start sandboxed
#   --disable-dev-shm-usage  Chromium keeps its render surfaces in /dev/shm, which is only 64MB
#                            on many small VMs; when it fills, Chromium dies with "Target
#                            crashed". CHECKED on this server: /dev/shm is 3.9G and 1% used, so
#                            this was NOT the cause here - it is cheap insurance for the day the
#                            app is moved onto a smaller box, and nothing more. What memory
#                            pressure actually does to a run is worse than a clean crash: the
#                            browser stops ANSWERING, and a Playwright timeout is counted inside
#                            the browser, so a call given four seconds was measured taking 475,
#                            with the run's own budget check never coming round because the run
#                            never returns from the call. See IDLE_SESSION_SECONDS.
#   --disable-gpu            there is no GPU on a headless box
#   the three backgrounding flags: a headless tab that loses "focus" has its timers throttled,
#                            which stalls the very ERP postbacks a run is waiting on
BROWSER_ARGS = [
    "--no-sandbox",
    "--disable-dev-shm-usage",
    "--disable-gpu",
    "--disable-background-timer-throttling",
    "--disable-backgrounding-occluded-windows",
    "--disable-renderer-backgrounding",
]

# "Is it there right now?" - a glance, not a wait. NOT zero: Playwright reads timeout=0 as NO
# TIMEOUT, so a glance at something absent waits for ever. That is not a fast check with a
# surprising name; it is a hang, and it hung a test for ten minutes before it was spotted.
GLANCE_MS = 250

OVERLAY_WAIT_MS = 60000


def _blocker(page, loc, fx: float | None = None, fy: float | None = None) -> str | None:
    """What is lying on top of this element, if anything. Its id/class, or None.

    Playwright refuses to click through an overlay, and rightly - a click that lands on a
    dimmer is not the click that was recorded. But its message says only "Timeout 8000ms
    exceeded", which reads like the element was missing when it was there all along, visible
    and enabled, under a grey sheet.

    Checked at `fx`/`fy` (the step's own recorded click_fx/click_fy - a fraction of the
    element's own width/height) when given, the SAME point `_click_spot` will actually click,
    rather than always the element's plain centre. A wide cell with a small icon tucked into
    one corner of it (an old table-based dialog title bar's own Close button, say) can have
    its CENTRE sitting over a different layer - a decorative title-bar background, another
    button's own hover-state sprite - than the one pixel the operator actually recorded
    pressing. Checking the centre there reports a false "covered", and blocks a click that
    would have landed cleanly. Falls back to the centre when no fraction was recorded, exactly
    as before.

    A covering element that PAINTS NOTHING A HUMAN COULD SEE is not reported as a blocker at
    all. A real, live dimmer is something a person on the other end of the screen can see -
    that is the whole reason this check exists (do not click through what a human would never
    click through either). Found live on 4S Logistics' SOFTLINK script: a stale
    `blueFilterDivLayer` (id "wf3") stayed in the DOM, still intercepting pointer events, 60+
    seconds after whatever last used it - but a screenshot taken at that exact moment showed no
    dimming at all, and closing the same dialog by hand never shows one either. An invisible
    leftover like that can never clear on its own no matter how long a run waits, and a human
    doing the same click was never stopped by it either - so neither should this.

    Checking only `opacity` turned out not to be enough - this exact element reports
    `opacity: 1` while still painting nothing, because its OWN background is fully transparent
    rather than the whole element being faded. So this also reads `background-color`'s own
    alpha channel (treating the bare `transparent` keyword, and any `rgba(...)`/`hsla(...)`
    whose last component is near zero, as nothing painted) and `background-image` - a div with
    no background colour, no background image, and full opacity is still invisible, it simply
    is not using opacity to say so.
    """
    try:
        return loc.evaluate(
            r"""(el, [fx, fy]) => {
                 const r = el.getBoundingClientRect();
                 if (!r.width || !r.height) return null;
                 const x = r.left + (fx == null ? r.width / 2 : fx * r.width);
                 const y = r.top + (fy == null ? r.height / 2 : fy * r.height);
                 const top = document.elementFromPoint(x, y);
                 if (!top || top === el || el.contains(top) || top.contains(el)) return null;
                 const st = (top.ownerDocument.defaultView || window).getComputedStyle(top);
                 const op = parseFloat(st.opacity);
                 const bg = st.backgroundColor || '';
                 // rgba(r,g,b,a)/hsla(h,s,l,a) - the LAST number before the closing paren is
                 // alpha; a plain rgb(...)/hsl(...) or a named colour has no alpha channel at
                 // all, meaning fully opaque (1). 'transparent' paints nothing (alpha 0).
                 let bgAlpha = 1;
                 if (bg === 'transparent') bgAlpha = 0;
                 else {
                   const m = bg.match(/\(([^)]+)\)/);
                   if (m) {
                     const parts = m[1].split(',').map(s => parseFloat(s.trim()));
                     if (parts.length >= 4) bgAlpha = parts[3];
                   }
                 }
                 const noImage = !st.backgroundImage || st.backgroundImage === 'none';
                 if ((!isNaN(op) && op < 0.05) || (bgAlpha < 0.05 && noImage)) return null;
                 return (top.id ? '#' + top.id : '') +
                        (top.className && typeof top.className === 'string'
                           ? '.' + top.className.trim().split(/\s+/).join('.') : '')
                        || top.tagName.toLowerCase();
               }""",
            [fx, fy])
    except Exception:  # noqa: BLE001
        return None


def _click_through(page, loc, sel_for_log: str | None = None, timeout: int = 8000,
                    fx: float | None = None, fy: float | None = None,
                    position: dict | None = None) -> None:
    """Click `loc`, tolerating a stale/invisible leftover covering it.

    Shared by BOTH click-execution paths - _perform_step's own click branch for a normal
    recorded step, and ai_takeover's fallback click for an element the AI picked when the
    recorded one was not on screen - so a fix to one can never again silently fail to
    apply to the other. perform()'s own docstring already explains why these two paths
    must never be allowed to drift: "they used to be two near-identical copies of 120
    lines, and every time they drifted a step quietly did nothing on one path while
    working on the other." This exact click logic WAS one of those undetected drifts -
    ai_takeover kept a bare loc.click(timeout=8000) with none of the fixes below, and hit
    the identical `wf3`-style leftover with the plain, uninformative Playwright timeout
    the earlier fixes were written to get past.

    Waits for anything a HUMAN could see to clear first (up to OVERLAY_WAIT_MS) - a
    genuinely visible, live dimmer still blocks and is still reported, via logger.info.
    Once that has passed: a plain coordinate click if nothing (even invisibly) covers the
    point; otherwise dispatches mousedown/mouseup/click directly on the element (bypassing
    hit-testing entirely - a bare coordinate click, force=True, and a bare el.click() each
    confirmed live, on a real stale overlay, not to be enough on their own) and presses
    Escape as a second, unrelated mechanism, in case the element's own event handling
    still is not what actually dismisses whatever this control is for.
    """
    stuck = _wait_clickable(page, loc.first, fx=fx, fy=fy)
    if stuck:
        logger.info("click on %r still reported covered by %s after %ds - dispatching "
                    "mousedown/mouseup/click on it directly instead of a coordinate click",
                    sel_for_log, stuck, OVERLAY_WAIT_MS // 1000)
        loc.first.evaluate(
            r"""el => {
                 for (const type of ['mousedown', 'mouseup', 'click']) {
                   el.dispatchEvent(new MouseEvent(type, {bubbles: true, cancelable: true, view: window}));
                 }
               }"""
        )
        page.keyboard.press("Escape")
    else:
        try:
            loc.click(timeout=timeout, **(position or {}))
        except Exception as exc:  # noqa: BLE001
            # The page's own hit-test says nothing covers the element (so _wait_clickable let
            # it through), but the BROWSER still hands the click to a container around it -
            # Playwright: "<div id="Panel16" class="GridPanel"> intercepts pointer events".
            # Found 2026-11-27 after the ERP's screen update: the Entity tab's "New" link and
            # the Name search button inside Panel16 could no longer be clicked at all, on every
            # Air and Sea Import job. A click sent to the element itself opens the form fine
            # (checked live on the Chennai branch login). No Escape here - unlike the stuck
            # overlay above, nothing needs dismissing, and Escape could cancel the form the
            # click just opened.
            if "intercepts pointer events" not in str(exc):
                raise
            # What is in the way may be the ERP's "Invalid Data Found" popup itself - a click
            # sent past it would carry the entry on behind a rejection. Fail the click instead;
            # the step loop then stops the run as Failed with the ERP's own words.
            rejected = _import_rejection(page)
            if rejected:
                raise RuntimeError(f"the ERP shows 'Invalid Data Found' - not clicking past it: {rejected}") from exc
            logger.info("click on %r refused - %s; sending the click to the element directly",
                        sel_for_log,
                        next((ln.strip() for ln in str(exc).splitlines()
                              if "intercepts pointer events" in ln), "a container intercepts it"))
            loc.first.evaluate(
                r"""el => {
                     for (const type of ['mousedown', 'mouseup', 'click']) {
                       el.dispatchEvent(new MouseEvent(type, {bubbles: true, cancelable: true, view: window}));
                     }
                   }"""
            )


def _wait_clickable(page, loc, timeout: int = OVERLAY_WAIT_MS,
                     fx: float | None = None, fy: float | None = None) -> str | None:
    """Wait for whatever is covering this element to go away. Returns what stayed, or None.

    The ERP puts a `blueFilterDivLayer` over the whole screen while it takes an upload, so the
    Save button behind it cannot be pressed - Playwright retried nineteen times in eight
    seconds and reported a timeout, as if the button were missing. Waiting for the sheet to
    lift is what a person does, and it is nearly always a second or two.
    """
    import time as _t
    deadline = _t.monotonic() + timeout / 1000
    what = _blocker(page, loc, fx, fy)
    while what and _t.monotonic() < deadline:
        page.wait_for_timeout(250)
        what = _blocker(page, loc, fx, fy)
    return what


def _click_spot(loc, step: dict) -> dict:
    """Where in the element to click: the spot that was recorded, or nothing for the centre.

    Playwright clicks the CENTRE of an element. For a results row that is the middle column,
    which on a grid is often a link - so a double-click meant to open the row navigated to
    another site instead, however carefully the Super Admin aimed while recording.

    The recorded position is a fraction of the element's size, so it lands on the same column
    when the table is a different width. Converted to pixels here against the element as it is
    NOW, and dropped entirely if the element cannot be measured - clicking the centre is a
    reasonable fallback, guessing an offset into an unmeasurable box is not.
    """
    fx, fy = step.get("click_fx"), step.get("click_fy")
    if fx is None or fy is None:
        return {}
    try:
        box = loc.bounding_box(timeout=2000)
        if not box or not box.get("width") or not box.get("height"):
            return {}
        return {"position": {"x": float(fx) * box["width"],
                             "y": float(fy) * box["height"]}}
    except Exception:  # noqa: BLE001
        return {}


def _pick_select_value(page, frames, sel, candidates) -> str | None:
    """The first candidate value that one of this <select>'s options actually holds (by its
    visible text or its value, spaces/case ignored); else the first non-empty candidate; None
    when there is none. Waits for the dropdown up to 20s - the same allowance a step's element
    gets - and never raises: a dropdown it cannot read leaves the step to its ordinary path."""
    cands = [str(c).strip() for c in candidates if c and str(c).strip()]
    if not cands:
        return None
    norm = lambda s: " ".join(str(s or "").split()).upper()  # noqa: E731
    try:
        loc = _scoped(page, frames, sel).first
        loc.wait_for(state="attached", timeout=20000)
        opts = loc.evaluate(
            "el => Array.from(el.options || []).map(o => [o.text || '', o.value || ''])")
    except Exception:  # noqa: BLE001
        return cands[0]
    have = {norm(x) for pair in (opts or []) for x in pair if x}
    for c in cands:
        if norm(c) in have:
            return c
    return cands[0]


def _perform_step(page, step: dict, val: str) -> None:
    """Execute one element-bound step (element assumed present)."""
    action = step.get("action")
    sel = step.get("selector")
    frames = step.get("frames") or []
    # Scroll is the one step with no element behind it — resolve the locator after this,
    # because _scoped() on a null selector raises.
    if action == "scroll":
        _do_scroll(page, _scroll_dy(step))
        return
    # Pinned to one element: an ambiguous recorded selector must not blow up as a strict-mode
    # violation when _present() has already accepted it.
    raw = _scoped(page, frames, sel)
    matched, vis = _visible_index(raw)
    if matched and vis is None:
        # Every match is hidden. Clicking one waits out the whole click timeout and then
        # reports "Timeout exceeded", which says nothing useful. For a dropdown we can still
        # find the right control by the option it offers; otherwise say plainly what is wrong.
        alt = (_select_by_option(page, frames, val)
               if action in ("select", "autocomplete", "fill", "manual_entry") else None)
        if alt:
            raw = _scoped(page, frames, alt)
        else:
            raise RuntimeError(
                f"{sel!r} matched {matched} element(s) but every one of them is hidden — "
                "the recorded path no longer points at the control on screen. Re-record this "
                "step, or use Insert here")
    loc = _one(raw)
    if step.get("force_enable"):
        # The recorder's own "Unblock" arm - some controls (a dependent <select>, say) start
        # DISABLED until some OTHER thing the script never does enables them on its own, e.g.
        # an org with only one branch auto-fills it and disables the picker since there is
        # nothing left to choose - but another org with several branches needs the SAME
        # control picked by hand. Playwright refuses to click/dblclick a disabled element at
        # all (it just waits out the full timeout), so a Super Admin recording the step can
        # mark it to strip `disabled` first - best-effort, never raises, since an element that
        # was never disabled to begin with just no-ops here.
        try:
            loc.first.evaluate("el => { el.disabled = false; el.removeAttribute('disabled'); }")
        except Exception:  # noqa: BLE001
            pass
    if action in ("click", "submit"):
        # A step that had to be revealed by hovering is pressed where it stands - moving the
        # pointer to it would close the very menu that just brought it back. See _press_held().
        if step.get("_hover_opener"):
            _press_held(page, step["_hover_opener"], loc)
        else:
            # See _click_through's own docstring for the full story (stale-overlay
            # tolerance, shared with ai_takeover's fallback click so the two paths can
            # never again silently drift apart). Checked/clicked at the SAME point
            # (click_fx/click_fy), not always dead centre - see _blocker's own docstring
            # for why that distinction matters.
            fx, fy = step.get("click_fx"), step.get("click_fy")
            _click_through(page, loc, sel, fx=fx, fy=fy, position=_click_spot(loc, step))
            # A click that takes the ERP to a genuinely NEW screen races the very next step:
            # that step's own "is my element on screen" check runs right after this returns,
            # and if the OLD screen happens to still have an element that coincidentally
            # matches the NEXT step's selector, it gets clicked there - on the wrong screen -
            # before the real new screen with the real button has even appeared. Found live: a
            # 3-screen flow where the button meant for screen 3 was pressed on screen 2
            # instead, because nothing here waited for screen 2 to actually leave first.
            #
            # _settle() is normally only called once the WHOLE step has finished (by the
            # caller, after perform() returns) - too late to help THIS race, since the next
            # step's own element check runs before that happens. Calling it here too, right
            # after the click that might have triggered the transition, closes the gap: it
            # already knows how to wait out this exact ERP's ASP.NET postback flag (a direct,
            # reliable read of server-side "still working" state - not a guess about whether a
            # navigation has started yet, which is what makes a bare wait_for_load_state() here
            # unreliable) as well as an ordinary full-page navigation. Calling it twice per
            # click is deliberately cheap when nothing is actually in flight: once the page HAS
            # already settled, every wait inside it resolves immediately, so an ordinary
            # non-navigating click pays only what _settle() costs when there is truly nothing
            # to wait for - already measured and kept small by _settle() itself.
            _settle(page)
    elif action == "double_click":
        if step.get("_hover_opener"):
            _press_held(page, step["_hover_opener"], loc, dbl=True)
        else:
            loc.dblclick(timeout=8000, **_click_spot(loc, step))
            # A field_label-matched double-click (a search-result row - see _row_selector)
            # sometimes dispatches cleanly by Playwright's own account but the ERP's own
            # postback/close-the-popup handling hasn't caught up yet - found live: the
            # step logged "ok" with no error, and the very next step still found the same
            # popup on screen, unexpectedly. A person walking through by hand never hits
            # this, because the natural pause between presses is enough time for it to
            # settle; a real run has no such pause unless one is put here deliberately. A
            # plain, positionally-recorded double-click never carries a field_label, so
            # this never touches or slows down an ordinary step.
            if step.get("field_label"):
                # The whole block is best-effort and must never turn an already-successful
                # click into a failure: some of this ERP's search popups are a SEPARATE TAB
                # (see switch_tab) that self-closes back to the opener once a row is picked
                # - found live: the very next call after a successful double-click raised
                # "Target page, context or browser has been closed", because this closed
                # tab is exactly what a correctly-completed selection looks like here. Any
                # error anywhere in this verification - including that one - means there is
                # nothing left to check or retry against, which is not a reason to fail a
                # step whose own dblclick() above already returned without raising.
                try:
                    page.wait_for_timeout(400)
                    if loc.first.is_visible(timeout=1000):
                        page.wait_for_timeout(300)
                        loc.dblclick(timeout=8000, **_click_spot(loc, step))
                except Exception:  # noqa: BLE001
                    pass
    elif action in ("fill", "manual_entry"):
        # "manual_entry" (a field the operator typed in by hand, created straight from the ERP
        # Script Recorder - see CustomField.fixed_options/display_document_id's own comment)
        # drives whatever real control was recorded exactly like an ordinary "fill" - the ONLY
        # difference is where the value came from (the operator typed it, not a document), and
        # that is already fully resolved into `val` before this function is ever called.
        #
        # Type per-key (not fill) so type-ahead widgets fire their keyup/AJAX and open the
        # suggestion list. If a list appears, commit the fuzzy-best from it (some "plain"
        # fields are really type-aheads that must be SELECTED, not just typed).
        try:
            loc.click(timeout=8000)
            loc.fill("")
        except Exception:  # noqa: BLE001
            pass
        loc.type(val, delay=25, timeout=15000)
        page.wait_for_timeout(600)
        scope = page
        for f in frames:
            scope = scope.frame_locator(f)
        _commit_typeahead(page, scope, loc, val, strict=True)
        # Move focus off the field, same as a person tabbing to the next box. An ERP built on
        # ASP.NET WebForms postbacks (see _validation_errors below) commonly runs its own
        # validation, or opens a dependent popup, only on the field losing focus - never on
        # keystrokes alone. "Initialization from Quotation" (asking whether to reload the
        # importer/charges once a quotation number is entered) is exactly that: typing the
        # value alone never triggered it, so it never appeared to be recorded as a step
        # during recording, and would have been silently skipped on every real run too -
        # not a dialog to answer, just an ordinary popup nothing ever gave a reason to open.
        commit_key = str(step.get("commit_key") or "").strip()
        if commit_key:
            # A lookup box that resolves only on a key pressed while it still has focus (Live
            # Impex's Job No fills its hidden id on Tab, never on a plain blur).
            loc.press(commit_key, timeout=8000)
            page.wait_for_timeout(1500)
        else:
            try:
                loc.blur(timeout=3000)
            except Exception:  # noqa: BLE001
                pass
            page.wait_for_timeout(300)
    elif action == "autocomplete":
        # Use the same component-agnostic chooser the JOB RUNNER uses. This branch used to
        # click the element and type into it, which works for a text field but does nothing at
        # all to a dropdown built from divs — react-select, a Bootstrap dropdown-toggle, an
        # Angular mat-select. The recorder's replay then reported "ok" with the value
        # unchanged, while the same step on a real run worked. Now both take the same path.
        scope = page
        for f in frames:
            scope = scope.frame_locator(f)
        ok, _how = _set_choice(page, scope, loc, val)
        if not ok:
            # Nothing committed. Leave the typed text in place: a plain text field recorded as
            # autocomplete still needs its value, and the value check that follows catches it
            # if the ERP rejected it.
            try:
                loc.click(timeout=15000)
                loc.fill("")
                loc.type(val, delay=35, timeout=15000)
                page.wait_for_timeout(600)
                _commit_typeahead(page, scope, loc, val)
            except Exception:  # noqa: BLE001
                pass
    elif action == "select":
        scope = page
        for f in frames:
            scope = scope.frame_locator(f)
        ok, _how = _set_choice(page, scope, loc, val)
        if not ok:
            _select_fuzzy(loc, val)      # last resort: the plain native path
    # ---- The rest used to fall off the end of this function and do NOTHING, while the step
    # ---- logged "ok". A job run has its own copy of these and works; the recorder's replay
    # ---- and the operator's step-through both come through here, so a recorded date, tick,
    # ---- keypress or upload silently did not happen. Same behaviour as a job run now.
    elif action == "hover":
        loc.hover(timeout=8000)
    elif action == "pick_date":
        scope = page
        for f in frames:
            scope = scope.frame_locator(f)
        if not _set_date(page, scope, loc, val):
            raise RuntimeError(f"could not set the date {val!r} — the field rejected typing "
                               "and no calendar was found")
    elif action == "check":
        # Explicit state, never a blind toggle: clicking a box that is already ticked silently
        # un-ticks it. No value means TICK, which is what "check" asks for.
        want = str(val or "true").strip().lower() not in ("false", "0", "no", "n", "off")
        loc.set_checked(want, timeout=8000)
    elif action == "radio":
        loc.check(timeout=8000)
    elif action == "send_keys":
        # A grid cell often only commits on Tab/Enter, and some ERPs save on Ctrl+S.
        loc.click(timeout=8000)
        for key in [k.strip() for k in (val or "").split("+++") if k.strip()]:
            loc.press(key, timeout=8000)
            page.wait_for_timeout(120)
    elif action == "clear":
        loc.click(timeout=8000)
        loc.fill("")
    elif action == "row_action":
        scope = page
        for f in frames:
            scope = scope.frame_locator(f)
        if not _click_in_row(page, scope, val, step.get("description") or ""):
            raise RuntimeError(f"no grid row containing {val!r}")
    elif action == "upload":
        # `uploads` only exists during a real job run — a replay has no job and therefore no
        # documents. Say so rather than reporting a step that attached nothing as "ok".
        path = _resolve_upload(val, step.get("_uploads"))
        if not path:
            raise RuntimeError(
                f"no file matching {val!r} — an upload step needs a job's documents, which a "
                "replay does not have. It will work on a real run")
        # Not a bare set_input_files with a page-wide fallback: that put the file in the
        # FIRST file box on the screen and reported success either way.
        how = _attach_file(page, loc, path)
        logger.info("attached %s (%s)", pathlib.Path(path).name, how)
        _settle_postback(page)
    elif action in CONTROL_ACTIONS:
        # Reached only if a caller routes a control action here by mistake. Louder than a
        # silent no-op, which is how eight dead actions went unnoticed for months.
        raise RuntimeError(
            f"{action!r} is a control action - the run loop handles it, not _perform_step")
    else:
        raise RuntimeError(
            f"unknown step action {action!r}. Known actions: "
            + ", ".join(sorted(ALL_ACTIONS)))


def _value_present(page, step: dict, val: str) -> bool:
    """Read the field back and check the expected value is actually in it. For a
    fill/type-ahead we compare the input's current value; for a select we compare the
    selected option's label/value. Loose (case-insensitive substring) so trimming/format
    differences from the ERP don't cause false negatives."""
    want = (val or "").strip().lower()
    if not want:
        return True
    action = step.get("action")
    try:
        loc = _scoped(page, step.get("frames") or [], step.get("selector")).first
    except Exception:  # noqa: BLE001
        return True  # can't read it — don't block the flow
    # Read the value back in a way that works for every kind of chooser, not just an <input>.
    # A styled ASP.NET dropdown is a div with no .value at all: asking for input_value() there
    # throws, the check reads as "empty", and a value that DID reach the ERP gets re-entered
    # three times and then fails the job.
    cur = ""
    try:
        cur = loc.evaluate(
            """el => {
                const sel = el.tagName === 'SELECT' ? el : el.querySelector && el.querySelector('select');
                if (sel) {
                    const o = sel.options && sel.options[sel.selectedIndex];
                    return o ? (o.label || o.textContent || o.value || '') : (sel.value || '');
                }
                if (el.tagName === 'INPUT' || el.tagName === 'TEXTAREA') return el.value || '';
                // radio / checkbox group: the label of whatever is ticked inside it
                const box = el.querySelector && el.querySelector('input:checked');
                if (box) {
                    const lab = box.id && el.querySelector('label[for="' + box.id + '"]');
                    return (lab ? lab.textContent : box.value) || '';
                }
                // custom widget: it shows the chosen option as its own text
                return (el.innerText || el.textContent || '').trim();
            }"""
        )
    except Exception:  # noqa: BLE001
        try:
            cur = loc.input_value(timeout=3000)
        except Exception:  # noqa: BLE001
            return True
    cur = (cur or "").strip().lower()
    if not cur:
        return False
    if want in cur or cur in want:
        return True
    # Fuzzy: a dropdown was matched to the ERP's wording (e.g. "Registered" for
    # "REGISTERED TAXPAYER"), so the field text won't equal the extracted value exactly.
    import difflib

    return difflib.SequenceMatcher(None, want, cur).ratio() >= 0.6


def _element_disabled(page, selector, frames) -> bool:
    """Is the recorded target element present but disabled/read-only right now? A recorded
    EDITABLE field being disabled at replay time means the form stopped accepting input —
    the classic 'record already exists' (duplicate) signal."""
    if not selector:
        return False
    try:
        loc = _scoped(page, frames or [], selector).first
        return bool(loc.evaluate(
            "el => !!(el.disabled || el.readOnly || el.getAttribute('aria-disabled') === 'true')"
        ))
    except Exception:  # noqa: BLE001
        return False


def _detect_block(page) -> dict | None:
    """Generic duplicate/blocked detection (NO hardcoded field names or messages). If the
    form's visible fields nearly all became locked (disabled/read-only) after a value was
    entered, the entry can't be submitted — the AI reads the page to say WHY (usually a
    duplicate). Returns {'outcome', 'reason'} when blocked, else None."""
    try:
        st = page.evaluate(_FIELD_STATE_JS)
    except Exception:  # noqa: BLE001
        return None
    total = st.get("editable", 0)  # total visible entry fields
    locked = st.get("locked", 0)   # of those, how many are disabled/read-only
    # A single value locking (nearly) the whole form is the signal — regardless of field names.
    if total >= 3 and locked >= max(2, total * 0.7):
        try:
            from app.core.llm import ai_classify_outcome

            verdict = ai_classify_outcome(st.get("text", ""), {"editable": total, "locked": locked})
        except Exception:  # noqa: BLE001
            verdict = {}
        outcome = (verdict.get("outcome") or "blocked").lower()
        if outcome in ("ok", "none", "normal", "fine"):
            return None  # AI says the page is fine — not a duplicate/block
        return {
            "outcome": outcome,
            "reason": verdict.get("reason")
                      or "The ERP stopped accepting data on this screen. Check the details "
                         "below against what's on the ERP, then press Retry.",
        }
    return None


class RecorderSession:
    def __init__(self, url: str, login: dict | None = None, headless: bool | None = None,
                 storage_state: dict | None = None):
        # storage_state: start already logged in (a branch login's saved session, see
        # app/core/branch_sessions.py) - `url` is then the page that login stood on.
        self._storage_state = storage_state
        self._q: queue.Queue = queue.Queue()
        self._ready = threading.Event()
        self._error: str | None = None
        self.url = url
        self._login = login or {}
        self._ctx = None   # browser context, so tabs can be enumerated
        self._page = None  # the tab the recorder is currently driving
        # Alerts the ERP raised while recording. Playwright auto-DISMISSES any dialog with no
        # handler, so a confirm() the ERP shows was answered "cancel" invisibly - the recorder
        # saw nothing and the Super Admin never learned the flow has a prompt in it.
        self._dialogs: list[dict] = []
        # How many recorded steps have been replayed into this live browser so far. Manual
        # replay walks this cursor one step at a time so a half-finished draft can be picked
        # up exactly where it was left.
        self._replay_idx = 0
        # What the last TOUCH already pressed. Touching an element describes it AND presses it,
        # so the popup can show what happened - then recording the step pressed the very same
        # element a second time. Harmless on a plain button, wrong on anything that TOGGLES: the
        # ERP's Standard Documents menu opened on the first press and shut again on the second,
        # so the next touch landed on the table behind it and described that instead. One touch
        # is one press.
        self._pressed: dict | None = None
        self._headless = headless  # None = use global setting; True/False = force
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        self._ready.wait(timeout=75)
        if self._error:
            raise RuntimeError(self._error)
        if not self._ready.is_set():
            raise RuntimeError("Browser failed to start in time.")

    def _run(self):
        try:
            from playwright.sync_api import sync_playwright

            sweep_stale_browser_tmp()  # reclaim dirs orphaned by killed runs
            with sync_playwright() as pw:
                from app.core.config import get_settings

                hl = self._headless if self._headless is not None else get_settings().browser_headless
                browser = pw.chromium.launch(
                    headless=hl,
                    args=["--disable-blink-features=AutomationControlled",
                          "--start-maximized", *BROWSER_ARGS],
                )
                ctx = browser.new_context(viewport=VIEWPORT, user_agent=_UA, ignore_https_errors=True,
                                          storage_state=self._storage_state or None)
                page = ctx.new_page()

                def _remember_dialog(d):
                    """Record the alert, then ACCEPT it so the page carries on.

                    Accepting matches what a person doing this by hand would do - and leaving
                    it open would freeze the page and the screenshot with it. The message is
                    surfaced to the recorder so a `dialog` step can be added deliberately.
                    """
                    try:
                        self._dialogs.append({"type": d.type, "message": (d.message or "")[:400]})
                    except Exception:  # noqa: BLE001
                        pass
                    # This handler is on the CONTEXT, so it sees every popup in every tab and
                    # used to accept them all - which meant a replayed `dialog` step recorded
                    # as "dismiss" could never dismiss: this fired first and accepted. Ask the
                    # armed answer instead. Nothing armed (i.e. plain recording) = accept.
                    # An "if this alert comes" step covering it wins (see matching_dialog_rule);
                    # otherwise exactly as before - the armed answer, or accept.
                    rule = matching_dialog_rule(getattr(d, "page", None), d.message or "")
                    if rule is not None:
                        accept, reply = rule["accept"], rule["reply"]
                    else:
                        accept, reply = _dialog_answer(getattr(d, "page", None))
                    try:
                        d.accept(reply) if accept else d.dismiss()
                    except Exception:  # noqa: BLE001
                        try:
                            d.dismiss()
                        except Exception:  # noqa: BLE001
                            pass

                ctx.on("dialog", _remember_dialog)   # every tab, not just the first
                # An ERP commonly opens the next screen in a NEW TAB when you submit. Hold the
                # context and the ACTIVE page on the instance so the recorder can enumerate the
                # tabs and switch between them — a single fixed `page` made every tab after the
                # first invisible, and the recording simply stopped following the flow.
                self._ctx = ctx
                self._page = page
                try:
                    page.goto(self.url, wait_until="domcontentloaded", timeout=_page_load_timeout_ms())
                    _settle(page)
                except Exception as exc:  # noqa: BLE001
                    logger.warning("initial goto failed: %s", exc)
                # Best-effort auto-login if credentials were supplied.
                if self._login.get("username"):
                    self._try_login(page, self._login.get("username", ""), self._login.get("password", ""))
                self._ready.set()
                while True:
                    item = self._q.get()
                    if item is None:
                        break
                    fn, holder = item
                    try:
                        # The ERP itself closing the tab being driven - a popup form that
                        # finishes and hands focus back to the tab that opened it is a common
                        # pattern - used to leave self._page pointing at a dead Playwright
                        # object with nothing to notice or recover. Every command after that
                        # failed the same way forever, on a tab that no longer exists, and the
                        # only way out was to stop and start the recording over. switch_tab
                        # already follows FORWARD onto a tab the ERP just opened; this is the
                        # same idea for the reverse direction, which the ERP does on its own
                        # with no recorded step to say it is coming - so it has to be noticed
                        # here, right before the command that would otherwise hit it.
                        if self._page is not None and self._page.is_closed():
                            opens = [q for q in (self._ctx.pages if self._ctx else [])
                                    if not q.is_closed()]
                            if opens:
                                self._page = opens[-1]
                        # Resolved per command, not captured once — switch_tab moves it.
                        holder["result"] = fn(self._page)
                    except Exception as exc:  # noqa: BLE001
                        holder["error"] = str(exc)
                    holder["event"].set()
                ctx.close()
                browser.close()
        except Exception as exc:  # noqa: BLE001
            self._error = f"Browser engine error: {exc}"
            self._ready.set()

    @staticmethod
    def _try_login(page, username: str, password: str):
        """Heuristic auto-login: fill the first likely user + password field and submit."""
        try:
            for sel in ['input[name="username"]', 'input[name="email"]', 'input[type="email"]', 'input[type="text"]']:
                if page.locator(sel).count():
                    page.fill(sel, username)
                    break
            for sel in ['input[type="password"]', 'input[name="password"]']:
                if page.locator(sel).count():
                    page.fill(sel, password)
                    break
            for sel in ['button[type="submit"]', 'input[type="submit"]', 'button:has-text("Login")', 'button:has-text("Sign in")']:
                if page.locator(sel).count():
                    page.locator(sel).first.click()
                    page.wait_for_timeout(1500)
                    break
        except Exception:  # noqa: BLE001
            pass

    def list_tabs(self) -> list[dict]:
        """Every tab currently open in this browser, and which one the recorder is driving.

        There is NO cap on how many are reported — an ERP may open any number and the operator
        cannot know in advance. What is bounded is the work per tab: `page.url` is a cached
        property and free, but `page.title()` evaluates JavaScript in that tab, so it costs a
        round-trip and can block while a tab is mid-navigation. This list is polled every few
        seconds, so titles are read only for the first _TITLE_LIMIT tabs; past that the URL
        identifies the tab and the UI falls back to it. That keeps a 30-tab session responsive
        instead of stalling the recorder behind thirty JavaScript evaluations.

        Runs on the browser thread like every other operation — Playwright objects may only be
        touched from the thread that created them.
        """
        def fn(_page):
            out: list[dict] = []
            for index, pg in enumerate(self._ctx.pages if self._ctx else []):
                try:
                    title = ""
                    if index < _TITLE_LIMIT and not pg.is_closed():
                        try:
                            title = (pg.title() or "")[:80]
                        except Exception:  # noqa: BLE001 — mid-navigation; the URL still IDs it
                            title = ""
                    out.append({
                        "index": index,
                        "url": pg.url,
                        "title": title,
                        "active": pg is self._page,
                        "closed": pg.is_closed(),
                    })
                except Exception:  # noqa: BLE001 — a tab can close while we enumerate
                    out.append({"index": index, "url": "", "title": "(unavailable)",
                                "active": False, "closed": True})
            return out

        return self.submit(fn)

    def switch_tab(self, index: int) -> dict:
        """Make tab `index` the one the recorder drives, so clicks and screenshots follow it."""
        def fn(_page):
            pages = list(self._ctx.pages if self._ctx else [])
            if index < 0 or index >= len(pages):
                raise RuntimeError(f"Tab {index} does not exist — {len(pages)} tab(s) open.")
            target = pages[index]
            if target.is_closed():
                raise RuntimeError(f"Tab {index} has been closed.")
            self._page = target
            try:
                target.bring_to_front()
            except Exception:  # noqa: BLE001 — headless has no real focus; harmless
                pass
            _settle(target)
            return {"index": index, "url": target.url, "title": (target.title() or "")[:80]}

        return self.submit(fn)

    def submit(self, fn, timeout: float = 60):
        holder: dict = {"event": threading.Event()}
        self._q.put((fn, holder))
        if not holder["event"].wait(timeout):
            raise TimeoutError("Browser command timed out.")
        if "error" in holder:
            raise RuntimeError(holder["error"])
        return holder.get("result")

    @property
    def replay_index(self) -> int:
        """How many recorded steps have been replayed into this browser so far.

        Read-only, and public because the API has to know which step a "next" press will run
        so it can prepare that step's data and nothing else.
        """
        return int(self._replay_idx or 0)

    # ---- operations ----
    def screenshot_b64(self) -> str:
        png = self.submit(lambda p: p.screenshot(type="png", full_page=False))
        return base64.b64encode(png).decode()

    def active_viewport(self) -> dict:
        """Size of the tab being driven right now.

        A window opened by the ERP is very often smaller than the main one, and the UI converts
        a click on the screenshot into page coordinates using this. Reporting the session's
        original size for a popup skews every click on it, so it must come from the live page.
        """
        def fn(p):
            try:
                size = p.evaluate("() => ({width: window.innerWidth, height: window.innerHeight})")
                if size and size.get("width") and size.get("height"):
                    return {"width": int(size["width"]), "height": int(size["height"])}
            except Exception:  # noqa: BLE001
                pass
            return dict(p.viewport_size or VIEWPORT)

        return self.submit(fn)

    @staticmethod
    def _with_listener_check(p, x: float, y: float, info: dict | None) -> dict | None:
        """Correct is_clickable using the DevTools protocol before the UI ever sees it.

        _ELEMENT_JS can only judge clickability from what the page exposes - the tag, a role, an
        inline onclick, cursor:pointer. A tab whose handler was attached with addEventListener
        shows none of those, so it was reported as plain text and the recorder offered to read a
        value out of it. Only asked when the page-side answer was NO, so the common case costs
        nothing.
        """
        if not info or info.get("is_clickable"):
            return info
        if info.get("is_input") or info.get("is_select"):
            return info      # a value field is not a click target, whatever listens on it
        if _has_click_listener(p, x, y):
            info["is_clickable"] = True
            info["click_selector"] = info.get("click_selector") or info.get("selector")
            # Bubbling does the rest: clicking this element reaches the ancestor that listens.
            info["listener_detected"] = True
        return info

    def element_at(self, x: float, y: float) -> dict | None:
        def _do(p):
            return self._with_listener_check(p, x, y, p.evaluate(_ELEMENT_JS, [x, y]))

        return self.submit(_do)

    def inspect_at(self, x: float, y: float) -> dict | None:
        """Focus (not type) the element under the point and return its rich descriptor.
        Used when the user touches an input so we can pop a value dialog + AI suggestion."""
        def _do(p):
            info = self._with_listener_check(p, x, y, p.evaluate(_ELEMENT_JS, [x, y]))
            # Click to focus inputs and to actually press buttons/links — but NOT native
            # <select>, since opening its popup breaks the screenshot and later detection.
            self._pressed = None
            if not (info and info.get("is_select")):
                try:
                    p.mouse.click(x, y)
                except Exception:  # noqa: BLE001
                    pass
                sel = (info or {}).get("click_selector") or (info or {}).get("selector")
                if sel:
                    self._pressed = {"selector": sel,
                                     "frames": list((info or {}).get("frames") or [])}
            p.wait_for_timeout(200)
            return info
        return self.submit(_do)

    def click_at(self, x: float, y: float) -> dict | None:
        self._pressed = None      # a different gesture; the touch's press no longer counts
        def _do(p):
            info = self._with_listener_check(p, x, y, p.evaluate(_ELEMENT_JS, [x, y]))
            p.mouse.click(x, y)
            _settle(p)  # a click may navigate — wait for the new page to load
            return info
        return self.submit(_do)

    def double_click_at(self, x: float, y: float) -> dict | None:
        """Double click the point, as ONE gesture, and return what was under it.

        Not inspect_at + double_click_selector: inspect_at clicks to focus before it reports,
        so that pair fires a single click first. On a row that navigates on a single click the
        double then lands on the next screen. element_at only READS, so this is one gesture.
        """
        # A different gesture, so "the touch already pressed this" no longer applies.
        self._pressed = None
        def _do(p):
            info = self._with_listener_check(p, x, y, p.evaluate(_ELEMENT_JS, [x, y]))
            p.mouse.dblclick(x, y)
            _settle(p)          # a grid row usually opens a screen
            _settle_postback(p)
            return info
        return self.submit(_do)

    def type_at(self, x: float, y: float, value: str) -> dict | None:
        self._pressed = None
        def _do(p):
            info = p.evaluate(_ELEMENT_JS, [x, y])
            # Physical focus + type works whether or not the field is inside an iframe.
            p.mouse.click(x, y)
            try:
                p.keyboard.press("Control+A")
                p.keyboard.press("Delete")
            except Exception:  # noqa: BLE001
                pass
            p.keyboard.type(value)
            p.wait_for_timeout(200)
            # Same reason as _perform_step's own "fill" branch: some dependent behaviour -
            # validation, a popup like "Initialization from Quotation" - only runs once the
            # field loses focus, and recording never blurred it, so that popup never showed
            # up live to be recorded as a step in the first place.
            try:
                p.evaluate("() => { if (document.activeElement) document.activeElement.blur(); }")
            except Exception:  # noqa: BLE001
                pass
            p.wait_for_timeout(300)
            return info
        return self.submit(_do)

    def autocomplete_at(self, x: float, y: float, value: str) -> list[str]:
        """Type `value` into a type-ahead field (live) and return the suggestion list it
        shows, so the recorder can display the real options while the user types."""
        def _do(p):
            # A password box is not a dropdown. Typing into one and then scraping whatever
            # happens to be on screen produced a "Dropdown matches (8): 1 2 3 4..." list -
            # page numbers, offered as if they were options for the password.
            try:
                kind = p.evaluate(
                    "([x,y]) => { const e = document.elementFromPoint(x,y);"
                    " return e ? ((e.getAttribute && e.getAttribute('type')) || '').toLowerCase() : ''; }",
                    [x, y],
                )
                if kind in ("password", "hidden", "file", "checkbox", "radio", "submit", "button"):
                    return []
            except Exception:  # noqa: BLE001
                pass
            p.mouse.click(x, y)
            try:
                p.keyboard.press("Control+A")
                p.keyboard.press("Delete")
            except Exception:  # noqa: BLE001
                pass
            if value:
                p.keyboard.type(value, delay=35)  # per-key so the site's keyup handlers fire
            p.wait_for_timeout(800)  # let the dropdown populate
            try:
                return p.evaluate(_SUGGEST_JS, [x, y]) or []
            except Exception:  # noqa: BLE001
                return []
        return self.submit(_do)

    def apply_step(self, step: dict, values: dict | None = None,
                   uploads: dict | None = None) -> dict:
        """Resolve and perform ONE step on the screen as it stands.

        The recorder needs this so a step it has just built actually HAPPENS. An AI rule, or a
        data field mapped onto a dropdown, used to be saved and never applied - the popup said
        so in as many words, "don't type a value now" - which left the ERP box empty. An empty
        box means the ERP will not validate the form, dependent lookups never fire, and the
        steps after it cannot be recorded at all.

        Deliberately not a replay: a replay returns to the start URL first, which would throw
        away the screen the recording is standing on.
        """
        def _do(p):
            val = _resolve_val(step, values or {})
            frames = step.get("frames") or []
            if uploads:
                # An upload step needs a real file on disk. While recording that is a workbook
                # built from the template's sample data, so the ERP accepts the import and the
                # steps after it can be recorded.
                step["_uploads"] = uploads
            _settle(p)
            _settle_postback(p, frames=frames)
            # A separate name, never reassigning `step` itself: doing so inside this closure
            # would make Python treat `step` as local to _do from the top of the function
            # down - including the _resolve_val call above, before any such assignment has
            # run - and raise UnboundLocalError on every single call, matched or not.
            run_step = step
            if (step.get("action") or "") == "if_else":
                # Recording an IF / ELSE: only TEST the screen - nothing is clicked. The answer
                # tells the Super Admin which branch the screen in front of them belongs to.
                met, why = _if_condition_met(p, step, val, timeout_s=2)
                return ("IF" if met else "ELSE") + f": {why}"
            # Same reason as play_steps's and _replay_span's own copies of this: a "search &
            # select" style step's recorded position is never trustworthy, even while still
            # sitting on the very screen it was just recorded on - the point of arming this in
            # the first place is clicking whatever row holds a VALUE, not a position. Live
            # here too, so the click the Super Admin sees happen while recording is the same
            # one a real run will make later.
            if (step.get("action") or "") in ("click", "double_click") and step.get("field_label") and val:
                is_dbl = step.get("action") == "double_click"
                found = _row_selector(p, frames, val) if is_dbl else (_text_selector(p, frames, val) or _exact_text_selector(p, frames, val))
                if found:
                    run_step = {**step, "selector": found}
                    # A matched ROW's own centre is not safe to click blind - see
                    # _row_click_offset. A single-element match from _text_selector doesn't
                    # need this: that always finds something genuinely clickable-sized, not
                    # a wide multi-column row.
                    if is_dbl:
                        run_step.update(_row_click_offset(p, frames, found, val))
                elif not step.get("selector"):
                    # Search & Click/Search & Double-click has no recorded position to fall
                    # back on at all - the whole point is that one was never touched by hand.
                    # Say plainly that nothing on screen holds this value yet, rather than
                    # letting _perform_step fail confusingly on a missing selector.
                    raise RuntimeError(f"nothing on screen holds {val!r} yet")
            if (step.get("action") or "") == "fill" and step.get("row_key"):
                # Fill in the same row, for every line - see _row_fill_all.
                return _row_fill_all(p, frames, step, _row_fill_pairs(step, values or {}))
            # Was this exact click ALREADY made, by the touch that opened the popup? Then doing
            # it again is not "applying the step", it is a second press of the same control -
            # and a second press of a dropdown button, a checkbox or any other toggle undoes
            # the first. The touch is consumed here so only the FIRST recorded click is
            # skipped: pressing the same button twice on purpose still works.
            already = self._pressed
            self._pressed = None
            if (already
                    and (run_step.get("action") or "").strip().lower() == "click"
                    and run_step.get("selector") == already.get("selector")
                    and list(frames) == list(already.get("frames") or [])):
                logger.info("apply_step: %s was already pressed by the touch, not pressing "
                            "again", already.get("selector"))
                return val
            _perform_step(p, run_step, val)
            _settle(p)
            _settle_postback(p, frames=frames)
            return val

        try:
            # Answer the rule HERE, not inside _do: _do runs on the browser thread, where a
            # model call would freeze the live view and can make the screenshot poll time out.
            step = prefetch_ai([step], values or {}, recording=True)[0]
            val = self.submit(_do, timeout=180)
            return {"ok": True, "value": val}
        except Exception as exc:  # noqa: BLE001
            # The step is still worth keeping: the ERP may simply not accept the sample. Say
            # what went wrong rather than losing the recording.
            return {"ok": False, "value": "", "error": str(exc)[:300]}

    def scroll_by(self, dy: int) -> dict:
        """Scroll the live page. The recorder only ever sees one viewport of a screenshot, so
        without this everything below the fold is unreachable — unclickable and un-mappable
        on a long ERP entry form.

        Returns where the page ended up so the UI can say "at the bottom" rather than leaving
        the user pressing a button that has nothing left to do.
        """
        res = self.submit(lambda p: _do_scroll(p, dy))
        y, mx = int(res.get("y") or 0), int(res.get("max") or 0)
        return {
            "mode": res.get("mode") or "none",
            "y": y,
            "max": mx,
            "moved": int(res.get("moved") or 0),
            "at_top": y <= 0,
            "at_bottom": mx > 0 and y >= mx - 2,
            # Diagnostics: how many scrollable areas the page has and how many could still
            # move. When a button appears to do nothing these say whether we found the wrong
            # container or the page genuinely has none.
            "found": int(res.get("found") or 0),
            "movable": int(res.get("movable") or 0),
            "blocked": int(res.get("blocked") or 0),
            "via": res.get("via") or "js",
        }

    def dialogs(self, clear: bool = True) -> list[dict]:
        """Alerts the ERP raised since this was last asked."""
        out = list(self._dialogs)
        if clear:
            self._dialogs = []
        return out

    # ---- replaying a draft back into the live browser --------------------------------
    #
    # A recording is rarely finished in one sitting: the Super Admin gets part of the way
    # through an ERP, saves a draft and comes back later. Stopping the recorder closes the
    # browser, so reopening it lands on the login page with the whole draft still ahead.
    # Replaying puts the screen back where the draft ended so recording can carry on.
    #
    # Two ways to do it. AUTO runs the draft straight through. MANUAL walks it a step at a
    # time, which is what you want when a step is misbehaving and you need to watch the exact
    # point it goes wrong.

    def _goto_start(self, p, log: list) -> bool:
        """Put the browser back on the script's first page.

        Replaying from step 1 only works from the start screen. Without this, a second
        Replay — or any hand-navigation in between — leaves the browser deep in the ERP and
        step 1 fails looking for a login box that is no longer on screen.
        """
        try:
            p.goto(self.url, wait_until="domcontentloaded", timeout=_page_load_timeout_ms())
            _settle(p)
            return True
        except Exception as exc:  # noqa: BLE001
            log.append(f"could not reload the start page: {str(exc)[:120]}")
            return False

    def _replay_span(self, p, steps: list, values: dict, start: int, end: int, log: list,
                     uploads: dict | None = None,
                     keep_going: bool = False, _nested: bool = False) -> int:
        """Run steps[start:end] in the live page. Returns the new cursor — the number of steps
        now applied. Stops at the first failure: carrying on would compound the drift.

        Every element-bound step follows the same cycle, because an ERP screen is never ready
        the instant the previous action returns:

            1. let the previous action finish  — page load, and any ASP.NET postback
            2. WAIT for this step's element to actually appear (up to REPLAY_WAIT_MS)
            3. if it never appears, look it up by the text it was recorded with
            4. do it
            5. wait again for whatever it started — a navigation, a postback, an AJAX panel

        Without step 1 the click lands on a half-rendered page; without step 2 a menu that
        takes two seconds to draw is declared missing; without step 5 the next step runs
        against the old screen.
        """
        steps = steps or []
        end = min(end, len(steps))
        if not _nested and start == 0:
            self._if_jumps = {}     # IF / ELSE loop guard - counted per replay from the top
        # "If this alert comes" steps cover the whole replay, wherever they sit in the list.
        # Not for an IF / ELSE branch run from inside it: that would replace the script's own
        # rules with the branch's few for the rest of the replay.
        if self._ctx is not None and not _nested:
            set_dialog_rules(self._ctx, steps)
        i = start
        # The page can CHANGE mid-replay: a switch_tab step moves the recorder to another tab
        # and everything after it belongs to that tab. Holding the original page would run the
        # rest of the script against the screen we just left.
        page = p

        def _heal() -> None:
            """The ERP closing THIS tab on its own - a search popup that fills the opener
            and self-closes once a row is picked is a real, recorded pattern here (see
            _row_selector) - leaves `page` pointing at a dead Playwright object for every
            step after it. Re-point at whatever tab is still open, the same recovery
            play_steps uses for a real job run. Called before touching `page` again, both
            at the top of an iteration (staleness left over from the step before) and right
            after a step's own action (a closure that step just caused itself)."""
            nonlocal page
            if page is not None and page.is_closed():
                opens = [q for q in (self._ctx.pages if self._ctx else []) if not q.is_closed()]
                if opens:
                    page = opens[-1]
                    self._page = page

        while i < end:
            _heal()
            # Guarded: a caller may still hand in a plain list, and timing is a nicety,
            # never a reason for a replay to fail.
            if hasattr(log, "step_begins"):
                log.step_begins(i)
            st = steps[i]
            # Switched off in the script editor (eye closed - `disabled`): skipped in the
            # recorder's replay too, the same as a real job run and the Entry Browser's Next.
            # Before, only those two skipped it, so a replay ran steps the script no longer does.
            if st.get("disabled"):
                log.append(f"{i + 1}. skipped - switched off in the script (eye closed)")
                i += 1
                continue
            act = st.get("action") or ""
            frames = st.get("frames") or []
            try:
                if act == job_papers.ACTION:
                    # Recording: the template's sample document stands in for the job's own.
                    todo, why = job_papers.copies(st, uploads, values)
                    log.append(f"{i + 1}. {why}")
                    if todo:
                        done_n = self._replay_span(page, todo, values, 0, len(todo), log,
                                                   uploads=uploads, keep_going=keep_going,
                                                   _nested=True)
                        page = getattr(self, "_page", None) or page
                        if done_n < len(todo) and not keep_going:
                            raise RuntimeError(f"document step {done_n + 1} of {len(todo)} failed")
                    i += 1
                    continue
                if act == repeat_steps.ACTION:
                    items = repeat_steps.wait_found(page, _scoped(page, frames, st.get("selector")),
                                                    repeat_steps.seconds_to_wait(st))
                    log.append(f"{i + 1}. {repeat_steps.said(items)}")
                    if not items and not st.get("is_optional"):
                        raise RuntimeError("nothing on the screen to repeat for")
                    todo = repeat_steps.copies(st, items)
                    if todo:
                        done_n = self._replay_span(page, todo, values, 0, len(todo), log,
                                                   uploads=uploads, keep_going=keep_going,
                                                   _nested=True)
                        page = getattr(self, "_page", None) or page
                        if done_n < len(todo) and not keep_going:
                            raise RuntimeError(f"repeated step {done_n + 1} of {len(todo)} failed")
                    i += 1
                    continue
                if act == "if_else":
                    # Test the screen, run the chosen branch's own steps right here, then go on
                    # from "continue at step N" (or the next step). See _if_condition_met.
                    _settle(page)
                    met, why = _if_condition_met(page, st, _resolve_val(st, values or {}))
                    branch = list((st.get("then_steps") if met else st.get("else_steps")) or [])
                    goto = st.get("then_goto") if met else st.get("else_goto")
                    log.append(f"{i + 1}. if: {why} - running the {'IF' if met else 'ELSE'} "
                               f"steps ({len(branch)})")
                    if branch:
                        done_n = self._replay_span(page, branch, values, 0, len(branch), log,
                                                   uploads=uploads, keep_going=keep_going,
                                                   _nested=True)
                        page = getattr(self, "_page", None) or page
                        if done_n < len(branch) and not keep_going:
                            raise RuntimeError(
                                f"{'IF' if met else 'ELSE'} step {done_n + 1} of {len(branch)} failed")
                    jumps = getattr(self, "_if_jumps", None)
                    if jumps is None:
                        jumps = self._if_jumps = {}
                    if goto:
                        target = int(goto)
                        if not (1 <= target <= len(steps)):
                            raise RuntimeError(f"'continue at step {target}' - the script has "
                                               f"only {len(steps)} steps")
                        jumps[target] = jumps.get(target, 0) + 1
                        if jumps[target] > 3:
                            raise RuntimeError(f"jumped to step {target} more than 3 times - the "
                                               "IF / ELSE steps are going round in a loop")
                        log.append(f"{i + 1}. continuing at step {target}")
                        i = target - 1
                        if i < start or i >= end:
                            # Outside the span asked for (a single Next, a Run-to): just move
                            # the cursor there; the next press carries on from it.
                            return i
                    else:
                        i += 1
                    continue
                if act == "navigate":
                    page.goto(st.get("value") or self.url, wait_until="domcontentloaded", timeout=_page_load_timeout_ms())
                    _settle(page)
                elif act == "wait":
                    page.wait_for_timeout(int(float(st.get("value") or 1) * 1000))
                elif act in ("wait_for", "wait_gone"):
                    state = "visible" if act == "wait_for" else "hidden"
                    secs = float(st.get("timeout") or 15)
                    _scoped(page, frames, st.get("selector")).first.wait_for(
                        state=state, timeout=secs * 1000)
                elif act == "wait_full_load":
                    budget_ms = int(float(st.get("timeout") or 15) * 1000)
                    _settle(page, timeout=budget_ms, network_wait=min(budget_ms, 5000))
                    _settle_postback(page, timeout=budget_ms)
                elif act == "switch_tab":
                    # NOT skippable. This used to sit in the skip list below on the grounds
                    # that it "reads or branches" — but a tab switch is exactly how the flow
                    # REACHES the next screen. Skipping it left the recorder on the old tab
                    # and every following step failed looking for elements that were never
                    # there. The tab may also still be opening: the submit that spawns it can
                    # still be in flight, so wait for it rather than failing.
                    want = int(float(st.get("value") or 0))
                    want_url = st.get("description") or ""
                    found = None
                    for _ in range(20):                      # up to ~10s
                        opens = [q for q in (self._ctx.pages if self._ctx else [])
                                 if not q.is_closed()]
                        if want_url:
                            found = next((q for q in opens if q.url == want_url), None)
                        if found is None and 0 <= want < len(opens):
                            found = opens[want]
                        if found is not None:
                            break
                        page.wait_for_timeout(500)
                    if found is None:
                        # "NOT skippable" above is right whenever the next screen really is in
                        # another tab. There is one case where it is not: an OPTIONAL
                        # switch_tab whose destination is the page we are ALREADY on. A branch
                        # login's location dialog is that case - pressing its Submit is what
                        # makes the ERP open the home page in a second tab, and a user with one
                        # branch never sees the dialog and is simply put on the home page in
                        # the tab it is in. Hyderabad failed here on every attempt from 23 Dec
                        # 12:46. Carrying on is safe precisely because we check we are already
                        # where the step wanted to go - the old objection (left on the wrong
                        # tab) cannot happen.
                        here = _same_page(page.url or "", want_url)
                        if st.get("is_optional") and here:
                            log.append(f"{i + 1}. switch_tab skipped — optional, and this tab "
                                       f"is already {page.url}")
                            i += 1
                            continue
                        raise RuntimeError(
                            f"tab {want + 1} never appeared — the ERP did not open it")
                    page = found
                    self._page = found       # clicks and screenshots follow it from here on
                    try:
                        page.bring_to_front()
                    except Exception:  # noqa: BLE001 — headless has no real focus
                        pass
                    _settle(page)
                    log.append(f"{i + 1}. switch_tab -> {page.url}")
                    i += 1
                    continue
                elif act == "dialog" and is_alert_rule(st):
                    log.append(f"{i + 1}. alert step: if {(st.get('description') or 'any alert')[:80]!r} "
                               f"pops up, press {'Cancel' if st.get('value') == 'dismiss' else 'OK'} "
                               f"(skipped when it does not)")
                    i += 1
                    continue
                elif act == "dialog":
                    # Was missing: a dialog step fell through to _perform_step, which has no
                    # branch for it, so the popup went unanswered and Playwright dismissed it -
                    # silently cancelling whatever the next click submitted.
                    verb = _arm_dialog(page, st)
                    log.append(f"{i + 1}. dialog: will {verb} the next popup")
                    i += 1
                    continue
                elif act in ("get_text", "assert_text", "ai_action", "download",
                             "screenshot"):
                    # These only READ or branch — none of them moves the screen.
                    log.append(f"{i + 1}. {act} skipped (not needed to reach this screen)")
                    i += 1
                    continue
                else:
                    # 1. the previous step may still be loading or posting back. Settle inside
                    #    the frame this step targets: with the form in an iframe the top page
                    #    is idle immediately and the step would start mid-render.
                    # _settle_postback alone, NOT _settle then _settle_postback. On the top
                    # page the second is a superset of the first - both wait
                    # domcontentloaded, both wait networkidle, and only the second reads the
                    # WebForms postback flag - so calling both paid for the same answer twice
                    # at every settle point, four times per step.
                    #
                    # The PREVIOUS step's own frame too, when it differs from this one's. An
                    # Upload click inside #WinCommon_ifrmCommon kicks off server-side Excel
                    # parsing/validation that keeps running in THAT frame; the very next
                    # recorded step (Save, on the top page, frames=[]) used to settle only
                    # frames=[] here - already idle at once, since nothing happened on the top
                    # page - so Save fired while the iframe's own import was still in flight.
                    # Found live: Save reported "ok" and the ERP never actually saved, because
                    # the import it depended on had not finished validating yet.
                    prev_frames = steps[i - 1].get("frames") if i > 0 else None
                    if prev_frames and prev_frames != frames:
                        _settle_postback(page, frames=prev_frames)
                    _settle_postback(page, frames=frames)

                    use, note = st, ""
                    sel = st.get("selector")
                    # Same reason as play_steps's own copy of this: a "search & select" style
                    # step's recorded position is never trustworthy, even when something is
                    # still sitting there, because a different sample value returns a
                    # different number of results. Checked before the ordinary present()/
                    # repair path below, which only reaches for text-matching once the
                    # recorded selector has already failed outright.
                    if act in ("click", "double_click") and st.get("field_label"):
                        step_val = _resolve_val(st, values)
                        if step_val:
                            is_dbl = act == "double_click"
                            found = _row_selector(page, frames, step_val) if is_dbl else (_text_selector(page, frames, step_val) or _exact_text_selector(page, frames, step_val))
                            if found:
                                use = {**st, "selector": found}
                                # A matched ROW's own centre is not safe to click blind - see
                                # _row_click_offset.
                                if is_dbl:
                                    use.update(_row_click_offset(page, frames, found, step_val))
                                sel = found
                                note = f" — matched the row/element holding {step_val!r}"
                    if act == "fill" and st.get("row_key"):
                        # Fill in the same row, for every line - see _row_fill_all. A row that
                        # cannot be found raises, and is reported like any failed step.
                        note = _row_fill_all(page, frames, st, _row_fill_pairs(st, values or {}))
                        log.append(f"{i + 1}. {act} ok — {note}")
                        i += 1
                        continue
                    if sel and act != "scroll":
                        # An optional step is for a screen that only shows up sometimes, so it
                        # gets a short look rather than the full wait — there is usually
                        # nothing to find, and 20s per run would be 20s wasted.
                        # a success check is never given the short look - see the run's copy
                        optional = bool(st.get("is_optional")) and not st.get("is_success_check")
                        wait = 3000 if optional else REPLAY_WAIT_MS
                        # 2. give the element real time to appear.
                        if optional and _absent_and_settled(page, sel, frames):
                            # An optional step that is not there is the ORDINARY case - the
                            # screen it covers simply did not come up. Skip it at once. It used
                            # to fall through the whole repair machinery first: search every
                            # frame, search by text, then hover the PREVIOUS step's element to
                            # re-open a menu. On this ERP that meant hovering the Save button,
                            # twice, on a page still posting back from the save - tens of
                            # seconds spent rescuing two steps that were never expected to be
                            # there.
                            log.append(f"{i + 1}. {act} skipped — optional, and "
                                       f"{(st.get('description') or sel)!r} is not on screen")
                            i += 1
                            continue
                        if not _present(page, sel, frames, timeout=wait):
                            # 3a. the SAME element, somewhere else on the page. This ERP loads
                            #     screen after screen into one window frame, so a control
                            #     recorded on the top page can be inside that frame on the next
                            #     run - the element is fine, only the chain to it changed. Only
                            #     reached after the recorded location has already failed, so a
                            #     normal run never pays for it.
                            moved = _elsewhere(page, sel, frames)
                            if moved is not None:
                                frames = moved
                                # `use` is what actually gets performed, and it carries its own
                                # frame chain. Updating only the local `frames` left the click
                                # aimed at the recorded chain, so the step still failed - just
                                # 8 seconds later, in the click rather than the wait.
                                use = {**st, "frames": moved}
                                where = "the top page" if not moved else " > ".join(moved)
                                note = f" — in {where}, not where it was recorded"
                            # 3b. still nothing — try the words instead. For a DOUBLE-CLICK the
                            #     row is what is wanted, never the link inside it: a grid row's
                            #     text is also its link's text, so the general text search
                            #     substituted an ICEGATE link for the job row and the run left
                            #     the ERP altogether.
                            alt = None
                            if moved is None and act == "double_click":
                                alt = _row_selector(page, frames,
                                                    st.get("description") or "")
                                if alt:
                                    note = (" — found by the reference in it, not by its "
                                            "position in the table")
                            if moved is None and not alt and act in ("click", "submit",
                                                                     "double_click"):
                                alt = _text_selector(page, frames, st.get("description") or "")
                            # 3c. the element is real but the MENU holding it has closed.
                            #     Hover whatever opened it and look again - see _reveal().
                            revealed = False
                            if (moved is None and not alt and i > 0
                                    and act in ("click", "submit", "double_click")):
                                revealed = _reveal(page, frames, steps[i - 1], sel)
                                if revealed:
                                    use = {**st, "_hover_opener": revealed}
                                    prev_desc = (steps[i - 1].get("description")
                                                 or steps[i - 1].get("selector") or "the step before")
                                    note = (" — its menu had closed; held it open by hovering "
                                            f"{prev_desc!r}")
                            if moved is None and not alt and not revealed:
                                if optional:
                                    log.append(
                                        f"{i + 1}. {act} skipped — optional, and "
                                        f"{(st.get('description') or sel)!r} is not on screen")
                                    i += 1
                                    continue
                                raise RuntimeError(
                                    f"{sel!r} never appeared after "
                                    f"{wait // 1000}s"
                                    + (f" (nor anything reading "
                                       f"{(st.get('description') or '')!r})"
                                       if st.get("description") else ""))
                            if alt:
                                use = {**st, "selector": alt}
                                note = (f" — found by its text "
                                        f"{(st.get('description') or '')!r}, the recorded "
                                        "position no longer matches")

                    # 4. do it.
                    val = _resolve_val(st, values or {})
                    if uploads:
                        use = dict(use, _uploads=uploads)
                    # Was the next step's element there BEFORE this click? See the note at 4b:
                    # chaining is for an element this click REVEALED, and that can only be told
                    # by looking first.
                    _peek = steps[i + 1] if (i + 1 < end and i + 1 < len(steps)) else None
                    _nxt_was_there = bool(
                        _peek and _peek.get("selector")
                        and _present(page, _peek["selector"], _peek.get("frames") or [],
                                     timeout=GLANCE_MS))
                    _perform_step(page, use, val)
                    _heal()

                    # 4b. A FLOAT MENU shuts itself a moment after it opens. If this click just
                    #     revealed the next step's target, press it NOW - before any settling.
                    #     That wait is what closed the Standard Documents list: the item was
                    #     there when the click landed and gone by the time anything looked for
                    #     it, so the run reported "never appeared after 20s" for something that
                    #     really had appeared. Only the very next recorded step, only when it is
                    #     a click, and only when it is on screen this instant - so nothing is
                    #     ever run early or out of order.
                    # Only when this span actually covers the next step. Pressing Next runs a
                    # single step, and running two would leave the cursor saying one - the
                    # operator's next press would fire the menu item a second time.
                    nxt = steps[i + 1] if (i + 1 < end and i + 1 < len(steps)) else None
                    if (act in ("click", "submit") and nxt and not _nxt_was_there
                            and (nxt.get("action") or "") in ("click", "submit")
                            and nxt.get("selector")
                            and _present(page, nxt["selector"], nxt.get("frames") or [],
                                         timeout=600)):
                        _perform_step(page, nxt, _resolve_val(nxt, values or {}))
                        _heal()
                        log.append(f"{i + 2}. {nxt.get('action')} ok — pressed straight after "
                                   f"step {i + 1}, before the menu could close")
                        # Advancing the cursor is what records it as done - _replay_span
                        # returns that, and the caller keeps it. Not every session type has a
                        # done-set to mark, so do not reach for one.
                        done = getattr(self, "_done_set", None)
                        if done is not None:
                            done.add(i + 1)
                        i += 1          # the outer loop advances past this one too

                    # 5. and wait for whatever it set off - in the step's own frame.
                    #
                    # Longer, when this step is the click right after an "upload" step: that
                    # click is what actually hands the attached file to the ERP, which can mean
                    # genuine server-side work - parsing and validating every sheet of a real
                    # Excel workbook - far past an ordinary postback's few hundred milliseconds.
                    # The usual 6s budget gave up while the import was still running, so the
                    # very next recorded step (almost always Save) fired before the ERP had
                    # actually finished with the file, and Save then did nothing - it reported
                    # "ok" because the click itself landed, not because anything was saved.
                    just_uploaded = i > 0 and (steps[i - 1].get("action") or "") == "upload"
                    _settle_postback(page, timeout=30000 if just_uploaded else 6000, frames=frames)

                    # 6. a typed value that did not STAY is worse than one that errored: the
                    #    log would say "ok" while the field sat empty, and every later step
                    #    would run against a form missing a value. Read it back, retry once,
                    #    then say so plainly. The value itself is never logged — it may be a
                    #    password.
                    if act == "fill" and val and not _value_present(page, use, val):
                        _perform_step(page, use, val)
                        _heal()
                        _settle(page)
                        if not _value_present(page, use, val):
                            raise RuntimeError(
                                f"typed into {use.get('selector')!r} but the value did not "
                                "stay — the field may be read-only, a lookup that rejected "
                                "it, or the page cleared it")
                        note += " (took two tries — the field cleared itself once)"

                    log.append(f"{i + 1}. {act} ok{note}")
                    i += 1
                    continue
                _settle(page)
                log.append(f"{i + 1}. {act} ok")
            except Exception as exc:  # noqa: BLE001
                log.append(f"{i + 1}. {act} FAILED: {str(exc)[:170]}")
                if not keep_going:
                    return i      # this step did NOT apply, so the cursor stays before it
                # "Keep going" is for DIAGNOSING a draft: push past the broken step so one
                # pass reveals every problem, instead of one replay per problem. Deliberately
                # NOT how a real job runs — there, a missing element means the flow has left
                # the rails and carrying on would file an empty entry.
                log.append(f"{i + 1}. skipped and carrying on (keep going is on)")
            i += 1
        return max(i, end)

    @staticmethod
    def _step_label(steps: list, idx: int) -> str:
        """Short human description of one step, for the recorder's status line."""
        steps = steps or []
        if idx < 0 or idx >= len(steps):
            return ""
        st = steps[idx] or {}
        bits = [str(st.get("action") or "?")]
        if st.get("field_label"):
            bits.append(f"[{st['field_label']}]")
        elif st.get("value"):
            bits.append(f"= {str(st['value'])[:30]}")
        if st.get("selector"):
            bits.append(str(st["selector"])[:40])
        return " ".join(bits)

    def _replay_result(self, steps: list, log: list) -> dict:
        total = len(steps or [])
        return {
            "log": log,
            "steps_run": len(log),
            "index": self._replay_idx,          # steps applied so far
            "total": total,
            "at_end": self._replay_idx >= total,
            "at_start": self._replay_idx <= 0,
            "done_label": self._step_label(steps, self._replay_idx - 1),
            "next_label": self._step_label(steps, self._replay_idx),
        }

    def replay(self, steps: list, values: dict | None = None,
               keep_going: bool = False, uploads: dict | None = None) -> dict:
        """AUTO — run the whole draft from the top, straight through."""
        steps = prefetch_ai(steps or [], values or {}, recording=True)

        def _do(p):
            log = _TimedLog()
            if not self._goto_start(p, log):
                return log
            self._replay_idx = self._replay_span(p, steps, values or {}, 0, len(steps or []),
                                                 log, uploads, keep_going)
            return log
        log = self.submit(_do, timeout=600)
        return self._replay_result(steps, log)

    def replay_next(self, steps: list, values: dict | None = None,
                    keep_going: bool = False, uploads: dict | None = None) -> dict:
        """MANUAL, forward — apply just the next recorded step."""
        total = len(steps or [])
        if self._replay_idx >= total:
            return self._replay_result(steps, ["already at the last recorded step"])
        # Only the ONE step about to run needs answering, so a manual walk never pays for
        # rules it has not reached.
        steps = list(steps or [])
        steps[self._replay_idx:self._replay_idx + 1] = prefetch_ai(
            steps[self._replay_idx:self._replay_idx + 1], values or {}, recording=True)

        def _do(p):
            log = _TimedLog()
            # Starting the walk: make sure step 1 runs on the start screen, wherever the
            # browser happens to have been left.
            if self._replay_idx == 0 and not self._goto_start(p, log):
                return log
            self._replay_idx = self._replay_span(
                p, steps, values or {}, self._replay_idx, self._replay_idx + 1, log,
                uploads, keep_going)
            return log
        log = self.submit(_do, timeout=300)
        return self._replay_result(steps, log)

    def replay_back(self, steps: list, values: dict | None = None,
                    uploads: dict | None = None) -> dict:
        """MANUAL, backward — step one back.

        A browser action cannot be undone: there is no way to un-type a value or un-click a
        button. So going back means starting over and re-running one step fewer, which lands
        on exactly the screen that preceded the step being undone.
        """
        if self._replay_idx <= 0:
            return self._replay_result(steps, ["already at the first step"])
        target = self._replay_idx - 1
        # Stepping back re-runs everything up to `target`, so those are the rules to answer.
        # Memoised, so pressing back repeatedly does not pay for them again.
        steps = list(steps or [])
        steps[:target] = prefetch_ai(steps[:target], values or {}, recording=True)

        def _do(p):
            log = _TimedLog([f"stepping back to step {target} — re-running from the start"])
            if not self._goto_start(p, log):
                return log
            self._replay_idx = self._replay_span(p, steps, values or {}, 0, target, log,
                                                 uploads)
            return log
        log = self.submit(_do, timeout=600)
        return self._replay_result(steps, log)

    def replay_to(self, steps: list, target_index: int, values: dict | None = None,
                 keep_going: bool = False, uploads: dict | None = None) -> dict:
        """AUTO, but stop at a chosen step instead of running to the end.

        Starts over from the top, same as replay() does, and runs only steps[0:target] -
        then waits there instead of continuing. Watching a run land exactly on the step
        that needs attention used to mean either pressing Next fifteen times past the
        ordinary ones in front of it, or running the whole draft straight past the point
        that actually matters and losing the screen it left on.
        """
        steps = prefetch_ai(steps or [], values or {}, recording=True)
        total = len(steps or [])
        target = max(0, min(int(target_index), total))

        def _do(p):
            log = _TimedLog()
            if not self._goto_start(p, log):
                return log
            self._replay_idx = self._replay_span(p, steps, values or {}, 0, target, log,
                                                 uploads, keep_going)
            return log
        log = self.submit(_do, timeout=600)
        return self._replay_result(steps, log)

    def replay_seek(self, steps: list, index: int) -> dict:
        """Move the cursor WITHOUT touching the browser.

        For repairing a draft mid-flight. The ERP has grown a screen that did not exist when
        the script was recorded, so replay stops there. The Super Admin does that one action
        by hand — the browser is now one step further along than the cursor thinks — and the
        new step is spliced into the draft at that position. Only the count needs to catch up;
        re-running anything would undo the very thing they just did.
        """
        total = len(steps or [])
        try:
            want = int(index)
        except (TypeError, ValueError):
            want = self._replay_idx
        self._replay_idx = max(0, min(want, total))
        return self._replay_result(steps, [f"replay position set to {self._replay_idx}"])

    def replay_reset(self, steps: list) -> dict:
        """Start the walk over: cursor back to zero AND the browser back on the first page,
        so the next Next runs step 1 against the screen it was recorded on."""
        def _do(p):
            log = _TimedLog(["replay position reset to the beginning"])
            self._goto_start(p, log)
            return log
        log = self.submit(_do, timeout=120)
        self._replay_idx = 0
        return self._replay_result(steps, log)

    def list_events(self) -> list[dict]:
        """Every clickable element on the page (+iframes) — for 'Capture events'."""
        return self.submit(lambda p: p.evaluate(_EVENTS_JS)) or []

    def click_selector(self, selector: str, frames: list | None) -> dict:
        """Click a captured element by its selector/frame chain (records an event)."""
        # A different gesture, so "the touch already pressed this" no longer applies.
        self._pressed = None
        def _do(p):
            try:
                _scoped(p, frames, selector).click(timeout=8000)
                # A person is waiting on this one, so do not sit through a networkidle that
                # this ERP will never reach. A navigation is still caught by domcontentloaded
                # above, which keeps the full timeout.
                _settle(p, network_wait=400)
                return {"ok": True}
            except Exception as exc:  # noqa: BLE001
                return {"ok": False, "error": str(exc)}
        return self.submit(_do)

    def double_click_selector(self, selector: str, frames: list | None) -> dict:
        """Double-click a known element in the live browser, so the Super Admin sees the same
        thing happen that playback will do."""
        # A different gesture, so "the touch already pressed this" no longer applies.
        self._pressed = None
        def _do(p):
            try:
                _scoped(p, frames, selector).first.dblclick(timeout=8000)
                _settle(p, network_wait=400)
                return {"ok": True}
            except Exception as exc:  # noqa: BLE001
                return {"ok": False, "error": str(exc)[:200]}
        return self.submit(_do)

    def autocomplete_pick(self, selector: str, frames: list | None, value: str) -> dict:
        """Commit a chosen dropdown option in the live browser, whatever kind of control it is.

        Returns the action that ACTUALLY worked so the recorder saves the right step type -
        a styled div backed by a <select> must be recorded as a select, or playback will try
        to type into an element that cannot be typed into and fail the same way.
        """
        def _do(p):
            scope = p
            for f in frames or []:
                scope = scope.frame_locator(f)
            loc = scope.locator(selector)
            try:
                applied, action = _set_choice(p, scope, loc, value)
            except Exception:  # noqa: BLE001
                applied, action = False, "autocomplete"
            p.wait_for_timeout(250)
            return {"applied": applied, "action": action}
        return self.submit(_do)

    def select_value(self, selector: str, frames: list | None, value: str) -> dict:
        """Apply an option to a <select> using its KNOWN selector (from the earlier
        inspect) rather than re-detecting by coordinate — robust and never leaves the
        native dropdown hanging open."""
        def _do(p):
            loc = _scoped(p, frames, selector)
            applied = _select_fuzzy(loc, value)
            try:
                p.keyboard.press("Escape")  # close any lingering native popup
            except Exception:  # noqa: BLE001
                pass
            p.wait_for_timeout(300)
            return {"applied": applied}
        return self.submit(_do)

    def select_at(self, x: float, y: float, value: str) -> dict | None:
        def _do(p):
            info = p.evaluate(_ELEMENT_JS, [x, y])
            applied = False
            if info and info.get("selector"):
                loc = _scoped(p, info.get("frames"), info["selector"])
                # The same matcher a job run uses (_select_fuzzy), so recording and running
                # pick the same option - "3" is "3 (3)" here too, not the first option holding 3.
                try:
                    applied = _select_fuzzy(loc, value)
                except Exception:  # noqa: BLE001
                    applied = False
            p.wait_for_timeout(300)
            if info is not None:
                info["applied"] = applied
            return info
        return self.submit(_do)

    # ---- stepped playback (Entry Browser: run one recorded step per "Next") ----
    # Real "components" (assigned elements) — everything that isn't a plain page load.
    _COMPONENT_ACTIONS = ("fill", "autocomplete", "select", "click", "submit", "ai_action")

    def load_steps(self, steps: list, values: dict, uploads: dict | None = None) -> None:
        """`uploads` was missing entirely, so an upload step in the step-by-step browser had
        no file to attach: the ERP's import popup opened on "No file chosen" and stayed open,
        and every step after it failed against a dimmer it could not get past. That was fixed
        for the streamed rerun and not here - the third copy of the same mistake."""
        self._steps = steps or []
        self._values = values or {}
        self._uploads = uploads or {}
        self._idx = 0
        self._done_components = 0
        self._pending_load = False
        self._last_blocked_idx = None
        self._done_set: set[int] = set()  # recorded-step indices already satisfied (by Next or by hand)
        # Every recorded step is one Next press. A click/submit can navigate, so it gets an
        # EXTRA "page load" press right after it — that load is its own visible step.
        self._total_components = len(self._steps) + sum(
            1 for s in self._steps if s.get("action") in ("click", "submit")
        )

    def _counters(self) -> dict:
        """Standard step counters returned by every stepped call."""
        steps = getattr(self, "_steps", [])
        total = getattr(self, "_total_components", 0)
        self._done_components = min(getattr(self, "_done_components", 0), total)
        return {
            "idx": self._done_components,
            "total": total,
            "done": self._idx >= len(steps) and not getattr(self, "_pending_load", False),
        }

    def _skip_done(self) -> None:
        """Advance the pointer past any recorded steps already satisfied by hand."""
        steps = getattr(self, "_steps", [])
        # ... and past any switched off in the script editor (eye closed - `disabled`).
        while self._idx < len(steps) and (self._idx in self._done_set
                                          or (steps[self._idx] or {}).get("disabled")):
            self._idx += 1

    def note_manual(self, selector: str | None = None) -> dict:
        """The operator entered a component by hand in the panel. Match it to the recorded
        step it belongs to (by selector) and mark ONLY that step done — so the rest of the
        recorded sequence is preserved, not overwritten. If it matches no recorded step it's
        an extra manual action and consumes nothing."""
        def _do(p):
            steps = getattr(self, "_steps", [])
            done = self._done_set
            match_j = None
            if selector:
                for j, s in enumerate(steps):
                    if j in done:
                        continue
                    if s.get("selector") and s.get("selector") == selector:
                        match_j = j
                        break
                if match_j is None:  # loose fallback (frame-scoped selectors can differ slightly)
                    for j, s in enumerate(steps):
                        if j in done:
                            continue
                        sel = s.get("selector") or ""
                        if sel and (sel in selector or selector in sel):
                            match_j = j
                            break
            if match_j is not None:
                done.add(match_j)
                self._done_components += 1
                if steps[match_j].get("action") in ("click", "submit"):
                    self._done_components += 1  # account for its virtual page-load slot
                self._skip_done()
            self._last_blocked_idx = None
            return {"ok": True, "status": "manual", "matched": match_j is not None}
        res = self.submit(_do, timeout=30)
        res.update(self._counters())
        res["screenshot"] = self.screenshot_b64()
        return res

    def run_next(self) -> dict:
        """Run ONE step per press. A component (fill / select / type-ahead / click / submit)
        is one press. After a click/submit the FOLLOWING press is a dedicated 'page load' step
        that waits for the whole page to finish loading before you move on. navigate / wait are
        their own steps too. If a component's element isn't on screen, it stops so the operator
        can add it by hand."""
        steps = getattr(self, "_steps", [])
        values = getattr(self, "_values", {})
        # The operator's step-through shares the browser thread with the screenshot poll too.
        steps = prefetch_ai(steps, values)

        def _do(p):
            ran: list[str] = []
            # A click/submit last press triggered a navigation — THIS press is the page load.
            if getattr(self, "_pending_load", False):
                _settle(p)
                # Give a genuinely slow/blank page more time to paint.
                try:
                    p.wait_for_load_state("load", timeout=8000)
                except Exception:  # noqa: BLE001
                    p.wait_for_timeout(600)
                self._pending_load = False
                self._done_components += 1
                return {"ok": True, "status": "loaded", "action": "page_load",
                        "description": "Page loaded", "ran": ran}
            # Skip any steps the operator already satisfied by hand — don't redo them.
            self._skip_done()
            if self._idx >= len(steps):
                return {"ok": True, "status": "complete", "ran": ran}

            step = steps[self._idx]
            action = step.get("action")
            if action == job_papers.ACTION:
                # One press: every such document of this job.
                todo, why = job_papers.copies(step, getattr(self, "_uploads", None), values)
                sub_log: list = []
                if todo:
                    n = self._replay_span(getattr(self, "_page", None) or p, todo, values, 0,
                                          len(todo), sub_log,
                                          uploads=getattr(self, "_uploads", None), _nested=True)
                    if n < len(todo):
                        return {"ok": False, "status": "error", "action": action,
                                "note": f"{why}; step {n + 1} failed: "
                                        + (str(sub_log[-1]) if sub_log else ""),
                                "ran": [str(x) for x in sub_log]}
                self._done_set.add(self._idx)
                self._idx += 1
                self._done_components += 1
                return {"ok": True, "status": "ok", "action": action, "description": why,
                        "ran": [str(x) for x in sub_log]}
            if action == repeat_steps.ACTION:
                # One press: every choice / row on the screen.
                items = repeat_steps.wait_found(
                    p, _scoped(p, step.get("frames") or [], step.get("selector")),
                    repeat_steps.seconds_to_wait(step))
                todo, why = repeat_steps.copies(step, items), repeat_steps.said(items)
                sub_log = []
                n = self._replay_span(getattr(self, "_page", None) or p, todo, values, 0, len(todo),
                                      sub_log, uploads=getattr(self, "_uploads", None),
                                      _nested=True) if todo else 0
                if n < len(todo) or not (items or step.get("is_optional")):
                    return {"ok": False, "status": "error", "action": action,
                            "note": f"{why}" + (f"; step {n + 1} failed: "
                                                + (str(sub_log[-1]) if sub_log else "") if todo else ""),
                            "ran": [str(x) for x in sub_log]}
                self._done_set.add(self._idx)
                self._idx += 1
                self._done_components += 1
                return {"ok": True, "status": "ok", "action": action, "description": why,
                        "ran": [str(x) for x in sub_log]}
            if action == "if_else":
                # One press: test the screen, run the chosen branch, move on to "continue at
                # step N" (or the next step).
                _settle(p)
                met, why = _if_condition_met(p, step, _resolve_val(step, values))
                branch = list((step.get("then_steps") if met else step.get("else_steps")) or [])
                goto = step.get("then_goto") if met else step.get("else_goto")
                sub_log: list = []
                if branch:
                    n = self._replay_span(getattr(self, "_page", None) or p, branch, values, 0,
                                          len(branch), sub_log,
                                          uploads=getattr(self, "_uploads", None), _nested=True)
                    if n < len(branch):
                        return {"ok": False, "status": "error", "action": "if_else",
                                "note": f"{why}; {'IF' if met else 'ELSE'} step {n + 1} failed: "
                                        + (str(sub_log[-1]) if sub_log else ""),
                                "ran": [str(x) for x in sub_log]}
                self._done_set.add(self._idx)
                self._idx = (int(goto) - 1) if goto and 1 <= int(goto) <= len(steps) else self._idx + 1
                self._done_components += 1
                return {"ok": True, "status": "ok", "action": "if_else",
                        "description": f"If: {why} - ran the {'IF' if met else 'ELSE'} steps"
                                       + (f", continuing at step {int(goto)}" if goto else ""),
                        "ran": [str(x) for x in sub_log]}
            # A navigate / wait is its own page-load step.
            if action == "navigate":
                p.goto(step.get("value") or p.url, wait_until="domcontentloaded", timeout=_page_load_timeout_ms())
                _settle(p)
                self._done_set.add(self._idx)
                self._idx += 1
                self._done_components += 1
                return {"ok": True, "status": "loaded", "action": "navigate",
                        "description": "Page loaded", "ran": ran}
            if action == "wait":
                p.wait_for_timeout(int(float(step.get("value") or 1) * 1000))
                self._done_set.add(self._idx)
                self._idx += 1
                self._done_components += 1
                return {"ok": True, "status": "loaded", "action": "wait",
                        "description": "Waited", "ran": ran}
            if action == "wait_full_load":
                budget_ms = int(float(step.get("timeout") or 15) * 1000)
                _settle(p, timeout=budget_ms, network_wait=min(budget_ms, 5000))
                _settle_postback(p, timeout=budget_ms)
                self._done_set.add(self._idx)
                self._idx += 1
                self._done_components += 1
                return {"ok": True, "status": "loaded", "action": "wait_full_load",
                        "description": "Waited for the page to finish loading", "ran": ran}
            # Scroll has no element, so it must be handled before the _present() check below —
            # otherwise it looks like a missing element and stalls the operator's run.
            if action == "scroll":
                dy = _scroll_dy(step)
                _do_scroll(p, dy)
                self._done_set.add(self._idx)
                self._idx += 1
                self._done_components += 1
                return {"ok": True, "status": "loaded", "action": "scroll",
                        "description": f"Scrolled {'down' if dy > 0 else 'up'}", "ran": ran}
            if action == "switch_tab":
                # The ERP opened the next screen in another tab. Follow it, or every step
                # after this one looks for elements on the screen we just left.
                want = int(float(step.get("value") or 0))
                want_url = step.get("description") or ""
                found = None
                for _ in range(20):
                    opens = [q for q in (self._ctx.pages if self._ctx else [])
                             if not q.is_closed()]
                    found = _find_tab(opens, want, want_url)
                    if found is not None:
                        break
                    p.wait_for_timeout(500)
                if found is None:
                    # Optional: the ERP only opens this tab sometimes. A branch login's
                    # location dialog is the case that matters - pressing its Submit is what
                    # makes the ERP open the home page in a second tab, and a user with one
                    # branch never sees the dialog, so the tab is never going to exist. Stay
                    # on the page we are on; the caller checks afterwards that the screen it
                    # wanted is really there (branch_sessions._probe_ok).
                    if step.get("is_optional"):
                        self._done_set.add(self._idx)
                        self._idx += 1
                        self._done_components += 1
                        return {"ok": True, "status": "skipped", "action": "switch_tab",
                                "note": f"tab {want + 1} never opened - optional, staying here",
                                "ran": ran}
                    return {"ok": False, "status": "error", "action": "switch_tab",
                            "note": f"tab {want + 1} never appeared", "ran": ran}
                self._page = found
                try:
                    found.bring_to_front()
                except Exception:  # noqa: BLE001
                    pass
                _settle(found)
                self._done_set.add(self._idx)
                self._idx += 1
                self._done_components += 1
                return {"ok": True, "status": "loaded", "action": "switch_tab",
                        "description": f"Moved to tab {want + 1}", "ran": ran}
            if action == "ai_action":
                self._done_set.add(self._idx)
                self._idx += 1
                self._done_components += 1
                return {"ok": True, "status": "skipped", "action": "ai_action",
                        "note": "AI step — use the auto rerun for AI takeover.", "ran": ran}
            if action == "dialog" and is_alert_rule(step):
                if self._ctx is not None:
                    add_dialog_rule(self._ctx, step, self._idx + 1)
                self._done_set.add(self._idx)
                self._idx += 1
                self._done_components += 1
                return {"ok": True, "status": "ok", "action": "dialog",
                        "description": "If this alert pops up it will be answered - skipped when it does not",
                        "ran": ran}
            if action == "dialog":
                # A native alert/confirm blocks the page until answered, and Playwright
                # dismisses by default - so a confirm-on-submit would silently CANCEL the
                # entry. Register the recorded answer before the click that triggers it.
                verb = _arm_dialog(p, step)
                self._done_set.add(self._idx)
                self._idx += 1
                self._done_components += 1
                return {"ok": True, "status": "ok", "action": "dialog",
                        "description": f"Will {verb} the next popup", "ran": ran}
            if action in ("wait_for", "wait_gone"):
                want_state = "visible" if action == "wait_for" else "hidden"
                try:
                    _one(_scoped(p, step.get("frames") or [], step.get("selector")))                         .wait_for(state=want_state, timeout=REPLAY_WAIT_MS)
                    note = f"{step.get('selector')!r} is now {want_state}"
                    okk = True
                except Exception:  # noqa: BLE001
                    note = (f"{step.get('selector')!r} did not become {want_state} in "
                            f"{REPLAY_WAIT_MS // 1000}s")
                    okk = False
                self._done_set.add(self._idx)
                self._idx += 1
                self._done_components += 1
                return {"ok": okk, "status": "ok" if okk else "warning", "action": action,
                        "description": note, "note": note, "ran": ran}
            if action in ("get_text", "assert_text", "download", "screenshot"):
                # These read the page rather than drive it. A real job run captures them;
                # stepping through by hand has nowhere to put the value, so move on - but say
                # so, rather than reporting a step that did nothing as done.
                self._done_set.add(self._idx)
                self._idx += 1
                self._done_components += 1
                return {"ok": True, "status": "skipped", "action": action,
                        "description": f"{action} is recorded for the automatic run",
                        "note": f"{action} only reads the screen - skipped in step-through",
                        "ran": ran}
            if action in CONTROL_ACTIONS:
                # Anything control-flow that reaches here is unhandled. Refuse loudly: a step
                # that silently does nothing is how eight dead actions went unnoticed.
                raise RuntimeError(
                    f"{action!r} has no handler in the step-through - report this")
            # One assigned element (component) = one Next. Do just this element's action.
            # Wait for the whole page to finish loading FIRST — the element can appear in
            # the DOM before the page is fully rendered; acting early causes the "shuttering".
            _settle(p)
            val = _resolve_val(step, values)
            desc = step.get("description") or step.get("field_label") or step.get("selector") or action
            if _present(p, step.get("selector"), step.get("frames") or [], timeout=8000):
                # If the recorded value field is present but DISABLED, the form has stopped
                # accepting input — usually because the record already exists → Duplicated.
                # force_enable steps excepted - see the same guard on the main playback
                # path: the flag means "this control is disabled by design, unlock it", and
                # stopping here denies it the only thing it does.
                if (action in ("fill", "autocomplete", "select", "manual_entry")
                        and not step.get("force_enable")
                        and _element_disabled(p, step.get("selector"), step.get("frames") or [])):
                    blk = _detect_block(p) or {
                        "outcome": "duplicate",
                        "reason": "The form is locked (fields disabled) — the record already exists.",
                    }
                    return {"ok": False, "status": "duplicated", "action": action, "description": desc,
                            "value": val, "outcome": blk["outcome"], "reason": blk["reason"],
                            "note": f"Duplicated — {blk['reason']}", "ran": ran}
                if action in ("click", "submit"):
                    _perform_step(p, dict(step, _uploads=self._uploads), val)
                    _settle(p)
                    _settle_postback(p, frames=step.get("frames") or [])
                    # A click/submit may navigate — the NEXT press becomes the page-load step.
                    self._pending_load = True
                    self._done_set.add(self._idx)
                    self._idx += 1
                    self._done_components += 1
                    return {"ok": True, "status": "ok", "action": action, "description": desc,
                            "value": val, "verified": True, "ran": ran}
                # Field entry. Enter the value, then verify it STAYS. Some ERP fields are
                # lookups that silently clear a value they don't recognise — so we re-enter up
                # to 3 times. If it still won't hold, the ERP doesn't have this value → error.
                already = _value_present(p, step, val)
                verified = already
                attempts = 0
                while not verified and attempts < 3:
                    _perform_step(p, dict(step, _uploads=self._uploads), val)
                    _settle(p)
                    # let any blur/lookup validation clear it, in the step's own frame
                    _settle_postback(p, frames=step.get("frames") or [])
                    attempts += 1
                    verified = _value_present(p, step, val)
                if not verified:
                    # Value won't stay after 3 tries → surface an error. Press Next again to skip.
                    if getattr(self, "_last_blocked_idx", None) == self._idx:
                        self._last_blocked_idx = None
                        self._done_set.add(self._idx)
                        self._idx += 1
                        self._done_components += 1
                        return {"ok": True, "status": "skipped", "action": action, "description": desc,
                                "value": val, "note": f"Skipped '{desc}' — value '{val}' isn't accepted.", "ran": ran}
                    self._last_blocked_idx = self._idx
                    return {"ok": False, "status": "error", "action": action, "description": desc,
                            "value": val, "attempts": attempts,
                            "note": f"'{desc}': the value '{val}' won't stay after {attempts} tries — the ERP doesn't have this value. Press Next again to skip.",
                            "reason": f"Field '{desc}' rejected value '{val}' (not found / invalid) after {attempts} attempts.",
                            "ran": ran}
                self._done_set.add(self._idx)
                self._idx += 1
                self._done_components += 1
                self._last_blocked_idx = None
                # Duplicate/blocked detection: if entering this value locked (nearly) the
                # whole form, the entry can't be submitted → Duplicated.
                blk = _detect_block(p)
                if blk:
                    return {"ok": False, "status": "duplicated", "action": action, "description": desc,
                            "value": val, "outcome": blk["outcome"], "reason": blk["reason"],
                            "note": f"Duplicated — {blk['reason']}", "ran": ran}
                return {"ok": True, "status": "ok", "action": action, "description": desc,
                        "value": val, "verified": verified, "already": already, "attempts": attempts, "ran": ran}
            # Element not on screen. First time: stop so the operator can add it by hand.
            # If they press Next AGAIN on the same step, skip it and move on (don't get stuck).
            if getattr(self, "_last_blocked_idx", None) == self._idx:
                self._last_blocked_idx = None
                self._done_set.add(self._idx)
                self._idx += 1
                self._done_components += 1
                if action in ("click", "submit"):
                    self._pending_load = True
                return {"ok": True, "status": "skipped", "action": action, "description": desc,
                        "note": "Element not found — skipped. Enter it by hand if it's needed.", "ran": ran}
            self._last_blocked_idx = self._idx
            return {"ok": False, "status": "blocked", "action": action, "description": desc,
                    "note": "This field/button isn't on the screen yet. Add it by hand on the right, then press Next again to skip.", "ran": ran}

        res = self.submit(_do, timeout=120)
        res.update(self._counters())
        res["screenshot"] = self.screenshot_b64()
        return res

    def close(self):
        try:
            self._q.put(None)
        except Exception:  # noqa: BLE001
            pass


# How long a recorder / step-through session may go untouched before it is closed for us.
# The screen polls for a screenshot continuously while it is open, so "untouched" really does
# mean nobody is there: the tab was closed, the network dropped, or the browser was quit.
IDLE_SESSION_SECONDS = 15 * 60


class SessionManager:
    """Live recorder sessions, each holding a real Chromium with a real ERP page in it.

    A session used to be closed ONLY by someone pressing Stop. Close the tab, lose the network,
    refresh the page - and the session stayed in this dict for the life of the process, with its
    browser still running and still rendering. Every abandoned recording left one behind. They
    accumulate, the box starts swapping, and then the damage lands somewhere else entirely: a
    browser under memory pressure stops answering, and a Playwright timeout is counted INSIDE
    the browser - so a call given four seconds was measured taking 475, and a job that looked
    healthy sat there until its budget ran out. There is already a comment further down saying a
    left-open Chromium pegged this server's CPU at 100% once.

    So sessions are now reaped on idle. Nothing else about them changes.
    """

    def __init__(self):
        self._sessions: dict[str, RecorderSession] = {}
        self._touched: dict[str, float] = {}
        self._lock = threading.Lock()
        self._sweeper: threading.Thread | None = None

    def start(self, url: str, login: dict | None = None, headless: bool | None = None,
              storage_state: dict | None = None) -> str:
        sid = uuid.uuid4().hex
        session = RecorderSession(url, login, headless=headless, storage_state=storage_state)
        with self._lock:
            self._sessions[sid] = session
            self._touched[sid] = _time.monotonic()
        self._ensure_sweeper()
        return sid

    def get(self, sid: str) -> RecorderSession | None:
        s = self._sessions.get(sid)
        if s is not None:
            # Every poll for a screenshot comes through here, so this is a true liveness signal.
            self._touched[sid] = _time.monotonic()
        return s

    def has(self, sid: str) -> bool:
        """Is this browser still open - without counting as a touch the way get() does."""
        return sid in self._sessions

    def stop(self, sid: str) -> None:
        with self._lock:
            s = self._sessions.pop(sid, None)
            self._touched.pop(sid, None)
        if s:
            s.close()

    def _ensure_sweeper(self) -> None:
        with self._lock:
            if self._sweeper is not None and self._sweeper.is_alive():
                return
            self._sweeper = threading.Thread(target=self._sweep, daemon=True,
                                             name="recorder-session-reaper")
            self._sweeper.start()

    def _sweep(self) -> None:
        while True:
            _time.sleep(60)
            cutoff = _time.monotonic() - IDLE_SESSION_SECONDS
            with self._lock:
                stale = [k for k, seen in self._touched.items() if seen < cutoff]
            for sid in stale:
                logger.warning(
                    "closing recorder session %s - nothing has touched it for %s minutes; "
                    "its browser was still running", sid, IDLE_SESSION_SECONDS // 60)
                try:
                    self.stop(sid)
                except Exception:  # noqa: BLE001 — a reaper must never die
                    logger.exception("could not close idle recorder session %s", sid)


manager = SessionManager()


# One step that never moves on. A step's own waits are ~20s, so this is well clear of anything
# legitimate; it exists for the screen that simply never arrives, where the run keeps repainting
# and looks busy while going nowhere.
STALL_SECONDS = 120


class PlaybackManager:
    """Runs an ERP replay in a background thread and streams its screenshots + log, so
    the Super Admin Entry Browser can watch a failed job's rerun live."""

    def __init__(self):
        self._sessions: dict[str, dict] = {}
        self._lock = threading.Lock()

    def start(self, url: str, login: dict | None, steps: list, values: dict,
              # Was 75s - less than half what a real run gets, so the Entry Browser killed a
              # perfectly healthy script minutes before the job runner would have. Watching a
              # run must not be harder than running it.
              time_budget: int = 300, stall_after: int = STALL_SECONDS,
              rows: dict | None = None, uploads: dict | None = None,
              downloads_dir=None, on_done=None, before=None,
              branch: dict | None = None, checkpoint_index: int | None = None) -> str:
        """`branch`: run on that branch's always-on login from after `checkpoint_index`, the way
        a queued job does (branch_sessions.play_on_branch) - no login of its own, so it cannot
        log out the jobs already running on that branch."""
        sid = uuid.uuid4().hex
        state = {"screenshot": None, "log": [], "done": False, "status": "running",
                 "result": None, "cancel": False, "total": len(steps or []), "debug": None}
        with self._lock:
            self._sessions[sid] = state

        def _progress(shot, log, debug=None):
            state["screenshot"] = shot
            state["log"] = log
            if debug is not None:
                state["debug"] = debug

        def _run():
            try:
                if before is not None:
                    # e.g. wait for a queued ERP run to close its browser before this one logs
                    # in (app/core/erp_priority.py) - on this thread, never the request's.
                    before(state)
                # Live rerun: headless + streamed, and fail FAST (short budget, fewer AI
                # retries) so a stuck run returns quickly instead of hanging.
                def _play(branch_session=None):
                    return play_steps(
                        url, None if branch_session is not None else login, steps, values,
                        progress=_progress, headless=True, time_budget=time_budget,
                        ai_attempts=2, cancel=lambda: state["cancel"], stall_after=stall_after,
                        # A replay without the job's files or its line-item rows is not a replay
                        # of that job: the upload step has nothing to attach and every product
                        # line gets the same value.
                        rows=rows, uploads=uploads, downloads_dir=downloads_dir,
                        checkpoint_index=checkpoint_index if branch_session is not None else None,
                        branch_session=branch_session,
                    )

                if branch is not None:
                    from app.core import branch_sessions

                    def _waiting(n):
                        # Shown on the Entry Browser while every slot of the branch is busy;
                        # None = a slot was taken and the entry is starting.
                        if n is None:
                            state["status"] = "running"
                            state["log"] = []
                            return
                        state["status"] = "waiting"
                        state["log"] = [
                            f"All {n} {branch['branch']} job slots are busy with running jobs. "
                            "This job starts as soon as one of them finishes - it goes first, "
                            "ahead of the queue."]

                    # Pressed by a person, so it goes first: the next freed slot is its.
                    res = branch_sessions.play_on_branch(branch, _play, priority=True,
                                                         on_wait=_waiting)
                else:
                    res = _play()
                state["result"] = {k: v for k, v in res.items() if k != "screenshot"}
                state["status"] = res.get("status", "ok")
                if res.get("screenshot"):
                    state["screenshot"] = res["screenshot"]
                state["log"] = res.get("log", state["log"])
            except Exception as exc:  # noqa: BLE001
                state["status"] = "error"
                state["result"] = {"status": "error", "error": str(exc)}
            finally:
                state["done"] = True
                # Tell the caller what happened, so the JOB can be written up. Without this the
                # Entry Browser drove a whole entry, watched it finish, and wrote nothing back:
                # a rerun could complete every step and render the ERP's checklist while the job
                # still read "failed" on the admin AND the operator screen, with no log and no
                # captured reference. In `finally`, because a run that ended badly is exactly
                # the one whose outcome must be recorded. Never allowed to break the run.
                if on_done is not None:
                    try:
                        on_done(state.get("result") or {"status": state.get("status")})
                    except Exception:  # noqa: BLE001
                        logger.exception("playback %s: could not record the outcome", sid)

        threading.Thread(target=_run, daemon=True, name=f"playback-{sid}").start()
        return sid

    def get(self, sid: str) -> dict | None:
        return self._sessions.get(sid)

    def stop(self, sid: str) -> bool:
        """Ask a running replay to stop. True if there was one to ask.

        Sets a flag the run checks BETWEEN steps rather than killing the thread: a browser
        torn down mid-action can leave the ERP with half a value typed into a field, and there
        is no way to tell afterwards which half went in. The run notices within one step,
        closes its own browser, and reports what it had done by then.
        """
        st = self._sessions.get(sid)
        if st is None or st.get("done"):
            return False
        st["cancel"] = True
        return True


playback_manager = PlaybackManager()


# The whole run's budget. This has to fit the SLOWEST honest script, not the average one:
# SOFTLINK(EXCEL) is thirty steps including an upload the ERP validates line by line and a Save
# that re-renders the page. A real run of it took 274 seconds and was killed at 180 having
# reached step 22 - so every attempt died on the clock and looked like a hang.
#
# A total that a healthy run cannot meet is not a safety net, it is a guaranteed failure. The
# thing that should stop a run is STALL_SECONDS - one step making no progress - because that
# is what "stuck" actually means. This is only the last resort behind it.
MAX_RUN_SECONDS = 600



# A checkpoint session is only worth reusing while the ERP still considers it logged in.
# Past this age we replay the login instead of jumping in with a cookie the ERP has expired.
CHECKPOINT_MAX_AGE = 1800  # 30 minutes


def load_checkpoint_session(path) -> tuple[dict | None, str | None]:
    """Read a saved checkpoint session: (playwright storage_state, url it was reached on).

    Returns (None, None) when there is nothing usable - no file, unreadable, or too old.
    Never raises: a bad session file must only cost us a login replay, not the run.
    """
    import json
    import pathlib
    import time as _t

    if not path:
        return None, None
    try:
        fp = pathlib.Path(path)
        if not fp.exists():
            return None, None
        blob = json.loads(fp.read_text(encoding="utf-8"))
        age = _t.time() - float(blob.get("saved_at") or 0)
        if age > CHECKPOINT_MAX_AGE:
            logger.info("checkpoint session is %.0fs old (> %ss) - ignoring it", age, CHECKPOINT_MAX_AGE)
            return None, None
        return blob.get("state") or None, blob.get("url") or None
    except Exception:  # noqa: BLE001
        logger.exception("could not read the checkpoint session at %s", path)
        return None, None


def save_checkpoint_session(path, ctx, url: str) -> bool:
    """Store the logged-in session reached at the checkpoint, plus the URL it was reached on.

    Cookies alone are not enough to resume: landing on the login URL with a live cookie
    usually redirects to a dashboard, not the entry screen the checkpoint was standing on.
    """
    import json
    import pathlib
    import time as _t

    if not path:
        return False
    try:
        from app.core.erp_session import atomic_write

        # Rename into place rather than truncate-then-write. Another job may be reading this
        # exact file right now to skip its own login (app/core/erp_session.py), and the window
        # between truncate and write hands it half a JSON document - which costs that job the
        # redundant ERP login the shared session exists to avoid.
        atomic_write(
            pathlib.Path(path),
            json.dumps({"saved_at": _t.time(), "url": url, "state": ctx.storage_state()}),
        )
        return True
    except Exception:  # noqa: BLE001
        logger.exception("could not save the checkpoint session to %s", path)
        return False


def discard_checkpoint_session(path) -> None:
    """Throw the saved session away - it no longer gets us to the entry screen."""
    import pathlib

    try:
        if path:
            pathlib.Path(path).unlink(missing_ok=True)
    except Exception:  # noqa: BLE001
        pass


import time as _time  # noqa: E402  (module-level: _TimedLog stamps outside play_steps)


class _TimedLog(list):
    """The run's log, with each step's own duration written onto its line.

    A log line says WHAT happened but not how long it took, so a script that walks through by
    hand in 44 seconds and burns 600 in production reads exactly the same way:

        step 20 upload ok
        step 21 click ok
        step 22 click ok
        ABORTED: stuck too long (> 600s)

    Four lines, no way to tell which of them ate nine minutes - the slow step has to be caught
    live, and a run that is already over cannot be. Every `step N ...` line now carries its own
    seconds, so the slow one names itself afterwards, from the log the operator already has.

    It is a plain list everywhere else: it serialises to JSON, extends and slices as before.
    """

    def __init__(self, *a):
        super().__init__(*a)
        self._at: int | None = None
        self._since = _time.monotonic()

    def step_begins(self, idx: int) -> None:
        """The run has moved onto step `idx`. Restarting on the SAME index is ignored, so a
        step that loops round to retry is timed from its first attempt, not its last."""
        if idx != self._at:
            self._at, self._since = idx, _time.monotonic()

    def append(self, line) -> None:  # noqa: D102
        text = str(line)
        if text.startswith("step ") or (text[:1].isdigit() and ". " in text[:5]):
            text = f"{text}  [{_time.monotonic() - self._since:.1f}s]"
        super().append(text)


def _safe_wait(page, ms: int) -> None:
    """The "let the operator watch the final screen before it closes" pause, after every
    recorded step has already run. Several real ERPs (SOFTLINK among them) close or navigate
    their own tab the instant a submission finishes - nothing is wrong, the entry already
    went through, but a plain page.wait_for_timeout() on a page/browser the SITE ITSELF just
    closed raises ("Target page, context or browser has been closed"). That used to escape
    uncaught all the way to play_steps' own outer except, which reports a flat hard "error" -
    discarding a run that had already reached the real finish line, screenshot and all,
    moments earlier. This is purely a courtesy delay; nothing downstream depends on it."""
    try:
        page.wait_for_timeout(ms)
    except Exception:  # noqa: BLE001
        pass


ELEMENT_ACTION_TYPES = ("click", "submit", "fill", "select", "autocomplete")


def _last_action_done(
    steps: list[dict], executed: set[int], success_checkpoint: int | None,
) -> tuple[bool, list[int]]:
    """Whether every element-bound step that actually COUNTS ran - the final piece of deciding
    a run's success/failure. A step recorded AFTER the success screenshot was actually captured
    (`success_checkpoint`, the screenshot step's own index, or None if none was ever reached) is
    the Super Admin's own "look at this to double-check" procedure, not part of getting the
    entry done - the job IS the real ERP entry, already submitted, by the time that picture
    exists. Only element steps UP TO that checkpoint are counted; one failing afterward
    (switching back to a list tab, a stray click) must never turn an already-successful run
    into a reported failure. Returns (last_action_done, the counted-but-unfinished indices)."""
    counted_steps = steps if success_checkpoint is None else steps[: success_checkpoint + 1]
    # A step switched off in the script (eye closed) never runs by design - counting it made
    # every run with switched-off steps "not done" (MAA/AI/34278/26-27: "58 of 99 steps done").
    element_idx = [k for k, s in enumerate(counted_steps)
                   if s.get("action") in ELEMENT_ACTION_TYPES and not s.get("disabled")]
    unfinished = [k for k in element_idx if k not in executed]
    last_action_done = (not element_idx) or (element_idx[-1] in executed)
    return last_action_done, unfinished


def _safe_close(ctx, browser) -> None:
    """Same reasoning as _safe_wait - closing a context/browser the ERP's own site (or the
    pause above) already tore down must never be the thing that turns an otherwise-successful
    run into a reported failure."""
    try:
        ctx.close()
    except Exception:  # noqa: BLE001
        pass
    try:
        browser.close()
    except Exception:  # noqa: BLE001
        pass


def play_steps(*args, **kwargs) -> dict:
    """Replay a saved step sequence - see _play_steps for everything it does.

    This wrapper adds one thing to whatever comes back: `unscripted_alerts`, every native alert
    the ERP raised that no step of the script covered, with the button that was pressed and the
    step it fired during. persist_run_outcome writes each one back into the script as an
    "if this alert comes" step, so a Super Admin can choose its button from then on.
    """
    alerts: list[dict] = []
    res = _play_steps(*args, _unscripted_alerts=alerts, **kwargs)
    if isinstance(res, dict) and alerts:
        res["unscripted_alerts"] = alerts
    return res


def _play_steps(
    url: str,
    login: dict | None,
    steps: list[dict],
    values: dict[str, str],
    progress=None,
    headless: bool | None = None,
    time_budget: int = MAX_RUN_SECONDS,
    ai_attempts: int = 4,
    rows: dict[str, list[str]] | None = None,
    downloads_dir=None,   # pathlib.Path — where captured documents are saved
    uploads: dict | None = None,   # {document name: path on disk} for upload steps
    checkpoint_index: int | None = None,  # step index marked "checkpoint" during recording
    session_file=None,    # pathlib.Path — where this script's checkpoint session is kept
    job_gate=None,        # JobGate — park at the checkpoint and wait for a job (see parked.py)
    cancel=None,          # callable() -> True when somebody has pressed Stop
    stall_after: int = STALL_SECONDS,   # give up on ONE step that never moves on
    branch_session: dict | None = None,  # {"state", "url"} of a live branch login - see below
    ai_scope: str = "marked",   # "all": AI may take over anywhere (Auto ERP jobs) - see below
    # False for a job action (job_actions.py): the job already has its ENTRY's end screenshot
    # in downloads_dir, and this run must not overwrite it.
    keep_end_screenshot: bool = True,
    _unscripted_alerts: list | None = None,   # filled by play_steps' own wrapper - see there
) -> dict:
    """Replay a saved step sequence. `values` maps field_label -> value; a step's value
    may be a literal or a [[field_label]] placeholder resolved from values. Returns status
    'ok' when the final ERP action ran, else 'failed'. `progress(screenshot_b64, log)` is
    called as the run proceeds (for the live Entry Browser). `headless` overrides the
    global setting (the Entry Browser streams screenshots, so it runs headless).

    `ai_scope` - where the AI may take over when a recorded step's element is not on screen
    (2026-11-26, 4S: the AI had grown too eager on ordinary jobs):
      * "all"    - anywhere, top to bottom. Auto ERP Submission jobs only (nobody is watching
                   them, so the AI is the only thing that can get past a surprise).
      * "marked" - only on steps the Super Admin marked with the brain (step["ai_zone"]) in the
                   ERP script recorder. Everywhere else the step is simply skipped, as before
                   the AI existed. Every manual job, the Entry Browser and test plays.
    An explicit "AI action" step always runs - somebody put it there on purpose."""
    import time as _time

    from playwright.sync_api import sync_playwright

    # A checkpoint index recorded before the steps were edited can now point past the end.
    # Treat that as no checkpoint rather than skipping the whole script.
    if checkpoint_index is not None and not (0 <= checkpoint_index < len(steps)):
        logger.warning('checkpoint_index %s is outside the %s recorded steps - ignoring it', checkpoint_index, len(steps))
        checkpoint_index = None

    log = _TimedLog()

    def page_url_safe() -> str:
        try:
            return _page_for_url[0].url if _page_for_url else ""
        except Exception:  # noqa: BLE001
            return ""

    _page_for_url: list = []
    start = _time.monotonic()
    executed: set[int] = set()  # indices of steps that actually ran
    # Optional steps skipped because their element was not on screen at the time. A success
    # check that reads empty looks back at these: the ERP's "Job saved successfully" Ok box is
    # optional, and under load it can come up AFTER the short look - the job-number box then
    # stays empty until somebody presses it (SOFTLINK Ex-Bond BOE 9904683, 19 Dec 2026).
    skipped_optional: set[int] = set()
    # Steps that genuinely FAILED, as opposed to being legitimately skipped. Until now a step
    # could raise, get logged as FAILED, and the run would still report "ok" as long as the
    # final Submit went through - so a job completed with a blank date, an unattached document
    # or a missing captured value, and nobody was told. Optional steps never land here.
    hard_failures: list[str] = []
    # A screenshot step, if the script has one. Whatever it captures is what the operator sees
    stopped = False
    # Which step we have been sitting on, and since when - see the stall check in the loop.
    _stall_step: int | None = None
    _stall_since = _time.monotonic()

    # afterwards, in preference to whatever screen the run happened to finish on.
    success_shot: dict[str, str] = {}

    def diagnose(page, step: dict, idx: int) -> dict:
        """What the run is looking at, and what it is waiting for. Never raises.

        A run that sits on a step tells you nothing from the outside: the screenshot shows a
        page, and the log shows the last step that WORKED. Whether the element is missing, or
        present but invisible, or present and covered by a dialog, or the page simply has not
        finished loading - all four look identical from a screenshot, and each needs a
        different fix. This says which.
        """
        out: dict = {"step": idx + 1, "of": len(steps), "action": step.get("action"),
                     "recorded": {"selector": step.get("selector"),
                                  "description": step.get("description"),
                                  "frames": step.get("frames") or [],
                                  "optional": bool(step.get("is_optional")),
                                  "click_fx": step.get("click_fx"),
                                  "click_fy": step.get("click_fy")}}
        try:
            out["page"] = {
                "url": page.url,
                "ready_state": page.evaluate("() => document.readyState"),
                # An ASP.NET screen can be interactive and still be mid-postback; the flag is
                # the only honest answer to "has the ERP finished?"
                "posting_back": bool(page.evaluate(_POSTBACK_BUSY_JS)),
            }
        except Exception as exc:  # noqa: BLE001
            out["page"] = {"error": str(exc)[:120]}
        sel = step.get("selector")
        if sel:
            try:
                loc = _scoped(page, step.get("frames") or [], sel)
                n = loc.count()
                vis = None
                for k in range(min(n, 10)):
                    if loc.nth(k).is_visible():
                        vis = k
                        break
                out["element"] = {
                    "matches": n,
                    "visible": vis is not None,
                    "which_is_visible": vis,
                    # the thing lying on top, if any - a dimmer is why a visible button
                    # cannot be clicked
                    "covered_by": _blocker(page, loc.nth(vis)) if vis is not None else None,
                }
            except Exception as exc:  # noqa: BLE001
                out["element"] = {"error": str(exc)[:120]}
        return out

    def emit(page, step: dict | None = None, idx: int | None = None) -> None:
        if not progress:
            return
        try:
            shot = base64.b64encode(page.screenshot(type="png", full_page=False)).decode()
        except Exception:  # noqa: BLE001
            return
        dbg = diagnose(page, step, idx) if step is not None and idx is not None else None
        try:
            progress(shot, list(log), dbg)
        except TypeError:
            # a caller written before the diagnostic existed
            try:
                progress(shot, list(log))
            except Exception:  # noqa: BLE001
                pass
        except Exception:  # noqa: BLE001
            pass

    def resolve(v: str | None) -> str:
        """Turn [[label]] into a real value: job data first, then anything PICKED this run.

        A value read out of the ERP is often needed again a few steps later in the SAME ERP —
        copy the reference it just generated into another screen's search box. So a picked
        label behaves exactly like a job data field for every step after it, and the recorder
        offers those labels alongside the template fields.
        """
        if not v:
            return ""
        if v.startswith("[[") and v.endswith("]]"):
            name = v[2:-2]
            if name in values:
                return values[name]
            item = (captured or {}).get(name)
            if isinstance(item, dict):
                return item.get("value") or ""
            return item or ""
        return v

    # This run's claim on the script's shared ERP login (app/core/erp_session.py). Taken at
    # the checkpoint resume below, released in the `finally` at the end whatever happens.
    lease = None
    try:
        sweep_stale_browser_tmp()  # reclaim dirs orphaned by killed runs
        with sync_playwright() as pw:
            from app.core.config import get_settings

            hl = headless if headless is not None else get_settings().browser_headless
            browser = pw.chromium.launch(headless=hl, args=list(BROWSER_ARGS))
            # A script with a checkpoint may already have a logged-in session saved from its
            # last run. Reuse it and skip straight past the login/setup steps. No checkpoint
            # (or no saved session) => this is all None and the run behaves exactly as before.
            sess_state, sess_url = (None, None)
            if branch_session is not None:
                # An always-on BRANCH login (app/core/branch_sessions.py) kept by its own
                # keeper. Start on it after the checkpoint and never log in here: a login
                # from this run would log the branch's user out of every other job on it.
                sess_state, sess_url = branch_session.get("state"), branch_session.get("url")
            elif checkpoint_index is not None:
                # Not a plain read of the file. With erp_script_workers > 1 several jobs start
                # together; the one that finds no session logs in while the others WAIT for
                # it, instead of every job opening its own login against the same ERP account
                # - which is how SOFTLINK gets asked to kill a session a job is still using.
                from app.core import erp_session

                lease = erp_session.acquire(session_file)
                sess_state, sess_url = lease.state, lease.url
            ctx = browser.new_context(
                viewport=VIEWPORT, user_agent=_UA, ignore_https_errors=True,
                storage_state=sess_state or None,
                # Without this Playwright cancels every download, so a "pick a document"
                # step could never receive the file the ERP generated.
                accept_downloads=True,
                # Twice the pixels, for the success screenshot. That picture is what an
                # operator checks the entry against, and at 1x a bill of entry's small print
                # and figures are a guess. Set on the JOB context only - the recorder streams
                # a screenshot every second and does not need double the bytes.
                device_scale_factor=2,
            )
            page = ctx.new_page()

            # Answer popups from the FIRST moment, on every tab. Playwright dismisses a dialog
            # nobody handles, and a recorded `dialog` step sits AFTER the click that causes the
            # popup - because that is the order a person sees it happen. So on a real run the
            # answer was armed one step too late and the popup had already been dismissed:
            # "you are logged in from another portal, kill the other session?" got a silent No,
            # and the login stopped there. This listener consults the armed answer at the
            # moment the popup appears and accepts when nothing has been armed yet, which is
            # what a person clicking through would do and what the recorder already did -
            # except for an un-armed dialog that is itself asking to close/discard something
            # (see _DESTRUCTIVE_DIALOG_WORDS), which defaults to dismiss instead.
            # Set the moment a destructive-sounding dialog (see _DESTRUCTIVE_DIALOG_WORDS) gets
            # dismissed - "close the form?" right after a Save the ERP actually rejected is the
            # live case this was built for. The natural recovery a person reaches for here is
            # not to go hunting the screen for something new to click - it is to press Save
            # again, now that the interrupting popup is out of the way. The main loop consumes
            # this flag once, before it falls back to the generic AI screen-reading guesswork.
            dismissed_destructive: dict = {"flag": False}

            # Set by _answer_dialog the moment the ERP says the entry has no data in it. The
            # dialog still gets answered - a browser dialog left unanswered hangs the page -
            # but the run is failed afterwards instead of being allowed to report success.
            empty_entry: dict = {"text": None}

            # A "close the form?" popup firing right after a double_click is not the same
            # question as one firing after a Save - a double_click in this replay engine only
            # ever means "pick this row from a list-picker popup" (see the field_label/val
            # row-matching in the main loop below), and the picker asking to confirm closing
            # itself immediately after a row was picked IS that pick completing, not a warning
            # about losing work. Found live on JOB-BCE250: the default dismiss (built for the
            # Save case) left an Organization picker stuck open, and the AI's own recovery
            # clicks then wandered onto an unrelated "New Organization" screen instead of the
            # one the script expected next. Set the moment a double_click actually runs;
            # overwritten by whatever action runs after it.
            last_action_was_double_click: dict = {"flag": False}
            # Which step (0-based) the run is on, so an alert nobody scripted can be written
            # back into the script right where it fired - see _answer_dialog below.
            _current_step: dict = {"i": 0}

            # "If this alert comes" steps cover every tab, from the first moment.
            n_rules = set_dialog_rules(ctx, steps)
            if n_rules:
                log.append(f"{n_rules} 'if this alert comes' step(s) ready")

            def _answer_dialog(d):
                d_page = getattr(d, "page", None)
                # Noted BEFORE the dialog is answered, and regardless of any "if this alert
                # comes" rule: a recorded answer decides which BUTTON to press, never whether
                # the run succeeded. The ERP is telling us the entry is empty.
                fatal = _empty_entry_alert(d.message)
                if fatal and empty_entry["text"] is None:
                    empty_entry["text"] = fatal
                rule = matching_dialog_rule(d_page, d.message)
                accept, reply = _dialog_answer(d_page, d.message,
                                               assume_pick_confirm=last_action_was_double_click["flag"])
                if rule is None:
                    # Not covered by an "if this alert comes" step. Answered by the default as
                    # always - but remembered, so it can be written into the script and a
                    # person can choose its button from then on. An ordinary armed dialog step
                    # whose own wording matches counts as covered, not as unscripted.
                    try:
                        cell = _DIALOG_ANSWERS.get(d_page) if d_page is not None else None
                    except TypeError:
                        cell = None
                    armed_text = (cell[2] if cell and len(cell) > 2 else "") or ""
                    covered = bool(cell) and alert_text_matches(armed_text, d.message)
                    if not covered and _unscripted_alerts is not None:
                        msg = (d.message or "").strip()[:400]
                        if not any(alert_text_matches(a["message"], msg) for a in _unscripted_alerts):
                            _unscripted_alerts.append({
                                "type": d.type, "message": msg,
                                "answer": "accept" if accept else "dismiss",
                                "during_step": _current_step["i"],
                            })
                # A Cancel the script itself chose is not the "close the form?" safety dismiss
                # the save-again recovery is built for - leave that flag alone for it.
                if not accept and rule is None:
                    dismissed_destructive["flag"] = True
                # Unlike the recorder's own _remember_dialog, this one used to answer the
                # popup and say nothing about it - so "Quotation is mandatory for job", the
                # ERP's own validation message, was accepted and thrown away with no trace.
                # The run then failed a few steps later for a reason that made no sense on
                # its own, because the one line that explained it never made it into the
                # log a failed run's summary is built from (see persist_run_outcome). A
                # dialog that fires but was never recorded as a `dialog` step is exactly the
                # case worth logging loudest - it means the ERP asked something the script
                # was not written to expect.
                try:
                    log.append(
                        f"ALERT: the ERP raised a {d.type} - {(d.message or '').strip()[:300]!r} "
                        f"- {'accepted' if accept else 'dismissed'}"
                        + (f" (as alert step {rule['step_no']} says)" if rule is not None else "")
                    )
                except Exception:  # noqa: BLE001
                    pass
                try:
                    d.accept(reply) if accept else d.dismiss()
                except Exception:  # noqa: BLE001
                    try:
                        d.dismiss()
                    except Exception:  # noqa: BLE001
                        pass

            ctx.on("dialog", _answer_dialog)

            # A DEAD BROWSER must end the run, not be walked through step by step.
            # When Chromium dies its timeouts die with it: they are counted inside the browser,
            # so a wait_for given four seconds was measured blocking for 475. The run cannot be
            # rescued from inside such a call - but it must not go on to the next step and the
            # next, burning the whole budget on a page that no longer exists and finishing with
            # a log full of "ok". These say plainly what happened, and the loop checks them.
            dead: dict = {"why": None}

            def _mark_dead(why):
                def _on(*_a):
                    if not dead["why"]:
                        dead["why"] = why
                return _on

            page.on("crash", _mark_dead("the browser page crashed"))
            browser.on("disconnected", _mark_dead("the browser closed unexpectedly"))
            # Tabs opened later by the ERP need watching too - the entry screen is one.
            ctx.on("page", lambda q: q.on("crash", _mark_dead("a browser tab crashed")))
            from app.core.llm import ai_choose_action, ai_classify_outcome, resolve_ai_value

            def check_blocked(done: dict) -> dict | None:
                """ASP.NET-style validation messages (and modal popups like SOFTLINK's own
                "Invalid Data Found" dialog) first, generic AI duplicate/blocked guessing second.

                A WebForms validator - or a rejected-import popup - writes its complaint into
                the page rather than raising a browser dialog, so without this a run carries on
                past a field the ERP just rejected and only fails later, somewhere confusing.
                Checked BEFORE the generic AI guess on purpose: a concrete message naming the
                actual problem is always more useful - and more trustworthy - to show an
                operator than an AI's guess that the record is a duplicate."""
                errs = _validation_errors(page)
                if errs:
                    return {"outcome": "validation",
                            "reason": "The ERP didn't accept this entry: " + "; ".join(errs[:3])
                                      + ". Fix that, then press Retry."}
                # `locks_ok` on the step: this button closes the boxes itself (Update on a list of
                # lines), so locked boxes after it are the normal screen, not a refused entry.
                return None if done.get("locks_ok") else _detect_block(page)

            _ai_takeover_count: dict = {"n": 0}
            press_mark: dict = {"step": None, "log": 0}  # the last `press_again` button pressed

            def ai_takeover(goal_text: str) -> str:
                """AI reads the current page's clickable elements and clicks the one that
                best moves the flow toward `goal_text`. Returns a log line.

                Photographs the screen it decided FROM, not just the outcome - the existing
                final failure screenshot only ever shows where a run gave up, never what the
                AI was actually looking at the moment it guessed wrong. Found live on
                JOB-BCE250: the AI clicked "Save & Close" twice on what turned out to be an
                empty organization sub-form the recorded script never expected, and there was
                no way to tell from the text log alone what that screen really was."""
                _ai_takeover_count["n"] += 1
                if downloads_dir:
                    try:
                        shot_dir = pathlib.Path(downloads_dir)
                        shot_dir.mkdir(parents=True, exist_ok=True)
                        png = shot_dir / f"ai-takeover-{_ai_takeover_count['n']}.png"
                        png.write_bytes(page.screenshot(type="png", full_page=False))
                        log.append(f"        (what AI saw: {png.name})")
                    except Exception:  # noqa: BLE001 — never fail a run over a picture
                        logger.exception("could not photograph the screen before an AI takeover")
                try:
                    els = page.evaluate(_EVENTS_JS) or []
                except Exception:  # noqa: BLE001
                    els = []
                choice = ai_choose_action(goal_text, els, values)
                idx = choice.get("index")
                if idx is not None and 0 <= idx < len(els):
                    el = els[idx]
                    try:
                        # _click_through, not a bare .click() - this exact spot used to be
                        # the one drift _perform_step's own docstring warns about: an
                        # AI-picked element could hit the identical stale-overlay leftover a
                        # recorded click can, and this path had none of that tolerance.
                        _click_through(page, _one(_scoped(page, el.get("frames"), el["selector"])),
                                        el.get("selector"))
                        _settle(page)
                        return f'AI clicked "{(el.get("text") or el.get("selector") or "")[:40]}" ({choice.get("reason", "")})'
                    except Exception as exc:  # noqa: BLE001
                        return f"AI picked an element but the click failed: {exc}"
                return f"AI found nothing to click ({choice.get('reason', '')})"

            page.goto(sess_url or url, wait_until="domcontentloaded", timeout=_page_load_timeout_ms())
            _settle(page)
            emit(page)
            _page_for_url.append(page)
            resumed = bool(sess_state)
            if resumed:
                log.append(f"resumed the saved checkpoint session at {sess_url}")

            def present(sel_, frames_, timeout=3000) -> bool:
                """Is the recorded element visible on the current screen right now?"""
                if not sel_:
                    return False
                try:
                    _scoped(page, frames_, sel_).first.wait_for(state="visible", timeout=timeout)
                    return True
                except Exception:  # noqa: BLE001
                    return False

            def _heal_page() -> None:
                """The ERP itself closing the tab this run is driving - a popup form that
                finishes and hands focus back to the tab that opened it is a common pattern -
                used to leave `page` pointing at a dead Playwright object for every step after
                that, each failing the same way, on a run with no recorded switch_tab to say
                this was coming (the ERP does it on its own). switch_tab already follows
                FORWARD onto a tab the ERP just opened; this is the same idea for the reverse
                direction. Called both before a step (catching staleness left over from an
                earlier one) and right after perform() returns (catching a closure the step
                just performed caused itself - _settle() right after perform() hit exactly
                this, live, on a double-click whose ERP popup was its own tab)."""
                nonlocal page
                if page is not None and page.is_closed():
                    opens = [q for q in (ctx.pages or []) if not q.is_closed()]
                    if opens:
                        page = opens[-1]

            def _press_late_popups(at: int) -> None:
                """Press an optional click skipped in the last few steps before `at` whose
                element is on screen now - a pop-up that came up after its short look."""
                for j in sorted(skipped_optional):
                    if not (at - 6 <= j < at):
                        continue
                    prev = steps[j]
                    psel = prev.get("selector")
                    if prev.get("action") not in ("click", "submit") or not psel:
                        continue
                    if not present(psel, prev.get("frames") or [], timeout=300):
                        continue
                    try:
                        _perform_step(page, dict(prev, _uploads=uploads), "")
                        skipped_optional.discard(j)
                        log.append(f"step {j + 1} {prev.get('action')} done late - "
                                   f"{(prev.get('description') or psel)!r} came up after its "
                                   f"short look; pressed while waiting for step {at + 1}")
                        _settle(page)
                    except Exception as exc:  # noqa: BLE001
                        log.append(f"step {j + 1} late press failed: {exc}"[:200])

            def _number_there(step) -> bool:
                if not present(step.get("selector"), step.get("frames") or [], timeout=300):
                    return False
                try:
                    got = _read_text(_one(_scoped(page, step.get("frames") or [], step.get("selector"))),
                                     step.get("capture_kind"))
                except Exception:  # noqa: BLE001
                    return False
                return any(c.isdigit() for c in got or "")

            def _press_again(at: int) -> None:
                """The button marked `press_again` (Save) was pressed, and the ERP did nothing: no
                message, no "saved" box, no job number. Pressed again, twice at most, instead of
                leaving the save to Save & Close, which closes the page before the number can be read
                (SOFTLINK Ex-Bond, 28 and 30 Dec 2026).

                Never when the ERP answered the press in any way - it is saving, or it has refused."""
                j, since = press_mark["step"], press_mark["log"]
                if j is None or not j < at <= j + 4:
                    return
                btn = steps[j]
                for turn in range(3):
                    for tick in range(20):
                        if (_number_there(steps[at]) or _validation_errors(page)
                                or any(str(x).startswith("ALERT:") for x in log[since:])):
                            return
                        if tick % 4 == 0:
                            _press_late_popups(at)
                        page.wait_for_timeout(500)
                    if turn == 2:
                        return
                    # Something may lie over the button: what the script itself knows how to put
                    # away (its optional "Continue" / "Ok" presses) is put away first.
                    for k, other in enumerate(steps[:j]):
                        if (other.get("is_optional") and other.get("action") == "click" and other.get("selector")
                                and re.search(r"\b(ok|continue)\b", (other.get("description") or "").lower())
                                and present(other["selector"], other.get("frames") or [], timeout=100)):
                            _perform_step(page, dict(other, _uploads=uploads), "")
                            log.append(f"step {k + 1} pressed: {(other.get('description') or 'a notice')[:80]!r} "
                                       f"was over the screen")
                            _settle(page)
                    if not present(btn.get("selector"), btn.get("frames") or [], timeout=2000):
                        return
                    log.append(f"step {j + 1} {btn.get('action')}: the ERP did not take it - no message and no "
                               f"number after 10s{_whats_open(page)}; pressed again")
                    perform(btn, "")
                    _heal_page()
                    _settle(page)
                    _settle_postback(page, frames=btn.get("frames") or [])

            def perform(step, val) -> None:
                """Run one element-bound step (element assumed present).

                Everything except the two capture actions is handed to _perform_step, so a real
                job run and the recorder's replay execute the SAME code. They used to be two
                near-identical copies of 120 lines, and every time they drifted a step quietly
                did nothing on one path while working on the other.
                """
                _heal_page()
                action = step.get("action")
                if action in ("get_text", "assert_text"):
                    # These two read the page rather than drive it, and get_text has to reach
                    # the per-run capture store, so they stay here.
                    loc = _one(_scoped(page, step.get("frames") or [], step.get("selector")))
                    got = _read_text(loc, step.get("capture_kind"))
                    # A SUCCESS CHECK waits for its value: the job-number box is on screen before
                    # the ERP has written the new number into it, and reading it that instant gave
                    # "" - an entry that WAS saved then failed as unsaved (SOFTLINK Ex-Bond, 9 Dec
                    # 2026, two BOEs even after the read stopped being skipped).
                    # Up to SUCCESS_CHECK_WAIT_S (60s): a branch login running several entries at
                    # once fills the box slowly. While waiting it presses any optional pop-up
                    # skipped just before this step that has since come up (the late "saved" Ok
                    # box), because the number only appears once that box is gone.
                    if action == "get_text" and step.get("is_success_check") and not got.strip():
                        deadline = _time.monotonic() + SUCCESS_CHECK_WAIT_S
                        tick = 0
                        while _time.monotonic() < deadline:
                            if tick % 4 == 0:
                                _press_late_popups(i)
                            tick += 1
                            page.wait_for_timeout(500)
                            got = _read_text(loc, step.get("capture_kind"))
                            if got.strip():
                                break
                        if not got.strip():
                            log.append(f"step {i + 1} success check still empty after "
                                       f"{SUCCESS_CHECK_WAIT_S}s")
                    if action == "assert_text":
                        if step.get("exact"):
                            # The WHOLE value, not a part of it: a job resubmitted into ERP job
                            # 273 must stop if the screen opened 1273 - and stop when there is no
                            # number to check against at all, never pass by default.
                            if not (val or "").strip() or got.strip().lower() != val.strip().lower():
                                raise AssertionError(
                                    f"expected exactly {val!r}, found {got[:120]!r}")
                            return
                        if val and val.lower() not in got.lower():
                            raise AssertionError(
                                f"expected {val!r} on the page, found {got[:120]!r}")
                        return
                    _record_capture(step, got, i)
                    return
                # The uploads map is a per-run closure and _perform_step reads it off the
                # step, so it rides along on every step. No branch here on purpose: the moment
                # this function starts deciding things per action, it is a second copy again.
                _perform_step(page, dict(step, _uploads=uploads), val)

            def _record_capture(step: dict, text: str, index: int, file_name: str | None = None) -> str:
                """Store a picked item as a RECORD, not a bare string.

                The operator sees these on their completed screen, where a raw value with no
                label is meaningless — "1234567" could be a Bill of Entry number or a duty
                amount. The label, the kind and the Super Admin's description travel with the
                value so the completed screen can present it as something a human understands.
                """
                name = step.get("capture_as") or step.get("field_label") or f"value_{index + 1}"
                pattern = step.get("value")  # optional regex to pull the reference out
                if pattern and text:
                    try:
                        m = re.search(pattern, text)
                        if m:
                            text = (m.group(1) if m.groups() else m.group(0)).strip()
                    except re.error:
                        pass  # a bad regex must not lose the raw text
                captured[name] = {
                    "label": name,
                    "value": text,
                    "kind": step.get("capture_kind") or ("document" if file_name else "value"),
                    "description": step.get("capture_description") or "",
                    "file": file_name,
                    # Default to "both": a value picked without saying why is more useful shown
                    # than silently hidden from the operator.
                    "usage": step.get("capture_usage") or "both",
                }
                return text

            def capture_text(step: dict, index: int = 0) -> str:
                """get_text outside the element-bound path: reads the whole page when no
                selector was recorded, so 'find the BE number anywhere' still works."""
                sel = step.get("selector")
                text = ""
                try:
                    if sel:
                        text = _read_text(_scoped(page, step.get("frames") or [], sel).first,
                                          step.get("capture_kind"))
                    else:
                        text = (page.inner_text("body", timeout=6000) or "").strip()
                except Exception:  # noqa: BLE001
                    text = ""
                # _record_capture applies the regex, so the two paths cannot drift apart.
                return _record_capture(step, text, index)

            def capture_download(step: dict, index: int) -> str:
                """Pick a DOCUMENT out of the ERP: click the link and keep the file it returns.

                Customs portals hand back a generated PDF — the filed Bill of Entry, a challan.
                Playwright discards a download unless it is awaited at the moment the click
                happens, so this has to wrap the click rather than run after it.
                """
                sel = step.get("selector")
                if not sel or not downloads_dir:
                    return _record_capture(step, "", index)
                # Optional sub-folder of the job's ERP files ("checklist") the file is kept in.
                folder = re.sub(r"[^A-Za-z0-9_-]", "_", str(step.get("save_folder") or "").strip())[:40]
                out_dir = pathlib.Path(downloads_dir) / folder if folder else pathlib.Path(downloads_dir)
                # Some ERP buttons DOWNLOAD the file; others open it in a NEW TAB (Live Impex's
                # checklist "Show PDF"). A headless browser has no viewer and no Save button, so
                # the file is taken from whichever happens: the download, or the new tab's own
                # address, fetched with the same login.
                got: dict = {}

                def _on_dl(d):
                    got.setdefault("dl", d)

                def _on_page(p):
                    got.setdefault("page", p)
                    p.on("download", _on_dl)

                ctx = page.context
                page.on("download", _on_dl)
                ctx.on("page", _on_page)
                try:
                    _scoped(page, step.get("frames") or [], sel).first.click(timeout=8000)
                    for tick in range(240):  # up to 60 s
                        if got.get("dl"):
                            break
                        if got.get("page") is not None and tick >= 8:
                            break
                        page.wait_for_timeout(250)
                    data, name = None, ""
                    if not got.get("dl") and got.get("page") is not None:
                        tab = got["page"]
                        # Live Impex's checklist Print opens a BLANK tab and the PDF arrives
                        # on it as a download some seconds later - wait for that while the tab
                        # has no address of its own.
                        for _ in range(240):  # up to 60 s
                            if got.get("dl") or (tab.url or "").startswith("http"):
                                break
                            page.wait_for_timeout(250)
                        if not got.get("dl"):
                            try:
                                tab.wait_for_load_state("load", timeout=30000)
                            except Exception:  # noqa: BLE001 - a PDF tab may never fire "load"
                                pass
                        for _ in range(20):
                            if got.get("dl"):
                                break
                            page.wait_for_timeout(250)
                        if not got.get("dl") and not (tab.url or "").startswith("http"):
                            raise RuntimeError("the new tab never received a file")
                        if not got.get("dl"):
                            resp = ctx.request.get(tab.url, timeout=60000)
                            body = resp.body() if resp.ok else b""
                            if body[:5] == b"%PDF-" or "pdf" in (resp.headers.get("content-type") or ""):
                                data = body
                                name = (tab.url.split("?")[0].rsplit("/", 1)[-1] or "file")
                                if not name.lower().endswith(".pdf"):
                                    name += ".pdf"
                            else:
                                raise RuntimeError(f"the new tab ({tab.url[:80]}) is not a file")
                    if got.get("dl"):
                        name = got["dl"].suggested_filename or "file"
                    elif data is None:
                        raise RuntimeError("the click gave neither a download nor a new tab")
                    stem = str(step.get("capture_as") or "").strip()
                    if stem and "." in name:
                        # Named after the step ("ERP Checklist.pdf"), not the ERP's server name -
                        # the files are already kept per job.
                        name = f"{stem}.{name.rsplit('.', 1)[-1]}"
                    safe = re.sub(r"[^A-Za-z0-9._-]", "_", name)
                    out_dir.mkdir(parents=True, exist_ok=True)
                    target = out_dir / safe
                    if got.get("dl"):
                        got["dl"].save_as(str(target))
                    else:
                        target.write_bytes(data)
                    stored = f"{folder}/{safe}" if folder else safe
                    log.append(f"step {index + 1} download saved: {stored}")
                    return _record_capture(step, stored, index, file_name=stored)
                except Exception as exc:  # noqa: BLE001 — never fail the whole run over a file
                    log.append(f"step {index + 1} download FAILED: {exc}")
                    return _record_capture(step, "", index)
                finally:
                    try:
                        page.remove_listener("download", _on_dl)
                        ctx.remove_listener("page", _on_page)
                    except Exception:  # noqa: BLE001
                        pass
                    tab = got.get("page")
                    if tab is not None:
                        # The file's own tab is closed so the steps after this one see the same
                        # tabs they were recorded with.
                        try:
                            tab.close()
                        except Exception:  # noqa: BLE001
                            pass

            # Resuming means the setup steps (login, navigation) are already done - the saved
            # session put us where they would have. Start at the first step AFTER the checkpoint.
            i = (checkpoint_index + 1) if (resumed and checkpoint_index is not None) else 0
            # IF / ELSE steps swap the chosen branch into `steps` as the run goes, so a step's
            # POSITION stops being its number. orig_no[k] is the recorded step number (1-based)
            # of whatever now sits at position k - None for a branch's own steps - which is
            # what "continue at step N" means to the Super Admin who typed it.
            orig_steps = list(steps)
            papers_said: list[str] = []      # one line per each_document step (job_papers.py)
            orig_no: list[int | None] = list(range(1, len(steps) + 1))
            orig_ckpt = checkpoint_index
            jump_counts: dict[int, int] = {}
            safety = 0
            aborted = False
            checkpoint_saved = False
            gate_used = False        # the park has already been released for this run
            parked_released = False  # released with no job (idle refresh / cancel), not a failure
            job_ref = ""
            # Picked items, keyed by label: {label, value, kind, description, file}
            captured: dict[str, dict] = {}
            blocked: dict | None = None  # set if the form locks (duplicate/blocked entry)
            must_see_checked: set[int] = set()  # must_see steps already verified this run
            ended: dict | None = None    # set by an end_run step (e.g. "Already Submitted")
            value_error: dict | None = None  # set if a field won't keep its value after 3 tries
            entered_fields: list[dict] = []  # every value field we filled — re-checked before submit
            # The most recent click/submit step that actually ran, kept up to date as the recorded
            # sequence advances - NOT just steps[i - 1], which stops meaning "the button that just
            # triggered this popup" the moment the step right after it (e.g. "Proceed") ALSO fails
            # to appear and the cursor moves past it too. See dismissed_destructive's own retry.
            last_click_step: dict = {"step": None}

            def reverify_entered() -> dict | None:
                """Before committing (submit), re-check every value we entered is STILL there.
                Some ERP fields clear a value later — once you move to the next field. Re-enter
                any that vanished, up to 3 times. Returns the first field that stays empty
                (so the run fails: 'value not present in ERP'), or None if all are present."""
                for ef in entered_fields:
                    st, v = ef["step"], ef["val"]
                    if not v or _value_present(page, st, v):
                        continue
                    ok = False
                    for _ in range(3):
                        if present(st.get("selector"), st.get("frames") or [], timeout=2500):
                            try:
                                perform(st, v)
                            except Exception:  # noqa: BLE001
                                pass
                            page.wait_for_timeout(400)
                        if _value_present(page, st, v):
                            ok = True
                            break
                    if not ok:
                        return {"field": ef["intent"], "field_label": ef.get("field_label"), "value": v, "attempts": 3}
                return None

            def maybe_save_checkpoint() -> None:
                """Once the checkpoint step has run, keep the session it produced.

                Called at the top of each iteration, so `i` has already moved past the
                checkpoint by the time we save - i.e. the setup really did complete.
                """
                nonlocal checkpoint_saved
                if checkpoint_saved or resumed or checkpoint_index is None or session_file is None:
                    return
                if i > checkpoint_index:
                    checkpoint_saved = save_checkpoint_session(session_file, ctx, page.url)
                    log.append(
                        f"checkpoint reached at step {checkpoint_index + 1} - session saved"
                        if checkpoint_saved else
                        f"checkpoint reached at step {checkpoint_index + 1} - session could NOT be saved"
                    )
                    if checkpoint_saved and lease is not None:
                        # Other jobs are parked on exactly this file. Hand the login over the
                        # moment it exists rather than leaving them on the poll interval.
                        lease.published()

            if resumed:
                # The setup steps did not run, but they are SATISFIED — the saved session put us
                # exactly where they would have. Record them as executed, or the end-of-run checks
                # read a resumed run as one that skipped half its steps: it would name the login
                # steps as "failed steps" and spend a vision call diagnosing a perfectly good run.
                if checkpoint_index is not None:
                    executed.update(range(0, checkpoint_index + 1))
                # The cookie may be live while the ERP has still logged us out, or the entry
                # screen may have moved. Probe the first recorded element after the checkpoint;
                # if it is not there, throw the session away and replay the whole script.
                # A script that first NAVIGATES to its own page (a job action going straight to a
                # report) cannot be probed here - its first element is on that other page.
                probe = None
                for s in steps[i:]:
                    if s.get("action") == "navigate" and not s.get("disabled"):
                        break
                    if s.get("selector"):
                        probe = s
                        break
                if (branch_session is not None and probe is not None
                        and not present(probe.get("selector"), probe.get("frames") or [], timeout=8000)):
                    # Not ours to repair: the branch keeper logs in again, and the caller puts
                    # this job back on the login once it is live (branch_sessions.play_on_branch).
                    log.append("the branch login no longer reaches the entry screen - handing "
                               "it back to its keeper to log in again")
                    return {"status": "failed", "session_lost": True, "stopped": False,
                            "log": log, "final_url": page_url_safe(),
                            "reason": "The branch's ERP login had dropped before this entry started.",
                            "steps_done": 0, "steps_total": len(steps), "captured": {},
                            "resumed": True, "checkpoint_saved": False}
                if probe is not None and not present(probe.get("selector"), probe.get("frames") or [], timeout=8000):
                    log.append(
                        "the saved session no longer reaches the entry screen - discarding it "
                        "and replaying the script from step 1"
                    )
                    discard_checkpoint_session(session_file)
                    resumed = False
                    executed.clear()  # they really do have to run now
                    i = 0
                    if lease is not None:
                        # Several resumed jobs can find the session dead in the same second.
                        # Claim the login before replaying it so the rest wait for this one,
                        # instead of stacking a second and third login onto an ERP that has
                        # just decided it does not know us.
                        lease.become_leader_for_replay()
                    page.goto(url, wait_until="domcontentloaded", timeout=_page_load_timeout_ms())
                    _settle(page)
                    emit(page)
                elif probe is not None and lease is not None:
                    # The probe passed, so this session demonstrably still reaches the entry
                    # screen - it is alive NOW. Stamp it, or a script kept busy all day throws
                    # a working session away every 30 minutes (CHECKPOINT_MAX_AGE) and logs in
                    # again, and that login is the event that can kill the session another job
                    # is in the middle of an entry on.
                    lease.touch()

            while i < len(steps) and safety < len(steps) * 4 + 12:
                _current_step["i"] = i
                # A step switched off in the script editor (eye closed - `disabled`) stays in the
                # script for later but is never performed.
                if (steps[i] or {}).get("disabled"):
                    log.append(f"step {i + 1} skipped - switched off in the script (eye closed)")
                    i += 1
                    continue
                # One document's form went wrong: leave the rest of ITS steps alone (they would
                # press Save on a half-filled form), except the tests that close what is open.
                _paper = (steps[i] or {}).get("_paper")
                if _paper and steps[i].get("action") != "if_else" and not steps[i].get("_tidy") \
                        and _paper in job_papers.unfinished(steps, i, executed):
                    log.append(f"step {i + 1} skipped - {_paper} could not be attached")
                    i += 1
                    continue
                # The ERP has told us, in its own words, that this entry holds no products.
                # Carrying on would reach the success check (a job number appeared) and file
                # the run as `ok` - which is exactly how three empty entries were filed on
                # 2026-11-25 with nothing on any screen to say so.
                if empty_entry["text"] and blocked is None:
                    blocked = _empty_entry_block(empty_entry["text"])
                    log.append(f"step {i + 1}: STOPPED - the ERP says the entry has no "
                               f"products in it: {empty_entry['text']}")
                    break
                maybe_save_checkpoint()
                # ---- PARKED SESSION: wait at the checkpoint for a job to arrive ----------
                # This is what "stay open" means. The setup steps have just finished, so the
                # browser is logged in and sitting on the entry screen. Block here until the
                # manager hands us a job's values, then carry on with the entry steps. The
                # browser closes as normal at the end of the run, and the manager immediately
                # starts another run to park again — close, reopen, replay to here, wait.
                if job_gate is not None and not gate_used and checkpoint_index is not None and i > checkpoint_index:
                    gate_used = True
                    log.append(f"parked at the checkpoint (step {checkpoint_index + 1}) — waiting for a job")
                    emit(page)
                    payload = job_gate.wait()
                    if not payload:
                        # Park cancelled, or the idle refresh fired: give the browser back so
                        # a fresh one can log in again with a clean ERP session.
                        log.append("park released without a job — closing to re-park")
                        parked_released = True
                        break
                    values.update(payload.get("values") or {})
                    if payload.get("rows"):
                        rows = {**(rows or {}), **payload["rows"]}
                    job_ref = payload.get("job_ref") or ""
                    ai_scope = payload.get("ai_scope") or ai_scope
                    log.append(f"job {job_ref} received — running the entry steps")
                    # Time spent parked must not count against the run budget.
                    start = _time.monotonic()
                safety += 1
                if _time.monotonic() - start > time_budget:
                    log.append(f"ABORTED: stuck too long (> {time_budget}s) — returning failed")
                    aborted = True
                    break
                if dead["why"]:
                    log.append(f"ABORTED: {dead['why']} — returning failed. Every later step "
                               "would have run against a page that no longer exists.")
                    aborted = True
                    break
                # Somebody pressed Stop. Checked between steps rather than mid-action, so the
                # browser is closed at a clean point instead of half way through typing.
                if cancel is not None and cancel():
                    log.append(f"STOPPED by hand at step {i + 1}")
                    stopped = True
                    aborted = True
                    break
                # The run has not moved on from this step for a long time. The overall budget
                # does not catch this on its own: a script with many steps can sit on ONE of
                # them, still repainting, while the total stays under budget - which is how a
                # run appears to be working when it is really stuck on a screen that never
                # came. Fail on the step, and say which one, rather than time out with nothing
                # to point at.
                if i != _stall_step:
                    _stall_step, _stall_since = i, _time.monotonic()
                    log.step_begins(i)
                elif _time.monotonic() - _stall_since > stall_after:
                    what = steps[i].get("description") or steps[i].get("selector") or f"step {i + 1}"
                    log.append(f"ABORTED: step {i + 1} ({what}) made no progress for "
                               f"{stall_after}s — returning failed")
                    aborted = True
                    break
                # The ERP's "Invalid Data Found" popup is on screen: stop HERE, as Failed, with
                # its own words and a screenshot (outcome "validation"). Live Impex's update of
                # 2026-11-27 no longer lets that popup block the screen behind it, and clicks
                # refused by the new layout are sent to the element directly (_click_through) -
                # so the steps carried on behind the popup, saving an entry the ERP had refused.
                # Checked before EVERY step, not only when a step's element is missing.
                try:
                    _rejected_now = _import_rejection(page)
                except Exception:  # noqa: BLE001 - a frame can vanish mid-read
                    _rejected_now = None
                if _rejected_now:
                    blocked = _rejected_import_block(_rejected_now, _import_rejection_raw(page))
                    log.append(f"STOPPED before step {i + 1} - the ERP shows 'Invalid Data Found': "
                               f"{_rejected_now}")
                    break
                # MUST SEE: a step that has run and carries a must_see text (opt-in, set in the
                # script editor) is checked here, before anything after it is done.
                _ms = next((k for k in sorted(executed) if k < i and k not in must_see_checked
                            and (steps[k] or {}).get("must_see")), None)
                if _ms is not None:
                    must_see_checked.add(_ms)
                    _ms_block = _check_must_see(page, steps[_ms], _ms, log)
                    if _ms_block:
                        blocked = _ms_block
                        break
                emit(page, steps[i], i)  # the page AND what this step is waiting for
                step = steps[i]
                action = step.get("action")
                sel = step.get("selector")
                frames = step.get("frames") or []
                goal = step.get("goal")
                intent = goal or step.get("description") or step.get("field_label") or (f"click {sel}" if sel else "continue the flow")
                if step.get("prompt"):
                    val = resolve_ai_value(step["prompt"], values, step.get("options"))
                else:
                    val = resolve(step.get("value") or (f"[[{step['field_label']}]]" if step.get("field_label") else None))
                if repeat_steps.works_out(step) and not step.get("prompt"):
                    try:
                        _from, val = val, repeat_steps.worked_out(step, val)
                        log.append(f"step {i + 1} worked out {val} from {_from!r}")
                    except ValueError as exc:
                        # Never type a wrong number; the rest still runs, so a job the ERP has
                        # already saved is closed properly.
                        log.append(f"step {i + 1} {action} FAILED: {exc}")
                        if repeat_steps.must_happen(step):
                            value_error = repeat_steps.stop(step, i, str(exc))
                            break
                        if not step.get("is_optional"):
                            hard_failures.append(f"step {i + 1} ({action}, {intent}): {exc}")
                        i += 1
                        continue
                if action == "select" and step.get("value_fields") and not step.get("prompt"):
                    # Several job fields that may hold this dropdown's answer, tried in order -
                    # the first whose value is really one of the options on screen wins.
                    # Built for the ERP's organisation Address dropdown: a forwarder's addresses
                    # are named after OUR branches ("CHENNAI" = Destination), a customer's after
                    # its own ("3 (3)" = ERP Quotation Branch), and one fixed field could only
                    # ever fit one of the two (ALLISON / FLEXTRONICS runs stuck here).
                    cands = [resolve(f"[[{f}]]") for f in step["value_fields"]]
                    if val:
                        cands.append(val)
                    picked = _pick_select_value(page, frames, sel, cands)
                    if picked:
                        if picked != val:
                            log.append(f"step {i + 1} select: using {picked!r} - the first of "
                                       f"{[c for c in cands if c]} the dropdown actually offers")
                        val = picked
                try:
                    if action == job_papers.ACTION:
                        # Its steps once for every such document of this job - none when the
                        # job has none - put where this step was, the same way as an IF / ELSE.
                        new, why = job_papers.copies(step, uploads, values)
                        papers_said.append(why)
                        log.append(f"step {i + 1} {why}")
                        # The run's time was set for the entry alone: every document adds its own.
                        time_budget += job_papers.extra_seconds(new)
                        delta = len(new) - 1
                        steps = steps[:i] + new + steps[i + 1:]
                        orig_no = orig_no[:i] + [None] * len(new) + orig_no[i + 1:]
                        _shifted = {k if k < i else k + delta for k in executed if k != i}
                        executed.clear()
                        executed.update(_shifted)
                        if checkpoint_index is not None and checkpoint_index > i:
                            checkpoint_index += delta
                        continue
                    if action == repeat_steps.ACTION:
                        # Its steps once per choice / row the ERP shows now, put where this step
                        # was, the same way as an IF / ELSE.
                        _settle(page)
                        items = repeat_steps.wait_found(page, _scoped(page, frames, sel),
                                                        repeat_steps.seconds_to_wait(step))
                        log.append(f"step {i + 1} {repeat_steps.said(items)}"
                                   + (": " + "; ".join(x["text"][:30] for x in items[:12]) if items else ""))
                        if not items and not step.get("is_optional"):
                            value_error = repeat_steps.stop(step, i, "the ERP shows nothing to repeat for")
                            break
                        new = repeat_steps.copies(step, items)
                        time_budget += repeat_steps.extra_seconds(new)
                        delta = len(new) - 1
                        steps = steps[:i] + new + steps[i + 1:]
                        orig_no = orig_no[:i] + [None] * len(new) + orig_no[i + 1:]
                        _shifted = {k if k < i else k + delta for k in executed if k != i}
                        executed.clear()
                        executed.update(_shifted)
                        if checkpoint_index is not None and checkpoint_index > i:
                            checkpoint_index += delta
                        continue
                    if action == "if_else":
                        # Test the screen, then put the chosen branch's steps where this step
                        # was - followed, when one was set, by a jump to "continue at step N".
                        _settle(page)
                        met, why = _if_condition_met(page, step, val)
                        branch = list((step.get("then_steps") if met else step.get("else_steps")) or [])
                        goto = step.get("then_goto") if met else step.get("else_goto")
                        new = branch + ([{"action": "_goto", "value": str(int(goto)),
                                          "description": f"continue at step {int(goto)}"}]
                                        if goto else [])
                        log.append(f"step {i + 1} if: {why} - running the "
                                   f"{'IF' if met else 'ELSE'} steps ({len(branch)})"
                                   + (f", then continuing at step {int(goto)}" if goto else ""))
                        delta = len(new) - 1
                        steps = steps[:i] + new + steps[i + 1:]
                        orig_no = orig_no[:i] + [None] * len(new) + orig_no[i + 1:]
                        _shifted = {k if k < i else k + delta for k in executed if k != i}
                        executed.clear()
                        executed.update(_shifted)
                        if checkpoint_index is not None and checkpoint_index > i:
                            checkpoint_index += delta
                        continue        # position i now holds the branch's first step
                    if action == "end_run":
                        # Stop here with the step's own outcome - nothing more is entered. The
                        # message is read first, then the button (the popup's Cancel) pressed,
                        # so the ERP saves nothing: "A job already exists for the Importer ...
                        # for below invoice(s)" -> Cancel -> "Already Submitted" (2026-12-14).
                        outcome = (step.get("value") or "").strip() or "already_submitted"
                        message = _message_with(page, step.get("end_reason_from") or "")
                        pressed = ""
                        if sel:
                            try:
                                _scoped(page, frames, sel).first.click(timeout=8000)
                                _settle(page)
                                pressed = f"pressed {step.get('description') or sel!r}"
                            except Exception as exc:  # noqa: BLE001 - still stop: never go on
                                pressed = f"could not press {sel!r} ({str(exc)[:120]})"
                        ended = {"outcome": outcome, "message": message, "pressed": pressed}
                        log.append(f"step {i + 1} STOPPED - {outcome}"
                                   + (f": {message}" if message else "")
                                   + (f" ({pressed})" if pressed else ""))
                        executed.add(i)
                        break
                    if action == "_goto":
                        target = int(step.get("value") or 0)
                        jump_counts[target] = jump_counts.get(target, 0) + 1
                        if not (1 <= target <= len(orig_steps)):
                            log.append(f"step {i + 1}: 'continue at step {target}' - the script "
                                       f"has only {len(orig_steps)} steps; stopping")
                            aborted = True
                            break
                        if jump_counts[target] > 3:
                            log.append(f"ABORTED: jumped back to step {target} more than 3 times "
                                       "- the IF / ELSE steps are going round in a loop")
                            aborted = True
                            break
                        # The rest of the run is the recorded script from step `target` on.
                        steps = steps[:i] + orig_steps[target - 1:]
                        orig_no = orig_no[:i] + list(range(target, len(orig_steps) + 1))
                        _kept = {k for k in executed if k < i}
                        executed.clear()
                        executed.update(_kept)
                        if checkpoint_index is not None and not checkpoint_saved and orig_ckpt is not None:
                            checkpoint_index = (i + (orig_ckpt + 1 - target)
                                                if orig_ckpt + 1 >= target else None)
                        log.append(f"continuing at step {target}")
                        continue
                    if action == "navigate":
                        page.goto(step.get("value") or url, wait_until="domcontentloaded", timeout=_page_load_timeout_ms())
                        _settle(page)
                        log.append(f"step {i + 1} navigate ok")
                        executed.add(i)
                        i += 1
                        continue
                    if action == "wait":
                        page.wait_for_timeout(int(float(step.get("value") or 1) * 1000))
                        log.append(f"step {i + 1} wait ok")
                        executed.add(i)
                        i += 1
                        continue
                    if action in ("wait_for", "wait_gone"):
                        # Explicit synchronisation. Previously the only option was a fixed
                        # `wait` in seconds, which is either too short on a slow ERP screen or
                        # wastes time on a fast one — and a spinner still overlaying the form
                        # made the next click land on the overlay.
                        want_state = "visible" if action == "wait_for" else "hidden"
                        secs = float(step.get("timeout") or 20)
                        try:
                            if sel:
                                _scoped(page, frames, sel).first.wait_for(
                                    state=want_state, timeout=secs * 1000
                                )
                            else:
                                # No selector: wait on TEXT appearing/disappearing instead.
                                needle = resolve(step.get("value")) or ""
                                deadline = _time.time() + secs
                                while _time.time() < deadline:
                                    body = page.inner_text("body", timeout=5000) or ""
                                    hit = needle.lower() in body.lower()
                                    if hit == (action == "wait_for"):
                                        break
                                    page.wait_for_timeout(400)
                                else:
                                    raise TimeoutError(f"{needle!r} never {want_state}")
                            log.append(f"step {i + 1} {action} ok")
                        except Exception as exc:  # noqa: BLE001
                            log.append(f"step {i + 1} {action} TIMED OUT after {secs}s: {exc}")
                            aborted = True
                            break
                        executed.add(i)
                        i += 1
                        continue
                    if action == "wait_full_load":
                        # Unlike "wait" (a fixed pause) or "wait_for"/"wait_gone" (watching one
                        # element), this waits for the PAGE ITSELF to finish loading/settling -
                        # the same domcontentloaded + networkidle + ASP.NET postback-flag check
                        # _settle/_settle_postback already run automatically after every click,
                        # just given a longer, operator-set budget for a screen genuinely slow
                        # to render (reuses `timeout`, in seconds, same field wait_for/wait_gone
                        # already use - default 15s).
                        budget_ms = int(float(step.get("timeout") or 15) * 1000)
                        _settle(page, timeout=budget_ms, network_wait=min(budget_ms, 5000))
                        _settle_postback(page, timeout=budget_ms)
                        log.append(f"step {i + 1} wait_full_load ok")
                        executed.add(i)
                        i += 1
                        continue
                    if action == "dialog" and is_alert_rule(step):
                        # Already registered for the whole run (set_dialog_rules) - nothing to
                        # do at this position, and nothing to fail when the alert never comes.
                        log.append(
                            f"step {i + 1} alert step: if "
                            f"{(step.get('description') or 'any alert')[:80]!r} pops up, press "
                            f"{'Cancel' if step.get('value') == 'dismiss' else 'OK'} "
                            f"(skipped when it does not)")
                        executed.add(i)
                        i += 1
                        continue
                    if action == "dialog":
                        verb = _arm_dialog(page, step)
                        log.append(f"step {i + 1} dialog: will {verb}")
                        executed.add(i)
                        i += 1
                        continue
                    if action == "screenshot":
                        # The Super Admin marked THIS screen as the one worth keeping. Taken
                        # here rather than at the end of the run because the end is often a
                        # list page the ERP bounced back to, not the confirmation itself.
                        #
                        # SETTLE FIRST. The step before this one is often what PRODUCES the
                        # screen worth keeping - here it is "Regenerate Checklist" - and the
                        # picture was taken half a second later, catching the report the
                        # viewer had rendered BEFORE the regeneration. That stale picture is
                        # not a cosmetic problem: it was read as evidence that a job's data had
                        # not gone into the ERP, when the entry screen behind it showed that it
                        # had. A report is fetched over HTTP, so waiting for the network to go
                        # quiet is the signal that it has actually been redrawn.
                        _settle(page, network_wait=5000)
                        _settle_postback(page)
                        got = capture_success_shot(page)
                        if got:
                            success_shot["png"] = got
                            success_shot["label"] = (step.get("description")
                                                     or step.get("value") or "Success screen")
                            # The Super Admin's own eye toggle on this step (recorder UI,
                            # reusing capture_usage - "internal" = never shown to Gatekeeper
                            # 1/2 or Super Admin, "both" (the default) = shown on the
                            # completed job's Captured Items, same as today).
                            success_shot["usage"] = step.get("capture_usage") or "both"
                            # Everything recorded AFTER this step is the Super Admin's own
                            # procedure for double-checking/tidying up a job that is already
                            # done, not part of getting it done - see the success/failure
                            # decision below, which stops counting unfinished element steps
                            # once this checkpoint is reached.
                            success_shot["step_index"] = i
                            log.append(f"step {i + 1} screenshot: captured "
                                       f"{success_shot['label']!r} ({len(got)//1024} KB)")
                        else:
                            log.append(f"step {i + 1} screenshot: could not be taken")
                        executed.add(i)
                        i += 1
                        continue
                    if action == "download":
                        capture_download(step, i)
                        executed.add(i)
                        i += 1
                        continue
                    if action == "get_text" and not sel:
                        got = capture_text(step, i)
                        name = step.get("capture_as") or step.get("field_label") or "captured"
                        log.append(f"step {i + 1} get_text {name} = {got[:80]!r}")
                        executed.add(i)
                        i += 1
                        continue
                    if action == "assert_text" and not sel:
                        # Whole-page assertion: the success banner's markup often differs run to
                        # run, so checking that the text appears ANYWHERE is the reliable form.
                        want = resolve(step.get("value")) or ""
                        try:
                            body = page.inner_text("body", timeout=6000) or ""
                        except Exception:  # noqa: BLE001
                            body = ""
                        if want and want.lower() not in body.lower():
                            log.append(
                                f"step {i + 1} assert_text FAILED: expected {want!r} "
                                f"but the page does not contain it"
                            )
                            what = (step.get("description") or "").strip()
                            value_error = {
                                "field": f"assert_text: {want}",
                                "field_label": step.get("field_label"),
                                "value": want,
                                "attempts": 1,
                                # said plainly, not "Field ... rejected the value" - e.g. a BE
                                # number the branch's search does not find
                                "message": (f"Step {i + 1}{' (' + what + ')' if what else ''}: "
                                            f"'{want}' is not on the screen - stopped here."),
                            }
                            break
                        log.append(f"step {i + 1} assert_text ok ({want!r} present)")
                        executed.add(i)
                        i += 1
                        continue
                    if action == "scroll":
                        dy = _scroll_dy(step)
                        res = _do_scroll(page, dy)
                        where = "down" if dy > 0 else "up"
                        log.append(f"step {i + 1} scroll {where} {abs(dy)}px "
                                   f"({res.get('mode') or 'none'} @ {res.get('y', 0)})")
                        executed.add(i)
                        i += 1
                        continue
                    if action == "switch_tab":
                        # The ERP opens the next screen in a new tab, so the tab may not exist
                        # the instant we ask for it — the submit that spawns it is still in
                        # flight. Wait for it rather than failing the run. Prefer the recorded
                        # URL: tab order can differ between runs, but the destination does not.
                        want = int(step.get("value") or 0)
                        target_url = step.get("description") or ""
                        found = None
                        for _ in range(20):  # up to ~10s
                            pages = [p for p in ctx.pages if not p.is_closed()]
                            found = _find_tab(pages, want, target_url)
                            if found is not None:
                                break
                            page.wait_for_timeout(500)
                        if found is None:
                            # An OPTIONAL switch_tab is the ordinary case for a tab the ERP
                            # only opens sometimes. A branch login's location dialog is the
                            # one that matters: pressing its Submit is what makes the ERP open
                            # the home page in a SECOND tab, and a user with only one branch
                            # never sees that dialog - it is simply put on the home page in
                            # the tab it is already in. Aborting there failed the whole login
                            # on a tab that was never going to exist (Hyderabad, every attempt
                            # from 23 Dec 12:46 to 24 Dec). Carry on in the tab we are in; the
                            # caller still checks that the screen it wanted is really there.
                            if step.get("is_optional"):
                                log.append(f"step {i + 1} switch_tab skipped — optional, and "
                                           f"tab {want} never opened; staying on {page.url}")
                                skipped_optional.add(i)
                                executed.add(i)
                                i += 1
                                continue
                            log.append(f"step {i + 1} switch_tab: tab {want} never appeared — aborting")
                            aborted = True
                            break
                        page = found
                        try:
                            page.bring_to_front()
                        except Exception:  # noqa: BLE001
                            pass
                        _settle(page)
                        log.append(f"step {i + 1} switch_tab -> {page.url}")
                        executed.add(i)
                        i += 1
                        continue
                    if action == "ai_action":
                        msg = ai_takeover(goal or step.get("value") or "continue the flow")
                        log.append(f"step {i + 1} ai_action: {msg}")
                        _settle(page)
                        executed.add(i)
                        i += 1  # then continue the recorded script in order
                        continue
                    # A recorded menu path (`div:nth-of-type(9) > … > a:nth-of-type(2)`) breaks
                    # the moment the ERP renders a different number of widgets. Before handing
                    # the step to AI — slow, costs credits, and may click the wrong thing —
                    # try the element's recorded TEXT, which is deterministic and free.
                    # An OPTIONAL step that is not on screen is the ORDINARY case, and it is
                    # checked FIRST. Below it comes the repair machinery - search by text, then
                    # hover the PREVIOUS step's element to re-open a menu - and step 23 of this
                    # customer's script is optional with step 22 being SAVE. So an absent
                    # "Proceed" made the run hover the Save button on a page that had just
                    # saved, and a live job sat on step 23 for a minute and a half with the
                    # page complete, nothing posting back, and the element simply not there.
                    #
                    # The recorder's replay already skipped first; this path did not, and the
                    # two quietly disagreed. test_no_drift now checks the ordering on both.
                    # A SUCCESS CHECK is never given the optional short look, even when marked
                    # optional: skipped in a few seconds on a page still settling after Save, it
                    # failed the run of an entry that WAS saved (SOFTLINK Ex-Bond, 9 Dec 2026 -
                    # six BOEs saved with no job number read). It waits like any required step.
                    if (step.get("is_optional") and not step.get("is_success_check") and sel
                            and _absent_and_settled(page, sel, frames)):
                        note = _whats_open(page)
                        log.append(f"step {i + 1} {action} skipped — optional, and "
                                   f"{(step.get('description') or sel)!r} is not on screen"
                                   + note)
                        skipped_optional.add(i)
                        # PHOTOGRAPH IT. A skipped optional step is the one moment nobody can
                        # look at afterwards: the live frames are dropped minutes later and the
                        # success screenshot is taken twenty steps too late. Reading the ids off
                        # the page said a popup was open; it could not say what the popup was.
                        # ALWAYS, not only when words were found. The first version took the
                        # picture only if the page had readable text floating over it - which
                        # skipped it precisely in the case that turned out to matter, where
                        # nothing is open at all and the question is what IS there instead.
                        # A skipped optional step is the one moment nobody can look at later.
                        if downloads_dir:
                            try:
                                shot_dir = pathlib.Path(downloads_dir)
                                shot_dir.mkdir(parents=True, exist_ok=True)
                                png = shot_dir / f"step-{i + 1}-skipped.png"
                                png.write_bytes(page.screenshot(type="png", full_page=False))
                                log.append(f"        (what was on screen: {png.name})")
                            except Exception:  # noqa: BLE001 — never fail a run over a picture
                                logger.exception("could not photograph the skipped step")
                        executed.add(i)
                        i += 1
                        continue
                    # The element gets the SAME twenty seconds the recorder's replay gives
                    # it. It used to get four (`present(..., timeout=4000)` below), so a screen
                    # that takes six seconds to draw on a loaded server was declared missing and
                    # handed to the AI - which in production is a real model call with a
                    # screenshot, up to four of them, for an element that was about to appear on
                    # its own. The same script walked through by hand in 44 seconds and "got
                    # stuck" as a job. Only a step that is genuinely absent pays this: present()
                    # returns the moment the element is visible.
                    # A "search & select" style step: not "click whatever sits at this
                    # recorded position" but "click whatever now HOLDS the job's own value" -
                    # a search-results row is the one place the recorded position is never
                    # trustworthy even when something happens to still be there, because a
                    # different job's value returns a different number of rows. Checked
                    # before the ordinary present()/repair path below, which only reaches for
                    # text-matching once the recorded selector has already failed outright -
                    # not good enough here, since the WRONG row can easily still be sitting at
                    # that same recorded spot.
                    if action in ("click", "double_click") and step.get("field_label") and val:
                        is_dbl = action == "double_click"
                        found = _row_selector(page, frames, val) if is_dbl else (_text_selector(page, frames, val) or _exact_text_selector(page, frames, val))
                        if found:
                            step = {**step, "selector": found}
                            # A matched ROW's own centre is not safe to click blind - see
                            # _row_click_offset. Not needed for a single-element match from
                            # _text_selector, which always finds something genuinely
                            # clickable-sized, not a wide multi-column row.
                            if is_dbl:
                                step.update(_row_click_offset(page, frames, found, val))
                            sel = found
                            log.append(f"step {i + 1} {action}: matched the row/element holding {val!r}")
                        else:
                            log.append(f"step {i + 1} {action}: nothing on screen holds {val!r} "
                                       "yet — falling back to the recorded position")
                    if action == "fill" and step.get("row_key"):
                        # Fill in the same row, for every line - see _row_fill_all.
                        pairs = _row_fill_pairs(step, values or {}, rows)
                        try:
                            note = _row_fill_all(page, frames, step, pairs)
                        except Exception as exc:  # noqa: BLE001
                            log.append(f"step {i + 1} fill FAILED: {str(exc)[:200]}")
                            value_error = {"field": step.get("row_column") or step.get("field_label"),
                                           "field_label": step.get("field_label"),
                                           "value": ", ".join(k for k, _ in pairs), "attempts": 1}
                            if isinstance(exc, RowNotFound):
                                # name the ONE key the ERP's table lacks, not all of them
                                value_error.update(value=exc.key, message=exc.reason())
                            break
                        log.append(f"step {i + 1} fill ok — {note}")
                        executed.add(i)
                        i += 1
                        continue
                    if action == "get_text" and step.get("is_success_check") and press_mark["step"] is not None:
                        _press_again(i)
                    here = present(sel, frames, timeout=REPLAY_WAIT_MS) if sel else False
                    if sel and not here:
                        # The SAME element, somewhere else. This ERP loads screen after screen
                        # into one window frame, so a control recorded on the top page can be
                        # inside that frame on the next run - the element is fine, only the
                        # chain to it changed. The replay has always tried this FIRST, before
                        # searching by text; the entry did not do it at all, so a moved control
                        # went to the text search (which can match the wrong thing) or to the AI.
                        moved = _elsewhere(page, sel, frames)
                        if moved is not None:
                            frames = moved
                            step = {**step, "frames": moved}
                            where = " > ".join(moved) if moved else "the top page"
                            log.append(f"step {i + 1} {action}: found in {where}, not where it "
                                       "was recorded")
                            here = True
                    repaired = None if here else _repair_selector(page, step, frames)
                    if repaired:
                        log.append(f"step {i + 1} {action}: recorded position no longer matches; "
                                   f"using its text {(step.get('description') or '')!r}")
                        step = {**step, "selector": repaired}
                        sel = repaired
                    # Nothing wrong with the selector - the MENU holding it has closed. The
                    # Standard Documents list only exists while its button is hovered, so a
                    # recorded press on the button leaves nothing for the next step to find.
                    # Hover whatever opened it. Same rule as the recorder's replay.
                    elif (i > 0 and sel
                            and action in ("click", "submit", "double_click")
                            and not present(sel, frames, timeout=GLANCE_MS)
                            and (_held := _reveal(page, frames, steps[i - 1], sel))):
                        step = {**step, "_hover_opener": _held}
                        prev_desc = (steps[i - 1].get("description")
                                     or steps[i - 1].get("selector") or "the step before")
                        log.append(f"step {i + 1} {action}: its menu had closed; held it open "
                                   f"by hovering {prev_desc!r}")
                    # Element-bound step: run it with code if the element is on screen.
                    # `here` is the twenty-second wait above; only a step whose selector was
                    # REPAIRED since then needs asking again.
                    if here or present(sel, frames, timeout=4000):
                        # If the recorded value field is present but DISABLED, the form has
                        # stopped accepting input - could be a genuine duplicate, or (same as
                        # check_blocked) a validation/import-rejected popup that locked it. Check
                        # for a concrete, nameable message FIRST - don't waste the budget filling
                        # a disabled field, and don't presume "duplicate" when we don't know that.
                        # ...unless this step is marked force_enable ("Unblock" in the
                        # recorder). That flag exists precisely for a control the ERP leaves
                        # disabled until something the script never does enables it, and
                        # _perform_step strips the attribute before acting - but it never got
                        # the chance, because this guard broke the run first. A padlocked step
                        # could therefore never do the one thing the padlock is for.
                        # Found live 2026-11-25 on JOB-31CBFD: the flag was set on the branch
                        # select, the retry still died here, and the log still read
                        # "step 57 select: field disabled".
                        if (action in ("fill", "autocomplete", "select", "manual_entry")
                                and not steps[i].get("force_enable")
                                and _element_disabled(page, sel, frames)):
                            errs = _validation_errors(page)
                            blocked = (
                                {"outcome": "validation",
                                 "reason": "The ERP didn't accept this entry: " + "; ".join(errs[:3])
                                           + ". Fix that, then press Retry."}
                                if errs else
                                _detect_block(page) or {
                                    "outcome": "blocked",
                                    "reason": "A field stopped accepting input and nothing on "
                                              "screen explained why. Check the screenshot below "
                                              "against the ERP, then press Retry.",
                                }
                            )
                            log.append(f"step {i + 1} {action}: field disabled — {blocked['outcome']}: {blocked['reason']}")
                            break
                        # Before committing (submit), re-check EVERY value we already entered is
                        # still there — some ERP fields clear a value once you move past them.
                        # Re-enter vanished ones (3× each); if any stays empty → value not in ERP.
                        if action == "submit":
                            ve = reverify_entered()
                            if ve:
                                value_error = ve
                                log.append(f"pre-submit check: value '{ve['value']}' for '{ve['field']}' is not present in the ERP after 3 tries — failing before submit")
                                break
                        # A line-item field carries one value per invoice row, and an ERP form
                        # takes them one at a time: type a value, cross to the next input or
                        # click "add row", type the next. The Super Admin recorded that block
                        # once (row_steps) plus whatever closes the table (end_steps); replay it
                        # for however many rows THIS job has.
                        row_vals = (rows or {}).get(step.get("field_label") or "") or []
                        mode = step.get("multi_mode")
                        if mode == "per_row" and len(row_vals) > 1:
                            row_block = step.get("row_steps") or []

                            def row_value(rs_step, idx: int) -> str:
                                """The value a step inside the row block types for row `idx`.

                                SYNCHRONISED LOOP. An ERP product screen takes one line at a
                                time: description, HS code, quantity, unit, price, amount, then
                                Update. Every one of those comes from the SAME physical invoice
                                row, so they must advance together — row 3's description belongs
                                with row 3's quantity, never row 1's.

                                A step bound to another line-item field therefore takes that
                                field's value for THIS row. A step bound to an ordinary
                                single-value field — a CTH the operator supplied once for the
                                whole invoice — repeats unchanged on every row, which is exactly
                                what such a value means.
                                """
                                lab = rs_step.get("field_label")
                                if lab:
                                    vals = (rows or {}).get(lab)
                                    if vals is not None:
                                        return vals[idx] if idx < len(vals) else ""
                                    # Bound to an ordinary field: same [[label]] fallback the
                                    # main step path uses, or the step would type nothing at all.
                                    return resolve(rs_step.get("value") or f"[[{lab}]]")
                                return resolve(rs_step.get("value"))

                            # Warn once if a synchronised field carries a different number of
                            # rows than the field driving the loop — that means the two columns
                            # were read out of step, and the entry would silently misalign.
                            synced = [
                                (rs.get("field_label"), len((rows or {}).get(rs.get("field_label")) or []))
                                for rs in row_block
                                if rs.get("field_label") and (rows or {}).get(rs.get("field_label")) is not None
                            ]
                            for lab, n in synced:
                                if n != len(row_vals):
                                    log.append(
                                        f"step {i + 1}: '{lab}' has {n} row(s) but "
                                        f"'{step.get('field_label')}' has {len(row_vals)} — "
                                        "rows beyond the shorter list will be left blank"
                                    )
                            if synced:
                                log.append(
                                    f"step {i + 1}: {len(synced)} field(s) advance with this loop — "
                                    + ", ".join(lab for lab, _ in synced)
                                )

                            for rn, rv in enumerate(row_vals, start=1):
                                perform(step, rv)
                                _heal_page()
                                _settle(page)
                                _settle_postback(page, frames=step.get("frames") or [])
                                for rs in row_block:
                                    # A scroll has no element to wait for — checking it would
                                    # read as "not on screen" and kill the whole row loop.
                                    if rs.get("action") != "scroll" and not present(
                                            rs.get("selector"), rs.get("frames") or [], timeout=4000):
                                        log.append(
                                            f"step {i + 1} row {rn}: '{rs.get('description') or rs.get('selector')}'"
                                            " not on screen — stopping the row loop here"
                                        )
                                        break
                                    perform(rs, row_value(rs, rn - 1))
                                    _heal_page()
                                    page.wait_for_timeout(200)
                            for es in step.get("end_steps") or []:
                                if es.get("action") == "scroll" or present(
                                        es.get("selector"), es.get("frames") or [], timeout=4000):
                                    perform(es, resolve(es.get("value")))
                                    _heal_page()
                                    page.wait_for_timeout(200)
                            log.append(
                                f"step {i + 1} {action}: entered {len(row_vals)} row(s) for "
                                f"'{step.get('field_label')}', {len(row_block)} action(s) per row"
                            )
                            executed.add(i)
                            i += 1
                            continue
                        if mode == "all_at_once" and row_vals:
                            val = (step.get("join_with") or ", ").join(v for v in row_vals if v)
                        # Was the next step's element ALREADY on screen before this click? Only
                        # an element this click brings into being is a menu item worth chasing.
                        # Without this, "is it on screen now" was true of anything permanent -
                        # and step 22 of this customer's script is SAVE, on the page the whole
                        # time. So Save was pressed two seconds after the Upload, before the ERP
                        # had finished loading the imported file, and the entry was saved
                        # without the new data. Looking first is the only way to tell the two
                        # apart.
                        _peek = steps[i + 1] if i + 1 < len(steps) else None
                        nxt_was_there = bool(
                            _peek and _peek.get("selector")
                            and present(_peek["selector"], _peek.get("frames") or [],
                                        timeout=GLANCE_MS))
                        last_action_was_double_click["flag"] = (action == "double_click")
                        if step.get("press_again"):
                            press_mark.update(step=i, log=len(log))
                        perform(step, val)
                        _heal_page()
                        # A FLOAT MENU shuts itself a moment after it opens. If this click just
                        # revealed the NEXT step's target, press it NOW - before any settling.
                        # The settle immediately below is exactly what closed the Standard
                        # Documents list: CheckList was on screen when the click landed and gone
                        # by the time the next step looked for it, so a job could never reach
                        # step 26 while the same script reached it by hand every time. The
                        # recorder's replay has done this since the menu work; the entry never
                        # did, and that is the whole difference.
                        chained = False
                        nxt = steps[i + 1] if i + 1 < len(steps) else None
                        if (action in ("click", "submit") and nxt and not nxt_was_there
                                and (nxt.get("action") or "") in ("click", "submit")
                                and nxt.get("selector")
                                and present(nxt["selector"], nxt.get("frames") or [],
                                            timeout=600)):
                            perform(nxt, resolve(nxt.get("value")))
                            _heal_page()
                            log.append(f"step {i + 2} {nxt.get('action')} ok — pressed straight "
                                       f"after step {i + 1}, before the menu could close")
                            executed.add(i + 1)
                            chained = True
                        # Wait for the real condition rather than a fixed 300ms: with the form
                        # in an iframe the top page is idle at once, so a blind sleep let the
                        # next step start mid-render and land on a node the postback replaced.
                        _settle(page)
                        # Longer, when this step is the click right after an "upload" step: that
                        # click is what actually hands the attached file to the ERP, which can
                        # mean genuine server-side work - parsing and validating every sheet of a
                        # real Excel workbook - far past an ordinary postback. The usual 6s
                        # budget gave up while the import was still running, so the very next
                        # recorded step (almost always Save) fired before the ERP had actually
                        # finished with the file and did nothing, while still logging "ok".
                        just_uploaded = i > 0 and (steps[i - 1].get("action") or "") == "upload"
                        _settle_postback(page, timeout=30000 if just_uploaded else 6000,
                                         frames=step.get("frames") or [])
                        # Value fields: verify the value STAYS (lookups clear unrecognised
                        # values). Re-enter up to 3 times; if it still won't hold → error.
                        if action in ("fill", "autocomplete", "select", "manual_entry"):
                            attempts = 0
                            while not _value_present(page, step, val) and attempts < 3:
                                perform(step, val)
                                _heal_page()
                                _settle(page)
                                _settle_postback(page, frames=step.get("frames") or [])
                                attempts += 1
                            if not _value_present(page, step, val):
                                if job_papers.may_skip(step, captured):
                                    log.append(f"step {i + 1} {action}: the ERP did not take '{val}' - "
                                               f"{step['_paper']} is left out, the rest goes on")
                                    i += 1
                                    continue
                                value_error = {
                                    "field": intent,
                                    "field_label": step.get("field_label"),  # operator data field
                                    "value": val,
                                    "attempts": max(attempts, 1),
                                }
                                log.append(f"step {i + 1} {action}: value '{val}' won't stay after {max(attempts, 1)} tries — ERP doesn't have this value")
                                break
                            # Value held — remember it so we can re-verify before submit.
                            entered_fields.append({"step": step, "val": val, "field_label": step.get("field_label"), "intent": intent})
                        log.append(f"step {i + 1} {action} ok")
                        executed.add(i)
                        if action in ("click", "submit"):
                            last_click_step["step"] = step
                        # The chained step above was really performed, so the cursor must pass
                        # it - otherwise the menu item gets pressed a second time.
                        if chained:
                            i += 1
                        # "click" is here too, not just "submit": a Save/Apply/OK button is
                        # very often recorded as a plain click, and an ASP.NET validator writes
                        # its rejection into the page rather than raising anything Playwright's
                        # own click() would notice - so a Save that the ERP silently refused
                        # (a missing/invalid field for THIS job) used to be logged "ok" and the
                        # run sailed on into whatever screen came next, which was never the one
                        # recorded after a real save. That is exactly what stranded step 35/36
                        # of JOB-290770: Save logged "ok", nothing had actually been saved, and
                        # the two next recorded elements never appeared.
                        if action in ("click", "fill", "select", "autocomplete", "submit", "manual_entry"):
                            blocked = check_blocked(step)
                            if blocked:
                                log.append(f"Form locked after step {i + 1} — {blocked['outcome']}: {blocked['reason']}")
                                break
                        i += 1
                        continue
                    # ...otherwise something NEW/unexpected is on screen. Let AI drive
                    # through the unexpected screen(s) — it may take SEVERAL clicks — until
                    # the recorded step (the break point) reappears, then hand control back
                    # to the recorded ERP script and continue in order from there.
                    resumed = False
                    # A "close the form?" popup was just dismissed - the natural recovery is to
                    # press the SAME button again (the ERP's own Save, most often), not to send
                    # the AI hunting the screen for something unrelated to click. Try that first,
                    # once, before falling back to the generic loop below.
                    if dismissed_destructive["flag"]:
                        dismissed_destructive["flag"] = False
                        # The button that actually triggered this popup - NOT necessarily
                        # steps[i - 1], which stops being that button the moment the step right
                        # after it (e.g. "Proceed") ALSO fails to appear and gets skipped, moving
                        # the cursor past it too. This stays pointed at the real Save click.
                        prev_step = last_click_step["step"]
                        if prev_step and prev_step.get("action") in ("click", "submit") and prev_step.get("selector"):
                            prev_desc = prev_step.get("description") or prev_step.get("selector")
                            log.append(f"step {i + 1} {action}: a 'close the form?' popup was just "
                                      f"dismissed - retrying {prev_desc!r} instead of guessing")
                            try:
                                if present(prev_step["selector"], prev_step.get("frames") or [], timeout=4000):
                                    perform(prev_step, resolve(prev_step.get("value")))
                                    _heal_page()
                                    _settle(page)
                                    _settle_postback(page, frames=prev_step.get("frames") or [])
                            except Exception:  # noqa: BLE001
                                pass
                            if present(sel, frames, timeout=5000):
                                perform(step, val)
                                _heal_page()
                                _settle(page)
                                _settle_postback(page, frames=step.get("frames") or [])
                                log.append(f"step {i + 1} {action} ok (recorded script resumed "
                                          f"after retrying {prev_desc!r})")
                                executed.add(i)
                                if action in ("click", "submit"):
                                    last_click_step["step"] = step
                                if action in ("click", "fill", "select", "autocomplete", "submit", "manual_entry"):
                                    blocked = check_blocked(step)
                                    if blocked:
                                        log.append(f"Form locked after step {i + 1} — {blocked['outcome']}: {blocked['reason']}")
                                i += 1
                                resumed = True
                    # Manual jobs: the AI only inside the brain-marked steps (see ai_scope).
                    ai_here = ai_scope == "all" or bool(step.get("ai_zone"))
                    for attempt in (range(ai_attempts if ai_here else 1) if not resumed else ()):
                        # A "close the form?" popup can fire PARTWAY THROUGH an AI attempt, not
                        # only before the loop starts (see the identical check above it) - found
                        # live on JOB-3DA007: the popup first appeared partway through the FIRST
                        # AI guess, so the one-time pre-loop check above missed it entirely, and
                        # the loop kept asking the AI to guess (which kept clicking a "Close"
                        # control that re-raised the SAME popup, round and round) instead of
                        # pressing Save again the moment it was actually dismissed and out of the
                        # way. Re-checked on every attempt for exactly this reason.
                        if dismissed_destructive["flag"]:
                            dismissed_destructive["flag"] = False
                            prev_step = last_click_step["step"]
                            if (prev_step and prev_step.get("action") in ("click", "submit")
                                    and prev_step.get("selector")):
                                prev_desc = prev_step.get("description") or prev_step.get("selector")
                                log.append(
                                    f"step {i + 1} {action}: a 'close the form?' popup was just "
                                    f"dismissed - retrying {prev_desc!r} instead of guessing")
                                try:
                                    if present(prev_step["selector"], prev_step.get("frames") or [],
                                              timeout=4000):
                                        perform(prev_step, resolve(prev_step.get("value")))
                                        _heal_page()
                                        _settle(page)
                                        _settle_postback(page, frames=prev_step.get("frames") or [])
                                except Exception:  # noqa: BLE001
                                    pass
                                if present(sel, frames, timeout=5000):
                                    perform(step, val)
                                    _heal_page()
                                    _settle(page)
                                    _settle_postback(page, frames=step.get("frames") or [])
                                    log.append(f"step {i + 1} {action} ok (recorded script resumed "
                                              f"after retrying {prev_desc!r})")
                                    executed.add(i)
                                    if action in ("click", "submit"):
                                        last_click_step["step"] = step
                                    if action in ("click", "fill", "select", "autocomplete", "submit", "manual_entry"):
                                        blocked = check_blocked(step)
                                        if blocked:
                                            log.append(f"Form locked after step {i + 1} — "
                                                      f"{blocked['outcome']}: {blocked['reason']}")
                                    i += 1
                                    resumed = True
                                    break
                        # Before asking the AI to clear this screen: if it is the ERP
                        # REJECTING the import, there is nothing to clear. Closing it throws
                        # away everything the Excel loaded, and the run goes on to save an
                        # entry with no data in it - which is worse than failing, because
                        # nobody can tell by looking. Fail here, carrying the ERP's own words
                        # so the operator can fix the file and press Retry.
                        rejected = _import_rejection(page)
                        if rejected:
                            blocked = _rejected_import_block(rejected, _import_rejection_raw(page))
                            log.append(f"step {i + 1} {action}: the ERP rejected the import — "
                                       f"{rejected}")
                            break
                        if not ai_here:
                            log.append(f"step {i + 1} {action}: AI takeover is off here (not an Auto "
                                       "ERP job, and this step is not inside a brain-marked range)")
                            break
                        msg = ai_takeover(
                            f"An unexpected screen/dialog is blocking the recorded flow (e.g. an "
                            f"'already logged in, continue?' prompt, a cookie/confirmation dialog, a "
                            f"notice, or an error). Click ONLY what moves past it toward continuing the "
                            f"flow (continue/yes/ok/proceed/confirm/close). Context: {intent}."
                        )
                        log.append(f"step {i + 1} {action}: unexpected screen -> AI ({attempt + 1}): {msg}")
                        # The AI's own click can be the thing that closes this tab (the same
                        # self-closing popup pattern as a recorded double-click) - heal before
                        # touching `page` again, or _settle below throws on a dead page.
                        _heal_page()
                        _settle(page)
                        # Did the recorded step (the break point) come back? If so, resume it.
                        if present(sel, frames, timeout=5000):
                            perform(step, val)
                            _heal_page()
                            _settle(page)
                            _settle_postback(page, frames=step.get("frames") or [])
                            log.append(f"step {i + 1} {action} ok (recorded script resumed at break point)")
                            executed.add(i)
                            if action in ("click", "submit"):
                                last_click_step["step"] = step
                            if action in ("click", "fill", "select", "autocomplete", "submit", "manual_entry"):
                                blocked = check_blocked(step)
                                if blocked:
                                    log.append(f"Form locked after step {i + 1} — {blocked['outcome']}: {blocked['reason']}")
                            i += 1
                            resumed = True
                            break
                        # If AI had nothing left to click, stop looping.
                        if not msg.startswith("AI clicked"):
                            break
                    if resumed:
                        # A block found on the resumed step must stop the run right here - not
                        # get silently overwritten by whatever the NEXT step's own check_blocked()
                        # call happens to see (which used to erase it back to None, since this
                        # was the same outer `blocked` variable the loop checks after it exits).
                        if blocked:
                            break
                        continue
                    if repeat_steps.must_happen(step):
                        value_error = repeat_steps.stop(step, i, "it is not on the screen")
                        log.append(f"step {i + 1} {action}: {value_error['message']}")
                        break
                    # The break-point element never reappeared, so this step isn't part of
                    # this run (e.g. the login form when a session already exists). Skip ONLY
                    # this step and continue the recorded sequence in order.
                    log.append(f"step {i + 1} {action}: not on this screen — skipped, continuing recorded sequence")
                    # Skipping a click in a branchy flow is normal. Skipping a CAPTURE is not:
                    # the output field it feeds just silently disappears from the job record.
                    if action in ("get_text", "download") and not step.get("is_optional"):
                        name = step.get("capture_as") or step.get("field_label") or sel
                        hard_failures.append(
                            f"step {i + 1} ({action}): nothing to read for {name!r}, "
                            "so that output was not captured")
                    i += 1
                    continue
                except Exception as exc:  # noqa: BLE001
                    # The ERP closing the page BECAUSE of the click (SOFTLINK's Save & Close
                    # closes the job tab): the error comes from the wait after the click, so
                    # the click itself happened - done, not a failure.
                    if action in ("click", "submit") and "wait_for_timeout" in str(exc) \
                            and "has been closed" in str(exc):
                        log.append(f"step {i + 1} {action} ok - the ERP closed the page after "
                                   "the click")
                        executed.add(i)
                        _heal_page()
                        i += 1
                        continue
                    log.append(f"step {i + 1} {action} FAILED: {exc}")
                    if repeat_steps.must_happen(step):
                        value_error = repeat_steps.stop(step, i, str(exc).splitlines()[0][:160])
                        break
                    if not step.get("is_optional"):
                        what = (step.get("description") or step.get("field_label")
                                or step.get("selector") or action)
                        hard_failures.append(f"step {i + 1} ({action}, {what}): {exc}")
                    i += 1
                emit(page)
            emit(page)
            _papers = job_papers.summary(steps, executed, papers_said)
            if _papers:
                captured["documents_in_erp"] = _papers
                log.append(_papers["value"])
            final_url = page.url
            # The whole page, not the top 800 pixels of it. A filed bill of entry or a
            # checklist runs well past one screen, and the part an operator needs to read is
            # as often below the fold as above it.
            shot = success_shot.get("png") or capture_success_shot(page)
            # KEEP the picture, don't just hand it back. The screenshot was returned in the
            # Submit response and nowhere else: the operator saw it once, and the moment the
            # page was reloaded - or the job opened later, or opened by anybody else - the
            # completed screen showed the picked TEXT and no picture at all. The whole point of
            # recording a "success screenshot" step is that somebody can look at what the ERP
            # ended up showing.
            #
            # Written as a PNG next to the job's other captured documents, NOT as base64 in the
            # jobs table - a screenshot per run per job would bloat it, which is why it was
            # never stored in the first place. It goes into `captured` the same way a captured
            # document does, so the existing download route serves it and the existing screen
            # renders it, with no new column and no migration.
            if shot and downloads_dir and keep_end_screenshot:
                try:
                    downloads_dir.mkdir(parents=True, exist_ok=True)
                    png = downloads_dir / "erp-success.png"
                    png.write_bytes(base64.b64decode(shot))
                    captured["erp_success_screenshot"] = {
                        "label": success_shot.get("label") or "The ERP screen at the end",
                        "value": "",
                        "kind": "image",
                        "description": "What the ERP was showing when the entry finished.",
                        "file": png.name,
                        # The recorded success-screenshot step's own eye toggle (see where
                        # success_shot["usage"] is set, above) - "both" (shown) when there
                        # was no such step to configure at all, e.g. this is the end-of-run
                        # fallback screenshot taken because the script never recorded one.
                        "usage": success_shot.get("usage") or "both",
                    }
                except Exception:  # noqa: BLE001 — a picture must never fail a run
                    logger.exception("could not save the success screenshot")
            # The run stopped somewhere unexpected. The log only knows which selector was
            # missing, which tells an operator nothing — the screen itself knows whether the
            # session expired, a validation message appeared, or the ERP is down. Read it
            # BEFORE closing the browser, and only when something actually went wrong.
            # Did every element-bound step actually run? Computed here (the same expression is
            # used further down for the failure reason) so the diagnosis can be taken while the
            # browser is still open.
            _element_steps = [
                k for k, s in enumerate(steps)
                if s.get("action") in ("click", "submit", "fill", "select", "autocomplete")
            ]
            _incomplete = bool([k for k in _element_steps if k not in executed])
            if parked_released:
                # No job ever arrived. Nothing was entered, nothing failed: the browser was
                # only ever holding a place. Never diagnose or report this as a failed entry.
                if not get_settings().browser_headless:
                    _safe_wait(page, 500)
                _safe_close(ctx, browser)
                return {"status": "parked_released", "final_url": page_url_safe(), "log": log,
                        "resumed": resumed, "checkpoint_saved": checkpoint_saved,
                        "reason": "The parked browser was released before a job arrived."}

            if not aborted and blocked is None and value_error is None and ended is None:
                # The checkpoint can be the final recorded step; the loop-top hook never fires
                # for it because `i` never gets past it inside the loop.
                i = len(steps)
                maybe_save_checkpoint()
            ai_diagnosis = ""
            # An import rejection is explained from the ERP's own table (erp_rejection), so
            # the screenshot read would only be a second, vaguer copy of it.
            if shot and ended is None and (value_error or blocked or aborted or _incomplete) \
                    and not (blocked or {}).get("rejection_text"):
                try:
                    from app.core.llm import describe_failure_screen

                    ai_diagnosis = describe_failure_screen(shot, log)
                    if ai_diagnosis:
                        log.append(f"AI read the final screen: {ai_diagnosis}")
                except Exception:  # noqa: BLE001
                    pass

            # ONE LAST LOOK AT THE SCREEN, while the browser is still open.
            #
            # The mid-run guard only ever runs when the dialog BLOCKS a click. A rejection that
            # blocks nothing - the script's remaining steps happen to miss it - was never
            # looked at, and the run went on to its success check, which asks only "did a job
            # number appear". The ERP hands that number out BEFORE the data goes in, so an
            # entry holding nothing still has one, and the job was reported submitted
            # (production 2026-11-25: MAA/AI/35112, 35113, 35118 - all `ok`, all empty).
            #
            # Costs one screen read on an otherwise successful run, and can only ever turn a
            # run the ERP itself refused into a failure the operator can act on.
            if blocked is None and value_error is None and ended is None:
                try:
                    leftover = _import_rejection(page)
                except Exception:  # noqa: BLE001 - never let the last look be what breaks a run
                    leftover = None
                if leftover:
                    blocked = _rejected_import_block(leftover, _import_rejection_raw(page))
                    log.append("STOPPED - the ERP's rejection was still on screen when the run "
                               f"finished: {leftover}")

            if not get_settings().browser_headless:
                _safe_wait(page, 3000)  # let the operator see the result before it closes
            # Always close, on every outcome — a left-open Chromium keeps rendering the page
            # and pegged this server's CPU at 100% once already.
            _safe_close(ctx, browser)

            # A field wouldn't keep its value even after 3 tries → the ERP doesn't have this
            # value (invalid lookup). Report as a failure naming the field and value.
            if value_error:
                return {
                    "status": "failed",
                    "final_url": final_url,
                    "log": log,
                    "screenshot": shot,
                    "reason": value_error.get("message") or (
                        f"Field '{value_error['field']}' rejected the value "
                        f"'{value_error['value']}' — the ERP doesn't have this value "
                        f"(re-entered {value_error['attempts']} times, it kept clearing)."
                    ),
                    "failed_steps": [value_error["field"]],
                    "failed_field": value_error.get("field_label"),
                    "failed_value": value_error.get("value"),
                    "captured": captured,
                    "ai_diagnosis": ai_diagnosis,
                    "resumed": resumed, "checkpoint_saved": checkpoint_saved,
                }

            # An end_run step stopped the run on purpose with its own outcome (the ERP already
            # has this job) - reported as that, never as a success or an ordinary failure.
            if ended:
                return {
                    "status": ended["outcome"],
                    "final_url": final_url,
                    "log": log,
                    "screenshot": shot,
                    "reason": ended["message"] or "Stopped by the script: " + ended["outcome"],
                    "captured": captured,
                    "ai_diagnosis": None,
                    "resumed": resumed, "checkpoint_saved": checkpoint_saved,
                }

            # The same alert raised by the very LAST step never reaches the top of the loop
            # again, so it is checked once more here. Without this, an entry whose emptiness
            # the ERP announced on the final screen would still be filed as a success.
            if empty_entry["text"] and blocked is None:
                blocked = _empty_entry_block(empty_entry["text"])
                log.append("STOPPED - the ERP says the entry has no products in it: "
                           + empty_entry["text"])
            # A must_see step that was the LAST one run never reached the loop-top check.
            if blocked is None and not aborted and ended is None:
                for _k in sorted(executed):
                    if _k not in must_see_checked and (steps[_k] or {}).get("must_see"):
                        must_see_checked.add(_k)
                        try:
                            blocked = _check_must_see(page, steps[_k], _k, log)
                        except Exception:  # noqa: BLE001 - page gone; the run's own checks decide
                            blocked = None
                        if blocked:
                            break

            # The form locked after entering a value → can't submit. Usually a DUPLICATE
            # (the record already exists). Report it as its own outcome, not a hard failure.
            if blocked:
                out = blocked.get("outcome")
                status = "duplicated" if out in ("duplicate", "blocked", "unknown") else "failed"
                return {
                    "status": status,
                    "final_url": final_url,
                    "log": log,
                    "screenshot": shot,
                    "reason": blocked.get("reason"),
                    "rejection_text": blocked.get("rejection_text"),
                    # Anything already read off the ERP is worth keeping even on a bad outcome.
                    "captured": captured,
                    "ai_diagnosis": ai_diagnosis,
                    "resumed": resumed, "checkpoint_saved": checkpoint_saved,
                }

            # Decide success vs failure. Failure = we ran out of time (stuck), or the
            # FINAL ERP action (the last element-bound recorded step, e.g. Submit) could
            # not be completed even after AI takeover. Steps legitimately skipped earlier
            # (e.g. login already done) don't fail the run as long as the final action ran.
            success_checkpoint = success_shot.get("step_index")
            last_action_done, unfinished = _last_action_done(steps, executed, success_checkpoint)
            # A step the Super Admin marked "this proves the entry succeeded" (the recorder's
            # "✓ Success" button, on ANY step - a click, a tab switch, a screenshot, a picked
            # value, not just get_text) must have genuinely happened, not merely been scheduled -
            # found live: the script can reach its own last recorded step (every element-bound
            # action "done") while the real ERP screen on show was a validation-error popup or
            # an unrelated dialog, with a marked step either never reached at all or (for a
            # picked value specifically) reading back nothing. A marked step that never ran
            # means the real confirmation this job actually went in never showed up - treated
            # as a failure the same way the final action itself not completing already is. An
            # assert_text step needs no extra check here - it already hard-fails the whole run
            # the moment it doesn't find its text (see the main loop above), marked or not.
            success_check_failed = None
            for k, s in enumerate(steps):
                if not s.get("is_success_check"):
                    continue
                if k not in executed:
                    success_check_failed = s
                    break
                if s.get("action") == "get_text":
                    name = s.get("capture_as") or s.get("field_label") or f"value_{k + 1}"
                    if not (captured.get(name) or {}).get("value"):
                        success_check_failed = s
                        break
            # Reaching the screenshot step at all means `aborted` was never true before it (the
            # loop would have stopped before getting there otherwise) - so an abort that fires
            # on one of the steps after the checkpoint is the same "already done, something
            # afterward broke" case, not a real failure either.
            if (aborted and success_checkpoint is None) or not last_action_done or success_check_failed is not None:
                # A run somebody stopped is not the same as one that broke, and the summary
                # must not accuse the ERP of failing when a person pressed the button.
                if stopped:
                    reason = ("Stopped by hand before it finished. Nothing after the last step "
                              "below was entered - check the ERP before re-running.")
                elif aborted:
                    # Before blaming a generic timeout, check whether the ERP is actually
                    # showing a concrete problem right now - a validation popup (SOFTLINK's own
                    # "Invalid Data Found: Sheet/Field/Description" dialog is exactly this
                    # shape) is very often WHY the next recorded step never found what it was
                    # looking for and the run sat there until the budget ran out. That is a
                    # real, fixable cause - far more useful to an operator than "it got stuck."
                    try:
                        stuck_errors = _validation_errors(page)
                    except Exception:  # noqa: BLE001
                        stuck_errors = []
                    if stuck_errors:
                        reason = ("The ERP didn't accept this entry: " + "; ".join(stuck_errors[:3])
                                  + ". Fix that, then press Retry.")
                    else:
                        reason = ("The web-entry got stuck and couldn't finish. Nothing on "
                                  "screen said why - check the screenshot below against the "
                                  "ERP, then press Retry.")
                elif success_check_failed is not None:
                    name = (success_check_failed.get("description")
                            or success_check_failed.get("field_label")
                            or success_check_failed.get("capture_as") or "the marked success step")
                    reason = (f"The marked success check ({name!r}) never came through - not "
                              "trusted as a genuine success.")
                else:
                    reason = ("Could not complete the ERP entry — a required step could not be "
                              "done, even with AI assistance.")
                if branch_session is not None and not stopped:
                    # On a branch login, a run that ends on the ERP's login page did not fail on
                    # its own account: the login dropped under it (expired, or someone else
                    # logged in as the branch's user). Say so, and the caller hands the login
                    # back to its keeper and runs this job again once it is live
                    # (branch_sessions.play_on_branch) instead of reporting a failed entry.
                    try:
                        on_login = any("/login" in (pg.url or "").lower() for pg in ctx.pages)
                    except Exception:  # noqa: BLE001
                        on_login = False
                    if on_login:
                        log.append("the branch login dropped during the entry - it will run again "
                                   "once the login is back")
                        return {"status": "failed", "session_lost": True, "stopped": False,
                                "log": log, "final_url": final_url, "screenshot": shot,
                                "reason": "The branch's ERP login dropped during the entry.",
                                "steps_done": len(executed), "steps_total": len(steps),
                                "captured": captured, "resumed": resumed, "checkpoint_saved": False}
                failed_steps = [
                    (success_check_failed.get("description") or success_check_failed.get("field_label")
                     or success_check_failed.get("capture_as") or "success check")
                ] if success_check_failed is not None else [
                    (steps[k].get("description") or steps[k].get("field_label") or steps[k].get("selector") or steps[k].get("action"))
                    for k in unfinished
                ]
                return {
                    "status": "stopped" if stopped else "failed",
                    "stopped": stopped,
                    "final_url": final_url,
                    "log": log,
                    "screenshot": shot,
                    "reason": reason,
                    "failed_steps": failed_steps,
                    # What actually got done before it ended - the summary the operator reads
                    # instead of counting log lines.
                    "steps_done": len(executed),
                    "steps_total": len(steps),
                    "captured": captured,
                    "ai_diagnosis": ai_diagnosis,
                    "resumed": resumed, "checkpoint_saved": checkpoint_saved,
                }
            if hard_failures:
                # The entry DID complete - the run reached the very last recorded step (the
                # success screenshot/check) regardless of a step failing somewhere along the
                # way, which almost always means the flow recovered on its own (the next step
                # found its footing again) and nothing is actually missing. Reported as a
                # clean "ok" - same as no step failing at all - with the failure detail kept
                # alongside purely as a diagnostic note, not something that blocks or alarms.
                return {
                    "status": "ok",
                    "final_url": final_url,
                    "log": log,
                    "screenshot": shot,
                    "captured": captured,
                    "failed_steps": hard_failures,
                    "reason": (
                        f"Completed - {len(hard_failures)} step(s) failed along the way but "
                        "the run recovered and reached the end: "
                        + " | ".join(hard_failures[:3])
                        + (" …" if len(hard_failures) > 3 else "")
                    ),
                    "ai_diagnosis": ai_diagnosis,
                    "resumed": resumed, "checkpoint_saved": checkpoint_saved,
                }
            return {"status": "ok", "final_url": final_url, "log": log,
                    "resumed": resumed, "checkpoint_saved": checkpoint_saved,
                    "screenshot": shot, "captured": captured}
    except Exception as exc:  # noqa: BLE001
        return {"status": "error", "error": str(exc), "log": log, "reason": f"Playback crashed: {exc}"}
    finally:
        # A run that claimed the login and then crashed before saving must not leave every
        # other job waiting out the full LOGIN_WAIT_SECONDS on a leader that is already gone.
        # Harmless when the session was published earlier - releasing twice is a no-op.
        if lease is not None:
            lease.release()
