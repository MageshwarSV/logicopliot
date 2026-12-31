"""The ERP job register's robot: reads Live IMPEX's Pending Jobs and Completed Jobs reports itself.

With the spare read-only login, or on the branch logins already logged in (branch_reads.py, a switch) (the learning lane's user, and the same run lock, so it never runs at
the same time as a learning run): Reports > Custom Clearing > Pending Jobs, date = the days asked,
Branch = Check All, Generate, Show: All - the result table is read with the register's own reader
(erp_job_register.read_report), then Completed Jobs the same way, then log out. Rows go to
erp_job_register.save_rows (source "robot").

Since 31 Dec 2026 (Senthil's way) the report's own "Export to Excel" is used: up to EXCEL_DAYS days and every
branch in one Generate - 21 days, 4,966 jobs, about a minute, where one day and one branch at a time took half an
hour. If the Excel does not come or misses a job the page shows, the run reads the old way, day by day.

Read only. The request guard blocks every data-changing post as always; the one exception is the
report's own Generate button (its post names "generate") and its Export to Excel, allowed ONLY while the
robot stands on a report screen it opened itself. Built 6 Dec 2026 from screenshots of the screens - the Reports screens
are not in the ERP screen map yet - so a run that cannot find a step saves a screenshot and the page's
HTML in its folder (uploads/erp_learning/register/<stamp>/) to finish the step from evidence.

Started from Skill Studio > ERP job register ("Read from Live IMPEX") or by the schedule (off by
default): the website writes a "requested" run, the ERP server's learning scheduler runs it.
"""
from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qsl, urlparse

from sqlalchemy.orm import Session

from app.core import erp_explorer as ex

logger = logging.getLogger(__name__)

KIND = "register"
REPORTS = {"pending": "Pending Jobs", "completed": "Completed Jobs"}
DATE_BOX = re.compile(r"^\s*\d{2}\.\d{2}\.\d{2}\s*-\s*\d{2}\.\d{2}\.\d{2}\s*$")
STEP_WAIT_S = 30
EXCEL_DAYS = 31            # the days asked for in one Excel
EXCEL_GAP = 7              # days read before between two that are not: read again with them, not a report of their own
EXCEL_WAIT_S = 120
FIRST_LOGIN = "chennai"    # its report lists every branch (Bangalore's leaves Chennai out): asked first
CAP = 200                  # Live IMPEX shows at most this many rows in one report
# A branch-day that reaches CAP is read again in four pieces with the report's own filters
# (Trans Mode: B any, A air, S sea; Job Type: A all, I import, E export) - seen 6 Dec 2026: Chennai
# had more than 200 jobs on busy days and Sea Import was the part cut off
SPLITS = (("A", "I", "Air Import"), ("A", "E", "Air Export"), ("S", "I", "Sea Import"), ("S", "E", "Sea Export"))


@dataclass
class ReportGuard(ex.RequestGuard):
    """The usual guard, plus: while on_report is set, a post blocked ONLY for naming "generate" (the
    report's Generate button) goes through; while on_export is set, the report's Export to Excel (a post to
    its list printer with act_type "e" and nothing else). Everything else stays blocked."""

    on_report: bool = False
    on_export: bool = False

    def handle(self, route) -> None:
        req = route.request
        if self.on_report and req.method.upper() == "POST":
            allowed, _ = ex.request_verdict(req.method, req.url, self.logged_in)
            try:
                body = req.post_data or ""
            except Exception:  # noqa: BLE001
                body = ""
            ok, why = ex.postback_verdict(body)
            if allowed and not ok and why.replace("form post names ", "").strip() == "generate":
                if len(self.posts) < 300:
                    self.posts.append({"method": req.method, "url": ex._short_url(req.url), "allowed": True,
                                       "why": "the report's Generate (read only)"})
                route.continue_()
                return
        if self.on_export and req.method.upper() == "POST" and is_excel_post(req):
            allowed, _ = ex.request_verdict(req.method, req.url, self.logged_in)
            if allowed:
                if len(self.posts) < 300:
                    self.posts.append({"method": req.method, "url": ex._short_url(req.url), "allowed": True,
                                       "why": "the report's Export to Excel (read only)"})
                route.continue_()
                return
        super().handle(route)


def is_excel_post(req) -> bool:
    """The post Live IMPEX's "Export to Excel" sends (seen 31 Dec 2026): LIDBListPrinter.aspx with exactly these
    three fields and act_type "e"."""
    try:
        fields = dict(parse_qsl(req.post_data or "", keep_blank_values=True))
    except Exception:  # noqa: BLE001
        return False
    return (urlparse(req.url).path.lower().endswith("/lidblistprinter.aspx") and fields.get("act_type") == "e"
            and set(fields) == {"submitbutton", "myhdn", "act_type"})


def _frames(page):
    return [page] + [f for f in page.frames if f is not page.main_frame]


def _js_click_text(target, text: str, *, exact: bool = True) -> bool:
    """Click the first element whose own text is `text` (links, menu items, buttons; hidden lists too)."""
    try:
        return bool(target.evaluate(
            """([t, exact]) => {
                // the real control first (a link or button), never the table cell around it (seen 6 Dec 2026:
                // a click on the <td> around "Check All" did not run the link's own action)
                const txt = e => (e.tagName === 'INPUT' ? e.value : e.innerText || '').replace(/\u00a0/g, ' ').trim();
                let hit = null;
                for (const sel of ['a', 'input[type=button],input[type=submit],button', 'span', 'li', 'label', 'div', 'td']) {
                    hit = [...document.querySelectorAll(sel)].find(e => exact ? txt(e) === t : txt(e).includes(t));
                    if (hit) break;
                }
                if (!hit) return false;
                hit.scrollIntoView({block: 'center'}); hit.click(); return true;
            }""", [text, exact]))
    except Exception:  # noqa: BLE001
        return False


