"""A document as PDF files an ERP accepts, without losing what is printed on it (30 Dec 2026).

Live IMPEX takes only PDFs, 4 MB each. Two rules, both Mageshwar's: a document is never left out
because of its format or size, and it never becomes hard to read to get there.

  * Excel: only the document's own sheet, with the figures its sender saved (not recalculated),
    on paper big enough for the text to stay READABLE_PT - A4, A3 or A2, or two pages side by
    side - instead of 37 columns squeezed on one A4. The page is drawn, not a picture, so it
    stays sharp at any zoom. LibreOffice failing twice = a plain table of the same cells.
    Nothing is cut: a font the server lacks (Calibri) is replaced by one of about the same width,
    and a column or row whose text still would not fit is made bigger.
  * Too big: first without touching anything (repacked), then its pictures at 200 dpi, then 150.
    Never lower. Still too big = split between pages into parts, each filed as its own document.
Every smaller copy is compared with the original (pages, page size, text, look) before it is used."""
from __future__ import annotations

import copy
import logging
import math
import re
import statistics
import subprocess
import unicodedata
from pathlib import Path

logger = logging.getLogger(__name__)

READABLE_PT = 7.0
PICTURE_DPI = (200, 150)
_PAPERS = ((9, 595, 842), (8, 842, 1191), (66, 1191, 1684))   # A4, A3, A2: Excel's code, points
_MARGIN = 44                                                    # both sides together, points


# --- Excel ------------------------------------------------------------------------------------

_HAS = ("arial", "liberation", "helvetica", "times", "courier", "dejavu")
_SIGNS = ("wingdings", "webdings", "symbol", "marlett")
_SERIF = ("cambria", "georgia", "garamond", "book antiqua", "palatino", "century")


def _font(name: str | None) -> str | None:
    """The font to print with when the server has not got `name`: LibreOffice would take DejaVu
    Sans, a third wider than Calibri, and every tight heading would be cut."""
    low = (name or "").lower()
    if any(k in low for k in _HAS + _SIGNS):
        return None
    return "Liberation Serif" if any(k in low for k in _SERIF) else "Liberation Sans"


def _shown(cell) -> str:
    """About what the cell prints."""
    v, fmt = cell.value, str(cell.number_format or "")
    if hasattr(v, "strftime"):
        return "00-Mmm-0000" if "h" not in fmt.lower() else "00-Mmm-0000 00:00"
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        places = re.search(r"\.([0#]+)", fmt)
        if fmt == "General":
            return f"{v:.10g}"[:11]
        text = f"{v:,.{len(places.group(1)) if places else 0}f}" if "," in fmt else \
            f"{v:.{len(places.group(1)) if places else 0}f}"
        return text + ("$$$$" if re.search(r'[$"\[_(]', fmt) else "") + ("%%%" if "%" in fmt else "")
    return str(v)


def _long(text: str, font) -> float:
    """Width of one line in points, in the metrics of Arial."""
    import fitz

    size = float((font.sz if font else None) or 11)
    plain = "".join(c for c in text if ord(c) < 0x2000)
    return (fitz.get_text_length(plain, fontname="hebo" if font and font.b else "helv", fontsize=size)
            + (len(text) - len(plain)) * size)


WRAP_FROM = 160.0       # points: a sentence is broken into lines only in a column this wide


