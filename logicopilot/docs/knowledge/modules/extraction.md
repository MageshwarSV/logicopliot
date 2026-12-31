---
title: AI extraction
category: modules
module: extraction
owner: Senthil
status: ready
summary: How the AI reads each document's fields and product lines, how computed fields follow, re-extraction, parallel extraction, operator corrections and the Document Processing page.
---
# AI extraction

## What it does
Once documents sit in their slots (see [classification](classification.md)), extraction reads
the template's **fields** out of each document:
- **header values** - BL number, invoice number, dates, weights, parties …;
- **product lines** - one row per item on an invoice or packing list.

Then **computed fields** are filled: fixed values, AI-calculated values, lookups (for example,
CTH from the customer's material master or the ICEGATE tariff) and combined fields (for example,
Combined Description). The operator then reviews everything on the job screen.

The AI model is a server setting (`OPENAI_MODEL`, and `VISION_ENGINE_MODEL` when the
platform's `extraction_engine` is `page_images`). The Template List shows which model is
live.

## How it works
1. **Start.** Extraction starts on its own once every **required** slot is filled (`_maybe_auto_extract`).
   It does not start on its own if the template has *Start extraction automatically* off, or if
   the job is held for a large zip. Otherwise someone presses **Extract** / **Run extraction**
   (`extract_job`). A first manual Extract is refused while a required document is still missing.
2. **Queue.** The job is queued. Only a handful of extractions and classifications run at once
   (default 6, `EXTRACTION_WORKERS`). On a split setup, the web server hands the job to the
   worker server through Redis (`extraction_dispatch.py`).
3. **Page text.** Each document's OCR text is built. Carrier terms pages are dropped first.
4. **Header fields.** One AI call per document, with all its fields batched together
   (`extract_document_fields`, or `extract_document_fields_from_images` on the vision engine).
   Each field carries its own prompt, caption variations and format hint from the template, so a
   value captioned differently on a new layout is still found. Long documents are read in
   several overlapping chunks and the answers are merged.
5. **Product lines.** Fields ticked as *multiple values in this document* are read as a table
   in **one** call (`extract_document_rows` / `..._from_images`), so a row's description,
   quantity and price all come from the same printed row. When Document AI detects the table's
   row count, it is passed in as a hint. Rows from several chunks are added together, so seven
   invoices in one PDF keep all seven tables.
   **Returnable packaging counts as product lines.** An invoice that prints a second table of
   the crates, containers or pallets the goods travel in ("DETAILS OF RETURNABLE PACKAGING")
   returns those rows too, after the main table's, each value read from the column its own
   heading names: the MATERIAL column as the row's material code, the CONTAINER marking as the
   row's own specific part/variant code, the "# CONTAINERS" count as the quantity - that count
   is what multiplies the table's price into its extended price - and that table's own price
   and extended price. The description is what the row generically is, "RETURNABLE PACKAGING",
   never the crate marking. They are declarable goods, so "free of cost", "on returnable basis"
   or "value given for customs purposes only" does not exclude them, and the table's own TOTAL
   line is still never a row.
   This instruction is added to the prompt **only for a document whose own text prints such a
   table**. Carried in the shared row prompt instead, it reached every invoice of every
   template, and on an ordinary invoice with two code columns it swapped the material code and
   the customer part code on about half of all reads.
   What the crate is **called**, its **unit of measure** and its **country of origin** are not
   printed on that table at all, so they are not extracted - they come from the customer's own
   defaults, see *Returnable Packaging* below.
6. **Retry once if blank.** If every field of a document comes back empty, it is retried once,
   in case the AI call failed for a moment.
7. **Pairing.** Each invoice is paired with its own packing list by the invoice number printed
   on both, not by position (`doc_sets.py`). Two numbers are the same invoice when they match
   exactly, when one is the other abbreviated (`INV NO: 505` against `E26000505`), or when they
   differ by a **single confusable character** - `SIPE2627136` against `SJPE2627136`.
   Digit-for-digit differences are deliberately never forgiven, and neither is a difference in
   the **last** character: `121016527` and `121016524` are different invoices, and so are
   `RAP-E-NOL26063-C` and `-G`, because suppliers number one shipment's invoices as a letter
   series (960 such pairs across 120 days of production). Merging either folds one invoice's
   product lines onto the other's in the ERP.

   The number is read off the page **layout** first (the label and the value printed under it)
   and off the flat text second. A layout reading that is really a **date** is thrown away:
   MAA/AI/37997 prints "180 DAYS NET FROM INVOICE RECEIPT DATE" in its payment terms, the
   reader took that sentence's "INVOICE" for the label, and answered with the date on all
   three pages - so three invoices (RAP-E-NOL26063-D, -E, -F) stayed one document.

   The model's own answer is checked against the document too. If the invoice number it gives
   is **not printed on that document as a word of its own**, and exactly **one** word in it is
   a single character away, that word is taken instead. Two shapes count, and no others:
   a **lost character** (`182957177` for `1182957177`, `118295348` for `1182953348` - one
   supplier's ten-digit numbers lose a digit again and again) and a **look-alike swap**
   (`S26110001` for `S261L0001`, an L read as a 1).

   Whole words, never substrings: a truncated number is always a substring of the full one, so
   a substring test can never notice a dropped character. A **shorter** candidate is never
   taken - checked against real documents, every one was the wrong value (`CH20262287` would
   have become `CH2026228`, and six real invoice numbers `121016524`-`121016530` would have
   become `1210/65xx`). It never searches for a number, never overrules one that is really
   printed, refuses to choose when two candidates fit, and does nothing on a scanned page with
   no text - where `same_number`'s look-alike rule covers the same misreading instead. Across
   482 real invoice documents with text, eight values change.
8. **Line fallback.** A blank per-product value (for example, origin country) can be filled from
   another document's table, matched on the **part number**, never on row position
   (`line_fallback.py`).
9. **Computed fields** (`CustomField`) run after the document fields:
   - `hardcoded` - a fixed value;
   - `ai` - the AI computes it from chosen documents;
   - `lookup` - from the material master or the learned reference values;
   - `composite` - joined from other fields.
   Fields that depend on another field run after it, and composites run last. The ICEGATE
   customs tariff step runs if the template has it on.
10. **Corrections carried over.** Before the old values are cleared, operator corrections are
    saved. After the new values are written, each correction is put back on the same field and
    row.
11. **Done.** The job moves to *extracted*. The start and finish times are recorded for
    Production Support.

### Re-extract
- **Re-run extraction** (the job button) reads every document again.
- **Extract on one document's card** reads only that document (`only_job_document_id`). Other
  documents keep their values. Computed fields are always recomputed in full, because a computed
  field may depend on any document.
- A deliberate re-run is billed as a re-run. The first extraction is not billed separately,
  because the pages were already billed at OCR.

### Returnable Packaging (per customer)
Tenant Admin > Administration > Master Data > **Returnable Packaging** sets what a customer's
crate lines should say, as a short list of *this field gets this value* rules. Pick the
template, then the **customer** - one template is not one customer (Sea import carries 11
consignees, Air import 28), so a rule set template-wide would put one customer's crate wording
on another's declaration. *Every customer of this template* is a real choice and stays the
fallback; a rule naming a customer beats the template-wide rule for that same field, and the
screen lists what the customer inherits.

The customer is the job's own consignee, read from *ERP Consignee Name* first (the ERP's own
party, which the Combined Description formats are keyed on) and from the document's consignee
name when that is not set. Matching ignores case, punctuation and spacing, and levels the
company-form words - PRIVATE/PVT, LIMITED/LTD, and the run-together "PRIVATELIMITED" - because
one company's name wanders between those on its own paperwork: production carries both
"ALLISON TRANSMISSION INDIA PVT LTD" and "ALLISON TRANSMISSION INDIA PVT. LTD", and
Flextronics in four forms. Two names differing only in the company form are one company.

It goes no further: "FLOWERVE" is not guessed to mean "FLOWSERVE" (one is a misreading), and
"FOXCONN TECHNOLOGY INDIA PVT LTD (SEZ)" stays its own consignee. Putting one customer's
wording on another's declaration is far worse than a rule that visibly does nothing.

The **Customer** list is one entry per customer, not per spelling, and its rule count is the
count that will really apply however the next job spells the name; the screen names the other
spellings it covers. The list comes from the template's own jobs on purpose, not from the ERP
consignee dump - that dump is the ERP's whole party list (25,141 names on production, 22 of
them Allison entities in India, the US, Japan and elsewhere), nearly all of which are the
shipper side and will never be a consignee.
A value may quote that same line's other fields by label in braces, which is how a description
carries the line's own material and container code:

```
DURABLE CONTAINERS- FOR RE- EXPORT PLASTIC CRATES MATERIAL #{item_material_code}/CNTR#{Customer Part code}
```

Two limits make it safe to apply to a customs line:
- only lines the row reader described as returnable packaging are touched - every other line
  of the invoice is left alone;
- a field is filled only where the line came back **empty** (or holds the reader's own
  "RETURNABLE PACKAGING" marker), unless the rule is ticked **Always use this value**.

Tick *Always use this value* for a field the crate table never prints but the reader fills
anyway. The country of origin is the case it was built for: that table has no origin column,
but once the crate lines carry a material number the reader copies the **goods'** origin onto
them, so "the field is filled" and "the page says so" stop meaning the same thing.

The rules run in the middle of the computed-field pass: after the fields that say who the
customer is, and before any composite field joins the line up - a Combined Description built
from the product description would otherwise carry the reader's marker instead of the
customer's wording. The values are ordinary extracted values, so an operator can still correct
one, the correction survives a re-extract, and an existing correction is never overwritten.
A template with no rules behaves exactly as it did before the screen existed. Composed fields
follow on their own - a Combined Description built from the product description picks up the
new description without a rule of its own.

**Preview a crate line** on that screen runs the rules through the same code a job runs them
through, so the screen cannot show one thing and the job produce another.

### Returnable crates: the customer's own setup switches the rule on

The crate rows (above) are read only where such a table is expected - this is one shared row
prompt, and a rule naming a MATERIAL and a CONTAINER column costs real accuracy on ordinary
line items when it is not wanted (measured: 9 of 9 product rows stable with the live prompt,
4 of 9 swapped with the rule always on).

Two ways to know it is wanted, and **either is enough**:

1. the customer has **returnable-packaging rules set up in Tenant Admin** - a human stating
   this customer ships crates, which needs nothing read off the page;
2. the document's own text prints "returnable packaging".

(2) was the only test until 7 Dec 2026, and on that day it silently stopped working
everywhere. Document AI was switched off (`OCR_ENGINE=pdftext`) and a scanned invoice has no
text layer, so **92% of documents arrive with no text at all** (101 documents checked, 8 still
had text). The rule could never fire again and the crate lines quietly stopped being read.

The job narrows (1) to THIS customer once the consignee is known. The consignee is extracted
in the same run, so the first document read may not have it yet; until then any rule on the
template is enough.

### Consignment Type: the separator between CFS and CFS is not always a slash

`Consignment Type` is an **AI custom field** on the Sea Import templates, not a marked field,
and its rule is a deliberate literal text test rather than a judgement - a container number
and a seal do not make a shipment FCL, because a full container can still move CFS to CFS.

The rule listed the pair only as `"CFS/CFS"` and `"CFS / CFS"`. A Kintetsu / APL bill of
lading prints it in the TYPE OF MOVE box as **`CFS to CFS`**, with the word "to". Nothing
matched, so the rule fell through to its own last line - *otherwise answer FCL* - and a
consolidated shipment was filed as a full container (MAA/SI/04244/26-27, raised by the
customer, 11 Dec 2026).

**What that costs.** Container Type and ContainerTypeCode are blanked automatically on a
shipment that is not FCL - an LCL shipment's cargo shares someone else's container, so none of
it belongs on this customer's paperwork. Called FCL, that job kept `45R1` / `40 RHC` /
`OTPU6007298` and went to the ERP with them.

The rule now accepts the pair with **any separator** - `/`, `-`, `to`, `TO`, a comma or just a
space - for CFS/CFS and for CY/CY alike, and still refuses a lone CFS: `CHENNAI (CFS)` and
`CFS DELIVERY` name a delivery point, not a consolidation.

Checked against the live rule before and after, text only, on 17 spellings:

| | wrong |
|---|---|
| the old rule | 6 of 17 - every `to`, `-`, `,` and space form |
| the new rule | **0 of 17** |

It is field configuration, not code, so it was written **separately on SIT and on production**
and never copied between them - see *Never copy field settings between servers*. The previous
text of every field it replaced is saved on each server under
`/root/predeploy/consignment_prompt_before_<timestamp>.txt`.

### The same invoice arriving twice: on its own, and inside a document pack

A forwarder's mail often carries both - `CI_226931.pdf` on its own, and a
`PEN - ORIGINAL 3 (FOR SHIPPER)` pack whose three pages are those same three invoices printed
one after another. The pack is an invoice, so it is classified Invoice, and it lands in the
**same invoice slot** as the single-page copy: measured across production, all 16 such pairs
share a slot and none creates a separate invoice.

Read as ONE invoice, the pack takes its header from page 1 and its line items from every page.
The ERP line-up keys a line on *(invoice slot, row number)*, so the pack's rows 2 and 3 become
extra lines on invoice 226931 - and that job reached the ERP with **3 products against an
invoice that has 1** (MAA/AI/37625/26-27, raised by the customer, 11 Dec 2026).
MAA/AI/37626/26-27 had the same fault with **7 against 1**, and nobody had reported it.