def _click_anywhere(page, text: str) -> bool:
    """A real mouse click on the menu item titled / reading `text` (Live IMPEX's left menu is
    <li class="menuChild"><span title="Pending Jobs">: a script click did not open the report -
    found on its first real run, 6 Dec 2026); a script click only as the fallback."""
    for fr in page.frames:
        for sel in (f'span[title="{text}"]', f'[title="{text}"]'):
            try:
                loc = fr.locator(sel)
                if loc.count() and loc.first.is_visible():
                    loc.first.click(timeout=5000)
                    return True
            except Exception:  # noqa: BLE001
                continue
        try:
            loc = fr.get_by_text(text, exact=True)
            if loc.count() and loc.first.is_visible():
                loc.first.click(timeout=5000)
                return True
        except Exception:  # noqa: BLE001
            pass
    for fr in page.frames:
        if _js_click_text(fr, text):
            return True
    return False


def _report_frame(page):
    """The frame holding the report's filters (it has a Generate button) - in any window of the
    session: Live IMPEX may open a report in a window of its own, as it does a job."""
    try:
        frames = [f for pg in page.context.pages for f in pg.frames]
    except Exception:  # noqa: BLE001
        frames = list(page.frames)
    for fr in frames:
        try:
            if fr.evaluate("() => [...document.querySelectorAll('input,button,a')].some(e => "
                           "((e.value || e.innerText || '').trim()) === 'Generate')"):
                return fr
        except Exception:  # noqa: BLE001
            continue
    return None


def _evidence(page, folder: Path, name: str) -> None:
    try:
        page.screenshot(path=str(folder / f"{name}.png"), full_page=True)
    except Exception:  # noqa: BLE001
        pass
    for i, fr in enumerate(page.frames):
        try:
            (folder / f"{name}-frame{i}.html").write_text(fr.content(), encoding="utf-8")
        except Exception:  # noqa: BLE001
            continue


def _wait_rows(fr, page, timeout_s: float = 60) -> None:
    """Until the report shows job rows (a cell with an ERP job number) or says it has none."""
    end = time.time() + timeout_s
    while time.time() < end:
        try:
            if fr.evaluate("""() => [...document.querySelectorAll('td,a')].some(e =>
                    /^[A-Z]{2,5}\\/[A-Z]{1,4}\\/\\w+\\/\\d{2}-\\d{2}$/.test((e.innerText || '').trim()))
                || /no record|no data/i.test(document.body.innerText || '')"""):
                return
        except Exception:  # noqa: BLE001 - the page is reloading after the post
            pass
        ex._settle(page, 1000)


class StopRequested(Exception):
    """A person pressed Stop on the run: the robot ends at the next branch (it still logs out)."""


def read_one_report(page, guard: ReportGuard, kind: str, date_from: date, date_to: date, folder: Path,
                    warnings: list[str] | None = None, on_rows=None, should_stop=None, skip_days=(),
                    on_day=None, pick=None, before=None) -> list[dict]:
    """Open one report and read every job of the days: as Excel, many days and branches at once; the days no Excel
    came for one day and one branch at a time (the ERP shows at most CAP rows per report). Reads that reach CAP
    are noted in `warnings`.
    pick(branches): which of the report's branches to read here (several branch logins share the work).
    before(): called before every Generate (on a branch login: an ERP entry goes first)."""
    warnings = warnings if warnings is not None else []

    title = REPORTS[kind]
    opened = _click_anywhere(page, title)          # the menu may already be open
    for step in ("Reports", "Custom Clearing", "Custom Clearing"):   # open (or re-open a toggled) menu, then try again
        if opened:
            break
        _click_anywhere(page, step)
        ex._settle(page, 800)
        opened = _click_anywhere(page, title)
    if not opened:
        _evidence(page, folder, f"{kind}-menu")
        raise RuntimeError(f'"{title}" was not found under Reports > Custom Clearing')
    fr = None
    deadline = time.time() + STEP_WAIT_S
    while fr is None and time.time() < deadline:
        ex._settle(page, 700)
        fr = _report_frame(page)
    if fr is None:
        _evidence(page, folder, f"{kind}-screen")
        try:
            for n, other in enumerate(page.context.pages[1:], start=1):   # any other window, too
                _evidence(other, folder, f"{kind}-screen-window{n}")
        except Exception:  # noqa: BLE001
            pass
        raise RuntimeError(f'the "{title}" screen did not show its Generate button')
    branches = fr.evaluate("() => [...document.querySelectorAll('input[type=checkbox][name*=\"chkLstBranch\"]')].map(c => c.value)") or []
    if not branches:
        _evidence(fr.page, folder, f"{kind}-branch")
        raise RuntimeError("the report shows no branch list")
    if pick is not None:
        branches = pick(branches)
    # Live IMPEX shows at most CAP rows per report (seen 6 Dec 2026: 5 Dec alone, every branch, stopped at
    # 200) - so one day and one branch at a time, each well under it; a read that still reaches CAP is flagged
    out: list[dict] = []
    seen: set[str] = set()
    skip_days = set(skip_days or ())
    for lo, hi in spans(date_from, date_to, skip_days) if branches else ():
        if should_stop is not None and should_stop():
            raise StopRequested()
        if before is not None:
            before()
        try:
            rows = _read_excel(fr, page, guard, folder, kind, lo, hi, branches)
        except Exception as exc:  # noqa: BLE001 - the old way below reads these days and the later ones
            logger.warning("%s %s - %s: no Excel, read day by day", kind, lo, hi, exc_info=True)
            warnings.append(f"{title} {lo:%d.%m.%y} - {hi:%d.%m.%y}: no Excel ({str(exc)[:200]}) - read day by day")
            break
        rows = [r for r in rows if r["erp_job_no"] not in seen and (r["job_date"] is None or lo <= r["job_date"] <= hi)]
        seen.update(r["erp_job_no"] for r in rows)
        out += rows
        if on_rows is not None and rows:
            on_rows(kind, rows)
        for n in range((hi - lo).days + 1):
            d = lo + timedelta(days=n)
            if d not in skip_days:
                skip_days.add(d)
                if on_day is not None:
                    on_day(kind, d)
    day = date_from
    while day <= date_to:
        if day in skip_days:                       # read fully before: never again (6 Dec 2026)
            day += timedelta(days=1)
            continue
        day_rows: list[dict] = []
        for b in branches:
            if should_stop is not None and should_stop():
                if on_rows is not None and day_rows:
                    on_rows(kind, day_rows)        # the part of the day already read is kept
                raise StopRequested()
            if before is not None:
                before()
            _set_date(fr, day, day, folder, kind)
            _only_branch(fr, b, folder, kind)
            rows = _generate_and_read(fr, page, guard, folder, f"{kind}-{day:%Y%m%d}-{b.replace(' ', '_')}")
            if len(rows) >= CAP:
                rows = rows + _read_in_pieces(fr, page, guard, folder, kind, title, day, b, warnings, before)
            for r in rows:
                if r["erp_job_no"] not in seen and (r["job_date"] is None or date_from <= r["job_date"] <= date_to):
                    seen.add(r["erp_job_no"])
                    out.append(r)
                    day_rows.append(r)
        if on_rows is not None and day_rows:
            on_rows(kind, day_rows)                # saved now: a long run stopped later keeps every day read
        if on_day is not None:
            on_day(kind, day)                      # this report has every branch of the day
        day += timedelta(days=1)
    try:                                            # a report in its own window: close it, so the next
        for other in list(page.context.pages):      # report is never read from this one
            if other is not page and not other.is_closed():
                other.close(run_before_unload=False)
    except Exception:  # noqa: BLE001
        pass
    return out


