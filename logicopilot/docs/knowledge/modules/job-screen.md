---
title: Jobs list and job screen (GK1 / GK2 review)
category: modules
module: job-screen
owner: Mageshwar
status: ready
summary: The Jobs list, the job screen where GK1 reviews and GK2 approves, assignment, job statuses, failed ERP jobs and the E-Docket.
---
# Jobs list and job screen (GK1 / GK2 review)

> This area (the job screen `JobRunPage.tsx`, the field editor, Template Settings) is owned by
> **Mageshwar**. Agree any change with him first. This page describes how it works today.

## What it does
Every pre-alert or upload becomes a **job**. The **Jobs list** shows the jobs a user is allowed
to see, grouped into screens (New, Missing Documents, ERP Failed, ERP Submitted). Opening a job
opens the **job screen**, where the operator (**Gate Keeper 1, GK1**) checks every extracted
value beside the document, corrects it, and submits. Where the customer wants a second check,
**Gate Keeper 2 (GK2)** gives the final approval before the job goes to the ERP. The
**E-Docket** page prints the customer's paper job docket filled from the job.

## How it works, step by step

### 1. The Jobs list
- Four sidebar screens, chosen by `?category=` in the link:

| Screen | Which jobs |
|---|---|
| New Jobs | Not yet sent to the ERP, not failed, not missing documents |
| Missing Documents | A mandatory document slot has no file |
| ERP Failed Jobs | The ERP run failed (`gk2_status` or `status` is failed) |
| ERP Submitted Jobs | Sent to the ERP at least once and not failed (or completed) |

- A plain `/jobs` visit shows every category. The old separate "ERP Verified Jobs" screen was
  removed on 2026-11-10; "completed" is now the same as "submitted".
- **Keeping the list light (18 Dec 2026).** The list, its badge counts and the notification bell
  refresh every 15-30 seconds, but only while the tab is visible: a hidden tab pauses and catches
  up the moment it is shown again. They never fetch a job's large columns (the reading's data and
  the ERP robot's logs) - only the job's own screen does. Before this, these polls re-sent every
  job in full from the database many times a minute (~500 GB a day), which used up the database
  server's monthly bandwidth and stopped production for two hours.
  The Duplicate Emails list (also polled, for its badge) reads the held mails' original jobs in
  one query, without their large columns, and only the ERP branch field of each.
  Each row's stage (which can depend on the cross-document checks) is worked out from one read of
  the page's values - only the few columns the check needs, and only for jobs whose template has
  a cross-document check - instead of every value of every job, one job at a time; the template's check settings are read once per refresh. With no filter
  applied, the ERP Failed and Submitted badges are counted by the database instead of loading
  every submitted job; New and Missing Documents load only what their document check needs.
- **Rows worked out once per change (18 Dec 2026, evening).** A job's list row (stage, status,
  customer, BL no, branch, operator, missing documents) is kept in the web server's memory and
  reused on every refresh until the job changes - a change to the job, or to anything that
  belongs to it (values, documents, events), made by any server, shows on the very next refresh.
  A template or user-name change shows within 5 minutes. The menu badges and the held-mail count
  are worked out once for everyone who sees the same jobs and shared for 25 seconds; the menu
  counts held mails instead of loading the whole Duplicate Emails list. Without Redis everything
  is worked out per refresh, as before. A badge count with an Assigned To / Customer / Status /
  Shipment Type / Branch filter checks each job on its own small facts, not on its full list
  row: building full rows for every filtered job read ~750,000 rows per call on 18 Dec.
