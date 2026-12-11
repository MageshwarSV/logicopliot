"""The same invoice arriving twice, once on its own and once inside a document pack.

A forwarder's mail often carries both: CI_226931.pdf on its own, and a "PEN - ORIGINAL 3 (FOR
SHIPPER)" pack whose three pages are those same three invoices printed one after another. The
pack is classified Invoice too, and lands in the SAME invoice slot as the single-page copy -
measured on production, all 16 such pairs share a slot, none creates a separate invoice.

Read as ONE invoice, the pack takes its header from page 1 and its line items from every page,
so it ends up claiming to be invoice 226931 while carrying the goods of 226931, 226942 and
228354 together. The line-up that feeds the ERP keys a line on (invoice, row number), so the
pack's rows 2 and 3 become extra lines on invoice 226931 - which is how MAA/AI/37625/26-27
reached the ERP with 3 products against an invoice that has 1 (reported by the customer,
11 Dec 2026), and MAA/AI/37626/26-27 with 7 against 1.

The document says so itself. Nothing here looks at file names, page counts or document types:

    CI_226931.pdf   lines 14,380.80   its own printed total 14,380.80   = 100%
    the pack        lines 46,288.20   its own printed total 14,380.80   = 322%

So where two documents in one invoice slot claim the SAME invoice number, the one whose lines
add up to its own printed total is the invoice, and a sibling that does not add up is a copy
carrying other invoices' goods - its rows are left out of the line-up. Nothing is deleted and
no document leaves the screen: the operator still sees the pack, and only the ERP's view of
which rows belong to this invoice changes.

Deliberately does nothing unless EXACTLY ONE sibling adds up. Two that both add up are the
same invoice read twice (8 jobs on production) - either is right and the line-up collapses
them anyway. None that adds up is a job this rule cannot judge - an invoice whose rows were
read short looks exactly like a copy by this test, so it is left alone.
"""
from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

#: What a document calls its own invoice number.
INVOICE_NO_LABELS = ("Invoice No", "invoice_number", "Invoice Number", "invoice_no")

#: How far the lines may sit from the printed total and still "add up". The same band the
#: invoice-total check uses either side of exact.
ADDS_UP_LOW = 0.97
ADDS_UP_HIGH = 1.03


def _num(text) -> float:
    try:
        return float(str(text).replace(",", "").strip())
    except (TypeError, ValueError):
        return 0.0


def _pick(values: dict, wanted: tuple[str, ...]) -> str:
    lowered = {str(k).strip().lower(): v for k, v in values.items()}
    for label in wanted:
        got = lowered.get(label.strip().lower())
        if str(got or "").strip():
            return str(got)
    return ""


def adds_up(line_total: float, printed_total: float) -> bool:
    """Do this document's own lines come to its own printed total?"""
    if printed_total <= 0 or line_total <= 0:
        return False
    return ADDS_UP_LOW <= line_total / printed_total <= ADDS_UP_HIGH


def over_counts(line_total: float, printed_total: float) -> bool:
    """Does this document carry MORE value in lines than it prints for itself?

    Over-counting is the whole signature of a pack read as one invoice, and the test is
    deliberately this and not "fails to add up". Two real documents on production fail to add
    up for innocent reasons and must be left alone:

      - JOB-347D7E's second copy of 72G0086467.pdf prints no total of its own and carries the
        RETURNABLE PACKAGING rows - 26 and 4 crates. Judged on "does not add up" it looked
        exactly like a pack, and leaving it out would have taken the crates off the job;
      - an invoice whose rows were read SHORT (the Allison invoices sat at 64% for weeks)
        fails the same test while being the only real invoice there is.

    Neither over-counts. A document that prints 14,380.80 and lines up 46,288.20 can only be
    carrying goods that are not its own.
    """
    if printed_total <= 0 or line_total <= 0:
        return False
    return line_total / printed_total > ADDS_UP_HIGH


def copies_to_leave_out(documents: list[dict]) -> set:
    """The job_document_ids whose rows are a copy of another document's invoice.

    `documents` is one dict per document on the job:
        {"id": ..., "doctype": ..., "set_index": 1, "singles": {label: value},
         "rows": [{label: value}, ...]}

    `doctype` matters as much as the invoice number. A PACKING LIST carries its invoice's
    number too, and prints no amounts, so judged against an invoice it would never "add up"
    and its rows would be left out - and the line-up needs them, because a field the packing
    list carries and the invoice does not is matched onto the same lines. Measured on
    production: comparing on the invoice number alone pulled in 393 jobs, nearly all of them
    an invoice beside its own packing list. Only two documents of the SAME type are ever
    compared, so an invoice is only ever weighed against another invoice.
    """
    from app.core.extraction import ROW_AMOUNT_LABELS, ROW_TOTAL_LABELS

    groups: dict[tuple, list[dict]] = {}
    for doc in documents:
        invoice_no = _pick(doc.get("singles") or {}, INVOICE_NO_LABELS).strip()
        doctype = str(doc.get("doctype") or "").strip()
        if not invoice_no or not doctype:
            continue
        key = (doc.get("set_index") or 1, doctype.casefold(), invoice_no.casefold())
        groups.setdefault(key, []).append(doc)

    leave_out: set = set()
    for (set_index, _doctype, invoice_no), docs in groups.items():
        if len(docs) < 2:
            continue
        judged = []
        for doc in docs:
            printed = _num(_pick(doc.get("singles") or {}, ROW_TOTAL_LABELS))
            lines = sum(_num(_pick(r, ROW_AMOUNT_LABELS)) for r in (doc.get("rows") or []))
            judged.append((doc, lines, printed, adds_up(lines, printed)))
        right = [j for j in judged if j[3]]
        if len(right) != 1:
            continue                      # cannot judge - leave the job exactly as it is
        for doc, lines, printed, ok in judged:
            if ok or not over_counts(lines, printed):
                continue
            leave_out.add(doc["id"])
            logger.warning(
                "invoice %s on set %s: %s carries %d line(s) worth %.2f against the %.2f it "
                "prints for itself (%.0f%%) - a copy holding other invoices' goods, its rows "
                "are left out", invoice_no, set_index, doc.get("name") or doc["id"],
                len(doc.get("rows") or []), lines, printed,
                (lines / printed * 100) if printed else 0)
    return leave_out