def _set_filter(fr, mode: str, job_type: str) -> None:
    """The report's Trans Mode and Job Type boxes (sent with the next Generate; no reload of their own)."""
    got = fr.evaluate("""([m, t]) => {
        const a = document.getElementById('ddlMode'), b = document.getElementById('ddlJobType');
        if (!a || !b) return null;
        a.value = m; b.value = t;
        return [a.value, b.value];
    }""", [mode, job_type])
    if got != [mode, job_type]:
        raise RuntimeError(f"the report's Trans Mode / Job Type could not be set to {mode}/{job_type}: {got}")


def _set_sort(fr, by: str) -> None:
    """The report's "Sort by" box: J = Job No, P = Party (sent with the next Generate)."""
    fr.evaluate("(v) => { const s = document.getElementById('ddlSortBy'); if (s) s.value = v; }", by)


def missing_by_number(rows: list[dict]) -> int:
    """Live IMPEX numbers jobs in order per branch and type (MAA/AI/04512/26-27): the numbers between a
    day's first and last that were not read. (A cancelled job leaves a gap too, so it is "about".)"""
    nums: dict[str, set[int]] = {}
    for r in rows:
        parts = str(r.get("erp_job_no") or "").split("/")
        if len(parts) >= 3 and parts[2].isdigit():
            nums.setdefault("/".join(parts[:2]), set()).add(int(parts[2]))
    return sum(max(v) - min(v) + 1 - len(v) for v in nums.values() if v)


def _read_in_pieces(fr, page, guard, folder: Path, kind: str, title: str, day: date, branch: str,
                    warnings: list[str], before=None) -> list[dict]:
    """A branch-day that reached CAP, read again as Air/Sea x Import/Export. Each piece must hold only its
    own shipment type (else the filter was not applied - noted, its rows still kept once). Filters are
    put back to Any/All afterwards."""
    out: list[dict] = []
    try:
        for mode, jt, stream in SPLITS:
            if before is not None:
                before()
            _set_filter(fr, mode, jt)
            _set_date(fr, day, day, folder, kind)
            _only_branch(fr, branch, folder, kind)
            got = _generate_and_read(fr, page, guard, folder, f"{kind}-{day:%Y%m%d}-{branch.replace(' ', '_')}-{mode}{jt}")
            if len(got) >= CAP:                    # one type alone over the limit (Chennai Air Import):
                _set_sort(fr, "P")                 # the same piece sorted by Party shows another 200
                try:
                    _set_filter(fr, mode, jt)
                    _set_date(fr, day, day, folder, kind)
                    _only_branch(fr, branch, folder, kind)
                    more = _generate_and_read(fr, page, guard, folder,
                                              f"{kind}-{day:%Y%m%d}-{branch.replace(' ', '_')}-{mode}{jt}-party")
                finally:
                    _set_sort(fr, "J")
                have = {r["erp_job_no"] for r in got}
                got = got + [r for r in more if r["erp_job_no"] not in have]
            other = [r for r in got if r.get("stream") and r["stream"] != stream]
            if other:
                warnings.append(f"{title} {day:%d %b} {branch} {stream}: the ERP sent {len(other)} other jobs - "
                                f"its filter may not have worked")
            gap = missing_by_number(got) if len(got) >= CAP else 0
            if gap:
                warnings.append(f"{title} {day:%d %b} {branch} {stream}: {len(got)} read, about {gap} job numbers "
                                f"between the first and last not read - the ERP's 200-row limit")
            out += got
    finally:
        try:
            _set_filter(fr, "B", "A")
        except Exception:  # noqa: BLE001
            pass
    return out


