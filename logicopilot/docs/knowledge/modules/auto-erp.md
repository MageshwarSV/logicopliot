---
title: Auto ERP Submission
category: modules
module: auto-erp
owner: Senthil
status: ready
summary: Jobs that go straight to the ERP after extraction with no review - who switches it on, which jobs qualify, how empty values are filled, and what can still stop a job.
---
# Auto ERP Submission

## What it does
Normally an operator (Gate Keeper 1) reviews every job before it goes to the ERP. With **Auto ERP
Submission** switched on for a template (and optionally only for some branches), a job is sent to
the ERP **the moment extraction finishes** - no review, no approval in Cargora. The customer's own
team corrects anything wrong inside the ERP afterwards.

It was asked for by 4S Logistics. Today it is used for Bangalore jobs on 4S templates.

## How it works
1. **Extraction finishes.** The job becomes "extracted" and `safe_maybe_auto_submit` is called
   (also when a person approves a job flagged as a possible duplicate).
2. **Is it switched on?** `rule_for` checks the tenant's `auto_erp_allowed` and the template's
   rule in `auto_erp_rules`. Either off → nothing happens, the job waits for review as usual.
3. **Never twice.** A job already sent (`auto_erp_submitted`, or already submitted to the ERP by
   anyone) is not sent again - a re-extraction stays with the people.
4. **Can anything reach the ERP?** The template must have a `ready` ERP script and use **Excel
   entry**. If not, the job is **held** for manual review and the reason is written in the job's
   Auto ERP note.
5. **Branch.** If the ERP script has a branch field, the job's value in that field is compared to
   the rule's branch list (`branch_matches`). No branches listed = every branch. A job for another
   branch goes through the normal manual review.
6. **Empty choices are filled** (see below), and tariff codes are applied when the template uses
   the customs tariff (`customs_tariff_jobs.auto_apply`).
7. **Sent.** The job is marked `auto_erp_submitted`, GK2 is skipped, a note is written on the job
   and in its history, and `_kick_off_real_erp_submission` puts it on the same ERP queue a manual
   submit uses (same robot, branch logins, failure banner and Retry - see the ERP robot page).
8. **Workbook build.** When the ERP Excel is built for an auto job, `complete_for_erp` makes sure
   no mandatory column goes out empty, and the filled values are added to the note.

```mermaid
flowchart TD
  A(["Extraction finishes"]):::ai
  B{"Tenant allows Auto ERP<br/>and template rule on?"}:::rule
  C{"Already sent<br/>to the ERP once?"}:::rule
  D{"Ready ERP script<br/>and Excel entry?"}:::rule
  E{"Job's branch in the rule's list?<br/>empty list = every branch"}:::rule
  M("Normal review by people"):::people
  H("Held for review<br/>reason in the Auto ERP note"):::fail
  F("Fill empty choices<br/>apply tariff codes"):::ai
  G("Mark auto_erp_submitted<br/>skip GK2, write the note"):::axiora
  Q(["Same ERP queue and robot<br/>as a manual submit"]):::erp
  A --> B
  B -- "no" --> M
  B -- "yes" --> C
  C -- "yes" --> M
  C -- "no" --> D
  D -- "no" --> H
  D -- "yes" --> E
  E -- "no" --> M
  E -- "yes" --> F --> G --> Q
```

## Filling empty values
**Required operator-pick fields** (`fill_operator_defaults`, `auto_erp_match.py`):
- **Importer name**: the importer name on the documents matched against the Importer master.
- **Billing customer** (ERP Quotation Name): matched from the forwarder / quotation name on the
  documents.
- **A master's branch** (e.g. importer address branch): among that name's own branches, the one
  whose ERP address is nearest to the document's Consignee Address (shared words, same PIN code -
  no AI, `importer_suggest.nearest_branch`), else the one that names the job's branch, else the AI
  picks from the consignee address, else the first.
- **Anything else**: the first real option of its list (never a junk row like "."), else the
  field's first fixed choice.