- **Which screen reads how much.** Every request's database rows are counted per screen, per
  hour. To see the heaviest screens of the last hours, run `logicopilot/deploy/db-load.py` on the
  app server (see the script's header).
- The **Importer/Exporter** column (and the customer filter, the print cover sheet) names the
  job's own party: first the **ERP Importer Name** (import) / **ERP Exporter Name** (export)
  chosen on the job - one spelling per customer - counted only when the job holds its own value,
  not the template's default; else the name read off the documents: the field the job screen
  shows as **Importer** (falling back to the consignee) on an import template, the **exporter**
  on an export template (mode Sea / Air Export) - never the buyer abroad. Nothing found leaves it
  blank.
- Filters: quick date range, customer, ERP branch, assignee, shipment type, from / to dates.
  The ERP Branch filter offers every branch set up under ERP Scripts > Branch logins (plus any
  other branch a loaded job uses), even on a day it has no jobs; matching ignores letter case.
  They are remembered per screen in the browser, so opening a job (a new tab) and coming back
  keeps them.
- Rows load in small batches; the first batch is tiny so something shows at once, the rest
  streams in.
- **Which date the date filter uses** (same date for the list order and the sidebar count):
  New / Missing Documents = when the job arrived; ERP Submitted = when it went to the ERP
  (`completed_at`); ERP Failed = when it was last **sent** to the ERP (`erp_submitted_at`, then
  the failure time, then arrival). The server orders each screen by its own date - the list
  stops loading older batches once they fall before the "From" date, so the order and the
  filter date must be the same or rows go missing.
- **Assigned To**: "All assignees" applies no assignee filter (unassigned jobs included);
  "Unassigned" shows only jobs with no operator.
- A filter dropdown always lists the value currently applied, even when it is not in the usual
  list (e.g. the screen's own default of "me" for a non-operator, or a remembered branch), so
  the screen never shows "All ..." while the list is still narrowed by a hidden value.
- Search by Job No / BL / HAWB ignores every other filter and looks through the whole screen.
- Layout (30 Nov 2026): four boxes on top - New Jobs, ERP Submitted, ERP Failed and Duplicate Jobs,
  with the sidebar's counts for the same filters (each opens its screen); shipment tabs at the top
  of the filter box; a toolbar with "Showing x - y of N jobs", the search box and **Download**
  (a CSV of exactly the listed rows, in the listed order). **Date / ETA**, **Job No** and
  **BL / HAWB** headers sort the list; a third click returns to the screen's own order. Footer:
  rows per page (10 / 20 / 25 / 50 / 100) and first / previous / page / next / last.
- **Duplicate Jobs** (sidebar, last; `/duplicate-jobs`, renamed from Duplicate Emails) is not a
  job screen: it lists held pre-alert emails - see [Email intake](/knowledge/p/modules/email-intake).

### 2. Who sees which job
- **Operator with assigned shipment modes** (Sea Import, Air Export ...): every job of those
  modes - the mode replaces ownership as the access gate.
- **Operator with no modes**: unassigned jobs plus jobs assigned to them.
- **GK2**: only jobs of their assigned modes, and - if the Tenant Admin set a list - only jobs
  of the GK1 operators they are allowed to see.
- **Manager**: every job in the company, read only.
- The same checks run when a job is opened directly by its id, not only on the list.

### 3. Assignment
- A mail-pulled job is created for the template's mail operator; a job an operator creates is
  assigned to them.
- On the Jobs list, an operator, admin or Super Admin can set or clear the assigned operator
  from a dropdown. Reassigning simply overwrites; there is no locking. Only an operator of the
  same company can be assigned.

### 4. The job screen (stages)
The job screen walks through these tabs:

| Tab (shown as) | What happens |
|---|---|
| Document Capture | Files are classified into the template's document slots |
| Required Details Review | The extracted values, document by document, plus "Additional details" (questions for the operator) |
| Cross Docs Verification | Cross-document mismatches (e.g. invoice total vs packing list) to accept or fix |
| IRN Processing | Only where the job needs IRN documents |
| ERP Submission | Final submit; the live ERP check; Download / edit ERP Excel |

The backend also tracks "Dump Data" and "Manual Data Entry" as operator stages.

- A job cannot leave **Cross Docs Verification** while a blocking mismatch is not accepted -
  even a template with no cross-document checks still needs a human to look at the data once.
- While reviewing, the **live ERP check** (`LiveErpCheck`) shows the values the ERP would refuse,
  re-checked after every save, on Required Details Review and ERP Submission.
- Field labels come only from the template's `display_label` (since 2026-11-28).

**No waybill, no mandatory waybill fields.** A job with no real air waybill or bill of lading -
the slot is empty, or holds only the one-page "AIR WAYBILL (PRE-ALERT)" Cargora draws from the
pre-alert mail - shows the waybill's fields as **optional**: still on the screen and editable,
sent to the ERP if typed, but never blocking Approve or Submit. Upload the carrier's waybill and
the same fields are mandatory again, as the template says. Nothing is stored; it is worked out
each time the job is read (`core/waybill_fields.py`). The generated page is recognised by the
note printed under its title, and - once parked and put back, when it is kept as an image with
no text left - by the name it was generated under (`AWB_<HAWB>.pdf`, from the pre-alert's own
HAWB on the job). A carrier's PDF is always judged by its content.

The waybill's fields are: every field marked on a waybill document (template document type
`BL`); a computed field whose every source document is a waybill (HAWB Date, Shipment Country,
Shipment City ...); and a field looked up from keys that are all waybill data (Destination from
Port of Entry, Customs House Code from Port of Entry + Transport Mode, Shipment Port Code from
Shipment Country + City). A field that also reads another document keeps its own setting.

Found on JOB-FDF01E (12 Dec 2026): the generated page held only the HAWB number and "AIR", and
fifteen blank waybill fields - gross weight, packages, ports, supplier, HAWB date, destination,
customs house - kept the job from being approved for want of a waybill that did not exist.

### 4a. Product lines: Delete and Add

Each product card carries **Delete**, and the list ends with **+ Add product**. They exist for
the two ways a reader gets a line-item table wrong.

**Delete** removes a line that is not a product - a subtotal band, a repeated page-2 header, a
note in the goods table. Those demand a CTH and a quantity like any other line and block
submission over paperwork that does not exist. The remaining lines are renumbered to stay
1..N, because the screen prints "Product 3" and so do the validation messages. It refuses the
last remaining line: a document with no line items is not a state the other screens are built
for, and removing the document itself is the real action there.

**+ Add product** puts back a line the reader missed. A dense, sideways invoice can come back
with its goods read correctly and one or three lines simply absent, and re-extracting the
whole document to chase them costs a call, takes minutes, and may lose lines the first reading
found.

Each card also carries **+ Insert below**, because a dropped line is usually dropped in the
middle and the operator knows which product it belongs after. Inserting shifts everything
below down to keep the numbering 1..N - the closing-up that Delete does, in reverse. Both open a dialog rather than a browser prompt, because the thing the operator needs told is
not "how many" but WHERE they land: inserting in the middle renumbers everything below it. The
dialog spells it out as you type - *"They become products 6 to 8... what is product 6 now
becomes product 9; the job will have 96 lines."* Capped at 50, so a slip on the keyboard
cannot add nine hundred empty lines to a declaration. Added at the end, they are numbered
max + 1 and nothing already on screen moves.

Both take the same care over the two shapes a product line is written in: values read off the
page carry the document's `job_document_id`, while per-row custom fields (CTH, Dump CTH Number,
Combined Description, the duty notifications) carry none and are keyed on
`(set_index, row_index)`. A line missing the second shape shows with no CTH box at all. Add
copies the shape of the LAST existing line, not the first, so a document whose later lines
carry a field the first does not still gets a complete new line.

