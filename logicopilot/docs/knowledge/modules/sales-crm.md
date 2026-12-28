---
title: Sales CRM
category: modules
module: sales-crm
owner: Senthil
status: draft
summary: Axiora's own sales CRM at /sales - leads, follow-ups, demos, proposals, Won / Lost and customer handover, with Admin / Sales Manager / Sales Executive levels.
---
# Sales CRM

## What it does
The Sales portal (`/sales`) is Axiora's own CRM for selling Cargora to CHAs, customs brokers and
freight forwarders. It is not a customer feature: no tenant data is visible from it.

Menu: **Dashboard, Leads, Pipeline, Meetings & Demos, Follow-ups, Customers, Reports**, and under
More: Import leads, App & notifications, Team (Admin only). The search box at the top finds a lead by
company, contact or phone, with or without the spaces ("5ways" finds "5 Ways"); the bell opens App & notifications. A lead keeps any number of people (lead page > People:
name, designation, mobile, email, one decision maker); designation is a short list with "Other". All dates and times are in IST.

- **Dashboard:** six numbers, the pipeline strip (count and share a stage), today's tasks (tick one
  to mark it done), upcoming demos, this month's lead sources and the latest leads with call /
  WhatsApp buttons.
- **Pipeline:** a board with a column a stage. Drag a card to move the lead; dropping on Won or Lost
  opens the dialog that asks what those need. "+ Add Lead" adds a lead straight into a stage.
- **Leads:** view tabs, one filter row (Search, Area, Stage, ERP, Owner; the rest under **More filters**), the table.
- **Leads > Map** opens `/sales/map` in a window of its own (a phone opens it in place): numbered pins, the same
  numbers in the list beside it, grouped by the part of the city. Same filters as the Leads page. Numbers follow
  the list, so they change with the filters. **Our customers** (stage Won or Implementation Pending) are gold stars,
  shown whatever the filters, to everyone in the team. OpenStreetMap through OpenFreeMap, no key.
  A pin's place is worked out from the lead's address - plus code, street, area, then PIN code - against the public
  names in `backend/app/core/sales_places.json` (also the city parts and the jump buttons); no address is sent
  anywhere for this. It is near, not exact: a salesperson at the office taps **Set exact place > I am here now** (or
  taps the map) and that pin is kept. A lead with no known place is listed under **No address yet**, never guessed.
  **Near me** numbers the list by distance; **Google Maps** opens Google with the pin, or the company's name and address.
- **Meetings & Demos, Follow-ups, Customers:** Schedule Demo, Add Follow-up and Add Customer first
  ask which lead - every demo, follow-up and customer belongs to a lead (Add Customer = mark it Won).
- **Reports:** this month by default; won deals, active deals, expected revenue, conversion and
  leads by source, then the detail tables.

```mermaid
flowchart LR
  A("New"):::people --> B("Discussion"):::people --> C("Demo Scheduled"):::people
  C --> D("Decision Pending"):::people --> E("Implementation Pending"):::people
  D -.-> H("On Hold"):::people
  E --> W("Won - customer + handover"):::axiora
  D --> L("Lost - reason"):::people
```

The pipeline: **New, Discussion, Demo Scheduled, Decision Pending, On Hold, Implementation
Pending, Won, Lost**. A lead moves forward by itself when work happens: a done call or a
first message -> Discussion, a demo booked -> Demo Scheduled, demo feedback or a shared proposal ->
Decision Pending. It never moves back by itself. **On Hold** and **Implementation Pending** (the
customer has agreed; set up is under way) are set by hand; the next real step takes a lead off hold.

## Levels
Every sales login has a level, set by an Admin on **Team**. A Super Admin is always Admin.

| Level | Sees | Can |
|---|---|---|
| Admin | Everything | Everything, plus the settings: levels, targets, ERP list, linking a customer to its Cargora tenant |
| Sales Manager, Sales Executive | Everything: every lead, list, follow-up, customer, report and number of the team | Change and reassign any lead, whoever owns it (the history says who did it); the first to act on an unassigned lead owns it |

**No walls between salespeople** (28 Dec 2026). Reason: it is a small team; a half view (5 Ways counted on
Viswa's dashboard and not on Senthil's) only hides work. Two things stay personal, and hide nothing: the day's batch
of New leads to call (so two people do not call the same one) and each person's own weekly target.

The API enforces the levels (`backend/app/api/v1/sales.py`); the screens only hide what a level
cannot use.

## Business rules
- **A lead needs a company and a 10-digit mobile.** A likely duplicate (same company or phone) is
  shown before saving; "Save anyway" saves it.
- **Every open lead has a next follow-up.** A new lead gets a "First call" follow-up. Marking a
  follow-up done asks for the next one, or a reason when there is none (unless another follow-up
  or a planned demo is already there). The Dashboard's *Needs attention* lists leads without one.
- **Demos** are scheduled, rescheduled or cancelled (cancel needs a reason). After a demo,
  feedback records the outcome (very interested ... no show) and the next follow-up.
- **Proposals** are versioned (v1, v2 ...). Defaults come from the reference prices
  (platform fee by plan, per-page price and the tier) and can be changed per proposal. Marking a
  proposal shared moves the lead to Decision Pending.
- **Won** needs the plan, platform fee, per-page price, start date and shipment types. It creates
  a Sales customer with handover notes and closes open follow-ups. It never creates a Cargora
  tenant: the Admin links the tenant on Customers once onboarding is done.
- **Lost** needs a reason (and remarks for "Other"). Anyone in the team can reopen.
- Nothing is deleted: activities, follow-ups, demos and proposals stay in the lead's history.
- Imported and website leads arrive unassigned. A website demo request also adds a call follow-up
  (see Public pages & Book a demo).

## Notifications
The phone app (installable from the portal) sends a 9:00 summary (demos and follow-ups due), a
reminder 30 minutes before a demo, a reminder when a follow-up is due, and a note when a lead,
demo or follow-up is given to you. It needs the push keys set on the server.

### On an iPhone (28 Dec 2026)
There is no store app for iPhone: Sales is the website on the home screen (iOS 16.4 or newer).
1. In **Safari** open `/sales` and sign in. 2. **Share > Add to Home Screen > Add**. 3. Open **Axiora Sales** from the
home screen and sign in once more (it keeps its own login). 4. Tap **Turn on notifications**, then **Allow**.

On a phone the portal also has the five main pages at the bottom, a card for what is still to be set up, and **How did
the call go?** after a call started in the app (`frontend/src/pages/sales/PhoneApp.tsx`). A sales login opened from the home
screen stays signed in (httpOnly cookie, a year from the last use); in a browser it still ends after 60 idle minutes.
Reason: nobody shares a phone the way they share an office PC. No other role gets this.

**Outreach on a phone** (28 Dec 2026) is made for 20-50 calls a day: the day's goal (20; each person picks 20-50 with
*Change goal*), one lead at a time with a big Call button, and one tap for the result. Not picked / busy plan the next call
for the next working day, 11 AM, and the next lead comes by itself; only *Spoke* asks for the next step. The order: my call-backs
due by today, then today's New leads. A lead without a mobile or with a wrong number is not handed out. A computer keeps the
full lists (`frontend/src/pages/sales/OutreachCalls.tsx`, `OutreachPage.tsx`).

## Where it lives
| Part | File |
|---|---|
| API and levels | `backend/app/api/v1/sales.py` |
| Models | `backend/app/models/sales.py` |
| Notifications | `backend/app/core/sales_push.py` |
| Screens | `frontend/src/pages/sales/` |
