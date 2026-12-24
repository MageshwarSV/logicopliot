"""A customer's material master: their part code -> the CTH (HS code) it is declared under.

Some importers ship the same few hundred parts over and over, and the customs classification of
each one is settled long before any particular shipment. Nokia is one: the invoice names a
material like "839599A" and the CTH that goes with it is 85177990, every time. That is not
something to work out from the document - the document does not say it - and not something to
ask an operator to type on every line either. It is a lookup against a list the customer
supplies.

The list is an ordinary spreadsheet exported from their own system, so the columns are whatever
they happen to be called:

    the MATERIAL column      - any header containing "material" (not "desc") or "part"
    the DESCRIPTION column   - any header containing "desc"
    the CODE column          - any header containing "comm", "imp", "code", "cth" or "hsn"

which is how the same file is read in customflow, deliberately: it is the same export, and a
customer should not have to reformat it to use it here.

BOTH the code and the description are indexed against that row's CTH. An invoice line does not
always carry the part number - sometimes the description is all there is - and the customer's
own list has that column anyway, so there is no reason to only look at one of them.

The code is cleaned to DIGITS ONLY, first 8 - an export may carry "8517 79 90" or "85177990.0"
and the ERP wants 85177990.
"""

import bisect
import difflib
import json
import logging
from pathlib import Path

from app.core.config import get_settings

logger = logging.getLogger(__name__)

# Where a group's uploaded master lives. One per template group.
MASTER_DIR = "material_master"

# Bump when the SHAPE of the persisted copy changes. The stamp only notices a changed FILE, so
# without this a code change that stores something different keeps reading the old layout back
# and nobody can tell why. v1 stored the raw header row, empty cells and all. v3: part codes
# with several CTHs are stored as candidate rows (PART_ROWS_PREFIX), not first-row-wins.
_CACHE_VERSION = 3

# Key prefix for a part code the list gives several CTHs: value = JSON [[description, cth], ...].
# No spaces and a control character, so it can never equal a real normalised key, and every
# scan over the mapping (squashed, stem, fuzzy-description) passes it by.
PART_ROWS_PREFIX = "\x01parts\x01"
# A part listed under more distinct descriptions than this is cut to its first rows - the AI
# pick gets a short list, never a page of them.
MAX_PART_ROWS = 40

_MATERIAL_HINTS = ("material", "part", "item code", "itemcode")
_CODE_HINTS = ("comm", "imp", "code", "cth", "hsn", "hs code", "tariff")


def master_path(group_id: str) -> Path:
    """The uploaded master for this template group, whatever extension it came with."""
    base = Path(get_settings().uploads_dir) / MASTER_DIR / group_id
    if base.parent.exists():
        for candidate in sorted(base.parent.glob(f"{group_id}.*")):
            # Sidecars sit beside the sheet: .name holds the admin's original filename, .json
            # the parsed copy, .building the in-flight marker. None of them is the workbook -
            # and ".building" sorting alphabetically before ".xlsx" is exactly how this used to
            # pick the marker file itself and hand it to openpyxl.
            if candidate.suffix.lower() not in (".name", ".json", ".building"):
                return candidate
    return base.with_suffix(".xlsx")


def sheet_headers(group_id: str) -> list[str]:
    """The reference sheet's own column headings, in order.

    The wizard offers these so an admin picks the columns by the names their export actually
    uses, rather than us guessing and being wrong on the one customer whose export calls it
    something else.

    Cached like the mapping is, and for a sharper reason: reading one row still means openpyxl
    parsing the sheet, which on a real 9.8 MB master measured 32 SECONDS. The wizard asks for
    these when the screen opens, so uncached it would simply hang.
    """
    path = master_path(group_id)
    if not path.exists():
        _HEADERS.pop(group_id, None)
        return []
    stamp = _stamp(path)
    hit = _HEADERS.get(group_id)
    if hit is not None and hit[0] == stamp:
        return hit[1]
    # The parsed copy carries the headings, whatever columns it was parsed for - the headings
    # are a property of the file, not of the question being asked of it.
    try:
        import json

        blob = json.loads(_disk_cache(group_id).read_text(encoding="utf-8"))
        cached = blob.get("headers")
        if isinstance(cached, list) and cached and list(blob.get("stamp") or [])[:3] == list(stamp):
            # Filtered here too, not only when written. A copy made by an older version holds
            # the raw row, and re-reading it must not put nine options in a dropdown when the
            # sheet has four named columns.
            named = [str(h).strip() for h in cached if h is not None and str(h).strip()]
            if named:
                _HEADERS[group_id] = (stamp, named)
                return named
    except Exception:  # noqa: BLE001
        pass
    wb = None
    try:
        import openpyxl

        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        ws = wb[wb.sheetnames[0]]
        row = next(ws.iter_rows(values_only=True), ())
        out = [str(h).strip() for h in row if h is not None and str(h).strip()]
        _HEADERS[group_id] = (stamp, out)
        return out
    except Exception:  # noqa: BLE001
        logger.exception("could not read the headings of the reference sheet for %s", group_id)
        return []
    finally:
        if wb is not None:
            try:
                wb.close()
            except Exception:  # noqa: BLE001
                pass