def spans(date_from: date, date_to: date, skip_days=()) -> list[tuple[date, date]]:
    """The days to read as a few ranges of at most EXCEL_DAYS days, each beginning and ending with a day to read."""
    out: list[tuple[date, date]] = []
    for n in range((date_to - date_from).days + 1):
        d = date_from + timedelta(days=n)
        if d in skip_days:
            continue
        if out and (d - out[-1][1]).days <= EXCEL_GAP + 1 and (d - out[-1][0]).days < EXCEL_DAYS:
            out[-1] = (out[-1][0], d)
        else:
            out.append((d, d))
    return out


def _read_excel(fr, page, guard: ReportGuard, folder: Path, kind: str, lo: date, hi: date, branches: list[str]) -> list[dict]:
    """The days and branches in one Generate, then the report's own Excel. Raises when the file does not come, misses
    a job the page shows, or could be cut off at CAP."""
    from app.core.erp_job_register import read_report

    name = f"{kind}-{lo:%Y%m%d}-{hi:%Y%m%d}"
    _set_date(fr, lo, hi, folder, kind)
    _only_branches(fr, branches, folder, kind)
    shown = {r["erp_job_no"] for r in _generate_and_read(fr, page, guard, folder, name)}
    data, file_name = _export(fr, page, guard)
    try:
        rows = read_report(data, file_name)
        missing = shown - {r["erp_job_no"] for r in rows}
        if missing:
            raise RuntimeError(f"{len(missing)} job(s) on the page are not in the Excel")
        if len(rows) == CAP:
            raise RuntimeError(f"exactly {CAP} jobs - it may be cut off")
    except Exception:
        (folder / f"{name}-excel{Path(file_name).suffix[:6]}").write_bytes(data)      # kept to see why
        raise
    return rows


def _export(fr, page, guard: ReportGuard) -> tuple[bytes, str]:
    """Click the report's "Export to Excel" icon and take the file: (its bytes, its name)."""
    got: list = []
    ctx = page.context
    before = list(ctx.pages)

    def take(d) -> None:                             # a plain function: Playwright cannot hook a list's own append
        got.append(d)

    def hook(p) -> None:
        p.on("download", take)

    for p in before:
        hook(p)
    ctx.on("page", hook)                            # the file may come through a window of its own
    guard.on_export = True
    try:
        if not fr.evaluate("() => { const a = document.getElementById('ToolBarsCtrl1_dvExport'); if (!a) return false;"
                           " a.click(); return true; }"):
            raise RuntimeError("the report has no Export to Excel icon")
        end = time.time() + EXCEL_WAIT_S
        while not got and time.time() < end:
            page.wait_for_timeout(300)
        if not got:
            raise RuntimeError(f"no file came within {EXCEL_WAIT_S} seconds")
        if got[0].failure():
            raise RuntimeError(f"the file did not come: {got[0].failure()}")
        return Path(got[0].path()).read_bytes(), got[0].suggested_filename or "report.csv"
    finally:
        guard.on_export = False
        ctx.remove_listener("page", hook)
        for p in before:
            p.remove_listener("download", take)
        for p in list(ctx.pages):
            if p not in before:
                try:
                    p.close(run_before_unload=False)
                except Exception:  # noqa: BLE001
                    pass


def _set_date(fr, date_from: date, date_to: date, folder: Path, kind: str) -> None:
    """The report's job date. The Date box is READ-ONLY (<input id="dtDocDate_dtrange" readonly>): the
    range is posted as the box AND hidden fields that must agree with it (start / end "Y,M,D,0,0,0", the
    text "01-Dec-2026 to 05-Dec-2026", the range type) - the box alone made the ERP fail (6 Dec 2026)."""
    lo, hi = f"{date_from:%d.%m.%y}", f"{date_to:%d.%m.%y}"
    hidden = {"start": f"{date_from.year},{date_from.month},{date_from.day},0,0,0",
              "end": f"{date_to.year},{date_to.month},{date_to.day},0,0,0",
              "text": f"{date_from:%d-%b-%Y} to {date_to:%d-%b-%Y}"}
    got = fr.evaluate(
        """([lo, hi, hid]) => {
            const box = [...document.querySelectorAll('input[id$="_dtrange"]')][0];   // the job date (first range box)
            if (!box) return {err: 'no date range box'};
            const p = box.id.replace(/_dtrange$/, '');
            box.value = lo + ' - ' + hi; box.title = box.value;
            const set = (n, v) => { const e = document.getElementById(p + '_' + n); if (e) e.value = v; };
            set('hdnStartDate', hid.start); set('hdnEndDate', hid.end);
            set('hdnDateRangeString', hid.text); set('hdnRangeType', 'Custom');
            return {after: box.value};
        }""", [lo, hi, hidden])
    if not isinstance(got, dict) or got.get("err") or (got.get("after") or "").replace(" ", "") != f"{lo}-{hi}":
        _evidence(fr.page, folder, f"{kind}-date")
        raise RuntimeError(f"the report's Date could not be set to {lo} - {hi}: {got}")


def _only_branch(fr, branch: str, folder: Path, kind: str) -> None:
    """Exactly one branch ticked."""
    _only_branches(fr, [branch], folder, kind)


