---
title: Daily Status Report (DSR)
category: modules
module: dsr
owner: Senthil
status: draft
summary: One paying customer's open shipments in the customer's own Excel layout - built from the ERP job register, the job's own screen in Live IMPEX (read every night, read only), OOC Copy Automation and a few rules. First customer JUSDA (Sea Import, Chennai).
---
# Daily Status Report (DSR)

## What it is
A **DSR** is the Excel a customs broker sends a paying customer, usually every morning: one row per
open shipment of that customer, showing where it stands - BE filed, arrived, OOC done, cleared.
Today 4S's staff type it by hand from Live IMPEX, ICEGATE and mails.

Cargora builds it on its own, in **the customer's own layout**. The first customer is **JUSDA**
(Sea Import, Chennai jobs) - its sheets are FHH MAA / FHH BLR / YT / OTHER SHIPMENT plus CLEARED,
34 columns (35 on YT, which adds CNTR - IN/OUT). Other customers come after what is learned from this one.

Where: **Tenant Admin > Daily Status Report**.

## Where each value comes from
| Source | Values |
|---|---|
| ERP job register (the robot's Pending Jobs reads) | Job number + date, importer, BE number + date, MBL / HBL, invoice, packages, weight, the job's stage |
| The job's own screen in Live IMPEX (night read) | Importer Ref No (JUSDA's Batch No), B/E Heading (department, MOOWR), warehouse code, FCL / LCL, inward date (GLD), IGM, description + CTH, bond, invoice value + currency |
| OOC Copy Automation | OOC date |
| Rules | SIMS / NFMIMS from the CTH chapter (72-73 SIMS; 74-76, 78-81 NFMIMS), the liner from the MBL's carrier code (OOLU = OOCL ...), "MOOWR-<warehouse code>" as the BoE type, the department from the B/E Heading |
| The sheet's fixed values | Consignee name, department, delivery place |

**Left blank for now** (no source yet): vessel name (Live IMPEX has only the call sign), ETD, ETA,
forwarder, incoterms (Live IMPEX's term differs from the customer's DSR), CFS (empty in Live IMPEX),
container numbers, container in/out.

**Status column** - built from the dates known: "BOE FILED 10.12.2026, INWARD 14.12.2026, OOC DONE
14.12.2026"; "AWAIT INWARD" when the BE is filed and the cargo has not landed; "UNDER BOE PROCESS"
before the BE.

**Cleared** - a job is cleared once its OOC date is known, or its stage is Delivery / Docket Closed.
The cleared sheet keeps only jobs cleared on or after the day the DSR was set up (changeable).

## The night read
Every night at the run time (default 22:00, India time) the ERP server opens **each open job** of
the DSR in Live IMPEX with the **spare login** and reads its General, Shipment, Invoice, Product and
Bond/Cert. tabs. The supplier is not read yet (its sub-tab needs a step the job guard blocks), so
that column stays blank. It **only reads**: nothing is typed or saved,
and the job is closed with its own Close. It takes its turn after the register read and the OOC
quotation read - the three share the spare login, so never two at once. A job that cannot be read
keeps the values read before.

Jobs never read come first, then the ones read longest ago, so a read that is cut short carries on
where it stopped the next time. Live IMPEX's maintenance window (00:30-01:30, India time) can never
be a run time; a read still going at 00:30 stops cleanly (the rest wait for the next read), and none
starts inside the window.

**Read now** asks for a read straight away (for testing). Pressed inside the maintenance window it
is refused; a Read now already waiting starts at 01:30.

## Settings (Tenant Admin)
- **Which jobs:** the ERP customer (starts with), the Shipment Type, the branch codes, jobs from.
- **Night read:** on / off and the run time.
- **Sheets:** top to bottom, a job goes on the first sheet it fits - importer contains, B/E Heading or
  importer branch contains / does not contain. The last sheet takes the rest. Each sheet's consignee
  name, department and delivery place override what is read.

Not yet: sending the DSR by mail (download only, so 4S can compare it with their own first),
other customers, Air / Export layouts.

## For developers
`app/core/dsr.py` (build, rules, Excel, night read), `app/integrations/erp_job_details_read.py`
(the read-only step and its parser), `app/api/v1/dsr.py`, models in `app/models/dsr.py`
(`DsrProfile`, `ErpJobDetail`), scheduler turn `dsr_tick` in `app/core/erp_learning_scheduler.py`.
Test one job by hand: `python -m app.cli erp-job-details-read --job-no MAA/SI/04224/26-27`.