def _disk_cache(group_id: str) -> Path:
    """Where the parsed sheet is kept between restarts."""
    return master_path(group_id).with_suffix(".json")


def _read_disk_cache(group_id: str, stamp: tuple) -> dict[str, str] | None:
    """The parsed sheet from disk, if it was parsed from THIS file with THESE columns.

    Restarting the process used to mean the next person to open the screen waited ~50 seconds
    while a 9.8 MB workbook was parsed twice - and pm2 restarts on every deploy. A JSON copy
    beside the sheet turns that into a 50 ms read. The stamp includes the file's size and
    modification time and the chosen columns, so a replaced sheet is never served from it.
    """
    path = _disk_cache(group_id)
    if not path.exists():
        return None
    try:
        import json

        blob = json.loads(path.read_text(encoding="utf-8"))
        if list(blob.get("stamp") or []) != [list(x) if isinstance(x, tuple) else x
                                             for x in stamp]:
            return None
        got = blob.get("map")
        return got if isinstance(got, dict) else None
    except Exception:  # noqa: BLE001
        logger.warning("the cached copy of the reference sheet for %s is unusable", group_id)
        return None


def _write_disk_cache(group_id: str, stamp: tuple, mapping: dict[str, str],
                      headers: list[str]) -> None:
    try:
        import json

        _disk_cache(group_id).write_text(
            json.dumps({"stamp": list(stamp), "map": mapping, "headers": headers}),
            encoding="utf-8")
    except Exception:  # noqa: BLE001
        logger.warning("could not keep a parsed copy of the reference sheet for %s", group_id)


def remember_name(group_id: str, original: str) -> None:
    """Keep the name the admin's file actually had.

    The sheet is stored as <group_id>.xlsx so there can only ever be one per customer - which
    is right, but it means the screen was showing an admin a UUID instead of the file they
    picked. "JUNE DUMP FILE.xlsx" tells them which export is attached and roughly when it is
    from; "29334bf9-bef0-4bad-82d2-ae4a012ad943.xlsx" tells them nothing.
    """
    try:
        side = master_path(group_id).with_suffix(".name")
        side.parent.mkdir(parents=True, exist_ok=True)
        side.write_text((original or "").strip()[:200], encoding="utf-8")
    except OSError:
        logger.warning("could not record the reference sheet's name for %s", group_id)


def original_name(group_id: str) -> str:
    """The name the file was uploaded under, or "" if it was never recorded."""
    try:
        side = master_path(group_id).with_suffix(".name")
        return side.read_text(encoding="utf-8").strip() if side.exists() else ""
    except OSError:
        return ""


def clean_code(raw: str) -> str:
    """Digits only, first 8. "8517 79 90", "85177990.0" and "85177990" all mean the same CTH."""
    return "".join(ch for ch in str(raw or "") if ch.isdigit())[:8]


def _stem(key: str) -> str:
    """A part code without its variant suffix: "094624A.101" -> "094624A".

    Only a suffix that looks like one is removed - a short run of letters and digits after a
    single dot. A description that happens to contain a full stop keeps its own text, and a
    code with no dot is returned unchanged. Returns "" when there is nothing to strip, so the
    caller can tell "no variant here" from "the stem is the whole thing".
    """
    if "." not in key:
        return ""
    head, _, tail = key.partition(".")
    head = head.strip()
    tail = tail.strip()
    if not head or not tail or len(tail) > 4 or not tail.isalnum():
        return ""
    return head


def _pick(headers: list[str], hints: tuple, exclude: tuple = ()) -> int | None:
    for i, h in enumerate(headers):
        low = str(h or "").strip().lower()
        if not low or any(x in low for x in exclude):
            continue
        if any(x in low for x in hints):
            return i
    return None


def _norm(text: str) -> str:
    """One spelling for comparison: upper case, single spaces, no surrounding punctuation.

    An invoice prints "AREC PA PLATE  A" where the master says "AREC PA PLATE A", and OCR adds
    its own spacing. Normalising both sides matches those without any fuzzy guessing, which
    matters here - a wrong CTH is a wrong customs declaration, so a near-miss must not match.
    """
    return " ".join(str(text or "").split()).strip(" -–—:,;()").upper()


