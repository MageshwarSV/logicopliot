"""Read a table out of a mail's body, group its rows, and build the table that goes back.

Used by "Mail table → ERP" (app/core/mail_table_runs.py), first for Ex-Bond checklist mails.
Nothing here knows about Ex-Bond: the columns, the grouping column and the result column all
come from the mailbox's table_run_config.

  find_table   the first table in the mail (newest reply first) that has every configured
               column. Headings are compared without case, spaces or punctuation, so
               "WH.BOE NO", "WH.BOE\\nNO" and "Wh Boe No" are the same column.
  fill_down    a blank cell in a group-level column means "same as the line above": one BOE
               with three part numbers is written as one BOE number and two blank lines.
  group_rows   one group per value of the grouping column, in the order the mail lists them.
  reply_html / reply_xlsx   the mail's own table with the result column added (or filled in,
               when the mail already had it), result on each group's first line.
"""
from __future__ import annotations

import io
import re
from html import escape
from html.parser import HTMLParser


def norm(text: str | None) -> str:
    return re.sub(r"[^a-z0-9]", "", (text or "").lower())


class _Tables(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tables: list[list[list[str]]] = []
        self._stack: list[list[list[str]]] = []
        self._row: list[str] | None = None
        self._cell: list[str] | None = None
        self._span = 1

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            t: list[list[str]] = []
            self._stack.append(t)
            self.tables.append(t)
        elif tag == "tr" and self._stack:
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell = []
            try:
                self._span = max(1, min(20, int(dict(attrs).get("colspan") or 1)))
            except ValueError:
                self._span = 1
        elif tag == "br" and self._cell is not None:
            self._cell.append(" ")

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._cell is not None and self._row is not None:
            text = re.sub(r"\s+", " ", "".join(self._cell)).strip()
            self._row.append(text)
            self._row.extend([""] * (self._span - 1))
            self._cell = None
        elif tag == "tr" and self._row is not None and self._stack:
            if any(c for c in self._row):
                self._stack[-1].append(self._row)
            self._row = None
        elif tag == "table" and self._stack:
            self._stack.pop()

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)


def html_tables(html: str) -> list[list[list[str]]]:
    p = _Tables()
    p.feed(html or "")
    return [t for t in p.tables if len(t) >= 2]


def _alternatives(needed) -> list[dict]:
    """Each needed column as {"names": its accepted headings, normalised, the configured name
    first, "optional"}: "WH.BOE NO", ["WH.BOE NO", "BOE"] or {"names": [...], "optional": True} (since 11 Dec 2026 a column can be headed differently
    in another customer file - Foxconn BLR's "BOE" / "Sub Material" / "Port")."""
    out = []
    for c in needed or []:
        optional = isinstance(c, dict) and bool(c.get("optional"))
        names = c.get("names") if isinstance(c, dict) else c
        names = [names] if isinstance(names, str) else list(names or [])
        names = [norm(n) for n in names if norm(n)]
        if names:
            out.append({"names": names, "optional": optional})
    return out


def match_columns(row: list[str], alts: list[dict]) -> dict | None:
    """{norm(heading): index} of a heading row holding every needed column under one of its
    names - each found under another name is also listed under its configured name, so the
    rest of the run reads it by that one name - or None."""
    col = {norm(c): i for i, c in enumerate(row) if norm(c)}
    if not any(not a["optional"] for a in alts):
        return None
    for a in alts:
        names = a["names"]
        hit = next((n for n in names if n in col), None)
        if hit is None:
            if a["optional"]:      # may be missing from the file (it has a default)
                continue
            return None
        col.setdefault(names[0], col[hit])
    return col


def find_table(html: str, needed: list) -> dict | None:
    """{"headers": [...], "rows": [[...]], "col": {norm(heading): index}} of the first table
    having every needed column (heading row = the first row holding them all), or None."""
    alts = _alternatives(needed)
    for t in html_tables(html):
        for h_idx, row in enumerate(t[:5]):
            col = match_columns(row, alts)
            if col is not None:
                width = len(row)
                rows = [(r + [""] * width)[:width] for r in t[h_idx + 1:]]
                rows = [r for r in rows if any(c.strip() for c in r)]
                return {"headers": row, "rows": rows, "col": col}
    return None


