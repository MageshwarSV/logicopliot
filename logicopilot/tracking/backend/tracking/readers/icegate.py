"""ICEGATE public enquiry - Sea IGM: IGM no. + date and the inward date, found by MBL (+ HBL) at the
Indian port of discharge. Site knowledge carried over from the old Track Container reader.

Who is sent here (tracking/engine): containers waiting for IGM (from 5 days before the expected
arrival - or daily when no ETA is known) and containers with an IGM waiting for inward.
Port: a 5-letter IN code is used as is; city names map to codes; Chennai probes INMAA, INENR, INKAT.
Search BL: the HBL, or the container number when there is no HBL.
"""
from __future__ import annotations

import re

import time

from tracking.readers.base import ReaderResult, ReadEvent, clean, parse_dt

SITE = "icegate"
URL = "https://foservices.icegate.gov.in/#/public-enquiries/document-status/sea-igm"
SEL_PORT = ("#filter-section > div.col-lg-3.col-md-4.ds-sea-igm-style-0 > div > div.search-box > ng-select > div > "
            "div > div.ng-input > input[type=text]")
SEL_MBL = "#filter-section > div.col-lg-3.col-md-4.search-filter > div > div.search-box > input"
SEL_SEARCH = "#filter-section > div.col-md-2.p-4 > button"
NOT_YET_TEXTS = ("no records found", "no data found", "record not found", "no details found")
CHENNAI = ["INMAA", "INENR", "INKAT"]
CITY_PORTS = {
    "chennai": CHENNAI, "ennore": ["INENR", "INMAA", "INKAT"], "kattupalli": ["INKAT", "INMAA", "INENR"],
    "katupalli": ["INKAT", "INMAA", "INENR"], "kochi": ["INCOK"], "cochin": ["INCOK"], "nhava": ["INNSA"],
    "sheva": ["INNSA"], "mundra": ["INMUN"], "pipavav": ["INGPV"], "kandla": ["INIXY"], "tuticorin": ["INTUT"],
    "vizag": ["INVTZ"], "visakhapatnam": ["INVTZ"],
}
RESULT_WAIT_S = 90          # the old reader waited forever; a site that does not answer is an error


def port_candidates(pod: str | None, city: str | None = None) -> list[str]:
    for v in (pod, city):
        s = clean(v).lower()
        if not s:
            continue
        code = s.upper()[:5]
        if len(s) >= 5 and code.startswith("IN") and code.isalpha():
            return CHENNAI if code in CHENNAI else [code]
        for k, ports in CITY_PORTS.items():
            if k in s:
                return ports
    return CHENNAI


def search_bl(hbl: str | None, container_no: str) -> str:
    h = clean(hbl)
    return h if h and h.upper() not in ("NONE", "-") else container_no


def _key(v) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(v or "").upper())


def parse_detail(tables: list[dict], bl: str | None = None) -> dict:
    """tables = [{"headers": [...], "rows": [[...], ...]}] as taken off the detail view ->
    {"igm_no", "igm_date", "inward_date", "line_no", "sub_line_no", ...}.

    The IGM table (IGM No / Date / INW Date) is one row for the whole master BL. The line table lists EVERY
    house BL of the master (a consolidation has dozens: MBL SITGSHCEVZ20066 = line 143, sub-lines 1..33),
    so the line and sub-line come from the row whose House BL No (or BL No) is ours - never the first
    row, which is another importer's line. No matching row and more than one row: no line (never a guess).
    Also kept from our row: cargo movement (LC = cleared here, TI = moves on to an ICD), its destination,
    gross weight and packages."""
    out = {"igm_no": "", "igm_date": None, "inward_date": None, "line_no": "", "sub_line_no": "",
           "cargo_movement": "", "port_destination": "", "gross_weight": "", "packages": ""}
    want = _key(bl)
    for t in tables or []:
        heads = [clean(h).lower() for h in t.get("headers") or []]
        rows = t.get("rows") or []
        if not heads or not rows or "container status" in heads:      # that table: containers_of()
            continue

        def idx(pred):
            return next((i for i, h in enumerate(heads) if pred(h)), None)

        house, master = idx(lambda h: "house" in h and "bl" in h and "date" not in h), \
            idx(lambda h: h.startswith("bl no") or h == "bl no")
        row = rows[0]
        if house is not None or master is not None:              # the line table
            mine = [r for r in rows if want and ((house is not None and house < len(r) and _key(r[house]) == want)
                                                  or (master is not None and master < len(r) and _key(r[master]) == want))]
            if mine:
                row = mine[0]
            elif len(rows) > 1:
                continue

        def col(pred):
            i = idx(pred)
            return clean(row[i]) if i is not None and i < len(row) else ""
        out["igm_no"] = out["igm_no"] or col(lambda h: "igm" in h and "no" in h)
        out["igm_date"] = out["igm_date"] or parse_dt(col(lambda h: "igm" in h and "date" in h))
        out["inward_date"] = out["inward_date"] or parse_dt(col(lambda h: "inw" in h))
        # the BE needs the IGM line (and sub-line) next to the IGM no.
        out["line_no"] = out["line_no"] or col(lambda h: "line" in h and "sub" not in h)
        out["sub_line_no"] = out["sub_line_no"] or col(lambda h: "sub" in h and "line" in h)
        out["cargo_movement"] = out["cargo_movement"] or col(lambda h: "cargo movement" in h)
        out["port_destination"] = out["port_destination"] or col(lambda h: "port destination" in h)
        out["gross_weight"] = out["gross_weight"] or col(lambda h: "gross weight" in h)
        out["packages"] = out["packages"] or col(lambda h: "total package" in h)
    return out


