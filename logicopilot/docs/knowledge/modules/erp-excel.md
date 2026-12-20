---
title: ERP import Excel (building and editing)
category: modules
module: erp-excel
owner: Senthil
status: ready
summary: How a job's data becomes the ERP import workbook - sheets, columns, line items, invoice rows - and how the in-app ERP Excel editor replaces it.
---
# ERP import Excel (building and editing)

## What it does
Some ERPs (today SOFTLINK / LiveImpex for 4S) do not want fifty fields typed one by one - they
take a **bulk import workbook**. For a template set to Excel entry, Cargora builds that workbook
from the job's values, the ERP robot attaches it on the ERP's upload screen, and the ERP
imports it.

The same workbook is used for **Download as Excel**, for **GK2's Final Approve**, for the
**real ERP run** and for the **in-app ERP Excel editor**. There is one build, so they can never
disagree.

## How it works, step by step
1. **The template says what to build.** `TemplateGroup.entry_mode = "excel"` turns Excel entry
   on; `TemplateGroup.excel_config` describes the workbook (file name, source, sheets, columns).
2. **The job's values are collected** (`entry_values_and_rows`): one value per job-level field,
   and one value per product line for line fields. Each document's own reading is also kept
   under `label@@document`, so a column can read only from one document.
3. **The ERP column rules are applied to the config** (`erp_rules.effective_config`): a country
   column turns "POLAND" into "PL", a currency column turns "US$" into "USD" - only when certain.
4. **Auto ERP only:** empty mandatory values are filled with the best guess for the workbook
   (`auto_erp_complete.complete_for_erp`); the job keeps what was read and the job note lists
   every filled value.
5. **The pre-ERP check runs** when the workbook is going to the ERP (`erp_rules.pre_check`). A
   value the ERP would refuse stops the job here with a Fix card. Downloads and the editor still
   build, so the operator can see what is wrong. See the ERP rules page.
6. **An empty workbook is refused**: if every mapped column is empty, the build stops with a
   message instead of sending nothing.
7. **The workbook is written** (`build_for_job`), one sheet per plan, and named after the job
   reference.

### Two kinds of workbook
| Source | What happens |
|---|---|
| `template` | The customer's own workbook (the one the ERP already accepts) is opened. Its example rows are cleared and each sheet is written under its own header row. The layout the ERP matches on survives. |
| `blank` | A new workbook is written; column order is whatever the mapping says. |

### How many rows a sheet gets (scope)
| Scope | Rows | Example |
|---|---|---|
| `job` | Exactly one | GENERAL, SHIPMENT |
| `line` | One per product line (zero if the job has no lines) | ITEMS |
| `invoice` | One per invoice on the job | INVOICES |
| `fixed` | As many as the longest literal list in the mapping | STATEMENT, EXCHANGE_RATE |

A job-level field placed on a line sheet repeats down every row (the BE number belongs on every
line). On an invoice sheet, each row takes that invoice's own value.

### Where a column's value comes from
Each column in a sheet plan can carry:
- **`field`** - the template field it reads.
- **`from_document`** - read the field only from that document (e.g. pieces and gross weight
  only from the Air Waybill, never the invoice's "0").
- **`pick_by`** - another field chooses which field to read (e.g. the operator ticks whether the
  supplier is the shipper or the Sold By party).
- **`fallback_fields`** and a literal - a chain: the field first, then each fallback field, and
  the literal only as the last resort.
- **`value` / `values`** - a constant for every row, or one per row. A literal can contain
  `[[field]]` to insert a field's value.
- **Serials** - `#row` (ItemSrNo / InvSrNo) and `#invoice` (which invoice a line belongs to).
- **`transform`** - `leading_digits`, `code_in_brackets`, `sea_port_code` (column editor), or
  `country_iso2`, `currency_code`, `upper` (set only by ERP column rules).
- **`ai_map`** - map a value to a code from a list of options.
- **`max_len`** - cut the text to the column's width (e.g. General_Description takes 60
  characters).
- **`only_if`** - the column is filled only on rows where another field has one of the listed
  values, and left empty on every other row - e.g. NFEI_Category_Code is FTS only on a line
  whose Scheme Code is 99. The value is matched the way `show_if` matches it, so "99",
  "99-NFEI", "99:99-NFEI" and "99 (NFEI)" are all the same Scheme Code 99. Checked when the workbook is built, so changing that field on the
  job screen changes the column with it - and saving the watched field on the job screen also
  sets the column's own field on that line (FTS, or empty), so the screen shows the same. That
  screen sync is only for a column with a fixed value; a column that just sends a field when the
  condition holds (Buyer_Name / Buyer_Address / Buyer_City only when Buyer Other Than Consignee
  = Y) leaves the field on the job untouched.
  `{"field": ..., "filled": true}` instead fills the column only on rows where that field has any
  value (5WAY eRoyal: BASIC_DUTY_NOTIFICATION only on the lines that carry a basic-duty serial no).