# The parsed master, kept between jobs. A real one is 22,000 rows and takes 13-17 SECONDS to
# read, which every job was paying - and an email pull of four jobs paid four times over. The
# file changes only when an admin uploads a new one, so it is keyed on the file's identity
# (path, size, modification time): re-upload and the next call reads the new file, touch
# nothing and it is free.
_CACHE: dict[str, tuple[tuple, dict[str, str]]] = {}
# The headings, cached separately: the wizard wants only these, and paying a 32-second parse to
# read one row is not something a screen can do while someone waits for it.
_HEADERS: dict[str, tuple[tuple, list[str]]] = {}


def _stamp(path: Path) -> tuple:
    try:
        st = path.stat()
        return (str(path), st.st_size, int(st.st_mtime_ns))
    except OSError:
        return (str(path), 0, 0)


def clear_cache(group_id: str | None = None) -> None:
    """Forget the parsed master and its headings - for one group, or all of them."""
    if group_id is None:
        _CACHE.clear()
        _HEADERS.clear()
        return
    _CACHE.pop(group_id, None)
    _HEADERS.pop(group_id, None)
    # And the copy on disk: leaving it would let a replaced sheet be served from the old parse
    # after the next restart, which is the one failure a cache must never have.
    try:
        _disk_cache(group_id).unlink(missing_ok=True)
    except OSError:
        logger.warning("could not remove the parsed copy for %s", group_id)
    # A stale marker (left behind by a parse that crashed the whole process before its finally
    # ran) would otherwise convince every future upload that a parse is already under way,
    # forever - the one thing worse than a slow parse is one that can never be retried.
    try:
        _building_marker(group_id).unlink(missing_ok=True)
    except OSError:
        pass


def cached_mapping(group_id: str, match_columns: list | None = None,
                   return_column: str | None = None) -> dict[str, str] | None:
    """The mapping if it is already sitting in memory or on disk - never parses the workbook
    live. None means a real parse is needed, which the caller must not do inline on a
    request-serving worker (see start_background_parse)."""
    path = master_path(group_id)
    if not path.exists():
        _CACHE.pop(group_id, None)      # the master was deleted; do not serve a stale one
        return None
    want = (tuple(sorted(str(c) for c in (match_columns or []))), str(return_column or ""))
    stamp = _stamp(path) + want + (_CACHE_VERSION,)
    hit = _CACHE.get(group_id)
    if hit is not None and hit[0] == stamp:
        return hit[1]
    from_disk = _read_disk_cache(group_id, stamp)
    if from_disk is not None:
        _CACHE[group_id] = (stamp, from_disk)
        logger.info("material master for %s: %s keys from the parsed copy on disk",
                    group_id, len(from_disk))
        return from_disk
    return None


def cached_mapping_stamp(group_id: str, match_columns: list | None = None,
                         return_column: str | None = None) -> tuple | None:
    """The same stamp cached_mapping keys ITS OWN cache on, exposed so a caller doing its own
    repeated, expensive per-lookup work against the mapping (see lookup_accel_for) can tie that
    work's lifetime to the exact same "has the sheet actually changed" signal, instead of
    guessing a second, possibly different one. None when there is no master to look up at all -
    same meaning cached_mapping's own None already carries."""
    path = master_path(group_id)
    if not path.exists():
        return None
    want = (tuple(sorted(str(c) for c in (match_columns or []))), str(return_column or ""))
    return _stamp(path) + want + (_CACHE_VERSION,)


def _building_marker(group_id: str) -> Path:
    """A plain sentinel file, not part of the cache - disk state so EVERY worker process can
    see a parse is already under way, not just the one that started it."""
    return master_path(group_id).with_suffix(".building")


def is_building(group_id: str) -> bool:
    return _building_marker(group_id).exists()


