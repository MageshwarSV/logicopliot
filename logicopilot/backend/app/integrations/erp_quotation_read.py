"""OOC Copy Automation, phase 3: read a job's QUOTATION NAME + BRANCH from Live IMPEX (spare login).

The steps, on one job (as a person does it, changing nothing):
  1. log in with the spare read-only login, open Import Job, search the job number   (run_final_pull)
  2. open the job (double-click its row)                                             (run_final_pull)
  3. Entity tab -> click the "Customer" row -> Edit
  4. read Name (= quotation name) and the Address drop-down's chosen text (= branch, e.g. "CHENNAI NEW")
  5. Cancel -> the job's own Close -> log out. NEVER Save.               (Close + logout: run_final_pull)

Safety: every request from the job window still goes through the job guard (Save / Update / Delete /
Edit / Cancel ... are all blocked). This step adds ONE narrow exception, only while it runs: a form post
whose __EVENTTARGET is exactly one of ALLOWED_TARGETS and that carries no Save / Update / Delete button
field. Learn mode (the default) allows nothing - it clicks, records what each click WOULD send, and the
guard blocks it - so the first run on a real job shows the exact targets before any is allowed.

CLI: `python -m app.cli erp-quotation-read --job-no MAA/AI/38102/26-27 [--live]`.
"""
from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import parse_qsl

# Learned from the screens (15 Dec 2026): Edit = javascript:__doPostBack('lnkEdit',''). Cancel and the
# grid's row click are to be confirmed by the first learn run (their recorded targets go here).
EDIT_TARGET = "lnkEdit"
CANCEL_TARGET = "lnkCancel"
ALLOWED_TARGETS = {EDIT_TARGET, CANCEL_TARGET}
ENTITY_TAB = "Entity"
CUSTOMER_TYPE = "Customer"

_NEVER = re.compile(r"save|update|delete|del\b|remove|insert|submit|approve|transmit|file|send|new", re.I)
_BUTTON_FIELD = re.compile(r"(btn|button|cmd|lnk|imgbtn|ibtn)", re.I)


def post_targets(body: str) -> tuple[str, list[str]]:
    """(the post's __EVENTTARGET, the button-like field names it carries)."""
    try:
        pairs = parse_qsl(body or "", keep_blank_values=True)
    except Exception:  # noqa: BLE001
        return "", []
    target = next((v for k, v in pairs if k == "__EVENTTARGET"), "")
    buttons = [k for k, _ in pairs if not k.startswith("__") and _BUTTON_FIELD.search(k.rsplit("$", 1)[-1])]
    return target, buttons


def allowed_post(body: str, allowed: set[str]) -> tuple[bool, str]:
    """True only for a post whose event target's last part is exactly one of `allowed` and that carries
    no save-like button field. Everything else goes on to the normal job guard (which blocks it)."""
    target, buttons = post_targets(body)
    last = target.rsplit("$", 1)[-1]
    if not last or last not in allowed:
        return False, f"target {target!r} not allowed"
    bad = [b for b in buttons if _NEVER.search(b.rsplit("$", 1)[-1])]
    if bad:
        return False, f"carries {', '.join(bad)}"
    return True, f"allowed: {last}"


# The visible Customer row of the Entity grid: mark it so Playwright can click it.
MARK_CUSTOMER_ROW_JS = r"""
t => { const row = [...document.querySelectorAll('tr')].find(r => r.offsetParent !== null && r.cells.length > 2
          && (r.cells[0].innerText || '').trim() === t);
  if (!row) return false; row.setAttribute('data-cargora-row', '1'); return true; }
"""

# Click the visible link / button whose text is exactly the caption (Edit, Cancel). Returns its href/onclick.
CLICK_CAPTION_JS = r"""
cap => { const el = [...document.querySelectorAll('a, input[type=button], input[type=submit], button')]
           .find(e => e.offsetParent !== null && (e.value || e.innerText || '').trim() === cap);
  if (!el) return null; const how = (el.getAttribute('href') || el.getAttribute('onclick') || '').slice(0, 200);
  el.click(); return how || '(clicked)'; }
"""

# The edit panel: the text box beside the label "Name", and the CHOSEN text of the drop-down beside the
# label "Address" (Live IMPEX 16 Dec 2026: Name "NOKIA SOLUTIONS AND NETWORKS INDIA P...", Address
# "ORAGADAM (8)"). The label is looked for as a cell / span / label of exactly that text, and the box in the
# same row or up to three levels above it; a header cell (TH) never counts. Answers null when neither is
# found, so the next frame of the job window is tried (the Entity panel is not in the first frame).
READ_FORM_JS = r"""
() => { const vis = e => e && e.offsetParent !== null;
  const near = (label, sel) => {
    for (const el of document.querySelectorAll('td, span, label, div, font, b')) {
      if (!vis(el) || (el.innerText || '').trim() !== label) continue;
      if (el.tagName === 'DIV' && el.querySelector('input, select')) continue;
      let p = el;
      for (let i = 0; i < 3 && p; i++) {
        p = p.parentElement;
        if (!p || p.tagName === 'TABLE' && p.querySelector('th')) break;
        const f = [...p.querySelectorAll(sel)].find(vis);
        if (f) return f;
      }
    }
    return null; };
  const box = near('Name', 'input[type=text], input:not([type])'), sel = near('Address', 'select');
  if (!box && !sel) return null;
  const opt = sel && sel.selectedIndex >= 0 ? sel.options[sel.selectedIndex] : null;
  return {name: box ? (box.value || '').trim() : null,
          branch: opt ? (opt.text || '').trim() : null,
          name_found: !!box, branch_found: !!sel}; }
"""


