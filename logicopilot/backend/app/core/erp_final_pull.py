"""Self-learning ERP, phase 2: read a job's FINAL data out of Live IMPEX Pro.

Its own script - not the ERP robot (browser.py), not the robot's login. It uses the read-only
explorer's spare login (LIVEIMPEX_EXPLORER_*), its login / logout and its request guards
(app/core/erp_explorer.py): every request from the job window goes through JobScreenGuard, which
lets only page loads, read calls, the session heartbeat and tab posts through.

The final data is the job's "Download Job Data" Excel, reached the way a person does it:
    job list -> double-click the job -> "Import/Export Data" -> "Excel Import/Export" -> Download Job Data
The same pop-up holds the Excel UPLOAD; that is never touched (no file is ever chosen, and its
button is never clicked).

Phase 2a, DISCOVER: open the job and the pop-up, record what is on it (button names, ids, what
each would call - never a field value), take screenshots, close the job without saving, log out.
With a dry click it also presses Download Job Data with EVERY request blocked, to see what it sends.

Phase 2b, DOWNLOAD: the dry click on SIT showed one multipart POST to
/Plugins/XLSXDownload/DownloadJobData carrying only FormKey, JobId, JobNo, TransType. Exactly one
such request is let through; the reply is kept when it is an Excel file (uploads/erp_learning/final),
read through the learning map, and saved as the job's FINAL snapshot when the Cargora job exists.
"""
from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from sqlalchemy.orm import Session

from app.core import erp_explorer as ex
from app.core.config import get_settings
from app.core.spare_login import NOT_SET, spare_settings
from app.models.erp_learning import ErpLearningRun

logger = logging.getLogger(__name__)

PULL_TIME_LIMIT_S = 420
# The two clicks that open the Excel pop-up in a Live IMPEX Pro job window (the same two the
# robot's recorded script uses). Both only show a window; anything else is never clicked.
POPUP_OPENERS = (("#btnShowWinImportJob", "Import/Export Data"), ("#dvPlgdefimpXLSXUpload", "Excel Import/Export"))
# An export job's window has the same menu item under another id (seen 27 Dec 2026, 154 export jobs).
EXPORT_ITEM = '[id^="dvPlgdef" i][id$="XLSXUpload" i]'
PORTAL_PROMPT = ex.ALREADY_LOGGED_IN
# The Excel pop-up's own page carries "Upload" in its address (Live IMPEX Pro:
# /Plugins/XLSXUpload/ImpUpload.aspx, ExpUpload.aspx for an export), so the job guard refuses even to LOAD it. Loading exactly
# these pages (GET, nothing sent) is the one exception; everything the page then sends - its Upload
# above all - still goes through JobScreenGuard.
POPUP_PAGE_LOADS = {"/plugins/xlsxupload/impupload.aspx", "/plugins/xlsxupload/expupload.aspx"}
# What "Download Job Data" sends (seen with a dry click on SIT, 3 Dec 2026): one multipart POST
# naming the job and nothing else. Phase 2b lets exactly ONE such request through, and only with
# these fields; Cargora keeps the reply itself when it is an Excel file.
DOWNLOAD_PATH = "/plugins/xlsxdownload/downloadjobdata"
DOWNLOAD_FIELDS = {"FormKey", "JobId", "JobNo", "TransType"}
DOWNLOAD_WAIT_S = 60
# Closing the job PROPERLY releases its lock (4S, 4 Dec 2026): the job screen's own Close button,
# found by id AND caption (Save, Save & Close, Save & New sit next to it and are never pressed).
CLOSE_BUTTON = ("#TaskButtons1_dvClose", "Close")
# Its question is answered OK only when it is about closing and says nothing of saving / changes.
CLOSE_PROMPT = re.compile(r"\bclose\b", re.I)
NOT_CLOSE = re.compile(r"\b(save|saving|update|change|changes|modif|discard|submit)", re.I)
# The requests Close sends to release the lock (learned with a dry close on SIT); empty = not
# learned yet, so Close is only pressed in record mode and the window is then shut.
CLOSE_CALLS: set[str] = {   # learned on SIT 2026-12-04 by a dry close of a real job (lock release only)
    "/modules/customclearing/import/impdoc/impdoc.aspx/docleanup",
    "/modules/customclearing/import/impdoc/impdoc.aspx/releaseform",
    "/modules/customclearing/import/impdoc/impdoc.aspx/releaseformsession",
    "/modules/customclearing/export/expdoc/expdoc.aspx/docleanup",         # the same lock release on an export job
    "/modules/customclearing/export/expdoc/expdoc.aspx/releaseform",
    "/modules/customclearing/export/expdoc/expdoc.aspx/releaseformsession",
}


def final_folder() -> Path:
    """Where pulled FINAL workbooks are kept (deleted after the retention by erp_learning.cleanup)."""
    return Path(get_settings().uploads_dir) / "erp_learning" / "final" / datetime.now(timezone.utc).strftime("%Y%m")


WINDOW_JOIN_S = 30 * 60          # the longest the main window waits for a helper window to finish


def start_windows(n: int, *, state: dict, list_url: str, mode: str, be_type: str, template_id, headless: bool,
                  next_job, on_job_done, bind=None, list_lock=None) -> list:
    """L3: start `n` helper windows on the main window's login. Each is its own browser started
    from the saved session (no login), in its own thread with its own database session, taking jobs
    from the same next_job until there are none. Returns [(thread, box)]; box["report"] when done."""
    import threading

    from sqlalchemy.orm import Session as _Session

    from app.db.session import SessionLocal

    out = []
    for i in range(2, n + 2):
        box: dict = {}

        def work(i=i, box=box) -> None:
            db2 = _Session(bind=bind) if bind is not None else SessionLocal()   # the main window's database
            try:
                box["report"] = run_final_pull(db2, mode=mode, be_type=be_type, discover=False, accept_portal_prompt=False,
                                               headless=headless, template_id=template_id, next_job=next_job,
                                               on_job_done=on_job_done,
                                               session={"state": state, "list_url": list_url, "window": i, "list_lock": list_lock})
            except Exception as exc:  # noqa: BLE001 - this window stops; the others go on
                logger.warning("learning window %s failed", i, exc_info=True)
                box["report"] = {"error": f"{type(exc).__name__}: {str(exc)[:300]}", "jobs": []}
            finally:
                db2.close()
        t = threading.Thread(target=work, name=f"learn-window-{i}", daemon=True)
        t.start()
        out.append((t, box))
    return out