- A field with nothing to choose from stays blank and the job still goes.

**Every dropdown field on the job** (`fill_job_values`, header and product lines) and **every
mandatory ERP column** (`complete_for_erp`), in this order:
1. a valid value stays;
2. a value not in the list → the nearest choice (PCS / PC / PIECES / NOS, KG / KGS ...);
3. empty on a product line → what the job's other lines use, else the job's quantity unit;
4. the value this template's completed jobs use most for that field;
5. the first choice.

A required column with no list gets `NA` for text and `0` for numbers - except a **CTH** column on
a tariff template, which only ever carries a tariff code (never `NA`, never a code outside the
tariff). Values are saved as the *extracted* value, never as a correction, so the screen still
shows they were not a person's choice. A person's correction is always kept.

**Why:** found on production (JOB-E739B0, 2026-11-25) - the product-line unit was empty on all 16
lines and the ERP refused the whole import. Since nobody reviews an auto job, Cargora fills it and
lists what it filled so the customer can check it in the ERP.

### Port codes of an export (28 Dec 2026)
Invoices often print a town or only a country under Port of Discharge ("SANFORD", "USA"). The AI's
port code is then a guess, and the ERP refuses it or takes a wrong port. `app/core/export_ports.py`
runs before the first send and before a Retry of an Auto ERP job: a code whose port the papers name
is left alone; otherwise, when at least 3 ERP jobs of this exporter to that country exist and 80% use
one port, that port is sent. Either way the job **goes in**, and the port is listed to check on the
job and in the browser extension. A person's value or a fixed value skill is never changed. It works on
templates whose port columns read a box holding the bare code (4S - Sea Export).

### Pharma exports (28 Dec 2026)
13 jobs of "Sea/Air Export Pharma" were refused in one day. What fills those boxes now:
- **CTH**: an export line's words come from its `description` box, so a line with no code on the invoice
  gets the tariff AI's code, to check (`customs_tariff_jobs._words_of`). It used to go as 0.
- **District**: a name spaced another way still finds its code (RANGAREDDY = 518 RANGA REDDY,
  `dropdown_snap.snap`); a Retry turns names left on the job into codes too.
- **Line unit**: an export line with a quantity and no unit takes the other lines' unit, else the
  template's usual one, else NOS, to check (`export_ports.fill_units`).
- **Sea and air on one template**: an Excel column can carry `by_mode` (`{"A": {...}}`), used when the
  job's Transport Mode Code starts with that letter (`excel_entry._for_mode`). Pharma's TransportMode and
  port columns are set by `deploy/oneoff/pharma_sea_and_air.py`, run once per server.

## Business rules
- **Default OFF everywhere.** A tenant or template nobody configured keeps the manual flow.
- **Nothing in Cargora blocks an auto job** (agreed 2026-11-25): cross-document rule failures,
  wrong or incomplete values - it goes anyway; the note lists every value picked automatically.
- **Except a missing mandatory document** (changed 2026-12-01): the job is not sent. It waits
  under **Missing Documents** with the note "waiting for <document> - mandatory, not received
  yet". Once the document is added and read, the job goes to the ERP by itself.
  **Why:** JOB-060872 went without its invoice and the ERP refused it anyway (Invoice No,
  Invoice Date and Currency are mandatory there), and the job never showed as missing a document.
  Jobs sent before this still show "Sent without: ..." in their note.
- **Decision 2026-11-28: keep filling.** Empty mandatory values are filled, not used to stop the job.
- **What it will not do:** send a job flagged as a possible duplicate (would be a second ERP entry),
  send the same job twice, send while a mandatory document is missing, or send when there is no
  ready ERP script / no Excel entry.
- **ERP column rules still apply.** The pre-ERP check (`erp_rules.pre_check`) runs on auto jobs too:
  a value the ERP would certainly refuse and that cannot be converted stops the job with a Fix card,
  because the ERP would refuse it anyway.
- **Verified** stays a manual step, as for every submitted job.
- **The robot's AI** may take over anywhere on an auto job (on manual jobs only on marked steps),
  because nobody is watching it.
