---
title: OOC Copy Automation
category: modules
module: ooc-copies
owner: Senthil
status: draft
summary: ICEGATE's final OOC copy of each Bill of Entry is matched to the ERP job and forwarded, with its PDF, to the customer email set for the job's ERP quotation - no forwarding by hand.
---
# OOC Copy Automation

## What it does
ICEGATE mails the customs broker a final **OOC (Out of Charge) copy** for each Bill of Entry, with
the BE print as a PDF. For 4S these arrive in a separate ICEGATE mailbox (imp1@) that never gets
pre-alerts. For every new OOC mail Cargora:

1. **Reads the PDF.** The file name gives the BE number, BE date and port code. Page 1 gives the
   MAWB and the HAWB / HBL number (ICEGATE's fixed layout). Air or Sea: from the ERP job, else
   from the port code (6th character 4 = air cargo).
2. **Finds the ERP job** in the ERP job register (Live IMPEX's job reports) by BE number - the BE
   date decides when there are several. When the register also has the job's HBL, it must agree
   with the PDF's HAWB (ICEGATE may print a long number cut short - that still agrees).
3. **Takes the job's ERP quotation** and the customer email(s) set for that quotation.
4. **Forwards the mail with its PDF** to those emails, from the ICEGATE mailbox itself (the same
   app password as Mail intake).

Plain text and positions - no AI. The ICEGATE mailbox is only read: its mails stay unread.

## Super Admin > ERP & Integrations > OOC Copy Automation
- **OOC copies** - every OOC mail handled: BE, HAWB / MAWB, ERP job, party, quotation, who it went
  (or would go) to, and what happened. "Read now" reads the mailbox at once. In On mode a mail
  that could not be sent can be sent again.
- **Customer emails** - the email(s) for each ERP quotation. Quotations whose OOC copies are
  waiting for an address are listed on top.
- **Settings** - Off / **Watch only** / On, read mails from (date and time), read every N minutes.
- **Mails by type** - all ICEGATE copies that reached the mailbox (OOC, first copy, e-Gatepass,
  LEO and others), from the Mail intake log.

## Statuses
| Status | Meaning |
|---|---|
| Would send | Watch only: everything matched; this is who it would go to |
| Sent | Forwarded to the customer |
| No ERP job | No job with this BE number in the ERP job register |
| HBL differs | The job's HBL and the PDF's HAWB do not agree - not sent |
| No quotation | The ERP job has no quotation in the register |
| No customer email | No email set for the job's quotation |
| No PDF / Send failed | The mail had no PDF / the mail server refused |

## Safety
- Starts **Off**; use **Watch only** first and check the "Would send" list before switching On.
- A mail is handled once only (mailbox + Message-ID), even when read again from an earlier time.
- Anything unmatched is only listed; nothing is sent to a guessed address.
- Keep the ICEGATE mailbox in Mail intake as **Watch only**, so no ICEGATE mail becomes a pre-alert job.

## Needs
- The ERP quotation in the ERP job register: the Live IMPEX job report must carry a **Quotation**
  column (read automatically when present). Without it every copy stops at "No quotation".
- The background reading runs with Mail intake (MAIL_INTAKE_MINUTES above 0, worker server).