**The document says which one it is.** Nothing looks at file names, page counts or document
types:

| | its lines come to | it prints for itself | |
|---|---|---|---|
| `CI_226931.pdf` | 14,380.80 | 14,380.80 | **100%** |
| the pack | 46,288.20 | 14,380.80 | **322%** |

So where two documents **of the same type** in one invoice slot claim the **same invoice
number**, and exactly one of them adds up to its own printed total, a sibling that
**over-counts** is a copy carrying other invoices' goods and its rows are left out of the
line-up. Nothing is deleted and no document leaves the screen - only the ERP's view of which
rows belong to this invoice changes.

Three deliberate limits, each one a real document on production that would otherwise be hurt:

- **Only the same document type is ever compared.** A packing list carries its invoice's
  number and prints no amounts, so judged against the invoice it would never add up and its
  rows - which the line-up needs - would be dropped. Comparing on the invoice number alone
  pulled in **393** jobs; on type and number, **2**.
- **Over-counting, not "fails to add up".** JOB-347D7E's second copy of `72G0086467.pdf`
  prints no total of its own and holds the RETURNABLE PACKAGING rows; an Allison invoice read
  short sat at 64% for weeks. Neither over-counts, and both are kept.
- **Exactly one sibling must add up.** Two that both add up are the same invoice read twice
  (8 jobs) - either is right. None that adds up is a job this rule cannot judge.

Measured read-only against every job on production: **2 jobs change**, both of them the known
broken ones, and invoice slot 1 goes from 3 lines to 1 and from 7 lines to 1.

### The crate table was being read twice

Two different reads look at the returnable-packaging table:

1. **the crate call** (`extract_returnable_rows_from_images`) - the only read that knows that
   table's columns, and the one the Tenant Admin rules are written for;
2. **the main line-item read** - which has no idea the table is special. It is a table of
   numbered rows on a page, so the reader returned it as products.

So every crate arrived on the job **twice**. The two copies are not identical, which is why a
duplicate check never caught it - they differ in exactly one column:

| | material | quantity | price | amount |
|---|---|---|---|---|
| the crate call | 29536522 | **6** - its `# CONTAINERS` column | 161.58 | 969.48 |
| read as a product | 29536522 | **252** - its `QUANTITY` column, the goods quantity restated | 161.58 | 969.48 |

The copy carries **no description**, because that table prints no description column. The
returnable-packaging rules only touch a row the reader described as returnable packaging, so
the copies were never recognised as crates and never filled: on the job screen each one reads
"not found" in Product Description, Product Quantity Unit, Country of Origin and Combined
Description. That is how an operator found this (JOB-F48C5F, 10 Dec 2026: 15 real products,
46 crate rows, 46 copies).

Reading that table also cost the main read its attention - the same run returned only **15 of
the invoice's ~46 product lines**.

Two things fix it, and the second one holds even if the first is ignored:

- **`skip_crate_table`** puts `RETURNABLE_PACKAGING_SKIP` in the main row prompt instead of
  `RETURNABLE_PACKAGING_ROWS`: leave that table alone, it is read separately. Passed wherever
  the crate call is going to run - `image_paths and not is_standalone_group and
  _returnable_rules` - and kept deliberately in step with that condition, so a document whose
  crates are NOT read separately still has the main read free to find them.
- **`drop_crate_table_repeats`** drops any crate line the reader still returned as a product,
  matched on **material + unit price + amount** and never on the quantity. It costs no call.
  Two guards keep a genuine product safe: only a row with no description at all is dropped,
  and only where a crate row with those same three values is actually present - so a document
  whose crate read came back empty loses nothing.

Measured on JOB-F48C5F's saved rows, offline: 107 rows in, **46 repeats out**, all 46 crate
rows kept, all 15 product rows kept.

### This reading is not steady, and that is the real problem

A 4-page Allison invoice (JOB-F48C5F, and its copy on SIT) does not read the same way twice.
The SAME four page images, through the SAME reader, three runs each (7 Dec 2026):

| | rows | with a material | with a quantity |
|---|---|---|---|
| one call, every page | 30 / 34 / 33 | 15 / 24 / 33 | 15 / 15 / 23 |
| a page at a time | 91 / 15 / 93 | 44 / 15 / 92 | 42 / 15 / 42 |

Reading a page at a time was tried because one call looked like it stopped after the first
item table (15 rows against 46 added up page by page). It was tried twice, and withdrawn
twice. Page by page genuinely does find lines the single call never returns - 92 against 15 -
but it does not find the **same** ones twice: 49, 95 and 32 rows on three runs, and that is
with the turn retry below already helping the numbers along.

One call gives 15 complete rows nearly every time. Short - the invoice has about 46 lines -
but the same every time, which is what an operator can actually check. **Short and steady
beats long and different**, so `VISION_PAGES_PER_CALL` stays at `MAX_VISION_PAGES` until
something makes the long read repeatable.

Two things make this document hard, and both are measured:

- **It is scanned sideways.** Read as it is, page 4 puts the PO number in the material column
  (`86182453` instead of `29566063`) and misses most quantities; turned upright the same page
  gives 28 of 28 rows with the right material and quantity. `page_turn.py` turns a page it can
  judge, but its pixel check cannot read this one (ratio 1.137, inside its unsure band). Since
  19 Dec 2026 such a page gets a second look when the AI calls it sideways (see Classification).
- **Nothing cross-checks the count any more.** Document AI's own table row count used to say
  "this table really has 41 rows" and settle a short read. `OCR_ENGINE=pdftext` since 7 Dec
  2026, so that signal is gone - along with the document text the crate rule depends on.

### A description-less page, whose value the document can spare

Allison prints the returnable crates on a page of their own, and that table has **no
description column** - only INV ITEM, MATERIAL, QUANTITY, CONTAINER, PRICE. The crate call
reads that page properly and gives each row its `DURABLE CONTAINERS...` wording. Read a
second time by the page-at-a-time rescue it comes back as a material and a price and nothing
else, so the job carries two half-rows where it should carry one. JOB-2BE49C in production
had **43 such rows**, 24 sharing a material code with a crate row, each reading "not found"
in every box on the job screen.

**A sideways page read badly looks exactly the same.** Dropping every description-less page
outright was tried on 8 Dec 2026 and took JOB-2BE49C from 100.4% of its invoice to 38%,
because it threw a real page of goods away with the crates.

What separates them is not how the page looks but **whether the document still adds up
without it**. The crate page's value is already carried by the crate rows; a sideways page's
value is carried nowhere else. So a description-less page is left out only when the remaining
pages still reach `ROWS_VALUE_FLOOR` of the printed total.

### A case-breakdown line is not a product

