---
title: Email intake & Smart Upload
category: modules
module: email-intake
owner: Senthil
status: ready
summary: How documents get into Cargora - the Email Puller, Smart Upload, zips (also locked ones), Excel, Word, images, pre-alert splitting, duplicates and large zips.
---
# Email intake & Smart Upload

## What it does
Every job starts with documents arriving. There are two ways in:

- **Email Puller** - Cargora reads connected mailboxes (Gmail or Zoho) on a timer. Each new
  pre-alert mail becomes a **job** of the template its mailbox is routed to.
- **Smart Upload** - an operator drops files onto a job. Cargora reads them the same way and
  puts each document into the right slot.

Both paths accept PDFs, images, zips (including zips inside zips and password-protected zips),
Word and Excel files. After intake the documents go to [classification](classification.md) and
then [extraction](extraction.md).

## How it works - Email Puller

```mermaid
flowchart TD
  P("Poll every EMAIL_POLL_MINUTES<br/>skipped while paused"):::intake
  H("Harvest today's unread mail<br/>IMAP PEEK, mail stays unread"):::intake
  C[("Claim by Message-ID<br/>in email_seen")]:::store
  S{"Pre-alert covers<br/>several HAWBs?"}:::rule
  SP("One task per shipment"):::intake
  D{"Same sender and BL/AWB<br/>in the last 30 days?"}:::rule
  DUP("Held on the<br/>Duplicate Jobs list"):::fail
  U("Unpack zips, convert images,<br/>Word and Excel"):::intake
  R{"Mailbox routed<br/>to one template?"}:::rule
  W{"AI matches exactly<br/>one customer?"}:::ai
  PM("Pending Mail<br/>Super Admin chooses"):::people
  J("Job and empty<br/>document slots created"):::intake
  O("OCR and classify every page"):::ai
  UC("Pages that fit no slot<br/>kept as Unclassified"):::people
  X{"Start extraction automatically<br/>and required slots filled?"}:::rule
  E(["Extraction starts"]):::ai
  WT("Waits for the operator"):::people
  P --> H --> C --> S
  S -- "yes" --> SP --> D
  S -- "no" --> D
  D -- "yes" --> DUP
  D -- "no" --> U --> R
  R -- "no, shared inbox" --> W
  W -- "no" --> PM
  W -- "yes" --> J
  R -- "yes" --> J
  J --> O
  O -.-> UC
  O --> X
  X -- "yes" --> E
  X -- "no" --> WT
```

1. **Poll.** A background thread runs `pull_inbox` every few minutes (setting
   `EMAIL_POLL_MINUTES`). Only one worker process runs the poller. If the previous cycle is still
   running, the new one is skipped. A Super Admin can pause all pulling (`email_pull_paused`),
   and each mailbox has its own pause switch on the **Email Puller** screen.
2. **Harvest.** For every connected, un-paused mailbox that belongs to an active tenant,
   Cargora connects over IMAP and fetches **today's unread** mail with PEEK, so nothing gets
   marked as read. This step is quick and runs one thread per mailbox.
3. **Claim.** Each mail is "claimed" by its Message-ID in the `email_seen` table before any work
   starts. That way two runs never process the same mail, and a mail that was already examined
   is never paid for again.
