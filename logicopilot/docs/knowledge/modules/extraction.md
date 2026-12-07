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
platform's `extraction_engine` is `gpt5_mini_vision`). The Template List shows which model is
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
   on both, not by position (`doc_sets.py`).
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

### A multi-page item table is read a page at a time

A document's line-item table is read from the page pictures. Sending several pages in ONE call
looks cheaper, and is - but the model reads the first item table it finds and **stops**, and
the continuation pages come back as nothing at all.

Measured on JOB-F48C5F's 4-page Allison invoice (production, 7 Dec 2026, no Document AI
involved):

| how the pages are sent | rows |
|---|---|
| all 4 pages in one call | **15** - exactly what the job had |
| page 3 on its own | 15 |
| page 4 on its own | **31** - never returned by the one-call read |
| a page at a time | **46** |

Page 4 is the continuation of page 3's table. On its own it reads perfectly.

**It is not an orientation problem.** Page 4 is scanned sideways and still gives those 31 rows
exactly as it is; turned, it gives 35 and starts misreading `SAE#3N` as `SAF#3N`. Turning the
page helps the single-field reading (see `page_turn.py`), not this.

So `VISION_PAGES_PER_CALL = 1`: a multi-page document is read a page at a time and the rows
accumulate, which is what the over-6-page path already did. The same page images are sent
either way and the images are what the call is charged for - only the instruction is repeated.
A one-page document is unchanged.

### An item table printed as columns

Allison's commercial invoice prints its item table with no ruling lines and wide gaps between
the columns. Document AI sees no table there at all - it hands back each **column** as one
paragraph:

    29548558
29531116
29531127...        every material, stacked
    BEARING-ROLLER
PAN ASSEMBLY-OIL...     every description, stacked
    3,933
800
144...                      every quantity, stacked

Nothing downstream can pair a material with its own quantity from that, so most products never
became rows: **JOB-D8E802 got one product out of thirty, JOB-F48C5F fifteen out of forty-three**
(production, 4 Dec 2026).

**Turning the page is not the fix**, though several of these pages are also scanned sideways.
Measured on the real pages: with the image turned to its correct upright orientation Document
AI *still* returns the table as columns. The layout defeats its table detector whichever way up
the page is, so `page_turn.py` - which is right, and does help the field reading - cannot fix
this one.

`core/column_tables.py` rebuilds the rows from the **token boxes already in the OCR response**:
the paragraphs say where the table is, the tokens' own x-gaps say where its columns are, and
their y-centres say which row each belongs to. **No OCR call, no AI call** - the tokens are
already paid for, so this costs nothing but arithmetic.

Measured over the six Allison jobs on production: **9 product rows before, 354 after**. Over
1,094 cached pages of every template it touches 107 (9.8%) and makes **no page worse** - a page
without the symptom, and any failure, is returned exactly as it came.

Guards, so an ordinary page is never taken apart: three stacked columns side by side before a
band counts as a table (two is a label/value pair, which `structure_engine` already reads
correctly), values must be short (prose with line breaks is not a column), and a rebuild that
finds fewer rows than a column already listed is refused.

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
- **Extraction Corrections** (Super Admin) lists the fields operators keep correcting on many
  different jobs (default: 3 or more). Its **Fix** screen does four things:
  - asks the extraction model to suggest a better prompt from the AI-vs-corrected values;
  - tests a candidate prompt on recent corrected jobs, read-only;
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

## Where in the code
| What | Where |
|---|---|
| Extraction calls | `backend/app/core/extraction.py` - `extract_document_fields`, `extract_document_rows`, `extract_document_fields_from_images`, `extract_document_rows_from_images`, `field_spec` |
| The run | `api/v1/jobs.py` - `run_extraction`, `extract_job`, `_maybe_auto_extract` |
| Queue / hand-off | `core/extraction_queue.py` (`run_queued`, `submit_extraction`), `core/extraction_dispatch.py`, `core/extract_queue.py` |
| Parallel | `core/parallel_extract.py` (`Prefetch`, `workers_for`, `prefetch_page_ocr`), `core/parallel_ocr.py` |
| Pairing / fallback | `core/doc_sets.py`, `core/line_fallback.py` (`apply_line_fallbacks`) |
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
- **Use the large-job lane** (`large_job_lane`);
- **Read Excel by sheet** and the Excel ignore list (`excel_mode`, `excel_ignore_patterns`).

These settings are Super Admin only, because they change how every job of the template is read
and what it costs. The same settings also appear in Template Settings (Step 6) under
*Processing*.

## Settings
- Server (`.env`): `OPENAI_MODEL`, `VISION_ENGINE_MODEL`, `OCR_ENGINE`, `EXTRACTION_WORKERS`,
  `EXTRACT_QUEUE`, `PARALLEL_EXTRACT_WORKERS`, `PARALLEL_EXTRACT_MAX_TOTAL`,
  `PARALLEL_COMPUTED_WORKERS`, `PARALLEL_OCR_WORKERS`, `MONEY_CHECKS`.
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