An Allison invoice prints one PRICED line per product and continuation lines under it carrying
only the case and its case quantity - the same part number, no price, no amount, no
description. They are not goods. On the job screen each one reads "not found" in every box an
operator has to fill, and each one would be a line on a declaration. JOB-F48C5F carried **118
rows of which 44 were these**.

`row_has_money` drops a row that carries neither a unit price nor an amount - **but only for
a customer whose invoices are known to print such lines**. Two ways to be one, and either is
enough (`returnable_defaults.drops_unpriced_lines`):

1. the customer's **Tenant Admin rules say they ship returnable crates** - a crate table is
   what puts case breakdowns on an invoice in the first place;
2. the customer is named in **`UNPRICED_LINES_NOT_PRODUCTS`** (a comma-separated setting,
   matched on the names the document itself carries) - for a customer with no crate table who
   still prints such a line. Nokia's Air Import invoices print a `PRODUCT CONFIGURATION ITEM`
   header carrying a material code and nothing else: no quantity, no price, no amount, and no
   CTH to pick for it (JOB-624E4F, raised by the customer 11 Dec 2026).

That scope is not caution, it is measured, and it is why the rule is widened by **naming a
customer** rather than by switching it on for everyone. Across the whole of production
(11 Dec 2026) an unconditional rule would drop **57 rows**, and the biggest shares are real
goods that merely lost their price in the read:

| customer | lines | would lose | what they look like |
|---|---|---|---|
| FOXCONN | 869 | **20** | `DIODE TVS 26V 600W`, `EM SW PCB N-R PBUTN 1NO SMD` |
| ALLISON | 792 | 16 | `COVER-REAR, 9 X 3` - the case breakdowns, already handled |
| AUTO CNC | 242 | **9** | `SHIM TRAY ASSEMBLY, BRM2` |
| Juniper | 29 | **3** | `550W COMPACT AC AFO POWER SUPPLY` |
| **NOKIA** | **4,981** | **1** | `PRODUCT CONFIGURATION ITEM` |
| TEREX | 501 | 1 | `GROSS WEIGHT 535KG` |

Nothing about a row says whether a missing price means a line that is not goods or a product
the reader fumbled - only the customer does. Nokia's share is **one row in 4,981 across 445
jobs**, which is what makes naming them safe; Foxconn's twenty are why naming everybody is
not.

Two further guards:

- **Only a table that HAS a price or amount column is judged.** A Bill of Lading's container
  rows are numbered like line items and carry neither; dropping those would take the
  containers off the job.
- **A line with an amount but no price is always kept.** 59 rows on production are like that,
  and a line with real value is never thrown away for want of a unit price.

Measured across production: 257 rows go, none of them crates.

#### The guard may only look at names the document itself carries

This rule worked on SIT and quietly did nothing on production, which is the worst way for a
guard to be wrong - no error, no log line, just 29 case-breakdown rows still on JOB-F48C5F
after the fix was deployed.

Every consignee label on these jobs is **computed**: `ERP Consignee Name`,
`consignee_full_name`, `CONSIGNEE NAME`, `Consignee` are filled by a later pass and carry no
document, so none of them is in `extracted` at the moment that document's rows are written.
On SIT a previous run had left the computed values in the database for `job_consignee` to
find, so the guard matched; production's re-extract clears them first, so there was nothing
to match.

What the invoice itself carries, at the right moment, is **`shipper`** - "Allison
Transmission". That is now the first name checked. The crate rule is keyed on the ERP name,
"ALLISON TRANSMISSION INDIA PVT LTD", so `names_the_same_company` also accepts one name being
the whole of the start of the other, with a **two-word minimum** so a bare "Allison" never
counts.

Measured read-only against production before deploying (every job, every document, the names
the document itself carries and nothing else):

| | documents | rows dropped |
|---|---|---|
| guard fires - all Allison | 12 | 45 (29 on JOB-F48C5F, 16 on JOB-2BE49C) |
| guard quiet, document has unpriced rows | 6 | 0 |

The six left alone are Terex, SEG Automotive, Foxconn (20 of its 434 rows), Juniper, Pact
Retail and GE Healthcare. Only one crate rule key exists on production, so only one customer
can ever match.

**When adding a name to this guard, check the label is read off the document and not computed
afterwards** - a computed label is present on a finished job and absent on a fresh one, which
makes a test on an already-run job prove nothing.

### A row carrying only a tag is padding

The reader pads a table it could not read with rows that hold nothing but a tag. On
JOB-2BE49C in production (8 Dec 2026) **44 of its 126 rows** held only
`Product Description Language: ENGLISH` - no description, no material code, no quantity, no
price - and the empty-row drop let every one through, because it asked only *is anything
set?* and a language tag is something. Each of them would have been a line on a customs
declaration, and on the job screen each reads "not found" in every box.

`row_has_content` ignores the fields listed in `ROW_TAG_ONLY_LABELS` when deciding whether a
row is a line item. Anything not named there still counts, so a row with a real value in any
other column is kept however sparse it looks.

The money on that job was right: 40 products and 42 crates, 433,466.68 against the 421,119.28
the invoice prints, and all 42 crates carrying NOS. Only the padding was wrong - which is
exactly the kind of fault the printed-total check cannot see, because padding adds no value.

### OPEN, NOT FIXED: JOB-D8E802 reads more than its invoice

**Do not treat this as solved, and do not ship a fix for it without the measurements below.**

That job's lines come to 482,790.68 against the 381,928.73 its invoice prints - 126%. The
ERROR line reports it, which is what stops it filing silently, but the reading itself is
wrong.

It is NOT duplicate rows. Investigated 10 Dec 2026:

- The repeats carry DIFFERENT amounts. Material `4911981` appears five times as 21,600 /
  27,000 / 1,260 / 4,248 / 4,860. Removing exact duplicates takes only 10,368 off an excess
  of about 89,000.
- The codes are MISREAD. Against page 4 of the document: `29543466` came back `2934466`,
  `29536522` as `2935622`, `29531116` as `29351116`, `29556623` as `29355623`, `6832090` as
  `6833090`. A digit dropped or changed in each.
- `4911981` is not a part number at all - it is a CASE number, from the Case column. The
  columns have shifted on those rows.

So the excess is rows read with their columns out of line and their codes corrupted, not the
same line returned twice. A dedupe rule cannot reach it, and a looser rule - same amount, or
similar code - would start deleting real products on the four jobs that now read correctly
(2BE49C 99.5%, 835CE0 101.4%, 845C0E 100.0%, F932D3 100.0%).

What would actually fix it is the reading, not a filter over the result. Until then the ERROR
line is the guard: the job is visibly wrong rather than quietly wrong, and the operator can
remove the bad lines and add the missing ones by hand.

### Judging a read: the invoice totals itself

Row COUNT is a poor judge of a row read, and on a crate customer it actively lies. Allison's
jobs carry two kinds of line - the products, which have a price, and the returnable crates,
which do not - so a job can gain forty rows and lose nothing but value. SIT's copy of
JOB-2BE49C showed 53 rows against production's 11 and looked like a fivefold win; 42 of the
53 were crates and the product read was the same 11 lines.