def _nothing_cut(ws, extra: float = 1.0) -> None:
    """Every text on the sheet gets the room it needs. The layout stays; only a column or a row
    that would cut its text grows. A text with free cells beside it already runs over them.
    `extra`: more room than measured, for a sheet that printed with a word missing."""
    from openpyxl.styles import Alignment
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.dimensions import ColumnDimension

    last = min(ws.max_column, 400)
    # One entry per column: Excel stores neighbours of the same width as one group.
    for letter, dim in list(ws.column_dimensions.items()):
        if dim.min and dim.max and dim.max > dim.min:
            first, end = dim.min, dim.max
            for k in range(first, min(end, last) + 1):
                one = ColumnDimension(ws, index=get_column_letter(k), width=dim.width, hidden=dim.hidden,
                                      min=k, max=k)
                one._style = dim._style
                ws.column_dimensions[get_column_letter(k)] = one
            if end > last >= first:
                dim_rest = ColumnDimension(ws, index=get_column_letter(last + 1), width=dim.width,
                                           hidden=dim.hidden, min=last + 1, max=end)
                ws.column_dimensions[get_column_letter(last + 1)] = dim_rest
    usual = float(ws.sheet_format.defaultColWidth or 8.43)
    tall = float(ws.sheet_format.defaultRowHeight or 15)

    def width(col: int) -> float:
        dim = ws.column_dimensions.get(get_column_letter(col))
        if dim is None:
            return usual * 5.25
        return 0.0 if dim.hidden else float(dim.width or usual) * 5.25

    merged = {(m.min_row, m.min_col): m for m in ws.merged_cells.ranges}
    cells = [c for c in _cells(ws) if c.value not in (None, "") and c.column <= last]
    full = {(c.row, c.column) for c in cells}
    for c in cells:
        new = _font(c.font.name if c.font else None)
        if new:
            f = copy.copy(c.font)
            f.name, f.scheme, f.family = new, None, None
            c.font = f

    def boxed(c):
        m = merged.get((c.row, c.column))
        return (c.row, m.max_row, c.column, min(m.max_col, last)) if m else (c.row, c.row, c.column, c.column)

    def free(row: int, col: int, step: int) -> float:
        room = 0.0
        while 1 <= col + step <= last + 6 and (row, col + step) not in full:
            col += step
            room += width(col)
        return room if col < last + 6 else 1e9      # nothing to its right: the page goes on

    usable = 20.0 * 72                               # no column is made wider than this helps
    for c in cells:                                  # columns first: heights depend on them
        r1, r2, c1, c2 = boxed(c)
        if ws.row_dimensions[r1].hidden or not width(c2):
            continue
        al, number = c.alignment, not isinstance(c.value, str)
        lines = _shown(c).split("\n")
        need = max(_long(x, c.font) for x in lines) * extra + 6
        room = sum(width(k) for k in range(c1, c2 + 1))
        if al.wrap_text or len(lines) > 1:           # the longest word must fit; the rest wraps
            need = max((_long(w, c.font) for x in lines for w in x.split()), default=0) * extra + 6
        elif not number and c1 == c2:
            side = al.horizontal
            right, left = free(r1, c2, 1), free(r1, c1, -1)
            room += 2 * min(right, left) if side in ("center", "centerContinuous") else \
                left if side == "right" else right
        if al.shrink_to_fit or al.text_rotation or need <= room:
            continue
        own = sum(width(k) for k in range(c1, c2 + 1))
        if number or need <= max(own * 1.8, own + 60) or need - own <= 40:
            letter = get_column_letter(c2)
            ws.column_dimensions[letter].width = min(usable, width(c2) + need - room) / 5.25
        else:                                        # a long sentence: more lines, not a wider page
            word = max((_long(w, c.font) for x in lines for w in x.split()), default=0) * extra + 6
            letter = get_column_letter(c2)
            ws.column_dimensions[letter].width = (width(c2) + max(0, max(WRAP_FROM, word) - own)) / 5.25
            a = copy.copy(al)
            c.alignment = Alignment(horizontal=a.horizontal, vertical=a.vertical, wrap_text=True,
                                    indent=a.indent)
    for c in cells:
        r1, r2, c1, c2 = boxed(c)
        if c.alignment.text_rotation or ws.row_dimensions[r1].hidden:
            continue
        size = float((c.font.sz if c.font else None) or 11)
        room = max(sum(width(k) for k in range(c1, c2 + 1)) - 6, 1)
        rows = _shown(c).split("\n")
        lines = sum(max(1, math.ceil(_long(x, c.font) * 1.06 * extra / room)) for x in rows) \
            if c.alignment.wrap_text else len(rows) if isinstance(c.value, str) and "\n" in c.value else 1
        have = sum(0 if ws.row_dimensions[k].hidden else float(ws.row_dimensions[k].height or tall)
                   for k in range(r1, r2 + 1))
        fixed = r1 != r2 or c1 != c2 or ws.row_dimensions[r2].height
        if fixed and lines * size * 1.2 > have + 0.5:
            ws.row_dimensions[r2].height = min(
                400, float(ws.row_dimensions[r2].height or tall) + lines * size * 1.2 - have)


def _cells(ws) -> list:
    """The cells the sheet really has, row by row. A sheet formatted down to its last row counts a
    million rows; iter_rows would make every one of them."""
    return [ws._cells[k] for k in sorted(ws._cells)]


