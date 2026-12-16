---
title: Templates & fields
category: modules
module: templates
owner: Senthil
status: ready
summary: What a template is - mode, document slots, fields, display labels, template-wide settings, renaming and the naming standard - and why template configuration is set per environment.
---
# Templates & fields

## What it does
A **template** (in the code: a *template group*) is the full recipe for one customer workflow.
It says:
- which documents a job of this kind has;
- which values to read from each document;
- how each value behaves on screen;
- how the job reaches the ERP.

Every job belongs to exactly one template. Cargora is one engine configured per customer, and
the template is where most of that configuration lives. That is why behaviour belongs in the
template, not in code.

## The parts of a template
| Part | What it is | Table |
|---|---|---|
| **Template group** | The template itself: name, tenant, mode, status (`draft` / `ready`), template-wide settings | `template_groups` |
| **Mode** | The transport mode, e.g. Air Import, Sea Import, Air Export, Sea Export (full list in `core/modes.py`). Picks the classifier module and is checked against the tenant's allowed modes | `template_groups.mode` |
| **Document slot** | One document of the template: Invoice, Packing List, Air Waybill, Freight Certificate … - with a name, document type, order, *required* flag, *manual entry when missing* flag and a sample file | `template_documents` |
| **Field (box)** | A value read from one document (a box drawn on the sample). Has an internal `label_name`, prompt, caption variations, format hint, multi-value (product line) flag, validation, dropdown options, width and order | `field_marks` |
| **Computed field** | A value not boxed on a document: `hardcoded`, `ai`, `lookup` or `composite` | `custom_fields` |
| **Cross-document check** | Two fields that must hold the same value | `cross_doc_links` |
| **Reference values** | Lookup tables a field reads (ports, importer branches …) and learned answers | `custom_field_reference_values` |

## How it works
1. **Create.** A Super Admin creates a template for a tenant and picks its mode
   (`template_groups` create endpoint), or copies an existing one (`duplicate_group`) - in the
   same tenant or into a new tenant.
2. **Onboard.** Customer Onboarding Steps 0-6 fill it in:
   - ERP field mapping;
   - document mapping (boxes);
   - prompts and testing;
   - field configuration;
   - Screen Designer (layout);
   - Template Settings & Go Live.
   Each setting has one owner step (see the onboarding pages).
3. **Make live.** Finalising sets the status to `ready`, which makes the template usable for jobs.
4. **Route mail.** A mailbox on the Email Puller screen is routed to the template, so its mail
   becomes jobs of this template.
5. **Run.** Every job uses the template's slots for [classification](classification.md), its
   fields for [extraction](extraction.md), and its labels and layout on the job screen.

## Display labels - the only source of field names on screen
- `label_name` is the field's internal key. The Excel builder, ERP rules, ERP robot and built-in
  behaviours all work on it. A label never changes it.
- `display_label` (on `field_marks` and `custom_fields`) is what the operator sees. The job screen
  shows `display_label`, or the bare `label_name` if no label is set (`fieldLabelOverride` in
  `JobRunPage.tsx`).
- Labels are set in onboarding or Screen Designer. **Never hardcode a label in code, and never
  take labels from an Excel file.** The old hardcoded label lists were copied into each
  template's `display_label` and removed from the code on 2026-11-28
  (`deploy/oneoff/move_ui_labels_to_template.py`).
- Some `label_name` values switch on built-in behaviour (quotation fields, CTH lookup, GSTIN
  rule, insurance, ports …). Template Settings lists them under *Built-in field names*. Renaming
  one turns that behaviour off for the template.

## Template settings (template-wide)
Set on Template Settings (Step 6) or on Document Processing:
- **Documents:** name, type, required, manual entry, order, sample.
- **Mail intake:** routed mailboxes, zip passwords.
- **Processing:** `auto_extract`, `large_zip_hold`, `large_zip_mb`, `large_job_lane`,
  `excel_mode`, `excel_ignore_patterns`.
- **Air pre-alerts:** `prealert_shipments`.
- **Importer:** `importer_requires_gstin`.
- **Customs:** `use_customs_tariff` (the tariff must be uploaded first).
- **ERP:** `entry_mode` (`fields` or `excel`), `excel_config`, `erp_column_rules`, ERP scripts,
  Auto ERP Submission.
- **Rules:** `ruling_prompt` (which documents a job really needs), cross-document checks,
  Combined Description, material master, reference tables.
- **Classifier samples** and **prompt history**.

### Show a field only for some values (`show_if`)
A field's settings (Screen section, "Show only when") can make it depend on another field:
`{"field": "Scheme Code", "in": ["19", "21", "RD"]}` - on Air Export the DBK fields and Marks & Nos
show only when the Scheme Code is 19, 21 or RD (RoDTEP).
- On the job screen the field and its heading are hidden unless the deciding field holds one of
  the values. A product-line field follows its own line - on its own invoice first, since two
  invoices on one job can share the same line number; a job-level field shows when any line
  (or the job) matches. Changing the deciding field shows / hides it straight away.