### 5. GK1 submit and GK2 approval

```mermaid
stateDiagram-v2
  state "Document Capture" as DC
  state "Required Details Review" as RDR
  state "Cross Docs Verification" as CDV
  state "Pending GK2 Approval" as GK2
  state "AI - Preparing for ERP" as PREP
  state "ERP Entry Process Started" as ERP
  state "AI - ERP Submitted" as DONE
  state "Failed" as FAIL
  [*] --> DC : mail or upload
  DC --> RDR : extracted
  RDR --> CDV
  CDV --> GK2 : Final Submit for Approval
  CDV --> PREP : Final Submit, GK2 off for the mode
  GK2 --> RDR : sent back to GK1
  GK2 --> PREP : Final Approve and Proceed
  PREP --> FAIL : pre-ERP check fails
  PREP --> ERP : Excel built and checked
  ERP --> DONE : accepted
  ERP --> FAIL : ERP refused
  FAIL --> PREP : fix, Retry and Proceed
  DONE --> [*]
  class DC intake
  class RDR people
  class CDV people
  class GK2 people
  class PREP ai
  class ERP erp
  class DONE done
  class FAIL fail
```

- GK1 presses **Final Submit for Approval**. It requires Cross Docs Verification approved.
- If GK2 is required for the job's shipment mode, the job goes to **Pending GK2 Approval**.
- If the Tenant Admin turned GK2 off for that mode, the button reads **Final Submit** and the
  job goes straight to the real ERP run (`gk2_skipped`).
- GK2 opens the job, can do its own validation pass, and presses **Final Approve & Proceed**,
  or sends it back for GK1 to fix (reopen).