def start_background_parse(group_id: str) -> None:
    """Parse a 9.8 MB / 22,000-row master off the request thread. Measured at 25-32 seconds -
    long enough that running it inline in a request handler was observed to get that worker
    killed outright (its process supervisor treats a worker that goes quiet that long as hung),
    taking down live traffic on every attempt. A background thread decouples the parse from any
    particular request/response, so a slow or even failing parse can no longer touch a worker
    that is also serving other jobs. The .building marker (see is_building) is what lets ANY
    worker's GET notice a parse is already in flight, since this thread only exists in the one
    process that started it.
    """
    import threading

    marker = _building_marker(group_id)
    if marker.exists():
        return  # already being parsed - by this worker or another one
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text("", encoding="utf-8")

    def _run() -> None:
        try:
            load_master(group_id)
        except Exception:  # noqa: BLE001
            logger.exception("background parse of the reference sheet for %s failed", group_id)
        finally:
            try:
                marker.unlink(missing_ok=True)
            except OSError:
                pass
        # The row-by-row copy too (CTH Master page, and a Combined Description built from the
        # CTH Master - cth_master_pick), when it is older than this sheet: a CTH changed on a job
        # right after an upload then finds the rows ready instead of waiting for them.
        try:
            from app.core import cth_master_rows

            sheet, rows_file = master_path(group_id), cth_master_rows._rows_file(group_id)
            if sheet.exists() and (not rows_file.exists()
                                   or rows_file.stat().st_mtime < sheet.stat().st_mtime):
                cth_master_rows.start_rows_build(group_id)
        except Exception:  # noqa: BLE001
            logger.exception("could not start reading the CTH dump's rows for %s", group_id)

    threading.Thread(target=_run, daemon=True, name=f"material-master-parse-{group_id}").start()


def load_master(group_id: str, match_columns: list | None = None,
                return_column: str | None = None) -> dict[str, str]:
    """Everything that identifies a part -> its CTH. {} if the customer has no master.

    Both the MATERIAL code and the MATERIAL DESCRIPTION are indexed, pointing at the same
    row's code, because an invoice line does not always carry the part number - sometimes all
    there is to go on is the description, and the customer's own list has that column too.

    Never raises: a customer without a master, or with an unreadable one, simply falls back to
    reading the code off the documents. Failing a whole extraction over a missing lookup file
    would be worse than a blank CTH an operator can fill in.

    Parses live if nothing is cached yet - safe to call from extraction (already running off
    its own background thread, see jobs.py) or from start_background_parse's own thread, but
    NEVER directly from a request handler for an uploaded-but-not-yet-parsed file; use
    _cached_only + start_background_parse there instead (see material_master_status).
    """
    path = master_path(group_id)
    if not path.exists():
        _CACHE.pop(group_id, None)      # the master was deleted; do not serve a stale one
        return {}
    cached = cached_mapping(group_id, match_columns, return_column)
    if cached is not None:
        return cached
    # The chosen columns are part of the cache key: the same sheet answering a different
    # question is a different mapping, and serving one for the other would be silent nonsense.
    want = (tuple(sorted(str(c) for c in (match_columns or []))), str(return_column or ""))
    stamp = _stamp(path) + want + (_CACHE_VERSION,)
    wb = None
    try:
        import openpyxl

        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        ws = wb[wb.sheetnames[0]]
        rows = ws.iter_rows(values_only=True)
        headers = [str(h or "") for h in next(rows, ())]
        # NOTE: wb.close() in the finally below is not optional. A read_only workbook holds the
        # file open, and this one is 10 MB: leaving it open means the admin cannot replace the
        # master (Windows refuses outright, and a handle leaks per group everywhere else).
        lower = [h.strip().lower() for h in headers]

        def _named(name: str) -> int | None:
            n = str(name or "").strip().lower()
            return lower.index(n) if n and n in lower else None

        # Named columns win. Falling back to the heading hints keeps a sheet working when
        # nobody has chosen anything yet, which is every existing template.
        chosen = [i for i in (_named(c) for c in (match_columns or [])) if i is not None]
        code_i = _named(return_column) if return_column else None
        if code_i is None:
            code_i = _pick(headers, _CODE_HINTS, exclude=("desc",))
        if chosen:
            mat_i, desc_i = chosen[0], (chosen[1] if len(chosen) > 1 else None)
        else:
            mat_i = _pick(headers, _MATERIAL_HINTS, exclude=("desc",))
            desc_i = _pick(headers, ("desc",))
        if code_i is None or (mat_i is None and desc_i is None):
            logger.warning(
                "material master for %s: could not find a code column and something to key it "
                "on in %s", group_id, headers[:12])
            return {}
        # Collected first, indexed second. A description is only safe to match on if the whole
        # list agrees what it is: in a real 22,000-row master, 569 descriptions (4.3%) point at
        # more than one CTH - "PRINTED WIRING BOARD" is 85177910 or 85340000, "PACKAGING
        # MODULE" is one of five. Matching those on the description would pick whichever row
        # came first and file 4% of lines under a classification chosen by sort order. Part
        # numbers have no such problem: all 19,611 of them are unique.
        # A part number that the list gives SEVERAL different CTHs (Allison Transmission's dump:
        # 312 of 534 part codes, e.g. 29547630 is "HOUSING-TRANSMISSION ..." 87089300 and
        # "DURABLE CONTAINERS ..." 39231090) used to resolve to whichever row came first. Now
        # such a part keeps its rows - description + CTH - as a short candidate list under
        # PART_ROWS_PREFIX, and the line's own description decides (lookup_cth_with_source,
        # then the extraction's AI pick among just these rows - see part_candidates).
        part_rows: dict[str, list] = {}
        desc_codes: dict[str, set] = {}
        for row in rows:
            if code_i >= len(row):
                continue
            code = clean_code(row[code_i])
            if not code:
                continue
            if mat_i is not None and mat_i < len(row):
                key = _norm(row[mat_i])
                if key:
                    text = str(row[desc_i] or "").strip() if desc_i is not None and desc_i < len(row) else ""
                    part_rows.setdefault(key, []).append((text, code))
            if desc_i is not None and desc_i < len(row):
                key = _norm(row[desc_i])
                if key:
                    desc_codes.setdefault(key, set()).add(code)

        materials: dict[str, str] = {}
        multi_parts: dict[str, str] = {}
        for key, rows_of_part in part_rows.items():
            if len({c for _, c in rows_of_part}) == 1:
                materials[key] = rows_of_part[0][1]
                continue
            seen, kept = set(), []
            for text, code in rows_of_part:
                mark = (_norm(text), code)
                if mark not in seen:
                    seen.add(mark)
                    kept.append([text, code])
            multi_parts[PART_ROWS_PREFIX + key] = json.dumps(kept[:MAX_PART_ROWS], ensure_ascii=False)
        if multi_parts:
            logger.info("material master for %s: %s part code(s) carry more than one CTH - the "
                        "line's description picks among their rows", group_id, len(multi_parts))

        out: dict[str, str] = dict(materials)
        out.update(multi_parts)
        ambiguous = 0
        for key, codes in desc_codes.items():
            if len(codes) > 1:
                ambiguous += 1          # the list disagrees with itself - do not guess
                continue
            out.setdefault(key, next(iter(codes)))
        logger.info(
            "material master for %s: %s keys from %s (%s by %r, %s by %r, %s description(s) "
            "left out because the list gives them more than one code) -> %r",
            group_id, len(out), path.name, len(materials),
            headers[mat_i] if mat_i is not None else "-",
            len(out) - len(materials), headers[desc_i] if desc_i is not None else "-",
            ambiguous, headers[code_i])
        # The FILTERED headings, not the raw row. `headers` keeps every cell of row 1 so a
        # column can be found by its index, and a sheet with 9 columns of which 4 are named
        # would otherwise offer the wizard five blank options to choose from.
        named = [h.strip() for h in headers if h and h.strip()]
        _CACHE[group_id] = (stamp, out)
        _HEADERS[group_id] = (_stamp(path), named)
        _write_disk_cache(group_id, stamp, out, named)
        return out
    except Exception:  # noqa: BLE001
        logger.exception("could not read the material master for %s", group_id)
        return {}
    finally:
        if wb is not None:
            try:
                wb.close()
            except Exception:  # noqa: BLE001
                pass