- A crash inside Auto ERP never breaks extraction: the job stays in Ready for Review with the
  reason in its note.

## Who is shown as owner
In Production Support (`api/v1/support.py`, `SupportJobsPage.tsx`) an auto job still shows its
**owner** - the operator it is assigned to, else who created it - with a **"Auto ERP"** tag. Only a
job with no owner shows "Auto ERP" as the user. The Support overview counts auto-submitted and
manually submitted jobs separately. The job screen (`JobRunPage.tsx`) does **not** show the Auto
ERP checklist (removed 2026-12-02 on the user's request); the note is still kept on the job
(`jobs.auto_erp_note`) and in its history.

## Failures
An auto job that fails in the ERP behaves like any failed job: "Failed" with the ERP's reason (and
the plain-English fix list for "Invalid Data Found"). Because GK2 was skipped, an operator can fix
the values and press **Retry** directly.

### How long a page is given to load

`ERP_PAGE_LOAD_TIMEOUT_MS` (default **90000**) is how long the robot waits for an ERP page,
every `page.goto` in `browser.py`. It was `45000` written out in seven places until 11 Dec
2026, when two production runs died on it inside twenty minutes - *"Page.goto: Timeout 45000ms
exceeded"* on `NewHomePage.aspx` - while the same ERP was taking **61.7s and 37.8s to answer
single clicks** on another job. The site was crawling, not down, and a longer wait rides that
out.

It is **not** a cure for ERP failures generally. Measured over the seven days to 11 Dec 2026,
94 failed runs:

| | |
|---|---|
| the ERP refused the entry (a mandatory field blank, a value it would not take) | **49** |
| the success check did not find the job number | 26 |
| the web entry got stuck | 10 |
| the branch address field | 6 |
| **the page did not load in time** | **2** |
| a field stopped accepting input | 1 |

Page-load timeouts are about **2%**. The setting never drops below the old 45s however it is
set, and raising it cannot help an ERP that is genuinely unreachable - there it only delays
the same failure.

## Where in the code
| What | Where |
|---|---|
| Switch, rules, hook | `backend/app/core/auto_erp.py` - `rule_for`, `branch_matches`, `ready_script`, `fill_operator_defaults`, `maybe_auto_submit`, `safe_maybe_auto_submit` |
| Name / branch matching | `core/auto_erp_match.py` - `match_name`, `pick_branch`, `is_junk` |
| Nearest branch address, manual-review suggestion | `core/importer_suggest.py` - `address_score`, `nearest_branch`, `suggest_importer` |
| Column completion | `core/auto_erp_complete.py` - `complete_for_erp`, `fill_job_values`, `nearest_option` |
| Called from | `api/v1/jobs.py` - end of extraction and duplicate approval (`safe_maybe_auto_submit`); `_build_job_excel` (completion + `pre_check`); `_note_auto_fills` |
| Settings API | `api/v1/auto_erp.py` - `get_settings`, `set_allowed` (Super Admin only), `set_template_rule` |
| Screens | `frontend/src/components/AutoErpSettingsPanel.tsx` (in Super Admin → Tenants and Tenant Admin → Masters) |
| Job fields | `jobs.auto_erp_submitted`, `jobs.auto_erp_note`, `jobs.gk2_skipped` |

## Settings
- Tenant: `auto_erp_allowed` (Super Admin switch), `auto_erp_rules` (per template: `enabled`, `branches`)
- ERP script: `branch_field`, `status`
- Template: `entry_mode` (must be Excel), `use_customs_tariff`

## Design decisions
- **Two switches**: the SaaS Admin allows it per tenant; the Tenant Admin (or SaaS Admin) turns it
  on per template and branch. The customer decides, Axiora keeps a master switch.
- **Same submission path as manual jobs** - no second copy of the ERP flow that could drift.
- **Fill and note, don't stop** - the customer prefers fixing in the ERP over jobs waiting in Cargora.
