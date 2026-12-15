---
title: Skill Studio (teach by voice)
category: modules
module: skill-studio
owner: Senthil
status: draft
summary: An experienced documentation specialist teaches Cargora skills by voice or text in a five-step wizard - say it (with its English), check the skill, where it applies, add and test on real jobs, approve. Skills are not applied on jobs yet.
---
# Skill Studio (teach by voice)

## What it does
A documentation specialist with years of experience (Pandiyan) says a skill out loud, the way they
would explain it to a new joiner - in Tamil, Hindi or English. Cargora turns the note into
**skill cards**, files each one under the right **Skill Set → Skill area**, and keeps it as a **draft**.
A Super Admin checks the cards, saves them, and later approves or retires each skill.

**First version:** skills are captured, tested on past jobs and approved here. No job uses them yet -
applying them on jobs is the next phase.

**On / off:** `frontend/src/features/skillStudio.ts` (`SKILL_STUDIO_ENABLED`, on since 3 Dec 2026). Off
hides the header icon and the page; the backend and its data stay deployed.

Opened from the microphone icon in the header (Super Admin only); it opens in a new tab like the
Knowledge Hub.

## Skill library
**Skill library** shows three totals - **Draft** (taught, waiting to be checked) → **Approved**
(checked, ready to be used) → **In action** (applied on jobs; stays 0 until Cargora starts using
skills, a later phase) - then one card per Skill Set listing its skill areas with how many skills
each has in Draft, Approved and In action. Clicking a skill area opens its skills in **All skills**.

## How it works - Teach a skill, a five-step wizard
The Studio opens on **Teach a skill**. The side menu has only **Teach a skill**, **All skills** and
**Skill library**. One step on screen at a time, with a step bar at the top and **Back / Next** on
every step (inside *Where it applies* each question also has its own Back). Going back after the
skill was added and changing it updates the same draft (*Save Changes to This Skill*) - no duplicate -
and clears its test, so it is tested again:
1. **Say it.** Pick *Teaching for* (a customer, or all customers). Tap the mic and speak (Tamil,
   Hindi, English or mixed), or type. Two windows side by side: what you said, and its English
   (filled in automatically - names, codes and numbers copied exactly; correct it if needed). The
   skill is always built from the English. The recording is kept even when speech-to-text fails.
2. **Check the skill.** In plain words: what Cargora understood (one sentence), the skill name, the
   type of skill (with what that type means), where it sits in the library, *When* (conditions, or
   "always") and *Then* (the value to use). A *knowledge note* is guidance only; *Make it a value
   skill* turns it into a value skill. A note that already names a value is filed as a value skill.
3. **Where it applies.** A numbered list of questions per skill (see below). Then
   **Add This Skill as Draft**.
4. **Add & test.** *Test on jobs* looks through all of its template's jobs for the skill's importer
   and compares the newest 30 of them (the example job first), showing per job what the field holds now against what
   the skill says - **agrees**, **differs** or **would fill** an empty field. Nothing on any job is
   changed.
5. **Finish.** **Approve** now (a testable skill only after its test), or leave it as a draft.
   *Teach another skill* starts again; *See all skills* opens **All skills**.

**All skills** (its own menu) lists every skill with its path **Draft → Tested → Approved → In action**
and *Test on jobs*, *Approve*, *Back to draft*, *Retire* / *Restore* (skills are never deleted).
**In action** - applying skills on jobs - is the next phase and is shown locked. "What was said"
shows the original words, the English and plays the recording.

## Business rules (Skill Studio)
- **Acquire once, apply anywhere.** Skills are written on standard field names
  (`importer.location`, `invoice.terms`, `line.cth` ...) and business meaning - never one ERP's
  field names or codes - so the same skill can later drive Live IMPEX, other ERPs, prints and
  reports through an adapter per ERP.
- **Where a skill applies - a numbered list of steps on each card, one open at a time.** What is
  already known is ticked (where, from what was said; the customer, from *Teaching for*) and can
  be changed; a card cannot be saved until every step is done:
  - **In Cargora:** customer → template (its set-up is shown: shipment type, entry, pages, fields, ERP
    script) → page of the job screen (each document, then Additional Details - the operator's own
    fields - then *Other job values*, the ones the job carries for the Excel / ERP without showing
    them) → field, named as the job screen names it (a field with no label gets its code name in
    words, with the code beside it) → optional extras;
  - **In the ERP:** customer → template → ERP screen (the screens the template's ERP script opens,
    or another screen typed by name, e.g. IGM details) → optional extras;
  - **All customers** (a general skill) skips the template and asks for the shipment type instead;
  - **extras (optional):** one importer / party - for an import template, searched in the importer
    dump the job screen uses (Indian importers only; with a GSTIN when the template's GSTIN rule is
    on), otherwise in the customer's importer list - and an
    example job of that customer - the skills list links to it and shows what the field holds on it.
  The shipment type follows the template. The general field name in *Then* is kept for other ERPs.
