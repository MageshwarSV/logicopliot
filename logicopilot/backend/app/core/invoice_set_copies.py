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

A SUMMARY SHEET is the other numberless "invoice" (JOB-2A05EA, 29 Dec 2026): the shipper's workbook had a sheet
adding up seven of the job's invoices by HTS code - 6 lines, 670,000 pieces, 47,081.90 USD - and it was read as
invoice 20, so the whole entry was held. It is left out when the money AND the pieces of its lines are, to the
cent and to the piece, the sum of exactly one run of two or more numbered sets standing next to each other. Only
neighbouring sets are added up: trying every combination of 19 invoices would find a sum by chance.

A RUPEE COPY has a number, and is still not a second invoice: Indian exporters send the GST tax invoice, in rupees,
with the export invoice, in the buyer's currency. JOB-1E319A (31 Dec 2026, Dr. Reddy's) had two invoices and went to
the ERP as four; MTAR's rupee copies were on five jobs from 23 to 31 Dec, HYD/SE/1781 entered with both. It is left
out when exactly one invoice in another currency has the same date and the same number of pieces, and the rupee
total is that invoice's total at an exchange rate. A rupee invoice for other goods (JOB-3DB50C) matches nothing, and
the next number of the same series is another invoice whatever it costs (EXEOU/26-27/0648 and 0649, JOB-55FB42).

Only the ERP line-up leaves the copy out (jobs.entry_values_and_rows); the job screen still shows it.
"""
from __future__ import annotations

import re

from app.core.invoice_copies import INVOICE_NO_LABELS

_NOT_MONEY = ("qty", "quantity", "weight", "wt", "unit", "pkg", "package", "price", "rate", "percent", "%",
              "count", "no", "number", "date", "currency", "code")
_LINE_QUANTITY = {"item quantity", "item qty", "quantity", "qty"}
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
        s = out.setdefault(k, {"number": "", "currency": "", "date": "", "money": {}, "lines": {}, "pieces": {}})
        v = (fv.value or "").strip()
        if not v:
            continue
        label = _norm(fv.label_name)
        if fv.row_index is None:
            if label in inv_labels:
                s["number"] = s["number"] or v
            elif label == "invoice date":
                s["date"] = s["date"] or v.upper()
            elif "currency" in label:
                s["currency"] = s["currency"] or v.upper()[:3]
            elif _is_money(fv.label_name) and _cents(v) is not None:
                s["money"].setdefault(label, _cents(v))
        elif _is_money(fv.label_name) and _cents(v) is not None:
            s["lines"].setdefault(fv.row_index, _cents(v))
        elif label in _LINE_QUANTITY and _cents(v) is not None:
            s["pieces"].setdefault(fv.row_index, _cents(v))
    return out


def _same(a: dict, b: dict) -> bool:
    if not a["lines"] or len(a["lines"]) != len(b["lines"]):
        return False
    if sorted(a["lines"].values()) != sorted(b["lines"].values()):
        return False
    if a["currency"] and b["currency"] and a["currency"] != b["currency"]:
        return False
    return all(a["money"][k] == b["money"][k] for k in a["money"].keys() & b["money"].keys())


def _added_up(s: dict, numbered: dict[int, dict]) -> list[int]:
    """The run of neighbouring numbered sets whose lines this numberless set adds up, or []."""
    money, pieces = sum(s["lines"].values()), sum(s["pieces"].values())
    if len(s["lines"]) < 2 or s["lines"].keys() != s["pieces"].keys() or money <= 0 or pieces <= 0:
        return []
    order = sorted(numbered)
    hits = []
    for i in range(len(order)):
        m = p = 0
        for j in range(i, len(order)):
            one = numbered[order[j]]
            if not one["lines"] or one["lines"].keys() != one["pieces"].keys() or (
                    s["currency"] and one["currency"] and s["currency"] != one["currency"]):
                break
            m += sum(one["lines"].values())
            p += sum(one["pieces"].values())
            if j > i and m == money and p == pieces:
                hits.append(order[i:j + 1])
    return hits[0] if len(hits) == 1 else []


#: Rupees for one unit of the currency - wide on purpose: it only has to tell an exchange rate from another price.
_RATE = {"USD": (60, 140), "EUR": (70, 160), "GBP": (80, 180), "CHF": (70, 180)}
_ANY_RATE = (0.2, 400)


def _worth(s: dict) -> int:
    return max(s["money"].values(), default=0) or sum(s["lines"].values())


def _next_in_series(a: str, b: str) -> bool:
    """0648 and 0649 behind the same letters: two invoices. EXE0U/.../0623 and EXOU/.../0623: one, misread."""
    from app.core.invoice_number_check import distance, norm

    last = [(re.findall(r"\d+", x) or [""])[-1] for x in (a, b)]      # EXE00/26-27/0627 is 0627 too
    return last[0] != last[1] and distance(norm(a), norm(b)) <= 3


def _rupee_copy(s: dict, other: dict) -> bool:
    """Is `s`, an invoice in rupees, the GST tax invoice of `other`, the one in the buyer's currency?"""
    if s["currency"] != "INR" or other["currency"] in ("", "INR") or not s["number"] or not other["number"]:
        return False
    if s["date"] and other["date"] and s["date"] != other["date"]:
        return False
    if _next_in_series(s["number"], other["number"]):
        return False
    pieces = sum(s["pieces"].values())          # one line per product here, one per batch there
    if pieces <= 0 or pieces != sum(other["pieces"].values()) or _worth(other) <= 0:
        return False
    low, high = _RATE.get(other["currency"], _ANY_RATE)
    return low <= _worth(s) / _worth(other) <= high


def copy_sets(job_fvs: list, invoice_sets: set) -> dict[int, int]:
    """{copy set: the numbered set it copies - the first one, for a summary of several}.
    `invoice_sets` = the sets an invoice document is in."""
    sums = _summaries(job_fvs, invoice_sets)
    numbered = {k: s for k, s in sums.items() if s["number"]}
    out: dict[int, int] = {}
    for k, s in sums.items():
        if s["number"]:
            continue
        hits = [n for n, ns in numbered.items() if _same(s, ns)]
        if len(hits) == 1:
            out[k] = hits[0]
        elif not hits:
            run = _added_up(s, numbered)
            if run:
                out[k] = run[0]
    for k, s in numbered.items():
        hits = [n for n, other in numbered.items() if n != k and _rupee_copy(s, other)]
        if len(hits) == 1:
            out[k] = hits[0]
    return out
