"""LDB container search (ldb.co.in): port in / out and CFS in / out with the place's name, by container
number. Site knowledge from the old Track Container reader; one difference - when the page has no
events this says "not_yet" (the old reader always said success)."""
from __future__ import annotations

import re
from datetime import timedelta

from tracking.readers.base import ReaderResult, ReadEvent, clean, parse_dt
from tracking.readers.cfs import match_cfs

SITE = "ldb"
URL = "https://www.ldb.co.in/ldb/containersearch"
DATE = re.compile(r"^\d{2}-\d{2}-\d{4}$")
CFS_DAYS = timedelta(days=7)
TIME = re.compile(r"\d{2}:\d{2}:\d{2}")
STATUS_WORDS = ("PORT IN", "PORT OUT", "CFS IN", "CFS OUT", "TEU", "LADEN", "EMPTY", "VESSEL", "VOYAGE", "DISCHARGE")


def _slice(strings: list[str]) -> list[str]:
    """The texts between 'Inland Transit Information' / 'Import Voyage Information' and the page footer."""
    s = [x.strip() for x in strings if x and x.strip()]
    start = next((i for i, x in enumerate(s) if "Inland Transit Information" in x or "Import Voyage Information" in x), 0)
    end = next((i for i, x in enumerate(s[start:], start) if any(w in x for w in ("Disclaimer", "Copyright", "Site Map"))), len(s))
    return s[start:end]


def parse_events(strings: list[str]) -> list[dict]:
    """[{date, time, location, details[]}] in date order, from the page's text strings."""
    events: list[dict] = []
    cur = None
    for x in _slice(strings):
        if DATE.match(x):
            cur = {"date": x, "time": "", "location": "", "details": []}
            events.append(cur)
            continue
        if cur is None:
            continue
        if "IST" in x or TIME.search(x):
            if cur["time"]:
                cur = {"date": cur["date"], "time": "", "location": cur["location"], "details": []}
                events.append(cur)
            m = re.search(r"\d{2}-\d{2}-\d{4}", x)
            if m:
                cur["date"] = m.group(0)
            cur["time"] = x
        elif any(w in x.upper() for w in STATUS_WORDS):
            cur["details"].append(x)
        elif not cur["location"]:
            cur["location"] = x
    seen, out = set(), []
    for e in events:
        key = (e["date"], e["location"], e["time"], tuple(e["details"][:2]))
        if key not in seen:
            seen.add(key)
            out.append(e)
    return sorted(out, key=lambda e: (e["date"][6:], e["date"][3:5], e["date"][:2]))


def _when(e: dict):
    t = re.sub(r"\s*IST\s*$", "", e["time"]).strip()
    return parse_dt(t) if re.match(r"\d{2}-\d{2}-\d{4}", t) else parse_dt(f"{e['date']} {t}".strip()) or parse_dt(e["date"])


def _times_after(s: list[str], word: str) -> list:
    """The times printed right after a status ("PORT OUT", "29-12-2026 05:57:52 IST", "PORT IN", "28-12-2026 14:18:05
    IST"): one block can hold two statuses, each with its own time."""
    return [t for x, nxt in zip(s, s[1:]) if x.upper() == word and TIME.search(nxt) and (t := parse_dt(nxt))]


def _import_trip(s: list[str], at: int) -> list[ReadEvent]:
    """The latest import (s[at] = "... - Import"; the page has the newest first). What came later - the empty going back,
    the same box as an export - is not this import's; its CFS is the first one within CFS_DAYS of leaving the port."""
    port = s[at:]
    n = next((i for i, x in enumerate(port) if x.upper() == "PORT IN"), len(port))
    came, left = _times_after(port, "PORT IN")[:1], _times_after(port[:n], "PORT OUT")[:1]
    out = [ReadEvent(k, event_at=t[0], terminal=s[at]) for k, t in (("PORT_IN", came), ("PORT_OUT", left)) if t]
    since = (left or came or [None])[0]
    for word, etype in (("CFS IN", "CFS_IN"), ("CFS OUT", "CFS_OUT")):
        for i in range(at - 2, -1, -1):                      # oldest first
            when = parse_dt(s[i + 1]) if s[i].upper() == word and TIME.search(s[i + 1]) else None
            if when is None or (since and when - since > CFS_DAYS):
                continue
            # the place stands above it: "Chennai/... CFS ..., Chennai"
            where = next((x for x in reversed(s[:i]) if "/" in x and not TIME.search(x)), "")
            m = match_cfs(where)
            out.append(ReadEvent(etype, event_at=when, terminal=where, cfs_code=m[0] if m else ""))
            break
    return out


