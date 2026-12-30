"""Values Cargora never sends to an ERP, for any customer - whatever a template's settings say.

The exchange rate is the ERP's own: its automation takes the day's customs rate. Cargora must
never put one in. Production, Dec 2026: 4S's Air and Sea Import templates had a fixed "Exchange
Rate" field (97.200000) and a fixed EXCHANGE_RATE sheet in the ERP Excel ("INR 1.000000",
"USD [[Exchange Rate]]") - about 1,100 jobs went to the ERP carrying a rate typed in weeks
earlier, labelled USD whatever the invoice currency.

Applied in the two places every value bound for an ERP passes:
  * excel_entry.sheet_plans - every ERP Excel layout: a sheet that is an exchange-rate sheet
    gets no rows (its headers stay, so the workbook shape the ERP expects is unchanged); a
    column that is an exchange rate is written empty.
  * jobs.entry_values_and_rows - the values an ERP robot types field by field and the Excel
    reads: any field that is an exchange rate is left out.

Nor another shipment's e-Sanchit papers. 4S's export workbook came with four sample rows on its
E-SANCHIT sheet (one exporter's document numbers, buyer and invoice number); no template maps that
sheet, so every export's Excel carried them (found 30 Dec 2026). When no column of it is mapped, the
sheet keeps its headers and loses its rows; a layout that does fill it is written as usual.
"""
from __future__ import annotations

import re

# "Exchange Rate", EXCHANGE_RATE, EXCH_RATE, EX RATE, XCHG RATE, "Rate of Exchange", ROE.
_EXCHANGE_RATE = re.compile(
    r"(?<![a-z])(?:exchange|exch|ex|xchg)[\s_.\-]*rate|rate[\s_.\-]*of[\s_.\-]*exchange|(?<![a-z])roe(?![a-z])",
    re.IGNORECASE,
)


# "E-SANCHIT", eSanchit, E_SANCHIT_DOCS; the import workbook calls the same sheet SUPPORTING_DOCS.
_UPLOADED_PAPERS = re.compile(r"sanchit|supporting[\s_.\-]*doc", re.IGNORECASE)


def is_uploaded_papers_sheet(name: object) -> bool:
    return bool(name) and bool(_UPLOADED_PAPERS.search(str(name)))


def is_exchange_rate(name: object) -> bool:
    return bool(name) and bool(_EXCHANGE_RATE.search(str(name)))


def _column_is_rate(col: dict) -> bool:
    # The one way through: an ERP whose upload refuses an empty rate (eRoyal Impex's Job Bulk Excel
    # Upload, INVOICE_EXRATE - 20 Dec 2026, 5WAY). The layout column says so itself, and its value is
    # set in the layout (a strict currency -> rate map), never typed on a job and never a field
    # called "exchange rate". Every other column and every other customer stays blank.
    if col.get("erp_needs_rate") is True and not any(
            is_exchange_rate(t) for t in [col.get("field")] + list(col.get("fallback_fields") or []) if isinstance(t, str)):
        return False
    if is_exchange_rate(col.get("header")) or is_exchange_rate(col.get("field")):
        return True
    # a literal like "[[Exchange Rate]]" in a value / values list
    texts = [col.get("value")] + list(col.get("values") or []) + list(col.get("fallback_fields") or [])
    return any(is_exchange_rate(t) for t in texts if isinstance(t, str))


def blank_column(col: dict) -> dict:
    """The same column (letter, header) with nothing to write into it."""
    keep = {k: col[k] for k in ("column", "header") if k in col}
    keep["value"] = ""
    return keep


def clean_plan(plan: dict) -> dict:
    """A sheet plan with every exchange rate taken out. An exchange-rate sheet keeps its
    columns' headers but is written with no rows."""
    cols = plan.get("columns") or []
    if is_exchange_rate(plan.get("sheet")):
        return {**plan, "columns": [blank_column(c) for c in cols if isinstance(c, dict)], "no_rows": True}
    if any(isinstance(c, dict) and _column_is_rate(c) for c in cols):
        plan = {**plan, "columns": [blank_column(c) if isinstance(c, dict) and _column_is_rate(c) else c
                                    for c in cols]}
    return plan


def strip_values(values: dict, rows: dict) -> None:
    """Drop every exchange-rate field from the values bound for the ERP (in place)."""
    for key in [k for k in values if is_exchange_rate(k)]:
        values.pop(key, None)
    for key in [k for k in rows if is_exchange_rate(k)]:
        rows.pop(key, None)
    for key, val in rows.items():
        if isinstance(val, dict):
            for k in [k for k in val if is_exchange_rate(k)]:
                val.pop(k, None)
        elif isinstance(val, list):
            for item in val:
                if isinstance(item, dict):
                    for k in [k for k in item if is_exchange_rate(k)]:
                        item.pop(k, None)
