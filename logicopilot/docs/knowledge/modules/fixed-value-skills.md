---
title: Fixed value skills
category: modules
module: skill-studio
owner: Senthil
status: draft
summary: A fixed value skill puts one agreed value into a field, an item-line field, an ERP Excel column or an ERP-screen field for every job it covers. Suggestions come from the checklist comparisons. You can set it for all customers, a customer, a Shipment Type, Import or Export, a branch or a client. A Manager or Tenant Admin approves - live at once, no Cargora approval; an operator's saved skill is live at once. The most specific skill wins, and an operator's correction always wins.
---
# Fixed value skills

## What it does
Some values never come from the documents. The office just knows them. Examples: "Port of
loading is always INMAA for this client" and "IGST_LevyNotn is always 50/2017 for Air Import
at Chennai". A fixed value skill writes that knowledge down once. Cargora then fills the value
on every job the skill covers, so nobody types it again.

Find it in **Skills > Teach > Fixed value skills** (Tenant Admin and Manager; its *Suggestions* are
**Skills > Skill Review > Suggestions**) and in **Skill Studio > Skills > Fixed value skills** (SaaS Admin, every customer).
Operators find it under **Settings > Fixed value skills** in their own menu (also there for the Tenant
Admin and Manager). It moved there from Master Data on 13 Dec 2026; the old links open the new place. It works whether
or not the rest of Skills is switched on for the customer.

## Where a skill applies
A skill is set for one of these, from widest to narrowest:

| Level | Who can set it |
|---|---|
| All customers (trade level) | SaaS Admin only |
| One customer, optionally narrowed by Shipment Type, Import / Export, branch and client | Tenant Admin, Manager, SaaS Admin |

When two live skills set the same field on a job, **the more specific one wins**. The order is
client, then branch, then Shipment Type, then Import / Export. If two skills are equally
specific, the one approved last wins.

## Where the value goes
- **Cargora field**: a field on the job screen (BL / Airway bill, Invoice, Packing list,
  Freight, Additional details). The job screen shows the value with the tag
  "Fixed value skill". Hover over the tag to see which skill set it.
- **Excel column**: a column that is only in the ERP Excel sheet, for example IGST_LevyNotn.
  The value is written when the Excel is built.
- **ERP-screen field**: a value only the ERP screen asks for (in neither the job screen nor the
  Excel). The list holds every field the Shipment Type's ERP script types that the Excel does not
  carry. The robot reads the job's own values, so the skill fills the value the robot types. The
  robot itself does not change.
- **Item lines**: a skill on an item-line field (a column of the invoice table, such as Country of
  Origin) puts the value on every line of every invoice. Cargora keeps each line's own reading, so
  stopping the skill gives every line its own value back.

Every picker is **type to search**: Branch, Client (with its job count), Field and Excel column.
- For a field, first pick the **Screen** it is on (BL / Airway bill, Invoice, Packing list, Freight,
  Additional details - the template's own tabs), or search all screens.
- For an Excel column, pick the **Sheet** or search all sheets. Each column says where its value
  comes from: "Screen: Invoice › Invoice currency", or "Only in the Excel - not on the job screen".

**How** a skill fills the value:
- **Always use** (the default) puts the skill's value in every time.
- **Only if empty** uses the skill's value only when the documents gave nothing.

## Rules that always hold
- Only an approved skill is used. A draft does nothing.
- A value the operator typed always wins over a skill.
- Jobs already sent to the ERP are never changed.
- When a skill is approved, edited or stopped, Cargora updates the open jobs it covers (not yet
  sent to the ERP). When a stopped skill no longer covers a job, the job gets back the value
  read from the documents.

## Approval
1. A Tenant Admin or Manager creates the skill (or makes it from a checklist suggestion), then
   approves it. **The skill is live at once.** There is no Cargora approval after it (removed
   13 Dec 2026).
2. An **operator** (Settings > Fixed value skills, 14 Dec 2026) adds and changes skills for their
   company and approves drafts: what an operator saves is **live at once** (no draft step). Operators
   can stop a skill; delete, the Excel upload, moving old skills and hiding suggestions stay with the
   Tenant Admin and Manager. The History shows who created and approved each skill.
3. The SaaS Admin can still stop any skill. Once the SaaS Admin has stopped a skill, the customer
   cannot edit it or approve it again.

## Delete
The bin icon in Actions deletes a skill for good, after a "Delete this skill?" check that shows
the field, value and client. A live skill is stopped first, so open jobs not yet sent get back the
value from the documents; sent jobs are not changed. A deleted skill cannot be brought back - add
it again. Its History is kept with a "deleted" line (who and what it was). A skill for every
customer can only be deleted by Cargora.

Every change is kept in the skill's **History**: created, edited, approved, stopped, deleted (older skills may also show "Final approval by Cargora"),
with who did it and the value before and after.

## Excel download and upload
**Download** gives every skill as one Excel sheet. Change the sheet, or add rows, and send it
back with **Upload**. Each row is checked. A row with a problem is reported with its line number
and is not saved. You can choose whether the uploaded skills are approved straight away or kept
as drafts.

## Suggestions (learnt from the checklists)
The **Suggestions** tab lists values that the checklist comparisons (Skills > Skills from
Checklists) show the team keeps putting in for one client. A value is listed when at least two jobs
agree on it, and when at least 80% of the jobs where it was put in have that value. Each suggestion
shows the jobs and any other values seen.
- **Create skill** opens the editor with everything filled in. Check it, then save it as a draft or
  approve it.
- **Not a skill** hides the suggestion for good.

A value that a live or draft skill already sets is not suggested again. The checklist comparison is the
only learning source.

## From a checklist comparison
On **Skills > Skills from Checklists**, step 4, *Make draft skill* on a "field should be X" suggestion makes a
**fixed value skill draft** here, for that Shipment Type, client, field and value, with the checklist
evidence as its note. *Open Skills* on the card opens that skill here, in the editor. Check it and
approve it - it is live at once.

**Fixed values still in Skills** - a Skills skill that only sets one field to one value (from Teach
Cargora or an old checklist draft) belongs here. They are listed at the top of this page (and on the
checklist card), each with its status, and a person decides for each one:
- *Move here* - makes the same skill here (field, client, value, evidence). A live one comes over live at
  once (its approval is kept and open jobs refresh), a stopped one comes over stopped, a draft as a draft.
  The old Skills one is retired, so the two never both fill the field.
- *Set aside* - retires the old Skills one without moving it. Not for a live one: move it or stop it first.
Nothing moves by itself.

**Live Skills shows them too** - live and stopped fixed value skills are rows of Skills > Live Skills, with a
*Fixed value* label, so everything that fills jobs is in one list. Changing one opens it here.
