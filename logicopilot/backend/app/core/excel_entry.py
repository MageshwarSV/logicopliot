"""Excel-based ERP entry.

Some ERPs do not want fifty typed fields — they take a bulk import: you reach an upload screen,
hand over a workbook and press a button. For those, a recorded script that types box by box is
the wrong shape entirely. This module turns a job's extracted data into the workbook the ERP
expects, so the script only has to attach one file.

Two ways a customer's sheet gets its shape:

  blank    — we create the sheet, and the column order is whatever the mapping says
  template — the customer already has a workbook the ERP accepts. Its header row is read, and
             each heading is mapped to a data field. The produced file keeps that exact layout,
             because the ERP is matching on those headings.

Line items are the reason this is not a one-row write. An invoice with fourteen products has to
become fourteen rows, and a field marked per-row carries one value per line. A field that is
NOT per-row repeats down every row, which is what an ERP import expects for a job-level value
like the BE number.

EVERYTHING HERE FAILS LOUDLY. A wrong figure in a customs import is worse than a job that
stops, so a missing template, a renamed sheet or an unmappable column raises rather than
quietly producing a file that looks plausible.
"""

import logging
import re
from pathlib import Path

logger = logging.getLogger(__name__)

# openpyxl is imported lazily so the rest of the app - and every existing job - keeps working on
# a server where it has not been installed yet. Anything that needs it fails with a message that
# says what to install rather than an ImportError at start-up.
_MISSING = (
    "Excel entry needs the openpyxl package. Add it with `uv add openpyxl` in backend/ and "
    "restart the backend."
)

# A leading one of these makes Excel treat the cell as a formula. A document value that starts
# with one is data, not a calculation, and must be written as text.
_FORMULA_START = ("=", "+", "-", "@")


def _openpyxl():
    try:
        import openpyxl  # noqa: PLC0415

        return openpyxl
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(_MISSING) from exc


def read_headers(path: str | Path, sheet: str | None = None,
                 header_row: int = 1) -> dict:
    """What columns does this workbook expect?

    Returns {"sheets": [...], "sheet": used, "header_row": n, "headers": [...]}. A blank
    heading is kept, with its column letter, because an ERP template often has a spacer column
    and dropping it would shift every column after it.

    Read WITHOUT read_only: in read-only mode openpyxl hands back an `EmptyCell` for a cell
    nobody ever typed into, and `EmptyCell` has no `column_letter` - which crashed on the very
    templates this is for. Only the header row is touched, so the cost is the same.
    """
    xl = _openpyxl()
    from openpyxl.utils import get_column_letter

    wb = xl.load_workbook(filename=str(path), data_only=True)
    try:
        sheets = list(wb.sheetnames)
        name = sheet if sheet in sheets else (sheets[0] if sheets else None)
        if name is None:
            return {"sheets": [], "sheet": None, "header_row": header_row, "headers": []}
        ws = wb[name]
        headers: list[dict] = []
        for idx in range(1, (ws.max_column or 0) + 1):
            value = ws.cell(row=header_row, column=idx).value
            headers.append({
                "column": get_column_letter(idx),
                "header": "" if value is None else str(value).strip(),
            })
        # Trailing empties are padding, not columns - drop them, but keep gaps in the middle.
        while headers and not headers[-1]["header"]:
            headers.pop()
        return {"sheets": sheets, "sheet": name, "header_row": header_row, "headers": headers}
    finally:
        try:
            wb.close()
        except Exception:  # noqa: BLE001
            pass


# Serial numbers the ERP wants but no document carries. A column can be mapped to one of these
# instead of a data field:
#   #row      the row's own number within its sheet - ItemSrNo on ITEMS, InvSrNo on INVOICES
#   #invoice  which invoice this row belongs to - InvSrNo on ITEMS
# They are generated per row rather than read, so they cannot be extracted and must not be
# offered as if they were.
SERIAL_ROW = "#row"
SERIAL_INVOICE = "#invoice"
SERIALS = {
    SERIAL_ROW: "row number (ItemSrNo / InvSrNo)",
    SERIAL_INVOICE: "invoice number this row belongs to (InvSrNo)",
}


# A sheet's row scope decides how many rows it gets:
#   job  - exactly one row (GENERAL, SHIPMENT, CONTAINERS)
#   line - one row per line item, driven by the per-row fields mapped into it (ITEMS)
#   fixed - a block of rows the sheet always carries, spelled out in the mapping itself
#           (STATEMENT's declaration codes, EXCHANGE_RATE's one row per currency)
_SCOPES = ("job", "line", "fixed", "invoice")

# Reserved key in the `rows` mapping: which invoice-set each line belongs to, in the same
# order as every other column. Not a field the customer maps — it is how the line list says
# "these five products were billed on invoice 2". Named with underscores so it can never
# collide with a real column label.
LINE_SET_KEY = "__invoice_set__"

# Reserved key: the job-level values read off EACH invoice, one dict per set in set order.
# An invoice-scoped sheet writes a row from each. Absent on a single-invoice job, which is
# why such a job's workbook comes out byte-for-byte as it did before.
SET_VALUES_KEY = "__invoice_values__"

# Reserved key: each line's "Add row" sets 2, 3, ... ({field label: value} dicts), one list per
# line in line order (jobs.entry_values_and_rows, from Job.line_extra_sets). A line sheet
# writes each set as one more row under the line. Absent on a job without any.
LINE_EXTRA_KEY = "__line_extra_sets__"

# Reserved key: Excel values that belong to one line and one column, whatever the column reads
# itself - one {(SHEET, COLUMN HEADING): value} per line in line order (the Product Master's duty
# notifications, app/core/product_duties.py). A column not named there is written as before.
LINE_COLUMNS_KEY = "__line_columns__"


def _set_values(rows: dict | None) -> list[dict]:
    seq = (rows or {}).get(SET_VALUES_KEY)
    return [d for d in seq if isinstance(d, dict)] if isinstance(seq, list) else []