def containers_of(tables: list[dict]) -> list[str]:
    """The container numbers of our line, from the table behind the "Container Details" button."""
    out: list[str] = []
    for t in tables or []:
        heads = [clean(h).lower() for h in t.get("headers") or []]
        if "container status" in heads and "container details" in heads:
            i = heads.index("container details")
            out += [_key(r[i]) for r in t.get("rows") or [] if i < len(r)]
    return list(dict.fromkeys(n for n in out if re.fullmatch(r"[A-Z]{4}\d{7}", n)))


def to_result(found: dict, found_port: str) -> ReaderResult:
    events = []
    if found.get("igm_no") or found.get("igm_date"):
        line = found.get("line_no", "")
        if line and found.get("sub_line_no"):
            line = f"{line}/{found['sub_line_no']}"
        events.append(ReadEvent("IGM", event_at=found.get("igm_date"), igm_no=found.get("igm_no", ""),
                                igm_date=found.get("igm_date"), line_no=line, terminal=found_port))
    if found.get("inward_date"):
        events.append(ReadEvent("INWARD", event_at=found["inward_date"], terminal=found_port))
    if not events:
        return ReaderResult(site=SITE, status="not_yet", found_port=found_port)
    return ReaderResult(site=SITE, status="found", events=events, found_port=found_port,
                        raw={k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in found.items()})


# ----------------------------------------------------------------- navigation (live site)

_TABLES_JS = """() => [...document.querySelectorAll('mat-table, table, .mat-table')].map(t => ({
  headers: [...t.querySelectorAll('mat-header-cell, th')].map(h => h.innerText.trim()),
  rows: [...t.querySelectorAll('mat-row, tbody tr')].map(r => [...r.querySelectorAll('mat-cell, td')].map(c => c.innerText.trim()))
    .filter(r => r.length)}))"""


def _type_port(page, text: str) -> None:
    page.evaluate("""s => { const e = document.querySelector(s); e.click(); e.focus(); e.value = '';
                           e.dispatchEvent(new Event('input', {bubbles: true})); }""", SEL_PORT)
    page.type(SEL_PORT, text, delay=80)


def _terminals(page, code: str) -> list[str]:
    _type_port(page, code)
    page.wait_for_timeout(2000)
    seen: list[str] = []
    for _ in range(10):
        opts = [t.strip() for t in page.locator(".ng-option").all_inner_texts() if t.strip().upper().startswith(code)]
        new = [o for o in opts if o not in seen]
        if not new:
            break
        seen += new
        page.evaluate("""() => { const p = document.querySelector('.ng-dropdown-panel-items, .ng-dropdown-panel');
                                 if (p) p.scrollTop += 300; }""")
        page.wait_for_timeout(400)
    return seen or [code]