- On approval: "AI - Preparing for ERP" (the ERP Excel is built and checked), then "ERP Entry
  Process Started" (the ERP robot runs), then "AI - ERP Submitted" or "Failed" - or **"Already
  Submitted"** when the ERP says a job for this importer + invoice already exists (the robot
  presses Cancel, saves nothing, and the ERP's message is shown as the reason).

### 6. Statuses shown on the list and header
Pending GK2 Approval · IRN Document Process · AI - Preparing for ERP · ERP Entry Process
Started · AI - ERP Submitted · Failed · Job Already Exists · AI - Processing / AI - Re-Extraction · Missing Documents
· Document Capture · GK1 Review (nothing touched yet) · GK1 Reviewing (operator has started) ·
Ready for Submission · Submitted · Duplicate / Possible Duplicate.

A Possible Duplicate whose first job is fine is **archived** by itself (since 18 Dec 2026): it is
not on the Jobs list or in the badges, and Production Support can restore it. Approving it
("a separate shipment") also restores it. See Production Support > Duplicate jobs.

### 7. Failed jobs
- A failed ERP run leaves the job's data as extracted so it can be retried; the job opens on
  ERP Submission with the failure banner.
- If the ERP refused values, the **Fix card** (`ErpFixCard`) lists one row per Cargora box: what
  was sent, what the ERP wants, a Fix button that opens the box outlined in red, and a tick once
  it is changed. A column no box feeds says it needs Cargora support.
- **Approve all remaining** (12 Dec 2026). Every uploaded document needs its own
  "Approved and Proceed", and that was fine when a job carried three or four. It no longer
  is: an attachment holding several invoices is now split into one document each, so
  JOB-FDF01E - one file named `INV 426120684-694,698-700.pdf`, fourteen invoices in a single
  PDF - carries **39 documents**. Thirty-nine presses for GK1, and thirty-nine again for GK2,
  over pages the operator has already read as one file. The counter line now offers
  **Approve all N remaining** when more than one is left. It opens a window **naming every
  document it is about to approve**, numbered, with the file it came from and which invoice
  it belongs to, because the point is a reviewer who has looked - not a faster way of not
  looking. Per document it records exactly what the individual button records, on the
  reviewer's own column (GK2's press never counts as GK1's), so nothing downstream can tell
  the difference.
- **Retry & Proceed offers the bulk confirm itself** (11 Dec 2026). A job sent to the ERP
  automatically never passed the operator gate - auto submission skips it - so a failure is
  the first time anyone is asked to confirm its "ask the operator" fields. Pressing Retry
  answered that with a red refusal from the server naming six fields, every one already
  filled in by the reading, and no way to confirm them from that screen: the bulk confirm
  was only offered by the stage rail's Next, which also wants every document approved first -
  something an auto job has never done either. Retry now opens the same
  *"You haven't changed anything - is that right?"* window and, once approved, carries
  straight on with the retry. Offered **only when every one of those fields already carries a
  value**; a genuinely blank one still blocks, and a line with no CTH still blocks.
- After fixing, **Retry & Proceed** runs the approval again. GK1 can retry a failed run; GK2
  can retry from its own screen. No admin step is needed in between.
- **ERP error code on the job.** While the last ERP run is failed, the job shows its **ERP error
  code** - its number and meaning, e.g. **101 · ERP refused a value** (Production Support's
  failure codes; numbers in the support page) - with what to fix, and an **All error codes** list. Every
  earlier ERP failure of the job is listed as **Earlier ERP failures** with its code and time - it
  stays after the job went through. Coded live from the failure reason, never stored.
- **A job number means success.** The Air and Sea Import scripts read the ERP Job No right after
  Save. A run that read a real job number is **AI - ERP Submitted**, even if a later step
  (Standard Documents, CheckList, print tabs) does not finish - the job is already in the ERP, and
  the note says which later step stopped. No job number means Failed, as before.
  A job with its job number shows no "ERP screen at the end" picture - the number is the proof.
  A Failed job keeps the screenshot of where the run stopped.