4. **Ex-Bond mails are set aside (since 7 Dec 2026).** Right after the claim, the subject is
   compared with the mailbox's **Ex-Bond subjects** (Email Puller > the arrow on the mailbox's
   row). A mail that matches, or almost matches, is recorded as `exbond` and **no job is made** -
   nothing is split, downloaded, OCR'd, sent to the AI or billed, and it is not read again.
   Example: `EX BOND CHECKLIST APPROVAL __ FATP -MAR MONTH WK -3 APR - DEMAND __ 4S SEA` on the
   Air Import and Sea Import mailboxes. Matching ignores capitals, spaces and punctuation
   (`EX-BOND` = `Ex Bond` = `EXBOND`) and the parts that change every time - numbers, words with
   digits, month names, WK / WEEK, RE / FW - so the whole subject of one real mail can be saved
   as it is. Every other word must be in the subject, in any order; a word of 4+ letters may be
   slightly misspelt, and a saved subject of 5+ words may miss one word. The drawer also lists the
   last 20 mails set aside, to check nothing real was caught.
   **Since 11 Dec 2026 the attachments count too, after the subject** (`exbond.classify`), in this order:
   (1) subject matches an Ex-Bond subject -> Ex-Bond; (2) subject matches a **pre-alert subject**
   (`prealert_subjects`, default `PRE ALERT`, `PRE ADVICE`) -> pre-alert, whatever is attached;
   (3) an attachment's name holds an **Ex-Bond attachment word** (`exbond_attachment_words`, e.g.
   `FATP`, `MLB`) as a whole word -> Ex-Bond - file names at any depth count, and an attached mail
   counts by its file name and its subject; (4) otherwise a pre-alert. The two new lists are set per
   mailbox through the API (`PATCH /email-puller/mailboxes/{id}`); there is no screen for them yet.
   Found on Foxconn's "foxconn exbond" mail: two attached mails "FATP - DEC WK -2 APR DEMAND EX-BOND
   REQUEST" / "MLB - ...", subject without "checklist".
5. **Split pre-alerts (optional).** If the template has *pre-alert shipments* switched on, a mail
   that covers several HAWBs is split into one task per shipment (see below).
6. **Duplicate check.** The house BL / HAWB number is read from the **subject** (free, no OCR):
   sea labels (`BL NO`, `HBL`, `HB#`, `CBL`, `B/L`) and, since 30 Nov 2026, air labels (`HAWB`,
   `HAWB No`, `House AWB`; `_HB#K695105_` counts). A master bill (`MAWB`, `MBL`, `MB#`) and a
   number with no label are never used. If the same sender already sent the same number in the
   last 30 days and it became a job, the mail is held on **Duplicate Jobs** instead of becoming a
   second job. If another copy of the same number from the same sender is being read at that
   moment (no job yet), the later copy is released and checked again on the next poll, when it is
   held (`duplicate_bl.copy_being_read`) - two copies arriving together no longer make two jobs.
7. **Unpack attachments.** Zips are opened at any depth (see rules below). Images that are not
   PDF/PNG/JPG (TIFF, BMP, WebP …) are turned into PDFs. Word (`.doc` / `.docx`) becomes one
   PDF - attached straight to the mail or inside a zip. Excel becomes one PDF per sheet when it
   comes inside a zip, or is read sheet by sheet from its cells on an *Excel by sheet* template.
8. **Create the job early.** A mailbox routed to one template creates the job and its empty
   document slots straight away, so the operator sees it while OCR is still running.
9. **OCR + classify.** Every page is read and matched to a template slot. Pages that cannot be
   placed are kept as **Unclassified** - they are never thrown away.
10. **Extract.** If the template has *Start extraction automatically* on, extraction starts once
   every required slot is filled.
11. **Record.** The outcome (matched, split, duplicate, held, no match …) is written to
    `email_seen`. The mail is deliberately left **unread** in the inbox; `email_seen` is what
    stops it from being processed again.

A shared inbox that is not routed to a single template has to work out **which customer** the
documents belong to. The AI reads the documents and matches them against each template's
identifying values (consignee, IE code, GSTIN …). If nothing matches, or more than one
template matches, the mail goes to **Pending Mail** so a Super Admin can choose the template
by hand.

## Mail table → ERP (Ex-Bond runs, since 9 Dec 2026)

A mail set aside as Ex-Bond can have its **table entered into the ERP**, then answered - never a
Cargora job. Set up per mailbox: Email Puller → the mailbox's drawer → *Enter the mail's table
into the ERP* (`ConnectedMailbox.table_run_config`).

