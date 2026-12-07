"""Rebuild an item table that Document AI returned as COLUMNS instead of rows.

THE SYMPTOM. Allison's commercial invoice prints its item table with no ruling lines and wide
gaps between the columns. Document AI does not see a table there at all: it returns each
COLUMN as one paragraph, so a page comes back as

    29548558\\n29548558\\n29531116\\n...          (every material, stacked)
    BEARING-ROLLER\\nPAN ASSEMBLY-OIL\\n...      (every description, stacked)
    3,933\\n3,840\\n800\\n...                     (every quantity, stacked)

Nothing downstream can pair a material with its own quantity from that, so most of the
products never become rows. On JOB-D8E802 (production) one product came through out of
thirty; on JOB-F48C5F fifteen out of forty-three.

WHY NOT JUST TURN THE PAGE. Several of these pages are also scanned sideways, and turning
them upright was the obvious suspect - it is not the cause. Measured on the real pages: with
the image turned to its correct upright orientation Document AI STILL returns this table as
columns (JOB-D8E802 page 1, turned 270 degrees: the headers come back one per line and the
PO column is still a single stacked block). The layout defeats its table detector whichever
way up the page is, so page_turn.py's work - which is right, and does help the field reading -
cannot fix this one.

WHAT THIS DOES INSTEAD. The OCR response already carries every TOKEN with its own bounding
box, and those boxes are correct even when the grouping is not. So the rows are rebuilt from
the token geometry:

  1. find the paragraphs that are really stacked columns (several short values, one per line);
  2. group the ones that share a horizontal band - three or more side by side is a table;
  3. put every token in that band into the column whose x-range holds it;
  4. group the tokens into rows by their y-centre, a row at a time;
  5. hand back ONE table block in place of those column paragraphs.

No OCR call, no AI call, no new dependency - the tokens are already in the response, so this
costs nothing beyond the arithmetic. Everything after it (structure_engine, extraction) sees
an ordinary table block and needs no change.

FAIL-SAFE, like every other reader in this package: a page that does not show the symptom is
returned exactly as it came, and any error at all leaves the blocks untouched. The worst case
is the behaviour we have today.
"""
from __future__ import annotations

import logging
import statistics

logger = logging.getLogger(__name__)

#: A paragraph holding at least this many short values, one per line, is a stacked column.
MIN_STACKED_VALUES = 3
#: The longest a stacked value may be. A column of materials or quantities is short; a
#: paragraph of prose that happens to have line breaks is not, and must not be taken apart.
MAX_STACKED_VALUE = 40
#: Columns side by side in one band before it counts as a table. Two is a label/value pair,
#: which structure_engine already reads correctly - taking those apart would be a regression.
MIN_COLUMNS = 3
#: How close two token y-centres must be to sit on the same row, as a share of the median
#: token height in the band. Measured on the real pages: a row's own tokens vary by well
#: under half a token height, and the next row is a whole height away.
ROW_TOLERANCE = 0.6
#: A token may sit this far outside a column's own x-range and still belong to it, as a share
#: of that column's width - OCR boxes are a shade wider or narrower than the paragraph's.
COLUMN_SLACK = 0.35
#: How wide a gap between two tokens starts a new column, counted in characters of this
#: page's own print. Inside a cell the widest gap is a single space; between two columns of
#: a printed table it is several. Three is comfortably clear of both.
COLUMN_GAP_CHARS = 3.0


def _stacked_values(block: dict) -> list[str]:
    """The short, one-per-line values of a block that is really a column, else []."""
    if block.get("kind") != "paragraph":
        return []
    lines = [ln.strip() for ln in (block.get("text") or "").split("\n") if ln.strip()]
    if len(lines) < MIN_STACKED_VALUES:
        return []
    if max(len(ln) for ln in lines) > MAX_STACKED_VALUE:
        return []
    return lines


def _overlaps(a: dict, b: dict) -> bool:
    """Do these two blocks share a horizontal band?"""
    top, bottom = max(a["y0"], b["y0"]), min(a["y1"], b["y1"])
    if bottom <= top:
        return False
    shorter = min(a["y1"] - a["y0"], b["y1"] - b["y0"]) or 1
    return (bottom - top) / shorter >= 0.5


def _bands(columns: list[dict]) -> list[list[dict]]:
    """Group stacked columns that stand side by side in the same band."""
    bands: list[list[dict]] = []
    for col in sorted(columns, key=lambda c: (c["y0"], c["x0"])):
        for band in bands:
            if any(_overlaps(col, other) for other in band):
                band.append(col)
                break
        else:
            bands.append([col])
    return bands


def _column_of(token: dict, columns: list[dict]) -> int | None:
    """Which column this token belongs to, by where its middle sits."""
    mid = (token["x0"] + token["x1"]) / 2
    for i, col in enumerate(columns):
        slack = (col["x1"] - col["x0"]) * COLUMN_SLACK
        if col["x0"] - slack <= mid <= col["x1"] + slack:
            return i
    return None


