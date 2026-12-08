"""The CTH Master row behind one product line's CTH - for the Combined Description.

4S, Nokia Air Import (2026-12-08): "based on the CTH the part code and description need to be
taken in the Combined Description. If the user changes the CTH, analyse it and enter the correct
part code and description." The customer's dump (CTH Master) holds part code, description and
CTH, one row per part - but a part's variants can carry different CTHs (6131.02 "FIU 19E FRONT
PANEL C3.0" 85177990, 6131.03 the same words 39199010). So the line's CTH, not its part code
alone, says which row the goods are, and a changed CTH can mean a different row.

Two Combined Description pieces read it: PART_PIECE and DESC_PIECE. A line is matched:
  1. to its own part's row, when that row carries the line's CTH (or the line has no CTH yet);
  2. else to a variant of the same part (the code before ".xx") carrying the CTH;
  3. else - only for a part the CTH Master has, whose CTH was changed away from its own rows -
     to the row carrying the CTH whose description is closest to the line's own, if at least
     SIMILAR alike.
Nothing fits -> None, and the caller keeps the line's own part code and description.

4S, Flextronics Air Import (2026-12-08): "based on the HSN code the item material, general
description, product description from the document and end use need to be taken in the Combined
Description" - two more pieces, GENERAL_PIECE and END_USE_PIECE, read the CTH Master's own
"General Description" and "End Use" columns from the same row (blank on a sheet without them).
When the part is in the CTH Master but no row fits a CTH typed by hand, the General Description
is the one the sheet most often gives that CTH (it names the CTH's kind of goods - "Capacitor",
"Resistor"), and the End Use stays the part's own (line_pieces).

Reads the rows from cth_master_rows' parsed copy of the workbook (the CTH Master page's own
"<group>.rows.json"), never parsing the 9 MB sheet inside a request - see row_index(wait=...).
"""
import difflib
import json
import logging
import threading
from collections import Counter
from typing import NamedTuple

from app.core import cth_master_rows as rows_mod
from app.core import material_master as mm

logger = logging.getLogger(__name__)

PART_PIECE = "CTH Master Part Code"
DESC_PIECE = "CTH Master Description"
GENERAL_PIECE = "CTH Master General Description"
END_USE_PIECE = "CTH Master End Use"
PIECES = (PART_PIECE, DESC_PIECE, GENERAL_PIECE, END_USE_PIECE)
# The CTH Master heading each optional piece reads (any case, any spacing).
OPTIONAL_COLUMNS = {GENERAL_PIECE: "general description", END_USE_PIECE: "end use"}
# How alike the line's description and another row's must be before that row is taken for a CTH
# the line's own part does not carry - the same 80% the CTH lookup uses for a description match.
SIMILAR = 0.80


class Row(NamedTuple):
    part: str
    desc: str
    cth: str
    general: str = ""
    end_use: str = ""


class RowIndex:
    """The dump's rows (Row), by part, by part family and by CTH; which optional columns the sheet
    has; and per CTH the General Description the sheet gives it most often."""

    __slots__ = ("by_part", "by_stem", "by_cth", "columns", "usual_general")

    def __init__(self, rows, columns=()):
        self.by_part: dict[str, list] = {}
        self.by_stem: dict[str, list] = {}
        self.by_cth: dict[str, list] = {}
        self.columns: frozenset = frozenset(columns)
        generals: dict[str, Counter] = {}
        for raw in rows:
            row = Row(*raw)
            key = mm._norm(row.part)
            if not key:
                continue
            self.by_part.setdefault(key, []).append(row)
            self.by_stem.setdefault(mm._stem(key) or key, []).append(row)
            if row.cth:
                self.by_cth.setdefault(row.cth, []).append(row)
                if row.general:
                    generals.setdefault(row.cth, Counter())[row.general] += 1
        self.usual_general: dict[str, str] = {
            cth: counts.most_common(1)[0][0] for cth, counts in generals.items()}


def _heading(header_row: list, name: str) -> int | None:
    for i, cell in enumerate(header_row or ()):
        if " ".join(str(cell or "").split()).lower() == name:
            return i
    return None


def _rows_of(parsed: dict):
    mat_i, desc_i, code_i = parsed["cols"]
    gen_i = _heading(parsed.get("header_row"), OPTIONAL_COLUMNS[GENERAL_PIECE])
    end_i = _heading(parsed.get("header_row"), OPTIONAL_COLUMNS[END_USE_PIECE])

    def at(cells, i):
        return rows_mod._text(cells[i]) if i is not None and i < len(cells) else ""

    for cells in parsed["rows"]:
        yield Row(at(cells, mat_i), at(cells, desc_i), mm.clean_code(at(cells, code_i)),
                  at(cells, gen_i), at(cells, end_i))


def _columns_of(parsed: dict) -> list[str]:
    """The optional pieces this sheet has a column for."""
    return [piece for piece, name in OPTIONAL_COLUMNS.items()
            if _heading(parsed.get("header_row"), name) is not None]


_INDEX: dict[str, tuple[tuple, RowIndex]] = {}
_LOCK = threading.Lock()


