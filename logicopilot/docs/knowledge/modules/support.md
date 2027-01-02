---
title: Production Support (support desk app)
category: modules
module: support
owner: Senthil
status: ready
summary: Axiora's support desk screen - every customer's health, failed and delayed jobs, Retry, notes and alerts.
---
# Production Support

## What it does
Production Support is the screen for **Axiora's own support desk**. One place to see, across
**every customer**, whether Cargora is healthy, which jobs failed or are running late, and why -
so the desk can act before the customer phones.

The desk is **read-only**, with one exception: it may press **Retry** on a job that failed
(a failed ERP entry, or an extraction that never finished). It can also mark a problem as
handled and keep a log of notes and customer calls.

The same data is on the phone through the **Cargora Support app** (see the Support phone app page).

## Who uses it
- Role `support` (created by the Super Admin under **Users & Tenant Admins > Production Support Users**).
  After login they land on `/support`.
- The backend endpoints also accept `super_admin`, but the website pages are shown to the `support` role only.

## The pages
The menu has **four** items (18 Dec 2026 - it had ten). The pages are the same; most are now tabs.

| Menu item | Route | Tabs - what they show |
|---|---|---|
| **Dashboard** | `/support` | **Overview**: tiles (submitted, auto / manual, in review, failed, delayed, duplicate jobs), **Mail intake** (below), health, pipeline, performance against SLA, jobs per day, items needing attention, failed / delayed list, recent activity. **Application Health** (`?tab=health`): one green / amber / red box per part of the system, queues and servers, plus **Alerts & SLA** settings. **Mail intake** (`?tab=mail`): the mail intake details |
| **Jobs** | `/support/jobs` | **Needs attention** (default): failed and delayed jobs with reason, age, Retry, Raise defect; sub-tabs All / Extraction / ERP / Other; "show handled". **All jobs**: every customer's jobs, filters (customer, stage, view, reference), time per stage (red when over SLA), who has the job. **Duplicates**: the flagged copies (see 9) |
| **Tickets** | `/support/items` | Axiora's own list of requirements and defects, raised by chat or voice; Open / In Progress / Fixed - see [Tickets](requirements-defects.md) |
| **Reports** | `/support/reports` | **Customers** (default): per customer - jobs this period, submitted, failed, in progress, open problems, last job. **Performance**: average and slowest (90th percentile) time per stage against the SLA. **Users**: the User Job Summary across customers, Export to Excel. **Productivity & Growth**. **Support log**: notes, customer calls, handled, retries, alerts - and a form to log a call or note |

The old addresses still work and open the right tab: `/support/issues`, `/support/health`,
`/support/performance`, `/support/customers`, `/support/user-summary`, `/support/coverage`,
`/support/activity`. A Dashboard tile that links to jobs with a filter (Failed, Delayed, a stage, a
customer) opens **All jobs** with that filter.

### Mail intake (Dashboard)
On the Overview it is one card with **only the numbers** below; clicking the card opens the
**Mail intake** tab (`/support?tab=mail`), which shows the same card in full - the unreadable
mailboxes, the reasons and the last 24 hours list. "Is mail coming in?":
- **Mailboxes read** in the last poll cycle (e.g. 7 / 8). A mailbox that could not be read is listed
  in red with its error. No read for 15 minutes or more marks the card red.
- **Mails today** and how many became jobs.
- **Did not become a job** today, by reason: no readable attachment, customer not recognised,
  more than one customer matched, attachment could not be read, error. The last 24 hours of these
  are listed with sender and subject.
- **Waiting to be routed** (Pending Mail - customer not found) and **Held as duplicate** (Duplicate
  Emails waiting for a decision), each with the oldest one's time.
It reads what the mail poller already records (`system_settings.last_email_cycle_status`,
`email_seen`, `pending_emails`, `duplicate_emails`); nothing in mail intake changed. Worked out once a
minute for everyone (`GET /support/mail-intake`).

Period pickers default to **Today** (also 7 days / this month). Times are shown in IST.
"Investigate" opens the normal job screen, read-only for Support. **Raise defect** on a failed / delayed job opens the Tickets chat with the job filled in.

