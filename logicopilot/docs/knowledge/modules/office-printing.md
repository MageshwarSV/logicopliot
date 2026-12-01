---
title: Office printing (print agent, automatic printing)
category: modules
module: printing
owner: Senthil
status: ready
summary: Printing job documents on printers inside a customer's office - by hand from Print pages, or automatically, once per job, on the assigned user's printer.
---
# Office printing

## What it does
Cargora runs in the cloud and cannot reach a printer inside a customer's office. A small
**print agent** runs on an always-on office PC (Windows) or a Raspberry Pi. It asks Cargora for
prints over **outgoing HTTPS only** (no ports opened, no VPN), downloads each PDF, prints it on
the local printer and reports back.

Two ways a job is printed:
- **By hand** - Print pages → **🖨 Send to office printer**: the same PDF the dialog builds.
- **Print pages contents** (since 1 Dec 2026): the E-Docket, then a **Document Cross-Verification**
  sheet (ticked by default when the template has checks; *To check* - mismatch, review, missing -
  at the top, then *Matched* incl. accepted), then the documents. Drawn in the browser
  (`pages/jobs/crossVerificationPdf.ts`); ₹ prints as "Rs.". It opens with a note to the
  Documentation Specialist (use the indicator to finalize the Check List) and every page ends
  "Prepared by Cargora using Cross-Document Validation Skill."
- **Automatically** - once per job, on the **assigned user's** printer, at the moment the
  Tenant Admin set for that user: **Ready for review** (extraction finished) or **After ERP
  submitted** (the ERP entry succeeded).

Built for 4S Logistics: 100+ ERP data-entry staff; a dedicated runner collects the printed sets
and puts each on the assigned user's desk - the **cover sheet** (user's name in large letters,
desk, job) makes that possible.

## Status
| Phase | What | State |
|---|---|---|
| P1 | Print queue, agent API, the agent, pairing, test print | Built |
| P2 | Printers screen, SaaS Admin "allow", Send to office printer, cover sheet | Built |
| P3 | Per-user settings, Unassigned row, bulk set | Built |
| P4 | Automatic printing (ready for review / after ERP), once per job | Built |
| P5 | Monitoring, alerts, Support retry | Built |
| P6 | Pilot with a real printer on SIT, then one 4S location | **Pending** |

## Switches (three levels)
| Level | Who | Settings |
|---|---|---|
| Customer | SaaS Admin (Tenants → **Printing**) | **Allow office printing** - off by default; off = nothing prints, waiting prints cancelled |
| Customer | Tenant Admin (**Printers**) | Automatic printing on/off, Cover sheet on/off, agents, printers, Test print |
| User + "Unassigned" row | Tenant Admin only | Auto print, When (Ready for review / After ERP submitted), Printer, Desk / location, Copies, Print hours |

Operators see their own setting (read-only) in Print pages; they cannot change it.

## How a print happens
1. **Queue.** A print = a PDF in `print_jobs` for one printer (status `queued`).
2. **Agent.** The agent long-polls `GET /print-agent/next` (answers within ~1 s of a print
   arriving), downloads the PDF, prints, posts the result. A heartbeat every minute records
   its version, platform and the printers it sees.
3. **Result.** `printed`, or a failure: retried 3 times in all (waiting 1, 2, 4 minutes), then
   `failed` - shown with the printer's message and a **Retry** button.

```mermaid
sequenceDiagram
  box rgba(99,102,241,0.08) Cargora
  participant C as Cargora server
  end
  box rgba(34,197,94,0.10) Customer office
  participant A as Print agent (office PC)
  participant P as Printer
  end
  Note over C: the job reaches the user's When moment
  C->>C: build the PDF, add it to print_jobs as queued
  A->>C: GET /print-agent/next (long poll)
  C-->>A: the PDF, within about 1 second
  A->>P: print
  alt printed
    rect rgba(16,185,129,0.14)
    A->>C: result printed
    end
  else printer error
    rect rgba(239,68,68,0.14)
    A->>C: failure, retried after 1, 2 and 4 minutes, then Failed with a Retry button
    end
  end
  loop every minute
    A->>C: heartbeat with version and printers seen
  end
```

### What an automatic print contains
What Print pages prints by default, except the Cross-Verification sheet (Print pages only, for now):
1. Cover sheet (if on) - assigned user's name, desk, job number, BL/HAWB, mode, customer, branch, pages, time, why it printed.
2. The **E-Docket** front and back - drawn by opening the real E-Docket page in a **headless
   browser** on the server (Playwright Chromium), exactly as Print pages draws it.
3. Every classified document, in template order (Excel sheets as text pages).

If the E-Docket cannot be drawn (no browser on the server, page did not load), the documents
still print and the print carries a note saying why.

