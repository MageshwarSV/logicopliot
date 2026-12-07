"""Container Tracking T12 (BE status from Live IMPEX), step 1: LOOK at where a job keeps its BE progress.

With the spare read-only login (as the learning run and show-me): open one job, click the given job tabs
(default: Tracking = the milestone list, Icegate = the ICEGATE message log), and for each tab keep a clean
screenshot and the text of its lists (a box's value and a tick box's state included). Clicks tabs only -
types nothing, saves nothing; the job is closed with its own Close and the user logged out
(erp_final_pull.run_final_pull, show_me=...). CLI: `python -m app.cli tracking-erp-look`.
"""
from __future__ import annotations

import re
from pathlib import Path

TABS = ("Tracking", "Icegate")

# Every VISIBLE innermost table of the page (the job page holds many hidden templates): rows of cell texts; a text box's value and a tick box's state included
# (the milestone dates are text boxes, "done" is a tick box).
TABLES_JS = r"""
() => [...document.querySelectorAll('table')]
  .filter(t => !t.querySelector('table') && t.rows.length > 1 && t.offsetParent !== null)
  .slice(0, 40)
  .map(t => [...t.rows].slice(0, 10000).map(r => [...r.cells].map(c => {
      let s = (c.innerText || '').replace(/\s+/g, ' ').trim();
      const box = c.querySelector('input[type=text], input:not([type])');
      if (box && box.value && !s.includes(box.value)) s = (s + ' ' + box.value).trim();
      const tick = c.querySelector('input[type=checkbox]');
      if (tick) s = (tick.checked ? '[x] ' : '[ ] ') + s;
      return s.slice(0, 100);
  })).filter(r => r.some(x => x)))
  .filter(t => t.length > 1)
"""


def look_step(tabs=TABS):
    from app.core import erp_explorer as ex

    def step(job, ctx, folder: Path, jstamp: str, report: dict) -> dict:
        out: dict = {"tabs": []}
        for label in tabs:
            got: dict = {"tab": label}
            out["tabs"].append(got)
            if not ex.tab_allowed(label):
                got["error"] = "not a safe tab - skipped"
                continue
            got["clicked"] = ex._click_label(job, ex.capture_page(job), label)
            ex._settle(job, 3000)
            shot = folder / f"{jstamp}-{re.sub(r'[^A-Za-z0-9]+', '_', label)}.png"
            job.screenshot(path=str(shot), full_page=True)
            got["screenshot"] = str(shot)
            got["tables"] = []
            for fr in job.frames:
                try:
                    got["tables"] += fr.evaluate(TABLES_JS) or []
                except Exception:  # noqa: BLE001 - a frame that went away
                    continue
        return out

    step.task = "tracking_erp_look"
    return step