1. **Read the table - documents first (since 11 Dec 2026).** Every Excel attachment (`.xlsx`,
   `.xlsm`, `.xls`) at any depth - also inside attached mails - with a sheet holding every configured
   column is used, all of them in mail order (FATP + MLB = one run; a blank cell never takes its value
   from the previous file). Excel dates are written as `24-Nov-2025`, as the body tables give them.
   Only when no Excel has the columns: the first table in the mail body (newest reply first) that has
   every configured column. Headings match without case, spaces or punctuation. A blank cell in a
   group-level column = same as the line above (one BOE with three part numbers).
   **Other headings** (since 11 Dec 2026): a column of the setup can list the other names it comes
   under in another customer's file - `"also"` on the column, e.g. WH.BOE NO also "BOE", BOE PN also
   "Sub Material", Sum of Match Quantity also "Sum of Total Req QTY", Custom House also "Port"
   (Foxconn BLR's file). Require only what the ERP script uses: the SOFTLINK Ex-Bond script reads BE
   No, Custom House (the branch), Part No and the quantity - a Date or CHA column it never uses only
   makes a differently-headed file fail to read.
   **Default value** (`"default"` on a column, since 11 Dec 2026): used when the file has no such
   column at all or the cell is blank, and the column is then not required to read the file - still
   read under any of its names when it is there. Flextronics' "Ex-Bond List.xlsx" (BOE No / Item /
   Receive Qty) has no Custom House: default INMAA1 (Chennai Sea).
   **Only some lines** (`only_if`, since 11 Dec 2026): `{"column": "Custom House", "in": ["INMAA1"]}`
   enters only the lines holding one of those values; a BOE with no line left is *skipped* and
   answered *NOT ENTERED - Custom House INMAA4*, and the reply's count says how many were left out.
   Both are set through the mailbox API (`table_run_config`), not on a screen yet.
   **Rules for this mailbox** (since 12 Dec 2026, a text box in the Ex-Bond setup): plain words, one
   rule per line - which groups to enter and on which branch. For every mail one AI call reads the
   rules, the mail's subject and each group's values and answers per group: enter or not (a group not
   entered is answered *NOT ENTERED - reason*) and the branch, one of the script's branch options
   (`apply_rules`). The branch goes into the group's values under the script's branch field, so the
   login and every AI step that reads [Branch] use it. Nothing is fixed in code - e.g. "only sea:
   Custom House ending in 1 (INMAA1, INKAT1, INENR1); 4 or 6 is air, not for now; sea = Chennai
   branch; subject BLR = Bangalore branch". When the rules cannot be applied, nothing of the mail is
   entered (the run is failed with the reason). Empty = every group entered, the script picks the
   branch. The rules see everything the mail gives, not only the configured columns: the subject,
   the attachment and attached-mail names, the mail's text and every column of each group's lines
   (`rules_context`) - a Bangalore or Chennai bond is often given only indirectly (a city, plant,
   port, warehouse or code), and the rules say how to read it.
   **May be missing** (`"optional"` on a column, a toggle in the Ex-Bond setup, since 12 Dec 2026):
   a file without that column is still read and the value is left blank, so the rules decide from
   the rest of the mail - e.g. Custom House may be missing, and the rules say "no place given
   anywhere = Chennai". **What the rules assumed is told only on failure:** the rules' answer
   carries a short note when they had to assume something the mail does not say ("The document
   did not mention the place, so I took it as Chennai"). It is kept with the group (`assumed`) and,
   since 18 Dec 2026, **never mixed into the failure reason**: a failed group shows the exact reason
   the ERP run stopped, nothing in front of it.
   **The AI reads a table headed differently** (`ai_read`, a toggle in the Ex-Bond setup, since 18
   Dec 2026): every customer heads the same Ex-Bond list differently (YUZHAN's mail of 16 Dec: *BOE |
   RAW Material part no | Import QTY (A) | Consummed QTY (B)* in the body, plus an annexure Excel full
   of SAP data and pivots), so the fixed names found nothing and 0 BOEs were read. With the toggle on,
   when no table has the configured columns under any of their names, one AI call reads the mail's
   words and every table it carries - each Excel sheet and each body table - and answers which table
   holds the lines (or every table, when they are split over files of the same kind - Foxconn's FATP
   and MLB files are read together, as the normal reading does), which row is its heading row and which heading is each configured column, by
   meaning (`ai_find_table`). **The values are then copied from that table by code, exactly as
   written - the AI never types a BOE, part number or quantity.** A required column it cannot place,
   or an answer it marks unsure, = the run fails with the reason and nothing is entered. Total /
   subtotal lines are left out. The run's note says what was read: *AI read mail body, table 1: WH.BOE
   NO <- "BOE", BOE PN <- "RAW Material part no", Sum of Match Quantity <- "Consummed QTY (B)"*.
   **What the AI should know** (`ai_hint`, a text box under the toggle): plain words for choices the
   headings alone do not settle - for Ex-Bond, *the quantity to enter is the quantity to be ex-bonded
   (consumed / matched / requested / to be cleared), never the original import quantity*.
   **Read the mail again** (button on a failed run that read 0 BOEs, since 18 Dec 2026): reads the
   kept mail again with the mailbox's setup as it is now (e.g. after switching the AI reading on); the
   old run is replaced. Only for a run with no BOE read, so nothing can be entered twice.
   **No branch login = the group fails** (since 12 Dec 2026): when the branch chosen for a group has
   no login, it fails with that reason (add the login, then Retry). It never falls back to the
   script's own login - that one's "kill the other session" step would log the live branch user out.
2. **Group** by one column (WH.BOE NO). Each group = one ERP run. Group-level columns become its
   values (BE No, Custom House), per-line columns its lines (Part No, Sum of Match Quantity) - the
   script's *Fill in same row* step ticks and fills every line. A group the mail already carries a
   result for is **skipped**, never entered twice - unless the setup's *Skip groups the mail already
   has a result for* is switched off (then it is entered again and gets a new result).
3. **Own queue** (`tablerun:queue`, in-process without Redis), so Ex-Bond mails never hold up
   pre-alerts; interrupted groups go back on the queue at restart. A run that read no table (0
   groups) stays *failed* with its note and is never answered - also not by the restart that
   finishes replies a deploy cut off.
4. **One tab per group.** On the branch's live login when there is one (up to its *max tabs* at
   once); otherwise on the script's own login, **one at a time** (a second login with the same ERP
   user logs the first out). A busy server is waited out before a new group starts. The branch
   comes from the script's own first AI rule (the login branch from the Custom House).