- **`first_row_only`** - the value goes on the sheet's first row only, blank on the rest: freight
  on invoice 1 of a several-invoice job, so the ERP does not count it once per invoice (5WAY).
- **`job_date`** - a field every layout can use: the day the workbook is made (India time,
  dd/mm/yyyy), for an ERP's own job date (eRoyal GENERAL.JOBDATE). `job_reference` is the job's
  number the same way.
- **`required_if`** - the column's field is mandatory on the job screen only on rows where another
  field has one of the listed values (DBK Sr No only where the line's Scheme Code is 19), and
  optional on every other row. It follows the deciding field as the operator changes it.
- **`rows_only_if`** (a SHEET setting, not a column one) - a per-line sheet writes a row only for
  the lines meeting it, with no blank rows for the others: the DEEC sheet takes just the lines whose
  Scheme Code is 03 (Advance License). ItemSrNo keeps the line's own number, so each row still
  names the right product.
- **"Add row" sets** (a product-card group with `add_row_fields`, see Templates) - each extra set a
  line carries (Set 2, 3, ...) is one more row straight under the line's own row, on a line sheet
  that maps at least one of the set's fields. Every other column repeats the line's row (DEEC:
  InvSrNo, ItemSrNo, Regn No, Date, Export Item SNo, Export Qty); the set's fields take the set's values, through the column's
  own transform. Other line sheets (ITEMS) are unchanged.
- **`default_by`** - the column's field is SET on each line from another field on that line:
  Is_Reward_Item's "Reward Item" = `{"field": "Scheme Code", "in": ["99"], "then": "N", "else":
  "Y"}` (N for scheme 99, Y otherwise). Applied after extraction and again whenever the deciding
  field is saved; the operator may still change the field, and the column sends what it holds.
  When the deciding field sits on several documents (LUT / IGST on the invoice and the packing
  list), an operator's choice wins, then any reading; a blank copy never decides. Sea / Air Export
  Marks & Nos: `{"field": "LUT / IGST", "in": ["IGST"], "then": "<RODTEP text>SUPPLY MEANT FOR
  EXPORT WITH PAYMENT OF IGST", "else": "<RODTEP text>"}` - LUT or blank gets the RODTEP text.

  It may also be a **list** of those rules, read in order: the first rule whose condition is met
  gives its `then`, and when none is met the **last** rule's `else` answers. One rule on its own
  behaves exactly as it always did. Marks & Nos uses the list - the NFEI declaration when a line
  is on Scheme Code 99, otherwise the RODTEP / IGST wording (see Scheme Code 99 (NFEI) exports).

  A JOB-LEVEL field decided by a PER-LINE one (Marks & Nos by Scheme Code) follows the rule
  `show_if` uses: any line of the same invoice set matching is enough.
- **`fill_from`** - a list of fields the column's own FIELD is filled from, in order, wherever
  the documents left it empty: Sea / Air Export's `GR_RBIWaiver_No` takes `invoice number` and
  `GR_RBIWaiver_date` takes `invoice date`, because hardly any exporter prints an EDF / RBI
  waiver and 4S file the invoice's own number and date there. Unlike `fallback_fields`, which
  only ever reaches the spreadsheet, this writes the **field**, so the box on the job screen
  shows exactly what the workbook will send instead of reading "not found". Deliberately timid:
  only where the reading is blank AND no operator has ever touched the box, and it writes the
  reading rather than a correction - so nothing gets an "edited" badge, clearing the box is not
  overruled on the next save, and a document that does print a waiver always wins. Applied after
  extraction and again when a field is saved (the waiver boxes are hidden until the Scheme Code
  is 99, so on a job whose scheme the operator changes they first appear after that save).
- **`country_from`** - the column's code takes its first two letters from another field's
  country: Air Export's Discharge_Port_Code = Discharge Country's code + the airport's 3-letter
  code (KR + ICN = KRICN; change the country to DE and it becomes DEICN). Read when the workbook
  is built; on the job screen the port box's code in brackets is rewritten the same way after
  extraction and whenever the country or the airport is changed. No sure country: the code is
  left as it is.

### How cells are written
- Everything is written as **text**: leading zeros ("007") and container numbers must not turn
  into numbers.
- A value starting with `=`, `+`, `-` or `@` is written as text, never as a formula.
- An empty value leaves the cell **truly empty**. An empty-string cell made the ERP refuse the
  file ("Entry should be of 2 characters" on a column meant to be blank).

### Invoice of each line
Documents are paired on their invoice numbers and every line carries the invoice set it came
from, so InvSrNo on ITEMS is correct on multi-invoice jobs. With nothing to say otherwise, a line
belongs to invoice 1 - never a guess.

## The ERP Excel editor
- On the job screen, the operator can open the job's ERP workbook in the app
  (`ErpExcelEditor`): every sheet as a grid, editable like a spreadsheet (range select, drag to
  fill, number series, copy / paste with real Excel, undo / redo).
- The header row is locked (the ERP maps columns by it); a sheet only has the columns its
  headers define.
- **Save** keeps the edited copy as the job's workbook. From then on Download and the real ERP
  import use it, until **Reset to generated**.
- Field corrections made after the save are **not** in the edited copy until it is reset; the
  screen says so.
- The workbook cannot be changed while the ERP entry is running, or once the ERP has the job.
- Each save and reset is recorded in the job history.
- While an edited copy exists, the pre-ERP rule check is skipped (the hand-edited file replaces
  the generated one).

## The supplier on the entry comes from the INVOICE

`INVOICES.Supplier_Name` and `INVOICES.Supplier_Address` read the invoice's own **`shipper`**
and **`Shipper Address`** (12 Dec 2026). Until then they read `Supplier Name` /
`Supplier Address`, which are marked on the **Bill of Lading** - so the entry was filed with
the BL's shipper while the invoice's was read, shown on the job screen, and used by nothing.

The two are not interchangeable. Measured across production import jobs that carry both:

| | jobs |
|---|---|
| invoice and BL agree | 358 |
| **they disagree** | **551** |

Most differences are spelling (`SEALED AIR (CHINA) CO., LTD.` against `CO.,LTD.`), but some
are a different legal entity altogether - MAA/AI/35896's invoice says
`VISHAY INTERTECHNOLOGY ASIA PTE LIMITED` where its BL says `Vishay Hong Kong Limited`, and
MAA/AI/37625's says `ALTERA SEMICONDUCTOR TECH INC.` in San Jose where its BL says
`ALTERA SEMICONDUCTOR TECHNOLOGY (M)` c/o a DHL warehouse in Malaysia. The declaration is made
from the invoice, so the invoice is what goes.

`ITEMS.MFG_Name` / `MFG_Address` are deliberately **left on the BL**: MFG is the
*manufacturer* of the goods on that line, a different party from the supplier.

The BL's `Supplier Name` / `Supplier Address` are still read, and still shown - they are what
the cross-document check compares the invoice against.

### Three lines of 100, and never two addresses joined

The ERP holds that address as **three lines of 100 characters**, so the `Shipper Address`
prompt now asks for at most 3 lines, none over 100, **300 in total**, and for ONE address -
the shipper's own.

The cap is not arbitrary: 1,221 of 1,231 addresses read so far are already under 165
characters, and the ten that are not turned out to be **several addresses run together**
rather than one long one. The worst, 540 characters on MAA/AI/37546, was the shipper's own
91-character Taipei address followed by five other offices printed elsewhere on the page -
Zhuhai, two in Hong Kong, Singapore and Kowloon. BLR/AI/3915's 205 was two addresses. A
genuine `c/o` line is part of the address and stays.

## Business rules
- **Everything fails loudly.** A wrong figure in a customs import is worse than a job that
  stops, so a missing template file, a renamed sheet or an unmapped workbook raises an error
  instead of producing a plausible-looking file.
- **Renaming a field updates the Excel mapping** (`rename_field_in_excel_config`), otherwise that
  column would silently go out empty on every job.
- **Download is always rebuilt fresh** from the job's current data, never a cached copy.

## Where in the code
| Area | Code |
|---|---|
| Building the workbook | `backend/app/core/excel_entry.py` - `sheet_plans`, `_rows_for_plan`, `_picked_field`, `_literals`, `invoice_of`, `_write`, `build_for_job`, `read_headers`, `describe` |
| Job values for the build | `backend/app/api/v1/jobs.py` - `entry_values_and_rows`, `_build_job_excel` |
| Download / editor endpoints | `backend/app/api/v1/jobs.py` - `download_job_excel`, `open_job_excel`, `save_job_excel`, `reset_job_excel` |
| Edited copy | `backend/app/core/erp_excel_edit.py` - `edited_file`, `locked_reason`, `use_edited_or_build`, `read_sheets`, `save_sheets`, `reset` |
| Rule conversions | `backend/app/core/erp_rules.py` - `effective_config` |
| Auto ERP fill | `backend/app/core/auto_erp_complete.py` - `complete_for_erp` |
| Editor screen | `frontend/src/pages/jobs/ErpExcelEditor.tsx` |
| Mapping the sheets | Template wizard ERP Entry step (`frontend/src/pages/super-admin/template-wizard/TemplateCreationWizard.tsx`) and onboarding Step 1 Live template panel (`frontend/src/components/onboarding/LiveTemplatePanel.tsx`) |

## Settings
- Template: `entry_mode`, `excel_config` (inside it: `source`, `file_name`, `sheets`, `scope`,
  `header_row`, `columns`), `erp_column_rules`.

## Design decisions
- **One build for every use** (download, GK2 approval, ERP run, editor) so a fix can never land
  on only one path.
- **The edited copy wins until reset** (agreed 2026-11-19); no database column - the file
  existing is the switch.
- **Rule conversions are kept out of the column editor's list** (`_RULE_TRANSFORMS` separate from
  `_TRANSFORMS`), because the column editor validates against its own list.