The document settles it. A commercial invoice prints its own total and the extraction already
pulls it out, so the sum of the line amounts can be checked against it with no extra call and
no extra cost.

**The two sides spell it differently**, and naming only one left the check blind on the other:

| | line amount | printed total | jobs |
|---|---|---|---|
| Air Import, Sea Import | `product_amount` | `Product Value` | 821 |
| Air Export, Sea Export | `Product Amount` | `total_amount` | 109 |

`ROW_AMOUNT_LABELS` and `ROW_TOTAL_LABELS` carry both pairs, matched without regard to case.
Until 10 Dec 2026 they carried only the import pair, so no export job was ever checked -
JOB-34236C filed 23 lines worth 78,643.48 against the 276,680.76 its invoice prints, and
78,643.48 is that invoice's `PAGE 1 TOTAL` exactly. The reader stopped after page one and
nothing said so.

| | product rows | crate rows | share of the invoice total |
|---|---|---|---|
| JOB-845C0E | 69 | 0 | 100.0% |
| JOB-F932D3 | 31 | 35 | 102.1% |
| JOB-835CE0 | 17 | 0 | 49.9% |
| JOB-2BE49C | 11 | 42 | 3.9% |
| JOB-D8E802 | 0 | 38 | 3.4% |

Half an invoice is not a short read, it is a wrong declaration. Use this share when judging
any change to the row read.

**The check now runs on every job.** After the row read, the line amounts are added up and
compared with the total the document prints (`rows_fall_short`), and a read that is short -
or past it - is reported at ERROR.

**Short of it, the pages are read one at a time** (`ROWS_RESCUE_PAGE_BY_PAGE`). That is where
both of the fixes below live, because both work on ONE page at a time.

### What was actually wrong with these invoices

Read page by page, JOB-2BE49C's 7-page invoice says it plainly:

| page | what it is | read as |
|---|---|---|
| 1 | line items | 29 rows, 182,569 ✅ |
| 2 | line items, **sideways** | 58 rows, **0 numbers, 0.00** ❌ |
| 3 | PO list + total | 0 rows ✅ |
| 4 | **Commodity Summary** | 16 rows, **401,119** ❌ |
| 5 | line items, **sideways** | 10 rows, **0 numbers, 0.00** ❌ |
| 6 | totals | 0 rows ✅ |
| 7 | returnable crates | 11 rows ✅ |

One page invented nearly the whole invoice and two pages lost theirs. That is the 128% and the
1% both explained, and neither is the model "reading differently every time".

- **A summary page is not a table of products** (`SUMMARY_PAGES_ARE_NOT_LINE_ITEMS`). Page 4
  totals the goods by tariff code; its 16 lines were read as 16 products worth 401,119 against
  an invoice of 421,119. Phantom lines on a declaration. The rule names what a summary LINE is
  - a category and its total - and says plainly that a page of products is still a page of
  products when it ends with a total. Its first wording did not, and silenced page 2, a page
  of 53 real products that prints the grand total underneath them.
- **A page with rows and NO numbers is turned and asked again** (`ROW_TURN_FLOOR`, 0.05). This
  existed already but only inside the batching loop, which runs only for documents of MORE
  than `VISION_PAGES_PER_CALL` pages - so on a 5-page invoice it never ran, and on a 7-page one
  it reached only the leftover last page. The pages that needed turning never got turned.
- **BOTH quarter turns are tried** (`ROW_RETRY_TURNS = (270, 90)`). Only 270 was tried until
  8 Dec 2026, and page 2 above lies the other way:

  | | rows | numbers | value |
  |---|---|---|---|
  | as-is | 0 | - | 0.00 |
  | turned 270 | 0 | - | 0.00 |
  | turned 180 | 0 | - | 0.00 |
  | **turned 90** | **53** | **100%** | **238,349.85** |

  Page 1 reads 182,569 and page 2 another 238,350 - together 420,919 of the 421,119 the
  invoice prints. One wrong turn direction was costing half of every such invoice.

  **A turn must keep its lines.** Numbers alone decided which read to keep, and on JOB-845C0E
  that made a bad trade - *"12 row(s) with numbers on 100% of them, instead of 31 row(s) on
  0%"*. Nineteen real lines thrown away to win on a measure that counts only the ones left,
  and the job fell from 100% of its invoice to 27%. A turned read is now kept only if it holds
  at least `ROW_TURN_KEEPS_LINES` (80%) of the lines it replaces: 58 rows to 53 is a real
  read, 31 to 12 is not.

  **An EMPTY page is turned too, but only during the rescue.** JOB-835CE0's rescue changed
  nothing at all - 17 rows before and 17 after - because its sideways page comes back with no
  rows rather than numberless rows, and an empty page was never turned. Inside the rescue the
  document has already failed its own printed total, so a page that gave nothing is worth
  turning; outside it, an empty page is just a page with no table on it.

  **The summary page is then found by arithmetic, not by reading.** Turning the empty pages
  rescued the line-item pages and resurrected the commodity summary with them - it returns
  nothing as it lies and reads perfectly well turned, and JOB-D8E802 came to 138% of its
  invoice that way. The prompt rule cannot carry this alone, because a page is only
  recognisable as a summary once you can see what the rest of the document adds up to. So when
  the pages together overshoot the printed total, each is left out in turn and whichever
  leaves the sum nearest that total is dropped. On JOB-2BE49C the pages come to 826,157
  against a printed 421,119, and dropping page 4 - the commodity summary, 401,119 of it -
  lands on 425,038. It costs nothing: no call, no second read. And an empty read is not
  allowed to score as a good one: `_numeric_share([])` is 1.0 - *nothing here to judge, never
  call this badly read* - which is right everywhere else and exactly wrong here, because it
  scored an empty page as perfect and no turned read could ever beat it. Anything at all beats
  nothing.

`ROW_TURN_FLOOR` is 5%, not the 50% of `ROW_NUMERIC_FLOOR`, and the difference matters: a
CORRECT read of page 1 above sits at 41%, because Allison genuinely prints case-breakdown
lines carrying no price of their own. Judged by the 50% floor, a page read perfectly well
would be turned and paid for. A sideways page is not 41% - it is zero.

This is what makes a page-at-a-time read usable at last. It finds lines a single call never
returns - on JOB-2BE49C's 7-page invoice, the same pages minutes apart:

| how the pages are sent | rows |
|---|---|
| all 7 in one call | 49 |
| 6 + 1, the batches the pipeline sends | 22 |
| a page at a time | **103** |
| what the live job actually filed | **11** |

It was twice withdrawn as the default because it does not find the same lines twice. Judged
against the document's own total it no longer has to: it only has to beat what it replaces,
and it is thrown away when it does not.

