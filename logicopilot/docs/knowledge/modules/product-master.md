---
title: Product Master - products, CTH and duty notifications in one place (being built)
category: modules
module: product-master
owner: Senthil
status: draft
summary: One company-wide product list per customer (part code / description -> CTH and the duty notifications that follow the product), replacing the per-template CTH dump files. Built beside the current dump; jobs keep using the dump until a Shipment Type is switched On.
---
# Product Master (being built)

## Why
Today each Shipment Type has its own **Reference CTH Dump** Excel file
([Customs tariff (CTH)](cth-tariff.md)). The same parts are repeated in each file, a file takes a long
time to open, there is no history of changes and no way to say "this CTH / notification is only for
this importer". Duty notifications per product (IGST levy, BCD, SWS ...) are not kept anywhere: they
come from Fixed value skills set per client.

The Product Master keeps all of it in the database, for every customer, in three layers:

| Layer | What | Who maintains it |
|---|---|---|
| Global reference | Customs Tariff (exists), **Duty Types**, **Notifications** | Cargora, the same for all customers |
| Product Master | Products (part code, description, CTH, General Description, End Use), their **duty values** (one row per duty type: notification, serial, flag, type), the company's own **extra fields** | Each company - one master for the whole company, with importer-specific rows that override the company-wide row for that importer |
| Output mapping | Per Shipment Type: which ERP Excel column gets which part of a duty value (e.g. IGST levy notification -> `IGST_LevyNotn`) | Set once per Shipment Type; no ERP column name is written in code |

Duty types are rows, not columns: a new duty is a new row, not a code change. The first ones are
BCD, SWS, IGST levy, IGST exemption, Compensation Cess and AIDC.

## Built separately, switched on per Shipment Type
Nothing in the current Dump CTH lookup, the Fixed value skills or the ERP Excel building is changed
while this is built. Each company's Shipment Type has a switch:

| Switch | Effect |
|---|---|
| **Off** (default) | Jobs work exactly as before. The Product Master only holds data. |
| **Shadow** | Jobs still work as before. Cargora compares what the Product Master would have given with the dump and with the final checklist. |
| **On** | Jobs use the Product Master. Not available until the switch phase is built and agreed. |

Rollback at any time = set the switch back to Off; the dump files and their lookup stay untouched.

## Rules agreed (13 Dec 2026)
- One master per company (not per Shipment Type), with importer-specific records and overrides.
- Extra fields: storage built now; the screen to define them comes later.
- On a job, a verified product value that applies to the line wins over a Fixed value skill.
- An operator's correction applies at once to the current job; changing the shared Product Master
  needs a Tenant Admin / authorised reviewer's approval (every change is kept in the history).

## Build phases
| Phase | Work | Status |
|---|---|---|
| 1 | Foundation: tables, duty types, the switch (Off / Shadow), change history | Built |
| 2 | Duty Types and Notifications lists (Super Admin page) | Built |
| 3 | Copy the existing dumps in + upload with column mapping; re-sync while the dump is still in use | Built |
| 4 | Duty values per product, extra fields storage, Product Master page, bulk "replace notification" | Built |
| 5 | Lookup engine (same match order as the dump) + same-answer check | Built |
| 6 | Output mapping per Shipment Type (+ duty values in uploads) | Built |
| 7 | Shadow comparison against past jobs and checklists | Built |
| 8 | Switch On, per Shipment Type (with Mageshwar - job screen and ERP Excel) | Next |

## Duty Notifications page (Super Admin)
Super Admin > Platform Master Data > **Duty Notifications** keeps the two global lists:

- **Notifications** - number (e.g. 50/2017), issuer (Customs, Integrated Tax (Rate) ...), title, the
  duty types it is used for, valid from / until. The same number from two issuers is two notifications;
  "050/2017" and "50/2017" from one issuer are the same one (refused as a duplicate).
  - A notification is **never deleted**. **End** it on its last day and pick the one that replaced it;
    it stays in the list as Ended. Status (In force / Starts later / Ended) follows the dates.
  - **Upload Excel**: first sheet with columns Notification and Duty type (codes, comma separated),
    optionally Issued by, Title, Valid from, Valid until, Note. A preview shows what will be added and
    changed before anything is saved; an upload never removes one.
  - **Used by Fixed value skills, not listed**: the notification numbers live Fixed value skills put
    on jobs today (read only), so the list can be filled from what customers really use.
  - Every change is kept: the History button shows who changed what, when.