def _columns_from_tokens(tokens: list[dict]) -> list[dict]:
    """The band's real columns, read off where its tokens actually sit.

    The stacked paragraphs say WHERE the table is, but they are not a reliable list of its
    columns: Document AI emits some columns as one stacked paragraph and leaves others as
    loose tokens, so going by the paragraphs alone drops those columns and their values land
    in a neighbour (a quantity printed into the container column - seen on JOB-D8E802).

    Reading the gaps in the tokens' own x-coverage finds every column, emitted or not. A gap
    counts as a column break when it is wider than a typical character of this page's print,
    which is measured here rather than fixed, so a dense page and an airy one both work.
    """
    spans = sorted((t["x0"], t["x1"]) for t in tokens)
    widths = [t["x1"] - t["x0"] for t in tokens if t["x1"] > t["x0"]]
    chars = [max(1, len((t.get("text") or ""))) for t in tokens if t["x1"] > t["x0"]]
    if not widths:
        return []
    # A typical character width, from this page's own print.
    per_char = statistics.median(w / c for w, c in zip(widths, chars))
    min_gap = per_char * COLUMN_GAP_CHARS
    columns: list[list[float]] = []
    for x0, x1 in spans:
        if columns and x0 - columns[-1][1] <= min_gap:
            columns[-1][1] = max(columns[-1][1], x1)
        else:
            columns.append([x0, x1])
    return [{"x0": a, "x1": b} for a, b in columns]


def _rows_of(tokens: list[dict]) -> list[list[dict]]:
    """Tokens grouped into rows by their y-centre, top row first."""
    heights = [t["y1"] - t["y0"] for t in tokens if t["y1"] > t["y0"]]
    if not heights:
        return []
    tolerance = statistics.median(heights) * ROW_TOLERANCE
    rows: list[tuple[float, list[dict]]] = []
    for token in sorted(tokens, key=lambda t: (t["y0"] + t["y1"]) / 2):
        mid = (token["y0"] + token["y1"]) / 2
        if rows and abs(mid - rows[-1][0]) <= tolerance:
            rows[-1][1].append(token)
        else:
            rows.append((mid, [token]))
    return [toks for _mid, toks in rows]


def _cell_text(tokens: list[dict]) -> str:
    """One cell's tokens joined back into text, in reading order.

    Document AI splits punctuation into tokens of its own ("SAE", "#", "3IN"), so a plain
    space between every token would print "HOUSING - CONVERTER , SAE # 3IN". Punctuation is
    joined to the word before it, exactly as it was printed.
    """
    out = ""
    for token in sorted(tokens, key=lambda t: t["x0"]):
        word = (token.get("text") or "").strip()
        if not word:
            continue
        if not out:
            out = word
        elif word[0] in ",.;:)%#/-" or out[-1] in "(/-#":
            out += word
        else:
            out += " " + word
    return out.strip()


def _table_markdown(grid: list[list[str]]) -> str:
    """The same markdown shape docai.py's own table blocks use."""
    lines = ["| " + " | ".join(grid[0]) + " |",
             "|" + "---|" * len(grid[0])]
    for row in grid[1:]:
        lines.append("| " + " | ".join(row) + " |")
    return "\n".join(lines) + "\n"


def _rebuild_band(columns: list[dict], tokens: list[dict]) -> dict | None:
    """One band of stacked columns, rebuilt into a single table block."""
    stacked = sorted(columns, key=lambda c: c["x0"])
    x0 = min(c["x0"] for c in stacked)
    x1 = max(c["x1"] for c in stacked)
    y0 = min(c["y0"] for c in stacked)
    y1 = max(c["y1"] for c in stacked)
    inside = [t for t in tokens
              if x0 <= (t["x0"] + t["x1"]) / 2 <= x1 and y0 <= (t["y0"] + t["y1"]) / 2 <= y1]
    if not inside:
        return None
    columns = _columns_from_tokens(inside)
    if len(columns) < MIN_COLUMNS:
        return None

    grid: list[list[str]] = []
    for row_tokens in _rows_of(inside):
        cells = [[] for _ in columns]
        for token in row_tokens:
            index = _column_of(token, columns)
            if index is not None:
                cells[index].append(token)
        row = [_cell_text(c) for c in cells]
        if any(row):
            grid.append(row)
    # A rebuild that found fewer rows than the columns themselves already listed has not
    # understood the band, and must not replace what Document AI gave us.
    most_values = max(len(_stacked_values(c)) for c in stacked)
    if len(grid) < most_values:
        logger.info("column tables: rebuilt only %d rows for a column of %d values - left alone",
                    len(grid), most_values)
        return None
    return {"kind": "table", "x0": x0, "y0": y0, "x1": x1, "y1": y1,
            "text": _table_markdown(grid)}


def rebuild(blocks: list[dict], tokens: list[dict]) -> list[dict]:
    """`blocks` with every column-collapsed item table replaced by a real table block.

    Returns the blocks unchanged when the page does not show the symptom, and on any error.
    """
    try:
        if not blocks or not tokens:
            return blocks
        columns = [b for b in blocks if _stacked_values(b)]
        if len(columns) < MIN_COLUMNS:
            return blocks
        replaced: dict[int, dict] = {}
        drop: set[int] = set()
        for band in _bands(columns):
            if len(band) < MIN_COLUMNS:
                continue
            table = _rebuild_band(band, tokens)
            if table is None:
                continue
            ids = [blocks.index(c) for c in band]
            replaced[min(ids)] = table
            drop.update(ids)
            logger.info("column tables: %d stacked columns rebuilt into %d rows",
                        len(band), table["text"].count("\n") - 1)
        if not replaced:
            return blocks
        out: list[dict] = []
        for i, block in enumerate(blocks):
            if i in replaced:
                out.append(replaced[i])
            elif i not in drop:
                out.append(block)
        return out
    except Exception:  # noqa: BLE001 - a reader that fails must only ever mean "no change"
        logger.exception("column tables: could not rebuild this page; left exactly as it was")
        return blocks
