---
title: Tickets (Production Support - requirements & defects)
category: modules
module: support
owner: Senthil
status: draft
summary: Axiora's own list of requirements and defects inside Production Support - raised by chat or voice, three statuses, one login per person.
---
# Tickets (requirements & defects)

## What it does
One simple list of everything to build or fix - **Requirements** (something new or changed) and
**Defects** (something broken) - inside Production Support, instead of a separate tracker. The
team is small, so there is no other app to open: support and developers use the same Cargora
login page. (The old tracker at axioralabs.ai/qa is not used for new items; copying its items in
is a later step.)

## Who uses it
Support **and developers** both log in as **Production Support** users: they work in the whole
Production Support app (dashboard, health, job monitoring, failed jobs, Retry) and this list is
one of its menus. Every person has their **own login with their company email** - the Super Admin
adds them under **Platform Users > Production Support Users**. Shared logins are not used, so the
history shows who really did what. Customers never see this list - they see only the tickets
their own company raised in the Cargora AI app (below), and on those only our replies.

(A separate Developer role that sees only this list exists in the code but is not used - decided
18 Dec 2026: developers use the same Production Support app.)

## Raising one - chat or voice
1. **Tickets > New.**
2. Type, or press the **microphone** and speak - Tamil, English or both mixed, the way you would
   tell a colleague ("4S la JOB-1234 ku BL number ERP la varala, urgent").
3. The AI writes it up in clear English on the **Draft** card: type, title, details, priority,
   area, customer, job, assignee. It asks a short question only when something is unclear -
   **never more than three** in one chat.
4. Correct anything in the chat ("make it critical", "assign to Divya") or on the card itself.
5. **Save.** Nothing is saved before that, and the AI never changes a status or closes anything.

Checks while drafting:
- A **job number** (JOB-xxxxxx) is looked up in Cargora: its customer is filled in and its last
  ERP error is added to the details. A number that is not found is shown as such.
- **Similar open items** (same job, or mostly the same title) are shown, so a repeat becomes a
  comment on the existing item instead of a new one.
- What was typed or said is kept under the item ("What was said when it was raised").

The card is also the plain form: if the AI is not wanted or not working, fill it by hand and Save.

From **Failed / Delayed Jobs**, **Raise defect** on a job opens the chat with the job number and
its failure already filled in.

## Statuses - only three
**Open -> In Progress -> Fixed.** Anyone in the list can move an item forward. Moving it back
(Fixed -> Open or In Progress, In Progress -> Open) needs a reason, for example "still happening
on JOB-1A2B3C". Pressing In Progress on an item nobody is assigned to assigns it to you.

## Archived tickets
Fixed tickets do not stay in the lists for ever. A Fixed ticket moves to **Archived** 7 days after it
was fixed (the customer can still say "still wrong" in that week), or straight away when someone
presses **Archive now** on its page. **Archived tickets** has its own menu item on the website
(Production Support, also for developers) and an **Archived** chip on the phone. On an archived
ticket, **Bring back to Fixed** puts it back in Fixed for another 7 days. Moving it back to Open or
In Progress, or a comment from the customer, also takes it out of the archive. Customers see their
archived tickets under Help > Archived but cannot archive. The number of days is
`ARCHIVE_AFTER_DAYS` in the ticket model.

## The list and an item
- The list opens on **My tickets** - assigned to you **or** raised by you - with **All tickets**
  next to it (web and phone). Inside each: **Open / In Progress / Fixed / All** with counts.
- Filters for type, priority, assigned person (All tickets only) and customer; search by RD
  number, words or job number.
- Each item is numbered **RD-0001, RD-0002 ...**. Its page has the details (Edit), status
  buttons, assignee, comments, files (screenshots) and the **history** - who raised, assigned,
  edited and moved it, and when. History and comments are never edited or deleted.

## AI and its cost
- Voice is turned into text by OpenAI's transcription model (the one Skill Studio uses,
  `SKILL_TRANSCRIBE_MODEL`); the recording itself is not kept, only the text.
- The phone sends the language you chose (English or Tamil) so the model does not guess. Left to
  guess, whisper-1 often heard Indian-accented English as Hindi and wrote Hindi script. When no
  language is sent (the website) and the text comes back in Hindi script, the server listens again
  as English - a second, small charge only in that case.
- The draft is written by the main model (`OPENAI_MODEL`).
- Setting `SUPPORT_AI_OPENAI_API_KEY` (a key of its own OpenAI project) in the backend `.env` makes
  this cost a separate line on the API Cost screen; without it the main key is used.
- Estimate (Dec 2026): roughly Rs 0.30-0.55 per minute of voice and under Rs 1 per item for the
  chat - a few hundred rupees a month at about 10 items a day.

## On the phone
The Cargora Support phone app (1.0.3 and later) has a **Tickets** tab with the same list, the chat
with voice and photos, and the ticket screen - see the Support phone app page.

## Push to the phone
- Assigned to someone else (when raising it or later): that person's phones get
  "RD-0012 assigned to you".
- Moved back (Fixed -> Open / In Progress, In Progress -> Open) by someone else: the assignee's
  phones get "RD-0012 moved back to Open" with the reason.
- Nothing is sent for assigning yourself or for moving forward. Code: `_notify` in
  `backend/app/api/v1/support_items.py`, `push_to_users_later` in `backend/app/core/support_app.py`.

## Tickets from customers (Cargora AI app, 19 Dec 2026)
A customer's own login (operator, manager or tenant admin) can raise a ticket in the **Help** tab
of the Cargora AI phone app - the same chat with voice (Tamil / English) and photos. It lands in
this list marked **From customer**, with the customer filled in, and every support phone gets
"New customer ticket RD-xxxx" (or only the assignee's phones once someone has it).

What the customer sees:
- Every ticket **their own company** raised in the app - never another company's, and never the
  tickets our team raised about them.
- The status changes (Open / In Progress / Fixed) without our move-back reason, their own
  company's messages, and **only the comments we send as a reply**. Our replies are signed
  "Cargora Support", not with a person's name.
- Never: internal notes, the assignee, the priority we set, edits, or other customers' jobs. A job
  number is looked up only among their own company's jobs.

On a From customer ticket the comment box has two buttons (web and Support phone app):
**Reply to customer** (they see it) and **Internal note** (only our team). Each comment shows
"Sent to customer", "Internal note" or "Customer". On our own tickets nothing changes - every
comment is internal.

Pushes to the customer (Cargora AI app): **Reply to customer** ("Cargora Support replied on
RD-0012") and moving the ticket **forward** to In Progress or Fixed reach the phones of the person
who raised it and of anyone from their company who wrote on it. Tapping opens the ticket. Internal
notes and moving back never push.

Code: `backend/app/api/v1/customer_tickets.py` (the customer side, `/customer/tickets`),
`from_customer` on the ticket and `to_customer` on a comment.

## The old tracker's items
Everything from the old tracker (axioralabs.ai/qa) is copied in once, with
`app/core/old_tracker_import.py` (dry run first, then `--apply`; safe to run again). Each copied
ticket starts its details with "Old tracker: CD-0012" (search for the old number), keeps its raised
date, comments, self-test and QA results (as comments) and attachments. Old statuses become: New /
Assigned = Open; In Development to QA Rejected = In Progress; QA Approved, Ready for Production and
Deployed = Fixed. People are matched to Cargora logins by email; others keep their name only.
Releases are not copied.

## Not in this version
- Email when something is assigned to you.