**Each document is checked against the total IT prints**, not against the job's. The job's
field values are keyed by label across every document on it, so checking a packing list's
rows against the invoice's total made the packing list look short, sent it to be read page by
page, and laid a second full set of lines on top of the invoice's own - JOB-2BE49C came out at
138% of its invoice and JOB-D8E802 at 155%. A document that prints no total of its own is
never checked at all, which is right for a packing list.

A read that lands past the printed total is still kept when it is the nearer of the two, but
it is reported: doubled lines on a declaration are as wrong as missing ones.

When the lines STILL do not add up, the log says so at ERROR with the shortfall as a
percentage. That matters more than any retry: a half-read invoice looks exactly like a whole
one on the job screen, which is how 15 lines of 43 reached a customer. Showing it there needs
`JobRunPage.tsx`, which is Mageshwar's (team Rule 3).

### A second read never loses to a worse one

`better_rows` keeps whichever of two reads carries more COMPLETE rows - rows that actually
carry one of their numeric columns. Two reads of a sideways table can both come back with
descriptions and no numbers at all, which is precisely the state the turned-pages retry
exists to rescue, and then both score zero. That tie used to fall to the newcomer. On
JOB-D8E802 (7 Dec 2026) the newcomer was a turned read that returned **nothing**, it replaced
57 product lines, and the job finished with no products at all - only its crates, which are
read by a separate call and so survived to make the job look populated.

A tie is now settled on the number of lines each read carries, and a read that came back
shorter never wins one.

### The returnable crates, and why they come and go

The crate lines are read in a **call of their own** (`extract_returnable_rows_from_images`),
never mixed into the product prompt. That separation is not tidiness: the crate paragraph
names a MATERIAL column and a CONTAINER column and does not stay inside its own table - put
in front of the product pages it took an Allison page from 31 products to 0.

The call is made whenever the TEMPLATE has crate rules, never narrowed to the customer at
that point: the only name available while the documents are being read is the document's own
spelling, and narrowing on it switched the feature off completely (7 Dec 2026). Which
customer's wording to use is settled later by `returnable_defaults.apply_to_job`, which tries
every name the job carries.

**The reading itself is unreliable, and turning the page does not mend it.** The same crate
table, same pages, asks minutes apart:

| | crate rows found |
|---|---|
| pages as they are | 0, 0, 3, 0, 46, 47 |
| pages turned 270 | 4, 7, 33 |

When it lands it is complete - 46 rows, every one with its material and quantity, and
`apply_to_job` then fills the customer's wording, NOS and US (129 values across 43 lines on
the SIT job). When it does not land there is nothing to fill. The call is asked twice before
nothing is believed, which helps and does not cure.

### ERP Branch: FTWZ decides itself

A consignment that lands in a **Free Trade Warehousing Zone** is filed under the FTWZ branch,
not the plain city branch - the goods go into a bonded FTWZ unit and are cleared from there,
so "Chennai" files an in-bond movement as an ordinary home-consumption import. Operators were
changing it by hand on every such job (4 Dec 2026).

Either mark on the paperwork is enough:

| mark | example |
|---|---|
| the consignee's address names a free trade zone | `ADD:J.MATADEE FREE TRADE ZONE, UNIT NO SG12` |
| the consignee is a forwarder's account line | `4S LOGISTIC SOLUTIONS PVT LTD` / `A/C ASCENTRADE INDIA PRIVATE LIMITED` |

The second is not redundant. When 4S consigns to its **own** FTWZ unit for a customer,
extraction resolves the consignee to that customer and reports the customer's registered
address - on MAA/AI/36158/26-27 that reads "S.V. Chathiram Main Road, Tiruvallur" while the
air waybill plainly says J.Matadee FTWZ. So both marks are read off the documents' **own
text**, never off the extracted consignee fields.

**The first mark is read inside the consignee block only** - what follows a "Consignee's Name
and Address" label, up to the next party on the form (Care Of, Notify, Shipper, Deliver To...).
Reading the whole page was wrong: MAA/AI/36162/26-27 carries `Care Of / Schenker India Private
Limited / J Matadee Free Trade Zone Pvt.` - a care-of address, and the FTWZ operator's own
company NAME at that. Its consignee was somebody else and Chennai was right. The terminator is
what does the work, not a length cap, because that line sits only ~120 characters below the
consignee label. A blank line is deliberately not a terminator - real OCR drops them inside a
block and invents them between wrapped lines. The label must also begin a line, because every
one of these documents carries boilerplate about "the authorized ultimate consignee".

The second mark still reads the whole page: the forwarder's name and the `A/C` have to sit
together, so it anchors itself.

Measured over 27 real production jobs, the rule changes exactly three - the three an operator
had already set to Chennai FTWZ by hand - and leaves every other job's branch alone.

Nothing is tied to a template or a customer: the branch is only ever set to a value the
field's **own option list** already offers, so a template whose ERP Branch has no FTWZ option
is left exactly as it was, and renaming the option ("Chennai FTWZ" today) needs no code
change. The operator can still pick something else - this sets the starting value, not a lock.

`core/erp_branch_rules.py`.

### A document's own date: 07-12-2026 is settled by the calendar

A date whose two first numbers are both 12 or less - 07-12-2026, 12/08/2026, 01.12.2026 - can
be read two ways, and the page alone often does not say which. The prompts carry rules for it
(day first by default; month first for a US exporter, for a page that proves it, for named
suppliers), and every one of those rules is a guess about the supplier. Each has had a supplier
proving it wrong:

| job | printed | meant | read as |
|---|---|---|---|
| MAA/AI/37626/26-27 (Altera, US seller shipping from Malaysia) | 07-12-2026 | 7 Dec | 12-Jul on 6 of 8 invoices and all 8 packing lists |
| BLR/AI/4338/26-27 (Juniper, month first) | 12/08/2026 | 8 Dec | 12-Aug on 3 of 6 invoices in the same file |
| MAA/AI/37577/26-27 (Elec & Eltek) | 12/07/2026 | 7 Dec | 12-Jul |

The same file read twice gives both answers, so no rewording of the prompt ends it.

What the page cannot say, the calendar can. An invoice, packing list, bill of lading or air
waybill already exists when its pre-alert reaches us, and it is weeks old, not months. So after
the read, `document_dates.settle_day_month` looks at the date once more:

- the AI's reading falls between `LOOKBACK_DAYS` (90) before the day the job came in and one
  day after it: **kept, always** - a supplier that really prints month first is read exactly as
  the prompt reads it;
- otherwise, if the same two numbers the other way round fall inside that span, **that** is the
  date - 12-Jul-2026 on a job of 11 Dec becomes 07-Dec-2026;
- otherwise (an old invoice is old either way round) it is kept as read.

