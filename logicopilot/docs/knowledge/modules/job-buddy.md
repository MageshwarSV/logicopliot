---
title: Job Buddy (ERP extension)
category: modules
module: job-buddy
owner: Senthil
status: ready
summary: The Chrome extension beside Live IMPEX - the jobs that did not go into the ERP, who sees them, and the window that corrects and sends them again.
---

# Job Buddy (ERP extension)

The Chrome extension beside Live IMPEX (`logicopilot/erp-extension/`). It reads and shows; it never saves
anything in the ERP. The backend is `app/api/v1/erp_extension.py`.

## When a job is opened
The panel opens by itself beside every job opened in Live IMPEX (1.4.3). Closed with the cross, it stays closed for
that job and opens again with the next one. On the job list and other pages it opens only on a click. While a job is open in any window,
those other pages hide their character: only the one beside the job is on the screen.

What it shows, from the top (1.4.4): the red strip "N jobs pending - Fix errors" (opens the failed list), the job with
"Quick Fix in Cargora" (the job in a window of its own like a failed job, but on Document Capture), the documents by kind with how many came, "AI assumed these" and
the folded job details.
- **ERP login page:** no character and no message there (1.4.5); failed jobs are told on the first page after the login.
- **Quick Fix and the ERP:** a job already in the ERP can be sent again only where its entry script has the
  `ERP_Job_No has a value` branch (`erp_resubmit.py`). On 28 Dec 2026 only 5WAY's script has it, none of 4S's. The
  window says which it is.
- **Documents:** "0 - missing" only for a kind that is **required** in the template and has no file (`erp_panel._missing`).
  Cargora does not know how many bills should have come, so it shows only how many did.
- **AI assumed these** (`assumed` in `lib/core.js`): the values waiting for a check, plus AI's nearest tariff code, a
  country taken from the shipper and a party AI matched. Equal ones become one row ("all 15 invoices"). `plainWhy`
  turns the server's reason into a few words. The rest is under job details.

## Jobs that did not go into the ERP (1.4.0, 28 Dec 2026)
A failed job has no page in Live IMPEX, so the person working there never saw it.

1. The extension asks `GET /ext/failed` once a minute (`erp_panel.failed`).
2. A red number stands on Job Buddy on every Live IMPEX page. A job that has just failed also gets one small
   message ("4 jobs failed" in red, "Correct now" / "Later"). It is shown once, and again only if the job fails again.
3. The panel lists the jobs under "Failed jobs".
   Each job is a card: customer, job number, its errors in a few words ("Destination port code is missing", at most
   3 - `erp_panel._errors`, from the ERP's own rules) and one button. "Check ERP first" means the run ended after
   data may have gone in, so the job can be in the ERP already.
4. A click opens `/fix/<job id>` in a window of its own that fills the screen: the full job screen
   (`JobRunPage` with `popup`) without the app menu, the stages as a row on top. It signs in with a one-time
   link (`POST /ext/fix-link`).
5. The person corrects the values and presses Retry there. It is the same Retry as on the job screen: the job
   goes to the ERP again.

## Who sees which job
- The same jobs as the person's Jobs list: every job of their Shipment Types, whoever it is assigned to.
- If branches are set for an operator (Job Owners / My work), only those branches. Clients set there do not
  narrow this list. A job whose branch is not known is always shown.
- Failed in the last 7 days, newest 50.
- Not listed: a failed job that someone has entered in the ERP by hand since (same invoice number, party and
  import / export in the ERP job register, which is read twice a day). The panel says how many.

## Entered by hand
"Already in the ERP" (`POST /jobs/{id}/already-in-erp`, failed jobs only) sets **Job Already
Exists**. The job leaves the list and is not sent again. Who said it is kept in the job's history.

## Installing and updates (1.4.1)
Load unpacked, once per computer, until it is in the Chrome Web Store. Job Buddy looks at GitHub Releases every
6 hours: a new version gives a red "!" on the icon, one notification and a box with the notes and steps. The person
replaces the folder; Chrome does not let the extension do it. Publishing: `erp-extension/README.md`.