def _search(page, terminal: str, mbl: str) -> str:
    """'results' | 'not_yet' | 'timeout' after selecting the terminal and searching the MBL."""
    _type_port(page, terminal)
    page.wait_for_timeout(1000)
    opt = page.locator(f".ng-option:has-text('{terminal}')").first
    if opt.count():
        opt.click()
    else:
        page.keyboard.press("Enter")
    page.evaluate("""([s, v]) => { const e = document.querySelector(s); e.value = v;
                     e.dispatchEvent(new Event('input', {bubbles: true})); e.dispatchEvent(new Event('change', {bubbles: true})); }""",
                  [SEL_MBL, mbl])
    page.locator(SEL_SEARCH).click(force=True)
    end, last_click = time.time() + RESULT_WAIT_S, time.time()
    while time.time() < end:
        body = (page.inner_text("body") or "").lower()
        if any(t in body for t in NOT_YET_TEXTS):
            for b in ("button:has-text('OK')", "button:has-text('Close')", ".mat-button"):
                if page.locator(b).count():
                    page.locator(b).first.click()
                    break
            return "not_yet"
        if page.locator("#tablerecords").count():
            return "results"
        if time.time() - last_click > 20:
            page.locator(SEL_SEARCH).click(force=True)
            last_click = time.time()
        page.wait_for_timeout(500)
    return "timeout"


_TEXT_JS = "() => document.body.innerText.replace(/\\n{3,}/g, '\\n\\n').slice(0, 8000)"


def read(context, *, mbl: str, hbl: str | None, container_no: str, pod: str | None = None,
         city: str | None = None, dump: bool = False) -> ReaderResult:
    """Live read with a Playwright BrowserContext. Never raises: errors come back as status error.
    dump=True (tools/read.py --dump only, never the worker): everything the pages showed goes into
    result.raw["dump"] - the result list, the IGM detail and the container details - to see what else
    ICEGATE gives (e.g. a Bill of Entry against the line)."""
    bl = search_bl(hbl, container_no)
    seen: list[dict] = []
    page = context.new_page()
    try:
        page.goto(URL, wait_until="networkidle", timeout=60_000)
        page.wait_for_timeout(4000)
        page.wait_for_selector(SEL_PORT, timeout=30_000)
        timeouts = 0
        for code in port_candidates(pod, city):
            for terminal in _terminals(page, code):
                state = _search(page, terminal, mbl)
                if state == "timeout":
                    timeouts += 1
                    continue
                if state != "results":
                    continue
                pager = page.locator("#tablerecords mat-paginator mat-form-field").first
                if pager.count():
                    pager.click()
                    if page.locator("mat-option:has-text('100')").count():
                        page.locator("mat-option:has-text('100')").first.click()
                        page.wait_for_timeout(3000)
                if dump:
                    seen.append({"view": f"result list ({terminal})", "tables": page.evaluate(_TABLES_JS)})
                rows = page.locator("#tablerecords mat-row, #tablerecords tbody tr")
                row = rows.filter(has_text=bl).first
                if not row.count():                      # not under our house BL: the master's only line is ours
                    if rows.count() != 1:
                        continue
                    row = rows.first
                # many house BLs under the master and ours not known: the container may be another importer's
                ours = rows.count() == 1 or bl != container_no
                row.locator("button, a, .mat-button").first.click()
                page.wait_for_timeout(6000)
                if dump:
                    seen.append({"view": "IGM detail", "tables": page.evaluate(_TABLES_JS), "text": page.evaluate(_TEXT_JS)})
                btn = page.locator("button:has-text('Container Details')").first
                try:
                    btn.wait_for(timeout=8000)
                    btn.click()
                    page.locator("th, mat-header-cell").filter(has_text="Container Status").first.wait_for(timeout=10_000)
                    page.wait_for_timeout(500)
                except Exception:  # noqa: BLE001 - some views show the table directly
                    pass
                page.wait_for_selector("mat-table, table", timeout=20_000)
                tables = page.evaluate(_TABLES_JS)
                found = parse_detail(tables, bl)
                result = to_result(found, terminal)
                result.raw = {**(result.raw or {}), "containers": containers_of(tables) if ours else []}
                if dump:
                    seen.append({"view": "container details", "tables": tables, "text": page.evaluate(_TEXT_JS)})
                    result.raw = {**(result.raw or {}), "dump": seen}
                if result.status == "found":
                    return result
        if timeouts:
            return ReaderResult.error_(SITE, f"ICEGATE did not answer for {timeouts} search(es)")
        return ReaderResult(site=SITE, status="not_yet")
    except Exception as exc:  # noqa: BLE001
        return ReaderResult.error_(SITE, f"{type(exc).__name__}: {exc}")
    finally:
        page.close()