def _columns(ws) -> tuple[float, float]:
    """(width in points of the columns that hold something, the usual text size on the sheet)."""
    from openpyxl.utils import column_index_from_string, range_boundaries

    lo, hi = 1, 0
    sizes: list[float] = []
    area = str(ws.print_area or "").split(",")[0].split("!")[-1].replace("$", "")
    box = None
    if area:
        try:
            box = range_boundaries(area)
        except ValueError:
            box = None
    for c in _cells(ws):
        if c.value in (None, "") or c.column > 400 or (box and box[0] and not (box[0] <= c.column <= box[2])):
            continue
        hi = max(hi, c.column)
        sizes.append(float(c.font.sz or 11) if c.font else 11.0)
    if box and box[0]:
        lo, hi = box[0], min(box[2], max(hi, box[0]))
    width = {}
    for letter, dim in ws.column_dimensions.items():
        first = dim.min or column_index_from_string(letter)
        for k in range(first, min(dim.max or first, 400) + 1):
            width[k] = 0.0 if dim.hidden else float(dim.width or 8.43)
    usual = float(ws.sheet_format.defaultColWidth or 8.43)
    return (sum(width.get(k, usual) for k in range(lo, hi + 1)) * 5.25,
            statistics.median(sizes) if sizes else 11.0)


def _paper(ws, stretch: float = 0.0) -> bool:
    """Keep the sender's own page setup when its text is readable and no column falls off the
    page; otherwise the smallest paper on which it is. `stretch`: 0 the first time; after a
    print that came out too small the sender's setup is dropped and the sheet counts as that much
    wider than its columns say (borders beyond the text are printed too). True = setup kept."""
    wide, size = _columns(ws)
    if not wide:
        return True
    wide *= stretch or 1.0
    ps = ws.page_setup
    fit = bool(ws.sheet_properties.pageSetUpPr and ws.sheet_properties.pageSetUpPr.fitToPage)
    now = next((p for p in _PAPERS if p[0] == int(ps.paperSize or 9)), _PAPERS[0])
    m = ws.page_margins
    usable = (now[2] if ps.orientation == "landscape" else now[1]) - (float(m.left or 0) + float(m.right or 0)) * 72
    scale = min(1.0, usable / wide) if fit else float(ps.scale or 100) / 100
    if not stretch and size * scale >= READABLE_PT - 0.5 and wide * scale <= usable * 0.99:
        return True
    need = min(1.0, READABLE_PT / size)
    code, orient, pages = 66, "landscape", 1
    for paper, w, h in _PAPERS:
        side = next((o for o, room in (("portrait", w), ("landscape", h))
                     if (room - _MARGIN) / wide >= need), None)
        if side:
            code, orient = paper, side
            break
    else:
        pages = max(1, math.ceil(wide * need / (_PAPERS[-1][2] - _MARGIN)))
    from openpyxl.worksheet.properties import PageSetupProperties

    ws.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=True)
    ps.paperSize, ps.orientation, ps.scale = code, orient, None
    ps.fitToWidth, ps.fitToHeight = pages, 0
    ws.col_breaks.brk = []
    for side in ("left", "right", "top", "bottom"):
        setattr(ws.page_margins, side, 0.3)
    return False


def _same(a, b) -> bool:
    return str(a or "").strip().lower() == str(b or "").strip().lower()


def _place_pictures(ws, before, root) -> None:
    """A logo never lies over text: beside it, smaller, or in room made above the first row."""
    from app.core import paper_drawings as pd

    for _again in range(2):
        now = pd.Grid(ws)
        busy = pd.texts(ws, now, _long, _shown)
        right = max([b[2] for b in busy] + [sum(now.w(k) for k in range(1, min(ws.max_column, 60) + 1))])
        trial = copy.deepcopy(root)
        short = pd._placed(trial, before, now, busy, right)
        if not short or _again:
            break
        first = next((k for k in range(1, 50) if now.h(k)), 1)      # room for it at the very top
        ws.row_dimensions[first].height = min(400, now.h(first) + short)
        for c in ws[first]:
            a = copy.copy(c.alignment)
            a.vertical = "bottom"
            c.alignment = a
    root[:] = trial[:]