5. **Result** = the value the script reads (`ERP_Job_No`). A group that ran everything up to that read
   (Save included) but got no number back is **check ERP**, not failed: it may well be saved, so it is
   never filed again by *Run failed / stuck again* - only by its own *Run again – not in ERP*. Its job
   number can be typed in by hand (*Save job no*), which marks it done and sends the reply again. **Dry run** stops before a chosen step
   (the ERP Save), so a test never files an entry; the reply then says DRY RUN.
6. **Reply** when every group has finished: to the **sender only** (or to the setup's *Send replies to*
   address when filled in - for testing; the setup as it is NOW, not as it was when the mail was
   read, so clearing the test address also covers older mails - since 19 Dec 2026), from the same mailbox, threaded
   as a reply - the mail's own table with the result column (EXBOND JOB NO) added, a failed group
   marked *FAILED - reason* - the whole reason as the run screen shows it, never cut short
   (since 18 Dec 2026; it was cut to 150 characters). A done group shows only its job number. The
   reason is the **actual** one (`_reason`): the robot's own reason, what the ERP itself said in its
   pop-ups during the run ("The ERP said: ..."), and the step it stopped at when the reason is a
   general one; the AI's diagnosis (a guess) only when nothing else says why. A *CHECK ERP* group
   shows its full reason too; in the body and as an Excel file. A table read from several Excel files
   is answered file by file: one table per file in the body, one Excel per file named after it.

The reply goes **by itself only when every group has its result** (setup: *Reply by itself only when
every group has its result*, on by default). Otherwise the run shows *waiting – not all job numbers*:
type the missing job numbers / run them again (the reply then goes by itself), or press **Send the
reply now** to send it as it is.

