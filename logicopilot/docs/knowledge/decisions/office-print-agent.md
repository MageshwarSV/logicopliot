---
title: "Decision: our own print agent, per-user automatic printing"
category: decisions
module: printing
owner: Senthil
status: ready
summary: Office printing through a small agent we build (not a cloud print service, not a VPN), configured per user by the Tenant Admin, printing each job once.
---
# Decision: our own print agent, per-user automatic printing

**Date:** 2026-11-29 · **Status:** built (P1-P5), pilot pending

## Context
4S Logistics has 100+ ERP data-entry staff who spend real time printing documents, and moved from
printing emails to the job's Print pages dialog. Cargora runs in the cloud and cannot reach their
office printers.

## Options compared
| Option | Verdict |
|---|---|
| **A. Our own print agent** on an office PC / Raspberry Pi, outgoing HTTPS only | **Chosen** - no firewall changes, we control order, copies, retries and confirmation, no third-party fee |
| B. Cloud print service (e.g. PrintNode) | Rejected - an outside service sees the documents, per-printer fee |
| C. VPN from our servers into the office | Rejected - needs their IT, exposes their network, silent failures |
| D. Printer email-to-print | Rejected - no confirmation, no control of order or duplex |

## Decisions taken with the user
- **What prints** = what Print pages prints by default (E-Docket first, then classified documents);
  "Send to office printer" sends exactly the dialog's PDF.
- **Automatic printing is per user**, set by the **Tenant Admin only**: auto print on/off, when
  (**Ready for review** or **After ERP submitted**), printer, desk, copies, hours. Operators cannot
  change their own.
- **Once per job** - never again after a correction re-entered in the ERP.
- **Whose settings:** the **assigned operator's**; no assigned operator → an **"Unassigned"** row the
  Tenant Admin sets like a user.
- **Switches:** the SaaS Admin **allows** the feature per customer first (like Auto ERP); the Tenant
  Admin switches automatic printing on and chooses the **cover sheet** (on/off).
- A **dedicated runner** collects the sets - the cover sheet shows the user's name large and their desk.
- Monitoring through Production Support (health box, alerts, Retry).

## Technical choices
- The **E-Docket for automatic prints** is drawn by the real E-Docket page in a headless browser,
  not re-written in Python - one source, so paper always matches the screen.
- Automatic printing **reads the stamps** extraction and the ERP leave (a sweeper) instead of
  hooking into them - the ERP robot and extraction code are untouched.
- Hold on a print: 1 minute until downloaded, 5 minutes after; only a downloaded-then-lost print is
  marked "may be twice".
