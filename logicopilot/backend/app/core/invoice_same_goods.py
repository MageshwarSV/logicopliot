"""Two NUMBERED invoices of one job that bill the same goods - held before the ERP, a person decides.

invoice_set_copies leaves out a copy that has no number of its own and never judges two numbered invoices:
identical lines alone say nothing. On production (25 Nov - 28 Dec 2026) 544 pairs of invoices in one job carried
the same part, pieces and money, nearly all of them real - Avnet or Microchip billing the same reel on
consecutive invoices. Two things tell the others apart, and both were wrong every time the ERP's final entry
could be compared:

  another SELLER      MAA/AI/39259: 3,285 x CIS1-29-102889-01 for 85,212.90 USD, billed by Tyco Electronics
                      Middle East (3640028658) and again by Tyco Zhuhai, which made it (3670037101). Both went in,
                      170,425.80 USD; 4S took the second one out.
  the SAME number     one invoice printed several times and its number read differently on each copy:
  misread             MAA/AI/38299 BAH202600000081 / BAH2026000000081 (4S took one out), MAA/AI/39646 four pages of
                      one invoice as REL14122026FXINCH, REL14122026FXTNCH, REL14122026XINCH and REI14122026FXINCH.
                      Same date, and the numbers differ by a lost character or by letters - never just by digits,
                      which is what the next invoice of a series looks like.

Which of the two belongs on the declaration is the importer's decision, so nothing is removed here:
auto_erp.maybe_auto_submit leaves the job in Ready for Review and says which invoices to look at. A person who
submits it as it is, submits it.
"""
from __future__ import annotations

import difflib
import re
from itertools import combinations

from app.core.invoice_number_check import MIN_LEN, distance, norm
from app.core.invoice_set_copies import _LINE_QUANTITY, _cents, _is_money, _norm
from app.core.returnable_defaults import consignee_match_key

_NUMBER = ("invoice no", "invoice number", "inv no")
_DATE = ("invoice date", "inv date")
_SELLER = ("shipper", "shipper name", "seller", "seller name", "supplier", "supplier name", "exporter",
           "exporter name")
_PART = re.compile(r"\b(part|material|item) (code|no|number)\b")
#: Two spellings of one company are at least this alike (Vishay Electronic / Elektronik GmbH: 0.91);
#: Tyco Electronics Middle East FZE / Tyco Electronics (Zhuhai) Ltd. are 0.64.
_SAME_NAME = 0.85


def _first(values: dict, labels: tuple) -> str:
    named = {_norm(k): str(v or "").strip() for k, v in (values or {}).items()}
    return next((named[k] for k in labels if named.get(k)), "")


def _lines(rows: dict) -> dict[str, list[tuple]]:
    """{invoice serial: [(its part codes, pieces, money)]} from the line-up the ERP is sent."""
    from app.core.excel_entry import LINE_SET_KEY, SET_VALUES_KEY

    serials = rows.get(LINE_SET_KEY) or []
    columns = {k: v for k, v in rows.items()
               if k not in (LINE_SET_KEY, SET_VALUES_KEY) and isinstance(v, list) and len(v) == len(serials)}
    parts = [v for k, v in columns.items() if _PART.search(_norm(k))]
    pieces = [v for k, v in columns.items() if _norm(k) in _LINE_QUANTITY]
    money = [v for k, v in columns.items() if _is_money(k)]
    out: dict[str, list[tuple]] = {}
    for i, serial in enumerate(serials):
        out.setdefault(str(serial), []).append((
            frozenset(norm(str(v[i] or "")) for v in parts) - {""},
            next((c for c in (_cents(v[i]) for v in pieces) if c), None),
            next((c for c in (_cents(v[i]) for v in money) if c), None)))
    return out


def _same_goods(a: list, b: list) -> bool:
    """The same lines: pieces and money to the cent, and a part code in common on each."""
    if not a or len(a) != len(b) or any(q is None or m is None for _p, q, m in a + b):
        return False
    left = list(b)
    for part, q, m in a:
        hit = next((x for x in left if x[1:] == (q, m) and part & x[0]), None)
        if hit is None:
            return False
        left.remove(hit)
    return True


def _other_seller(a: str, b: str) -> bool:
    ka, kb = consignee_match_key(a), consignee_match_key(b)
    return bool(ka and kb) and difflib.SequenceMatcher(None, ka, kb).ratio() < _SAME_NAME


def same_number_misread(a: str, b: str) -> bool:
    """One number read two ways: a character lost, or one or two LETTERS changed inside it. Two numbers of
    a series - other digits, or another ending (1234A / 1234B) - are not."""
    a, b = norm(a), norm(b)
    if a == b or min(len(a), len(b)) < MIN_LEN:
        return False
    if len(a) != len(b):
        return abs(len(a) - len(b)) == 1 and distance(a, b) <= 2 and a[:3] == b[:3] and a[-1] == b[-1]
    changed = [(i, x, y) for i, (x, y) in enumerate(zip(a, b)) if x != y]
    return len(changed) <= 2 and all(not (x.isdigit() and y.isdigit()) and i < len(a) - 1 for i, x, y in changed)


def same_goods_twice(rows: dict) -> list[str]:
    """One text per group of invoices in the ERP line-up that bill the same goods (see module doc)."""
    from app.core.excel_entry import SET_VALUES_KEY

    invoices = rows.get(SET_VALUES_KEY) or []
    if len(invoices) < 2:
        return []
    lines = _lines(rows)
    out: list[str] = []
    copies: list[list[str]] = []        # one invoice printed several times is one group, not many pairs
    for (i, a), (j, b) in combinations(enumerate(invoices, start=1), 2):
        na, nb = _first(a, _NUMBER), _first(b, _NUMBER)
        if not na or not nb or norm(na) == norm(nb):
            continue
        sa, sb = _first(a, _SELLER), _first(b, _SELLER)
        misread = same_number_misread(na, nb) and _first(a, _DATE) == _first(b, _DATE)
        if not (misread or _other_seller(sa, sb)):
            continue
        if not _same_goods(lines.get(str(i)) or [], lines.get(str(j)) or []):
            continue
        if not misread:
            out.append(f"{na} and {nb} (billed by {sa} and by {sb})")
            continue
        group = next((g for g in copies if na in g or nb in g), None)
        if group is None:
            copies.append([na, nb])
        else:
            group.extend(n for n in (na, nb) if n not in group)
    return [f"{', '.join(g[:-1])} and {g[-1]} (their numbers look like one number read differently)"
            for g in copies] + out
