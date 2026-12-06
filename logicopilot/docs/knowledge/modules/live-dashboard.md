---
title: Live Job Monitoring and TV mode
category: modules
module: live-dashboard
owner: Senthil
status: draft
summary: Tenant Admin > Live Job Monitoring - today's shipments as they happen, in a broker's words, and TV screen links that show the same board on an office TV with no login (counts only).
---
# Live Job Monitoring and TV mode

## What it does
**Tenant Admin > Live Job Monitoring** (was "Live") shows today's shipments (India time), refreshing every 30 seconds:
- **Shipments today** by shipment type, and **done today** (checklist complete and in the ERP) by
  branch, each beside yesterday's number;
- **Needs attention:** arriving today or tomorrow (the job's ETA) and not ready; waiting for
  documents; not entered in the ERP; possible duplicate to check (the urgent ones in red);
- **Work in progress:** being read, checklist being prepared, waiting approval, going into the ERP;
- **This week** (received against done, per day) and the **busiest clients today**.

**TV screens:** *Add a TV screen* makes a screen link (shown once - copy it then). Opened in a TV's
browser it shows the same board, dark and large, with no login and **counts only** (no client or
staff names), keeps the last numbers while the connection drops, and asks the browser to keep the
screen awake. Each screen can get a new link (the old one stops at once), be switched off or removed,
and shows when it was last opened.

## Business rules
- Job states are the Jobs list's own words (Missing Documents, Failed, Possible Duplicate, GK1
  Review, Pending GK2 Approval, Ready for Submission, AI - ERP Submitted ...), grouped as above, so
  the dashboard never disagrees with the Jobs list.
- Open work = jobs not yet in the ERP, created in the last 30 days.
- Numbers are worked out at most every 30 seconds per customer, however many screens are open.
- A screen link is a long random token; only its fingerprint is stored.
- "Document differences to resolve" is not a separate count yet (it sits inside GK1 Review).

## Where in the code
| What | Where |
|---|---|
| Numbers and grouping | `backend/app/core/live_dashboard.py` |
| API (page, screen links) | `backend/app/api/v1/live_dashboard.py`; TV: `GET /public/tv/{token}` in `public_site.py` |
| Screens | `frontend/src/pages/live/` (LivePage, TvPage, LiveBoard) |
