---
title: Scheme Code 99 (NFEI) - the RBI waiver and its Marks & Nos declaration
category: business-logic
module: nfei-scheme-99
owner: Ashraf
status: ready
summary: An export that earns no foreign exchange is filed under Exim Scheme Code 99. Four cells of the ERP's GENERAL sheet belong to that shipment alone - the GR waived flag, the EDF / RBI waiver reference, its date, and a Marks & Nos declaration that replaces the usual RODTEP wording.
---
# Scheme Code 99 (NFEI) - the RBI waiver and its Marks & Nos declaration

## What NFEI is
Most exports are paid for. Some are not: a free replacement, goods going out for testing and
coming back, a warranty return. Customs calls that **NFEI - No Foreign Exchange Involved**, and
the shipping bill is filed under **Exim Scheme Code 99**.

Because no money comes back, the bank's Export Declaration Form is **waived**. The exporter's
bank (or the RBI) issues a waiver, and its reference - `EDF/41138/2026/T dt.19-Sep-2026` - has to
reach the shipping bill. The shipping bill prints it at *4. RBI WAIVER NO.& DT*, straight under
the AD Code.

## What a 99 job fills that no other job does

| GENERAL column | Holds | Source |
|---|---|---|
| `IsGRWaived` (K) | `YES` when the GR / EDF is waived, `NO` when it is not | field **GR Waived** |
| `GR_RBIWaiver_No` (L) | the waiver reference, e.g. `EDF/41138/2026/T` | field **RBI Waiver No** |
| `GR_RBIWaiver_date` (M) | its date, e.g. `19-Sep-2026` | field **RBI Waiver Date** |
| `Marks_&_No.` (AQ) | the NFEI declaration, **instead of** the RODTEP wording | field **Marks and Numbers** |

The declaration written on a 99 job is:

> NO FOREIGN EXCHANGE INVOLVED IN THE TRANSACTION AND VALUE DECLARED FOR CUSTOMS PURPOSE ONLY

The **product line is untouched**. NFEI Category already writes `FTS` only on a line whose
Scheme Code is 99 (`only_if`), and every other item column keeps doing exactly what it did.

## How it is put together
All of it is template configuration, not code for one customer:

- **GR Waived**, **RBI Waiver No** and **RBI Waiver Date** are PRODUCT-LINE fields on the
  INVOICE, built exactly like the DEEC fields for Scheme Code 03: the same box as Scheme Code,
  `show_if {"field": "Scheme Code", "in": ["99"]}`, and placed in the product card's own
  **Scheme Details** group straight under Scheme Code. Read by the AI, editable by the operator.
- **GR Waived** is a `YES` / `NO` choice, pre-set to `YES` the moment a line goes to 99
  (`default_by` on its column) and `NO` otherwise; the operator can still change it. It is not a
  tick-box: the job screen has no checkbox control, and `JobRunPage.tsx` is owned by Mageshwar
  (team rule 3), so a real tick-box needs his agreement first.
- No document that reaches Cargora today prints a waiver reference, so the AI usually finds
  nothing and the operator types it. The instruction on each field is written to return nothing
  rather than reach for the AD Code, the IE Code or the LUT number, which look similar and are
  not the waiver.
- GENERAL **K**, **L** and **M** are mapped to those three fields with `only_if {"field":
  "Scheme Code", "in": ["99"]}`, so a non-99 job leaves all three cells empty whatever the
  fields happen to hold - an ordinary 19 export produces exactly the sheet it always did.
- GENERAL is a **one-row sheet** and these are per-line fields, so it takes the **first product
  line's** answer. An operator who fills the waiver on line 3 and not line 1 sends a blank.
- **When no waiver is printed, the boxes take the invoice's own number and date** (`fill_from`
  on L and M - see ERP Excel building). That is what 4S file there, and almost no exporter
  prints a waiver. It fills the BOX, not just the cell, so the screen stops reading "not found"
  and shows what the sheet will send. A document that does print a waiver always wins, and an
  operator's own entry is never replaced.
- GENERAL **AQ** keeps its `default_by`, now as a **chain of two rules** (see ERP Excel
  building): Scheme Code 99 first, then the LUT / IGST rule that has always decided it.

      [{"field": "Scheme Code", "in": ["99"], "then": "<the NFEI declaration>", "else": ""},
       {"field": "LUT / IGST", "in": ["IGST"], "then": "<RODTEP>SUPPLY MEANT FOR EXPORT WITH
        PAYMENT OF IGST", "else": "<RODTEP>"}]

- **Marks and Numbers** is shown on a 99 job as well as a 19 one (`show_if` `["19", "99"]`).
- The **Scheme Code** reader is told every way an invoice says NFEI - `NFEI`, `N.F.E.I.`, `NEFI`
  (a common misspelling, and the one in 4S's own file names), `99 (NFEI)`, `99-NFEI`, `No Foreign
  Exchange Involved`, the full `NO FOREIGN EXCHANGE INVOLVED IN THE TRANSACTION AND VALUE
  DECLARED FOR CUSTOMS PURPOSE ONLY`, and an EDF / GR / RBI waiver reference printed on the page.
  Only when one of those is actually PRINTED: never because the goods look free of charge, a
  sample or a replacement, and never over a drawback / RoDTEP / licence claim the document does
  make. That guard matters - Scheme Code also drives DEEC, DBK, NFEI Category and Marks & Nos,
  so a wrong 99 is a wrong filing on an ordinary export.
- A value saved as `99`, `99-NFEI`, `99:99-NFEI` or `99 (NFEI)` is the same scheme everywhere
  it is read: `only_if` matches it the way `show_if` always has.

Marks & Nos is one text for the whole job while Scheme Code belongs to a line, so a job with
**any** line on scheme 99 gets the NFEI declaration - the same "any line decides a job-level
field" rule `show_if` has always used.

## Setting it up on a template
`logicopilot/deploy/oneoff/nfei_scheme_99.py` writes all of the above onto a named template.
It is a dry run unless `--apply` is given, says exactly what it changes, is safe to run twice,
and has an `--undo`. Run it **per server** - these rows carry ids that mean nothing on another
box.

## Where it can still go wrong
- **The ERP takes `Y` / `N` and `01`-`08`, not `YES` / `NO` and `FTS`** (first refused on JOB-3610F2,
  28 Dec 2026). The job boxes keep YES / NO and FTS; the Excel columns translate them (`value_map`).
  The customs codes (ICES message format): 01 Free Trade Sample, 02 Diplomatic Goods, 03 Warranty
  Replacement, 04 Currency Chest, 05 Tourist Goods, 06 Defence Goods, 07 Gift Parcel, 08 Others. Cargora
  always sends 01. Set per template and server: `deploy/oneoff/sea_export_fails_28dec.py`.
- **A waiver reference is almost never printed.** 574 pages of real export documents on
  production, zero hits. The AI reads one correctly when it IS there (proved on the model
  production uses, against a real NFEI checklist: scheme 99, `EDF/41138/2026/T`, `19-Sep-2026`,
  all correct). When it is not, `fill_from` puts the invoice's number and date in instead, which
  means **an invoice number is being declared in a waiver-number cell**. That is 4S's own filing
  practice, not something Cargora decided.
- **Reward Item stays `Y` on a 99 line.** The ITEMS column writes a flat `Y`; it carries no
  `default_by`, so nothing makes it `N`. A real NFEI checklist from the ERP shows `Reward Item:
  No`. Left alone on purpose - the item line was out of scope - but worth settling with 4S.
- The waiver fields are **asked for but not mandatory**: a 99 job can still be submitted with
  them empty, which is what a shipment with no waiver on hand needs.