### Cargora Brain (2 menus, 25 Dec 2026)
One set of facts, two pages (`core/cargora_brain.py`, `api/v1/brain.py`).
- **Cargora Brain - Team** (`/support/brain`): what people still change, by field, branch, shipment type and job.
  Accuracy is measured one way: the Excel Cargora uploaded against the final Excel downloaded from the ERP. Changes on
  Cargora's job screen are not a measure (most jobs go straight into the ERP and are corrected there). Only downloaded
  jobs are in it. Pressing a job opens its own tab (filters: sheet, column) with each change by Excel sheet, column and line, before and after. Every column of every
  sheet is compared. Exclude (one column, or a whole sheet) takes what the ERP changes by itself out of the percentage.
  Both pages open on one number, **Correct %** (goal 100), with the move against the period before (the whole last month,
  or as many days before), then tabs: Overview, Jobs, and for our team Columns, Excluded (Include brings one
  back) and Suggestions. The filters
  stay when going from one page to the other (this browser tab only).
  The **Suggestions** tab lists the sheets and columns to fix first: how many points each adds to the correct %, what the % reaches
  when it and those above it are right, and what usually happens to it (left empty, always the same value, corrected).
- **Cargora Brain - Customer** (`/support/brain/customer`): the page to show a customer. How much stays as Cargora
  entered it, by week, shipment type and job. No field names. Only Support and Super Admin can open it.
- **Nightly download** (`core/cargora_brain_pull.py`, 26 Dec 2026): switched on per customer on the Team page, with its
  hours (00:30 to 01:30 unless changed). It downloads the final Excel of every import and export job Cargora entered that has a
  BE / SB number and no file yet (jobs of the last 45 days, newest first; imports first), each branch on its own login, then compares them. Read
  only; ERP entry, quotation, job list and DSR reads go first. What is left is taken the next night. BE and SB numbers come from
  the ERP job list reads (last one at 20:00).
- The comparison shows what changed, not who changed it. Fields the ERP fills by itself are marked on the team page,
  per customer, and are then not counted.
- **Compare new files** reads workbooks already on the server; it never opens the ERP.

## How it works

### 1. Where a job is (pipeline)
Each job is placed in one stage: Received, AI Processing, Ready for Review, In Review,
Waiting Approval, ERP Submission, ERP Submitted, Failed. The rules for "Failed" and
"ERP Submitted" are the same ones the main job list uses, so a tile and the job list always agree.

### 2. Finding open problems
Among jobs from the last **60 days** that are not completed, a job is an open problem when:
- **ERP failed** - the job shows the red Failed badge. The reason is the first item of the
  ERP-rejection card ("ERP did not accept X: needs Y"), else the ERP diagnosis, else the ERP reason.
- **ERP slow** - ERP entry still running past the ERP SLA.
- **Extraction slow** - still reading documents past the extraction SLA.
- **Extraction failed** - still a draft with files, more than **10 minutes** old.
- **Missing documents** - still a draft, waiting for required documents.

### 3. Retry
Retry uses the **existing job endpoints**, so the website, phone app and operators behave the same:
- **Retry ERP** = `POST /jobs/{id}/gk2/approve` - allowed for Support **only when the ERP run has failed**.
- **Retry extraction** = `POST /jobs/{id}/extract` - allowed for Support **only for a job still in draft**
  (an extraction that never finished). Support can never re-read an already extracted job.

Each retry is written to the job history and to the support log.

### 4. Mark handled
"Mark handled" (with an optional note) hides the problem until the job **fails again**. It also
closes the job's open ERP failure reports and adds a line to the job history.

### 5. Measuring time per stage (SLA)
| Stage | Measured from -> to | Default SLA |
|---|---|---|
| Email to AI start | job created -> first "extracting" event | 2 min |
| Queue waiting time | the run's "extracting" event -> reading actually began | 3 min |
| AI extraction | reading began -> finished | 4 min |
| ERP submission | ERP run started -> submitted or failed | 5 min |

Extraction and queue times are recorded only from 27 Nov 2026; older jobs show none.

### 6. Application Health
Boxes: Web Application, Servers, Database, Redis / Queues, Email Puller, AI / OCR Services,
ERP Automation, Storage (uploads), Database backup. They read what already exists:
process heartbeats (every process writes one), a quick database query, queue status, mailbox
pause flags, ERP branch login status, free disk space, and the nightly backup's status in Redis.
Every check is wrapped: if one check breaks, that box shows "unknown" - the page still loads.
Nothing on this page changes anything.

### 7. Alerts
Every **5 minutes** one process (a Redis lock picks it) checks for:
- a health box that is DOWN,
- a stuck queue,
- new failed jobs since the last check,
- jobs past the extraction or ERP SLA.

Each alert is written to the support log (kind "alert"), sent as a **push notification** to
registered support phones, and **emailed** to the saved alert addresses. The same alert is not
repeated within **60 minutes**. "Send test" on Application Health checks email setup.

