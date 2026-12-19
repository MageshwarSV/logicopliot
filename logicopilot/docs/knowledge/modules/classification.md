---
title: Document classification
category: modules
module: classification
owner: Senthil
status: ready
summary: How every page of an incoming mail or upload is matched to a template document slot, what happens to pages nobody can place, and how a job is re-classified.
---
# Document classification

## Reading the invoice number off the page itself

Splitting a pack depends on reading the invoice number from each page, and the text can fail
to give it two ways: the page is a **scan** with no text at all, or it has text under a
**label nobody taught us**. Both end the same way - no number, no boundary, several invoices
filed as one.

So when the text yields **no invoice number at all**, each page is shown to the vision model -
the same one that reads these pages for extraction anyway - and asked only "what invoice
number does this page print?". The answer is handed back as that page's text
(`Invoice No: <number>`), and the split, the grouping and everything after them work exactly
as they do on a PDF with text (`scanned_invoice_numbers.fill_scanned_page_texts`).

This used to run **only when every page was blank**. From 12 Dec 2026 it runs whenever the
text cannot tell the pages apart, which is what closes the label problem for good: a new
customer with a new way of heading their invoice needs no new pattern.

**A document whose text already names a number is never asked, and costs nothing.** Measured
on production: of 904 multi-page Invoice / Packing List documents, **245** name a number in
their text and are left alone; **146** are blank scans; **512** have text that yields nothing.
A genuine multi-page invoice printing its number on page 1 only is in that first group - one
number found means the text has answered.

**It costs nothing.** The number is not asked for in a call of its own - it rides along in
the per-page classification call, which already shows that same picture to the model and
already returns JSON, exactly as `page_turn`'s own turn question does. A few more words in an
answer we pay for anyway.

The answer is written beside the page picture (`page_3.png.invoiceno.txt`, the same shape as
`page_turn`'s sidecar) and read back when the split needs it. A page classification could not
answer for - and only such a page - still costs one small call, so the ordinary job adds
nothing at all.

Nothing is ever split on a single number: two DIFFERENT numbers must be read before a document
is cut, so a failed or unanimous reading leaves it whole.

### The OCR tokens must not override what the images read

`page_invoice_number` tries the page's TOKENS before its text, deliberately: a layout can tell
a label from the value printed under it, which a flat word stream cannot. That is right
everywhere except one place.

When the numbers had to be read off the page **images**, it is precisely because the text -
and therefore those same tokens - could not read them. Handing the splitter both let the
broken layer win.

**JOB-EFFF88, 14 Dec 2026.** The images read every page correctly:

```
15,16 -> 121016524   17,18 -> 121016525   19,20 -> 121016526   21,22 -> 121016527
23,24 -> 121016528   25,26 -> 121016529   27,28 -> 121016530
```

Two pages per invoice, all seven right. The split still came out
`[[15,16,17],[18],[19],[20]...]`, so every 2-page invoice from the third onwards was cut in
half and the job carried each invoice **twice** - one document holding the value, one empty.
The customer saw it.

So all three places that run the split now pass **no tokens** once
`fill_scanned_page_texts` has had to answer from the images. Measured read-only across
production: **257** documents whose text answers are untouched, **451** give the same answer
either way, and **223** are documents where the tokens were changing the grouping - those now
follow what the page images read.

## "CI NO" is an invoice number

An attachment holding several invoices back to back is split into one document per invoice,
wherever the number printed on the page changes (`split_claim_pages_by_invoice_number`). That
only works if the number can be read, and the labels it knows are listed in `INVOICE_LABELS`.

An Altera / Flex commercial invoice heads its number **`CI NO`**, which was not among them -
and on those pages it is the only thing saying which invoice this is. So a pack read as ONE
invoice: the header off page 1 and the line items off every page.

Live on **MAA/AI/37725** (12 Dec 2026, raised by the customer): one three-page attachment held
invoices **227300, 227301 and 227302**. It reached the ERP as invoice 227300 carrying
**31,760.64** of goods against the **6,984.00** that invoice actually prints - all three
invoices' items filed under the first one's number.

`CI NO` / `CI Number` are now read, in both the layout pass and the flat-text pass, and
deliberately **after** the ordinary `Invoice No` - a page printing both still answers with its
`Invoice No`, exactly as before.

Measured read-only across production before it shipped: of **757** multi-page Invoice and
Packing List documents with readable text, **751 group exactly as they did** and **6 split
differently** - every one of them a `PEN - ORIGINAL 3 (FOR SHIPPER)` pack
(MAA/AI/37725, 37625, 37626, 37477). A page carrying no number of its own still joins the
invoice before it rather than starting a phantom one.

## What it does
A pre-alert usually arrives as a pile of files: invoices, packing lists, a waybill, a freight
certificate - sometimes all in one PDF, sometimes one file per document. Classification decides,
**page by page**, which **document slot** of the job's template each page belongs to (Invoice,
Packing List, Air Waybill, Freight Certificate …). Only after that can
[extraction](extraction.md) read the right fields from the right document.

