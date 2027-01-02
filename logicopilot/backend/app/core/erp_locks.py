"""Live IMPEX job locks left behind by our own robots (2 Jan 2027).

An open job is locked for everybody else until its window is closed properly. When an entry ends with a message
over the Save & Close button, or a read is cut off, the window is gone and the lock stays: HYD/AE/1729 could not
be opened by 4S for an hour. Live IMPEX lists the locks under Administration > Logs > Locked Transactions
(ClearTTS.aspx), where a branch login sees and can release its OWN locks. Two looks at that list:

  after_entry()  right after an entry, for that one job: its browser is closed, so its lock has no use;
  sweep()        every SWEEP_SECONDS, each live branch login: a lock with no activity for STALE, and only while
                 nothing else runs on that login - a job being entered or read now is never touched.

Releasing a lock changes nothing in the job. Other ERPs: nothing happens (HOST)."""
from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta
from urllib.parse import urljoin, urlparse
from zoneinfo import ZoneInfo

logger = logging.getLogger(__name__)

HOST = ".liveimpex.pro"
PAGE = "/ClearTTS.aspx"
SWEEP_SECONDS = 300
STALE = timedelta(minutes=20)
QUESTION = "release the lock"                # "Do you want to release the lock of the selected tranctions?"
IST = ZoneInfo("Asia/Kolkata")
ROWS_JS = r"""() => {
  const me = [...document.querySelectorAll('#ddlUserName option:checked')].map(o => o.text.trim())[0] || '';
  return [...document.querySelectorAll('#dgTTS tr')].map(r => {
    const b = r.querySelector('input[type=checkbox][id$=chkTrans]');
    const c = [...r.cells].map(x => (x.innerText || '').trim());
    return b ? {box: b.id, user: c[1] || '', job: c[3] || '', at: c[4] || '', me} : null;
  }).filter(Boolean); }"""
_sweeper: threading.Thread | None = None


def ours(url: str | None) -> bool:
    return (urlparse(url or "").hostname or "").endswith(HOST)


def _at(text: str) -> datetime | None:
    try:
        return datetime.strptime(text, "%d-%b-%Y %H:%M:%S").replace(tzinfo=IST)
    except ValueError:
        return None


def pick(rows: list[dict], *, job_no: str = "", now: datetime | None = None) -> list[dict]:
    """The rows to release: this job's, or every one without activity for STALE. Only the login's own."""
    mine = [r for r in rows if r["me"] and r["user"].startswith(r["me"])]
    if job_no:
        return [r for r in mine if r["job"].upper() == job_no.strip().upper()]
    now = now or datetime.now(IST)
    return [r for r in mine if r["job"] and (at := _at(r["at"])) is not None and now - at > STALE]


def release(state: dict, url: str, *, job_no: str = "") -> list[str]:
    """Release the picked locks on this saved login; the job numbers that are really gone from the list."""
    from playwright.sync_api import sync_playwright

    from app.core.erp_explorer import USER_AGENT

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"])
        try:
            ctx = browser.new_context(user_agent=USER_AGENT, ignore_https_errors=True, storage_state=state)
            ctx.set_default_timeout(15_000)
            page = ctx.new_page()
            page.on("dialog", lambda d: d.accept() if QUESTION in (d.message or "") else d.dismiss())
            page.goto(urljoin(url, PAGE), wait_until="domcontentloaded", timeout=20_000)
            if urlparse(page.url).path.lower() != PAGE.lower():
                return []                                # the login page: its keeper sees to that
            todo = pick(page.evaluate(ROWS_JS), job_no=job_no)
            if not todo:
                return []
            for r in todo:
                page.locator(f"[id='{r['box']}']").check()
            with page.expect_navigation(wait_until="domcontentloaded", timeout=20_000):
                page.locator("#btnClear").click()
            left = {r["job"] for r in page.evaluate(ROWS_JS)}
            return [r["job"] for r in todo if r["job"] not in left]
        finally:
            browser.close()


def after_entry(session: dict, res: dict) -> None:
    """An entry has ended and its browser is closed: release its job's lock if it stayed. Never raises."""
    try:
        if not ours(session.get("url")) or not isinstance(res, dict):
            return
        no = str(((res.get("captured") or {}).get("ERP_Job_No") or {}).get("value") or "").strip()
        if "/" not in no:
            return                                       # no ERP job number: sweep() finds it
        if release(session["state"], session["url"], job_no=no):
            logger.warning("ERP lock: %s stayed locked after its entry - released", no)
            if isinstance(res.get("log"), list):
                res["log"].append(f"The ERP still held {no} locked after the entry - the lock was released")
    except Exception:  # noqa: BLE001 - the entry itself is done; sweep() tries again
        logger.warning("ERP lock: could not be checked after the entry", exc_info=True)


def sweep() -> int:
    """Each live branch login once. Returns how many locks were released."""
    from app.core import branch_reads, branch_sessions
    from app.db.session import SessionLocal
    from app.models.erp_branch_session import ErpBranchSession as B

    with SessionLocal() as db:
        logins = [{"id": b.id, "branch": b.branch, "max_tabs": max(1, int(b.max_tabs or 1))}
                  for b in db.query(B).filter(B.enabled.is_(True))]
    done = 0
    for bs in logins:
        state, url = branch_sessions.live_state(bs["id"])
        if state is None or not ours(url):
            continue
        held = branch_reads._take_all(bs)                # every tab: nothing is entered or read on this login now
        if held is None:
            continue
        try:
            gone = release(state, url)
        except Exception:  # noqa: BLE001 - the next pass tries again
            logger.warning("ERP lock: the list of %s could not be read", bs["branch"], exc_info=True)
            gone = []
        finally:
            branch_reads._drop_all(held)
        if gone:
            logger.warning("ERP lock: released on the %s login: %s", bs["branch"], ", ".join(gone))
        done += len(gone)
    return done


def start(stop: threading.Event) -> None:
    """With the branch logins' supervisor (one process only). Idempotent."""
    global _sweeper
    if _sweeper is not None and _sweeper.is_alive():
        return

    def loop():
        while not stop.wait(SWEEP_SECONDS):
            try:
                sweep()
            except Exception:  # noqa: BLE001
                logger.exception("ERP lock sweep failed")

    _sweeper = threading.Thread(target=loop, name="erp-locks", daemon=True)
    _sweeper.start()