### 8. Office printing
Once any customer has printing allowed, Application Health gets an **Office printing** box (agents
online, printed / failed today, prints waiting over 30 minutes) and a panel listing every customer's
print agents and failed prints with **Retry** (Support can only retry; logged in the activity).
Alerts: **Print agent offline** (an agent with printers silent 10+ minutes, office hours Mon-Sat
9:00-19:00 IST) and **Print failed** (after its retries). See
[Office printing](/knowledge/p/modules/office-printing).

### 9. Duplicate jobs (kept out of the counts, archived by themselves)
A **duplicate job** is one Cargora flagged **Possible Duplicate** (the same house bill, or the same
contents, as another job of the customer). Mails held before they became a job are a different
thing - they stay on the **Duplicate Jobs** mail screen (see Email intake).

- **Not counted.** Total jobs, the pipeline, jobs per day, Processing Performance and Customer View
  leave duplicate jobs out. So do Finance's job counts (Billing & Usage, SaaS Finance). Their
  **pages are still billed** - the page was read.
- **Own tile.** The Dashboard's **Duplicate jobs** tile shows how many came in this period: how many
  are archived and how many are still to decide. It opens Job Monitoring on the Duplicate jobs view.
- **Archived by themselves.** When a job is flagged and the job it copies (its *first job*) is fine
  (still there, not failed, not itself a duplicate), the copy is **archived**: it keeps its status
  and its link, is logged on the job, and is hidden from the Jobs lists and badges. When the first
  job is missing or failed, the copy stays on the Jobs list for a person to decide (Approve /
  Delete / Hold on the job, as before).
- **Restore.** The Duplicate jobs view has **Restore** on each archived copy (it goes back on the
  Jobs list, still flagged), and **Archive the ones whose first job is fine** for copies that came in
  while the setting was off. Approving a copy ("a separate shipment") also takes it out of the archive.
- **First job deleted.** If someone deletes the first job later, its archived copies come back on the
  Jobs list, so the shipment is never left with no job.
- **Switch.** Application Health > Alerts & SLA > **Archive duplicate jobs by themselves** (on by default).

## Self-healing level 1: auto-recover stuck jobs
Switched on per customer in **Application Health > Alerts & SLA > Auto-recover stuck jobs** (off by
default). Every 5 minutes the watchdog (`backend/app/core/stuck_watchdog.py`) looks for jobs stuck for
**3 x their SLA** (reading / ERP):

| Stuck where | First time | Again within 24 h |
|---|---|---|
| Reading documents, nothing running or waiting | put back on the extraction queue | back to **draft** (press Run extraction) + alert |
| Reading documents, frozen in a phase | alert only - never a second copy | - |
| ERP queue (GK2 / Final Approve), not running, not queued | queued again | **failed** with the reason + alert |
| ERP, job already has its ERP job number | never run again: **failed** for a person | - |
| ERP entry from the job screen (`processing`), not running | **failed** (as the manual unstick does) | - |

Every action is in Activity as **Auto-recovered** (outcome requeued / gave_up / hung); anything it could
not fix raises a "stuck job(s) need a person" alert. It never changes a value or the robot code; one
process per side acts (Redis lock). Restart recovery at startup (`restart_resume.py`) is unchanged.

## Self-healing level 2: failure codes and safe retry
Every **currently failed** ERP job (gk2_status or status `failed`; a job that later went through loses its code) gets a **failure code** (`jobs.failure_code`, `backend/app/core/failure_codes.py`),
read from what the run already wrote (reason + screen diagnosis) - the robot is not changed. Failures of
the last 60 days are coded on the first pass; a job that fails again is coded again.

| Kind | Codes | What happens |
|---|---|---|
| **Temporary** | ERP login dropped, server restarted mid-entry, ERP pop-up, robot stuck (no message), timeout | Retried by itself up to **2 times** (after 2 and 10 min) - only for customers ticked in **Alerts & SLA > Retry temporary ERP failures**, and only when the job has **no ERP job number** and **no ERP job register row** is matched to it |
| **Needs a person** | ERP refused a value, entry stayed empty, already in the ERP, quotation not found, mandatory value missing, credit limit, no branch login, Excel could not be built, success not confirmed, stopped by hand | Never retried; the issue list shows the code and what to fix |

A retry is exactly the desk's own **Retry** (same pre-flight checks); it is in Activity as **Auto-retried**
and on the job's history. The Overview shows **ERP failures by type (last 7 days)**, so the next fix is
chosen from the numbers.