def _one_sheet(src: Path, sheet: str | None, out: Path, stretch: float = 0.0,
               extra: float = 1.0) -> bool:
    """Write a copy of the workbook with only this document's sheet, showing the saved figures.
    True = printed the way its sender set it up."""
    from openpyxl import load_workbook

    from app.core import paper_drawings as pd

    book, shown = load_workbook(src), load_workbook(src, data_only=True)
    drawn: dict = {}
    keep = [ws.title for ws in book.worksheets if _same(ws.title, sheet)] or \
        [ws.title for ws in book.worksheets if ws.sheet_state == "visible"]
    kept = True
    if not keep:
        raise RuntimeError("the workbook has no visible sheet")
    for ws in list(book.worksheets):
        if ws.title not in keep:
            continue
        ws.sheet_state = "visible"
        saved = shown[ws.title]
        for c in _cells(ws):
            # A formula into another sheet or file would print as an error once it is gone.
            if c.data_type == "f":
                was = saved[c.coordinate].value
                if was is not None:
                    c.value = was
        before = pd.Grid(ws)
        _nothing_cut(ws, extra)
        try:
            drawing = pd.sheet_drawing(src, ws.title)
            if drawing:
                _place_pictures(ws, before, drawing[1])
                drawn[ws.title] = drawing
                ws._images, ws._charts = [], []
        except Exception as exc:  # noqa: BLE001 - openpyxl's own copy of the pictures is used
            logger.warning("%s: the drawings of %r could not be carried over: %s", src.name, ws.title, exc)
        kept = _paper(ws, stretch) and kept
    for title in [t for t in book.sheetnames if t not in keep]:
        del book[title]
    book.active = 0
    book.save(out)
    if drawn:
        pd.carry_over(src, out, drawn)
    return kept


def _text_size(pdf: Path) -> float:
    """The usual size of the text on the pages, in points (0 = no text)."""
    import fitz

    with fitz.open(pdf) as d:
        sizes = [sp["size"] for p in d for b in p.get_text("dict")["blocks"]
                 for ln in b.get("lines", []) for sp in ln["spans"] if sp["text"].strip()]
    return statistics.median(sizes) if sizes else 0.0


def _words_lost(book: Path, pdf: Path) -> int:
    """How many words of the sheet are not whole on its pages. LibreOffice leaves out a line that
    does not fit its cell, so a word that is missing here is one a person cannot read either."""
    import fitz
    from openpyxl import load_workbook
    from openpyxl.utils import range_boundaries

    def flat(t: str) -> str:
        t = t.replace("\u2103", " ").replace("\u2109", " ")      # a degree sign reads back differently
        return "".join(ch for ch in unicodedata.normalize("NFKC", t) if ch.isalnum()).lower()

    with fitz.open(pdf) as d:
        there = flat("".join(p.get_text() for p in d))
    lost = 0
    for ws in load_workbook(book).worksheets:
        area = str(ws.print_area or "").split(",")[0].split("!")[-1].replace("$", "")
        x1, y1, x2, y2 = (v or w for v, w in zip(range_boundaries(area) if area else (0,) * 4,
                                                 (1, 1, 1 << 14, 1 << 20)))
        for c in _cells(ws):
            if (isinstance(c.value, str) and x1 <= c.column <= x2 and y1 <= c.row <= y2
                    and not ws.row_dimensions[c.row].hidden
                    and not ws.column_dimensions[c.column_letter].hidden):
                lost += sum(1 for w in re.split(r"[^\w]+|\u2103|\u2109", c.value) if len(flat(w)) > 2 and flat(w) not in there)
    return lost


def _readable(book: Path, sheet: str | None, work: Path) -> Path:
    """The sheet printed, checked, and printed again while its text is small or a word is cut."""
    from app.core import office_convert as oc

    best, rank, stretch, extra = None, (), 0.0, 1.0
    for tries in range(4):
        try:
            single = work / f"sheet{tries}.xlsx"
            kept = _one_sheet(book, sheet, single, stretch, extra)
            made = oc.convert_to_pdf(single, work, work)
        except Exception:  # noqa: BLE001 - a second print is a bonus, the first one is needed
            if best is None:
                raise
            break
        size, lost = _text_size(made), _words_lost(single, made)
        small = bool(size) and size < READABLE_PT - 0.5
        if best is None or (-lost, min(size, READABLE_PT)) > rank:
            best, rank = made, (-lost, min(size, READABLE_PT))
        if not small and not lost:
            break
        if lost:
            extra += 0.15
        if small:
            stretch = 1.0 if kept else (stretch or 1.0) * READABLE_PT / size * 1.03
    if rank and rank[0]:
        logger.warning("%s: %d word(s) of sheet %r are not whole on the PDF", book.name, -rank[0], sheet)
    return best


