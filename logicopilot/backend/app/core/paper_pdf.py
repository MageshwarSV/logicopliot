"""A document as PDF files an ERP accepts, without losing what is printed on it (30 Dec 2026).

Live IMPEX takes only PDFs, 4 MB each. Two rules, both Mageshwar's: a document is never left out
because of its format or size, and it never becomes hard to read to get there.

  * Excel: only the document's own sheet, with the figures its sender saved (not recalculated),
    on paper big enough for the text to stay READABLE_PT - A4, A3 or A2, or two pages side by
    side - instead of 37 columns squeezed on one A4. The page is drawn, not a picture, so it
    stays sharp at any zoom. LibreOffice failing twice = a plain table of the same cells.
  * Too big: first without touching anything (repacked), then its pictures at 200 dpi, then 150.
    Never lower. Still too big = split between pages into parts, each filed as its own document.
Every smaller copy is compared with the original (pages, page size, text, look) before it is used."""
from __future__ import annotations

import logging
import math
import re
import statistics
import subprocess
from pathlib import Path

logger = logging.getLogger(__name__)

READABLE_PT = 7.0
PICTURE_DPI = (200, 150)
_PAPERS = ((9, 595, 842), (8, 842, 1191), (66, 1191, 1684))   # A4, A3, A2: Excel's code, points
_MARGIN = 44                                                    # both sides together, points


# --- Excel ------------------------------------------------------------------------------------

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
    for row in ws.iter_rows(max_col=min(ws.max_column, 400)):
        for c in row:
            if c.value in (None, "") or (box and box[0] and not (box[0] <= c.column <= box[2])):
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
    usable = (now[2] if ps.orientation == "landscape" else now[1]) - _MARGIN
    scale = min(1.0, usable / wide) if fit else float(ps.scale or 100) / 100
    if not stretch and size * scale >= READABLE_PT - 0.5 and wide * scale <= usable * 1.03:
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


def _one_sheet(src: Path, sheet: str | None, out: Path, stretch: float = 0.0) -> bool:
    """Write a copy of the workbook with only this document's sheet, showing the saved figures.
    True = printed the way its sender set it up."""
    from openpyxl import load_workbook

    book, shown = load_workbook(src), load_workbook(src, data_only=True)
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
        for row in ws.iter_rows():
            for c in row:
                # A formula into another sheet or file would print as an error once it is gone.
                if c.data_type == "f":
                    was = saved[c.coordinate].value
                    if was is not None:
                        c.value = was
        kept = _paper(ws, stretch) and kept
    for title in [t for t in book.sheetnames if t not in keep]:
        del book[title]
    book.active = 0
    book.save(out)
    return kept


def _text_size(pdf: Path) -> float:
    """The usual size of the text on the pages, in points (0 = no text)."""
    import fitz

    with fitz.open(pdf) as d:
        sizes = [sp["size"] for p in d for b in p.get_text("dict")["blocks"]
                 for ln in b.get("lines", []) for sp in ln["spans"] if sp["text"].strip()]
    return statistics.median(sizes) if sizes else 0.0


def _readable(book: Path, sheet: str | None, work: Path) -> Path:
    """The sheet printed, measured, and printed again on more paper while its text is small."""
    from app.core import office_convert as oc

    best, best_size, stretch = None, -1.0, 0.0
    for tries in range(3):
        try:
            copy = work / f"sheet{tries}.xlsx"
            kept = _one_sheet(book, sheet, copy, stretch)
            made = oc.convert_to_pdf(copy, work, work)
        except Exception:  # noqa: BLE001 - a second print is a bonus, the first one is needed
            if best is None:
                raise
            break
        size = _text_size(made)
        if size > best_size:
            best, best_size = made, size
        if not size or size >= READABLE_PT - 0.5:
            break
        stretch = 1.0 if kept else (stretch or 1.0) * READABLE_PT / size * 1.03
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
        rows = [list(r) for r in ws.iter_rows(values_only=True, max_col=min(ws.max_column, 60))]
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