### Error code numbers
Every failure code also has a **number** (`failure_codes.NUMBERS`), HTTP-style: the hundreds say
**where** the problem is, so the number alone says whose turn it is. Shown with the meaning beside
it on the job screen (and its "All error codes" list, `GET /erp-error-codes`).

| Group | Where | Codes |
|---|---|---|
| 1xx | Job data in Cargora - fix the values on the job | 101 ERP refused a value, 102 Mandatory value missing, 103 ERP entry stayed empty, 104 Excel could not be built |
| 2xx | Data inside the ERP - fix it in the ERP | 201 Quotation not found, 202 Credit limit, 203 Already in the ERP |
| 3xx | ERP login / setup | 301 No ERP login for the branch, 302 ERP login dropped |
| 4xx | Robot on the ERP screen | 401 ERP pop-up blocked the robot, 402 Robot stuck, 403 ERP too slow / timed out, 404 Success not confirmed |
| 5xx | Cargora server | 501 Server restarted mid-entry |
| 6xx | Person action | 601 Stopped by hand |
| 900 | Unknown | 900 Other |

## Self-healing level 3: fix the data before sending
Checks before sending were already in place: ERP column rules (country / currency / unit codes, allowed
values, length by shipment type), the pre-send check and Auto ERP filling. Level 3 adds **value fixes
learned from people** (`backend/app/core/value_fixes.py`, tables `value_fixes`, `value_fix_watches`):

1. A job the ERP refused is **retried** -> each refused box and its value is noted.
2. When that job has gone into the ERP (it has its ERP job number) and a person changed the box, a
   **suggested fix** appears on its template: e.g. *Country of Origin: GERMANY -> DE*. Seen again = count up.
3. The **SaaS Admin approves or retires** it in **ERP Field Configuration > Value fixes learned from
   corrections**. Nothing is applied before approval.
4. An approved fix changes **exactly that value** (case and spaces ignored) in that box's ERP column when
   the Excel is built - before the column's own conversion and before the rules check - and the job's
   history says which fixes were used.

### Quotation skill
In Live IMPEX the ERP picks the job's quotation from the **ERP importer and its branch code** (boxes
"ERP Importer Name" = field `ERP Consignee Name`, and "ERP Importer Address / Branch Code").
`backend/app/core/quotation_skill.py` learns from the template's own jobs (last 90 days) which
**importer + branch code pairs went into the ERP and which got "quotation not found"**. On **ERP Field
Configuration > Quotation check before sending** (off by default per template): the learned list, and -
when switched on - a job with an empty importer or branch code, or a pair that never went in and failed
before, stops before the ERP naming the branch code(s) that did go in for that importer. Nothing is
changed on the job automatically (a branch code is right for one importer only).

### ERP importer / exporter and branch learned from history
`backend/app/core/party_learning.py`: per customer, "documents naming X -> ERP importer N with branch B",
from the ERP's **final downloaded data** (the true answer, people's corrections in the ERP included) and
from jobs that went into the ERP. Used first - before name matching / nearest address - when the review
screen suggests the importer and branch, and when **Auto ERP** fills them (where nothing matching used to
mean the first option). Only a clear answer (seen at least 2 times and in 80% of those jobs) and only a
name / branch still in the template's master list. Exporters are learned the same way once export jobs
are downloaded. Checked on production history: of 362 jobs where a person picked the importer, it would
have filled 271 the same way in 269.

## Business rules
- **Support sees all customers** - it is a cross-tenant role with no tenant of its own. Reason: one desk supports every customer.
- **Read-only except Retry.** Reason: the desk should fix stuck runs, not change customer data. Retry rules are enforced on the server, not just by hiding buttons.
- **Support reads only job pages** of the admin-readable endpoints (jobs, template lookups a job screen needs, customer names) - never the user list, settings, templates or billing.
- **ERP retry only on a failed run.** Reason: the first approval belongs to Gate Keeper 2.
- **Extraction retry only on a draft.** Reason: re-reading an extracted job would replace values the operator may already have corrected.
- **An unfinished extraction is "failed" only after 10 minutes**, so a job still arriving or queued is not flagged.
- **Alerts without email still show on screen.** If email is not set up on the server, alerts are logged and pushed; only the email is skipped.
- **Alert addresses**: at most 20, stored lower-case. SLA values are whole minutes, at least 1.
- **A duplicate job is not a job in any count, and its pages are not billed.** Reason: counting copies made
  the job totals wrong (18 Dec 2026: 19 of 138 jobs were copies), and a copy Cargora made is Cargora's
  mistake, not the customer's (owner's decision, 18 Dec 2026). Approve as a separate shipment bills it again.