# ------------------------------------------------------------------ tables in Excel attachments
#
# Since 2026-12-11: Foxconn sends the Ex-Bond checklist as an Excel file inside an attached
# mail ("FATP - ... .eml" holding "FATP-Dec wk 02 ... .xlsx"), one per plant (FATP, MLB), and
# nothing in the body. The documents come first: every Excel sheet, at any depth, that has every
# configured column is used, in the mail's order; only when none has them is the body read.

_EXCEL = (".xlsx", ".xlsm", ".xls")


def _cell_text(v) -> str:
    """An Excel cell as the body tables give it: dates as 24-Nov-2025, whole numbers without
    '.0', other numbers without float noise (456.96350000000007 -> 456.9635)."""
    import datetime as _dt

    if v is None:
        return ""
    if isinstance(v, (_dt.datetime, _dt.date)):
        return v.strftime("%d-%b-%Y")
    if isinstance(v, bool):
        return str(v)
    if isinstance(v, float):
        if v.is_integer():
            return str(int(v))
        return ("%.6f" % v).rstrip("0").rstrip(".")
    return re.sub(r"\s+", " ", str(v)).strip()


def _sheets(name: str, data: bytes) -> list[tuple[str, list[list[str]]]]:
    """[(sheet name, rows as text)] of one Excel file; [] when it cannot be read."""
    out: list[tuple[str, list[list[str]]]] = []
    try:
        if name.lower().endswith(".xls"):
            import datetime as _dt

            import xlrd

            book = xlrd.open_workbook(file_contents=data)
            for sh in book.sheets():
                rows = []
                for r in range(sh.nrows):
                    row = []
                    for c in range(sh.ncols):
                        cell = sh.cell(r, c)
                        v = cell.value
                        if cell.ctype == xlrd.XL_CELL_DATE:
                            v = _dt.datetime(*xlrd.xldate_as_tuple(v, book.datemode))
                        row.append(_cell_text(v))
                    rows.append(row)
                out.append((sh.name, rows))
        else:
            import openpyxl

            wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
            try:
                for ws in wb.worksheets:
                    out.append((ws.title, [[_cell_text(v) for v in r] for r in ws.iter_rows(values_only=True)]))
            finally:
                wb.close()
    except Exception:  # noqa: BLE001 - an unreadable file is simply not a table
        return []
    return out


def _excel_files(msg) -> list[tuple[str, bytes]]:
    """(file name, bytes) of every Excel attachment at any depth: inside attached mails
    (message/rfc822 parts) and inside .eml FILES attached as plain files."""
    import email as _email

    found: list[tuple[str, bytes]] = []

    def visit(m, depth: int) -> None:
        if depth > 5:
            return
        for part in m.walk():
            name = part.get_filename() or ""
            low = name.lower()
            if low.endswith(_EXCEL):
                data = part.get_payload(decode=True)
                if data:
                    found.append((name, data))
            elif low.endswith(".eml") and part.get_content_type() != "message/rfc822":
                data = part.get_payload(decode=True)
                if data:
                    visit(_email.message_from_bytes(data), depth + 1)

    visit(msg, 0)
    return found


def excel_tables(msg, needed: list) -> list[dict]:
    """Every table in the mail's Excel attachments having every needed column, in mail order:
    {"name": "<file> / <sheet>", "headers", "rows", "col"} - the same shape as find_table."""
    alts = _alternatives(needed)
    out: list[dict] = []
    for fname, data in _excel_files(msg):
        for sheet, rows in _sheets(fname, data):
            for h_idx, row in enumerate(rows[:10]):
                col = match_columns(row, alts)
                if col is not None:
                    width = len(row)
                    body = [(r + [""] * width)[:width] for r in rows[h_idx + 1:]]
                    body = [r for r in body if any(c.strip() for c in r)]
                    if body:
                        out.append({"name": f"{fname} / {sheet}", "headers": row, "rows": body, "col": col})
                    break
    return out