def material_from(code: str, description: str) -> str:
    """The material code for one invoice line.

    The extracted code if there is one. Otherwise the leading token of the description, which is
    how these invoices are written - "839599A - AREC PA PLATE A" - but only when it contains a
    digit, so a line that simply starts with a word is not mistaken for a part number.
    """
    got = str(code or "").strip()
    if got:
        return got
    head = str(description or "").strip().split()
    for token in head[:2]:
        cleaned = token.strip("-–—:,;()").strip()
        if len(cleaned) >= 3 and any(ch.isdigit() for ch in cleaned):
            return cleaned
    return ""


# How similar a document's description has to be to a master row's own description before it
# counts as the same product - confirmed with the user at "almost 80%". Deliberately only ever
# applied to the DESCRIPTION candidate (see _fuzzy_description_match) - a part code stays exact
# always, because two similar-but-different codes genuinely are two different parts.
_DESC_FUZZY_THRESHOLD = 0.80


def _length_window(n: int) -> tuple[int, int]:
    """The only key lengths that can possibly reach the threshold against a description of
    length `n`, inclusive.

    difflib's own cheapest bound is real_quick_ratio() = 2 * min(la, lb) / (la + lb) - it knows
    nothing about the characters, only the two lengths, and it is an UPPER bound on the real
    score. Solving `2 * min(n, L) / (n + L) >= threshold` for L gives this window, so every key
    outside it would have been rejected by that bound anyway. At 0.80 that is two thirds to one
    and a half times the description's length, which on a real master is a small slice of it.

    Widened by one at each end on purpose. The exact bounds land on fractions that float
    arithmetic rounds the wrong way at the boundary - int(2 * 1.2 / 0.8) is 2, not 3 - which
    would silently drop a key scoring exactly the threshold. The extra candidates a wider
    window lets through are still checked by real_quick_ratio() itself below, so they cost a
    few comparisons and change nothing; a key wrongly excluded here would never be compared at
    all. Caught by the brute-force test that walks every (n, L) pair.
    """
    t = _DESC_FUZZY_THRESHOLD
    if t <= 0:
        return 0, 1 << 30
    lo = int(t * n / (2 - t)) - 1
    hi = int(n * (2 - t) / t) + 1
    return max(lo, 0), hi


