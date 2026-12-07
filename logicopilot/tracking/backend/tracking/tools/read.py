"""Try one site reader live (for checking a site on a server; prints what it read):

  python -m tracking.tools.read icegate TGHU1234567 --mbl MEDU12345 --hbl HBL123 --pod INMAA
  python -m tracking.tools.read icegate TGHU1234567 --mbl MEDU12345 --hbl HBL123 --dump   (every table / text seen)
  python -m tracking.tools.read ldb TGHU1234567
  python -m tracking.tools.read citpl TGHU1234567

Reads public enquiry pages only; changes nothing anywhere.
"""
from __future__ import annotations

import argparse
import json


def main() -> None:
    from playwright.sync_api import sync_playwright

    from tracking.readers import READERS
    from tracking.readers.terminals import UA

    ap = argparse.ArgumentParser()
    ap.add_argument("site", choices=sorted(READERS))
    ap.add_argument("container_no")
    ap.add_argument("--mbl", default="")
    ap.add_argument("--hbl", default="")
    ap.add_argument("--pod", default="")
    ap.add_argument("--dump", action="store_true", help="icegate: print every table and the page text it saw")
    a = ap.parse_args()
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        ctx = browser.new_context(user_agent=UA, ignore_https_errors=True)
        kw = {"container_no": a.container_no.upper()}
        if a.site == "icegate":
            kw.update(mbl=a.mbl, hbl=a.hbl or None, pod=a.pod or None, dump=a.dump)
        r = READERS[a.site](ctx, **kw)
        browser.close()
    print(json.dumps({"site": r.site, "status": r.status, "found_port": r.found_port, "error": r.error,
                      "events": [{**e.__dict__, "event_at": e.event_at.isoformat() if e.event_at else None,
                                  "igm_date": e.igm_date.isoformat() if e.igm_date else None} for e in r.events]},
                     indent=2, default=str))
    if a.dump:
        for v in (r.raw or {}).get("dump", []):
            print(f"\n===== {v['view']} =====")
            for t in v.get("tables") or []:
                if t.get("headers") or t.get("rows"):
                    print(" | ".join(t.get("headers") or []))
                    for row in (t.get("rows") or [])[:30]:
                        print("   " + " | ".join(row))
            if v.get("text"):
                print("----- page text -----")
                print(v["text"])


if __name__ == "__main__":
    main()