def candidate_tables(msg, html: str) -> list[dict]:
    """Every table the mail carries, for the AI reading (mail_table_runs.ai_find_table) when no
    table has the configured headings: each Excel sheet (attachments at any depth) and each table
    of the mail's body (newest reply first) - {"id", "name", "rows"}, rows as text, blank rows out.
    Nothing is matched here; the AI says which one holds the lines and which heading is which."""
    out: list[dict] = []
    for fname, data in _excel_files(msg):
        for sheet, rows in _sheets(fname, data):
            rows = [r for r in rows if any(c.strip() for c in r)]
            if len(rows) >= 2:
                out.append({"id": f"T{len(out) + 1}", "name": f"{fname} / {sheet}", "rows": rows})
    for n, t in enumerate(html_tables(html), 1):
        rows = [r for r in t if any(c.strip() for c in r)]
        if len(rows) >= 2:
            out.append({"id": f"T{len(out) + 1}", "name": f"mail body, table {n}", "rows": rows})
    return out[:40]


def combine(tables: list[dict]) -> dict:
    """One table out of several with the same columns (FATP + MLB): the first one's headings,
    each other's rows lined up by heading; "starts" marks where each source begins so a blank
    cell is never filled from the previous file, and "sources" names them for the reply."""
    first = tables[0]
    headers = list(first["headers"])
    col = dict(first["col"])
    rows: list[list[str]] = []
    sources = []
    for t in tables:
        start = len(rows)
        for r in t["rows"]:
            line = [""] * len(headers)
            for key, i in t["col"].items():
                j = col.get(key)
                if j is not None and i < len(r):
                    line[j] = r[i]
            rows.append(line)
        sources.append({"name": t.get("name") or "", "start": start, "end": len(rows)})
    return {"headers": headers, "rows": rows, "col": col,
            "starts": [s["start"] for s in sources], "sources": sources}


def fill_down(table: dict, columns: list[str]) -> list[list[str]]:
    """Rows with blank cells of these columns copied from the line above (never across the
    start of another source file - table["starts"])."""
    idx = [table["col"][norm(c)] for c in columns if norm(c) in table["col"]]
    starts = set(table.get("starts") or [])
    out, last = [], {}
    for n, r in enumerate(table["rows"]):
        if n in starts:
            last = {}
        r = list(r)
        for i in idx:
            if r[i].strip():
                last[i] = r[i]
            elif i in last:
                r[i] = last[i]
        out.append(r)
    return out


def group_rows(table: dict, cfg: dict) -> list[dict]:
    """One group per value of cfg["group_by"], in mail order:
    {"key", "lines": [row indexes], "values": {field: first line's value} for group-level
    columns, "rows": {field: [every line's value]} for per-line columns, "existing": result
    already written in the mail for it (then it is skipped - never entered twice), "left_out":
    the only_if column's value of each line the filter kept out}."""
    cols = cfg.get("columns") or []
    group_by = cfg.get("group_by") or ""
    group_cols = [group_by] + [c["column"] for c in cols if not c.get("per_line")]
    filled = fill_down(table, group_cols)
    gi = table["col"].get(norm(group_by))
    ri = table["col"].get(norm(cfg.get("result_column") or ""))
    # only_if {"column", "in"}: a line whose value of that column is not one of these is not
    # entered (Foxconn BLR: only Custom House INMAA1). A group left with no line is "skipped".
    cond = cfg.get("only_if") or {}
    allowed = {norm(v) for v in cond.get("in") or []}
    # a column's "default" stands in when the file has no such column or the cell is blank
    # (Flex's Ex-Bond list has no Custom House: default INMAA1)
    defaults = {norm(c["column"]): str(c.get("default") or "").strip() for c in cols}

    def cell(r: list[str], column: str) -> str | None:
        i = table["col"].get(norm(column))
        v = r[i].strip() if i is not None else ""
        return v or defaults.get(norm(column)) or (None if i is None else "")

    filter_on = bool(cond.get("in")) and (norm(cond.get("column") or "") in table["col"]
                                          or bool(defaults.get(norm(cond.get("column") or ""))))
    groups: dict[str, dict] = {}
    for n, r in enumerate(filled):
        key = (r[gi] if gi is not None else "").strip()
        if not key:
            continue
        g = groups.get(key)
        if g is None:
            g = groups[key] = {"key": key, "lines": [], "values": {}, "rows": {}, "existing": "",
                               "left_out": []}
            for c in cols:
                v = cell(r, c["column"])
                if v is not None and not c.get("per_line"):
                    g["values"][c.get("field") or c["column"]] = v
        if filter_on:
            v = cell(r, cond["column"]) or ""
            if norm(v) not in allowed:
                g["left_out"].append(v or "blank")
                continue
        g["lines"].append(n)
        for c in cols:
            v = cell(r, c["column"])
            if v is not None and c.get("per_line"):
                g["rows"].setdefault(c.get("field") or c["column"], []).append(v)
        if ri is not None and table["rows"][n][ri].strip() and not g["existing"]:
            g["existing"] = table["rows"][n][ri].strip()
    return list(groups.values())