def join_windows(helpers: list) -> list[dict]:
    """Wait for the helper windows; each one's report (error and jobs)."""
    reports = []
    for n, (t, box) in enumerate(helpers, start=2):
        t.join(WINDOW_JOIN_S)
        rep = box.get("report") or {"error": "the window did not finish in time", "jobs": []}
        reports.append({"window": n, "error": rep.get("error", ""), "run_id": rep.get("run_id"),
                        "jobs": rep.get("jobs") or []})
    return reports


def _safe(job_no: str) -> str:
    import re as _re
    return _re.sub(r"[^A-Za-z0-9._-]+", "_", job_no).strip("_")[:80] or "job"


def record_final(db: Session, path: str, job_no: str, *, template_id: str | None = None,
                 job_id: str | None = None) -> dict:
    """Read a pulled workbook through the learning map. When the Cargora job whose reference is this
    ERP job number exists, save it as that job's FINAL snapshot (kind "final", source "pulled").
    job_id: the job the learning run planned (its ERP number may be only in the job's captured ERP
    data, not its reference - 3 of 10 on production, 4 Dec); used first.
    template_id: read with this template's layout when no Cargora job is found (a trial)."""
    from app.core.erp_learning_map import read_as_fields
    from app.core.erp_rules import effective_config
    from app.models.erp_learning import ErpJobSnapshot
    from app.models.job import Job
    from app.models.template_group import TemplateGroup

    job = db.get(Job, job_id) if job_id else None
    if job is None:
        job = db.query(Job).filter(Job.reference == job_no).order_by(Job.created_at.desc()).first()
    grp = db.get(TemplateGroup, job.group_id if job else (template_id or ""))
    if grp is None or not grp.excel_config:
        return {"read": False, "why": "no Cargora job with this reference and no template given"}
    fields = read_as_fields(path, effective_config(grp))
    out = {"read": True, "template": grp.name, "job_fields": sum(1 for v in fields["job"].values() if v),
           "lines": {k: len(v) for k, v in fields["lines"].items()},
           "erp_only_sheets": sorted(fields["erp_only"]), "snapshot_id": ""}
    if job:
        snap = ErpJobSnapshot(tenant_id=job.tenant_id, job_id=job.id, kind="final", erp_name="Live IMPEX Pro",
                              erp_job_ref=job_no, source="pulled", file_path=str(path), fields=fields)
        db.add(snap)
        db.commit()
        out["snapshot_id"] = snap.id
    return out


def describe_request(req) -> dict:
    """A request as method, path, query keys and body field NAMES - never their values."""
    from urllib.parse import parse_qsl

    u = urlparse(req.url)
    out = {"method": req.method, "path": u.path, "query_keys": [k for k, _ in parse_qsl(u.query, keep_blank_values=True)],
           "content_type": (req.headers or {}).get("content-type", ""), "body_keys": [], "body_size": 0}
    try:
        body = req.post_data or ""
    except Exception:  # noqa: BLE001
        body = ""
    out["body_size"] = len(body)
    if "multipart/form-data" in out["content_type"]:
        import re as _re
        out["body_keys"] = _re.findall(r'name="([^"]+)"', body)[:80]
    elif body.lstrip().startswith("{"):
        try:
            out["body_keys"] = sorted(json.loads(body).keys())
        except ValueError:
            pass
    elif body:
        names = [k for k, _ in parse_qsl(body, keep_blank_values=True)]
        out["body_keys"] = [k for k in names if not k.startswith("__VIEWSTATE")][:80]
        out["event_target"] = next((v[:80] for k, v in parse_qsl(body, keep_blank_values=True) if k == "__EVENTTARGET"), "")
    return out


@dataclass
class PullGuard:
    """JobScreenGuard plus the one exception above."""

    job: ex.JobScreenGuard
    # dry click: while set, EVERY request is blocked and recorded (method, address, field names) -
    # nothing leaves the browser, so pressing a button shows what it would send and does nothing.
    record_only: list | None = None

    # download: armed for one press of Download Job Data - {"left": 1, "path": Path, "saved": "", ...}
    download: dict | None = None
    # closing: the job's Close was pressed - its lock-release requests (CLOSE_CALLS) may pass
    closing: bool = False

    def handle(self, route) -> None:
        req = route.request
        if (self.download is not None and req.method.upper() == "POST"
                and urlparse(req.url).path.lower() == DOWNLOAD_PATH):
            self._download(route, req)
            return
        if self.record_only is not None:
            if not ex.STATIC_FILE.search(urlparse(req.url).path):
                self.record_only.append(describe_request(req))
                route.abort()
            else:
                route.continue_()
            return
        if self.closing and urlparse(req.url).path.lower() in CLOSE_CALLS:
            self.job.parent.posts.append({"method": req.method, "url": ex._short_url(req.url), "allowed": True,
                                          "screen": "job", "why": "the job's Close (releases its lock)"})
            route.continue_()
            return
        if req.method.upper() == "GET" and urlparse(req.url).path.lower() in POPUP_PAGE_LOADS:
            self.job.parent.posts.append({"method": "GET", "url": ex._short_url(req.url), "allowed": True,
                                          "screen": "job", "why": "Excel pop-up page (view only)"})
            route.continue_()
            return
        self.job.handle(route)

    def _download(self, route, req) -> None:
        d = describe_request(req)
        dl = self.download
        asked = asked_job_no(req)
        dl["asked_job_no"] = asked
        if dl.get("strict") and dl.get("expect") and not same_job(asked, dl["expect"]):
            # L3: several windows share one login - the file must be THIS window's job
            dl["error"] = f"the download asked for job {asked or '(none)'}, not {dl['expect']} - refused"
            self.job.parent.blocked.append({"method": req.method, "url": d["path"], "screen": "job",
                                            "why": "download for another job"})
            route.abort()
            return
        if dl["left"] < 1 or not d["body_keys"] or not set(d["body_keys"]) <= DOWNLOAD_FIELDS:
            dl.setdefault("refused", []).append(d)
            self.job.parent.blocked.append({"method": req.method, "url": d["path"], "screen": "job",
                                            "why": "download request not as expected" if dl["left"] else "only one download"})
            route.abort()
            return
        dl["left"] -= 1
        self.job.parent.posts.append({"method": "POST", "url": d["path"], "allowed": True, "screen": "job",
                                      "why": "Download Job Data (the one allowed request)"})
        try:
            resp = route.fetch(timeout=DOWNLOAD_WAIT_S * 1000)
            body = resp.body()
            dl["status"], dl["bytes"] = resp.status, len(body)
            if resp.status == 200 and body[:2] == b"PK":          # an .xlsx is a zip
                dl["path"].parent.mkdir(parents=True, exist_ok=True)
                dl["path"].write_bytes(body)
                dl["saved"] = str(dl["path"])
            else:
                dl["not_excel"] = (resp.headers or {}).get("content-type", "")[:80]
            route.fulfill(response=resp)
        except Exception as exc:  # noqa: BLE001
            dl["error"] = f"{type(exc).__name__}: {str(exc)[:160]}"
            try:
                route.abort()
            except Exception:  # noqa: BLE001
                pass