def rename_field_in_excel_config(config: dict | None, old_label: str, new_label: str) -> bool:
    """Rewrite every excel_config column mapped to old_label so it points at new_label
    instead - called when a mark or custom field is renamed.

    Without this, a rename left every "field": "<old_label>" mapping in place, silently
    blanking that Excel column on every job's export from then on: sheet_plans/
    _rows_for_plan look a column's value up purely by whatever label its mapping currently
    names, and a mapping naming a label nothing extracts under anymore just quietly
    resolves to "" - _column_fill's own empty-workbook guard only refuses a build when
    EVERY column comes out empty, so a single blanked column among several passes it
    silently. This directly contradicts edit_custom_field's own docstring, which promises
    "Renaming is safe."

    Mutates `config` in place (the caller still owns persisting it - a JSON column's
    in-place mutation needs its own flag_modified, not something this helper should assume
    the caller does or doesn't want). Returns whether anything was actually changed.
    """
    if not config or not old_label or old_label == new_label:
        return False
    changed = False

    def _rewrite(columns) -> None:
        nonlocal changed
        for col in columns or []:
            if isinstance(col, dict) and (col.get("field") or "").strip() == old_label:
                col["field"] = new_label
                changed = True

    sheets = config.get("sheets")
    if isinstance(sheets, list):
        for entry in sheets:
            if isinstance(entry, dict):
                _rewrite(entry.get("columns"))
    else:
        _rewrite(config.get("columns"))
    return changed


def sheet_plans(config: dict) -> list[dict]:
    """Every sheet this config fills, as a list of plans.

    Accepts both shapes. The original config held one sheet at the top level; a template with
    several sheets to fill carries a `sheets` list instead. Normalising here means the writer
    and the validators only ever deal with one shape.
    """
    if not config:
        return []
    raw = config.get("sheets")
    if isinstance(raw, list) and raw:
        plans = []
        for entry in raw:
            if not isinstance(entry, dict):
                continue
            scope = (entry.get("scope") or "job").strip().lower()
            plans.append({
                "sheet": entry.get("sheet"),
                "header_row": int(entry.get("header_row") or 1),
                "scope": scope if scope in _SCOPES else "job",
                "columns": entry.get("columns") or [],
                # Only the lines meeting this get a row on the sheet ({"field", "in"}) - the
                # DEEC sheet: just the lines whose Scheme Code is 03 (Advance License).
                "rows_only_if": entry.get("rows_only_if") if isinstance(entry.get("rows_only_if"), dict) else None,
            })
        # Never an exchange rate into any ERP, whatever the layout says (app/core/erp_never_sent.py).
        from app.core.erp_never_sent import clean_plan

        return [clean_plan(p) for p in plans]
    # the original single-sheet shape
    from app.core.erp_never_sent import clean_plan

    return [clean_plan({
        "sheet": config.get("sheet"),
        "header_row": int(config.get("header_row") or 1),
        # A single-sheet config was always written one row per line item when per-row fields
        # were mapped, so keep that behaviour rather than silently changing it.
        "scope": "line",
        "columns": config.get("columns") or [],
    })]


def _leading_digits(value: str) -> str:
    """The leading numeric run in a value like "40HC" or "20'GP" -> "40"/"20" - a container's
    own SIZE, split off from its TYPE CODE (the letters after it: HC, GP, RF, OT, ...). Added
    for the CONTAINERS sheet's own ContainerSize column, which this template's source field
    (container_type) never carried on its own - it only ever printed the two glued together,
    e.g. "40HC". Returns "" (never the original string) when nothing at the front is numeric,
    so a column that expects a plain size figure never receives letters it cannot use."""
    m = re.match(r"\s*(\d+)", value or "")
    return m.group(1) if m else ""


# Every named transform a column's own "transform" key may ask for - applied to the value
# AFTER the ordinary field/literal lookup below, so adding one here is the only step needed
# to let any column derive a narrower value from what extraction actually produced, without
# that derivation needing its own separate CustomField/FieldMark.
def _country_iso2(value: str) -> str:
    """A country written in full -> its 2-letter code, only when certain ("POLAND" -> "PL").
    Set on country-code columns by app/core/erp_rules.py (effective_config); anything it cannot
    place is left as it was, for the rule check to report."""
    from app.core.erp_masters import normalize_country

    return normalize_country(value)


# ---- AI-aided field (4S, 2026-11-27) ---------------------------------------------------------
# A column whose field is one of a known list on screen, but must reach the ERP as a CODE - and
# where an operator may type a value the list does not hold. The column's "ai_map" setting:
#
#   {"options": [{"label": "Chennai", "code": "INMAA1", "aliases": ["Madras"]}, ...],
#    "instruction": "what the code is - used only when the list cannot place a value",
#    "pattern": "IN[A-Z]{3}[0-9A-Z]",          # optional: the shape every code has
#    "ignore_words": ["port", "sea", "india"]} # optional: filler a typed value may carry
#
# The value in the box -> blank stays blank; a code typed as a code is kept; a label, alias or
# code from the list (filler words ignored, any case) gives its code; a near spelling gives the
# nearest one's; anything else is asked of the AI once (remembered) and kept only when it fits
# `pattern`. Nobody sure -> "" - never a guess in the Excel.
_AI_MAP_CACHE: dict[tuple, str] = {}


