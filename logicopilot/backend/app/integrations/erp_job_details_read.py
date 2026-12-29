"""One Live IMPEX job's own screen, READ ONLY - the values a Daily Status Report and the Bond Documents pack need.

Read inside the quotation robot's visit (app/core/job_details.py), and again at night: Tracking + Icegate only.

The steps, on one open job (run_final_pull opens it and closes it with the job's own Close, never Save):
  1. General tab (open already): importer, Importer Ref No (JUSDA's Batch No / Expeditors' EI Ref No),
     B/E Heading (MOOWR + department), warehouse code, BE type, FCL/LCL, BE number + date, CFS ...
  2. Shipment tab: the shipment grid - vessel / voyage, GLD (goods landing = inward date), IGM, MBL, HBL,
     packages, gross weight
  3. Product tab: the first product's description and CTH
  4. Bond/Cert. tab: the bond type and number
  5. Invoice tab: the invoice grid (number, date, terms, currency, value)
  6. Invoice > "Value Totals(Calculated)": the whole job's assessable value, BCD, SWS, IGST and total duty
  7. Tracking (an icon tab): each milestone's name as the screen shows it + its date, and the two remarks
  8. Icegate (an icon tab): ICEGATE's messages - OOC with the challan's TotAmount, gate pass, examination order
The supplier is NOT read: its sub-tab ("Supplier / Seller Details") loads through a post named
EditInvoiceItem, which the job guard blocks (it names "edit") - the guard is not loosened for it.
Only tab clicks: nothing is typed, nothing is saved. The job guard of run_final_pull blocks every
data-changing post as always; a tab is clicked only if erp_explorer.tab_allowed() calls it safe.

Learned from three real jobs on 17 Dec 2026 (MAA/SI/03953, 04224, 03714 /26-27). The step keeps the raw
capture (fields + tables); parse() turns it into DSR values, so the reading can be tested without a browser.
CLI: `python -m app.cli erp-job-details-read --job-no MAA/SI/04224/26-27`.
"""
from __future__ import annotations

import re
from pathlib import Path

TOTALS = "Value Totals(Calculated)"
# The order matters (29 Dec 2026): the Product tab cannot be clicked any more once Value Totals is open, and the two icon
# tabs do not open any more after the Product / Invoice tabs (their click is taken, nothing loads) - so those come first.
TABS = ("Shipment", "Product", "Bond/Cert.", "Invoice", TOTALS)
ICON_TABS = ("Tracking", "Icegate")          # no text on them, only a title
FULL = ICON_TABS + TABS                      # a DSR job
BOND = ("Icegate", "Shipment", "Invoice", TOTALS)   # a bonded-warehouse importer's job
LIGHT = ICON_TABS                            # the nightly look at a job read in full before

# The Tracking tab: each milestone is a row holding small tables of its own (so DUMP_JS and tracking_erp_look.TABLES_JS,
# which take innermost tables only, never see name and date together). From each visible date box, its own row's text.
MILESTONES_JS = r"""
() => { const out = [];
  for (const box of document.querySelectorAll('input[id*="dgStage"][id$="_dteStageDate"]')) {
    if (box.offsetParent === null) continue;
    let name = '';
    for (let tr = box.closest('tr'); tr; tr = tr.parentElement && tr.parentElement.closest('tr')) {
      if (tr.querySelectorAll('input[id$="_dteStageDate"]').length > 1) break;      // the whole grid: too far
      name = (tr.innerText || '').replace(/dd-mmm-yyyy( hh:mm)?/ig, ' ').replace(/[*\s]+/g, ' ').trim();
      if (/[A-Za-z]/.test(name)) break;
      name = '';
    }
    const tick = document.getElementById(box.id.replace('_dteStageDate', '_chkStageDate'));
    out.push({name: name.slice(0, 60), date: (box.value || '').trim(), done: !!(tick && tick.checked)});
  }
  return out; }
"""

