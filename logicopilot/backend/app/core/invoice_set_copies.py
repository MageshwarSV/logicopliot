"""An invoice set with NO number that is the same invoice as a numbered set - a copy, not a second invoice.

JOB-EE281A (production, 19 Dec 2026): DHL's clearance pack carried the shipper's commercial invoice 627657
(2,700 EUR, one line) AND the Turkish e-Fatura for the same sale. The e-Fatura's number did not read (a faint
Turkish scan; its own "Fatura No" is a different, government number anyway), so doc_sets.assign_sets gave it a
set of its own - as it must for an unread invoice on a multi-invoice job - and every "same invoice" check after
that keys on the invoice NUMBER. The job went to the ERP as two invoices, 5,400 EUR instead of 2,700. JOB-A921E9:
the same, a numberless re-read of invoice 1303's four lines.

The document's own figures say so. A numberless set is a copy of a numbered set when ALL of these hold:
  * both have product lines, the same number of them, with the same line amounts (to the cent);
  * every value/total/amount figure both sets read agrees (to the cent);
  * the currency agrees where both read one;
  * exactly ONE numbered set matches.
Part numbers, quantities and dates are NOT compared - on a poor scan they are what misreads (172398C -> 1723989,
300000 -> 30000, 15-12 -> 05-Dec) while the money matches. Two NUMBERED invoices are never judged here, even with
identical lines (JOB-A921E9's July invoices 1409606 RI / 5048963): that needs a person. No lines, no amounts, no
match or several matches = nothing is decided, the set stays an invoice as before.

Only the ERP line-up leaves the copy out (jobs.entry_values_and_rows); the job screen still shows it.
"""
from __future__ import annotations

import re

from app.core.invoice_copies import INVOICE_NO_LABELS

_NOT_MONEY = ("qty", "quantity", "weight", "wt", "unit", "pkg", "package", "price", "rate", "percent", "%",
              "count", "no", "number", "date", "currency", "code")
_MONEY = ("value", "amount", "total", "amt")


def _norm(label: str | None) -> str:
    return re.sub(r"[^a-z0-9%]+", " ", (label or "").lower()).strip()


def _is_money(label: str | None) -> bool:
    words = _norm(label).split()
    joined = " ".join(words)
    return any(m in joined for m in _MONEY) and not any(w in _NOT_MONEY or w.startswith("qty") for w in words)


def _cents(text) -> int | None:
    s = re.sub(r"[^\d.,\-]", "", str(text or ""))
    if not s or not re.search(r"\d", s):
        return None
    if "," in s and "." in s:
        s = s.replace(",", "") if s.rfind(".") > s.rfind(",") else s.replace(".", "").replace(",", ".")
    elif "," in s:
        head, _, tail = s.rpartition(",")
        s = f"{head.replace(',', '')}.{tail}" if len(tail) in (1, 2) else s.replace(",", "")
    try:
        return round(float(s) * 100)
    except ValueError:
        return None


def _summaries(job_fvs: list, invoice_sets: set) -> dict[int, dict]:
    out: dict[int, dict] = {}
    inv_labels = {_norm(x) for x in INVOICE_NO_LABELS}
    for fv in job_fvs:
        k = fv.set_index
        if not k or k not in invoice_sets:
            continue
        s = out.setdefault(k, {"number": "", "currency": "", "money": {}, "lines": {}})
        v = (fv.value or "").strip()
        if not v:
            continue
        label = _norm(fv.label_name)
        if fv.row_index is None:
            if label in inv_labels:
                s["number"] = s["number"] or v
            elif "currency" in label:
                s["currency"] = s["currency"] or v.upper()[:3]
            elif _is_money(fv.label_name) and _cents(v) is not None:
                s["money"].setdefault(label, _cents(v))
        elif _is_money(fv.label_name) and _cents(v) is not None:
            s["lines"].setdefault(fv.row_index, _cents(v))
    return out


def _same(a: dict, b: dict) -> bool:
    if not a["lines"] or len(a["lines"]) != len(b["lines"]):
        return False
    if sorted(a["lines"].values()) != sorted(b["lines"].values()):
        return False
    if a["currency"] and b["currency"] and a["currency"] != b["currency"]:
        return False
    return all(a["money"][k] == b["money"][k] for k in a["money"].keys() & b["money"].keys())


def copy_sets(job_fvs: list, invoice_sets: set) -> dict[int, int]:
    """{numberless copy set: the numbered set it copies}. `invoice_sets` = the sets an invoice document is in."""
    sums = _summaries(job_fvs, invoice_sets)
    numbered = {k: s for k, s in sums.items() if s["number"]}
    out: dict[int, int] = {}
    for k, s in sums.items():
        if s["number"]:
            continue
        hits = [n for n, ns in numbered.items() if _same(s, ns)]
        if len(hits) == 1:
            out[k] = hits[0]
    return out