- **Skill types:** match preference, default value, field source, validation, cross-document,
  document requirement, classification hint, mapping, exception routing, and knowledge note
  (experience that fits no structured type - kept as guidance).
- **A note that fits no skill** creates a *proposed* skill under the nearest Skill Set, shown
  as "proposed" in the library until an admin decides.
- **Skill Sets:** Receiving, Understanding, Extracting, Checking, Deciding, ERP Preparation,
  ERP Execution, Exceptions. The catalog is created on first use and never overwritten.

## Customers teach their own skills (Skills menu)
A customer's Tenant Admin and operators teach from **Skills > Teach a skill**, a 4-step wizard:
1. **Shipment Type** - Air Import, Sea Export…, busiest first, with their job counts.
2. **Customer** - one client from their own jobs (the importer on import jobs, the exporter on
   export jobs), searched and sorted by jobs; or every customer of that shipment type. Spellings of
   one client count as one ("(I) PVT LTD", "(INDIA) PRIVATE LIMITED", "INDIA PRIV LIMITED"), and a
   skill for that client applies to every spelling of it on the jobs.
3. **Skill Details** - say or type what to do (English or Tamil), pick the job-screen field, the
   value, and whether it is used **always** or **only when the documents leave it empty**.
4. **Review & Apply** - the skill is saved and tested on the recent jobs at once; then *Send for
   approval* (Tenant Admin) or *Send to my admin* (operator). The Cargora team approves last.
The Skills menu (13 Dec 2026, kept simple): **Teach** - in this order *Fixed value skills* (see the Fixed value skills page; moved
here from Master Data), *Skills from Checklists* (only when switched on; below) and *Teach Cargora*;
**Skill Review** - *Suggestions* (fixed values learnt from the checklist comparisons); **Live Skills** - one item: a
table (last used, jobs, status) with tiles and filters for Your Company, Shipment Type and One Client. Live and
stopped fixed value skills are rows of the same table (label *Fixed value*; *Open in Fixed value skills* changes
them). The menu count shows active skills; the tiles follow the Status filter, so they match the list. Skills that
wait for approval (with the Tenant Admin or the Cargora team) are listed at the top of Live Skills - there is no
Waiting for Approval menu; a Tenant Admin forwards the team's skills from there too. Removed from the customer's
menu: *All Companies*, *Show built-in skills* (built-in skills are shown to the SaaS Admin only, in Skill Studio),
*Learned by Cargora* and *Created by Your Team* (old links open Suggestions; their drafts stay in the database,
unused). Teaching ends with *Send for approval* or *Throw away* - there is no "Save for later" - and the menu count
shows only what the team sent on.
Skill Studio has the same screen for every customer under Skills > *Fixed value skills*, and an Overview tile.
Whether approved skills fill new jobs is switched only by the Cargora team (Skill Studio > Apply to
jobs); customers do not see that switch. Opening Skills lands on Teach Cargora; its first page is always the
"Teach Cargora - how it works" intro, then *Let's Teach a Skill* starts the wizard. Live skills are listed by
who they cover: Your Company, Shipment Type, One Client (narrowest wins).

## Skills from Checklists (Skills portal)
A customer's Tenant Admin and Managers compare jobs already in the ERP with the final
ERP checklist (after the client approved) and turn repeated corrections into suggested skills.
It is in the **Skills** portal, menu group **Learn from checklists** (moved there from its own page on
13 Dec 2026; old links open the new place). It shows only when the Cargora team has switched it on for the
customer (Skill Studio > Customer access) - and then the Skills link shows in the main menu even if the rest
of Skills is off. SaaS Admin's Skill Studio does not show comparisons: each belongs to one customer.
Built so far:
1. **Select jobs** - shipment type, client, branch, dates; only jobs already in Live IMPEX; tick the ones to review.
2. **Get latest checklists** - *Download latest checklists* puts the selected jobs in their own queue and the
   robot downloads each job's latest Live IMPEX checklist. *Upload by hand* stays as a fallback (matched by the
   ERP job number printed on the PDF).
3. **Compare** - *Compare N jobs* sets each job's **checklist at entry** beside its **latest checklist** - PDF
   against PDF. It runs in the background (about half a minute a job) and the page refreshes by itself. It shows
   **What the team changed**: each field that differs, in how many of the jobs, with examples (at entry → latest),
   and each job's own differences. *Compare again* redoes one job.