def _next_delivery(s: list[str]) -> str:
    return next((clean(b) for a, b in zip(s, s[1:]) if a.lower().startswith("next delivery to") and "<" not in b), "")


def to_result(strings: list[str]) -> ReaderResult:
    """raw: next_cfs = the CFS the port sends it to (known before it leaves the port); dpd = direct port delivery."""
    s = _slice(strings)
    at = next((i for i, x in enumerate(s) if x.endswith("- Import")), None)
    found: list[ReadEvent] = [] if at is None else _import_trip(s, at)
    s = s[at or 0:]
    evs = parse_events(strings) if at is None else []        # a page that does not say which visit is the import
    for word, etype in (("PORT IN", "PORT_IN"), ("PORT OUT", "PORT_OUT"), ("CFS IN", "CFS_IN"), ("CFS OUT", "CFS_OUT")):
        e = next((e for e in evs if any(word in d.upper() for d in e["details"])), None)
        if e:
            code = ""
            if etype.startswith("CFS"):
                m = match_cfs(e["location"])
                code = m[0] if m else ""
            found.append(ReadEvent(etype, event_at=(_times_after(s, word) or [_when(e)])[0], terminal=e["location"], cfs_code=code))
    if not found:
        return ReaderResult(site=SITE, status="not_yet")
    to = _next_delivery(s)
    dpd = "DPD" in to.upper() or (not to and any(x.upper() == "DPD" for x in s))
    return ReaderResult(site=SITE, status="found", events=found, raw={"dpd": dpd, "next_cfs": "" if dpd else to})


def read(context, *, container_no: str, **_) -> ReaderResult:
    page = context.new_page()
    try:
        for attempt in range(3):
            try:
                page.goto(URL, wait_until="domcontentloaded", timeout=60_000)
                break
            except Exception:  # noqa: BLE001
                if attempt == 2:
                    raise
        # Everything is done INSIDE the page (as the old reader did): LDB's promo banner ("Digitwin") lies
        # over the tabs / Search button and swallows normal clicks (seen on SIT, 7 Dec 2026).
        clear_js = """() => { document.querySelectorAll('img[alt*="Banner" i], .modal-backdrop, .cdk-overlay-backdrop')
                                  .forEach(e => e.remove());
                              const a = [...document.querySelectorAll('button')].find(x => x.innerText.includes('Accept'));
                              if (a) a.click(); }"""
        fill_js = """(no) => {
            for (const tab of ['Container', 'Single']) {
              const t = [...document.querySelectorAll('.nav-link, button')].find(e => (e.innerText || '').trim() === tab);
              if (t && !t.classList.contains('active')) t.click(); }
            const box = document.querySelector('#cntrNo') || document.querySelector('input[placeholder*="Container"]');
            if (!box) return false;
            box.focus(); box.value = no;
            box.dispatchEvent(new Event('input', {bubbles: true})); box.dispatchEvent(new Event('change', {bubbles: true}));
            return box.value.trim().toUpperCase() === no.toUpperCase(); }"""
        filled = False
        for _ in range(16):                      # ~5 s: banner, cookie, tabs, the container box
            page.evaluate(clear_js)
            if page.evaluate(fill_js, container_no):
                filled = True
                break
            page.wait_for_timeout(300)
        if not filled:
            return ReaderResult.error_(SITE, "LDB: the container number box was not found")
        searched = page.evaluate("""() => { const b = document.querySelector(
              "button.search__btn, button:has(.fa-search), button:has(img[src*='search']), .search-btn, #myHeader > div > button");
            if (b) { b.click(); return true; } return false; }""")
        if not searched:
            page.keyboard.press("Enter")
        page.wait_for_timeout(5000)
        # Expand "Import Voyage Information". A promo banner ("Digitwin") can lie over the tab and swallow
        # a normal click (seen on SIT, 7 Dec 2026) - so the click is done in the page itself (as the old
        # reader did), and if expanding fails the page is read as it is.
        try:
            page.evaluate("""() => { document.querySelectorAll('img[alt*="Banner" i], .modal-backdrop').forEach(e => e.remove());
                                     const t = [...document.querySelectorAll('span, a, button, div')]
                                       .find(e => (e.innerText || '').trim() === 'Import Voyage Information');
                                     if (t) t.click(); }""")
            page.wait_for_timeout(3000)
        except Exception:  # noqa: BLE001
            pass
        strings = page.evaluate("""() => { const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT); const out = [];
                                           while (w.nextNode()) { const t = w.currentNode.textContent.trim(); if (t) out.push(t); } return out; }""")
        return to_result(strings)
    except Exception as exc:  # noqa: BLE001
        return ReaderResult.error_(SITE, f"{type(exc).__name__}: {exc}")
    finally:
        page.close()
