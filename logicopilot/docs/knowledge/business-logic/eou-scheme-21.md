---
title: Scheme Code 21 (EOU / EPZ / SEZ / EHTP / STP) - the unit's IE code on Annexure C1
category: business-logic
module: eou-scheme-21
owner: Ashraf
status: ready
summary: An export from a 100% EOU or an EPZ / SEZ / EHTP / STP unit is filed under Exim Scheme Code 21 and has to declare the unit itself. Two cells of the ERP's ANNEXURE_C1 sheet carry it - the unit's IE code and its branch serial - and that sheet is written on a 21 job and on no other.
---
# Scheme Code 21 (EOU / EPZ / SEZ / EHTP / STP) - the unit's IE code on Annexure C1

## What scheme 21 is
A 100% Export Oriented Unit - or a unit in an EPZ, SEZ, EHTP or STP - exports under **Exim
Scheme Code 21**. The shipping bill's **Annexure C1** declares which unit shipped the goods:
its IE code and the serial number of the branch it shipped from.

On `MAA/SE/04282/26-27` the checklist reads `EOU IEC 3803000254` / `Branch Sno 2`, and the
exporter block on the same page reads IE code `3803000254`, `Branch Ser #2`. They are the same
thing: **on almost every 21 shipment the EOU IS the exporter on the invoice.**

## What a 21 job fills that no other job does

| ANNEXURE_C1 column | Holds | Source |
|---|---|---|
| `IEC_of_EOU` (A) | the unit's IE code, e.g. `3803000254` | field **EOU IEC No**, falling back to `ie code no` |
| `BranchSrNo` (B) | its branch serial, e.g. `2` | field **Branch Sno**, falling back to `ERP Importer Address / Branch Code` |

**The whole sheet is written only on a 21 job.** `rows_only_if` on the sheet means a 19, 99 or
00 job produces no ANNEXURE_C1 row at all and that tab is left exactly as the customer's
workbook has it - which is how every job has always gone out.

## How it is put together
All of it is template configuration. Nothing in the engine changed: `rows_only_if`,
`fallback_fields` and per-line `show_if` fields already existed.

- **EOU IEC No** and **Branch Sno** are product-line fields on the INVOICE with
  `show_if {"field": "Scheme Code", "in": ["21"]}`, in the product card's **Scheme Details**
  group under Scheme Code - the same shape as the scheme 99 fields.
- Each column reads its own field **first** and falls back to the exporter's existing value, so
  an ordinary 21 job needs no typing at all: the IE code and branch the job already carries are
  what go out. The box exists for the rare shipment where the EOU is not the invoice's exporter.
- The sheet is `scope: "job"` with `rows_only_if {"field": "Scheme Code", "in": ["21"]}`.
- The **Scheme Code** reader already said `EOU / SEZ / EHTP / STP unit -> 21` and reads 21
  correctly on real jobs; this only adds `EPZ` and the `100% EOU` wording exporters put in
  their own company name.

## Setting it up on a template
`logicopilot/deploy/oneoff/eou_scheme_21.py` - dry run unless `--apply`, says exactly what it
changes, safe to run twice, has an `--undo`. Run it **per server**.

## Where it can still go wrong
- **ANNEXURE_C1 has eleven more columns** (`Examination_Date`, `Examining_Officer`,
  `Commissionerate`, `Range`, `Seal_No` ...) and none of them is filled. Whether SOFTLINK
  accepts a row carrying only A and B is unconfirmed - no 21 job has been imported through
  Cargora yet.
- **The sheet takes the FIRST product line's answer**, like GENERAL: it is a one-row sheet fed
  by per-line fields. A job whose line 1 is not on 21 writes no row even if line 2 is.
- Scheme 21 **with drawback is 49, not 21** - the reader knows, but Annexure C1 would then not
  be written. If 4S files 49 jobs this needs widening.