def _read_sidecar(group_id: str, stamp: tuple) -> dict | None:
    try:
        blob = json.loads(rows_mod._rows_file(group_id).read_text(encoding="utf-8"))
        if tuple(blob.get("stamp") or ()) == stamp:
            return {k: blob[k] for k in ("header_row", "cols", "rows")}
    except (OSError, ValueError, KeyError):
        pass
    return None


def row_index(group_id: str, wait: bool = False) -> RowIndex | None:
    """This template's CTH Master rows, indexed - None when it has no CTH Master, or (wait=False)
    when the parsed copy is not ready yet; a background read is then started.

    wait=True parses the workbook right here when needed (~30 s for a 9 MB sheet) - only from
    extraction / Auto ERP, which already run off the request threads. A request handler must
    pass wait=False: a parse that long inside one got the worker killed (material_master)."""
    stamp = rows_mod._stamp(group_id)
    if stamp is None:
        return None
    with _LOCK:
        hit = _INDEX.get(group_id)
    if hit and hit[0] == stamp:
        return hit[1]
    parsed = _read_sidecar(group_id, stamp)
    if parsed is None:
        if not wait:
            rows_mod.start_rows_build(group_id)
            return None
        rows_mod.build_rows(group_id)
        stamp = rows_mod._stamp(group_id)
        parsed = _read_sidecar(group_id, stamp) if stamp else None
        if parsed is None:
            return None
    index = RowIndex(_rows_of(parsed), _columns_of(parsed))
    with _LOCK:
        _INDEX[group_id] = (stamp, index)
    return index


def _closest(rows, refs: list[str], floor: float):
    """The row whose description is most like any of `refs` - at least `floor` alike. With
    floor 0 and nothing to compare, the first row."""
    if not rows:
        return None
    if not refs:
        return rows[0] if floor <= 0 else None
    best, best_score = None, -1.0
    matcher = difflib.SequenceMatcher(None)
    for ref in refs:
        matcher.set_seq2(ref)
        for row in rows:
            matcher.set_seq1(mm._norm(row[1]))
            # The two cheap upper bounds first: a row that cannot reach the floor, or beat the
            # best so far, never pays for the full comparison.
            need = max(floor, best_score)
            if matcher.real_quick_ratio() < need or matcher.quick_ratio() < need:
                continue
            score = matcher.ratio()
            if score >= floor and score > best_score:
                best, best_score = row, score
    return best


def _keys(parts: list[str]) -> list[str]:
    keys: list[str] = []
    for part in parts:
        key = mm._norm(part)
        if key and key not in keys:
            keys.append(key)
    return keys


def pick_row(index: RowIndex | None, parts: list[str], cth: str,
             descriptions: list[str]) -> Row | None:
    """The CTH Master row for a line with these part code(s) - the line's own first - this CTH
    and this description; None when no row fits (see module doc)."""
    if index is None:
        return None
    cth = mm.clean_code(cth)
    keys = _keys(parts)
    own = [row for key in keys for row in index.by_part.get(key, ())]
    if not cth:
        return own[0] if own else None
    for row in own:
        if row.cth == cth:
            return row
    refs: list[str] = []
    for text in list(descriptions) + [row.desc for row in own]:
        norm = mm._norm(text)
        if norm and norm not in refs:
            refs.append(norm)
    family: list = []
    for key in keys:
        for row in index.by_stem.get(mm._stem(key) or key, ()):
            if row.cth == cth and row not in family:
                family.append(row)
    if family:
        return _closest(family, refs, 0.0)
    if not own:
        # A part the CTH Master does not have never takes another part's row, however alike the
        # descriptions: "PROG, 14ER, ROMMON" is CIS1-17-16674-04 in the sheet and the invoice's
        # CIS1-17-16674-07 is a different part - 81 Flextronics and 9 Nokia lines in 30 days
        # would have carried someone else's part code into the customs description.
        return None
    return _closest(index.by_cth.get(cth, []), refs, SIMILAR)


def line_pieces(index: RowIndex | None, parts: list[str], cth: str, description: str,
                own_code: str) -> dict[str, str]:
    """The four CTH Master pieces for one line: those of the row pick_row finds. No row fits ->
    the line's own part code (own_code) and description; and when the part IS in the CTH Master
    (its rows just do not carry this CTH - one typed by hand), the General Description the sheet
    most often gives this CTH and the part's own End Use. A part the sheet does not have gets
    neither: there is nothing to go on."""
    hit = pick_row(index, parts, cth, [description])
    if hit is not None:
        return {PART_PIECE: hit.part, DESC_PIECE: hit.desc,
                GENERAL_PIECE: hit.general, END_USE_PIECE: hit.end_use}
    out = {PART_PIECE: own_code, DESC_PIECE: description, GENERAL_PIECE: "", END_USE_PIECE: ""}
    own = [row for key in _keys(parts) for row in index.by_part.get(key, ())] if index else []
    if own:
        out[GENERAL_PIECE] = index.usual_general.get(mm.clean_code(cth), "")
        out[END_USE_PIECE] = own[0].end_use
    return out