def _plain_table(src: Path, sheet: str | None, out: Path) -> Path:
    """The sheet's cells as a simple table: what is left when LibreOffice cannot draw the file."""
    import html

    import fitz

    if src.suffix.lower() == ".xls":
        import xlrd

        book = xlrd.open_workbook(str(src))
        ws = next((s for s in book.sheets() if _same(s.name, sheet)), book.sheet_by_index(0))
        rows = [[ws.cell_value(r, c) for c in range(ws.ncols)] for r in range(ws.nrows)]
    else:
        from openpyxl import load_workbook

        book = load_workbook(src, data_only=True)
        ws = next((s for s in book.worksheets if _same(s.title, sheet)), book.worksheets[0])
        rows = [list(r) for r in ws.iter_rows(
            values_only=True, max_col=min(ws.max_column, 60),
            max_row=max((r for (r, _c), x in ws._cells.items() if x.value is not None), default=1))]
    rows = [["" if v is None else str(v) for v in r] for r in rows if any(v not in (None, "") for v in r)]
    if not rows:
        raise RuntimeError("the sheet is empty")
    used = [c for c in range(max(len(r) for r in rows)) if any(c < len(r) and r[c] for r in rows)]
    body = "".join("<tr>" + "".join(f"<td>{html.escape(r[c]) if c < len(r) else ''}</td>" for c in used)
                   + "</tr>" for r in rows)
    story = fitz.Story(html=f"<table>{body}</table>",
                       user_css="td{font-family:sans-serif;font-size:8px;border:1px solid #888;padding:2px}")
    page = fitz.paper_rect("a4-l" if len(used) <= 10 else "a3-l" if len(used) <= 18 else "a2-l")
    writer, more = fitz.DocumentWriter(str(out)), 1
    while more:
        dev = writer.begin_page(page)
        more, _ = story.place(page + (24, 24, -24, -24))
        story.draw(dev)
        writer.end_page()
    writer.close()
    return out


def excel_to_pdf(src: Path, sheet: str | None, work: Path) -> Path:
    from app.core import office_convert as oc

    work.mkdir(parents=True, exist_ok=True)
    try:
        book = src
        if src.suffix.lower() == ".xls":
            # Only a modern workbook can be cut down to one sheet.
            prof = work / "profile_xls"
            oc._run_soffice(["--convert-to", "xlsx", "--outdir", str(work), str(src)], prof, timeout=60)
            book = work / f"{src.stem}.xlsx"
        return _readable(book, sheet, work)
    except Exception as exc:  # noqa: BLE001 - there are two more ways
        logger.warning("%s: its sheet %r could not be printed alone: %s", src.name, sheet, str(exc)[:200])
    if src.suffix.lower() != ".xls":        # a whole .xls would carry the other documents too
        try:
            made = oc.convert_excel_sheets_to_pdfs(src, work, work)
            mine = next((pdf for name, pdf in made if _same(name, sheet)), None)
            if mine or len(made) == 1:
                return mine or made[0][1]
        except Exception as exc:  # noqa: BLE001
            logger.warning("%s: not converted by LibreOffice: %s", src.name, str(exc)[:200])
    return _plain_table(src, sheet, work / "table.pdf")


# --- size -------------------------------------------------------------------------------------

def _facts(path: Path) -> tuple[list, int]:
    import fitz

    with fitz.open(path) as d:
        return ([(round(p.rect.width), round(p.rect.height)) for p in d],
                sum(len("".join(p.get_text().split())) for p in d))


def _looks_same(small: Path, original: Path) -> bool:
    """Every page still shows the same picture: no block of it turned blank or black."""
    import fitz

    with fitz.open(small) as a, fitz.open(original) as b:
        for p, q in zip(a, b):
            x, y = (g.get_pixmap(dpi=18, colorspace=fitz.csGRAY, annots=True) for g in (p, q))
            if (x.width, x.height) != (y.width, y.height):
                return False
            off = sum(abs(m - n) > 60 for m, n in zip(x.samples, y.samples))
            if off > max(8, len(y.samples) * 0.01):
                return False
    return True