If Cargora cannot place a page with confidence, the page goes to **Unclassified** on the job.
It is never thrown away. The operator drags it onto the right slot, and the classifier learns
from that.

## How it works
1. **Pick the classifier for the mode.** `classifier_module(group.mode)` loads one of four
   independent modules: Air Import, Sea Import, Air Export, Sea Export. A mode with no module of
   its own falls back to Sea Import.
2. **Drop junk pages.** Terms-and-conditions pages are removed by fixed pattern rules
   (`page_filter.py`), on any of three independent grounds: the page carries enough **carrier
   terms phrases**; its **shape** is a terms page (long, almost digit-free, dense with legal
   phrasing and numbered clause headings); or its own **title** announces it
   ("TERMS AND CONDITIONS OF SERVICE") on a long, digit-free page. The third exists because a
   freight **forwarder's** service terms are written in Title Case with the clause headings
   inline, which neither of the first two recognises. Pages that match a Super Admin's
   **Filter Pages** reference page are removed too (`custom_page_filter.py`). All of it is
   plain text comparison, not AI, so the result is the same on every run. A dropped page is
   not lost - it goes to the job's **Not Required / Unclassified** tray, and the filter never
   drops every page of a document.
3. **Build the candidates.** Each template slot is described to the AI by:
   - its name and document type;
   - a built-in hint for that type (also recognised from the slot's name, even when misspelt -
     "Fright Certificate" counts as Freight);
   - its field list;
   - the text of the slot's sample document;
   - **classifier samples** learned from pages operators placed by hand.
4. **Ask the AI.** The reader depends on the platform's `extraction_engine` setting:
   - `document_text` - the AI reads each file's OCR text (`classify_document`);
   - `page_images` - the AI looks at the page images. With per-page vision, every page is
     judged on its own (`classify_pages_from_images`) in three passes:
     1. each page alone; the answer must clear the confidence bar;
     2. pages still unsure are asked again, told what the page before them turned out to be
        (this catches continuation pages);
     3. a keyword signature in the page's own text places a page that is still unplaced, or adds
        a second type to a page (an "invoice cum packing list").
   Every match must come with **evidence** - the words that decided it. A match without
   evidence is dropped.
5. **Weigh all files together.** `assign_documents_detailed` looks at every file of the mail or
   upload at once. A slot goes to the most specific claimant, so one invoice cannot fill both
   the Invoice and the Packing List slot.
