"""Terminal sites: gate in / out of the terminal (port in / out) and the destination code (the CFS the
container goes to). DP World CCT, Adani Kattupalli, Adani Ennore, CITPL. Site knowledge from the old
Track Container readers.

One change from the old readers (to confirm with Ashraf): a terminal's gate in / out is recorded as
PORT_IN / PORT_OUT with the destination CFS code - not ALSO as CFS in / out (CFS in / out come from LDB).
"""
from __future__ import annotations

import time

from tracking.readers.base import ReaderResult, ReadEvent, clean, parse_dt
from tracking.readers.cfs import match_cfs

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/120.0.0.0 Safari/537.36")


def _first(fields: dict, *labels: str) -> str:
    low = {clean(k).lower(): clean(v) for k, v in (fields or {}).items()}
    for lab in labels:
        for k, v in low.items():
            if lab.lower() in k and v:
                return v
    return ""


def gate_result(site: str, terminal: str, gate_in: str, gate_out: str, dest: str) -> ReaderResult:
    m = match_cfs(dest)
    code = m[0] if m else clean(dest)
    events = []
    if parse_dt(gate_in):
        events.append(ReadEvent("PORT_IN", event_at=parse_dt(gate_in), terminal=terminal, cfs_code=code))
    if parse_dt(gate_out):
        events.append(ReadEvent("PORT_OUT", event_at=parse_dt(gate_out), terminal=terminal, cfs_code=code))
    if not events:
        return ReaderResult(site=site, status="not_yet")
    return ReaderResult(site=site, status="found", events=events, raw={"destination": clean(dest), "cfs_code": code})


# ---------------------------------------------------------------- parsers (raw fields -> result)

def parse_dpw(fields: dict) -> ReaderResult:
    return gate_result("dpw", "DP World CCT", _first(fields, "In- Time", "In-Time", "In Time"),
                       _first(fields, "Out Time"), _first(fields, "CFS Name") or _first(fields, "Destination Code"))


def parse_adani(fields: dict, port: str) -> ReaderResult:
    return gate_result(f"adani_{port.lower()}", f"Adani {port}", _first(fields, "Entry DTTM", "Entry Date", "Gate In"),
                       _first(fields, "Exit DTTM", "Exit Date", "Gate Out"), _first(fields, "Destination Code"))


def parse_citpl(payload: dict) -> ReaderResult:
    data = (payload or {}).get("data") or []
    if not (payload or {}).get("success") or not data:
        return ReaderResult(site="citpl", status="not_yet")
    p = (data[0] or {}).get("ctrPrmryDto") or {}
    return gate_result("citpl", "CITPL", p.get("entryDttm"), p.get("exitDttm"), p.get("fpd"))


# ---------------------------------------------------------------- navigation (live sites)

_LABEL_VALUES_JS = """() => { const out = {};
  for (const c of document.querySelectorAll('td, th, label, .col, div')) {
    const k = (c.innerText || '').trim(); if (!k || k.length > 40 || c.children.length > 2) continue;
    const n = c.nextElementSibling; if (n && (n.innerText || '').trim() && !(k in out)) out[k] = n.innerText.trim(); }
  return out; }"""


def read_dpw(context, *, container_no: str, **_) -> ReaderResult:
    page = context.new_page()
    try:
        page.goto("https://122.252.230.102/DPWCCTTracking/Index.php", wait_until="domcontentloaded", timeout=60_000)
        page.fill("input[name='containerNo']", container_no)
        page.locator("input[type='submit'], button[type='submit']").first.click()
        page.wait_for_load_state("networkidle", timeout=60_000)
        if "error=" in page.url or "Not Available" in (page.inner_text("body") or ""):
            return ReaderResult(site="dpw", status="not_yet")
        page.get_by_text("Container Details").first.wait_for(timeout=30_000)
        return parse_dpw(page.evaluate(_LABEL_VALUES_JS))
    except Exception as exc:  # noqa: BLE001
        return ReaderResult.error_("dpw", f"{type(exc).__name__}: {exc}")
    finally:
        page.close()


def read_adani(context, *, container_no: str, port: str = "Kattupalli", **_) -> ReaderResult:
    site = f"adani_{port.lower()}"
    page = context.new_page()
    try:
        page.goto("https://www.adaniports.com/", wait_until="domcontentloaded", timeout=60_000)
        if page.locator("#acceptAllBtn").count():
            page.locator("#acceptAllBtn").click()
        else:
            page.evaluate("() => document.querySelector('#cookieConsentBanner')?.remove()")
        page.locator("a.btn-tracking[href='#cTrackingModal']").first.click()
        page.locator("#cTrackingModal").wait_for(state="visible", timeout=20_000)
        page.select_option("#TrackingportType", label=port)
        page.fill("#TrackingcontainerNo", container_no)
        with page.expect_navigation(url="**/ContainerTrackingResult**", timeout=60_000):
            page.click("#trackingBtnSearch")
        if "no information found" in (page.inner_text("body") or "").lower():
            return ReaderResult(site=site, status="not_yet")
        return parse_adani(page.evaluate(_LABEL_VALUES_JS), port)
    except Exception as exc:  # noqa: BLE001
        return ReaderResult.error_(site, f"{type(exc).__name__}: {exc}")
    finally:
        page.close()


def read_citpl(context, *, container_no: str, **_) -> ReaderResult:
    """CITPL blocks the default headless user agent - the context must carry UA (engine does this)."""
    last = ReaderResult(site="citpl", status="not_yet")
    for attempt in range(5):                 # the backend sometimes answers success: null for known boxes
        page = context.new_page()
        try:
            page.goto("https://cp.citpl.co.in/enquiry/ctrHist", wait_until="domcontentloaded", timeout=60_000)
            ok = page.locator("text=OK").first
            if ok.count():
                ok.click()
            page.fill("#containerNoContainerHistoryFormId-inputEl", container_no)
            with page.expect_response(lambda r: "ctrtracker" in r.url, timeout=30_000) as resp:
                page.keyboard.press("Tab")
            last = parse_citpl(resp.value.json())
            if last.status == "found":
                return last
        except Exception as exc:  # noqa: BLE001
            last = ReaderResult.error_("citpl", f"{type(exc).__name__}: {exc}")
        finally:
            page.close()
        if attempt < 4:
            time.sleep(5)
    return last