- **Archive, never delete, a duplicate.** Reason: a flagged job can be a real second shipment; an archived
  copy keeps everything and comes back with one click - or by itself if its first job is deleted.

## Where in the code
| Part | Code |
|---|---|
| Desk API | `backend/app/api/v1/support.py` - `overview`, `issues`, `mark_handled`, `performance`, `health`, `jobs_list`, `customers`, `activity`, `add_activity`, `get_settings_`, `put_settings`, `test_alert`; `restore_duplicate`, `archive_waiting_duplicates`; helpers `_issues`, `_pipeline_stage`, `_timings`, `_breaches`, `_reason`, `_split_duplicates` |
| Duplicate jobs | `backend/app/core/duplicate_archive.py` - `archive_if_first_job_fine`, `archive_copies_of`, `archive_waiting`, `restore`, `bring_back_copies_of`; called from `jobs.run_extraction` and `jobs._delete_job_cascade`; `Job.archived_at` hides a job in `jobs._jobs_visible_query` |
| Health boxes | `backend/app/core/support_health.py` - `components` |
| Alerts | `backend/app/core/support_alerts.py` - `get_config`, `set_config`, `find_alerts`, `check_once`, `send_email`, `start_alert_loop` |
| Push to phones | `backend/app/core/support_app.py` - `send_push`, `push_to_users_later` (one person, used by Tickets) |
| Retry | `backend/app/api/v1/jobs.py` - `gk2_approve`, `extract_job` (the `SUPPORT` checks) |
| Read access rule | `backend/app/core/deps.py` - `_SUPPORT_READ_PREFIXES`, `_support_may_read`, `require_role` |
| Support log table | `backend/app/models/support_activity.py` - `SupportActivity` (kinds: note, customer_call, handled, retry_erp, retry_extraction, alert) |
| Heartbeats / queues | `backend/app/core/queue_status.py` |
| Website pages | `frontend/src/pages/support/` - `SupportOverviewPage`, `SupportHealthPage`, `SupportJobsPage`, `SupportIssuesPage`, `SupportPerformancePage`, `SupportCustomersPage`, `SupportActivityPage`, `IssuesTable`, `supportUi` |
| Menu and routes | `frontend/src/components/AppShell.tsx`, `frontend/src/routes/routes.tsx` |

## Settings
- In the app (Application Health > Alerts & SLA, stored in system settings `support_config`): SLA minutes per stage, alert email addresses, `auto_archive_duplicates` (Archive duplicate jobs by themselves, on by default).
- Server `.env` for alert email: `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM`.
- Redis is needed for the alert lock (a file lock is used without it), heartbeats and the backup box.

## Design decisions
- **Same login page**; the `support` role simply lands on `/support`. No separate site.
- **Built from data the system already keeps** (job statuses, job events, queue heartbeats) - no change to the ERP worker was needed.
- **WhatsApp alerts were dropped** by request; email plus phone push instead.
- **SLA defaults** came from the agreed mock-up: email to AI 2, extraction 4, queue 3, ERP 5 minutes.
- **Retry reuses the job endpoints** instead of new ones, so every channel follows the same rules.

## Alert mails to a customer's managers (2 Jan 2027)
`app/core/manager_alerts.py`, run with the other support alerts. Mails a customer's own managers what waits for THEIR
people: OOC / LEO copies that did not go out (customer mail not found, more than one fits, no email address, number on no
ERP job after 4 hours or on two, no quotation, no PDF) and documents the robot could not attach in the ERP. Our own faults
(failed entries, dropped logins) are never in it.

- **Who:** active Managers and Tenant Admins whose *Looks after* (Users & Access) has the job's shipment type and branch.
  Nobody is named in the code. A copy whose branch is not known goes to everybody who looks after that shipment type.
- **How often:** one mail per manager an hour at most, each thing once (`support_activities`, kind `manager_alert`).
- **Switch:** Production Support > Alerts & SLA, per customer: Off (default) / Test (only our alert emails) / On, and a Cc.
- **From:** the customer's own OOC / LEO mailbox that is On; answers go to our alert emails (Reply-To).

## ERP jobs left locked by our robots (2 Jan 2027)
`app/core/erp_locks.py`, Live IMPEX only. A job window that was not closed properly leaves the job locked for the customer's
staff. After each entry on a branch login that job's own lock is released if it stayed; and every 5 minutes each login that
is idle releases its own locks without activity for 20 minutes (night reads leave them too). It uses the ERP's own list
(Administration > Logs > Locked Transactions), which shows a login only its own locks; nothing in the job changes.
