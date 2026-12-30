"""Misc Charge Amount of a freight bill whose charges were added up wrongly (RD-0024, 30 Dec 2026).

A freight bill prints its charges one by one; the misc charge is their sum without the freight, and the AI does
that sum itself. On MAA/AI/39301 it wrote 70,490.40 for 33,772.00 + 46,718.40 = 80,490.40 - 10,000 INR short.

The misc charge is put right only when the bill's own typed figures prove it:
  * the amount read is neither printed nor the sum of printed amounts;
  * the freight read is printed, and a printed total less that freight is a sum of two or more other printed amounts;
  * that figure differs from the one read in ONE digit - a slip in adding, not another choice of charges;
  * only one figure fits.
Of 1,122 freight bills of 1 - 29 Dec 2026 this changes that one and no other. Scans have no text and are left alone.
"""
from __future__ import annotations

import re

NOTE = "the bill's own charges add up to {new}, was {old} - please check"
_FREIGHT, _MISC = "freight amount", "misc charge amount"
_AMOUNT = re.compile(r"(?<![\d.,])\d[\d,]*\.\d{2}(?![\d%])")
_MOST = 24                      # printed amounts looked at; a longer bill is left alone


def _cents(text) -> int | None:
    try:
        return round(float(str(text or "").replace(",", "").strip()) * 100)
    except ValueError:
        return None


def _sums(amounts: list[int], limit: int) -> dict[int, int]:
    """{sum: the most amounts it is made of}, up to `limit`."""
    out = {0: 0}
    for a in amounts:
        for s, n in list(out.items()):
            if s + a <= limit:
                out[s + a] = max(out.get(s + a, 0), n + 1)
    return out


def _one_digit_apart(a: int, b: int) -> bool:
    x, y = str(a), str(b)
    return len(x) == len(y) and sum(p != q for p, q in zip(x, y)) == 1


def right_sum(text: str, freight, misc) -> str | None:
    """The misc charge the bill's figures prove, or None when nothing is to be changed."""
    f, m = _cents(freight), _cents(misc)
    if not f or not m:
        return None
    printed = [c for c in dict.fromkeys(_cents(a) for a in _AMOUNT.findall(text or "")) if c]
    if f not in printed or m in printed or len(printed) > _MOST:
        return None
    others = [p for p in printed if p != f]
    if m in _sums([p for p in others if p < m], m):
        return None
    found = set()
    for total in others:
        rest = total - f
        if rest > 0 and _one_digit_apart(rest, m) and _sums([p for p in others if p != total and p < rest], rest).get(rest, 0) > 1:
            found.add(rest)
    return f"{found.pop() / 100:.2f}" if len(found) == 1 else None


def check(extracted: dict, text: str) -> dict[str, str]:
    """Puts the document's misc charge right in `extracted`; {label: remark} for what was changed."""
    by_name = {" ".join(str(k).replace("_", " ").split()).lower(): k for k in extracted}
    freight, misc = by_name.get(_FREIGHT), by_name.get(_MISC)
    if freight is None or misc is None:
        return {}
    old = extracted[misc]
    new = right_sum(text, extracted[freight], old)
    if new is None:
        return {}
    extracted[misc] = new
    return {misc: NOTE.format(new=new, old=old)}