- **Saved in the ERP, but marked Failed** (a run that stopped before reading the number back):
  do NOT retry - that files a duplicate ERP job. A Super Admin marks it done instead
  (`POST /jobs/{id}/mark-erp-submitted`), sending the number from the ERP as
  `{"erp_job_no": "MAA/AI/36396/26-27"}`. Accepted when the job's own ERP log shows "Job saved
  successfully", or with `"checked_in_erp": true` when the Super Admin found the number in the
  ERP themselves (for example on the run's screenshot).

### 8. E-Docket
- `/jobs/{id}/e-docket` reproduces the customer's paper docket (front and back page), filled
  from the job's values, the Bill of Lading and the job's ETA. This form is the **Sea
  Import** docket; the other formats are their own forms (`DocketForms.tsx`), chosen by
  the template's docket format. All four print on **white** (`PAGE_BG`). The paper Sea Import
  docket is yellow and this reproduced that until 10 Dec 2026, but operators print on
  black-and-white printers, where a saturated yellow comes out as a flat grey-green wash
  behind every line - harder to read than the paper original, and toner on every page. The Air Export and Air Import forms carry the Sea Import
  docket's header (4S logo, title box, AEO / FTWZ / CRISIL, address) on white, titled
  **AIR EXPORT DOCKET** / **AIR IMPORT DOCKET** (since 1 Dec 2026).
- **Transaction Mode** (Transaction / Deferred) and **Priority Type** (Advance / Prior /
  Normal) are tick boxes, not dropdowns: the docket is printed, and a dropdown prints as a box
  showing one value with no sign of the alternatives. Clicking the ticked box clears it.
- **Transaction Mode starts blank** and is never filled from the job - it is ticked by hand on
  the printed sheet. **Priority Type and FCL / LCL / B.B are pre-ticked** from the job's Bill
  of Entry Type and Consignment Type.
- The operator's choices and edits (transaction mode, priority, FCL / LCL, edited rows, back
  page tables, the gate blocks) save as they edit, so the docket prints the same from the
  E-Docket page and from Print pages.
- **The back page carries GATE - I, GATE - II and REMARKS above FEEDBACK STATUS** (4 Dec 2026).
  GATE - I is Cargora's own record and fills itself: *Prepared By Mr./Mrs. (Email)* is the
  address the job's mail came from, and *Prepared Date* / *Time* are when Cargora made the job
  out of it. GATE - II is signed at the gate by hand, so every box in it starts and stays
  empty - Cargora does not know when a checklist was received or verified, and a date printed
  there that nobody checked is worse than a blank line. Every box, GATE - I's included, stays
  typeable, and what the operator types wins over what was filled in.
- **ADVANCE DETAILS' first three rows are pre-printed** (4 Dec 2026): *BO Charges*, *CFS
  Charges* and *Transport*, each with **4S Scope** and **Forwarder's Scope** to tick. On screen
  both show so one can be picked; **on paper and in the downloaded PDF only the ticked one is
  there** - a docket that went out showing both would say nothing about who pays. All three
  are **required**: until each has a tick, this page's Print and Download buttons are disabled
  and Print pages refuses the docket, naming the rows still waiting, with an **Open E-Docket**
  link; there **Save & back to Print pages** saves at once and returns to the job with Print
  pages open again (`?back=print` / `?print=1`). They replace the old
  *Free Do* / *CFS Charges On Forwarders Scope* Yes-No rows, whose saved answers are
  deliberately not carried over - a stale "Yes" must never come back as a ticked scope.
- **A REMARKS box sits under ADVANCE DETAILS** as well as under GATE - II.
- A docket **saved before 4 Dec 2026** numbered only the two preset rows it had, so the third
  scope row came back with a blank Sl.No. The number belongs to the form, not the operator, so
  it is rewritten on load. Rows are padded or their EMPTY tail trimmed to the ten the table
  prints; a row somebody typed in is never dropped.
- **FEEDBACK STATUS prints three rows**, down from ten, to leave the gate blocks their room.
  A docket saved before 4 Dec 2026 keeps every row somebody had typed in; only the empty tail
  is dropped. ADVANCE DETAILS is unchanged at ten.
- The sea docket's front page shows **Invoice Value** with **Duty** beside it, and
  **SIMS/PIMS/NFMIMS** on the line Duty used to have (4 Dec 2026). Assessable value was
  dropped: the row used to print the assessable value, a `/`, then the invoice value, and the
  assessable value was almost always blank, so it read " / USD 19446.24". Dockets saved before
  that keep their figure (the stray leading `/` is stripped) and a Duty somebody typed moves
  into its new box, because the saved docket is keyed by row LABEL.
- The back page is one A4 sheet and is printed `overflow: hidden`, so anything past 273mm is
  cut silently. **Measure after changing it, in the state it PRINTS in.** Measuring with both
  scopes showing is measuring the screen: on paper the unticked one is hidden, so every preset
  row is a line shorter. Measure the worst case too - "Forwarder's Scope" wraps where "4S
  Scope" does not. As printed with all three rows on the longer label: 266.7mm of the 273.1mm
  available, 6.4mm spare.

