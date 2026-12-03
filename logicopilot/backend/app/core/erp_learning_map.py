"""Learning map in both directions: template field <-> ERP Excel column (self-learning ERP, phase 1).

(Not the ERP Field Configuration page - that is app/core/erp_field_map.py.)

Built from the template's own excel_config (the same config that builds the workbook the ERP
receives - app/core/excel_entry.py), read only. Forward it says which column each field goes to;
backward it turns ANY workbook in that layout back into template-field values:

  - the workbook Cargora sent (rebuilt with build_for_job, or the operator's edited copy), and
  - the ERP's own final data (Live IMPEX "Download Job Data" uses the upload template's sheets).

Both come out in one shape, so SENT and FINAL compare field by field whatever the ERP:

    {"job":      {"Invoice Number": "INV-1", ...},              # job-scope sheets, first row
     "lines":    {"ITEMS": [{"#row": "1", "Product CTH": "8471"}, ...], ...},
     "erp_only": {"LICENSE": [{"LicNo": "123"}], "GENERAL": [{"AD_Code": "6390005"}]}}

Columns are matched by HEADER TEXT under the sheet's header row (case and spaces ignored), not by
position, so a download whose columns come in another order still reads right. Literal columns
('0.00', 'KGS') and pick_by columns are listed in the map but not read back as fields: they hold
no extracted value to learn from. Serial columns (#row / #invoice) are read as the line's key.
"""
from __future__ import annotations

import re
from datetime import date, datetime
from pathlib import Path

from app.core.excel_entry import SERIALS, _literals, sheet_plans


def _hkey(text) -> str:
    return re.sub(r"[\s_\-.]+", "", str(text or "")).lower()


def field_map(config: dict | None) -> list[dict]:
    """One entry per column of every sheet the config fills:
    {sheet, header_row, scope, header, column, field, kind, from_document, standard_field}.
    kind: field (reads a template field) | serial (#row / #invoice) | literal (a fixed value)
    | pick (another field chooses the source) | unmapped. standard_field is "" until the field
    is linked to Cargora's standard list (later phases)."""
    out: list[dict] = []
    for plan in sheet_plans(config or {}):
        for col in plan["columns"]:
            if not isinstance(col, dict):
                continue
            fld = str(col.get("field") or "").strip()
            if fld in SERIALS:
                kind = "serial"
            elif isinstance(col.get("pick_by"), dict):
                kind = "pick"
            elif fld:
                kind = "field"
            elif _literals(col) is not None:
                kind = "literal"
            else:
                kind = "unmapped"
            out.append({
                "sheet": plan["sheet"] or "", "header_row": plan["header_row"], "scope": plan["scope"],
                "header": str(col.get("header") or "").strip(), "column": str(col.get("column") or ""),
                "field": fld, "kind": kind, "from_document": str(col.get("from_document") or ""),
                "standard_field": str(col.get("standard_field") or ""),
            })
    return out


def column_for_field(fmap: list[dict], field: str) -> list[dict]:
    """Forward: where a template field lands in the ERP workbook (may be several columns)."""
    return [e for e in fmap if e["kind"] == "field" and e["field"] == field]


def field_for_column(fmap: list[dict], sheet: str, header: str) -> dict | None:
    """Backward: which template field an ERP column holds (None = not a learnable field)."""
    for e in fmap:
        if e["sheet"].lower() == (sheet or "").lower() and _hkey(e["header"]) == _hkey(header):
            return e
    return None


def cell_text(value) -> str:
    """A cell as text, the same way for both sides: 12.0 -> "12", dates -> 2026-12-03, None -> ""."""
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.date().isoformat() if value.time() == datetime.min.time() else value.isoformat(sep=" ")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def read_workbook(path: str | Path, fmap: list[dict]) -> dict[str, list[dict]]:
    """Every row under the header of every sheet: {sheet: [{header: text}, ...]}. Sheets the
    map names use its header row; any other sheet of the workbook (the ERP's LICENSE, SW_* ...
    that Cargora does not fill) uses the map's most common header row. Reading stops at the
    first fully empty row. A sheet the map names but the workbook lacks comes back empty."""
    from collections import Counter

    from openpyxl import load_workbook

    wanted: dict[str, int] = {}
    for e in fmap:
        wanted.setdefault(e["sheet"], e["header_row"])
    usual = Counter(wanted.values()).most_common(1)[0][0] if wanted else 1
    wb = load_workbook(filename=str(path), data_only=True, read_only=True)
    try:
        by_lower = {n.lower(): n for n in wb.sheetnames}
        known = {k.lower() for k in wanted}
        for n in wb.sheetnames:
            if n.lower() not in known:
                wanted[n] = usual
        out: dict[str, list[dict]] = {}
        for sheet, header_row in wanted.items():
            name = by_lower.get((sheet or "").lower())
            if not name:
                out[sheet] = []
                continue
            rows = list(wb[name].iter_rows(min_row=header_row, values_only=True))
            if not rows:
                out[sheet] = []
                continue
            headers = [cell_text(h) for h in rows[0]]
            data = []
            for r in rows[1:]:
                texts = [cell_text(v) for v in r]
                if not any(texts):
                    break
                data.append({h: t for h, t in zip(headers, texts) if h})
            out[sheet] = data
        return out
    finally:
        wb.close()


def to_fields(sheet_rows: dict[str, list[dict]], fmap: list[dict]) -> dict:
    """Workbook rows (read_workbook) -> {"job": {field: value}, "lines": {sheet: [...]},
    "erp_only": {sheet: [{header: value}, ...]}}. A field fed into several columns keeps its
    first non-empty value. erp_only holds every column no template field feeds (sheets with
    nothing in such columns are left out)."""
    out: dict = {"job": {}, "lines": {}, "erp_only": {}}
    by_sheet: dict[str, list[dict]] = {}
    for e in fmap:
        by_sheet.setdefault(e["sheet"], []).append(e)
    for sheet, rows in sheet_rows.items():
        # Columns no template field feeds: the ERP's own (empty in what Cargora sends, maybe
        # filled by a person in the ERP), fixed values and pick_by columns. Kept by header so the
        # comparison sees work done in the ERP that Cargora does not do yet.
        fed = {_hkey(e["header"]) for e in by_sheet.get(sheet, []) if e["kind"] in ("field", "serial")}
        extra = [{h: v for h, v in r.items() if _hkey(h) not in fed} for r in rows]
        if any(any(x.values()) for x in extra):
            out["erp_only"][sheet] = extra
    for sheet, entries in by_sheet.items():
        rows = sheet_rows.get(sheet) or []
        scope = entries[0]["scope"]
        def _pick(row: dict) -> dict:
            norm = {_hkey(h): v for h, v in row.items()}
            vals: dict[str, str] = {}
            for e in entries:
                if e["kind"] not in ("field", "serial"):
                    continue
                v = norm.get(_hkey(e["header"]), "")
                if v and not vals.get(e["field"]):
                    vals[e["field"]] = v
                vals.setdefault(e["field"], v)
            return vals
        if scope == "job":
            for k, v in (_pick(rows[0]) if rows else {}).items():
                if k in SERIALS:
                    continue
                if v and not out["job"].get(k):
                    out["job"][k] = v
                out["job"].setdefault(k, v)
        else:
            out["lines"][sheet] = [_pick(r) for r in rows]
    return out


def read_as_fields(path: str | Path, config: dict | None) -> dict:
    """One call: a workbook in the template's ERP layout -> template-field values."""
    fmap = field_map(config)
    return to_fields(read_workbook(path, fmap), fmap)
