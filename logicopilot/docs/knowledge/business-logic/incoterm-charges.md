---
title: Incoterm decides freight and miscellaneous charges (imports)
category: business-logic
module: incoterm-charges
owner: Ashraf Ali
status: ready
summary: On an import, the delivery term printed on the invoice decides whether freight and miscellaneous charges belong in the declaration. Charges the term does not allow are emptied after extraction.
---
# Incoterm decides freight and miscellaneous charges (imports)

## What it does
Freight and miscellaneous charges belong on an import **only when the invoice price leaves them
out**. The delivery term (incoterm) printed on the invoice is what says so. Before this rule,
whatever the freight certificate happened to show was carried into the declaration whether the
term allowed it or not, which overstates the assessable value.

After extraction finishes, the term is read and any charge the term does not allow is emptied.

## The rule

| Incoterm | Freight | Miscellaneous |
|---|---|---|
| EXW, FCA, FOB, FAS | taken | taken |
| CIF, CFR, CPT, CIP, DAP, DPU, DDP | not taken | not taken |
| anything else, or nothing printed | taken | taken |

CIF took the miscellaneous charge until 29 Dec 2026; 4S asked for none on CIF (RD-0016).

The last line is deliberate. An incoterm nobody has listed - a new one, or a term this template
has never seen - is treated like EXW/FOB, so the charges are read and shown rather than silently
dropped. **Deleting a number you can see is a smaller problem than one that was never read.**

## Why it does not use the Nature of Contract (TOI) field
TOI is the obvious place to look and it is the wrong one. TOI is a **mapped** value by design -
its own format prompt says so - because customs allows only three Natures of Contract. It
collapses eleven incoterms into three, and in doing so puts CIF and DAP in the same bucket:

- EXW, FCA, FAS, FOB -> FOB
- CFR, CPT -> C&F
- CIF, CIP, DAP, DPU, DDP -> CIF

So TOI cannot name the term. The raw term is read from the invoice's own text instead.

When the text does not settle it - several different terms printed, or none at all - the mapped
TOI answers; every term in its CIF bucket takes neither charge.

## A code is not always a delivery term
`DDP` and `CIF` also appear on invoices as brand names, part numbers and trade marks. A term
written next to a trade mark or brand label is ignored, so a product called "DDP" does not strip
a job's freight. Checked against live invoices before release: one such case in several thousand.

## Limits
- **Imports only** (Air Import and Sea Import). Exports are untouched.
- Only ever empties **what the documents read**. A value an operator typed by hand is never
  touched.
- The currency is cleared with its amount, so the pair ends in the same state as the many jobs
  that have no freight certificate at all.
- It runs **at the end of extraction**, because the charge comes off the freight certificate and
  the term off the invoice - different files, read at different moments.
- Re-running extraction re-applies it. It does not change jobs that are already finished.