6. **Combined documents.** A deterministic keyword check adds a second type the AI missed when
   the page plainly carries it (for example, "SHIPPING INVOICE CUM PACKING LIST").
   **Sea Export, also from the page title** (since 19 Dec 2026): the page-image reader also
   returns the page's printed title on the same call. A title naming both an invoice and a
   packing list ("EXPORT INVOICE CUM PACKING LIST", "INVOICE & PACKING LIST") puts the page in
   both slots, and its untitled continuation pages with it. This is what catches a **scan with
   no text layer** (production reads only a PDF's own text, `OCR_ENGINE=pdftext`), where the
   keyword check sees nothing - Schwing Stetter's scanned invoice went to Invoice only and the
   job sat in Missing Documents (18-19 Dec 2026). A title that only refers to an invoice
   ("PACKING LIST - INVOICE NO 123") does not count, and a separate packing-list file in the same
   mail still wins the Packing List slot. Code: `classifier_sea_export.classify_pages_from_images`
   (pass 3), `classifier_common.title_is_invoice_and_packing_list`.
7. **A page that bills for the shipping is freight, and nothing else.** A freight forwarder's
   own "Tax Invoice" honestly carries both signatures - it is headed Tax Invoice with an
   invoice number and date, and it itemises air freight charges, customs clearance, delivery
   order fees and pickup fees. Such a page is never also offered to the Invoice slot, so the
   real commercial invoice keeps Invoice 1. This only applies where the forwarder signature is
   unmistakable (several of its service charge markers, not one): a **CIF goods invoice carries
   one freight line and stays an Invoice**, and a tax invoice with no freight charges on it is
   an ordinary invoice as before.
7. **Place the pages.** Pages are split or merged into the job's documents. Several invoices in
   one file become several rows in the Invoice slot. A second copy of the same document (the
   same content arriving in two attachments) is skipped.
8. **Unclassified.** Every page is staged as an `UnmatchedUploadPage` **before** classification
   runs. Pages that end up placed are removed from that list, and the rest stay visible on the
   job. Unplaced Excel sheets are kept as `UnclassifiedFile` rows.
9. **Excel by sheet** templates classify each sheet from its cell text, **after** the PDFs and
   separately from them, so sheets never change where PDFs land (see [Email intake](email-intake.md)).

### Which customer? (shared inboxes only)
Before slot classification, a mailbox that serves several templates must first find the right
**template**. `identify_customer` gives the AI each template's identifying values (consignee,
importer, IE code, GSTIN, branch) and asks which one the documents name. The rules are strict:
- the documents decide, not the email wording or the sender address;
- a shipper or supplier name does not count;
- if nothing matches, the answer is empty;
- if several templates fit equally, all of them are returned.
In both of the last two cases the mail goes to **Pending Mail** for a person to decide. A
mailbox routed to one template skips this step.

### Fixing a wrong placement
- **Assign an Unclassified page** - the operator drags it onto a slot
  (`assign_unclassified_page`). The page becomes a real document of that slot, and its text is
  remembered as a classifier sample for that slot (`document_samples.remember`).
- **Move or upload into a slot** - uploading a file straight into a slot also teaches the
  classifier. Deleting a misfiled document and uploading it into the right slot is the
  strongest signal of all.
- **Re-classify documents** (Super Admin only, `reclassify_documents`) - runs classification
  again on the job's own files, as if they had just been uploaded. This is destructive: existing
  documents **and every operator correction** on the job are wiped, then extraction runs again.
  It is meant for recovery after a classifier fix, not for daily use. It is refused while the
  job is extracting.

## Business rules
| Rule | Why |
|---|---|
| Each mode has its own classifier module | Tuning Air Import can never break Sea Import - they are not the same code |
| A page with no OCR text is not sent to the AI to guess (text engine) | A guess with nothing to quote as evidence must not file a document |
| A match needs evidence | "Contains a packing list" is very different from "looks a bit like one" |
| Confidence bar for page images (`VISION_CLASSIFICATION_CONFIDENCE_THRESHOLD`, default 0.75) | Low-confidence pages go to Unclassified instead of the wrong slot |
| Keyword checks are per page, never per file | A whole-file check once put all 13 pages of an attachment into one slot |
| Unclassified pages are staged before classification | If classification fails half way, nothing disappears |
| Customer identification returns nothing rather than the closest match | A wrong match files a customs declaration against the wrong company |
| A freight forwarder's "Tax Invoice" for air freight charges (no goods lines) is Freight | It bills for the shipping service, not the cargo |
| Assigning an Unclassified page is not billed again | The page was billed when it was OCR'd |
| Re-classify is billed as a re-run | It sends pages through OCR/AI again |
| An AI outage is not recorded as "no match" | The mail is retried later instead of being lost |
| A number printed after another identifier's label (ACK, ARN, IRN, LUT, GSTIN, PAN, IEC, EORI) is never read as the invoice number when splitting a file into invoices (since 2026-12-04) | JOB-639C32: page 1's "ACK No" and pages 2-5's "ARN No." (letter of undertaking) were read as two different invoice numbers, so one 5-page invoice was cut in two. Checked on 1,710 real pages: only that supplier's pages (and one more, to its real number) read differently (`doc_sets._labelled_as_other_id`) |
| A page headed PACKING LIST (and not "... invoice ... packing list") is not also placed as an Invoice (since 2026-12-04) | JOB-639C32 / JOB-7ED5FC: the packing list's first page repeats the invoice header and carried the Invoice keyword signature, making a phantom extra invoice (`classifier_common.headed_packing_list_only`) |
| A page scanned sideways or upside down is turned upright in the job's copy (since 2026-12-03, mail and Smart Upload) | MAA/AI/36014: 8 sideways Vishay invoices read the right invoice number 7 times in 24; upright, 24 in 24. The per-page classification call also answers how many degrees the page must turn (`page_turn.TURN_QUESTION`, no extra call); a free pixel check (`page_turn.lines_run`) must agree, else nothing is turned. When the pixel check cannot tell and the AI calls the page sideways, the page gets a **second look** (since 19 Dec 2026, `page_turn.second_look`): shown turned a quarter, the AI again only says upright or upside down - one small extra call, only for those pages. MAA/AI/37566: 4 of 8 sideways Vishay invoices were "cannot tell", stayed sideways, and two invoice numbers came out wrong (681999G47, 6828007815); with the second look all 8 turn and read right, and 24 other customers' "cannot tell" pages gave no wrong turn. The turn is set on the page of the job's own PDF before its pictures are drawn, so field reading, preview, print and re-extract all see it upright; the mail's original attachment is untouched. Not yet for a file uploaded straight into a slot (no classification there) |