## Business rules
- **Once per job.** The first automatic print of a job is the marker: a correction re-entered in
  the ERP, a re-extraction or a reassignment never prints again. Further copies: Send to office printer.
- **Whose settings:** the job's **assigned operator**; no assigned operator → the company's
  **Unassigned** row (set up like any user).
- **After ERP:** a job whose ERP entry fails is not printed; it prints when a retry succeeds.
- **Never the backlog:** only jobs that reach their print moment after automatic printing was
  switched on (`tenants.auto_print_enabled_at`), within a 6-hour look-back.
- **Print hours:** outside the user's hours the print waits, and expires 12 hours after it could
  first print - no flood of old paper in the morning.
- **Possible double print:** a print downloaded by the agent that then went silent is offered
  again and marked **"may be twice"** - shown, never hidden. One never downloaded goes back quietly.
- PDFs are deleted once printed / expired / cancelled; failed ones are kept 7 days for Retry. The
  agent deletes its copy right after printing - no documents stay on the office computer.
- Printing never changes the job, never blocks extraction or the ERP, and is never billed.
- Customers are isolated: an agent only sees its own customer's printers and prints.

## Monitoring (P5)
- **Application Health → Office printing** (once any customer is allowed): agents online, printed /
  failed today, prints waiting over 30 min. An agent **with printers** silent 10+ minutes is
  **Down** in office hours (Mon-Sat 9:00-19:00 IST), a warning outside them.
- **Alerts** (support log + email + support phone push, not repeated within the hour): "Print agent
  offline" (per agent, office hours) and "Print failed" (after retries).
- **Support → Application Health** panel: every customer's agents and failed prints with **Retry**
  (Support can only retry; each retry is in the support activity log).
- **Tenant Admin → Printers:** a red "Printing needs attention" banner; red count on the menu.

## The agent (logicopilot/print-agent/)
- One Python file, standard library only. Windows prints through SumatraPDF (silent); Linux / Pi
  through CUPS (`lp`, waits for the job to finish). `socket://<ip>:9100` sends the PDF straight to a
  printer that prints PDF; `folder://<path>` saves it (testing).
- Pairing: Printers → Add agent → one-time 8-character code (30 minutes, only its hash kept) →
  `cargora_print_agent.py --server <cargora> --pair <CODE>`. The agent then holds its own token
  (only its SHA-256 kept). **Revoke** stops it at once.
- Token + server in `cargora_print_agent.json` next to it (never committed); log kept 7 days.
- Updates itself from `GET /print-agent/update` when Cargora has a newer `VERSION`.
- Install steps: `logicopilot/print-agent/README.md`.

## Where in the code
- Models: `backend/app/models/print_agent.py` (PrintAgent, Printer, PrintJob, PrintProfile);
  tenant switches in `models/tenant.py`. Migrations `k1printagent01` … `k4autoprint01`.
- Queue, cover sheet, per-user settings, monitoring: `backend/app/core/printing.py`.
- Automatic printing (sweeper, PDF, headless E-Docket): `backend/app/core/auto_print.py` - runs in
  the **worker** process (`PROCESS_ROLE` all/worker, part `printing`), every 20 s, reading only the
  stamps extraction and the ERP leave.
- API: `backend/app/api/v1/printing.py` - `/printing/*` (admins, Support for overview/retry, job users
  for Print pages) and `/print-agent/*` (the agent, header `X-Print-Agent-Token`).
- Health box / alerts: `core/support_health.py`, `core/support_alerts.py`.
- Screens: `frontend/src/components/PrintingSettingsPanel.tsx`, `PrintPeopleSection.tsx`,
  `PrintingMonitorPanel.tsx`, `pages/tenant-admin/PrintersPage.tsx`, Print pages
  (`pages/jobs/PrintPagesModal.tsx`), Edit User / Users list printing parts.
- Tests: `backend/tests/test_print_agent.py`, `test_print_settings.py`, `test_print_profiles.py`,
  `test_auto_print.py`, `test_print_monitoring.py`.

## Settings
- `PRINT_RENDER_BASE_URL` - the website address the headless browser opens for the E-Docket
  (empty = the first CORS origin).

## Operations
- The server running automatic printing needs Playwright's Chromium. On the 4-server production
  that is the **AI server** (worker) - install it before a customer switches automatic printing on.
  SIT already has it (the ERP robot uses it).

## Known limits
- "Printed" means the printer accepted the job (Windows spooler / CUPS finished); a jam after that
  is not visible to Cargora.
- Printers with department ID / card release may hold jobs - set up with the office IT.

## Decisions
See [Decision: our own print agent](/knowledge/p/decisions/office-print-agent).