- Hidden = empty: never mandatory, never blocks Submit, and its ERP Excel cell is blank. Its
  stored value is kept, so switching back shows it again.
- The Screen Designer always lists the field, tagged "shows when ...".
- Code: `app/core/show_if.py`; the Excel picks it up through `erp_rules.effective_config`.

### "Add row" on a product-card group (`add_row_fields`)
A Screen Designer product-card group may list `add_row_fields` (set through the API): those of its
fields an "Add row" button under the group repeats as Set 2, 3, ... on each product line. The
group's other fields are filled once per line and sit on top; the repeating ones show in a "Set 1"
box shaped like the added sets. On Sea/Air Export the DEEC Details group repeats
Item SNo Part C, Item Type, Description, Quantity and Unit; Regn No, Date, Export Item SNo
and Export Qty are filled once per line. Set 1 is the group's own boxes; the extra sets are
saved on the job (`Job.line_extra_sets`, keyed by the group's title - renaming the group loses a
job's extra sets) and each becomes its own Excel row (see ERP Excel). Endpoint:
`PUT /jobs/{id}/line-extra-sets`.

### A product-line field added after a job was read
A job only shows the fields it holds a box for, and the boxes are made when its documents are
read. When a job is opened, any product-line field the template gained since (the DEEC fields
for scheme 03) gets an empty box on every line the document already has, so it shows - and its
"Show only when" works - without re-reading the document. Only fields with no box at all on that
document are added; nothing is changed or removed. Not done for jobs still being read, completed
jobs or duplicates. Code: `jobs._backfill_new_line_fields`, run by `GET /jobs/{id}`.

### Hiding a field from the job screen
A document's Screen Designer layout can list fields under `hidden` (set through the API, e.g.
"LUT No" on Sea/Air Export). Those fields are still extracted, saved and sent to the ERP - they
just never show on the job screen, not even under "Other", and a hidden document field's
cross-document check is skipped on Cross Docs Verification (the link itself is kept). Placing a
hidden field in a section or on the product card shows both again. Saves from the Screen Designer
page keep the list.

