---
title: Mail intake (auto-forward from the customer's mailbox)
category: modules
module: email-intake
owner: Senthil
status: ready
summary: Pre-alerts copied from the customer's own mailbox into Cargora's mailbox by plain-word rules - no forwarding by hand, no AI.
---
# Mail intake (auto-forward)

## Why
Customers' staff forwarded pre-alerts to Cargora's mailboxes (e.g. `cargora.airimport@…`) by hand.
Many were never forwarded: at 4S, Nokia Air Import, 25 Nov - 9 Dec 2026, 216 pre-alerts arrived and 49
reached Cargora. Mail intake reads the customer's own shared mailbox and copies each pre-alert
automatically, so every one becomes a job.

## What it does
1. A **source** is the customer's own mailbox (e.g. `airimport@4slogistics.com`), added in
   **Super Admin > Mail intake** with its app password (tested on the spot, stored encrypted).
   Each source carries **one shipment type** (Air Import, Air Export, Sea Import, Sea Export), chosen in
   the Add dialog, which then shows the Cargora mailbox that type's mail goes to. Its rules can only copy
   into a Cargora mailbox whose **template** has that shipment type (the template is set per Cargora mailbox
   on the Email Puller page), and a new rule picks that mailbox by default. The type can be changed on the
   mailbox's Configuration tab only while no active rule forwards to another type. Sources added before
   12 Dec 2026 got their type from the templates their rules already used.
   A source that gets **more than one kind** of mail (e.g. jose@4slogistics.com: Air Import and Sea Import
   pre-alerts) takes the type **Several (each rule says where)**: each of its rules names the Cargora mailbox
   it forwards to (any of the customer's mailboxes that has a template). Put the narrow rule first (e.g. Sea:
   ALERT + LCL / FCL / HBL / MBL / B/L), then the wide one (Air: every other pre-alert) - the first match wins.
   The list can be filtered by **Customer**, by **Forward to** (the Cargora mailbox the active rules copy into,
   or "Not forwarding" for a mailbox with no active rule) and by a search on name, address or customer.
   A source can have a **Name** (e.g. "Nokia Air Import pre-alerts"), given in the Add dialog and changed
   on its Configuration tab; the list and the mailbox's page show it above the address, and the search
   finds it. Renaming never changes the approval or the mode.
2. Every few minutes the new mail in its Inbox is read - **headers only, read-only**: nothing is ever
   marked read, moved, deleted or sent from the customer's mailbox.
3. **Rules** decide which mails go where - plain words, no AI:
   - *Subject must contain* (all of them), *any of* (at least one), *never if* (none of them),
   - *only these senders* / *never these senders* (part of the From address),
   - *copy into*: the customer's Cargora mailbox of the source's shipment type (Email Puller page).
   Upper/lower case and extra spaces are ignored. Rules are checked in *order*; the first match wins.
4. A matching mail is **copied unchanged** (original sender and attachments) into the Cargora mailbox,
   **unread and dated now** - the email puller reads today's unread mail and makes the job as before.
   Cargora's duplicate check (same B/L or HAWB is held) still applies.
5. Every mail looked at is written to the **log**: Forwarded / Would forward / Waiting for approval /
   Skipped / Same shipment / Error, and why.

## Modes - every new source and rule starts in Watch
| Mode | What happens |
|---|---|
| Watch only | Mails are checked and logged ("would forward"); nothing is copied |
| On | Matching mails are copied as they arrive |
| Paused | The mailbox is not read |

Go-live for a new source: add it, add the rules, **Test on past days**, run in Watch for a few days
and compare the log with what the team forwards by hand, then switch **On** and ask the team to stop
forwarding those mails by hand.

## Approval - each rule on its own
Forwarding is approved **rule by rule** on the Approval tab, not for the whole mailbox at once.
Editing one rule never stops the others.

| What you do | What happens |
|---|---|
| Add a rule | It shows **New - waiting for approval**. The approved rules keep forwarding. A mail only the new rule matches is logged **Waiting for approval** and held (On mailbox) or **Would forward** (Watch). |
| Edit a rule (words, senders, attachment, order, copy-into, "every mail in a thread") | It shows **Edited - waiting for approval** and keeps forwarding on its **approved copy** until the edit is approved. The Approval tab shows the approved copy next to the edit. |
| Rename a rule | Nothing to approve. |
| Switch a rule off or delete it | Takes effect at once, no approval. Mails it held are marked not forwarded. |
| Approve a rule | Its current version forwards from now on. With **Also forward the held mails** on (the default) the mails it held while waiting are copied now - each mail once, never a second copy. With it off they are marked not forwarded. |

The mailbox **mode** (Watch / On / Disabled) is the master switch and rule changes never change it.
A mailbox can be switched **On** once at least one rule is approved; **Approve all and switch On**
approves every waiting rule (without forwarding their held mails) and switches it On.
Held mails are forwarded only while the mailbox is On and email pulling is on; otherwise they stay
held until the rule is approved again with it on.
The mailboxes that were approved or On before per-rule approval (19 Dec 2026) had all their active
rules marked approved, so nothing stopped forwarding.

## Test on past days
Runs the current rules over the last 7-60 days of the source (read-only) and shows how many mails
would be forwarded, how many the team forwarded by hand (from the mailbox's Sent folder), how many of
those the rules catch, and the pre-alerts that were never forwarded. Use it to write and tune rules.

## Rules that matter
- **Reading starts from now.** The first check only notes the newest mail; old mail is never sent.
- **Each mail once.** A mail (Message-ID) is handled once per source, even after a restart.
- **One pre-alert thread, one job.** A pre-alert thread runs for days and every reply in it matches
  the same rule. A mail whose *References* / *In-Reply-To* name a mail this source already sent on
  (within 30 days) **and** whose subject is that mail's subject (RE: / FW: aside) is logged
  **Same shipment** and not copied. A fresh pre-alert carries no References and is never affected.
  A new pre-alert that an agent sends inside an old thread is copied as usual: its subject carries a
  new BL / AWB / date (Kuehne + Nagel sends every new Nokia ocean BL as a reply in one long thread;
  DHL sends each day's Nokia pre-alert in the same thread - on 14-15 Dec 2026, 47 of 77 held mails
  were such new shipments). The subject alone never holds a mail: at 4S six different Nokia
  shipments share their first 60 characters. Without this rule, 4S air cargo's 163 shipments over
  60 days arrived as 379 mails, and Cargora's own duplicate check could hold only 16 of the 216
  repeats because those subjects carry no house-bill number for it to read.
- **An export agent's reply that brings the invoice (RD-0044, 29 Dec 2026).** Kuehne + Nagel books an
  export first and sends the shipper's invoice later as a "RE:", which the rule skips. On an *export*
  mailbox with the shipment check or AI check on, such a reply is sent when no number of its subject is
  known to Cargora (a job, a sent mail, a mail forwarded by hand) and either a file is named as an
  invoice, or the shipment's earlier mail made no job and this one has documents. Booking
  confirmations, checklists, B/L copies, Scomet letters, quotes and an invoice already in the ERP
  register stay skipped (`reply_with_invoice`). Replay of 14-29 Dec: 28 or fewer of 593 replies.
- **Every mail in a thread is a new pre-alert (a setting on one rule, off by default).** Some agents
  keep even the subject: DHL sends each new Nokia pre-alert to Jagan (`airimport@`) inside one thread
  with the same subject, and the 17 Dec 2026 mail still said "16-12-2026". The rule above holds such
  a mail as Same shipment, so the team forwarded it by hand (15-17 Dec 2026: 5 DHL mails, up to
  4 h 20 min late). With this switch on for a rule, a mail that rule matches is copied even when it
  answers a mail already sent - the log says "same thread, but this rule takes every mail in it as a
  new pre-alert". It works only on mail dated from the moment it is switched on: mail held before
  (already forwarded by hand) is never sent again, also not by a *Re-check from*. A mail whose date
  cannot be read is held as before. Turn it on only for a rule narrowed to that agent (sender and
  subject words) - every other rule keeps holding repeats. If the agent ever resends the same AWBs,
  Cargora's house-bill check holds the copy on Duplicate Emails before any document is read.
  Changing it is a rule edit: that rule waits for its own approval and forwards on its approved
  copy meanwhile.
- **A failed copy is tried again** at the next check; reading stops at that mail so nothing is skipped.
- **No loops.** Mail sent from one of Cargora's own mailboxes is never copied, and a Cargora mailbox
  cannot be added as a source.
- **No empty rules.** A rule needs at least one word under *must contain* or *any of*.
- **The operator who copied it in owns the job.** Mail intake copies a mail unchanged, so its
  sender stays the forwarding agent and the job used to land Unassigned. When the source
  mailbox is itself a registered operator's login (`jose@`, `kamatchi@`, `muthu@`, `arun@`,
  `importdocs@`, `imports@`, `operation@`, `airimport@` all are), the job is assigned to that
  operator. A sender who is themselves an operator still wins; a mailbox that belongs to no one
  (`cdcimports@`, `4sair.export@`) assigns nobody, exactly as before. This is not the old
  routing guess from WHICH Cargora mailbox a mail landed in - one mailbox here is one person.
  When **two** operators' mailboxes copied the same mail in, nobody is assigned: `imports@`
  (Mruthanjayan) and `muthu@` (Muthu) are both sent the same pre-alerts - 7 of 159 forwarded
  mails in a month - and there is no way to say whose job it is.
- **Passwords**: Super Admin only; stored encrypted (`app/core/mail_crypto.py`); never shown again.

## Example: 4S, Nokia Air Import
Source `airimport@` → `cargora.airimport@`. *Must contain* `NOKIA`; *any of* `PRE ALERT`, `PRE-ALERT`,
`PREALERT`, `PRE ADVICE`; *never if* `RE:`, `CHECKLIST FOR APPROVAL`, `APPROVAL PENDING`, `BOE COPY`,
`REVISED`, `CORRECT INVOICE`, `ADDRESS CONFIRMATION`, `AUTOMATIC REPLY`, `UNDELIVERABLE`; *never these
senders* the customer's own domain. A second rule for CEVA (`//PRE-ALERT//`, sender `@cevalogistics.com`),
whose subjects do not name Nokia. Tested on 7 days of real mail: all 17 hand-forwarded pre-alerts caught,
56 more that were never forwarded.

## Where in the code
- `backend/app/core/mail_intake.py` - the check, rule matching, test on past days, scheduler.
- `backend/app/models/mail_intake.py` - sources, rules, log. `backend/app/api/v1/mail_intake.py` - Super Admin API.
- `frontend/src/pages/super-admin/MailIntakePage.tsx` - the page.

## Settings
- `MAIL_INTAKE_MINUTES` (server `.env`): minutes between checks; 0 = off (the default - tests, local).
- It runs in the process that owns the `mail_intake` part (`PROCESS_ROLE` all / worker) and holds the
  singleton worker lock. `MAIL_INTAKE_TENANTS` (optional, tenant ids) limits a server to those
  customers - for running it on a customer's own dedicated server later.