# Every visible field (id, the text before it, its value) and every visible table (cell text) of a frame.
DUMP_JS = r"""
() => {
  const vis = e => e && e.offsetParent !== null;
  const txt = e => (e.textContent || '').replace(/\s+/g, ' ').trim();
  const lab = el => {
    const td = el.closest('td'); if (td) { let p = td.previousElementSibling;
      while (p) { const t = txt(p); if (t) return t.slice(0, 60); p = p.previousElementSibling; } }
    return '';
  };
  const fields = [];
  for (const el of document.querySelectorAll('input, select, textarea')) {
    if (!vis(el)) continue;
    const t = (el.type || '').toLowerCase();
    if (['hidden', 'button', 'submit', 'image', 'reset', 'checkbox', 'radio'].includes(t)) continue;
    const v = el.tagName === 'SELECT' ? (el.selectedIndex >= 0 ? el.options[el.selectedIndex].text : '') : el.value;
    fields.push({id: el.id || el.name || '', label: lab(el), value: (v || '').replace(/\s+/g, ' ').trim().slice(0, 300)});
  }
  const tables = [];
  for (const tb of document.querySelectorAll('table')) {
    if (!vis(tb) || tb.querySelector('table')) continue;
    const rows = [...tb.rows].filter(vis).slice(0, 40).map(r => [...r.cells].map(c => txt(c).slice(0, 200)));
    if (rows.length && rows.some(r => r.length >= 2)) tables.push(rows);
  }
  const loading = /Loading\.\.\./.test(document.body ? document.body.innerText || '' : '');
  return {fields, tables, loading};
}
"""


def _capture(job) -> dict:
    out: dict = {"fields": [], "tables": [], "milestones": [], "loading": False}
    for fr in job.frames:
        try:
            got = fr.evaluate(DUMP_JS)
        except Exception:  # noqa: BLE001 - a frame that went away
            continue
        out["fields"] += got.get("fields") or []
        out["tables"] += got.get("tables") or []
        try:
            out["milestones"] += fr.evaluate(MILESTONES_JS) or []
        except Exception:  # noqa: BLE001
            pass
        out["loading"] = out["loading"] or bool(got.get("loading"))
    return out


def _click_text(job, label: str) -> bool:
    """Click the first VISIBLE element whose text is exactly the label, in any frame (a tab's name can also be
    hidden text elsewhere on the page - 17 Dec 2026: "Product")."""
    for fr in job.frames:
        try:
            loc = fr.get_by_text(label, exact=True)
            for i in range(min(loc.count(), 10)):
                el = loc.nth(i)
                if el.is_visible():
                    el.click(timeout=5000)
                    return True
        except Exception:  # noqa: BLE001
            continue
    return False


def _click_icon(job, title: str) -> bool:
    """Click the one icon tab of the job with this title."""
    for fr in job.frames:
        try:
            loc = fr.locator(f'a[id*="MainTabsLink"][title="{title}"]')
            if loc.count() == 1 and loc.first.is_visible():
                loc.first.click(timeout=5000)
                return True
        except Exception:  # noqa: BLE001
            continue
    return False


def _opened(tab: str, cap: dict) -> bool:
    """The tab's own content is on the screen - a click alone does not say so."""
    if tab == "Tracking":
        return bool(cap["milestones"])
    if tab == "Icegate":
        return any("Trans Type" in [_clean(c) for c in row] for tb in cap["tables"] for row in tb)
    return tab != TOTALS or bool(_totals(cap))


def read_tabs(job, tabs, jno: str = "") -> dict:
    """The tabs of an open job: {"tabs": [read], "missed": [not found], "raw", "data"}. The window must show job `jno`
    before AND after - else nothing of it is kept."""
    from app.core import erp_explorer as ex
    from app.integrations.erp_quotation_read import IS_JOB_JS, _in_frames

    def is_job() -> bool:
        return not jno or bool(_in_frames(job, IS_JOB_JS, jno)[1])

    if not is_job():
        return {"tabs": [], "missed": list(tabs), "raw": {}, "data": {}, "error": f"the screen does not show job {jno} - nothing read"}
    raw: dict = {}
    clicked: list[str] = []
    if "Shipment" in tabs:                     # a full read starts on the General tab
        _click_text(job, "General")            # open already when the job was just opened
        ex._settle(job, 1500)
        raw["General"] = _capture(job)
        clicked.append("General")
    for tab in tabs:
        if not ex.tab_allowed(tab) or not (_click_icon if tab in ICON_TABS else _click_text)(job, tab):
            continue
        ex._settle(job, 2500)
        got = _capture(job)
        if not _opened(tab, got):
            job.wait_for_timeout(2500)         # its content can come in a moment after the tab
            got = _capture(job)
            if not _opened(tab, got):
                continue                       # missed: what was read before is kept
        raw[tab] = got
        clicked.append(tab)
    if not is_job():
        return {"tabs": [], "missed": list(tabs), "raw": {}, "data": {}, "error": f"the screen no longer shows job {jno} - nothing kept"}
    return {"tabs": clicked, "missed": [t for t in tabs if t not in clicked], "raw": raw, "data": parse(raw)}