## Business rules
- **A product line's boxes follow the order extraction wrote the fields in** - the template's
  own field order, computed fields after. It used to be whatever order the database returned,
  which in Postgres moves a row to the end once it is updated, so writing a single value
  re-shuffled that one line's layout while every other line kept its own.
- **One access rule for list and open** - hiding a job from the list alone did not stop opening
  it by id, so the same gate runs in both places.
- **GK2 is required by default** for any mode with no setting, so existing customers keep the
  same flow.
- **A failed job is never a dead end** - Retry & Proceed after a fix, without support.
- **Status words sit on top of the stage, never feed back into it** - the badge reads better
  without changing what gates a job's progress.
- **No "Missing Documents" while a mail job is still being classified** - the puller marks the
  job as "Document Classifying" until its attachments are placed.
- **Auto ERP jobs** skip review entirely (see the Auto ERP page).
- **The waybill's fields are mandatory only when a real waybill is on the job** - none, or only
  the page drawn from the pre-alert, makes them optional (section 4).
- **ERP importer suggested from the documents** - when a job's documents have been read and it
  goes to manual review, the empty ERP Consignee Name is matched from the document's Consignee
  against the Importer master; the branch (ERP Importer Address / Branch Code) is the one whose ERP
  address is nearest to the document's Consignee Address (shared words, same PIN code - no AI);
  ERP Branch Address is that branch's address. They are suggestions, not a person's choice: the
  operator changes them in the usual dropdowns. A field that already holds a value, or was emptied
  on purpose (by a person or the GSTIN rule), is never touched; no close match = left empty. Jobs
  already in review are not changed until their documents are read again.

## Where in the code
| Area | Code |
|---|---|
| Jobs list | `frontend/src/pages/jobs/JobsPage.tsx` |
| Job screen | `frontend/src/pages/jobs/JobRunPage.tsx` (`STEPS`, `gk2ApproveAndProceed`) |
| Fix card / live check | `frontend/src/pages/jobs/ErpFixCard.tsx`, `LiveErpCheck.tsx` |
| ERP Excel editor | `frontend/src/pages/jobs/ErpExcelEditor.tsx` |
| E-Docket | `frontend/src/pages/jobs/EDocketPage.tsx`, `backend/app/api/v1/edocket.py` |
| Categories and status words | `backend/app/api/v1/jobs.py` - `_category_condition`, `_job_category`, `_job_stage`, `_outer_status`, `_OPERATOR_STAGES` |
| Access | `backend/app/api/v1/jobs.py` - `_load_job`, `list_jobs` |
| Assignment | `backend/app/api/v1/jobs.py` - `assign_job_operator` |
| GK1 / GK2 | `backend/app/api/v1/jobs.py` - `submit_for_gk2_approval`, `reopen_gk2_submission`, `gk2_approve`, `_gk2_required_for_job`, `_finalize_job_approval` |
| Importer suggestion | `backend/app/core/importer_suggest.py` - `suggest_importer`, `nearest_branch`; called from `jobs._suggest_importer_for_review` |
| Job table | `backend/app/models/job.py` - `Job` |
| Waybill fields optional without a waybill | `backend/app/core/waybill_fields.py` (`optional_on_this_job`); used by `jobs._build_detail` and `jobs._unanswered_operator_fields` |

## Settings
- Tenant: `gk2_required_by_mode`.
- User: `assigned_modes`, `assigned_operator_ids`.
- Template: `pull_operator_id`, `mode`.
- Job: `status`, `gk2_status`, `gk2_skipped`, `assigned_operator_id`, `stage_override`,
  `validation_approved`, `gk2_validation_approved`, `edocket_state`.

## Design decisions
- **GK2 is a chain on top of the job status**, not more status values: `status` says what
  happened to the data, `gk2_status` says where the approval chain is.
- **Labels from the template only** (2026-11-28): the hard-coded label lists were moved into each
  template's `display_label` and removed from the code. About 95 internal field names that
  behaviour depends on were kept by design.
- **On hold:** moving the job screen's remaining hard-coded screen rules (section order, widths,
  dropdown options, relocated fields) into template settings. Designed, waiting for Mageshwar;
  no change until it is picked up again.
