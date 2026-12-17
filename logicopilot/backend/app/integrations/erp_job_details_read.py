"""DSR: read one Live IMPEX job's own screen (spare login, READ ONLY) - the values a Daily Status Report needs.

The steps, on one open job (run_final_pull opens it and closes it with the job's own Close, never Save):
  1. General tab (open already): importer, Importer Ref No (JUSDA's Batch No / Expeditors' EI Ref No),
     B/E Heading (MOOWR + department), warehouse code, BE type, FCL/LCL, BE number + date, CFS ...
  2. Shipment tab: the shipment grid - vessel / voyage, GLD (goods landing = inward date), IGM, MBL, HBL,
     packages, gross weight
  3. Product tab: the first product's description and CTH
  4. Bond/Cert. tab: the bond type and number
  5. Invoice tab: the invoice grid (number, date, terms, currency, value)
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

TABS = ("Shipment", "Product", "Bond/Cert.", "Invoice")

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
    out = {"fields": [], "tables": [], "loading": False}
    for fr in job.frames:
        try:
            got = fr.evaluate(DUMP_JS)
        except Exception:  # noqa: BLE001 - a frame that went away
            continue
        out["fields"] += got.get("fields") or []
        out["tables"] += got.get("tables") or []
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


def details_step():
    """The per-job step for run_final_pull(show_me=...): returns {"raw": {tab: capture}, "data": parse(raw)}."""
    from app.core import erp_explorer as ex

    def step(job, ctx, folder: Path, jstamp: str, report: dict) -> dict:
        raw: dict = {"General": _capture(job)}
        clicked: list[str] = []
        for tab in TABS:
            if not ex.tab_allowed(tab) or not _click_text(job, tab):
                continue
            ex._settle(job, 2500)
            clicked.append(tab)
            raw[tab] = _capture(job)
        try:
            job.screenshot(path=str(folder / f"{jstamp}-dsr.png"), full_page=True)
        except Exception:  # noqa: BLE001
            pass
        return {"tabs": clicked, "raw": raw, "data": parse(raw)}

    return step


# --------------------------------------------------------------------------------------------- parsing

GENERAL = {                      # DSR value -> the end of the field's id on the General tab
    "job_date": "dtJobDate", "job_received": "dtJobRecdDate", "mode": "ddlTransMode", "be_type": "ddlBEType",
    "consignment": "ddlConsignType", "delivery_mode": "ddlDelyMode", "importer": "puOrgName_txtName",
    "importer_branch": "puOrgAddress_ddlCodeTop", "iec": "txtIECode", "importer_ref_no": "txtImpRefNo",
    "cfs": "puCFSPopup_txtName", "port_of_shipment": "puPortShipment_txtName",
    "country_of_origin": "puCntryOrigin_txtName", "be_heading": "txtBEHeading",
    "warehouse_code": "txtWareHouseCode", "quotation": "puQuotationPopup_txtName", "be_no": "txtBENumber",
    "be_date": "dtBEDate", "job_owner": "ddlAsgnedTo",
}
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
    return {k: v for k, v in data.items() if v not in ("", None, [])}