def _map_key(text: str, ignore: tuple[str, ...]) -> str:
    t = re.sub(r"[^a-z0-9 ]+", " ", (text or "").lower())
    if ignore:
        t = re.sub(r"\b(" + "|".join(re.escape(w) for w in ignore) + r")\b", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def ai_map_value(value, spec: dict | None) -> str:
    import difflib

    raw = str(value or "").strip()
    if not isinstance(spec, dict):
        return raw
    if not raw:
        return ""
    options = [o for o in (spec.get("options") or []) if isinstance(o, dict) and str(o.get("code") or "").strip()]
    pattern = (spec.get("pattern") or "").strip()
    ignore = tuple(str(w).strip().lower() for w in (spec.get("ignore_words") or []) if str(w).strip())
    if pattern and re.fullmatch(pattern, raw.upper()):
        return raw.upper()
    # The box already says it: "Paranagua (BRPNG)", "BRAZIL (BR)" - the code in brackets, when it
    # has the code's shape, is exactly what the Excel takes. Only brackets count: a plain word in
    # the text ("CAMPO") can look like a code and is not one.
    if pattern:
        for inside in re.findall(r"\(([^()]+)\)", raw):
            if re.fullmatch(pattern, inside.strip().upper()):
                return inside.strip().upper()
    # The dropdown shows each value with its code - "Ennore (INENR1)" - and saves that text. A
    # code from the list written inside the value (in brackets or not) is the answer as it is.
    codes = {str(o["code"]).strip().upper(): str(o["code"]).strip() for o in options}
    for tok in re.findall(r"[A-Za-z0-9&]+", raw):
        if tok.upper() in codes and len(tok) > 1:
            return codes[tok.upper()]
    key = _map_key(raw, ignore)
    names = []
    for o in options:
        code = str(o["code"]).strip()
        for n in [o.get("label"), code, *(o.get("aliases") or [])]:
            k = _map_key(str(n or ""), ignore)
            if k:
                names.append((code, k))
    for code, n in names:
        if key == n:
            return code
    best = max(((difflib.SequenceMatcher(None, key, n).ratio(), code) for code, n in names),
               default=(0.0, ""))
    if best[0] >= 0.8:
        return best[1]
    cache_key = (str(spec.get("instruction") or ""), pattern,
                 tuple((str(o.get("label")), str(o["code"])) for o in options), key)
    if cache_key not in _AI_MAP_CACHE:
        from app.core import llm

        got = llm.ai_map_with_ai(raw, [(str(o.get("label") or ""), str(o["code"])) for o in options],
                                 str(spec.get("instruction") or ""), pattern)
        if pattern and got and not re.fullmatch(pattern, got):
            got = ""
        _AI_MAP_CACHE[cache_key] = got
    return _AI_MAP_CACHE[cache_key]


# Sea Export's Port of Loading -> ICEGATE code (CustomHouseCode / Loading_Port). Kept as a ready
# ai_map so the "sea_port_code" transform and a column's own ai_map read the same list.
SEA_PORT_MAP: dict = {
    "options": [
        {"label": "Chennai", "code": "INMAA1", "aliases": ["Madras"]},
        {"label": "Kattupalli", "code": "INKAT1", "aliases": ["Kattupally", "Katupalli"]},
        {"label": "Ennore", "code": "INENR1", "aliases": ["Kamarajar"]},
        {"label": "Tuticorin", "code": "INTUT1", "aliases": ["Thoothukudi", "Thoothukkudi", "VOC", "V O Chidambaranar"]},
        {"label": "Cochin", "code": "INCOK1", "aliases": ["Kochi"]},
        {"label": "Vizag", "code": "INVTZ1", "aliases": ["Visakhapatnam", "Vishakhapatnam"]},
        {"label": "Kolkata", "code": "INCCU1", "aliases": ["Calcutta"]},
        {"label": "Nhava Sheva", "code": "INNSA1", "aliases": ["JNPT", "Jawaharlal Nehru", "JN"]},
        {"label": "Mumbai", "code": "INBOM1", "aliases": ["Bombay"]},
        {"label": "Mundra", "code": "INMUN1"},
        {"label": "Kandla", "code": "INIXY1", "aliases": ["Deendayal"]},
        {"label": "Goa", "code": "INMRM1", "aliases": ["Marmagao", "Mormugao", "Marmugao"]},
        {"label": "ICD Whitefield", "code": "INWFD6", "aliases": ["Whitefield"]},
    ],
    "instruction": (
        "The INDIAN place a SEA export shipment is loaded / filed at - a sea port, an ICD (Inland "
        "Container Depot) or a CFS. Return its ICEGATE customs location code for SEA shipments: "
        "'IN' + the 3-letter location code + one digit or letter (sea ports usually end in 1, "
        "ICDs in 6)."),
    "pattern": "IN[A-Z]{3}[0-9A-Z]",
    "ignore_words": ["port", "seaport", "sea", "harbour", "harbor", "india", "tamil nadu", "tn"],
}


def _sea_port_code(value: str) -> str:
    return ai_map_value(value, SEA_PORT_MAP)


def _code_in_brackets(value: str) -> str:
    """"Paranagua (BRPNG)" -> "BRPNG", "BRAZIL (BR)" -> "BR": an AI-aided field shows the value
    with the code the ERP takes in brackets - this column sends that code. No brackets: the value
    as it is."""
    found = re.findall(r"\(([^()]+)\)\s*$", value or "")
    return found[-1].strip() if found else (value or "").strip()


def with_country(code: str, country: str) -> str:
    """A column's `country_from` (4S Air Export, 2026-12-01): the ERP's port code is the selected
    country's 2-letter code + the airport's 3-letter code - "KR" + "ICN" -> "KRICN" - so changing
    the country changes the code. `code` is the 3- or 5-character code (its last 3 are the
    airport); `country` the country field's value ("KR", "SOUTH KOREA (KR)", "Korea"). No sure
    country, or no code: the code unchanged."""
    code = (code or "").strip()
    cc = _country_iso2(_code_in_brackets(country or "")).strip().upper()
    if len(code) not in (3, 5) or not code.isalnum() or not (len(cc) == 2 and cc.isalpha()):
        return code
    return cc + code[-3:].upper()


def _country_name(value: str) -> str:
    """A 2-letter country code (or a country already written out) -> the country's name in
    capitals ("CN" -> "CHINA"), for ERPs that take names rather than codes (eRoyal Impex).
    Anything it cannot place is left as it was."""
    from app.core.erp_masters import country_name

    return country_name(value)


_DATE_FORMATS = ("%d-%b-%Y", "%d-%B-%Y", "%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y", "%Y-%m-%d", "%d %b %Y",
                 "%d-%b-%y", "%d/%m/%y", "%Y-%m-%dT%H:%M:%S")


def _date_as(fmt: str):
    def convert(value: str) -> str:
        """Any date the job carries (10-Dec-2026, 10/12/2026, 2026-12-10) -> one fixed form.
        A value that is not a date is left exactly as it was."""
        from datetime import datetime

        text = (value or "").strip()
        for f in _DATE_FORMATS:
            try:
                return datetime.strptime(text, f).strftime(fmt)
            except ValueError:
                continue
        return value
    return convert


_TRANSFORMS = {
    "leading_digits": _leading_digits,
    "code_in_brackets": _code_in_brackets,
    "sea_port_code": _sea_port_code,
    "country_name": _country_name,
    "date_dmy": _date_as("%d/%m/%Y"),        # 10/12/2026
    "date_dmy_dash": _date_as("%d-%m-%Y"),   # 10-12-2026
}


def finish_value(col: dict, val) -> str:
    """The column's last three, optional, steps - after field / literal / transform / ai_map:

      "value_map": {"S": "Sea", "CNSZX": "SHENZHEN-CNSZX"}  exact match, any case. A value the
                   map does not hold stays as it was - or goes out blank with
                   "value_map_strict": true (never a wrong code in the ERP).
      "chars": [0, 35]   that slice of the text, after line breaks become ", " and runs of
                   spaces one space - an address split over 35-character ERP columns.
      "decimals": 3      a number written with exactly that many decimals; text that is not a
                   number is left as it was.
    A column without them is unchanged."""
    text = "" if val is None else str(val)
    vmap = col.get("value_map")
    if isinstance(vmap, dict) and vmap and text.strip():
        hit = {str(k).strip().upper(): v for k, v in vmap.items()}.get(text.strip().upper())
        if hit is not None:
            text = str(hit)
        elif col.get("value_map_strict"):
            text = ""
    span = col.get("chars")
    if isinstance(span, (list, tuple)) and len(span) == 2:
        flat = re.sub(r"\s+", " ", re.sub(r"\s*,?\s*[\r\n]+\s*", ", ", text)).strip(" ,")
        try:
            text = flat[int(span[0]):int(span[1])].strip()
        except (TypeError, ValueError):
            pass
    places = col.get("decimals")
    if places not in (None, "") and text.strip():
        try:
            text = f"{float(text.replace(',', '').strip()):.{int(places)}f}"
        except ValueError:
            pass
    return text

# Set only by the ERP column rules (app/core/erp_rules.py effective_config) - never offered in
# the column editor, which accepts the _TRANSFORMS names above.
def _currency_code(value: str) -> str:
    """A currency written as a symbol or name -> its 3-letter code, only when certain
    ("US$" -> "USD", "Rs." -> "INR"). Set on currency columns by app/core/erp_rules.py."""
    from app.core.erp_masters import normalize_currency

    return normalize_currency(value)


_RULE_TRANSFORMS = {
    "country_iso2": _country_iso2,
    "currency_code": _currency_code,
    "upper": lambda value: (value or "").strip().upper(),
}


def _literals(col: dict) -> list | None:
    """The literal(s) a column carries, if any.

    Most of what a finished ICEGATE import holds is constant - '0.00', 'KGS', 'AV', 'N'. Those
    are extracted from nothing, and a custom field per zero would fill the operator's screen
    with two dozen questions nobody ever answers. `value` is one literal for every row of the
    sheet; `values` is a list, one per row.
    """
    seq = col.get("values")
    if isinstance(seq, list) and seq:
        return ["" if v is None else str(v) for v in seq]
    v = col.get("value")
    if v is not None and str(v) != "":
        return [str(v)]
    return None


def _for_mode(plan: dict, values: dict) -> dict:
    """The plan with each column's settings for the way THIS job travels.

        "by_mode": {"A": {"value": "A"}}         TransportMode, else the column's own "S"
        "by_mode": {"A": {"ai_map": {...}}}      the airports' list instead of the sea ports'

    For a template that serves both sea and air (4S "Sea/Air Export Pharma"): the key is the first
    letter of the job's "Transport Mode Code" - the same box that picks its ERP script
    (erp_script_pick.py). No by_mode, or no setting for the job's mode: the column as it is.
    """
    if not any(isinstance(c, dict) and isinstance(c.get("by_mode"), dict) for c in plan["columns"]):
        return plan
    mode = str(values.get("Transport Mode Code") or "").strip().upper()[:1]
    return {**plan, "columns": [
        {**c, **((c.get("by_mode") or {}).get(mode) or {})} if isinstance(c, dict) else c
        for c in plan["columns"]]}


def _picked_field(col: dict, values: dict) -> str:
    """The field label a column reads - normally its own "field", but a column may instead let
    ANOTHER field choose it:

        "pick_by": {"field": "Supplier Source",
                    "options": {"shipper": "shipper", "Sold By / Buyer Name": "Sold By / Buyer Name"},
                    "default": "shipper"}

    The job's value of pick_by.field is looked up in options to get the label to read; a value
    with no option (or no value at all) uses the default's option. Built for November 5's
    Supplier_Name / Supplier_Address, where the operator ticks which party - the invoice's
    shipper or its Sold By / Exporter - is the supplier on this entry. A column without
    pick_by is unchanged.
    """
    # "from_document": "Air Waybill" - read this field ONLY from that document's own reading,
    # never another document's copy of the same label (November 5's No_of_Pkg / GrWt: the
    # invoices' and packing lists' "0" overwrote the Air Waybill's real figures). The values
    # carry each document's own reading under "<label>@@<document name>" (see _job_values in
    # jobs.py); nothing read there means a blank cell, not another document's figure.
    doc = str(col.get("from_document") or "").strip()
    if doc and col.get("field"):
        return f"{col['field']}@@{doc}"
    pick = col.get("pick_by")
    if not isinstance(pick, dict):
        return col.get("field") or ""
    options = pick.get("options") or {}
    chosen = str(values.get(pick.get("field") or "", "") or "").strip()
    return (options.get(chosen) or options.get(pick.get("default") or "")
            or col.get("field") or "")


def _head_key(v) -> str:
    return " ".join(str(v or "").split()).upper()


def _rows_for_plan(plan: dict, values: dict, rows: dict) -> list[list]:
    """The data rows for ONE sheet, in its own column order.

    scope="job"   exactly one row. A job-level sheet must not repeat because one of its columns
                  happens to be fed by a per-line field.
    scope="line"  one row per line item.
    scope="fixed" as many rows as the longest literal list in the mapping - a block the sheet
                  always carries, like STATEMENT's five declaration codes.
    scope="invoice" one row per invoice on the job. A shipment covered by three invoices is
                  ONE customs entry with three rows on its INVOICES sheet, each carrying that
                  invoice's own number, date and value.
    """
    if plan.get("no_rows"):
        return []                   # an exchange-rate sheet: headers only (erp_never_sent)
    plan = _for_mode(plan, values)
    cols = plan["columns"]
    labels = [_picked_field(c, values) for c in cols]
    lits = [_literals(c) for c in cols]
    # Several ICEGATE columns are shorter than the text that feeds them - General_Description
    # takes the first 60 characters of the product description. Writing the full string means
    # the import is rejected for an over-length field, so a column may cap its own width.
    caps = [int(c.get("max_len") or 0) or None for c in cols]
    depth = 1
    if plan["scope"] == "line":
        # Starts at 0, not the shared default of 1: a job with genuinely no line items at
        # all (every per-row label's own rows list empty or absent) must produce ZERO rows
        # on a line-scoped sheet, not one phantom row of blanks under a serial number that
        # names a line item which was never there. Any label that DOES carry rows still
        # sets the real depth exactly as before.
        depth = 0
        for label in labels:
            if label in SERIALS:
                continue          # a serial follows the row count, it does not set it
            seq = rows.get(label)
            if isinstance(seq, list):
                depth = max(depth, len(seq))
    elif plan["scope"] == "fixed":
        depth = max((len(x) for x in lits if x), default=0)
    elif plan["scope"] == "invoice":
        # One row per invoice. With a single invoice this is one row, exactly as scope="job"
        # always produced, so an existing template's INVOICES sheet is unchanged.
        depth = max(1, len(_set_values(rows)))
    out: list[list] = []
    own_cols = rows.get(LINE_COLUMNS_KEY) if plan["scope"] == "line" else None
    own_cols = own_cols if isinstance(own_cols, list) else []
    heads = [(_head_key(plan.get("sheet")), _head_key(c.get("header") or c.get("field"))) for c in cols] \
        if own_cols else []
    for i in range(depth):
        line: list = []
        # On an invoice-scoped sheet, a job-level label takes THAT invoice's value.
        per_set = _set_values(rows)
        row_values = per_set[i] if plan["scope"] == "invoice" and i < len(per_set) else None
        def _literal_value(lit_seq: list) -> str:
            # One literal repeats down the sheet; a list gives each row its own value.
            v = lit_seq[i] if i < len(lit_seq) else (lit_seq[0] if len(lit_seq) == 1 else "")
            # A literal may name a field instead of holding a value, using the same
            # [[field]] form the engine uses elsewhere. EXCHANGE_RATE needs it: row one is
            # always the rupee at 1.000000, row two is the month's customs rate, which has
            # to live in one editable place rather than inside the mapping.
            if isinstance(v, str) and v.startswith("[[") and v.endswith("]]") and v.count("[[") == 1:
                v = str(values.get(v[2:-2], "") or "")
            elif isinstance(v, str) and "[[" in v:
                # Text with fields inside it (4S, 2026-11-27): Sea Export's GENERAL X is
                # "TOI:[[TOI]]\nNature of Payment:[[Nature_of_Payment]]\nPayment Days:
                # [[delivery_term]]" - built from the three fields the operator checks on the
                # invoice, so the column can never disagree with them.
                v = re.sub(r"\[\[(.+?)\]\]", lambda m: str(values.get(m.group(1), "") or ""), v)
            return v

        def _field_value(lbl: str):
            """This row's reading of one field label - per-invoice first, then per-line, then
            job-level, exactly as the main branch below resolves its own label."""
            if row_values is not None:
                return row_values.get(lbl, values.get(lbl, ""))
            seq_ = rows.get(lbl)
            return seq_[i] if isinstance(seq_, list) and seq_ and i < len(seq_) else values.get(lbl, "")

        def _condition_met(cond) -> bool:
            """only_if: {"field": "Scheme Code", "in": ["99"]} - this row's (or the job's) value of
            that field must be one of the listed values.

            Matched by app.core.show_if.met, the same reader show_if and default_by already use,
            so one saved value is judged identically wherever it is read: "99", "99-NFEI",
            "99:99-NFEI" and "99 (NFEI)" are all the Scheme Code 99 this names. It used to be an
            exact string compare here and a lenient one everywhere else, so a dropdown whose
            stored value carried its label would hide the column while still showing the field.
            {"field": "Basic_NotnSrNo", "filled": true} - that field just has to hold a value on
            this row (5WAY, 21 Dec 2026: the basic-duty notification goes only on the lines that
            carry a serial number for it)."""
            if not isinstance(cond, dict) or not cond.get("field"):
                return True
            if cond.get("filled"):
                return bool(str(_field_value(cond["field"]) or "").strip())
            from app.core.show_if import met

            return met(cond, [_field_value(cond["field"])])

        def _shown(cond, label) -> bool:
            """show_if (app/core/show_if.py): a product-line column follows this row's value of
            the deciding field; a job-level one is shown when ANY line (or the job) matches."""
            from app.core.show_if import met

            if not isinstance(cond, dict) or not cond.get("field"):
                return True
            if isinstance(rows.get(label), list):
                return met(cond, [_field_value(cond["field"])])
            seq_ = rows.get(cond["field"])
            return met(cond, (list(seq_) if isinstance(seq_, list) else []) + [values.get(cond["field"], "")])

        for col, label, lit in zip(cols, labels, lits):
            if not _shown(col.get("show_if"), label):
                # A field hidden by its show_if on this row / job (DBK fields, Marks & Nos when
                # the Scheme Code is not 19 / 21 / RD) goes out blank, like on the screen.
                line.append("")
                continue
            if col.get("first_row_only") and i > 0:
                # The value belongs to the job once, not to every row (5WAY, 21 Dec 2026: on a
                # three-invoice job the freight sat on all three INVOICE rows and the ERP would
                # count it three times - it goes on invoice 1 only).
                line.append("")
                continue
            if not _condition_met(col.get("only_if")):
                # A column that only applies on some rows (4S Sea/Air Export, 2026-11-30: NFEI
                # category is FTS only on a line whose scheme code is 99 - every other line
                # leaves it blank). Decided when the workbook is built, so changing the scheme
                # on the screen changes this column with it.
                line.append("")
                continue
            if label and (lit is not None or col.get("fallback_fields")):
                # A column carrying BOTH a field and a literal (and/or fallback_fields) reads
                # them as a CHAIN, not a choice: the field first, then each fallback field in
                # turn, and the literal only as the last resort. Built for Ins_Currency, which
                # was a bare hardcoded "INR" on every entry ever filed regardless of what the
                # invoice said - it now takes the operator's own answer, falls back to the
                # freight currency already read off the document, and only then to the "INR"
                # that was always being written anyway. Nothing can come out worse than it
                # does today, because today's value IS the last link in the chain.
                #
                # A column with a literal and NO field is untouched (the branch below) - that
                # is every other literal column in every template.
                val = _field_value(label)
                for fb in (col.get("fallback_fields") or []):
                    if str(val or "").strip():
                        break
                    val = _field_value(fb)
                if not str(val or "").strip() and lit is not None:
                    val = _literal_value(lit)
            elif lit is not None:
                val = _literal_value(lit)
            elif not label:
                val = ""
            elif label == SERIAL_ROW:
                # 1-based position in this sheet: ItemSrNo down ITEMS, InvSrNo down INVOICES.
                val = str(i + 1)
            elif label == SERIAL_INVOICE:
                # Which invoice an item belongs to. Extraction does not currently record that
                # per item, so with a single invoice every item is 1. When a job really has
                # several invoices this needs the extractor to tag each item with its invoice -
                # writing a guess here would attach items to the wrong invoice.
                val = str(invoice_of(i, values, rows))
            elif row_values is not None:
                # This row IS invoice i+1, so its own reading of the field wins; the job-wide
                # value is the fallback for anything that document does not carry.
                val = row_values.get(label, values.get(label, ""))
            else:
                seq = rows.get(label)
                val = seq[i] if isinstance(seq, list) and seq and i < len(seq) else values.get(label, "")
            # A column may derive a narrower value from what was actually looked up above -
            # see _TRANSFORMS. Applied last, after every other source (literal, serial,
            # per-invoice, per-line, job-level), so it works the same regardless of where the
            # raw value came from.
            if isinstance(col.get("value_fix"), dict):          # approved fixes (self-healing level 3),
                from app.core.value_fixes import apply_value      # on the box's value as typed
                val = apply_value(val, col["value_fix"])
            transform = (_TRANSFORMS.get(col.get("transform") or "")
                         or _RULE_TRANSFORMS.get(col.get("transform") or ""))
            if transform is not None:
                val = transform(val if isinstance(val, str) else str(val or ""))
            if isinstance(col.get("ai_map"), dict):
                val = ai_map_value(val, col["ai_map"])
            if col.get("country_from") and str(val or "").strip():
                # The code's country part follows the country field, read when the workbook is
                # built - see with_country.
                val = with_country(str(val), str(_field_value(col["country_from"]) or ""))
            if col.get("value_map") or col.get("chars") or col.get("decimals") not in (None, ""):
                val = finish_value(col, val)
            line.append(val)
        # The Product Master's own value for this line and column wins over the fixed one.
        if i < len(own_cols) and own_cols[i]:
            line = [own_cols[i].get(h, v) for h, v in zip(heads, line)]
        # Apply each column's own width limit, if it has one.
        line = [(v if cap is None or v is None or len(str(v)) <= cap else str(v)[:cap])
                for v, cap in zip(line, caps)]
        # A sheet that only takes SOME lines (rows_only_if - the DEEC sheet: scheme 03 lines) skips
        # the others entirely: no row, no gap. Serials were worked out above from the line's own
        # position, so ItemSrNo still names the right product.
        if not _condition_met(plan.get("rows_only_if")):
            continue
        out.append(line)
        # The line's "Add row" sets 2, 3, ... (LINE_EXTRA_KEY - DEEC Details): each is one more
        # row straight under it, on a line sheet that maps at least one of the set's fields.
        # Every other column repeats the line's own row (InvSrNo, ItemSrNo, DEEC Regn No and
        # Date); a column the set carries takes the set's value, through the column's own
        # transform and width limit. A column hidden on this line (show_if / only_if) stays
        # blank, exactly as on the line's own row.
        extra = rows.get(LINE_EXTRA_KEY) if plan["scope"] == "line" else None
        sets = extra[i] if isinstance(extra, list) and i < len(extra) and isinstance(extra[i], list) else []
        for st in sets:
            if not any(lbl and lbl in st for lbl in labels):
                continue
            more = list(line)
            for k, (col, lbl) in enumerate(zip(cols, labels)):
                if not lbl or lbl not in st:
                    continue
                if not (_shown(col.get("show_if"), lbl) and _condition_met(col.get("only_if"))):
                    continue
                val = str(st.get(lbl) or "")
                if isinstance(col.get("value_fix"), dict):      # approved fixes (self-healing level 3)
                    from app.core.value_fixes import apply_value
                    val = apply_value(val, col["value_fix"])
                transform = (_TRANSFORMS.get(col.get("transform") or "")
                             or _RULE_TRANSFORMS.get(col.get("transform") or ""))
                if transform is not None:
                    val = transform(val)
                if isinstance(col.get("ai_map"), dict):
                    val = ai_map_value(val, col["ai_map"])
                if col.get("value_map") or col.get("chars") or col.get("decimals") not in (None, ""):
                    val = finish_value(col, val)
                if caps[k] is not None and len(str(val)) > caps[k]:
                    val = str(val)[:caps[k]]
                more[k] = val
            out.append(more)
    return out


def invoice_of(index: int, values: dict, rows: dict) -> int:
    """Which invoice serial a line item belongs to.

    The rule given: InvSrNo follows the invoice count, ItemSrNo the item's place in the list.

    This used to return 1 always, because nothing in the extracted data tied an item to an
    invoice — the note here said "a job with several needs the extractor to record the invoice
    per item; until then this stays at 1 rather than distributing items by guesswork". The
    extractor now does record it: documents are paired on their invoice numbers and every line
    carries the set it came from, which arrives under LINE_SET_KEY alongside the columns.

    Still falls back to 1 when nothing says otherwise, which is the ordinary single-invoice
    job — a guess is never made here.
    """
    del values
    seq = (rows or {}).get(LINE_SET_KEY)
    if isinstance(seq, list) and 0 <= index < len(seq):
        try:
            return max(1, int(seq[index]))
        except (TypeError, ValueError):
            return 1
    return 1


def _rows_for(config: dict, values: dict, rows: dict) -> list[list]:
    """The data rows, in the column order the config lays out.

    One row per line item. A per-row field contributes its own value per line; a job-level
    field repeats, which is what an import expects - the BE number belongs on every line.
    """
    columns = config.get("columns") or []
    labels = [c.get("field") or "" for c in columns]
    depth = 1
    for label in labels:
        seq = rows.get(label)
        if isinstance(seq, list):
            depth = max(depth, len(seq))
    out: list[list] = []
    for i in range(depth):
        line: list = []
        for label in labels:
            if not label:
                line.append("")           # a spacer column in the customer's own template
                continue
            seq = rows.get(label)
            if isinstance(seq, list) and seq:
                line.append(seq[i] if i < len(seq) else "")
            else:
                line.append(values.get(label, ""))
        out.append(line)
    return out


def _write(ws, row: int, col: int, value) -> None:
    """Put one value in a cell as TEXT, never as a formula or a number.

    Two reasons this is not a plain assignment:

    * A document value can start with "=", "+", "-" or "@" - a part code, a negative charge, an
      email-looking reference. Assigned normally, Excel stores it as a FORMULA, and the ERP then
      reads an error or an empty cell instead of the value.
    * Everything is kept as text on purpose. A customs reference can carry leading zeros
      ("007") and a container number is not an arithmetic quantity; turning either into a number
      silently changes the data. If a particular ERP import needs real numbers in a column, that
      is a per-column decision to add deliberately, not a guess made here.
    """
    text = "" if value is None else str(value)
    cell = ws.cell(row=row, column=col)
    if not text:
        # NOTHING, not an empty string. Writing "" produced <c r="V2" t="inlineStr"/> - a cell
        # that EXISTS and declares itself a string while holding no characters. An ERP import
        # reads that as "a value was supplied, and it is 0 characters long" and refuses the
        # file: "Entry should be of 2 characters" on a column meant to be left blank. The
        # workbooks the ERP accepts leave those cells genuinely absent.
        cell.value = None
        cell.data_type = "n"
        return
    cell.value = text
    if text.startswith(_FORMULA_START):
        # Assigning the value already made openpyxl class it as a formula ('f'). Forcing the
        # type back to string is what actually writes it as text - there is no public
        # "explicit value" call in openpyxl 3.x, and quotePrefix alone does not change the type.
        cell.data_type = "s"


def _safe_name(name: str, fallback: str = "import.xlsx") -> str:
    """A file name an ERP file picker will accept, with the extension intact."""
    base = re.sub(r"[^A-Za-z0-9._-]+", "_", (name or "").strip()) or fallback
    if not base.lower().endswith((".xlsx", ".xlsm")):
        base += ".xlsx"
    return base


def _clear_rows(ws, header_row: int) -> None:
    """Empty a sheet of the customer's own workbook below its headings."""
    if (ws.max_row or 0) > header_row:
        ws.delete_rows(header_row + 1, ws.max_row - header_row)
    # delete_rows clears cell CONTENT but leaves any merged_cells range whose anchor
    # sits at or above header_row and extends into the data area still declared -
    # Excel and openpyxl both then read every non-anchor cell in that range as
    # blank, no matter what gets written into it afterward. A customer template with
    # a title/banner cell merged down across the header and first data rows (an
    # ordinary real-world layout) silently swallowed whatever this wrote there, with
    # no error - exactly what "EVERYTHING HERE FAILS LOUDLY" above says must never
    # happen. Discard anything overlapping the rows about to be written into, so a
    # written value is actually readable, instead of hidden behind a stale merge.
    # ws.unmerge_cells() itself is not safe to call here: it also tries to delete
    # each non-anchor cell's entry from the worksheet's own cell store, which
    # delete_rows (just above) already removed - raising a KeyError on a range that
    # extends into the rows just deleted. Discarding the range declaration directly
    # needs no such cell bookkeeping, because those cells are already gone.
    for merged_range in list(ws.merged_cells.ranges):
        if merged_range.max_row > header_row:
            ws.merged_cells.remove(merged_range)


def build_for_job(
    config: dict,
    values: dict,
    rows: dict | None,
    out_dir: str | Path,
    template_path: str | Path | None = None,
    name_as: str | None = None,
) -> Path:
    """Write the workbook this job should hand to the ERP, and return its path.

    Fills EVERY sheet the config lists. With `source="template"` the customer's own file is
    opened and each sheet written under its own header row, so the layout the ERP matches on
    survives. With `source="blank"` a fresh workbook is written, one worksheet per plan.
    """
    xl = _openpyxl()
    rows = rows or {}
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    # Named after the JOB when the caller knows which job it is for. Every job already gets
    # its own folder, so nothing was ever overwritten - but the files all shared the template's
    # name, so one pulled off the server said nothing about which entry it belonged to. The
    # recorded upload step is unaffected: it finds the file by the `excel_import` alias, never
    # by its name.
    stem = config.get("file_name") or "import.xlsx"
    suffix = Path(_safe_name(stem)).suffix or ".xlsx"
    target = out_dir / _safe_name(f"{name_as}{suffix}" if name_as else stem)

    plans = sheet_plans(config)
    if not plans:
        raise RuntimeError(
            "Excel entry is switched on for this template but no sheets are configured, so "
            "there would be nothing to import. Map at least one sheet on the ERP Entry step."
        )
    if not any(p["columns"] for p in plans):
        # A sheet with an empty column list is a different mistake from a sheet whose columns
        # are all unmapped, and the message has to say which so it can be acted on.
        raise RuntimeError(
            "Excel entry is switched on for this template but no columns are mapped, so the "
            "sheet would be empty. Map at least one column to a data field."
        )
    live = [p for p in plans
            if any((c.get("field") or "").strip() or _literals(c) is not None
                   for c in p["columns"])]
    if not live:
        raise RuntimeError(
            "Every configured column is unmapped, so the workbook would carry no data. Map at "
            "least one column to a data field."
        )
    # An exchange-rate sheet is never left holding the template's own sample rows either.
    live += [p for p in plans if p.get("no_rows") and p not in live]
    source = config.get("source") or "blank"

    if source == "template":
        if not template_path or not Path(template_path).exists():
            raise RuntimeError(
                "This template set is set to use the customer's own import workbook, but that "
                "file is missing on the server. Re-upload it on the ERP Entry step."
            )
        wb = xl.load_workbook(filename=str(template_path))
        written = []
        for plan in live:
            name = plan["sheet"]
            if name and name not in wb.sheetnames:
                raise RuntimeError(
                    f"The workbook no longer has a sheet called {name!r} (it has "
                    f"{', '.join(wb.sheetnames)}). Re-upload it on the ERP Entry step."
                )
            ws = wb[name] if name else wb[wb.sheetnames[0]]
            letters = [(c.get("column") or "").strip() for c in plan["columns"]]
            if not any(letters):
                raise RuntimeError(
                    f"The mapping for sheet {name!r} has no spreadsheet columns recorded, so "
                    "nothing could be written into it. Re-upload the workbook on the ERP Entry "
                    "step so each heading is matched to its column."
                )
            header_row = plan["header_row"]
            # Clear the customer's own example rows first, or the ERP imports THEIR sample data
            # alongside this job's.
            _clear_rows(ws, header_row)
            data = _rows_for_plan(plan, values, rows)
            for r, line in enumerate(data, start=header_row + 1):
                for letter, cell_value in zip(letters, line):
                    if letter:
                        _write(ws, r, xl.utils.column_index_from_string(letter), cell_value)
            written.append(f"{name}:{len(data)}")
        # The workbook's other sheets travel as they are - except the uploaded-papers sheet, whose
        # sample rows are another shipment's documents (app/core/erp_never_sent.py).
        from app.core.erp_never_sent import is_uploaded_papers_sheet

        filled = {p["sheet"] or wb.sheetnames[0] for p in live}
        header_rows = {p["sheet"]: p["header_row"] for p in plans}
        for ws in wb.worksheets:
            if ws.title not in filled and is_uploaded_papers_sheet(ws.title):
                _clear_rows(ws, header_rows.get(ws.title, plans[0]["header_row"]))
        wb.save(str(target))
        logger.info("built %s from the customer's template (%s)", target.name, ", ".join(written))
        return target

    wb = xl.Workbook()
    first = True
    written = []
    for plan in live:
        title = (plan["sheet"] or "Sheet1")[:31]
        ws = wb.active if first else wb.create_sheet(title)
        if first:
            ws.title = title
            first = False
        header_row = plan["header_row"]
        for c, col in enumerate(plan["columns"], start=1):
            _write(ws, header_row, c, col.get("header") or col.get("field") or "")
        data = _rows_for_plan(plan, values, rows)
        for r, line in enumerate(data, start=header_row + 1):
            for c, cell_value in enumerate(line, start=1):
                _write(ws, r, c, cell_value)
        written.append(f"{title}:{len(data)}")
    wb.save(str(target))
    logger.info("built %s as a new workbook (%s)", target.name, ", ".join(written))
    return target


def describe(config: dict | None) -> str:
    """One line for the UI and the run log, so what will be produced is never a mystery."""
    if not config:
        return "no Excel configuration"
    plans = sheet_plans(config)
    src = "the customer's own template" if config.get("source") == "template" else "a new workbook"
    parts = []
    for p in plans:
        mapped = [c for c in p["columns"]
                  if (c.get("field") or "").strip() or _literals(c) is not None]
        if mapped:
            parts.append(f"{p['sheet'] or 'Sheet1'} ({len(mapped)} col, {p['scope']})")
    return f"{src}: " + (", ".join(parts) if parts else "nothing mapped")