# The General tab (open when the job opens - no click): the "Quotation" box, e.g. RFQ/0003/24-25.
READ_QUOTATION_NO_JS = r"""
() => { const r = [...document.querySelectorAll('tr')].find(r => r.offsetParent !== null
          && [...r.cells].some(c => (c.innerText || '').trim() === 'Quotation')
          && r.querySelector('input[type=text], input:not([type])'));
  const box = r && r.querySelector('input[type=text], input:not([type])');
  return box ? (box.value || '').trim() : ''; }
"""


def split_branch(text: str) -> tuple[str, str]:
    """The Address drop-down shows the branch with its serial number: "ORAGADAM (8)" -> ("ORAGADAM", "8");
    "CHENNAI NEW" -> ("CHENNAI NEW", "")."""
    t = " ".join((text or "").split())
    m = re.match(r"^(.*?)\s*\((\d+)\)$", t)
    return (m.group(1), m.group(2)) if m else (t, "")


def _in_frames(job, js: str, arg=None):
    """Run js in each frame of the job window until one answers something truthy."""
    for fr in job.frames:
        try:
            got = fr.evaluate(js, arg) if arg is not None else fr.evaluate(js)
        except Exception:  # noqa: BLE001 - a frame that went away
            continue
        if got:
            return fr, got
    return None, None


def quotation_step(*, live: bool = False, allowed: set[str] | None = None):
    """The per-job step for run_final_pull(show_me=...). live=False (learn): no exception at all - the
    clicks are only recorded and blocked. live=True: Edit and Cancel posts in `allowed` may pass."""
    from app.core import erp_explorer as ex

    allow = set(allowed if allowed is not None else ALLOWED_TARGETS) if live else set()

    def step(job, ctx, folder: Path, jstamp: str, report: dict) -> dict:
        out: dict = {"mode": "live" if live else "learn", "steps": [], "posts": [], "quotation_no": "",
                     "name": "", "branch": "", "branch_sno": "", "branch_shown": "", "screenshots": []}

        def shot(name: str) -> None:
            p = folder / f"{jstamp}-{name}.png"
            try:
                job.screenshot(path=str(p), full_page=True)
                out["screenshots"].append(str(p))
            except Exception:  # noqa: BLE001
                pass

        def gate(route) -> None:
            """Runs before the job guard: records every form post; passes ONLY an allowed one."""
            req = route.request
            if req.method.upper() == "POST":
                try:
                    body = req.post_data or ""
                except Exception:  # noqa: BLE001
                    body = ""
                target, buttons = post_targets(body)
                ok, why = allowed_post(body, allow) if allow else (False, "learn mode - nothing allowed")
                out["posts"].append({"target": target, "buttons": buttons[:10], "allowed": ok, "why": why})
                if ok:
                    return route.continue_()
            return route.fallback()                       # the job guard decides (and blocks any change)

        job.route("**/*", gate)
        try:
            # 2b. General tab (open already): the job's quotation number - read only, no click
            _fr, qno = _in_frames(job, READ_QUOTATION_NO_JS)
            out["quotation_no"] = qno or ""
            # 3a. Entity tab
            if not ex.tab_allowed(ENTITY_TAB):
                out["error"] = "Entity is not a safe tab"
                return out
            ok = ex._click_label(job, ex.capture_page(job), ENTITY_TAB)
            ex._settle(job, 2500)
            out["steps"].append({"step": "entity tab", "ok": ok})
            shot("1-entity")
            if not ok:
                out["error"] = "Entity tab not found"
                return out
            # 3b. the Customer row
            fr, ok = _in_frames(job, MARK_CUSTOMER_ROW_JS, CUSTOMER_TYPE)
            if fr is not None:
                fr.locator("[data-cargora-row]").first.click()
                ex._settle(job, 2000)
            out["steps"].append({"step": "customer row", "ok": bool(ok)})
            if not ok:
                out["error"] = "no Customer row on the Entity tab"
                shot("2-no-customer")
                return out
            # 3c. Edit
            _fr, how = _in_frames(job, CLICK_CAPTION_JS, "Edit")
            ex._settle(job, 2500)
            out["steps"].append({"step": "edit", "ok": bool(how), "link": how or ""})
            shot("3-edit")
            # 4. read Name + Address
            _fr, form = _in_frames(job, READ_FORM_JS)
            form = form or {}
            out["name"] = form.get("name") or ""
            out["branch_shown"] = form.get("branch") or ""
            out["branch"], out["branch_sno"] = split_branch(out["branch_shown"])
            out["steps"].append({"step": "read", "ok": bool(out["name"] and out["branch"]), **form})
            # 5. Cancel (the job's own Close and the logout follow in run_final_pull)
            _fr, how = _in_frames(job, CLICK_CAPTION_JS, "Cancel")
            ex._settle(job, 2000)
            out["steps"].append({"step": "cancel", "ok": bool(how), "link": how or ""})
            shot("4-cancel")
        finally:
            try:
                job.unroute("**/*", gate)
            except Exception:  # noqa: BLE001
                pass
        return out

    step.task = "erp_quotation_read"
    return step


def job_mode(job_no: str) -> str:
    """MAA/AI/38102/26-27 -> Air; MAA/SI/... -> Sea (the 2nd part: A = air, S = sea)."""
    parts = job_no.split("/")
    return "Sea" if len(parts) > 1 and parts[1][:1].upper() == "S" else "Air"


def job_branch(job_no: str) -> str:
    """MAA -> Chennai, BLR -> Bangalore, MUM -> Mumbai (the job list is per branch)."""
    return {"MAA": "Chennai", "BLR": "Bangalore", "MUM": "Mumbai"}.get(job_no.split("/")[0].upper(), "")
