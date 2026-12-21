---
title: Scheme Code 21 (EOU / EPZ / SEZ / EHTP / STP) - the unit's IE code on Annexure C1
category: business-logic
module: eou-scheme-21
owner: Ashraf
status: ready
summary: An export from a 100% EOU or an EPZ / SEZ / EHTP / STP unit is filed under Exim Scheme Code 21. The unit's IE code and branch serial are shown on the product line for the operator to check; they are NOT sent on the ANNEXURE_C1 sheet, which is the physical-examination annexure and makes the ERP demand eleven more columns.
---
# Scheme Code 21 (EOU / EPZ / SEZ / EHTP / STP) - the unit's IE code on Annexure C1

## What scheme 21 is
A 100% Export Oriented Unit - or a unit in an EPZ, SEZ, EHTP or STP - exports under **Exim
Scheme Code 21**. The shipping bill's **Annexure C1** declares which unit shipped the goods:
its IE code and the serial number of the branch it shipped from.

On `MAA/SE/04282/26-27` the checklist reads `EOU IEC 3803000254` / `Branch Sno 2`, and the
exporter block on the same page reads IE code `3803000254`, `Branch Ser #2`. They are the same
thing: **on almost every 21 shipment the EOU IS the exporter on the invoice.**

## What a 21 job shows

**EOU IEC No** and **Branch Sno** appear on the product card, under Scheme Code, only on a 21
line. They are there for the operator to see and check what the filing carries.

**They are deliberately NOT sent on the ERP sheet.** The workbook's only columns for them are
`ANNEXURE_C1` A and B, and that sheet is the EOU **physical examination** annexure. Writing a
row with just those two switches the section on, and SOFTLINK then demands its other eleven
columns - `Examination_Date`, `Examining_Officer` and its designation, `Supervising_Officer`
and its designation, `Commissionerate`, `Division`, `Range`,
`Verified_by_Examining_Officer`, `Is_Sample_Forwarded`, `Seal_No` - none of which exists when
the bill is filed. It was mapped on 21 Dec 2026 and taken back out the same week after
operators hit exactly that: ten extra questions on the Excel route, none when they typed the
two values on the ERP screen.

It is not needed. `MAA/SE/04282/26-27` was filed on 19 Dec, two days before the sheet was ever
mapped, and its ERP checklist carries `EOU IEC 3803000254 / Branch Sno 2` with no Annexure C1
section at all. None of the 56 ERP checklists held mentions an annexure, an examining officer
or a commissionerate - 4S do not file one.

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
- **Still open: how the EOU IEC reaches the ERP.** Today the operator has it on the ERP screen
  (or the ERP holds it against the exporter). Cargora shows the two values but sends neither.
  If they should be sent, the route is a step on the ERP script against the General tab, not
  the Annexure C1 sheet.
- Scheme 21 **with drawback is 49, not 21** - the reader knows, but Annexure C1 would then not
  be written. If 4S files 49 jobs this needs widening.