- **Duty Types** - code, name, the parts a Bill of Entry item carries for it (notification, serial
  no., flag, type), order, in use or switched off. Add a new duty here; the code never changes.

No job reads these lists yet.

## Loading products in (Super Admin > Product Master setup)
Pick the company. The page shows its product counts, each Shipment Type's **CTH dump**, and every load.

- **Copy / Re-sync a dump**: reads the dump file (never changes it) with the same columns and spelling
  rules the job lookup uses. A product is one row per importer + part code + description + CTH, like
  a dump row: a part listed under two CTHs stays two products, and the same part + description under
  two CTHs stays two products too, so the lookup still asks the operator, as the dump does. Dumps have no importer column:
  their products are company-wide. A product in both the Air and Sea dump is one product.
  "Dump changed" shows when the file was replaced or edited since the last copy - press Re-sync.
- **Upload product file**: any Excel / CSV. Pick which column is the part code, description, CTH,
  General Description, End Use, importer (a guess is filled in; a layout mapped before is remembered).
  Optionally one importer for the whole file - those products become importer-specific.
- **Duty values in an upload** (optional): the mapping also lists, for each duty type in the Duty
  Types list, its Notification / Serial no. / Flag / Exemption type columns (a heading like "BCD Notn",
  "IGST Sl No" is guessed). Each row's values go on that row's product for any importer, Shipment Type,
  origin and date. Counted like products: new / the same / replaced / conflicts / skipped (a
  notification that is not "number / year", or a serial without a notification) / notification to
  check (not in force in the Notifications list - loaded, shown "to check"). A product that already has
  another value keeps it unless "Take the file's CTH and duty values" is chosen; a replaced value keeps
  the old one in the product's History. "Mark these duty values verified" when the customer confirmed
  them. Dump copies never read duty columns.
- **Always counted first**: New / Changed / Already the same / Conflicts / Switched off / Skipped /
  Repeated, with the first rows of each. Nothing is loaded until **Load into Product Master**.
- **Conflicts are never overwritten quietly**: a product that already has another CTH from another
  source keeps it and is listed. A re-sync changes only products that dump alone brought in and nobody
  edited; an upload changes them only when "Take the file's CTH" is chosen.
- **Re-sync switches off, never deletes**: a product only this dump had, now gone from it, becomes
  inactive. If the dump is changed between counting and loading, the load stops - count again.
- Rows without an 8-digit CTH, or with neither part code nor description, are skipped and listed.

## Lookup engine and same-answer check (Super Admin > Product Master setup)
The engine answers a job line (part code, description, importer, origin country, Shipment Type, date)
with a CTH and the duty values. Nothing on a job calls it yet.

- **CTH: exactly the dump's matching.** The products are turned into the same index the dump lookup
  builds, and the same matching code runs on it: part code, a part with several CTHs (its description
  decides), squashed spaces, variant suffix (094624A = 094624A.101), exact description (only when the
  list agrees), close description. So the two cannot drift apart.
- **Importer first**: the importer's own products are tried before the company-wide ones.
- **Duty values**: those in force on the date whose conditions fit the line; the narrowest wins -
  importer, then Shipment Type, then origin country; then a verified value, then the latest start.
- **Try a line**: type a line and see the Product Master's answer (CTH, what it matched on, the
  product, duty values) next to today's dump lookup for the chosen Shipment Type.
- **Compare** (per copied dump): every different part code + description of the dump through both
  lookups. Counts: same CTH / different CTH / only the dump answers / only the Product Master answers /
  neither (lines the dump itself cannot settle, both ask the operator), with the first 50 of each.
  Before a Shipment Type is switched, it must show no differences.