def details_step(tabs=FULL):
    """The per-job step for run_final_pull(show_me=...): tab clicks only, see read_tabs()."""
    def step(job, ctx, folder: Path, jstamp: str, report: dict) -> dict:
        return read_tabs(job, tabs, report.get("_open_job_no") or "")

    step.task = "erp_job_details_read"
    step.fast = True
    return step


# --------------------------------------------------------------------------------------------- parsing

GENERAL = {                      # DSR value -> the end of the field's id on the General tab
    "job_date": "dtJobDate", "job_received": "dtJobRecdDate", "mode": "ddlTransMode", "be_type": "ddlBEType",
    "consignment": "ddlConsignType", "delivery_mode": "ddlDelyMode", "importer": "puOrgName_txtName",
    "importer_branch": "puOrgAddress_ddlCodeTop", "iec": "txtIECode", "importer_ref_no": "txtImpRefNo",
    "cfs": "puCFSPopup_txtName", "port_of_shipment": "puPortShipment_txtName",
    "country_of_origin": "puCntryOrigin_txtName", "be_heading": "txtBEHeading",
    "warehouse_code": "txtWareHouseCode", "quotation": "puQuotationPopup_txtName", "be_no": "txtBENumber",
    "be_date": "dtBEDate", "job_owner": "ddlAsgnedTo", "importer_address": "puOrgAddress_txtName",
}
TOTAL_ROWS = {"total assessable value": "assessable_value", "total basic duty": "bcd", "total sws duty": "sws",
              "total igst": "igst", "total duty": "duty_total"}
_TOTAMOUNT = re.compile(r"TotAmount\s*=\s*([\d,]+(?:\.\d+)?)", re.I)
_STAMP = re.compile(r"^\d{2}-[A-Za-z]{3}-\d{4}\b")
# The shipment grid's columns in screen order (Live IMPEX 17 Dec 2026): Shipping Line, Vessel Name and Voyage
# No are a frozen part drawn as a table of their own; the main row repeats them empty.
SHIPMENT_COLS = ("shipping_line", "vessel", "voyage", "vessel_berthing", "gld", "last_free_date", "igm_no",
                 "igm_date", "mbl_no", "mbl_date", "hbl_no", "hbl_date", "packages", "gross_wt", "net_wt",
                 "volume", "chargeable_wt", "marks", "line_no")
_DATE = re.compile(r"^\d{2}-[A-Za-z]{3}-\d{4}$")
_NONE = {"dd-mmm-yyyy", "dd-mmm-yyyy hh:mm"}


def _clean(v) -> str:
    v = " ".join(str(v or "").split())
    return "" if v.lower() in _NONE else v


def _field(cap: dict, suffix: str) -> str:
    for f in cap.get("fields") or []:
        if (f.get("id") or "").endswith(suffix):
            return _clean(f.get("value"))
    return ""


def _shipment(cap: dict) -> dict:
    out: dict = {}
    after_frozen_head = False
    for tb in cap.get("tables") or []:
        rows = [[_clean(c) for c in row] for row in tb]
        if any(r[:3] == ["Shipping Line", "Vessel Name", "Voyage No"] for r in rows):
            after_frozen_head = len(rows[0]) == 3          # the frozen part's own header table
            continue
        for cells in rows:
            if len(cells) >= len(SHIPMENT_COLS) - 1 and any(_DATE.match(c) for c in cells[4:12]):
                for k, v in zip(SHIPMENT_COLS, cells):
                    if v and not out.get(k):
                        out[k] = v
            elif after_frozen_head and len(cells) == 3 and cells[1] and not out.get("vessel"):
                out["shipping_line"] = out.get("shipping_line") or cells[0]
                out["vessel"], out["voyage"] = cells[1], cells[2]
        if any(len(r) == 3 for r in rows):
            after_frozen_head = False
    return {k: v for k, v in out.items() if v}


def _invoices(cap: dict) -> list[dict]:
    rows, seen = [], set()
    for tb in cap.get("tables") or []:
        for row in tb:
            cells = [_clean(c) for c in row]
            if len(cells) >= 6 and cells[0].isdigit() and _DATE.match(cells[2]) and cells[1] not in seen:
                seen.add(cells[1])
                rows.append({"no": cells[1], "date": cells[2], "terms": cells[3], "currency": cells[4],
                             "value": cells[7] if len(cells) > 7 and cells[7] else cells[5]})
    return rows


