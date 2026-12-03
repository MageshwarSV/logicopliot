---
title: Reference documents (DEEC declaration)
category: modules
module: templates
owner: Mageshwar
status: ready
summary: A field whose value calls for a supporting document - Scheme Code 03 needs the DEEC declaration - finds that file in the job's Unclassified pile, reads it and fills the related fields, with no document slot or label on the template.
---
# Reference documents

## What it does
Some values need a supporting document that is not one of the template's documents. On 4S Sea and
Air Export, a product line on **Scheme Code 03** (Advance Licence - also 41, 50, 71, 80) needs its
**DEEC details**, and those come in a *DEEC declaration* the exporter sends beside the pre-alert -
an Excel workbook, a PDF or a scan. It lands in **Unclassified** because the template has no slot
for it.

With a reference document set on the deciding field (Scheme Code), Cargora:
1. finds the file in Unclassified by its **file name** or its **content** (Excel, PDF and image
   pages alike; Excel is read first and is the primary source, the others fill gaps);
2. has the AI read it and fills that line's fields - the once-per-line ones (DEEC Regn No, Date,
   Export Item SNo, Export Qty) and **Set 1, 2, 3 ...** of the group's "Add row" fields (one set
   per import item);
3. marks the file **"Used for Scheme Code (DEEC declaration)"** in Document Capture - it stays
   there to view and can still be assigned by hand;
4. counts it on the **Billing** page with the job's used pages instead of its unclassified ones
   (a PDF / image page each; an Excel workbook one page per sheet, as it was billed on arrival -
   nothing is billed twice).

## When it runs
- When an operator saves the deciding field with one of its values (e.g. changes Scheme Code to
  03) - for that line, before the screen reloads.
- After a job is read, for every line the document itself put on such a scheme (before Auto ERP
  Submission).

A line that already has any of these values (read before, or typed) is not read again, and a value
the operator typed is never overwritten. With several export products, a DEEC entry goes to the
line whose invoice item number it names; a declaration with one entry fills every line on the
scheme.

## Setting it up
Super Admin > template > field settings of the deciding field > **Reading & prompts** > "Read a
supporting document from Unclassified ...": document name, the values that call for it, file
name keywords (any one), content keywords (and how many must appear), the product-card group it
fills, and one line per field `FIELD_LABEL = what to take from the document`. Which fields repeat
per set is that group's `add_row_fields` (see Templates). Stored as `FieldMark.reference_document`.

## Code
`app/core/reference_document.py` (finding, reading, filling); `used_for` on Unclassified pages and
files; `billing._reference_doc_pages`.