def result_table(table: dict, cfg: dict, results: dict[str, str]) -> tuple[list[str], list[list[str]]]:
    """The mail's own table (as written - continuation lines stay blank) with the result column
    added or filled in; each group's result on its first line."""
    headers = list(table["headers"])
    rcol = cfg.get("result_column") or "RESULT"
    ri = table["col"].get(norm(rcol))
    if ri is None:
        headers.append(rcol)
    gi = table["col"].get(norm(cfg.get("group_by") or ""))
    filled = fill_down(table, [cfg.get("group_by") or ""])
    rows, seen = [], set()
    for n, r in enumerate(table["rows"]):
        r = list(r)
        key = filled[n][gi].strip() if gi is not None else ""
        val = results.get(key, "") if key and key not in seen else ""
        if key:
            seen.add(key)
        if ri is None:
            r.append(val)
        elif val:
            r[ri] = val
        rows.append(r)
    return headers, rows


def reply_html(intro: str, sections: list[tuple[str, list[str], list[list[str]]]]) -> str:
    """The answer mail's body: the intro, then one table per section (title, headers, rows) -
    one per source Excel file (FATP, MLB ...), each under its file name; a body table untitled."""
    parts = []
    for title, headers, rows in sections:
        th = "".join(f'<th style="border:1px solid #9aa5b1;padding:4px 8px;background:#dbe8f3">{escape(h)}</th>'
                     for h in headers)
        trs = "".join(
            "<tr>" + "".join(f'<td style="border:1px solid #9aa5b1;padding:4px 8px">{escape(c)}</td>' for c in r)
            + "</tr>" for r in rows)
        if title:
            parts.append(f"<p><b>{escape(title)}</b></p>")
        parts.append(f'<table style="border-collapse:collapse;font-size:12px"><tr>{th}</tr>{trs}</table>')
    many = len(sections) > 1
    return (f'<div style="font-family:Calibri,Arial,sans-serif;font-size:13px">'
            f"<p>{escape(intro)}</p>" + "".join(parts)
            + f"<p>{'Each table is' if many else 'The same table is'} attached as an Excel file.</p></div>")


def reply_xlsx(headers: list[str], rows: list[list[str]], sheet: str = "Result") -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Border, Font, PatternFill, Side

    wb = Workbook()
    ws = wb.active
    ws.title = sheet[:31]
    thin = Side(style="thin", color="9AA5B1")
    box = Border(left=thin, right=thin, top=thin, bottom=thin)
    ws.append(headers)
    for c in ws[1]:
        c.font = Font(bold=True)
        c.fill = PatternFill("solid", fgColor="DBE8F3")
        c.border = box
    for r in rows:
        ws.append(r)
    for row in ws.iter_rows(min_row=2):
        for c in row:
            c.border = box
    for i, h in enumerate(headers, 1):
        width = max([len(str(h))] + [len(str(r[i - 1])) for r in rows if i - 1 < len(r)])
        ws.column_dimensions[ws.cell(row=1, column=i).column_letter].width = min(40, width + 2)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
