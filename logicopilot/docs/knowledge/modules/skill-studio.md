---
title: Skill Studio (teach by voice)
category: modules
module: skill-studio
owner: Senthil
status: draft
summary: An experienced documentation specialist teaches Cargora by voice or text; each note becomes rule cards filed under a Skill Set and Skill, saved as drafts, then approved or retired. First version - capture and store only.
---
# Skill Studio (teach by voice)

## What it does
A documentation specialist with years of experience (Pandiyan) says a rule out loud, the way they
would explain it to a new joiner - in Tamil, Hindi or English. Cargora turns the note into
**rule cards**, files each one under the right **Skill Set → Skill**, and keeps it as a **draft**.
A Super Admin checks the cards, saves them, and later approves or retires each rule.

**First version: capture and store only.** No job reads these rules yet. Applying them to jobs
(and replaying them on past jobs first) is a later phase.

Opened from the microphone icon in the header (Super Admin only); it opens in a new tab like the
Knowledge Hub.

## Library view
The Studio opens on the **Library**: three totals - **Draft** (taught, waiting to be checked) →
**Approved** (checked, ready to be used) → **In action** (applied on jobs; stays 0 until Cargora
starts using the rules, a later phase) - then one card per Skill Set listing its skills with how many
rules each has in Draft, Approved and In action. Clicking a skill opens its rules. **Teach** is the
teaching screen only; after a skill is added, *Next: test it in Rules* opens **Rules**, the list of
rules with their Draft → Tested → Approved → In action path.

## How it works
1. **Speak or type.** The mic records in the browser; the recording is sent to speech-to-text and
   the text appears in the box (it can be corrected). The recording is kept with the note, even
   when speech-to-text fails.
2. **English window.** Whatever language was used (Tamil script, Tamil in English letters, Hindi,
   English or mixed), the note appears in English in a second window beside it - straight after a
   recording, and a moment after typing stops. Names, codes and numbers are copied exactly. The
   English can be corrected; **rules are always built from the English**, and the original words
   stay with the note.
3. **Understand.** The AI reads the English note (it copies numbers exactly and does not ask about
   anything the card's steps ask - customer, template, page, field, importer) with the skill catalog, the rule types and the standard
   field names, and returns one card per rule plus questions where something is unclear. An
   answer to a question is added to the note and it is understood again. Nothing is saved yet.
4. **Check each card.** Skill, rule type, title, plain sentence, *When* conditions, *Then*
   action, and the four *where it applies* answers. Untick a card to drop it.
5. **Add This Skill as Draft.**
6. **Test on jobs.** Each rule shows its path **Draft → Tested → Approved → In action**. *Test on
   jobs* runs a Cargora rule on the last 30 jobs of its template (the example job first), keeps the
   jobs for the rule's importer, and shows per job what the field holds now against what the rule
   says - **agrees**, **differs**, or **would fill** an empty field. Nothing on any job is changed.
   The result is kept on the rule.
7. **Approve.** A testable rule can be approved only after a test. Knowledge notes and ERP rules
   have nothing to test yet and can be approved directly. **In action** (applying the rule on jobs)
   is the next phase - the step is shown locked. **Back to draft**, **Retire** and **Restore** stay
   available; rules are never deleted. "What was said" shows the original words, the English
   reading and plays the recording.

## Business rules
- **Acquire once, apply anywhere.** Rules are written on standard field names
  (`importer.location`, `invoice.terms`, `line.cth` ...) and business meaning - never one ERP's
  field names or codes - so the same rule can later drive Live IMPEX, other ERPs, prints and
  reports through an adapter per ERP.
- **Where a rule applies - a numbered list of steps on each card, one open at a time.** What is
  already known is ticked (where, from what was said; the customer, from *Teaching for*) and can
  be changed; a card cannot be saved until every step is done:
  - **In Cargora:** customer → template (its set-up is shown: stream, entry, pages, fields, ERP
    script) → page of the job screen (each document, then Additional Details - the operator's own
    fields - then *Other job values*, the ones the job carries for the Excel / ERP without showing
    them) → field, named as the job screen names it (a field with no label gets its code name in
    words, with the code beside it) → optional extras;
  - **In the ERP:** customer → template → ERP screen (the screens the template's ERP script opens,
    or another screen typed by name, e.g. IGM details) → optional extras;
  - **All customers** (a general rule) skips the template and asks for the stream instead;
  - **extras (optional):** one importer / party (searched in the customer's importer list) and an
    example job of that customer - the rules list links to it and shows what the field holds on it.
  The stream follows the template. The general field name in *Then* is kept for other ERPs.
- **Rule types:** match preference, default value, field source, validation, cross-document,
  document requirement, classification hint, mapping, exception routing, and knowledge note
  (experience that fits no structured type - kept as guidance).
- **A note that fits no skill** creates a *proposed* skill under the nearest Skill Set, shown
  as "proposed" in the library until an admin decides.
- **Skill Sets:** Receiving, Understanding, Extracting, Checking, Deciding, ERP Preparation,
  ERP Execution, Exceptions. The catalog is created on first use and never overwritten.

## Settings
- `SKILL_TRANSCRIBE_MODEL` (optional) - the speech-to-text model; default `whisper-1`.
- Understanding uses the main AI model (`OPENAI_MODEL`). With Practice AI in replay mode (SIT
  only) the AI gives no answer for a new note - switch Practice AI off to try the Studio there.

## Where in the code
| What | Where |
|---|---|
| Catalog, rule types, standard fields, speech-to-text, understanding | `backend/app/core/skill_library.py` |
| API | `backend/app/api/v1/skills.py` |
| Tables | `backend/app/models/skill.py` - `SkillSet`, `Skill`, `SkillNote`, `SkillRule` |
| Screen | `frontend/src/pages/skills/SkillStudio.tsx` |