def _only_branches(fr, names: list[str], folder: Path, kind: str) -> None:
    """Exactly these branches ticked: the list's UnCheck All link, then their boxes (their own actions fill
    the hidden list of branch ids the server reads); the branch box's own hidden value is set to match."""
    got = fr.evaluate(
        """(names) => {
            const un = document.getElementById('CustomBranch_UnchkAll');
            if (un) un.click();
            const boxes = [...document.querySelectorAll('input[type=checkbox][name*="chkLstBranch"]')];
            boxes.forEach(c => { if (c.checked !== names.includes(c.value)) c.click(); });
            const ids = (document.getElementById('MultiBranchSelector_hdnSelectedID') || {}).value || '';
            const text = (document.getElementById('MultiBranchSelector_hdnSelectedText') || {}).value || '';
            const cbHidden = document.getElementById('ob_CbBranchLstHidden');
            const cbText = document.getElementById('ob_CbBranchLstTextbox');
            if (cbHidden && ids) cbHidden.value = ids;
            if (cbText && text) cbText.value = text;
            return {ticked: boxes.filter(c => c.checked).map(c => c.value), ids, text};
        }""", list(names))
    ids = [i for i in ((got or {}).get("ids") or "").split(",") if i.strip()]
    if not got or sorted(got.get("ticked") or []) != sorted(names) or len(ids) > len(names) or (len(names) > 1 and len(ids) != len(names)):
        _evidence(fr.page, folder, f"{kind}-branch")
        raise RuntimeError(f"branch {', '.join(names)} alone could not be chosen: {got}")


def _generate_and_read(fr, page, guard: ReportGuard, folder: Path, name: str) -> list[dict]:
    """Press Generate, wait until the page has really reloaded (a marker set before is gone), switch the
    list to every row if it is in pages, and read it."""
    from app.core.erp_job_register import read_report

    guard.on_report = True
    try:
        fr.evaluate("""() => {
            window.__cargoraBefore = 1; window.__cargoraDone = false;
            try {                                   // an ASP.NET partial update (UpdatePanel) tells when it ends
                const prm = Sys.WebForms.PageRequestManager.getInstance();
                if (!window.__cargoraHooked) { prm.add_endRequest(() => { window.__cargoraDone = true; }); window.__cargoraHooked = true; }
            } catch (e) {}
        }""")
        if not _js_click_text(fr, "Generate"):
            raise RuntimeError("the Generate button could not be pressed")
        _wait_reload(fr, page)
        mode = (fr.evaluate("() => ((document.getElementById('dblistReport_lnkbtnListMode') || {}).innerText || '').trim()") or "")
        if mode == "All":                          # "Show:" offers the other mode: "All" = the list is in pages
            fr.evaluate("""() => {
            window.__cargoraBefore = 1; window.__cargoraDone = false;
            try {                                   // an ASP.NET partial update (UpdatePanel) tells when it ends
                const prm = Sys.WebForms.PageRequestManager.getInstance();
                if (!window.__cargoraHooked) { prm.add_endRequest(() => { window.__cargoraDone = true; }); window.__cargoraHooked = true; }
            } catch (e) {}
        }""")
            _js_click_text(fr, "All")
            _wait_reload(fr, page)
    finally:
        guard.on_report = False
    html = fr.content()
    try:
        return read_report(html.encode("utf-8"), f"{name}.html")
    except ValueError:                             # no job table at all: keep the page to see why
        (folder / f"{name}.html").write_text(html, encoding="utf-8")
        return []


def _wait_reload(fr, page, timeout_s: float = 300) -> None:
    # Five minutes (14 Dec 2026): the 06:00 read of a whole day, every branch, failed three mornings
    # running at two minutes ("the report did not answer") - Live IMPEX builds that report slowly.
    # Plain short waits (25 Dec 2026): waiting for "the network is quiet" ran its full 10 seconds every time on
    # a page that keeps polling - 42 seconds a report instead of 3. The check below is exact by itself.
    end = time.time() + timeout_s
    while time.time() < end:
        try:
            if fr.evaluate("() => (!window.__cargoraBefore || window.__cargoraDone === true) && document.readyState === 'complete'"):
                page.wait_for_timeout(800)
                return
        except Exception:  # noqa: BLE001 - the page is reloading
            pass
        page.wait_for_timeout(500)
    raise RuntimeError(f"the report did not answer within {round(timeout_s / 60)} minutes")


def read_reports_from_erp(date_from: date, date_to: date, *, folder: Path, headless: bool = True, on_rows=None,
                          should_stop=None, skip_days=(), on_day=None, kinds=None) -> dict:
    """Log in with the spare user, read both reports (or only `kinds`), log out. {"pending": rows, "completed": rows, "report": {...}}."""
    from playwright.sync_api import sync_playwright

    from app.core.spare_login import NOT_SET, spare_settings

    st = spare_settings()
    if not (st.liveimpex_explorer_url and st.liveimpex_explorer_user and st.liveimpex_explorer_password):
        raise RuntimeError(NOT_SET)
    guard = ReportGuard()
    out: dict = {"report": {"login": "", "blocked": [], "steps": []}}
    with ex._run_lock(Path(st.uploads_dir) / "erp_screen_map"):     # never beside a learning run
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=headless, args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"])
            ctx = browser.new_context(viewport=ex.VIEWPORT, user_agent=ex.USER_AGENT, ignore_https_errors=True,
                                      accept_downloads=True)          # the report's Excel
            ctx.set_default_timeout(15_000)
            ctx.route("**/*", guard.handle)
            page = ctx.new_page()
            def _dialog(d) -> None:
                # Only the spare user's own old session gets OK ("logged in from another web portal,
                # kill the other session?" - the spare user is Cargora's alone, as for learning);
                # every other question is answered Cancel
                from app.core.erp_final_pull import PORTAL_PROMPT

                msg = d.message or ""
                out["report"].setdefault("dialogs", []).append(msg[:200])
                try:
                    d.accept() if d.type == "confirm" and PORTAL_PROMPT.search(msg) else d.dismiss()
                except Exception:  # noqa: BLE001
                    pass
            page.on("dialog", _dialog)
            try:
                ok, why = ex.do_login(page, st.liveimpex_explorer_url, st.liveimpex_explorer_user,
                                      st.liveimpex_explorer_password, guard,
                                      branch=(st.liveimpex_explorer_branch or "").strip())
                out["report"]["login"] = "ok" if ok else why
                if not ok:
                    raise RuntimeError(f"Login failed: {why}")
                page = ex.pick_home_page(ctx, page)
                out["report"]["warnings"] = []
                for kind in (kinds or REPORTS):
                    out[kind] = read_one_report(page, guard, kind, date_from, date_to, folder, out["report"]["warnings"],
                                                on_rows=on_rows, should_stop=should_stop, skip_days=skip_days,
                                                on_day=on_day)
                    out["report"]["steps"].append(f"{kind}: {len(out[kind])} rows")
            finally:
                out["report"]["blocked"] = guard.blocked[:50]
                try:
                    if guard.logged_in:
                        ex.do_logout(page)
                except Exception:  # noqa: BLE001
                    pass
                try:
                    ctx.close()
                    browser.close()
                except Exception:  # noqa: BLE001
                    pass
    return out