## Where in the code
| What | Where |
|---|---|
| Module picker, AI-outage error, customer identification | `backend/app/core/classifier_common.py` - `classifier_module`, `AIServiceUnavailable`, `identify_customer` |
| Per-mode classifiers | `core/classifier_air_import.py`, `classifier_sea_import.py`, `classifier_air_export.py`, `classifier_sea_export.py` - `classify_document`, `classify_document_from_image`, `classify_page_image`, `classify_pages_from_images`, `assign_documents_detailed`, `_augment_combined_document_claims` |
| Sideways / upside-down pages | `core/page_turn.py` - `TURN_QUESTION`, `lines_run`, `record`, `second_look`, `turns_for`, `turn_document`; applied where the job document is saved (`email_puller`, `jobs._classify_and_place_files`, `pending_mail`) |
| Learned samples | `core/document_samples.py` - `remember`, `for_slots` |
| Slot sample text | `core/email_puller.py` - `_slot_reference` |
| Terms pages / admin filter pages | `core/page_filter.py`, `core/custom_page_filter.py`; API `api/v1/custom_filter_pages.py` |
| Smart Upload / re-classify core | `api/v1/jobs.py` - `_classify_and_place_files`, `smart_upload`, `reclassify_documents` |
| Unclassified | `api/v1/jobs.py` - `assign_unclassified_page`, and the unclassified-files assign endpoint; models `UnmatchedUploadPage`, `UnclassifiedFile` in `models/job.py` |
| Debug tool | `api/v1/classifier_test.py` (Super Admin; uses the Sea Import module) |
| Screens | Filter Pages `pages/super-admin/FilterPagesPage.tsx`; classifier samples on Template Settings (Step 6) |

## Settings
- Platform: `extraction_engine` (`document_text` or `page_images`) - picks the reader for
  classification as well as extraction.
- Server (`.env`): `OPENAI_MODEL`, `VISION_ENGINE_MODEL`, `VISION_CLASSIFICATION_CONFIDENCE_THRESHOLD`,
  `OCR_ENGINE`, `EXTRACTION_WORKERS` (classification shares the extraction worker cap).
- Per template: the slots themselves (name, document type, required), slot samples, classifier
  samples (can be removed on Template Settings when one was learned from a wrong page).

## Design decisions
- **Four copies, not one shared classifier** - chosen for isolation between modes, at the cost
  of duplicated code. Only the code that runs before the mode is known is shared.
- **Learn from the operator's own placements** - wording alone hardly separates shipping
  documents, because they all quote each other. How one customer lays out their papers does
  separate them, and every manual placement is a free, correct label.
- **Classification shares the extraction worker cap** - on 2026-11-03, uncapped classification
  calls held database connections open and the site stopped answering.
