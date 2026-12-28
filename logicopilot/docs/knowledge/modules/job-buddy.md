---
title: Job Buddy (ERP extension)
category: modules
module: job-buddy
owner: Senthil
status: ready
summary: The Chrome extension beside Live IMPEX - the jobs that did not go into the ERP, who sees them, and the small window that corrects and sends them again.
---

# Job Buddy (ERP extension)

The Chrome extension beside Live IMPEX (`logicopilot/erp-extension/`). It reads and shows; it never saves
anything in the ERP. The backend is `app/api/v1/erp_extension.py`.

## Jobs that did not go into the ERP (1.4.0, 28 Dec 2026)
A failed job has no page in Live IMPEX, so the person working there never saw it.

1. The extension asks `GET /ext/failed` once a minute (`erp_panel.failed`).
2. A red number stands on Job Buddy on every Live IMPEX page. A job that has just failed also gets one small
   message ("Correct it" / "Later"). It is shown once, and again only if the job fails again.
3. The panel lists the jobs under "Not in the ERP".
4. A click opens `/fix/<job id>` (`JobFixPage.tsx`) in a small window with no menu: a box for each refused
   value, the documents, Submit. It signs in with a one-time link (`POST /ext/fix-link`).
   A box that is hidden on the job screen (the export port codes) can be corrected here too.
5. Submit saves the values and is the same Retry as on the job screen. The window then shows the result.

## Who sees which job
- The same jobs as the person's Jobs list: every job of their Shipment Types, whoever it is assigned to.
- If branches are set for an operator (Job Owners / My work), only those branches. Clients set there do not
  narrow this list. A job whose branch is not known is always shown.
- Failed in the last 7 days, newest 50.

## Entered by hand
"I already entered it in the ERP" (`POST /jobs/{id}/already-in-erp`, failed jobs only) sets **Job Already
Exists**. The job leaves the list and is not sent again. Who said it is kept in the job's history.

## Installing and updates (1.4.1)
Load unpacked, once per computer, until it is in the Chrome Web Store. Job Buddy looks at GitHub Releases every
6 hours: a new version gives a red "!" on the icon, one notification and a box with the notes and steps. The person
replaces the folder; Chrome does not let the extension do it. Publishing: `erp-extension/README.md`.