Only a document's **own** date is judged - the labels in `DOCUMENT_DATE_LABELS` (Invoice Date,
Packing List Date, BL / HBL / MBL / AWB / HAWB / MAWB Date), matched without regard to case or
underscores. An ETA, a due date or a licence expiry can rightly be in the future or years back
and is never touched. The value keeps the form it came in (DD-Mmm-YYYY stays DD-Mmm-YYYY). It
runs on the first read, on a field's own **recompute**, and on the AI computed fields (HAWB /
MAWB Date), after the older HBL/MBL "never in the future" check.

**Import invoice dates against the bill of lading.** 90 days is wide: 10 December read as 12 October stays inside
it. Once the whole job is read, `invoice_date_by_bl.py` compares each invoice date that can be read two ways with the
house bill's date (HBL / HAWB Date). It turns the date round only when, as read, the invoice is more than 30 days (Air
Import) or 45 days (Sea Import) older than the bill or dated after it, and the other way round it is at most 21 days older.
It leaves the date alone when an operator corrected it, when the bill's own date is missing or could itself be read two
ways, and when the page proves the date: written out (12 Nov 2026, 2026-11-12), carried in the invoice number, or shown
by the other dates on the page. A changed date is marked **to check**, with the reason. Exports have no bill yet and are
not touched.

### Parallel extraction
`parallel_extract.py` speeds up a job without changing its results:
1. page OCR is fetched side by side;
2. every AI call the extraction loop is going to make is made in advance, side by side, and the
   answer is kept under the exact request;
3. the normal loop then runs unchanged and picks up the kept answers.

A request that differs from the plan simply makes the real call. With
`PARALLEL_EXTRACT_WORKERS` = 1 (the default) nothing is prefetched. Large-job-lane jobs use the
platform's `large_job_parallel_calls` instead. Computed-field AI calls can also run side by side
(`PARALLEL_COMPUTED_WORKERS`).

### Corrections and remembered values
- **Operator corrections** are stored next to the AI value (`corrected_value` vs
  `extracted_value`) and every edit is logged (`field_edits.record`).
