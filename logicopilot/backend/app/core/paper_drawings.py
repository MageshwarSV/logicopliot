"""The pictures, shapes and text boxes of an Excel sheet, kept when the sheet is printed alone.

openpyxl, which cuts a workbook down to one sheet (paper_pdf.py), drops everything drawn on it but
plain pictures: a text box, a line or a company stamp saved as EMF would be missing on the PDF. So
the sheet's own drawing part is carried over from the original file as it is, with two changes:
a picture keeps the size its sender gave it although columns grew, and a logo that would cover text
is moved to the nearest free place, made smaller only when there is none (30 Dec 2026)."""
from __future__ import annotations

import io
import posixpath
import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

XDR = "{http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing}"
REL = "{http://schemas.openxmlformats.org/package/2006/relationships}"
DOC = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
MAIN = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
CT = "{http://schemas.openxmlformats.org/package/2006/content-types}"
EMU = 12700             # one point
LOGO_ROWS = 14          # a picture that starts below this is a stamp or a signature: it stays


class Grid:
    """Where the columns and rows of a sheet are, in points."""

    def __init__(self, ws) -> None:
        from openpyxl.utils import column_index_from_string

        self.cols: dict[int, float] = {}
        for letter, dim in ws.column_dimensions.items():
            first = dim.min or column_index_from_string(letter)
            for k in range(first, min(dim.max or first, 500) + 1):
                self.cols[k] = 0.0 if dim.hidden else float(dim.width or 8.43) * 5.25
        self.rows = {k: 0.0 if d.hidden else float(d.height) if d.height else None
                     for k, d in ws.row_dimensions.items()}
        self.col0 = float(ws.sheet_format.defaultColWidth or 8.43) * 5.25
        self.row0 = float(ws.sheet_format.defaultRowHeight or 15)

    def w(self, col: int) -> float:
        return self.cols.get(col, self.col0)

    def h(self, row: int) -> float:
        got = self.rows.get(row)
        return self.row0 if got is None else got

    def x(self, col: int) -> float:             # left edge of a column, counted from 1
        return sum(self.w(k) for k in range(1, col))

    def y(self, row: int) -> float:
        return sum(self.h(k) for k in range(1, row))

    def cell(self, x: float, y: float) -> tuple[int, float, int, float]:
        col = row = 1
        while x >= self.w(col) and col < 500:
            x -= self.w(col)
            col += 1
        while y >= self.h(row) and row < 5000:
            y -= self.h(row)
            row += 1
        return col, x, row, y