def _fuzzy_description_match(
    desc_key: str, master: dict[str, str], cache: dict[str, str] | None = None,
    accel: "LookupAccel | None" = None,
) -> str:
    """One more try for a description that matched nothing exactly - found live: the document's
    own wording is a shorter or differently-worded version of what the customer's own master
    lists for the identical product (a 2-word invoice description against the master's 3-word
    one, say). Unlike a part code, a product's description is not a strict identity, so this is
    worth loosening - but only here, and only this far.

    Restricted to master keys that LOOK like a description (contain a space - a bare part code
    never does), so a code entry is never fuzzy-matched against free text. Every master key at
    or above the threshold is collected first: if they all point at the SAME code, that is the
    answer despite the wording difference; if they disagree, this really is ambiguous (two
    different real products that happen to read similarly) and "" is returned - ask the
    operator - rather than silently pick one, the same ambiguity rule the exact variant-stem
    match above already follows.

    `cache`, when given (see fuzzy_cache_for), memoizes the result per desc_key - this is the
    expensive part of a lookup (one difflib.ratio() per description-like master key, and a real
    master can hold thousands), and the same (job, line) gets asked again on every poll of the
    job detail page with an unchanged desc_key every time.
    """
    if not desc_key:
        return ""
    if cache is not None and desc_key in cache:
        return cache[desc_key]
    # difflib's two cheap UPPER BOUNDS on ratio(), cheapest first, before the real thing - the
    # same ladder difflib.get_close_matches itself climbs. real_quick_ratio() compares only the
    # two lengths; quick_ratio() only the character counts; ratio() is the O(n*m) one that
    # actually walks for matching blocks. Both being upper bounds, anything they reject could
    # never have reached the threshold, so the set collected here is IDENTICAL to the set the
    # plain comprehension collected - this is purely about not doing the expensive walk tens of
    # thousands of times for a description that is obviously nothing like this one. At a 0.80
    # threshold the length bound alone discards every master key shorter than two thirds, or
    # longer than one and a half times, this description.
    #
    # Measured on the real thing (JOB-FC08FF, 144 product lines, a 32,248-row master): the
    # first load of that job took 199.7s and every later one 0.8s. The memo above is why the
    # later ones are fast, and why this looked solved - but a memo keyed on desc_key only helps
    # the SECOND time a description is asked for, and 144 lines means 144 distinct descriptions
    # each paying a full scan before any of them repeat. After a deploy or a pm2 restart the
    # first operator to open that job wore the whole three and a half minutes.
    #
    # One matcher, reused: building a fresh SequenceMatcher per candidate repeated its setup
    # once per master key. seq1 stays the description, so the a/b orientation - and therefore
    # every score - is exactly what it was before.
    # With an accel, only the keys whose length could possibly reach the threshold - a bisect
    # into a list sorted once per master version, rather than a lap of the whole sheet per
    # description. Without one, the full walk, exactly as before.
    if accel is not None and accel.desc_lengths:
        lo, hi = _length_window(len(desc_key))
        start = bisect.bisect_left(accel.desc_lengths, lo)
        end = bisect.bisect_right(accel.desc_lengths, hi)
        candidates = accel.desc_entries[start:end]
    else:
        candidates = [(k, v) for k, v in master.items() if " " in k]

    matcher = difflib.SequenceMatcher(None)
    matcher.set_seq1(desc_key)
    codes: set[str] = set()
    for key, code in candidates:
        matcher.set_seq2(key)
        if (
            matcher.real_quick_ratio() >= _DESC_FUZZY_THRESHOLD
            and matcher.quick_ratio() >= _DESC_FUZZY_THRESHOLD
            and matcher.ratio() >= _DESC_FUZZY_THRESHOLD
        ):
            codes.add(code)
    result = codes.pop() if len(codes) == 1 else ""
    if cache is not None:
        cache[desc_key] = result
    return result