# Every visible control in one frame: what it is and what it would call - for a button its own
# caption; for a text box only its name/id (never what is typed in it). For an onclick that names a
# function about downloading / exporting, that function's source (page code, not job data).
INSPECT_JS = r"""
() => {
  const vis = e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const btn = e => e.tagName === 'BUTTON' || ['button', 'submit', 'image', 'reset'].includes((e.type || '').toLowerCase());
  const out = [];
  for (const e of document.querySelectorAll('input, button, a, select, [onclick]')) {
    if (!vis(e) || out.length >= 200) continue;
    const onclick = (e.getAttribute('onclick') || '').slice(0, 400);
    const href = (e.getAttribute('href') || '');
    const item = {tag: e.tagName.toLowerCase(), type: (e.type || '').toLowerCase(), id: e.id || '',
                  name: e.getAttribute('name') || '', onclick,
                  href: href.startsWith('javascript') ? href.slice(0, 300) : (href ? '(link)' : ''),
                  form_action: (e.form && e.form.getAttribute('action') || '').split('?')[0].slice(0, 200)};
    item.caption = (btn(e) ? (e.value || e.innerText || e.title || '') : (e.tagName === 'A' ? (e.innerText || e.title || '') :
                   (e.title && e.title !== e.value ? e.title : ''))).trim().slice(0, 80);
    const fn = (onclick + ' ' + href).match(/([A-Za-z_$][\w$.]*)\s*\(/);
    if (fn && /download|export|jobdata|xls/i.test(onclick + href + item.caption)) {
      try { const f = fn[1].split('.').reduce((o, k) => o && o[k], window);
            if (typeof f === 'function') item.source = String(f).slice(0, 2000); } catch (x) {}
    }
    out.push(item);
  }
  const frames = [...document.querySelectorAll('iframe, frame')].map(f => (f.getAttribute('src') || '').split('?')[0].slice(0, 200));
  return {title: document.title || '', path: location.pathname, controls: out, frames};
}
"""


OPENER_INFO_JS = r"""
sel => { const e = document.querySelector(sel); if (!e) return null;
  const r = e.getBoundingClientRect(), cs = getComputedStyle(e);
  return {tag: e.tagName.toLowerCase(), onclick: (e.getAttribute('onclick') || '').slice(0, 400),
          visible: r.width > 0 && r.height > 0 && cs.visibility !== 'hidden' && cs.display !== 'none',
          caption: (e.innerText || e.value || '').trim().slice(0, 60)}; }
"""


def _frame_with(page, selector: str):
    for fr in page.frames:
        try:
            if fr.locator(selector).count():
                return fr
        except Exception:  # noqa: BLE001 - a frame that went away
            continue
    return None


def _inspect(page) -> list[dict]:
    out = []
    for fr in page.frames:
        try:
            got = fr.evaluate(INSPECT_JS)
        except Exception as exc:  # noqa: BLE001
            got = {"error": f"{type(exc).__name__}: {str(exc)[:120]}"}
        got["frame"] = urlparse(fr.url or "").path
        out.append(got)
    return out


def _open_job_window(list_page, ctx, job_no: str):
    """Double-click the job's row in the list, as a person does. Returns the job window, or raises."""
    fr = next((f for f in list_page.frames if f.evaluate(
        "j => !![...document.querySelectorAll('td')].find(td => td.innerText.trim() === j)", job_no)), None)
    if fr is None:
        raise LookupError("the job is not in the list")
    fr.evaluate("""j => { const td = [...document.querySelectorAll('td')].find(t => t.innerText.trim() === j);
                          td.setAttribute('data-cargora-job', '1'); }""", job_no)
    with ctx.expect_page(timeout=25_000) as info:
        fr.locator("[data-cargora-job]").first.dblclick()
    return info.value


DOWNLOAD_CAPTION = "Download Job Data"
HANDLERS_JS = r"""
cap => { const b = [...document.querySelectorAll('input[type=button], input[type=submit], button')]
                  .find(e => (e.value || e.innerText || '').trim() === cap);
  if (!b) return null;
  const out = {onclick_prop: b.onclick ? String(b.onclick).slice(0, 1500) : '', jquery: []};
  try { const ev = window.jQuery && jQuery._data(b, 'events');
        for (const t in (ev || {})) for (const h of ev[t]) out.jquery.push(t + ': ' + String(h.handler).slice(0, 2000)); } catch (x) {}
  return out; }
"""


PRESS_JS = r"""
cap => { const b = [...document.querySelectorAll('input[type=button], input[type=submit], button')]
                  .find(e => (e.value || e.innerText || '').trim() === cap);
  if (!b) return false; b.click(); return true; }
"""


def dry_click_download(job, ctx, report: dict) -> dict:
    """Press "Download Job Data" with every request blocked and recorded: shows what it would send,
    sends nothing. Only this one button, only in the Excel pop-up page."""
    out: dict = {"pressed": False, "requests": [], "downloads": [], "windows": [], "dialogs_before": len(report["dialogs"])}
    fr = next((f for f in job.frames if urlparse(f.url or "").path.lower() in POPUP_PAGE_LOADS), None)
    if fr is None:
        out["error"] = "the Excel pop-up page is not loaded"
        return out
    try:
        out["handlers"] = fr.evaluate(HANDLERS_JS, DOWNLOAD_CAPTION)
    except Exception as exc:  # noqa: BLE001
        out["handlers"] = {"error": str(exc)[:120]}
    guard: PullGuard = report["_job_guard"]
    before = set(ctx.pages)
    job.on("download", lambda d: out["downloads"].append(d.suggested_filename))
    guard.record_only = out["requests"]
    try:
        out["pressed"] = bool(fr.evaluate(PRESS_JS, DOWNLOAD_CAPTION))
        job.wait_for_timeout(5000)
    except Exception as exc:  # noqa: BLE001
        out["error"] = f"{type(exc).__name__}: {str(exc)[:160]}"
    finally:
        guard.record_only = None
    for p in [x for x in ctx.pages if x not in before]:
        out["windows"].append(urlparse(p.url or "").path)
        try:
            p.close(run_before_unload=False)
        except Exception:  # noqa: BLE001
            pass
    out["dialogs"] = report["dialogs"][out.pop("dialogs_before"):]
    return out