def texts(ws, grid: Grid, long, shown) -> list[tuple[float, float, float, float]]:
    """The rectangle every text near the top really covers on the page."""
    merged = {(m.min_row, m.min_col): m for m in ws.merged_cells.ranges}
    out = []
    for (row, col), c in list(ws._cells.items()):
        if row > LOGO_ROWS + 20 or col > 400 or c.value is None or not str(c.value).strip():
            continue
        m = merged.get((c.row, c.column))
        r2, c2 = (m.max_row, min(m.max_col, 400)) if m else (c.row, c.column)
        x1, x2 = grid.x(c.column), grid.x(c2 + 1)
        y1, y2 = grid.y(c.row), grid.y(r2 + 1)
        if x2 <= x1 or y2 <= y1:
            continue
        lines = shown(c).split("\n")
        w = max(long(t, c.font) for t in lines)
        size = float((c.font.sz if c.font else None) or 11) * 1.2
        if c.alignment.wrap_text:
            n = sum(max(1, int(long(t, c.font) * 1.06 // max(x2 - x1, 1)) + 1) for t in lines)
            w = min(w, x2 - x1)
        else:
            n = len(lines)
        side = c.alignment.horizontal
        if side in ("center", "centerContinuous", "distributed"):
            left = (x1 + x2 - w) / 2
        elif side == "right" or (side in (None, "general") and not isinstance(c.value, str)):
            left = x2 - w
        else:
            left = x1
        tall = min(n * size, y2 - y1)
        top = {"top": y1, "center": (y1 + y2 - tall) / 2}.get(c.alignment.vertical, y2 - tall)
        out.append((left, top, left + w, top + tall))
    return out


def covers(box, others) -> bool:
    x1, y1, x2, y2 = box
    return any(min(x2, b[2]) - max(x1, b[0]) > 1 and min(y2, b[3]) - max(y1, b[1]) > 1 for b in others)


def free_place(box, busy, right: float):
    """`box` on the nearest place where it covers nothing, smaller only if it must; None = nowhere."""
    x1, y1, x2, y2 = box
    if not covers(box, busy):
        return box
    for scale in (1.0, 0.85, 0.7, 0.55, 0.42):
        w, h = (x2 - x1) * scale, (y2 - y1) * scale
        if scale < 1 and h < 18:
            break
        spots = []
        for top in {max(0.0, y1 + d) for d in (0, -8, 8, -16, 16)}:
            x = 0.0
            while x + w <= max(right, x2):
                spots.append((abs(x - x1) + 3 * abs(top - y1), x, top))
                x += 4
            spots.append((3 * abs(top - y1), x1, top))
        for _far, x, top in sorted(spots):
            if not covers((x, top, x + w, top + h), busy):
                return x, top, x + w, top + h
    return None


# --- the drawing part ---------------------------------------------------------------------------

def _rels(z: zipfile.ZipFile, part: str) -> dict[str, tuple[str, str, bool]]:
    """{relationship id: (type, part it points to, is outside the file)}"""
    path = posixpath.join(posixpath.dirname(part), "_rels", posixpath.basename(part) + ".rels")
    if path not in z.namelist():
        return {}
    out = {}
    for r in ET.fromstring(z.read(path)).iter(REL + "Relationship"):
        target, outside = r.get("Target", ""), r.get("TargetMode") == "External"
        if not outside:
            target = target.lstrip("/") if target.startswith("/") else \
                posixpath.normpath(posixpath.join(posixpath.dirname(part), target))
        out[r.get("Id")] = (r.get("Type", ""), target, outside)
    return out


def _sheet_parts(z: zipfile.ZipFile) -> dict[str, str]:
    rels = _rels(z, "xl/workbook.xml")
    return {s.get("name"): rels[s.get(f"{{{DOC}}}id")][1]
            for s in ET.fromstring(z.read("xl/workbook.xml")).iter(MAIN + "sheet")
            if s.get(f"{{{DOC}}}id") in rels}


def _parse(data: bytes):
    """The tree, and every prefix the file declares: ElementTree forgets the unused ones, which
    other parts of the drawing name in plain text (Requires="a14")."""
    names = {}
    for _e, (prefix, uri) in ET.iterparse(io.BytesIO(data), events=("start-ns",)):
        names.setdefault(prefix, uri)
        try:
            if prefix:
                ET.register_namespace(prefix, uri)
        except ValueError:
            pass
    return ET.fromstring(data), names


def _write(root, names: dict) -> bytes:
    text = ET.tostring(root, encoding="unicode")
    head = text[:text.index(">")]
    add = "".join(f' xmlns:{p}="{u}"' for p, u in names.items() if p and f"xmlns:{p}=" not in head)
    cut = len(re.match(r"<[^\s/>]+", text).group(0))
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n' + text[:cut] + add + text[cut:]).encode()


def _num(node, tag: str) -> float:
    return float(node.findtext(XDR + tag) or 0)


def _placed(root, before: Grid, now: Grid, busy: list, right: float) -> float:
    """Give every picture its sender's size, and a logo a place where it covers no text. Returns
    how many points of room the top of the sheet still needs for one that has none."""
    short = 0.0
    for anchor in list(root):
        kind = anchor.tag.replace(XDR, "")
        if kind not in ("twoCellAnchor", "oneCellAnchor") or anchor.find(XDR + "pic") is None:
            continue
        a, b, size = anchor.find(XDR + "from"), anchor.find(XDR + "to"), anchor.find(XDR + "ext")
        col, row = int(_num(a, "col")) + 1, int(_num(a, "row")) + 1
        dx, dy = _num(a, "colOff") / EMU, _num(a, "rowOff") / EMU
        if kind == "twoCellAnchor":
            w = before.x(int(_num(b, "col")) + 1) + _num(b, "colOff") / EMU - before.x(col) - dx
            h = before.y(int(_num(b, "row")) + 1) + _num(b, "rowOff") / EMU - before.y(row) - dy
        else:
            w, h = float(size.get("cx")) / EMU, float(size.get("cy")) / EMU
        if w <= 0 or h <= 0:
            continue
        x, y = now.x(col) + min(dx, now.w(col)), now.y(row) + min(dy, now.h(row))
        box = (x, y, x + w, y + h)
        if row <= LOGO_ROWS and w < right * 0.6 and h < 200:
            found = free_place(box, busy, right)
            if found is None:
                short = max(short, h + 4)
            box = found or box
            busy.append(box)
        col, dx, row, dy = now.cell(box[0], box[1])
        new = ET.Element(XDR + "oneCellAnchor")
        start = ET.SubElement(new, XDR + "from")
        for tag, val in (("col", col - 1), ("colOff", round(dx * EMU)), ("row", row - 1), ("rowOff", round(dy * EMU))):
            ET.SubElement(start, XDR + tag).text = str(int(val))
        ET.SubElement(new, XDR + "ext", cx=str(round((box[2] - box[0]) * EMU)), cy=str(round((box[3] - box[1]) * EMU)))
        for child in anchor:
            if child.tag not in (XDR + "from", XDR + "to", XDR + "ext"):
                new.append(child)
        root[list(root).index(anchor)] = new
    return short


def sheet_drawing(src: Path, title: str):
    """(name of the drawing part, its parsed tree, prefixes) of a sheet, or None."""
    with zipfile.ZipFile(src) as z:
        part = _sheet_parts(z).get(title)
        for kind, target, _out in _rels(z, part).values() if part else ():
            if kind.endswith("/drawing") and target in z.namelist():
                return (target, *_parse(z.read(target)))
    return None


def carry_over(src: Path, out: Path, drawings: dict[str, tuple]) -> None:
    """Put each sheet's drawing ({title: sheet_drawing()}) into the workbook `out`, with every
    part it uses (pictures, charts)."""
    with zipfile.ZipFile(src) as old, zipfile.ZipFile(out) as new:
        parts = {n: new.read(n) for n in new.namelist()}
        have = set(old.namelist())
        sheets = _sheet_parts(new)
        types = ET.fromstring(parts["[Content_Types].xml"])
        old_types = ET.fromstring(old.read("[Content_Types].xml"))
        copied = set()
        for n, (title, (part, root, names)) in enumerate(drawings.items()):
            parts[part] = _write(root, names)
            todo = [part]
            while todo:
                p = todo.pop()
                if p in copied:
                    continue
                copied.add(p)
                if p != part:
                    parts[p] = old.read(p)
                rel = posixpath.join(posixpath.dirname(p), "_rels", posixpath.basename(p) + ".rels")
                if rel in have:
                    parts[rel] = old.read(rel)
                    todo += [t for _k, t, outside in _rels(old, p).values() if not outside and t in have]
            sheet, rid = sheets[title], f"rIdDrawn{n}"
            rel = posixpath.join(posixpath.dirname(sheet), "_rels", posixpath.basename(sheet) + ".rels")
            line = f'<Relationship Id="{rid}" Type="{DOC}/drawing" Target="/{part}"/>'
            if rel in parts:
                parts[rel] = parts[rel].decode().replace("</Relationships>", line + "</Relationships>").encode()
            else:
                parts[rel] = (f'<Relationships xmlns="{REL[1:-1]}">{line}</Relationships>').encode()
            xml = parts[sheet].decode()
            at = re.search(r"<(legacyDrawing|legacyDrawingHF|picture|oleObjects|controls|webPublishItems"
                           r"|tableParts|extLst)\b|</worksheet>", xml).start()
            parts[sheet] = (xml[:at] + f'<drawing xmlns:r="{DOC}" r:id="{rid}"/>' + xml[at:]).encode()
        known = {t.get("Extension", "").lower() for t in types.iter(CT + "Default")}
        for t in old_types:
            if t.tag == CT + "Default" and t.get("Extension", "").lower() not in known:
                types.insert(0, t)
            elif t.tag == CT + "Override" and t.get("PartName", "").lstrip("/") in copied:
                types.append(t)
        ET.register_namespace("", CT[1:-1])
        parts["[Content_Types].xml"] = ET.tostring(types, encoding="utf-8", xml_declaration=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in parts.items():
            z.writestr(name, data)