# What lookup_cth_with_source matched on, shown to the operator beside the code it produced
# (see JobFieldValueOut.lookup_source). An operator checking a CTH needs to know WHICH key the
# sheet answered on: a code matched on the part number is the precise answer, while one matched
# only on wording is worth a second look - and when the part code is blank on the line (common
# on these invoices) the description is the only thing that could have matched at all.
CTH_SOURCE_PART_CODE = "Part Code"
CTH_SOURCE_DESCRIPTION = "Description"
# NOT the customer's sheet at all. A lookup field falls back to what an operator typed for this
# same part once before (see reference_cache.lookup_reference), and that answer then appears in
# a box labelled "Dump CTH Number" with nothing to say it did not come from the dump.
#
# Found live on JOB-EB4C93: a Foxconn heat exchanger showing 84195099 while the 32,248-row
# master contained no match for the part code, no match for the description, and no row mapping
# to that code anywhere. It came from one operator typing it on 11 Oct. The code was right; the
# box was claiming an authority it did not have, and an operator checking a declaration against
# "the customer's own sheet" was checking it against a colleague's earlier guess.
CTH_SOURCE_REFERENCE = "Previous entry"


class LookupAccel:
    """Precomputed, O(1)-lookup stand-ins for lookup_cth_with_source's three O(master size)
    scans (squashed-key match, variant-stem match, fuzzy description match) - built ONCE per
    master version instead of once per ROW per REQUEST. See lookup_accel_for.

    Found live (2026-11-04): a 32,000-row master, load-tested directly against JOB-8616BC (869
    per-row lookup values) - 10 concurrent calls to _build_detail took ~15s EACH (roughly 10x a
    single call's ~1.5s, i.e. fully serialized, not overlapping at all) even AFTER the fuzzy-
    match-only cache shipped minutes earlier. The fuzzy fallback was never the only expensive
    part: the squashed-key scan and the variant-stem scan each walk the ENTIRE master too, and
    they run on every lookup regardless of whether anything fuzzy is ever reached - for BOTH the
    part-code and description candidates. That is up to 4 full master scans per row, uncached,
    on every single poll.
    """

    __slots__ = ("squashed_index", "stem_groups", "fuzzy_memo", "desc_lengths", "desc_entries")

    def __init__(self, master: dict[str, str]):
        squashed_index: dict[str, str] = {}
        stem_groups: dict[str, set[str]] = {}
        # Description-like keys ordered by LENGTH, so the fuzzy fallback can take a slice
        # instead of a lap. See _length_window for why a slice is enough.
        desc: list[tuple[int, str, str]] = [
            (len(k), k, v) for k, v in master.items() if " " in k
        ]
        desc.sort(key=lambda e: e[0])
        self.desc_lengths = [e[0] for e in desc]
        self.desc_entries = [(e[1], e[2]) for e in desc]
        for k, v in master.items():
            # setdefault, not assignment - the original loop returned the FIRST key (in
            # iteration/insertion order) whose squashed form matched; keeping only the first
            # value stored under a squashed key preserves that exact tie-break.
            squashed_index.setdefault(k.replace(" ", ""), v)
            if v:
                stem_groups.setdefault(_stem(k) or k, set()).add(v)
        self.squashed_index = squashed_index
        self.stem_groups = stem_groups
        self.fuzzy_memo: dict[str, str] = {}


# One LookupAccel per (group_id, master stamp) - see LookupAccel's own docstring. Keyed and
# invalidated the exact same way _CACHE/_FUZZY_CACHE already are, so a re-uploaded sheet can
# never serve a stale index.
_ACCEL_CACHE: dict[str, tuple[tuple, LookupAccel]] = {}


def lookup_accel_for(group_id: str, stamp: tuple | None, master: dict[str, str]) -> LookupAccel | None:
    """The accelerator for this group's CURRENT master version, building it if this is the
    first lookup against it - that one build is itself O(master size), same cost as ONE of the
    scans it replaces, so the very first row of the very first request after a restart or a
    sheet re-upload pays it once and every row/request after that is O(1)."""
    if stamp is None:
        return None
    hit = _ACCEL_CACHE.get(group_id)
    if hit is not None and hit[0] == stamp:
        return hit[1]
    accel = LookupAccel(master)
    _ACCEL_CACHE[group_id] = (stamp, accel)
    return accel