def read_reports_on_branches(logins: list[dict], date_from: date, date_to: date, *, folder: Path, headless: bool = True,
                             on_rows=None, should_stop=None, skip_days=(), on_day=None, kinds=None) -> dict:
    """The same reports read on the branch logins that are already logged in (branch_reads.py): no login, no
    logout. The report has its own branch list, so one login may cover every branch; another login is opened
    only for a branch none before it showed. A day counts as read once no login is left to ask."""
    from playwright.sync_api import sync_playwright

    from app.core import branch_reads as br

    kinds = list(kinds or REPORTS)
    logins = sorted(logins, key=lambda b: b["branch"].strip().casefold() != FIRST_LOGIN)       # the others keep their order
    out: dict = {**{k: [] for k in kinds}, "report": {"login": "branch logins", "blocked": [], "steps": [], "warnings": [],
                                                      "branches": {}}}
    rep = out["report"]
    covered: dict[str, set[str]] = {k: set() for k in kinds}
    if not logins:
        raise RuntimeError("No branch login is switched on: SaaS Admin > ERP Script Management > Branch logins")

    def left(kind: str, after: int) -> bool:
        return any(b["branch"].casefold() not in covered[kind] for b in logins[after:])

    not_now: br.NotNow | None = None
    for i, bs in enumerate(logins):
        todo = [k for k in kinds if not covered[k] or bs["branch"].casefold() not in covered[k]]
        if not todo:
            continue
        turn = br.Turn(bs, alone=False)
        guard = ReportGuard()
        try:
            if not turn.take(should_stop):
                if should_stop is not None and should_stop():
                    raise StopRequested()
                raise turn.busy()
            ses = br.live(bs)

            def before(turn=turn) -> None:
                if not turn.again(should_stop):
                    if should_stop is not None and should_stop():
                        raise StopRequested()
                    raise turn.busy()

            with sync_playwright() as pw:
                browser = pw.chromium.launch(headless=headless, args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"])
                try:
                    ctx = browser.new_context(viewport=ex.VIEWPORT, user_agent=ex.USER_AGENT, ignore_https_errors=True,
                                              accept_downloads=True, storage_state=ses["state"])
                    ctx.set_default_timeout(15_000)
                    ctx.route("**/*", br.keep_signed_in(guard.handle, guard))
                    page = ctx.new_page()
                    ctx.on("page", lambda p: p.on("dialog", lambda d: d.dismiss()))
                    page.on("dialog", lambda d: d.dismiss())          # every question: Cancel
                    guard.logged_in = True
                    page.goto(ses["url"], wait_until="domcontentloaded", timeout=30_000)
                    if "/login" in (page.url or "").lower():
                        br.lost(bs)
                        raise br.NotNow(f"The {bs['branch']} branch login had dropped - read at the next turn")
                    page = ex.pick_home_page(ctx, page)
                    for kind in todo:
                        def pick(names: list[str], kind=kind) -> list[str]:
                            new = [n for n in names if n.strip().casefold() not in covered[kind]]
                            covered[kind].update(n.strip().casefold() for n in new)
                            rep["branches"].setdefault(kind, {})[bs["branch"]] = new
                            return new

                        def day_done(k: str, day: date, i=i) -> None:
                            if on_day is not None and not left(k, i + 1):
                                on_day(k, day)

                        rows = read_one_report(page, guard, kind, date_from, date_to, folder, rep["warnings"],
                                               on_rows=on_rows, should_stop=should_stop, skip_days=skip_days,
                                               on_day=day_done, pick=pick, before=before)
                        out[kind] += rows
                        rep["steps"].append(f"{kind} on {bs['branch']}: {len(rows)} rows")
                finally:
                    browser.close()
        except br.NotNow as exc:                       # another login may still show its branches
            for k in todo:                             # what it had begun is not finished: not covered
                covered[k] -= {n.strip().casefold() for n in rep["branches"].get(k, {}).get(bs["branch"], [])}
            rep["warnings"].append(str(exc))
            not_now = exc
        finally:
            turn.release()
            rep["blocked"] = (rep["blocked"] + guard.blocked)[:50]
    if not_now is not None and any(left(k, 0) for k in kinds):
        raise not_now
    return out


def run_register_pull(db: Session, tenant_id: str, date_from: date, date_to: date, *, read=None,
                      should_stop=None, skip_days=(), on_day=None, kinds=None) -> dict:
    """Read both reports (or only `kinds`, e.g. ["pending"] for the morning re-read) for the days and save
    them to the register. `read` replaces the ERP visit (tests)."""
    from app.core.config import get_settings
    from app.core.erp_job_register import save_rows

    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    folder = Path(get_settings().uploads_dir) / "erp_learning" / "register" / stamp
    folder.mkdir(parents=True, exist_ok=True)
    saved = {k: {"read": 0, "added": 0, "updated": 0, "matched": 0} for k in REPORTS}

    def on_rows(kind: str, rows: list[dict]) -> None:     # each day as it is read
        r = save_rows(db, tenant_id, rows, report=kind, source="robot")
        s = saved[kind]
        s["read"] += r["read"]; s["added"] += r["added"]; s["updated"] += r["updated"]; s["matched"] = r["matched"]
    from app.core import branch_reads as br

    if read is None and br.reads_with(db) == br.BRANCH:
        from functools import partial

        reader = partial(read_reports_on_branches, br.sessions(db, tenant_id))
        db.commit()                                       # no open transaction during the ERP visit
    else:
        reader = read or read_reports_from_erp
    stopped = False
    skip_days = set(skip_days or ())
    todo = [date_from + timedelta(days=i) for i in range((date_to - date_from).days + 1)]
    if all(d in skip_days for d in todo):                 # every day read before: no ERP visit at all
        return {"from": date_from.isoformat(), "to": date_to.isoformat(), "saved": saved, "folder": str(folder),
                "erp": {}, "stopped": False, "skipped": len(todo)}
    try:
        try:
            more = {"kinds": list(kinds)} if kinds else {}
            got = reader(date_from, date_to, folder=folder, on_rows=on_rows, should_stop=should_stop,
                         skip_days=skip_days, on_day=on_day, **more)
        except TypeError:                                  # a reader without on_rows (tests): save at the end
            got = reader(date_from, date_to, folder=folder)
            for kind in REPORTS:
                if got.get(kind):
                    on_rows(kind, got[kind])
    except StopRequested:
        stopped, got = True, {}
    return {"from": date_from.isoformat(), "to": date_to.isoformat(), "saved": saved, "folder": str(folder),
            "erp": got.get("report", {}), "stopped": stopped, "skipped": sum(1 for d in todo if d in skip_days)}


def _ist_today() -> date:
    from zoneinfo import ZoneInfo

    return datetime.now(timezone.utc).astimezone(ZoneInfo("Asia/Kolkata")).date()


def mark_day_read(run_id: str, kind: str, day: date) -> None:
    """The robot finished one report for one day (every branch). Only a day that had ENDED when it was read
    counts - today's midday read never stops tomorrow's morning read of it."""
    from app.db.session import SessionLocal
    from app.models.erp_learning import ErpLearningRun

    if day >= _ist_today():
        return
    db = SessionLocal()
    try:
        run = db.get(ErpLearningRun, run_id)
        if run is None:
            return
        rep = dict(run.report or {})
        done = {k: list(v) for k, v in (rep.get("days_done") or {}).items()}
        if day.isoformat() not in done.setdefault(kind, []):
            done[kind].append(day.isoformat())
        rep["days_done"] = done
        run.report = rep
        db.commit()
    finally:
        db.close()


def days_read(db: Session, tenant_id: str) -> set[date]:
    """Days already read fully (both reports, every branch, after the day ended) for this customer."""
    from app.models.erp_learning import ErpLearningRun

    out: set[date] = set()
    for r in db.query(ErpLearningRun).filter(ErpLearningRun.kind == KIND, ErpLearningRun.tenant_id == tenant_id).all():
        rep = r.report or {}
        dd = rep.get("days_done")
        if dd is not None:
            both = set(dd.get("pending") or []) & set(dd.get("completed") or [])
            out |= {date.fromisoformat(d) for d in both}
        elif r.status == "done" and rep.get("from") and rep.get("to") and r.finished_at:
            # a run from before days were recorded (1-5 Dec 2026): every day of it that had ended
            from zoneinfo import ZoneInfo

            read_on = r.finished_at.replace(tzinfo=r.finished_at.tzinfo or timezone.utc).astimezone(ZoneInfo("Asia/Kolkata")).date()
            d, hi = date.fromisoformat(rep["from"]), date.fromisoformat(rep["to"])
            while d <= hi:
                if d < read_on:
                    out.add(d)
                d += timedelta(days=1)
    return out


def days_to_skip(db: Session, tenant_id: str, date_from: date, date_to: date) -> list[str]:
    read = days_read(db, tenant_id)
    n = (date_to - date_from).days + 1
    return [(date_from + timedelta(days=i)).isoformat() for i in range(n) if date_from + timedelta(days=i) in read]


# ------------------------------------------------------------------------------- when it runs

def request(db: Session, *, tenant_id: str, date_from: date, date_to: date, by: str, trigger: str = "manual",
            again: bool = False) -> dict:
    """Website side of "Read from Live IMPEX": a requested run for the ERP server's scheduler. Days read
    fully before are skipped (all of them: nothing is asked), unless `again`."""
    from app.models.erp_learning import ErpLearningRun

    busy = db.query(ErpLearningRun).filter(ErpLearningRun.kind == KIND,
                                           ErpLearningRun.status.in_(("requested", "running"))).first()
    if busy is not None:
        return {"error": f"a register run is already {busy.status}"}
    skip = [] if again else days_to_skip(db, tenant_id, date_from, date_to)
    if len(skip) == (date_to - date_from).days + 1:
        return {"error": "These days are already read from Live IMPEX - nothing to read. Tick \"Read again\" to read them once more.",
                "already": True}
    run = ErpLearningRun(kind=KIND, tenant_id=tenant_id, status="requested", counts={},
                         report={"trigger": trigger, "by": by, "from": date_from.isoformat(), "to": date_to.isoformat(),
                                 "skip": skip})
    db.add(run)
    db.commit()
    return {"run": {"id": run.id, "status": run.status}, "skipped": skip}


def stop(db: Session, run_id: str, *, by: str) -> dict:
    """Stop button: a run still waiting is cancelled at once; a running one is asked to stop - the robot
    ends at the next branch (within a minute or two), keeps every day read and logs out."""
    from app.models.erp_learning import ErpLearningRun

    run = db.get(ErpLearningRun, run_id)
    if run is None or run.kind != KIND:
        return {"error": "no such run"}
    if run.status == "requested":
        run.status, run.finished_at = "stopped", datetime.now(timezone.utc)
        run.error = f"stopped by {by} before it began"
    elif run.status == "running":
        run.report = {**(run.report or {}), "stop_requested": True, "stop_by": by}
    else:
        return {"error": f"the run is already {run.status}"}
    db.commit()
    return {"run": {"id": run.id, "status": run.status, "stopping": run.status == "running"}}


def stop_requested(run_id: str) -> bool:
    """Has someone pressed Stop on this run? (A fresh look each time; the robot asks before each branch.)"""
    from app.db.session import SessionLocal
    from app.models.erp_learning import ErpLearningRun

    db = SessionLocal()
    try:
        run = db.get(ErpLearningRun, run_id)
        return run is None or run.status != "running" or bool((run.report or {}).get("stop_requested"))
    finally:
        db.close()


def runs(db: Session, tenant_id: str, limit: int = 10) -> list[dict]:
    from app.models.erp_learning import ErpLearningRun

    q = (db.query(ErpLearningRun).filter(ErpLearningRun.kind == KIND, ErpLearningRun.tenant_id == tenant_id)
         .order_by(ErpLearningRun.created_at.desc()).limit(limit))
    return [{"id": r.id, "status": r.status, "error": r.error, "trigger": (r.report or {}).get("trigger", ""),
             "stopping": r.status == "running" and bool((r.report or {}).get("stop_requested")),
             "skipped": len((r.report or {}).get("skip") or []),
             "from": (r.report or {}).get("from"), "to": (r.report or {}).get("to"), "counts": r.counts or {},
             "created_at": r.created_at.isoformat() if r.created_at else None,
             "finished_at": r.finished_at.isoformat() if r.finished_at else None} for r in q]


def days_without_number(db: Session, tenant_id: str, date_from: date, date_to: date) -> set[date]:
    """The job dates in the range that still have a job without its BE / Shipping Bill number."""
    from sqlalchemy import or_

    from app.models.erp_job_register import ErpJobRegister as R

    return {d for (d,) in db.query(R.job_date).filter(
        R.tenant_id == tenant_id, R.job_date >= date_from, R.job_date <= date_to,
        or_(R.be_sb_no.is_(None), R.be_sb_no == "")).distinct()}


def due_scheduled(db: Session, now: datetime | None = None) -> list[dict]:
    """The schedule's register runs due now (Skill Studio > Switches: register_on, register_times, India
    time, "HH:MM"): one per customer per time per day, due for the hour after its time - the first time
    of the day reads the last register_reread_days (7) days again, up to yesterday, EVERY day, Pending Jobs
    only (OOC, 16 Dec 2026: a job made days ago that gets its BE today must not be missed - "no reading
    twice" holds only for older days: `reread` = read them even if read before; a job that gets its BE is
    still a pending job, and 30 days of both reports held the spare login from 06:00 to about 08:40);
    before those days, the days up to register_number_days (21) back that still have a job without its BE /
    Shipping Bill number are read again too (30 Dec 2026), the others of them are in `skip`;
    and register_open_days (0) still older days that have an open job, in turn (the managers' app);
    every later time reads today so far, both reports (4S: 06:00 the 7 days, 13:30 and 20:00 today; today is never marked read, so the 20:00 read takes it
    again and the next morning reads it in full)."""
    from zoneinfo import ZoneInfo

    from app.core.erp_learning import schedule
    from app.models.erp_learning import ErpLearningRun

    sch = schedule(db)
    if not sch.get("register_on"):
        return []
    ist = (now or datetime.now(timezone.utc)).astimezone(ZoneInfo("Asia/Kolkata"))
    times = sorted(sch.get("register_times") or ["06:00", "13:00"])
    mins = ist.hour * 60 + ist.minute
    at = next((t for t in times if 0 <= mins - (int(t[:2]) * 60 + int(t[3:5])) < 60), None)
    if at is None:
        return []
    slot = f"{ist.date().isoformat()}T{at[:2]}{at[3:5]}"
    tenants = sch.get("register_tenants") or []
    out = []
    for tid in tenants:
        done = db.query(ErpLearningRun).filter(ErpLearningRun.kind == KIND, ErpLearningRun.tenant_id == tid).order_by(
            ErpLearningRun.created_at.desc()).limit(20).all()
        if any((r.report or {}).get("slot") == slot for r in done):
            continue
        first = at == times[0]
        back = int(sch.get("register_reread_days") or 7)
        lo = ist.date() - timedelta(days=back if first else 0)
        hi = ist.date() - timedelta(days=1) if first else ist.date()
        skip: list[str] = []
        far = int(sch.get("register_number_days") or 0)
        if first and far > back:
            old = [ist.date() - timedelta(days=n) for n in range(far, back, -1)]
            want = days_without_number(db, tid, old[0], old[-1])
            if want:
                lo = min(want)
                skip = [d.isoformat() for d in old if d > lo and d not in want]
        if first and int(sch.get("register_open_days") or 0):
            from app.core.manager_desk import old_open_days

            edge = ist.date() - timedelta(days=max(far, back))
            old_days = old_open_days(db, tid, edge, int(sch["register_open_days"]))
            if old_days:                                   # further back than the days above: skip the days between
                keep, start = old_days | {lo + timedelta(days=n) for n in range((hi - lo).days + 1)} - {
                    date.fromisoformat(d) for d in skip}, min(old_days)
                lo = start
                skip = [d.isoformat() for d in (lo + timedelta(days=n) for n in range((hi - lo).days + 1)) if d not in keep]
        out.append({"tenant_id": tid, "from": lo, "to": hi, "slot": slot, "reread": first, "skip": skip})
    return out