def close_job(job, report: dict, *, record: bool = False) -> dict:
    """Press the job screen's own Close so the ERP releases the job's lock. record=True: every
    request is blocked and recorded instead (a dry close, to learn CLOSE_CALLS). Never presses any
    other button; a question about saving is answered Cancel (see the dialog handler)."""
    out: dict = {"pressed": False, "mode": "record" if record else "allow", "requests": []}
    if not record and not CLOSE_CALLS:
        out["skipped"] = "Close's requests not learned yet"
        return out
    selector, caption = CLOSE_BUTTON
    fr = _frame_with(job, selector)
    if fr is None:
        out["error"] = "no Close button"
        return out
    text = (fr.evaluate("sel => { const e = document.querySelector(sel); return e ? (e.value || e.innerText || '') : ''; }",
                        selector) or "").strip()
    if text != caption:
        out["error"] = f"the button reads {text[:30]!r}, not {caption!r}"
        return out
    guard: PullGuard = report["_job_guard"]
    report["_closing"] = True
    if record:
        guard.record_only = out["requests"]
    else:
        guard.closing = True
    d0 = len(report["dialogs"])
    try:
        try:
            fr.locator(selector).first.click(timeout=3_000)
            out["pressed"] = "mouse"
        except Exception:  # noqa: BLE001 - covered (the Excel pop-up sits over it): fire its own click handler
            out["pressed"] = "script" if fr.evaluate("sel => { const e = document.querySelector(sel); if (!e) return false; "
                                                     "e.click(); return true; }", selector) else False
        for _ in range(20):
            if job.is_closed():
                break
            job.wait_for_timeout(500)
    except Exception as exc:  # noqa: BLE001 - the window may close while waiting
        if not job.is_closed():
            out["error"] = f"{type(exc).__name__}: {str(exc)[:160]}"
    finally:
        guard.record_only = None
        guard.closing = False
        report["_closing"] = False
    out["closed_by_erp"] = job.is_closed()
    out["dialogs"] = report["dialogs"][d0:]
    return out


def asked_job_no(req) -> str:
    """The job number a Download Job Data request asks for (its JobNo form field), or ""."""
    try:
        body = req.post_data or ""
    except Exception:  # noqa: BLE001
        return ""
    m = re.search(r'name="JobNo"\r?\n\r?\n([^\r\n]*)', body)
    return m.group(1).strip() if m else ""


def same_job(asked: str, expect: str) -> bool:
    """Is the job a download asked for the job the window opened? Same number (spaces and case
    aside), or just its running number (BLR/AI/3798/26-27 -> 3798)."""
    a, e = re.sub(r"\s+", "", asked or "").upper(), re.sub(r"\s+", "", expect or "").upper()
    if not a or not e:
        return False
    return a == e or (a.isdigit() and a in e.split("/"))


def download_job_data(job, report: dict, target: Path, fast: bool = False, expect: str = "",
                      strict: bool = False) -> dict:
    """Press "Download Job Data" once with the guard armed for its one request; wait for the file.
    fast (L1): the file is already written when the loop ends, so only a short pause follows."""
    guard: PullGuard = report["_job_guard"]
    fr = next((f for f in job.frames if urlparse(f.url or "").path.lower() in POPUP_PAGE_LOADS), None)
    if fr is None:
        return {"error": "the Excel pop-up page is not loaded"}
    guard.download = {"left": 1, "path": target, "saved": "", "expect": expect, "strict": strict}
    dl = guard.download
    try:
        dl["pressed"] = bool(fr.evaluate(PRESS_JS, DOWNLOAD_CAPTION))
        deadline = time.time() + DOWNLOAD_WAIT_S
        while dl["pressed"] and time.time() < deadline and not (dl["saved"] or dl.get("error") or dl.get("not_excel")
                                                                  or dl.get("refused")):
            job.wait_for_timeout(250 if fast else 500)
        job.wait_for_timeout(300 if fast else 1500)
    finally:
        guard.download = None
    out = {k: (str(v) if isinstance(v, Path) else v) for k, v in dl.items() if k != "path"}
    if not dl["saved"] and not out.get("error"):
        out["error"] = "no Excel came back"
    return out


def popup_ready(job) -> bool:
    """The Excel pop-up page is loaded in the job window and shows its Download Job Data button."""
    for f in job.frames:
        if urlparse(f.url or "").path.lower() in POPUP_PAGE_LOADS:
            try:
                return bool(f.evaluate("cap => document.readyState === 'complete' && "
                                       "!![...document.querySelectorAll('input[type=button], input[type=submit], button')]"
                                       ".find(e => (e.value || e.innerText || '').trim() === cap)", DOWNLOAD_CAPTION))
            except Exception:  # noqa: BLE001
                return False
    return False