## Where the answers go (Super Admin > Product Master setup)
Per Shipment Type, which column of its ERP Excel gets the CTH and each part of each duty value (BCD
notification, IGST levy serial no. ...). The columns are the Shipment Type's own ERP Excel columns, the
same list the Fixed value skills screen offers; a column can be used once. Columns are found by their
headings ("IGST_LevyNotn", "BCD Sr No", "CTH") with **Fill them in**; check and **Save**.

"Today" shows what fills each column now: the job screen, a fixed text, or the live Fixed value skills
that set it - those are what the Product Master takes over when the Shipment Type is switched On.
**Try a line** with a Shipment Type shows the value each chosen column would get. Nothing writes the
Excel from this until the switch (phase 8).

## Compare with past jobs (Super Admin > Product Master setup > Where the answers go)
After the columns are saved, **Compare** takes the Shipment Type's past jobs that went to the ERP (the
latest 50-1000, optionally between two dates) and, line by line, sets what the Product Master would have
put in each chosen column beside what really happened. Only reads; nothing on the jobs changes.

- **Sent**: the ERP Excel the robot uploaded, kept with the job's ERP files - it holds what the
  operator confirmed and what Fixed value skills set. Jobs without it are left out (and counted).
- **Final**: the sent value, unless a Skill Studio checklist comparison of that job shows the team
  changed the field after entry - then the latest checklist's value.
- **The line**: part code and description from the same Excel row, the importer = the job's client
  (as Fixed value skills see it), the job's date.
- **Result**: per column - same / different / no Product Master answer / only the Product Master -
  and how many values the team changed after entry that the Product Master already had. Examples of
  each are listed with the job and line. A Shipment Type is ready to switch when the differences are
  understood (wrong products fixed in the Product Master, gaps filled).

## Product Master page (Tenant Admin > Master Data > Product Master)
The company's products: part code, description, CTH, General Description, End Use, and whether a
product is company-wide or for one importer. A banner says jobs still use the CTH Master until Cargora
switches the Shipment Types over.

- **The list**: CTH (with the Customs Tariff's own text for it, or "Not in the tariff"), part code
  (company-wide or the importer), description (source and Verified under it), General Description,
  End Use and the duty values in force. A product without a part code shows, in grey, the part number
  at the start of its description - only to read it: such a product is found by its description.
  Long texts show in full on hover; click a row to open it.
- **How a job line finds this product** (in the product): the lookup's own rules in words - which part
  code / description gets this CTH, whether the part number without its variant (094624A for
  094624A.101) does too, and a warning when another product has the same part code or description
  under another CTH (then the description decides, or the operator is asked).
- **Find**: search part code, description, importer or the start of a CTH; filter by company-wide /
  one importer, with or without duty values, a duty type, "CTH not in the Customs Tariff",
  "Notification to check" (a duty value on a notification that is not in Cargora's list or has ended),
  or switched off.
- **A product**: edit its fields, mark it **Verified** (a verified product's values win over Fixed
  value skills once jobs use the Product Master), or switch it off. A product changed by hand is never
  overwritten by a later dump re-sync - the re-sync lists it as a conflict.
- **Duty values** (one row per duty): notification, and the serial no. / flag / exemption type the duty
  has. Optional conditions: only for one importer, one Shipment Type, one origin country, and valid
  from / until. Only one value per duty for the same conditions and dates. A notification not in
  Cargora's list, ended, or listed for another duty can be saved but is shown "to check". A value is
  switched off, never deleted.
- **Replace notification** (Budget / GST change): pick the old notification (with how many values use
  it), the duty, the new notification and the date. It counts first; then every value on the old one
  ends the day before and the same value on the new one starts that day (serial kept unless a new one
  is given).
- **History**: every change to the product and its duty values - who, when, old -> new.

Only the Tenant Admin sees this page for now; operators' corrections from the job screen come with
the switch phase (applied to the job at once, sent to the Tenant Admin for the shared master).

## Settings
- Super Admin: the switch per company and Shipment Type (Off / Shadow for now).