### Combined Description per ERP importer / exporter
The job screen's Combined Description Configuration remembers one format per **ERP party**: the
job's `ERP Consignee Name` - the ERP importer on the imports, the ERP exporter on Sea/Air Export
("ERP Exporter Name"). Not the document's consignee: one customer prints its name many ways, the
ERP master has it once (2026-12-01). Formats saved earlier under a document consignee name are
moved onto the ERP name(s) their jobs were matched to the first time the screen or a job reads them
(`_rekey_composite_defaults`). Each template keeps its own formats (Sea Import, Air Import, Sea
Export and Air Export are separate). The picker is named from the template - "ERP Importer" /
"ERP Exporter", from its ERP Excel column - and searches the whole ERP list (the ERP Consignee
Name master), with the ones that have a saved format listed first. Save & Apply saves for that
party only; a party with no saved format gets the template's own format, which 4S keeps at the
description only. The screen opens on the template's own combined
field whatever it is called ("Combined Description" on the imports, "Combined Product
Description" on the exports).

**Per branch (2026-12-09).** Beside the importer / exporter is a **Branch** list: "All branches"
plus that party's active branches from ERP Master Data (a ✓ marks the ones with a saved format;
"(this job)" marks the open job's branch). A job picks its format by its own `ERP Importer Address
/ Branch Code`: that party + that branch first, then that party + All branches, then the
template's format. Every format saved before branches existed is an All branches one, so it keeps
applying to every branch. A branch with no format of its own opens on the one it uses today.
Changing the ERP importer / exporter or its ERP branch on the job screen rebuilds the job's
Combined Description with the format of the new pick straight away (a bill entered under the wrong
branch and moved to the right one takes that branch's format); a line someone typed by hand keeps
its text.

**Re-read of a job Auto ERP has sent (2026-12-16).** Auto ERP's own picks (ERP importer, its
branch, the quotation) are saved as the job's reading, so a Re-run empties them. When the re-read
ends, the empty ones are picked again the same way Auto ERP picked them, and the Combined
Description then takes that importer's format again. A pick someone made by hand is kept. Before
this, MAA/AI/38302 went to the ERP with the Flextronics format and was then re-read: the job
screen showed no importer and the bare invoice description on every line.

**Settings > Combined Descriptions (2026-12-14).** Every saved format of the company in one list:
importer / exporter (with its Shipment Type and branch under the name), the format (each piece and
the text between), a **Sample** - the format on the first product line of that party's latest job
("No job yet" when there is none) - and when and by whom it was last saved. Each person sees only the templates they work on - the same access
as their jobs list (operator: assigned Shipment Types, else assigned templates, else all; Manager:
assigned templates; Tenant Admin: all). Tiles count the formats per Shipment Type; filters:
Shipment Type (only theirs), Importer / Exporter (type to search), Branch (a branch, or the
All branches formats) and a free search over the name, the format and the sample; 10 / 25 / 50 per
page. The configuration screen's palette has a field search; the format is built from compact
pieces (field or fixed text, the separator chip between two pieces) with a Live Output (Sample). *Add* (pick the Shipment Type when there are several; the importer box then only searches - the
saved ones are already on the page) and *Edit* (or a click on the row)
open the same Combined Description Configuration screen as the job screen, Edit on that party and
branch. *Delete* asks to confirm first and is for the **Tenant Admin and Manager only** - a format
is used on every new job of that party; operators add and edit. After a delete, new jobs use the
party's All branches format (for a branch one), else the template's; jobs already open are not
changed. Where it is: operators - a **Settings** group below Workspace (also in the jobs tab of a
Tenant Admin / Manager); Tenant Admin - Administration > Master Data; Manager - Operations.

## Rename and the naming standard
- **Rename** (All Templates > ⋯ > Rename, `rename_group`; Super Admin or the tenant's own Tenant
  Admin) changes only the name. Jobs, fields, scripts and assignments point to the template by
  id, so nothing moves and job history is untouched.
- The server refuses an empty name, and refuses a name another template of **the same customer**
  already uses (not case-sensitive). Two templates with the same name could not be told apart in
  user assignment, mailbox routing or reports.
- **Naming standard** (checked as you type, advice only):
  - start with the shipment mode, e.g. `Air Import`, `Sea Export`;
  - add `– what makes it different` only when the customer has more than one template of that
    mode, e.g. `Sea Import – Excel`, `Air Import – Bangalore`;
  - Title Case, 40 characters or fewer;
  - no dates, no customer name (it already shows in the Tenant column), no "copy / test / new /
    final / (excel)".

## Per-environment configuration
Template configuration lives in the **database**, not in git. A code deploy never changes a
template. Templates, fields, labels, prompts, reference data and template settings are changed
through the admin screens / API **on each environment separately** (SIT, then production when
agreed). A finished template can be moved from one server to another with the one-off
`deploy/oneoff/template_bundle.py`. It never overwrites an existing template, and jobs, users,
mailboxes and correction history do not travel. Copying a template (`duplicate_group`) never
copies the mail routing, the material master, ERP scripts or learned reference values.

## Business rules
| Rule | Why |
|---|---|
| Labels only from the template | One engine for every customer; a label change must not need a code change |
| `label_name` never changes because of a label | Excel, ERP rules and the robot key on it |
| Template names unique per customer | Lists and routing must be unambiguous |
| A job's mode must be one the tenant is allowed | A job filed under an unlicensed mode is held, like an unrecognised customer |
| Processing settings are Super Admin only | They change cost and behaviour of every job of the template |
| `use_customs_tariff` needs the tariff uploaded first | Otherwise every CTH would be empty |
| A copy never takes the original's mailbox | It would steal the original's incoming mail |
| An Excel column's `only_if` rule also drives the job screen | When the watched field is saved (Scheme Code), the column's own field on that line is set to the column's value when the rule is met (NFEI Category = FTS for 99) and emptied otherwise - one rule for the workbook and the screen, so they never disagree (see ERP Excel) |

## Where in the code
| What | Where |
|---|---|
| Models | `backend/app/models/template_group.py`, `template_document.py`, `field_mark.py`, `custom_field.py`, `cross_doc_link.py`, `custom_field_reference.py` |
| Modes | `core/modes.py`; classifier picker `core/classifier_common.classifier_module` |
| Template API | `api/v1/template_groups.py` - `rename_group`, `set_group_mode`, `set_group_processing_settings`, `set_group_prealert_shipments`, `finalize_group`, `duplicate_group` |
| Slot API | `api/v1/template_documents.py` (upload sample, required, manual entry, name, doc type) |
| Field API | `api/v1/field_marks.py` (marks, custom fields, cross-doc links, reference values) |
| Onboarding | `api/v1/onboarding_template.py` (`push_to_live`), `api/v1/screen_designer.py` |
| Screens | `pages/super-admin/TemplateListPage.tsx` (rename + naming standard), `OnboardingTemplateSettingsPage.tsx` (Step 6), `ScreenDesignerPage.tsx`, `components/onboarding/TemplateFieldEditor.tsx` |
| Moving a template between servers | `deploy/oneoff/template_bundle.py` |

## Settings
All per template, as listed under *Template settings* above. There is no server setting for templates.

## Design decisions
- **Configurable, not hardcoded** - new customers should be onboarded by configuration, not by
  code changes.
- **Rename by id** - the name is only a label, so templates built under a working name can take
  the customer's real name later.
- **Database config per environment** - SIT can be changed and tested freely without touching
  production's live templates.
- The remaining hardcoded job-screen rules (section order, widths, some dropdowns) are planned to
  move into template settings. This is on hold and agreed with the job-screen owner first.