def discover_popup(job, ctx, folder: Path, stamp: str, report: dict, *, dry_click: bool = False,
                   inspect: bool = True, fast: bool = False) -> dict:
    """Open the Excel pop-up in an open job window with the two opener clicks only, then (inspect)
    record it. fast (L1, the batch download only): after the second click, wait until the pop-up's
    Download button is there instead of fixed pauses."""
    out: dict = {"steps": [], "windows": [], "screens": [], "screenshots": []}
    before = set(ctx.pages)
    for n, (selector, label) in enumerate(POPUP_OPENERS):
        fr = _frame_with(job, selector)
        if fr is None and n == 1:
            selector = EXPORT_ITEM
            fr = _frame_with(job, selector)
        step = {"click": label, "selector": selector}
        if fr is None:
            step["error"] = "not on the screen"
            out["steps"].append(step)
            break
        try:
            step["element"] = fr.evaluate(OPENER_INFO_JS, selector)
        except Exception:  # noqa: BLE001
            pass
        b0 = len(report["_guard"].blocked)
        try:
            # Import/Export Data shows a small menu that closes again: its item is clicked at once.
            fr.locator(selector).first.click(timeout=4_000)
            step["clicked"] = "mouse"
        except Exception as exc:  # noqa: BLE001
            step["mouse_error"] = str(exc).split("\n")[0][:160]
            try:
                # the item exists but is hidden (the menu closed): fire its own click handler - what
                # the mouse click on it does. Only ever for the two openers.
                fr.evaluate("sel => document.querySelector(sel).click()", selector)
                step["clicked"] = "script"
            except Exception as exc2:  # noqa: BLE001
                step["error"] = f"{type(exc2).__name__}: {str(exc2)[:160]}"
        if fast and n > 0:
            step["ready"] = ex.wait_until(job, lambda: popup_ready(job), 25)
            job.wait_for_timeout(300)
        else:
            job.wait_for_timeout(600 if n == 0 else 4000)
        step["blocked"] = report["_guard"].blocked[b0:]
        out["steps"].append(step)
        if step.get("error"):
            break
    if not fast:
        ex._settle(job, 3000)
    if not inspect:
        return out
    if dry_click and not any(st.get("error") for st in out["steps"]):
        out["dry_click"] = dry_click_download(job, ctx, report)
    shot = folder / f"{stamp}-job-popup.png"
    job.screenshot(path=str(shot), full_page=True)
    out["screenshots"].append(str(shot))
    out["screens"].append({"window": "job", "frames": _inspect(job)})
    for n, extra in enumerate([p for p in ctx.pages if p not in before and not p.is_closed()], 1):
        try:
            extra.wait_for_load_state("domcontentloaded", timeout=15_000)
        except Exception:  # noqa: BLE001
            pass
        ex._settle(extra, 2000)
        xshot = folder / f"{stamp}-popup-window{n}.png"
        try:
            extra.screenshot(path=str(xshot), full_page=True)
            out["screenshots"].append(str(xshot))
        except Exception:  # noqa: BLE001
            pass
        out["windows"].append(urlparse(extra.url or "").path)
        out["screens"].append({"window": f"new window {n}", "frames": _inspect(extra)})
    return out