def _products(cap: dict) -> list[dict]:
    out = []
    for tb in cap.get("tables") or []:
        for row in tb:
            cells = [_clean(c) for c in row]
            if len(cells) >= 7 and cells[0].isdigit() and re.fullmatch(r"\d{8}", cells[6]):
                desc = re.sub(r"^\[[^\]]*\]\s*", "", cells[1])          # "[1B48AC60W-600-GB] CHASSIS" -> "CHASSIS"
                out.append({"description": desc, "cth": cells[6], "qty": cells[2], "unit": cells[3]})
    return out


def _bond(cap: dict) -> dict:
    for tb in cap.get("tables") or []:
        for row in tb:
            cells = [_clean(c) for c in row]
            if len(cells) >= 3 and ":" in cells[1] and re.fullmatch(r"\d{5,}", cells[2]):
                return {"bond_type": cells[1], "bond_no": cells[2]}
    return {}


def amount(v) -> str:
    """"1,021,470.46 INR" -> "1021470.46"; "" when it is not an amount in rupees."""
    m = re.fullmatch(r"([\d,]+(?:\.\d+)?)\s*(?:INR)?", _clean(v), re.I)
    return m.group(1).replace(",", "") if m else ""


def _totals(cap: dict) -> dict:
    out: dict = {}
    for tb in cap.get("tables") or []:
        for row in tb:
            cells = [_clean(c) for c in row]
            key = TOTAL_ROWS.get(cells[0].rstrip(" :").lower()) if len(cells) >= 2 else None
            if key and key not in out:
                value = next((amount(c) for c in cells[1:] if amount(c)), "")
                if value:
                    out[key] = value
    return out


def _tracking(cap: dict) -> dict:
    """{"milestones": {name on the screen: date}, "remarks", "customer_remark"} - the names are never assumed."""
    out: dict = {}
    stones = {}
    for m in cap.get("milestones") or []:
        name, when = _clean(m.get("name")), _clean(m.get("date"))
        if name:
            stones[name] = when
    if stones:
        out["milestones"] = stones
    out["remarks"] = _field(cap, "txtRemark")
    out["customer_remark"] = _field(cap, "txtCustRemark")
    return out


def _icegate(cap: dict) -> dict:
    """ICEGATE's messages: the first date of each kind; the OOC message's challan amount. A message Live IMPEX skipped
    ("(SKIPPED-...": the same one received again) says nothing new."""
    out: dict = {"icegate_read": "1"}
    kinds = {"out of charge": "ooc_message", "gate pass": "gate_pass", "b/e examination order": "exam_order",
             "processed b/e": "processed_be"}
    rows = []
    for tb in cap.get("tables") or []:
        for row in tb:
            cells = [_clean(c) for c in row]
            if len(cells) >= 3 and _STAMP.match(cells[0]) and not cells[2].upper().startswith("(SKIPPED"):
                rows.append(cells)
    for cells in rows:                         # newest first on the screen: the last one written = the first message
        key = kinds.get(cells[1].lower())
        if key:
            out[key] = cells[0]
        m = _TOTAMOUNT.search(cells[2])
        if m and not out.get("challan_amount"):        # the newest challan
            out["challan_amount"] = m.group(1).replace(",", "")
    return out


# The values each night's look brings: replaced as a whole by a later one (a milestone taken back is empty again).
TRACKING_KEYS = ("milestones", "remarks", "customer_remark")
ICEGATE_KEYS = ("icegate_read", "ooc_message", "gate_pass", "exam_order", "processed_be", "challan_amount")


def parse(raw: dict) -> dict:
    """The DSR values from one job's capture ({tab: {"fields", "tables"}}). Missing values are left out."""
    gen = raw.get("General") or {}
    data = {k: v for k, suf in GENERAL.items() if (v := _field(gen, suf))}
    data.update(_shipment(raw.get("Shipment") or {}))
    inv = _invoices(raw.get("Invoice") or {})
    if inv:
        data["invoices"] = inv
    prod = _products(raw.get("Product") or {})
    if prod:
        data["description"], data["cth"] = prod[0]["description"], prod[0]["cth"]
        data["cths"] = sorted({p["cth"] for p in prod})
    data.update(_bond(raw.get("Bond/Cert.") or {}))
    data.update(_totals(raw.get(TOTALS) or {}))
    if raw.get("Tracking"):
        data.update(_tracking(raw["Tracking"]))
    if raw.get("Icegate"):
        data.update(_icegate(raw["Icegate"]))
    return {k: v for k, v in data.items() if v not in ("", None, [], {})}