**Super Admin → Email Puller → Ex-Bond runs** lists every run (waiting / running / done / failed),
its BOEs with job numbers, errors and the last ERP screen, groups **stuck** (running, no change for
20 min), and *Run failed / stuck BOEs again* (the reply is sent again with the whole table) and
*Send the reply again*.

**Ex-Bond Jobs for the person who sent the mail (since 18 Dec 2026).** A Super Admin switches it on
per person: Super Admin → the tenant's **Users** → the **Ex-Bond** switch on that person's row
(`users.exbond_access`, off for everyone by default). That person then sees **Ex-Bond Jobs** (a
warehouse icon) in the sidebar right under Duplicate Jobs, with a badge counting their mails that
have a BOE failed or to check. A quick filter switches between **My mails** (the run's sender =
their login or mailbox address; the default) and **All mails** (every Ex-Bond mail of their
company; a Super Admin sees every company's). Each row: received, subject, status, "2 of 3 done",
reply sent; Received / Status / BOEs sort by a click on the heading (newest first by default). A
row opens to each BOE with its **job number**, or the exact reason it failed / was not entered (the
same words the reply carries), or why no BOE could be read; **Screen** shows the ERP screen the
robot last saw, **Retry** runs a failed BOE again (and *Retry all failed BOEs* every failed one),
after a confirm; the reply then goes again. **Send the reply again** (after a confirm) sends the
mail's reply back to **the person who sent that mail** (its Reply-To) - never to the setup's *Send
replies to* test address, which only the automatic reply and the Super Admin's button use. A
A BOE shows **Done** only once the ERP gave its job number. A *Check ERP* BOE (Save was pressed
but no job number came back - it is probably in the ERP) and a failed one have **Save job no**: the
person types the number they found in the ERP's Import Job list, the BOE becomes Done and the reply
goes again. **Retry** on a *Check ERP* BOE first warns that it may already be saved and asks the
person to confirm it is **not** in the ERP (else it is entered twice); *Retry all failed BOEs* never
takes a *Check ERP* one (since 19 Dec 2026). **Log** shows the robot's step-by-step log of that
BOE's last ERP run (kept on the BOE, `mail_table_run_items.run_log`) - which step ran, was skipped or
waited. It refreshes every 30 seconds.

## Customer portals (since 26 Dec 2026)

Some customers do not mail their pre-alerts: they put each shipment on their own web portal (Foxconn's customs
platform, for 4S). **Super Admin > Mail intake > Portals** keeps one logged-in browser per portal
(`app/core/portal_intake.py`, API `app/api/v1/portal_intake.py`, tables `portal_sources`, `portal_routes` and `portal_shipments`).

- **Settings:** customer, login page address, user ID, password (encrypted), check every N minutes.
- **Shipment types:** one login takes any number of them: Sea or Air, Import (the portal's Bill Of Entry list) or Export
  (its Shipping Bill list). Each has its own custom house, Cargora mailbox (with a template of the same type), start from
  (date and time) and mode: Watch only, On or Off. A new one, or one moved to another type or custom house, starts in
  Watch only; the others stay as they are. If one type fails, the others are still checked.
- **Login:** Cargora fills the user and password; a person types the picture code and the mailed code on the Portals
  tab. No code reads the picture, and a login is never repeated by itself. The session is kept (encrypted) over a
  restart. When the portal ends it, the status says "Login needed" and nothing is taken until someone logs in.
- **Mailed code without typing (optional):** save the mailbox that gets the code (Google or Zoho, with an app password) on
  the portal. After the picture code, Cargora looks there for up to 3 minutes for a code that came after it was asked
  for, and fills it in (`app/core/portal_code_mail.py`). Read-only: the mail stays unread. One found code is used once; if
  the portal refuses it, or none comes, a person types it. The picture code is always typed by a person.
- **Check:** new requests of that custom house and shipment type, applied after the start time, oldest first. Each
  becomes one pre-alert mail (subject with the HBL number, the request's details, its files) in the Cargora mailbox;
  the email puller makes the job as always. Excel files go inside a zip, because the puller reads a directly attached
  Excel only on an "Excel by sheet" template.
- **Not sent:** a request that already has a checklist, BE number or Shipping Bill on the portal (done by hand), or one without files
  (looked at again for 48 hours). "Send" on the list sends one of these anyway. Foxconn's export entries were seen
  without any such mark even when executed (26 Dec 2026), so there Cargora cannot tell what was done by hand.
- **Read only:** only lists, details and files are read; nothing is uploaded, saved or confirmed on the portal.
- The main switch at the top of Mail intake stops portals too. It runs in the worker (`PORTAL_INTAKE=false` turns it off on a server).

## How it works - Smart Upload
1. The operator drops one or more files on a job (`smart_upload`). Files are sent **together in
   one request**, so the classifier can weigh them against each other (for example, three
   invoices land as three rows in the Invoice slot).
2. The same unpacker, image conversion, Word/Excel handling and classifier as email are used
   (`_classify_and_place_files`).
3. A locked zip asks for its password in the upload dialog. There are also options to save the
   password for this customer, or to read the files without the locked zip.

## Special cases
**Password-protected zips.** Saved passwords for the tenant are tried first - those scoped to
this template or sender domain come first, then the most recently used. If none works, the job
is created as **Waiting for Password**: slots empty, nothing read, nothing billed. The operator
enters the password on the job (or chooses *Process without locked files*). Then the whole mail
is read **once**, into that same job. Five wrong passwords lock entry for 15 minutes. Tenant
Admins manage passwords on the **Zip passwords** screen. Passwords are stored encrypted and are
never shown again.

**Pre-alert split.** One air pre-alert can list several HAWBs (in the subject after `//`, or in
a table in the body). The AI reads one record per shipment. Each attachment is matched to its
shipment, in this order: **the mail's own table** (a row holding the shipment's HAWB and a value
that is the attachment's name - INVOICE #, FILE NO, REF, whatever the column is called); the
number in its file name; its text (first pages, then the whole PDF); and last, the model. An
attachment none of these can place is left out rather than put in the wrong job. Each
shipment then runs as if it were a separate mail. If a shipment has no Air Waybill attached, a
one-page **Air Waybill (Pre-Alert)** PDF is built from the mail's own data.

Each split shipment is duplicate-checked for **its own HAWB only** against this customer's jobs of
the last 30 days, before anything is downloaded or read (since 18 Dec 2026). If a recent job
already has that house bill, the shipment is held on **Duplicate Emails** - no job, no reading, no
bill. The other HAWBs in the same mail (its sister shipments) never hold it, and a retried
shipment is never held by the job it made itself. Before this, split shipments skipped the house
bill check: on 18 Dec 2026 the DHL original of a pre-alert 4S had forwarded an hour earlier was
split into the same 13 shipments and all 13 were read and billed again.

**Air consolidation zips.** When a zip has a main folder and sub-folders, the Air Waybill is
taken only from the main folder. Waybills found in sub-folders go to Unclassified.

**Large zips.** On the Document Processing page, a template can:
- *Hold extraction for a large zip* - the documents are read and placed, then the job waits for
  **Run extraction** so someone can check them first;
- *Use the large-job lane* - a mail whose biggest zip is over the size limit goes to its own
  worker, one large job at a time, so it does not hold up the mail cycle for everyone else.

**AI service down.** If an AI call fails (quota, rate limit, outage), the mail is not marked as
"no match". It is held for a 15-minute wait and tried again later. Super Admins see these mails
on the held-emails card and can rerun them.

**One bad mail never stops the others.** The wait is only for a real outage. When the AI is up
but refuses ONE mail's request (an HTTP 400 - an invalid input), only that mail is set aside
(verdict `error`, with the AI's reason in its note) and every other mail carries on. A page image
larger than the model accepts (over 30,000 32-pixel patches) is first scaled down to fit, so an
oversized scan is read instead of refused (`llm._shrink_oversized_images`).

## Business rules
| Rule | Why |
|---|---|
| A mail is claimed by Message-ID before any OCR | OCR and AI cost money; a mail must never be paid for twice or made into two jobs |
| An Ex-Bond mail (subject matches the mailbox's Ex-Bond list) never becomes a job, checked before the split and before anything is downloaded | Ex-Bond checklist approvals reach the same Air / Sea Import mailboxes but are not pre-alerts; read as one, each became a job nobody wanted |
| Duplicate BL check runs before anything is downloaded | A re-sent pre-alert would otherwise cost a full OCR + AI run and give the operator two identical jobs |
| Duplicate check is per sender, 30-day window | Two customers can legitimately quote the same carrier number |
| Nothing a duplicate mail contains is thrown away | A person decides on **Duplicate Jobs**: **Archive** (no job; the mail is kept and can still be processed from Archived) or **Process Anyway** (the full pipeline, a new job) |
| A master bill (MAWB / MBL) never keys the check | One master bill carries many separate house shipments |
| Zip limits: depth 5, 300 files, 300 MB total, 50 MB per file, suspicious compression ratio refused | Protection against zip bombs; limits apply only to what comes out of a zip |
| Files that could not be read are listed on the job ("Files not read") | Nothing should vanish without a trace |
| A Word file attached straight to the mail is read (since 2026-12-01) | JOB-060872: the pre-alert's `.DOC` held all three invoices and packing lists; only PDF/image/zip attachments were taken, so it was dropped and the job had no invoice |
| Signature images, calendar invites, `.DS_Store` etc. are skipped silently | They are never documents and would only clutter the list |
| A locked zip holds the whole job | Big consolidations take a long time to read, so they are read once, complete, not half now and half later |
| Excel by sheet: an Excel sheet with the same invoice number as a PDF already placed goes to Unclassified | The PDF is kept as the source |
| Excel sheets are billed at intake: 20 data rows = 1 page, minimum 1 per non-empty sheet | Classification and server work cost money even when a sheet is not extracted |
| Pre-alert split only when at least two shipments are found, each with its own attachment | A mail that only *looks* like several numbers must never become empty jobs |
| A split shipment is held when a recent job of the customer already has its own HAWB; its sister shipments' numbers never count | A second copy of a split pre-alert (forwarded and original) must not become a second set of jobs |
| A HAWB the model reports but that is not printed in the mail is ignored | Prevents invented shipments |
| A switched-off tenant's mailboxes are never read | Tenants > Disable must fully stop intake |

## Where in the code
| What | Where |
|---|---|
| Poller, harvest, claim, per-message pipeline | `backend/app/core/email_puller.py` - `start_scheduler`, `pull_inbox`, `_pull_inbox`, `_harvest_mailbox`, `_claim`, `_process_one_message` |
| Pre-alert split | `core/prealert_shipments.py` - `plan_split`, `read_shipments`, `assign_attachments`, `build_awb_pdf`; puller side `_split_into_shipment_tasks`, `_settle_split_parent` |
| Zip unpacking (shared) | `core/attachment_unpack.py` - `unpack_attachments` |
| Zip passwords | `core/zip_passwords.py` (`candidate_passwords`, `save_password`); `email_puller._hold_for_password`, `resume_held_job`; endpoint `jobs.unlock_held_job`; API `api/v1/zip_passwords.py` |
| Excel by sheet | `core/excel_intake.py` - `intake_excel_files`; cell reading `core/excel_text.py` |
| Word / Excel to PDF | `core/office_convert.py` (LibreOffice) |
| Other images to PDF | `core/image_convert.py` - `convert_files` |
| Duplicate BL | `core/duplicate_bl.py`, `core/email_bl.py`; screen API `api/v1/duplicate_emails.py` |
| Unmatched mail | `api/v1/pending_mail.py` (Super Admin) |
| Large-job lane | `core/large_job_lane.py`; `email_puller._hand_large_mail_to_lane`, `_large_mail` |
| Optional Redis mail queue | `core/mail_queue.py` |
| Smart Upload | `api/v1/jobs.py` - `smart_upload`, `_classify_and_place_files` |
| Mailbox management | `api/v1/email_puller_mailboxes.py`; screen `frontend/src/pages/super-admin/EmailPullerPage.tsx` |
| Ex-Bond mails | `core/exbond.py` (matching), `email_puller._exbond_hit`; drawer `pages/super-admin/ExbondDrawer.tsx` |
| Mail table → ERP | `core/mail_tables.py` (read / group / reply table), `core/mail_table_runs.py` (runs, queue, reply); API `api/v1/mail_table_runs.py`; screens `pages/super-admin/TableRunSetup.tsx`, `MailTableRunsCard.tsx` |
| Screens | `pages/jobs/DuplicateEmailsPage.tsx`, `pages/jobs/HeldPasswordPanel.tsx`, `pages/super-admin/PendingMailPage.tsx`, `pages/super-admin/HeldEmailsCard.tsx`, `pages/tenant-admin/ZipPasswordsPage.tsx` |

## Settings
- Server (`.env`): `EMAIL_POLL_MINUTES`, `MAIL_QUEUE`, `GMAIL_USER` / `IMAP_HOST` (old shared inbox only), `PARALLEL_OCR_WORKERS`.
- Platform (system settings): `email_pull_paused`, `email_poll_workers`, `large_job_parallel_calls`.
- Per template (Document Processing / Template Settings): `prealert_shipments`, `auto_extract`,
  `large_zip_hold`, `large_zip_mb`, `large_job_lane`, `excel_mode`, `excel_ignore_patterns`.
- Per mailbox (Email Puller): tenant, template, paused, Ex-Bond subjects (`exbond_subjects`, in the row's drawer).
- Per mailbox (API only for now): `exbond_attachment_words` (FATP, MLB) and `prealert_subjects` (default PRE ALERT, PRE ADVICE).
- Per mailbox: `table_run_config` - Mail table → ERP (script, group-by column, column → field map with other headings `also`, a `default` and `optional` (may be missing), `only_if` line filter, `rules` (plain-word rules: enter or not, branch), `ai_read` + `ai_hint` (the AI reads a table headed differently), result column, reply, dry run).

## Design decisions
- **Harvest then process.** Fetching is cheap and runs one thread per mailbox. The expensive
  OCR/AI work goes through one shared pool, so a quiet mailbox's worker can help a busy one.
- **Mailbox routed to one template = trusted.** No customer matching is needed, and the job
  appears immediately. Shared inboxes still match by document content, never by sender address.
- **Password zips: hold the whole job** was chosen over "process what's readable now, add the
  rest later". The latter is only available through *Process without locked files*.
- **Large jobs = zip size only** (default over 5 MB), handled one at a time, so small jobs keep
  their normal speed.
- **Pre-alert split happens before any job exists**, in the task list, so the shipments run side
  by side instead of one after another.

## Sea or Air, Import or Export (29 Dec 2026, RD-0031)
A mailbox makes jobs of its own template, but several people's mail rules send every pre-alert to the Air
Import mailbox. Before the job is made, `core/shipment_kind.py` reads the attachments' own text and the subject:
- a **bill of lading form** and no air waybill form is sea, and the other way round. For scans the subject
  decides, only when it says SEA / OCEAN / LCL / FCL / VESSEL and nothing of air (or the reverse);
- an Indian port under the form's loading box is export, under its discharge box import.

The job is then made on the template with the same name but for that word (*4S - Air Import* -> *4S - Sea
Import*), with a note in the job's history. Not sure = the mailbox's own template, as before. A template for
both (*Sea/Air Export Pharma*) is never changed. Replayed on 2,445 jobs of December 2026: the 5 sea mails in
Air Import and 2 in Air Export move, nothing else does.

## A mail that fails while being read
- A PDF's own text (`OCR_ENGINE=pdftext`) can hold control characters such as NUL, which the
  database refuses. They are removed when the text layer is read (`core/docai.py` `_clean_text`),
  so such a PDF reads like any other (7 Dec 2026: three pre-alerts failed 15 times on this).
- Any other unexpected error while a mail is read no longer leaves an empty job in "Document
  Classifying" with the mail stuck at "being read": the half-made job is removed and the mail is
  set aside (verdict `error`, with the reason) - not read again by itself; Reexamine can retry it.