def run_final_pull(db: Session, *, job_no: str = "", jobs: list[dict] | None = None, mode: str = "Air",
                   module: str = "Customs - IMP", older_than_days: int = 2, span_days: int = 30, be_type: str = "",
                   discover: bool = True, accept_portal_prompt: bool = False, dry_click: bool = False,
                   dry_close: bool = False, end_other_session: bool = False, headless: bool = True,
                   template_id: str | None = None, url: str | None = None, user: str | None = None,
                   password: str | None = None, branch: str | None = None, show_me=None, progress=None,
                   next_job=None, on_job_done=None, windows: int = 1, session: dict | None = None,
                   lock_key: str = "", branch_session: dict | None = None, search_job_no: bool = False,
                   save_final: bool = True) -> dict:
    """Log in with the spare explorer user and, for each job: find it in the job list, open it
    read-only, open its Excel pop-up, then either record the pop-up (discover) or press Download Job
    Data (the one request allowed) and keep the Excel as the job's FINAL data; close the job with its
    own Close (releases the lock); finally log out. Returns the report (also written to
    uploads/erp_learning/pull/<stamp>/report.json and logged as an ErpLearningRun).

    job_no: one job (empty with discover = the list's first job); its results are at the report's top
    level. jobs: a batch [{"job_no": ..., "age_days": n}] in ONE login (download only); age_days narrows
    the list's date range to that job's day. Results in report["jobs"]. A job that does not close
    properly stops the batch.

    accept_portal_prompt: answer OK when opening the pop-up asks "You have logged in from another web
    portal, kill the other session?" - that is the spare user's own other session. Off = Cancel.
    dry_click: also press "Download Job Data" with EVERY request blocked and recorded (what it would
    send - addresses and field names, no values); nothing reaches the ERP.
    dry_close: press the job's own Close with every request blocked and recorded (to learn what
    releases the lock); the window is then shut. Otherwise Close is pressed for real once
    CLOSE_CALLS is learned.
    show_me: phase 8.3 - a step (app/core/erp_screen_tasks.show_me_step) run in the open job instead
    of the Excel pop-up: tab clicks along a work path, outlines and labels drawn on top, a screenshot.
    Nothing is typed or downloaded; the job is closed with its own Close as always.
    next_job / on_job_done (the learning queue, L2 2026-12-04): instead of a fixed `jobs` list, ask
    next_job() for each job after the login ({"job_no", "age_days", ...}; None = no more) and tell
    on_job_done(item, result) as each one finishes - its FINAL snapshot is already saved then.
    windows (L3): with next_job, this many browser windows share the ONE login - the others start
    from this window's saved session (start_windows), take jobs from the same next_job, and never
    log in or out; only this window logs out, after all of them have finished.
    session: such a helper window - {"state": storage state, "list_url": the job list} - no login,
    no logout, no run lock; a sign-out request is blocked so it can never end the shared login.
    lock_key (L5): a borrowed lane's own run lock (another ERP user); "" = the spare user's.
    branch_session (Step 4, 6 Dec 2026): {"state", "url"} - a branch login kept on by its keeper
    (app/core/branch_sessions.py) for ERP submissions. Opened from its saved state: NO login, NO
    logout, every sign-out blocked, "kill the other session?" never answered OK - the submissions'
    session is never ended. A login page instead of the ERP means the session dropped (SESSION_LOST).
    search_job_no (OOC quotation read, 15 Dec 2026): one job - also type its number in the list's Job No
    search, so a job on a busy day's later page is still found. With next_job, show_me runs on each job of
    the queue in ONE login (OOC quotation read robot, 16 Dec 2026) - its result is on_job_done's
    result["show_me"].
    save_final=False (Cargora Brain, 26 Dec 2026), with next_job: keep the file only, no FINAL snapshot."""
    feeder = next_job is not None
    if feeder:
        jobs = jobs or []
    batch = jobs is not None
    if batch and (discover or not (jobs or feeder)):
        raise ValueError("a batch downloads, and needs at least one job")
    if show_me is not None and (discover or (not job_no and not feeder)):
        raise ValueError("show me is for one job by its number, or a queue (next_job) - never discover")
    if not batch and not discover and not job_no:
        raise ValueError("downloading needs the job number")
    st = spare_settings(db)
    url = url or st.liveimpex_explorer_url
    user = user or st.liveimpex_explorer_user
    password = password or st.liveimpex_explorer_password
    branch = (branch if branch is not None else st.liveimpex_explorer_branch).strip()
    if session is None and branch_session is None and not (url and user and password):
        raise RuntimeError(f"{NOT_SET} (not all set)")
    shared = session is not None or branch_session is not None or (feeder and windows > 1)   # several windows on one login
    import threading
    from contextlib import nullcontext as _no_lock

    list_lock = ((session or {}).get("list_lock") or threading.Lock()) if shared else _no_lock()
    if shared:
        accept_portal_prompt = False           # never answer "kill the other session?" with OK

    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    folder = Path(st.uploads_dir) / "erp_learning" / "pull" / stamp
    folder.mkdir(parents=True, exist_ok=True)
    if branch_session is not None and branch_session.get("name"):
        stamp = f"{stamp}-{_safe(branch_session['name'])}"     # several branches may read in the same second
        folder = Path(st.uploads_dir) / "erp_learning" / "pull" / stamp
        folder.mkdir(parents=True, exist_ok=True)
    if session is not None:
        stamp = f"{stamp}-w{session.get('window', 2)}"
        folder = Path(st.uploads_dir) / "erp_learning" / "pull" / stamp
        folder.mkdir(parents=True, exist_ok=True)
    run = ErpLearningRun(kind="show_me" if show_me is not None else "pull", status="running", started_at=datetime.now(timezone.utc), counts={}, report={})
    db.add(run)
    db.commit()
    guard = ex.RequestGuard()
    report: dict = {"run_id": run.id, "mode": "show_me" if show_me is not None else "discover" if discover else "download", "job_no": job_no, "login": "",
                    "logged_out": False, "dialogs": [], "portal_prompt": "", "job": {}, "popup": {},
                    "blocked_requests": [], "non_get_requests": [], "error": "", "_guard": guard}
    todo = list(jobs) if batch else [{"job_no": job_no, "age_days": None}]
    results: list[dict] = []
    started = time.time()

    from playwright.sync_api import sync_playwright

    from contextlib import nullcontext

    def _route(handler):
        """With several windows on one login, no window may sign out but the main one at its very
        end: everything else that would end the session is blocked."""
        if not shared:
            return handler

        def handle(route):
            if session is None and branch_session is None and report.get("_signing_out"):
                return handler(route)
            words = ex.url_words(route.request.url)
            if {"sign", "out"} <= words or {"log", "out"} <= words or words & {"logout", "logoff", "signout"}:
                guard.blocked.append({"method": route.request.method, "url": ex._short_url(route.request.url),
                                      "why": "sign-out blocked: the login is shared by the other windows"})
                return route.abort()
            return handler(route)
        return handle

    # one run at a time per ERP login: the spare user's lock is shared with the screen-map explorer;
    # a borrowed lane (L5, lock_key) has its own
    lock_dir = Path(st.uploads_dir) / ("erp_screen_map" if not lock_key else f"erp_learning/lanes/{lock_key}")
    lock = ex._run_lock(lock_dir) if session is None and branch_session is None else nullcontext()
    with lock:                                 # one run at a time on the spare login (helpers share it)
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=headless, args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"])
            ctx = browser.new_context(viewport=ex.VIEWPORT, user_agent=ex.USER_AGENT, ignore_https_errors=True,
                                      accept_downloads=False,
                                      **({"storage_state": session["state"]} if session is not None else
                                         {"storage_state": branch_session["state"]} if branch_session is not None else {}))
            ctx.set_default_timeout(15_000)
            ctx.route("**/*", _route(guard.handle))
            page = ctx.new_page()

            def _dialog(d):
                msg = (d.message or "")[:200]
                accept = False
                if report.get("_signing_out") and d.type == "confirm" and ex.SIGN_OUT_PROMPT.search(msg):
                    accept = True
                elif (report.get("_closing") and d.type == "confirm" and CLOSE_PROMPT.search(msg)
                      and not NOT_CLOSE.search(msg)):
                    accept = True                          # "Are you sure you want to close the form?"
                elif (d.type == "confirm" and PORTAL_PROMPT.search(msg) and report.get("_in_popup")
                      and accept_portal_prompt and not report.get("_portal_ok")):
                    report["portal_prompt"] = report["portal_prompt"] or f"accepted: {msg}"
                    report["_portal_ok"] = True                # once per job (reset when the next job opens)
                    accept = True
                elif (d.type == "confirm" and PORTAL_PROMPT.search(msg) and end_other_session
                      and not report.get("session_ended") and not report.get("_in_popup")):
                    report["session_ended"] = msg
                    accept = True
                report["dialogs"].append({"type": d.type, "message": msg, "answer": "ok" if accept else "cancel"})
                try:
                    d.accept() if accept else d.dismiss()
                except Exception:  # noqa: BLE001
                    pass
            page.on("dialog", _dialog)

            def _new_tab(p):
                p.on("dialog", _dialog)
                if report.get("_job_guard"):
                    p.route("**/*", _route(report["_job_guard"].handle))
            ctx.on("page", _new_tab)

            def _one(item: dict, list_page) -> dict:
                """One job's cycle. Always tries to close the job, even after an error."""
                jno = item["job_no"]
                jr: dict = {"job_no": jno, "job": {}, "popup": {}, "error": "",
                            "job_id": (item["_item"].get("job_id") if isinstance(item.get("_item"), dict) else None)
                            or item.get("job_id")}
                report["_portal_ok"] = False
                jstamp = f"{stamp}-{len(results) + 1:02d}"
                job = None
                # L1 (2026-12-04): the batch download waits for exact things, not fixed pauses or
                # "page is quiet"; discover / show me keep their slower, careful waits.
                # (the quotation read says so itself: show_me.fast, 25 Dec 2026).
                fast = (item.get("age_days") is not None and not discover
                        and (show_me is None or getattr(show_me, "fast", False)))
                t0 = time.time()
                timing: dict = {}
                jr["timing"] = timing
                report["_open_job_no"] = jno           # a show_me step checks the open screen is this job

                def _mark(step: str, since=[t0]) -> None:  # noqa: B006 - a running clock for this job
                    now = time.time()
                    timing[step] = round(now - since[0], 1)
                    since[0] = now
                try:
                    # L3 (SIT, 4 Dec): Live IMPEX keeps ONE job list per login - two windows searching at
                    # once got each other's results ("the job is not in the list"). So the windows search
                    # and open their job one at a time; pop-up, download and close stay parallel.
                    with list_lock:
                        if item.get("age_days") is not None:
                            # By the job number too: the list shows one page of 25, newest first, so an
                            # older job of a busy day is on a later page (seen on production, 4 Dec).
                            listing = ex.pick_jobs(list_page, mode=mode, older_than_days=max(int(item["age_days"]) - 7, 0),
                                                   span_days=21, pick=5, be_type=be_type, job_no=jno, fast=fast)
                            jr["list"] = {k: listing.get(k) for k in ("date_range", "rows_found", "job_no_search", "error",
                                                                       "found_in_list")}
                            _mark("list")
                        if time.time() - started > PULL_TIME_LIMIT_S * max(1, len(results) + 1 if feeder else len(todo)):
                            raise TimeoutError("time limit reached")
                        job = _open_job_window(list_page, ctx, jno)
                        job.route("**/*", _route(report["_job_guard"].handle))
                        jr["job"]["opened"] = True
                        job.wait_for_load_state("domcontentloaded", timeout=30_000)
                    if fast:
                        # ready = the Import/Export Data button is on a fully loaded page
                        sel = POPUP_OPENERS[0][0]
                        ex.wait_until(job, lambda: any(
                            f.evaluate("s => document.readyState === 'complete' && !!document.querySelector(s)", sel)
                            for f in job.frames), 25)
                        job.wait_for_timeout(500)
                    else:
                        ex._settle(job, 3000)
                        shot = folder / f"{jstamp}-job.png"     # fast: a screenshot only when a job fails
                        job.screenshot(path=str(shot), full_page=True)
                        jr["job"]["screenshot"] = str(shot)
                    _mark("open")
                    report["_in_popup"] = True
                    if show_me is not None:
                        report["_in_popup"] = False
                        jr["show_me"] = show_me(job, ctx, folder, jstamp, report)
                    elif discover:
                        jr["popup"] = discover_popup(job, ctx, folder, jstamp, report, dry_click=dry_click)
                    else:
                        jr["popup"] = discover_popup(job, ctx, folder, jstamp, report, inspect=False, fast=fast)
                        _mark("popup")
                        if any(st_.get("error") for st_ in jr["popup"]["steps"]):
                            raise RuntimeError("the Excel pop-up did not open")
                        target = final_folder() / f"{_safe(jno)}_{stamp}.xlsx"
                        jr["download"] = download_job_data(job, report, target, fast=fast, expect=jno, strict=shared)
                        _mark("download")
                        if jr["download"].get("error"):
                            raise RuntimeError(f"download: {jr['download']['error']}")
                except Exception as exc:  # noqa: BLE001 - reported; the job is still closed
                    logger.warning("final pull failed for %s", jno, exc_info=True)
                    jr["error"] = f"{type(exc).__name__}: {str(exc)[:300]}"
                    try:
                        eshot = folder / f"{jstamp}-error.png"
                        (job if job is not None and not job.is_closed() else list_page).screenshot(path=str(eshot), full_page=True)
                        jr["error_screenshot"] = str(eshot)
                    except Exception:  # noqa: BLE001
                        pass
                finally:
                    report["_in_popup"] = False
                    if job is not None and not job.is_closed():
                        for extra in [x for x in ctx.pages if x not in (page, list_page, job) and not x.is_closed()]:
                            try:                           # a pop-up window first, so the job screen is on top
                                extra.close(run_before_unload=False)
                            except Exception:  # noqa: BLE001
                                pass
                        try:
                            jr["close"] = close_job(job, report, record=dry_close)
                        except Exception as exc:  # noqa: BLE001
                            jr["close"] = {"error": f"{type(exc).__name__}: {str(exc)[:160]}"}
                        if not job.is_closed():
                            try:                           # Close not learned / did not work: shut, never saved
                                job.close(run_before_unload=False)
                            except Exception:  # noqa: BLE001
                                pass
                    jr["job"]["closed"] = job is None or job.is_closed()
                    _mark("close")
                    timing["total"] = round(time.time() - t0, 1)
                return jr

            mod_page = None
            helpers: list = []
            try:
                if branch_session is not None:
                    # a branch login kept on for ERP submissions: already logged in - never log in here
                    guard.logged_in = True
                    report["login"] = "branch session"
                    page.goto(branch_session.get("url") or url, wait_until="domcontentloaded", timeout=30_000)
                    if "/login" in (page.url or "").lower():
                        raise RuntimeError("SESSION_LOST: the branch login has dropped - handed back to its keeper")
                    page = ex.pick_home_page(ctx, page)
                    mod = ex.open_module(page, ctx, ex.capture_page(page), module)
                    if not mod.get("captured"):
                        raise RuntimeError(f"module {module!r} did not open: {mod.get('error', '')}")
                    mod_page = mod["page"]
                elif session is None:
                    ok, why = ex.do_login(page, url, user, password, guard, branch=branch, report=report)
                    report["login"] = "ok" if ok else why
                    if not ok:
                        raise RuntimeError("The spare user is logged in somewhere else - stopped, nothing ended"
                                           if why == "ALREADY_LOGGED_IN" else f"Login failed: {why}")
                    page = ex.pick_home_page(ctx, page)
                    mod = ex.open_module(page, ctx, ex.capture_page(page), module)
                    if not mod.get("captured"):
                        raise RuntimeError(f"module {module!r} did not open: {mod.get('error', '')}")
                    mod_page = mod["page"]
                else:
                    # a helper window: already logged in (the main window's session) - open the job
                    # list and check it really is there before taking any job
                    guard.logged_in = True
                    report["login"] = "shared"
                    page.goto(session["list_url"], wait_until="domcontentloaded", timeout=30_000)
                    other = "Sea" if mode.lower() == "air" else "Air"
                    if not ex.wait_until(page, lambda: ex._find_select(page, options_all=(mode, other))[1] is not None, 20):
                        raise RuntimeError("the job list did not open in this window (the shared login did not carry over)")
                    mod_page = page
                report["_job_guard"] = PullGuard(ex.JobScreenGuard(guard))
                if feeder and session is None and windows > 1:
                    # the job list itself (often a frame inside the module page) - the helpers open it directly
                    lfr, _sel = ex._find_select(mod_page, options_all=(mode, "Sea" if mode.lower() == "air" else "Air"))
                    list_url = (lfr.url if lfr is not None and lfr.url and lfr.url != "about:blank" else mod_page.url)
                    report["list_url"] = urlparse(list_url).path
                    helpers = start_windows(windows - 1, state=ctx.storage_state(), list_url=list_url, mode=mode,
                                            be_type=be_type, template_id=template_id, headless=headless,
                                            next_job=next_job, on_job_done=on_job_done, bind=db.get_bind(), list_lock=list_lock)
                    report["windows"] = windows
                if not batch:
                    listing = ex.pick_jobs(mod_page, mode=mode, older_than_days=older_than_days,
                                           span_days=span_days, pick=5, be_type=be_type,
                                           job_no=job_no if search_job_no else "")
                    report["list"] = {k: listing.get(k) for k in ("mode", "date_range", "rows_found", "error")}
                    report["list"]["jobs_seen"] = [j.get("job_no") for j in listing.get("picked", [])]
                    if not job_no:                     # discover: any job of the list shows the pop-up
                        job_no = report["job_no"] = todo[0]["job_no"] = (report["list"]["jobs_seen"] or [""])[0]
                        if not job_no:
                            raise LookupError("no job in the list to open")
                def _items():
                    if not feeder:
                        yield from todo
                        return
                    while True:                        # the learning queue: one job at a time
                        it = next_job()
                        if it is None:
                            return
                        yield it

                for n, item in enumerate(_items()):
                    if progress:                       # Skill Studio shows "downloading 2 of 5: BLR/AI/..."
                        progress({"step": "download", "job": item["job_no"], "done": n, "total": len(todo)})
                    jr = _one(item, mod_page)
                    results.append(jr)
                    if feeder:
                        # saved now, not after logout: a restart never loses a downloaded job
                        if (jr.get("download") or {}).get("saved") and not jr["error"]:
                            try:
                                jr["final"] = {"skipped": "the file only"} if not save_final else record_final(
                                    db, jr["download"]["saved"], jr["job_no"], template_id=template_id, job_id=jr.get("job_id"))
                            except Exception as exc:  # noqa: BLE001
                                db.rollback()
                                jr["final"] = {"error": f"{type(exc).__name__}: {str(exc)[:200]}"}
                        try:
                            on_job_done(item, jr)
                        except Exception:  # noqa: BLE001 - the queue's bookkeeping never stops the ERP visit
                            logger.warning("learning queue: on_job_done failed", exc_info=True)
                    if progress:
                        progress({"step": "download", "job": item["job_no"], "done": n + 1, "total": len(todo),
                                  "last": {"job": item["job_no"],                 # downloaded = the file is saved; it
                                           "ok": bool((jr.get("download") or {}).get("saved")) and not jr.get("error"),
                                           "error": (jr.get("error") or "")[:120],
                                           "seconds": (jr.get("timing") or {}).get("total")}})   # a snapshot after logout
                    if not jr["job"]["closed"] or (not dry_close and (jr.get("close") or {}).get("error")):
                        report["error"] = f"{item['job_no']}: the job did not close properly - batch stopped"
                        break
            except Exception as exc:  # noqa: BLE001 - reported; the user is still logged out
                logger.warning("final pull failed", exc_info=True)
                report["error"] = report["error"] or f"{type(exc).__name__}: {str(exc)[:300]}"
                try:
                    eshot = folder / f"{stamp}-error.png"
                    page.screenshot(path=str(eshot), full_page=True)
                    report["error_screenshot"] = str(eshot)
                except Exception:  # noqa: BLE001
                    pass
            finally:
                report["_in_popup"] = False
                for p in list(ctx.pages):                 # anything still open: shut, never saved
                    if p is page or p is mod_page or p.is_closed():
                        continue
                    if results or report["job"].get("opened"):
                        try:
                            p.close(run_before_unload=False)
                        except Exception:  # noqa: BLE001
                            pass
                if helpers:                            # the others finish before the shared login ends
                    report["window_reports"] = join_windows(helpers)
                    for h in report["window_reports"]:
                        results.extend(h.get("jobs") or [])
                report["_signing_out"] = True
                if guard.logged_in and session is None and branch_session is None:
                    try:
                        report["logged_out"] = any(ex.do_logout(t) for t in [page] + [x for x in ctx.pages if x is not page]
                                                   if not t.is_closed())
                    except Exception:  # noqa: BLE001
                        report["logged_out"] = False
                report["blocked_requests"] = guard.blocked
                report["non_get_requests"] = guard.posts
                try:
                    ctx.close()
                    browser.close()
                except Exception:  # noqa: BLE001
                    pass
    for k in ("_guard", "_job_guard", "_open_job_no", "_signing_out", "_in_popup", "_closing", "_portal_ok"):
        report.pop(k, None)
    for jr in results:
        if (jr.get("download") or {}).get("saved") and not jr["error"] and "final" not in jr:
            try:
                jr["final"] = record_final(db, jr["download"]["saved"], jr["job_no"], template_id=template_id,
                                           job_id=jr.get("job_id"))
            except Exception as exc:  # noqa: BLE001 - the file is kept; reading can be run again
                jr["final"] = {"error": f"{type(exc).__name__}: {str(exc)[:200]}"}
    if batch:
        report["jobs"] = results
    elif results:
        one = results[0]
        report["error"] = report["error"] or one["error"]
        for k in ("job", "popup", "download", "close", "final", "error_screenshot", "show_me"):
            if k in one:
                report[k] = one[k]
    (folder / "report.json").write_text(json.dumps(report, indent=2))
    run.status = "failed" if report["error"] else "done"
    run.finished_at = datetime.now(timezone.utc)
    run.error = report["error"][:2000]
    run.counts = {"jobs": len(results), "downloaded": sum(1 for r in results if (r.get("download") or {}).get("saved")),
                  "snapshots": sum(1 for r in results if (r.get("final") or {}).get("snapshot_id")),
                  "blocked": len(report["blocked_requests"])}
    run.report = {"folder": str(folder), "mode": report["mode"],
                  "jobs": [{"job_no": r["job_no"], "error": r["error"][:200],
                            "file": (r.get("download") or {}).get("saved", ""),
                            "snapshot_id": (r.get("final") or {}).get("snapshot_id", "")} for r in results]}
    if show_me is not None:
        run.report.update({"job_no": report["job_no"], "task": getattr(show_me, "task", ""),
                           "show_me": report.get("show_me") or {}, "close": report.get("close") or {}})
    db.commit()
    report["folder"] = str(folder)
    return report