4. **Suggested skills** - a job-level field where most compared jobs end with **one value** on the checklist
   (at least 2 jobs and 80% of the jobs that show it) and the team changed it after entry on at least one of
   them becomes a suggestion: "this field should be X", for the comparison's client (or the one client all those
   jobs are for; else every client of the shipment type). *Make draft skill* adds it to **Skills > Fixed value
   skills** as a **draft** (its evidence kept as the skill's note); nothing changes on any job. *Open Skills* opens
   that skill there. (Before 13 Dec 2026 it made a Skills draft - those show *Move to Fixed value skills*.)
   - **Held**: every agreeing job went to the ERP within 2 days - most likely one shipment, so the shared value
     may be chance. Shown apart; *Make draft anyway* is allowed.
   - **Never a skill**: a fixed date, or a field marked *Not for skills*.
   - **Changed, but no one value**: a different value on each job, or item lines - listed with examples for a
     person to teach the rule behind it (Skills > Teach).
   - The same suggestion is never drafted twice: one already made shows where it stands.
5. **Review and approve** - in Fixed value skills: a Manager or Tenant Admin checks the draft and approves it; it is
   **live at once** (no Cargora approval). The comparison shows each drafted skill's stage: *Draft*, *Live skill*,
   *Stopped* (old Skills drafts may still show their Skills stage). The step tracker is on step 5 once a draft is
   made, and shows every step done when all drafted skills are live.

**How the compare works** (`app/core/checklist_read.py`):
- **Checklist at entry** = the Live IMPEX checklist PDF the robot generates and saves right after it creates the job
  (the job's ERP files). It is shown as *Checklist at entry · date and time it was saved*. A job without one cannot
  be selected or compared.
- **Latest checklist** = the one the robot downloaded (step 2), or one uploaded by hand (that wins).
- **The Excel sheet is used only to create the job** - the comparison never reads or rebuilds it.
- **Every page is read.** A short checklist is read in one AI call. A long one is read **invoice by invoice**: invoice k
  of the checklist at entry beside invoice k of the latest (each invoice starts on a page printing *Invoice k / n*),
  with the shared tables after the invoices (duty, manufacturer, general details). If the team added or removed an
  invoice, the pages are read in groups instead. The supporting-documents list, declarations and signature page are
  not read. Each job shows *All pages read: N at entry, M latest*.
- **Each AI call reads both checklists** into the template's fields (the fields its ERP map fills, with their screen
  labels and ERP columns), so both are read the same way. Two checklists that print the same need no AI call.
  Notification numbers are read with their serial number (009/2025 I1), the same way on both checklists.
- **Not in your template**: the same call lists anything else printed differently that the template does not fill
  (a BCD notification, a duty rate, an SVB reference, a party reference). A value is kept only if it is really
  printed on its checklist. These never become a skill directly - add the field to the template first. Duty amounts
  and totals that only follow from another change are listed apart, folded away.
- The same value written another way (8.37 = 8.370, case, spaces) is no difference. *Changed* = the team changed it
  after entry; *Added later* / *Removed later* = only one checklist shows a value. Item lines pair by position
  within their invoice.
- **A value Cargora keeps once per job but the checklist prints on each invoice** (the insurance rate) is suggested
  like a job-level field when every invoice of a job shows the same value. A percent sign is dropped when Cargora
  keeps the value without one (0.0007% -> 0.0007).
- **Colours** are the same everywhere on the page: red = changed, amber = added later, violet = removed later,
  blue = not in your template, grey = written another way. The old value is struck through, the new one is green.
  *Every job* on a change means it happened on all compared jobs - the strongest skill candidate.
- A result made before 13 Dec 2026 (against an Excel) counts as not compared - press Compare again.
- A job that cannot be compared (no checklist at entry, no latest checklist, AI failure) says why; the others go on.

**How the robot download works** (`app/core/checklist_latest.py`):
- **ERP entry always comes first.** It runs on the branch's **existing** ERP login and takes a tab only while
  no job is waiting to enter the ERP, no priority run is waiting, and (with more than one tab) another tab is
  left for entry. Otherwise the job waits; the worker looks again every 15 seconds. It runs during the day too.
- **Its own script**: the SaaS Admin picks the company's *Latest checklist script* under the Skills from
  Checklists switch (Customer access). It is recorded **without login steps** (it starts on the branch login's
  home screen), must have a branch field, and is not a job-screen button - no existing script changes.
- **The job keeps both checklists**: the one saved at entry is never touched; the latest goes to its own folder
  and is listed on the job as *Checklist (latest)*. Downloading again adds a newer one; the newest is used.
- A PDF that does not carry the job's ERP job number is refused. One automatic retry, then *Failed* with the
  reason and a *Retry* button. A run cut off by a restart goes back to waiting.

**Who switches it on:** only the SaaS Admin, per customer, in **Skill Studio > Settings > Customer
access > Skills from Checklists**. It is its own switch, separate from the Skills page, and off for
every customer until switched on. Off: the menu is hidden and the screens refuse the customer.

## Learning from the ERP - removed (13 Dec 2026)
Skills are learnt from the **checklist comparisons** only (Skills from Checklists, above). The night
learning runs, the Learn-from-ERP switch and schedule, Run now, Night runs, What changed, Screen-only work
and the ERP screen map are gone from Skill Studio. The ERP server's scheduler now runs only the ERP job
register (below). The data the old runs collected is kept in the database, but no screen shows it.

**Settings > Switches** now has two tabs:
- **Not for skills**: the fields no skill is ever made of. The checklist suggestions use this list.
- **Mail**: the mailbox that skill-request emails are sent from.

On Extraction Corrections, the view **Changed on the checklist** (it was "Changed in the ERP") counts only
what the checklist comparisons found.

## ERP job register (Skill Studio > ERP job register)
Every job in the customer's ERP against the jobs Cargora created: the **gap** is work still made by
hand in the ERP. Filled from Live IMPEX's own reports - *Reports > Custom Clearing > Pending Jobs* and
*Completed Jobs*, job date range, Branch: Check All, Show All, exported to Excel - uploaded on the page
(several files at once; xls, xlsx, csv or the ERP's HTML export). A job created on a day is in one of
the two reports, so both together are every job of that day. One row per ERP job number (uploading
again updates it, never duplicates); a row is matched to the Cargora job whose ERP job number (read
back after entry) is the same. The page shows, for any job-date range (quick picks Today, Yesterday, This Week, Last Week, This Month,
Last Month - weeks start on Monday - or Custom dates; it opens on the newest day):
jobs in the ERP, created by Cargora, made by hand, Cargora's share; by shipment type (from the
report's Type and Mode) and by branch (the start of the job number); and the list of hand-made jobs.
Every column of the report is kept on the job's row: job date, type, mode, party name and **party
branch**, BE / SB number and date, invoice number, date and header, ports, packages, gross and net
weight, pending for, doc type, **customer** and **customer branch**, importer / exporter ref, MBL / HBL,
and quotation name + branch. A column the export does not have (Customer Branch and Quotation today)
is left blank and filled once the report carries it.
Nothing in the upload reaches the ERP. **Robot:** *Read from Live IMPEX* asks the ERP server to read
both reports for the dates shown, with the spare read-only login (never beside a learning run), and
*Every day at 06:00 and 13:00* (off by default) does it by itself - the first slot reads yesterday and
the 7 days before it again (the very first run 30 days), the later slot today so far. The robot sends
nothing that changes data: the report's Generate button is allowed only while it stands on a report
screen it opened itself. A run that cannot find a step keeps a screenshot and the page in its folder
(uploads/erp_learning/register/). The page lists the robot's last runs.

**No reading twice.** A day the robot has read fully (both reports, every branch, after the day ended)
is never read again: a manual read skips it, and a range that is all read before is refused with
"already read". Tick **Read again** to read such days once more. Today's midday read never counts, so the
next morning still reads the whole day. **Stop:** while a run waits or reads, **■ Stop** cancels it; a
running robot ends at its next branch (a minute or two), keeps every day read and logs out - a later
read picks up only the days still missing. A run left "running" by a server restart is closed when the
ERP server starts again (and any run still "running" after 6 hours is closed).

## Productivity & Growth report (was "ERP Coverage"; Production Support, Tenant Admin, Manager)
**Production Support > Productivity & Growth** (any customer) and **Tenant Admin / Manager > Productivity & Growth** (the customer's
own) show the ERP job register as a report: jobs in the ERP, created by Cargora, typed by hand and the
share; by branch and by shipment type (bars), by branch × shipment type, by client (most typed by hand
first, and how many clients sent nothing through Cargora), day by day, how many jobs reached Cargora and
went into the ERP, the ERP jobs typed by hand although Cargora had the same invoice number, and the list
of hand-made jobs. It opens on **This Month** (the 1st to today); the Job date drop-down gives Today, Yesterday, This Week,
Last Week, This Month, Last Month (weeks start on Monday) or Custom dates (any range up to 3 months) and shows when the
ERP was last read - every morning and midday once the register's daily schedule is on.

## Settings
- `SKILL_TRANSCRIBE_MODEL` (optional) - the speech-to-text model; default `whisper-1`.
- Understanding uses the main AI model (`OPENAI_MODEL`). With Practice AI in replay mode (SIT
  only) the AI gives no answer for a new note - switch Practice AI off to try the Studio there.

## Where in the code
| What | Where |
|---|---|
| Catalog, skill types, standard fields, speech-to-text, understanding | `backend/app/core/skill_library.py` |
| API | `backend/app/api/v1/skills.py` |
| Tables | `backend/app/models/skill.py` - `SkillSet`, `Skill`, `SkillNote`, `SkillRule` |
| Screen | `frontend/src/pages/skills/SkillStudio.tsx` |