def part_candidates(material: str, master: dict[str, str]) -> list[tuple[str, str]]:
    """The rows - (description, CTH) - of a part number the list gives SEVERAL CTHs; [] for any
    other part. Only these few rows go to the AI pick, never the whole list."""
    raw = master.get(PART_ROWS_PREFIX + _norm(material)) if material else None
    if not raw:
        return []
    try:
        return [(str(d), str(c)) for d, c in json.loads(raw)]
    except (ValueError, TypeError):
        return []


def lookup_cth(
    material: str, master: dict[str, str], description: str = "",
    accel: LookupAccel | None = None,
) -> str:
    """The CTH for this line, or "". See lookup_cth_with_source - this is that, without the
    second half of the answer, for the callers that only want the code."""
    return lookup_cth_with_source(material, master, description, accel)[0]


def lookup_cth_with_source(
    material: str, master: dict[str, str], description: str = "",
    accel: LookupAccel | None = None,
) -> tuple[str, str]:
    """(The CTH for this line, what it was matched on) - ("", "") when nothing matched.

    Tries the part number first and the description second - the part number is the more
    precise thing to match on, and a description is only worth using when there is no code.
    Matching is exact (then a fuzzy description-only fallback - see _fuzzy_description_match)
    - nothing fuzzy on the part code itself, because a part that is merely similar is a
    different part with a different classification.

    `accel` (see lookup_accel_for), when given, replaces the squashed-key scan, the variant-
    stem scan and the fuzzy-match scan with O(1) lookups against precomputed indexes - every
    caller but one omits it (None, unchanged O(master size) behaviour) and only _build_detail's
    own repeatedly-polled per-row loop needs to supply one.
    """
    if not master:
        return "", ""
    for candidate, source in ((material, CTH_SOURCE_PART_CODE),
                              (description, CTH_SOURCE_DESCRIPTION)):
        key = _norm(candidate)
        if not key:
            continue
        if key in master:
            return master[key], source
        if source == CTH_SOURCE_PART_CODE and (PART_ROWS_PREFIX + key) in master:
            # This part number carries several CTHs. The line's own description settles it when
            # it is exactly one of the part's rows; otherwise nothing is guessed here - the
            # extraction asks the AI to pick among just these rows (part_candidates).
            want = _norm(description)
            rows_of_part = part_candidates(material, master)
            hits = {c for d, c in rows_of_part if want and _norm(d) == want}
            if len(hits) == 1:
                return hits.pop(), source
            # The description elsewhere in the list counts only when it lands on one of THIS
            # part's own CTHs - a part never takes a code its own rows do not have.
            by_desc = master.get(want) if want else None
            if by_desc and by_desc in {c for _, c in rows_of_part}:
                return by_desc, CTH_SOURCE_DESCRIPTION
            return "", ""
        squashed = key.replace(" ", "")
        if accel is not None:
            found_squashed = accel.squashed_index.get(squashed)
            if found_squashed is not None:
                return found_squashed, source
        else:
            for k, v in master.items():
                if k.replace(" ", "") == squashed:
                    return v, source
        # VARIANT SUFFIXES. A material master lists a part once per variant - 094624A.101,
        # 094624A.102, 094624A.P01 - while the invoice prints the part itself, 094624A. Neither
        # side is wrong and they are the same part, but nothing above matches them, so every
        # such line came back blank and the operator was asked to type a CTH the dump already
        # held. Compare on the stem, the piece before the first dot.
        #
        # Only where the variants AGREE. Where a part's variants carry different codes it is
        # genuinely ambiguous, and a wrong CTH is a wrong customs declaration - so that returns
        # "" and the operator is asked, which is what should have happened all along. Variants
        # with no code at all say nothing either way and are ignored: on this customer's master
        # the .P01 rows are empty while the .101 row carries the code.
        # The invoice usually carries the bare part and the master the variants, so the stem is
        # taken from BOTH sides: whichever way round the suffix happens to be, they meet.
        stem = _stem(key) or key
        if accel is not None:
            found = accel.stem_groups.get(stem, set())
        else:
            found = {v for k, v in master.items() if v and (_stem(k) or k) == stem}
        if len(found) == 1:
            # next(iter()), never pop(): with an accel this set is the SHARED, cached index -
            # pop() emptied it, so every later lookup of this stem found nothing (2026-12-25).
            return next(iter(found)), source
    desc_key = _norm(description)
    if desc_key:
        fuzzy = _fuzzy_description_match(
            desc_key, master, cache=accel.fuzzy_memo if accel is not None else None,
            accel=accel,
        )
        if fuzzy:
            return fuzzy, CTH_SOURCE_DESCRIPTION
    return "", ""
