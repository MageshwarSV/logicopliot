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
| 2 | Duty Types and Notifications lists (Super Admin page) | Next |
| 3 | Copy the existing dumps in + upload with column mapping; re-sync while the dump is still in use | |
| 4 | Duty values per product, extra fields storage, Product Master page, bulk "replace notification" | |
| 5 | Lookup engine (same match order as the dump) | |
| 6 | Output mapping per Shipment Type | |
| 7 | Shadow comparison against past jobs and checklists | |
| 8 | Switch On, per Shipment Type (with Mageshwar - job screen and ERP Excel) | |

## Settings
- Super Admin: the switch per company and Shipment Type (Off / Shadow for now).