- **Extraction Corrections** (Super Admin) shows the fields whose extraction needs work, in three views. Every
  view filters by customer, **template**, period (Today, Yesterday, **Last 7 days**, **Last 30 days**, This month,
  custom) and the minimum number of jobs (default 3):
  - **Operator edits**: the fields operators keep correcting in Cargora (the period is when the edit was made).
    *Correction rate* = jobs corrected out of jobs with the field: higher is worse.
  - **Empty at extraction**: on how many jobs the AI left each field blank, how many are still blank and how many
    a person filled later. A field blank on 98% or more of jobs is listed apart: most likely it is not printed on
    the documents (IGM, operator-picked branch). Click a field to see its jobs.
  - **Changed in the ERP**: on how many jobs the team changed what Cargora sent after it reached the ERP, out of
    the jobs whose final ERP values are known (learning from ERP and the checklist comparisons). ERP format
    differences and the ERP's own columns are not counted.
  - *Only jobs sent to the ERP without review* (the last two views) narrows to Auto ERP Submission jobs. Those are
    never edited in Cargora unless they fail, so their errors show only in these two views.
  - The last two views count the jobs **created** in the period.
  Its **Fix** screen (in every view) does four things:
  - asks the extraction model to suggest a better prompt from the AI-vs-corrected values;
  - tests a candidate prompt on recent corrected jobs, read-only. Test reads each job the way extraction did:
    - it uses the text extraction saved on the document. OCR may have been switched off since then, and a scanned
      page has no text of its own;
    - with no text at all, it sends the page images;
    - a computed field also gets every document's record and the same clean-up afterwards (MAWB shape, a BL date
      never in the future, day/month settled by the day the job came in);
    - a date written another way counts as the same answer (10-Dec-2026 = 10/12/2026, day first);
    - it also re-reads up to 10 **jobs that were already right**, to check that the new prompt doesn't break them.
      These are jobs that went into the ERP with the field nobody changed, newest first, spread over clients,
      with at most 3 where the right answer was blank. *Checked by a person* jobs come first: reviewed in
      Cargora, or sent without review but with the final value known from learning or a checklist comparison.
      If there are fewer than 10, jobs *sent without review* with a value nobody changed fill the rest
      (never a blank one). A different reading on those may be the new prompt fixing an old mistake, so
      open the job before deciding. The screen shows "Kept right: n / m jobs" and lists any broken job first.
      Each line shows the file it is on, because a job can have several invoices;
    - when the new prompt still misses corrected jobs, **Why still wrong?** reads every document of each job
      (up to 5 jobs) and says where the operator's value really is, quoting the evidence: *on this document*
      (a better prompt can fix it), *on another document* (the field needs that document as a fallback, which is
      a template setting), *not printed anywhere* (the operator knows it, so a fixed value per client or
      supplier fits), or *several values printed* (the team's rule for choosing is needed). Read-only;
  - applies the prompt and keeps the old one in prompt history;
  - reverts to an earlier prompt.
- **Remembered values** (`CustomFieldReferenceValue`): when a lookup finds nothing and the
  operator types the answer, it is kept, so the same part or party is never typed twice. Fields
  marked *target value* replace the extracted value with the stored one when it matches.
  Matching is exact, or fuzzy only where the field allows it.
  A key that holds several answers - one row per branch of a company (ERP Quotation Branch, ERP
  Importer Branch) - is never overwritten by a save: a branch already on file needs nothing, a
  new one is added, and the company's own name is never learned as its branch. A key with one
  answer is still replaced by a correction (`reference_cache.remember_reference`).

### The two reading modes, and their old names

A document is read one of two ways, and the Super Admin's Settings page chooses which:

| setting | what it does | which model |
|---|---|---|
| `page_images` | reads the page as a picture | `VISION_ENGINE_MODEL` |
| `document_text` | reads the document's own text | `OPENAI_MODEL` |

They were called `gpt5_mini_vision` and `ocr_gpt4o_mini` until 7 Dec 2026, after the models
they were named for had been replaced - the setting read as though the system ran on
gpt-5-mini when it had been on gpt-6-luna for months, and that cost real time twice in one
day. **The mode and the model are separate settings**; renaming the mode changed no behaviour.

Either name is still accepted wherever the setting is read (`core/extraction_engines.py`), so
a stored value, a request in flight or an old script keeps working. Ask
`reads_page_images(engine)` rather than comparing the string, so the next rename is one edit.

## Business rules
| Rule | Why |
|---|---|
| One AI call per document, fields batched | Cheap, and the values agree with each other |
| Table rows read in one call, arrays kept the same length | A row's values must come from the same printed row |
| Returnable-packaging defaults apply only to a crate line, and only to a blank field unless the rule says always | A default is for what the page does not say - but a field the reader filled from elsewhere is not a field the page printed, so the customer can overrule it field by field |
| The returnable-packaging rule is added only to a document that prints such a table | In the shared row prompt it swapped the material and customer part codes on an ordinary invoice that had two code columns |
| Invoice and packing list paired by invoice number | Pairing by position would "verify" the wrong two documents |
| Line fallback matches on part number, never position | Position matching once nearly wrote the wrong origin country on a customs line |
| Operator corrections survive a re-extract | Re-running must not undo a person's work |
| Auto-extract fires only from a job's first "draft" state | Replacing one file on a finished job is a deliberate re-run, not automatic |
| Auto-extract waits only for required slots | Optional documents are never waited on |
| Extraction can be paused by a Super Admin (`extraction_paused`) | Stop AI spend at once; jobs stay ready to extract again later |
| Reference values match exactly by default | A near-miss on a material code or CTH is a wrong declaration |
| A lookup field keyed on another lookup field runs after it; a long key (an address) is matched by ranking + AI pick, never rewritten as a "place name" | ERP Exporter Branch is found from ERP Exporter Name + the invoice's exporter address - the name must exist first, and an address is not a city |
| A value read into a field with a dropdown is matched to one of its options at the end of extraction ("CHENNAI" -> "Chennai (INMAA4)", "Korea" -> "KR"; a 3-letter airport code finds the one option whose 5-character code ends with it - "ROME, ITALY (FCO)" -> "ROME, ITALY (ITFCO)", narrowed by the country named when several do, as on Air Export's Port of Discharge / Destination); no confident match keeps the value as read | The box, the Excel and the ERP all expect the option, and the operator should not pick it again on every job; a guess is never written |
| Prompt fixes are tested before they are applied, and can be reverted | A prompt change affects every future job of the template |
| A document's own date read months back (or in the future) is read the other way round when that lands just before the job came in; a plausible reading is never changed | 07-12-2026 is ambiguous on the page; the same file read twice gave 07-Dec and 12-Jul, and the ERP was filed with both |

## Where in the code
| What | Where |
|---|---|
| Extraction calls | `backend/app/core/extraction.py` - `extract_document_fields`, `extract_document_rows`, `extract_document_fields_from_images`, `extract_document_rows_from_images`, `field_spec` |
| The run | `api/v1/jobs.py` - `run_extraction`, `extract_job`, `_maybe_auto_extract` |
| Queue / hand-off | `core/extraction_queue.py` (`run_queued`, `submit_extraction`), `core/extraction_dispatch.py`, `core/extract_queue.py` |
| Parallel | `core/parallel_extract.py` (`Prefetch`, `workers_for`, `prefetch_page_ocr`), `core/parallel_ocr.py` |
| Pairing / fallback | `core/doc_sets.py`, `core/line_fallback.py` (`apply_line_fallbacks`) |
| Ambiguous document dates | `core/document_dates.py` (`settle_day_month`, `DOCUMENT_DATE_LABELS`, `LOOKBACK_DAYS`) |
| Import invoice dates against the bill of lading | `core/invoice_date_by_bl.py` (`settle`, `bill_day`, `page_proves`, `NEAR`, `FAR`) |
| Excel sheets | `core/excel_text.py` (`sheet_row_chunks`) |
| Customs tariff step | `core/customs_tariff_jobs.py` (`apply_to_job`) |
| Corrections | `core/field_edits.py`, `core/prompt_fix.py`, `api/v1/extraction_corrections.py`; screens `pages/super-admin/ExtractionCorrectionsPage.tsx`, `FixPromptModal.tsx` |
| Remembered values | `core/reference_cache.py`, `models/custom_field_reference.py` |
| Returnable packaging defaults | `core/returnable_defaults.py`, `models/returnable_default.py`, `api/v1/master_data_returnable.py`; screen `pages/tenant-admin/ReturnablePackagingPage.tsx` |
| Large-job lane | `core/large_job_lane.py` (`request_extraction`) |
| Document Processing page | `frontend/src/pages/super-admin/DocumentProcessingPage.tsx`; API `template_groups.set_group_processing_settings` |

## Document Processing page
Super Admin > **All Templates** > a template's **⋯** > **Document Processing** opens the page for that
template only (`?template=<id>`; no longer a menu item of its own). Set, for every job of the
template (email and Smart Upload alike):
- **Start extraction automatically** (`auto_extract`);
- **Hold extraction for a large zip** and the size limit in MB (`large_zip_hold`, `large_zip_mb`, 1-500);
- **Use the large-job lane** (`large_job_lane`). With it on, a job also goes to the lane when it
  has **at least N documents** (`large_doc_count`, 30 by default), however it arrived - separate
  PDFs in a mail, Duplicate Emails, an upload, a Re-run - not only a mail with a zip over the size.
  (18 Dec 2026: JOB-202CB1, 170 separate PDFs through Duplicate Emails, took a shared worker for an hour.);
- **Read Excel by sheet** and the Excel ignore list (`excel_mode`, `excel_ignore_patterns`).

These settings are Super Admin only, because they change how every job of the template is read
and what it costs. The same settings also appear in Template Settings (Step 6) under
*Processing*.

## Settings
- Server (`.env`): `OPENAI_MODEL`, `VISION_ENGINE_MODEL`, `OCR_ENGINE`, `EXTRACTION_WORKERS`,
  `EXTRACT_QUEUE`, `PARALLEL_EXTRACT_WORKERS`, `PARALLEL_EXTRACT_MAX_TOTAL`,
  `PARALLEL_COMPUTED_WORKERS`, `PARALLEL_OCR_WORKERS`, `MONEY_CHECKS`.
- Server (`.env`): `OPENAI_PROMPT_CACHE` - `explicit` (the default since 31 Dec 2026) or `off`. Left alone, OpenAI
  writes every prompt to its cache at 25% extra, and ours were hardly ever read back because each ends in a
  different page. `explicit` writes only the fixed instruction of a page-picture read (header fields, product rows),
  and one instruction stays on one key, since the cache is not shared between our OpenAI projects. A key at its
  limit hands the call to the next one at once. What the AI is sent does not change. **Not done on purpose:**
  sending a computed field's documents first and its question last - cheaper, but it gave wrong values when tested
  (IGST Payment Status, HBL Date, AD Code, Quotation Name).
- Platform: `extraction_engine`, `extraction_paused`, `large_job_parallel_calls`.
- Per template: the Document Processing settings above, plus each field's prompt, format hint and
  multi-value flag.
- Per template: Returnable Packaging rules (Tenant Admin > Master Data).

## Design decisions
- **Prefetch, don't rewrite the loop** - the loop shares one database session and is not safe to
  run in parallel. Only the AI calls run side by side, so the results are the same by construction.
- **Capped workers** - on 2026-11-03, uncapped extraction threads held database connections open
  while waiting on the AI, and the site went down. Extraction and classification now share one cap.
- **Re-extract one document** - re-reading all documents when one file changed was work nobody
  asked for.