def _intact(small: Path, original: Path) -> bool:
    """The smaller copy has the same pages, page sizes, text and look."""
    try:
        pages, letters = _facts(original)
        pages2, letters2 = _facts(small)
        if not _looks_same(small, original):
            return False
    except Exception:  # noqa: BLE001 - an unreadable copy is not a copy
        return False
    return (len(pages) == len(pages2) and letters2 >= letters * 0.98
            and all(abs(a - c) < 3 and abs(b - d) < 3 for (a, b), (c, d) in zip(pages, pages2)))


def _repack(src: Path, out: Path) -> None:
    import fitz

    with fitz.open(src) as d:
        d.save(out, garbage=4, deflate=True, deflate_images=True, deflate_fonts=True)


def _at_dpi(src: Path, out: Path, dpi: int) -> None:
    mono = max(dpi, 300)        # black and white pages are tiny already: keep them crisp
    subprocess.run(
        ["gs", "-q", "-dNOPAUSE", "-dBATCH", "-dSAFER", "-sDEVICE=pdfwrite", "-dPDFSETTINGS=/printer",
         "-dCompatibilityLevel=1.5", "-dDetectDuplicateImages=true", "-dAutoRotatePages=/None",
         "-dColorConversionStrategy=/LeaveColorUnchanged",
         "-dDownsampleColorImages=true", "-dDownsampleGrayImages=true", "-dDownsampleMonoImages=true",
         "-dColorImageDownsampleType=/Bicubic", "-dGrayImageDownsampleType=/Bicubic",
         "-dColorImageDownsampleThreshold=1.1", "-dGrayImageDownsampleThreshold=1.1",
         f"-dColorImageResolution={dpi}", f"-dGrayImageResolution={dpi}",
         f"-dMonoImageResolution={mono}", f"-sOutputFile={out}", str(src)],
        check=True, timeout=120, capture_output=True)


def _split(src: Path, limit: int, out_dir: Path, stem: str) -> list[Path]:
    """The document between its pages, each part under the limit."""
    import fitz

    parts: list[Path] = []

    def write(first: int, last: int) -> None:
        path = out_dir / f"{stem}_part{len(parts) + 1}.pdf"
        with fitz.open(src) as whole, fitz.open() as part:
            part.insert_pdf(whole, from_page=first, to_page=last)
            part.save(path, garbage=4, deflate=True)
        if path.stat().st_size <= limit:
            parts.append(path)
            return
        path.unlink()
        if first == last:
            raise RuntimeError(f"page {first + 1} alone is over {limit / 1048576:g} MB")
        mid = (first + last) // 2
        write(first, mid)
        write(mid + 1, last)

    with fitz.open(src) as d:
        pages = d.page_count
    if pages < 2:
        raise RuntimeError(f"its one page is over {limit / 1048576:g} MB even at {PICTURE_DPI[-1]} dpi")
    write(0, (pages - 1) // 2)
    write((pages - 1) // 2 + 1, pages - 1)
    return parts


def under(pdf: Path, limit: int, out_dir: Path, stem: str) -> list[Path]:
    """`pdf` as one file of at most `limit` bytes, or as parts that are."""
    final = out_dir / f"{stem}.pdf"
    if pdf.stat().st_size <= limit:
        if pdf != final:
            final.write_bytes(pdf.read_bytes())
        return [final]
    best = pdf
    ways = [("repacked", _repack)] + [(f"{d} dpi", lambda s, o, d=d: _at_dpi(s, o, d)) for d in PICTURE_DPI]
    for how, make in ways:
        out = out_dir / f"{stem}-{how.replace(' ', '')}.pdf"
        try:
            make(pdf, out)
        except Exception as exc:  # noqa: BLE001 - the next way may still work
            logger.warning("%s could not be %s: %s", pdf.name, how, str(exc)[:200])
            continue
        if not out.exists() or not _intact(out, pdf):
            logger.warning("%s: the %s copy lost something and was not used", pdf.name, how)
            continue
        if out.stat().st_size < best.stat().st_size:
            best = out
        if out.stat().st_size <= limit:
            out.replace(final)
            return [final]
    return _split(best, limit, out_dir, stem)


def safe_stem(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("_") or "document"
