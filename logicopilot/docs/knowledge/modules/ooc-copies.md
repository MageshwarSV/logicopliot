---
title: OOC Copy Automation
category: modules
module: ooc-copies
owner: Senthil
status: draft
summary: ICEGATE's final OOC copy of each Bill of Entry is matched to the ERP job and forwarded, with its PDF, to the customer emails set for the job's ERP quotation name + branch - from OOC's own mailboxes, separate from Mail intake.
---
# OOC Copy Automation

## What it does
ICEGATE mails the customs broker a final **OOC (Out of Charge) copy** for each Bill of Entry, with
the BE print as a PDF. For 4S these arrive in a separate ICEGATE mailbox (imp1@) that never gets
pre-alerts. For every new OOC mail Cargora:

1. **Reads the PDF.** The file name gives the BE number, BE date and port code. Page 1 gives the
   MAWB and the HAWB / HBL number (ICEGATE's fixed layout). Air or Sea: from the ERP job, else
   from the port code (6th character 4 = air cargo).
2. **Finds the ERP job** in the ERP job register (the robot's daily Live IMPEX Pending / Completed
   Jobs download) by BE number - the BE date decides when there are several. When the register
   also has the job's HBL, it must agree with the PDF's HAWB (ICEGATE may print a long number cut
   short - that still agrees).
3. **Takes the job's ERP quotation name + branch**:
   - from the daily Pending Jobs download (its Quotation and Quotation Branch columns) - this works
     for every job, made in Cargora, made by hand in Cargora or made directly in Live IMPEX;
   - else, for a job Cargora made, from the Cargora job (Erp Entry Name + branch).
4. **Takes the customer emails** added in Super Admin for that quotation name + branch. **Only the
   quotation name + branch pairs added to the list are forwarded** - nothing is sent by default.
   When the branch is not known, the name's emails are used only if every branch of that name in
   the list has the same emails.
5. **Forwards the mail with its PDF** to those emails, from the OOC mailbox itself.

Plain text and positions - no AI. The OOC mailbox is only read: its mails stay unread.
Works for any customer: the quotation names and branches come from that customer's own
Quotation Master (Reference Values of the quotation address field).

## OOC mailboxes - separate from Mail intake
OOC has its own mailboxes, added and run on this screen like Mail intake's (add with app
password - the login is tested - then Watch only, Test, Go live, Pause). Mail intake never reads them, so
no ICEGATE mail becomes a pre-alert job, and nothing on this screen changes Mail intake. A mailbox
belongs in one of the two, not both.

## Super Admin > ERP & Integrations > OOC Copy Automation
- **OOC copies** - every OOC mail handled: BE, HAWB / MAWB, ERP job, quotation name + branch (and
  where it came from), who it went (or would go) to, and what happened. "Read now" reads the
  mailbox at once. In On mode a mail that could not be sent can be sent again.
  **Send test** forwards one copy to the test email only.
- **Customer emails** - the list of customers to forward to: only the quotation name + branch pairs
  added here. **Add customer** picks the quotation name and its branch from the customer's
  Quotation Master (names with OOC copies waiting are shown first), then the emails. Edit or
  remove a row; a removed row's copies are no longer forwarded. "OOC waiting" counts copies held
  because their quotation is not in the list.
- **Mailbox settings** - Watch only / Test / Go live (On) / Pause, test email, name, new app
  password, read mails from (date and time), read every N minutes, remove.

## Testing before going live
| Mode | What happens |
|---|---|
| Watch only | Reads and matches; shows who it would send to. Nothing is sent. |
| Test | Every matched copy goes **only to the test email**, subject "[TEST]", naming who it would go to live. Customers get nothing. |
| On (live) | Forwarded to the customer emails in the list. |
| Paused | Not read. |

A copy sent only to the test email is not sent to the customer later by itself: after going
live, use **Send** on its row if the customer should still get it.

## Statuses
| Status | Meaning |
|---|---|
| Would send | Watch only: everything matched; this is who it would go to |
| Test sent | Test mode / Send test: forwarded to the test email only |
| Sent | Forwarded to the customer |
| No ERP job | No job with this BE number in the ERP job register |
| HBL differs | The job's HBL and the PDF's HAWB do not agree - not sent |
| No quotation | Neither the register nor the Cargora job has the job's quotation name |
| No customer email | The job's quotation name + branch is not in the Customer emails list |
| No PDF / Send failed | The mail had no PDF / the mail server refused |

## Safety
- A new mailbox starts in **Watch only**; check the "Would send" list, then **Test** with your own
  test email, before going live.
- A mail is handled once only (mailbox + Message-ID), even when read again from an earlier time.
- Anything unmatched is only listed; nothing is sent to a guessed address.

## Needs
- The Live IMPEX Pending / Completed Jobs report should show **Quotation** and **Quotation Branch**
  columns - the register reads them automatically when present. Until then only jobs made in
  Cargora get their quotation (from the Cargora job).
- The background reading runs in the worker process (MAIL_INTAKE_MINUTES above 0), in its own
  thread.
