---
title: Cargora AI app (for customers)
category: modules
module: cargora-ai-app
owner: Senthil
status: draft
summary: The phone app for customer staff (operators, managers, tenant admins) - Home, Jobs, My work and Help (tickets to our support team).
---
# Cargora AI app (for customers)

## What it is
One phone app for the people at a customer company - operators, managers and the tenant admin -
who sign in with their own Cargora login. It is the former **Cargora Operator** app
(`logicopilot/mobile/operator-app`), renamed **Cargora AI**. The separate Manager app is
retired once this one is ready.

The menu, in the Operations portal colour (Cargora Navy, set under Platform Settings > Design
System): **Home - Jobs - My work - Help**. Built in steps (decided 19 Dec 2026):
1. **Help** - tickets to Axiora's support team (built).
2. **Home + Jobs + My work** (built).
3. Pushes that follow My work, replies pushed to customers, the manager's team view (built).
4. A new APK named **Cargora AI** with a Cargora Navy icon, so it is easy to tell from the white
   Cargora Support icon (built 19 Dec 2026, versionCode 3; same package, so it installs over the
   old Cargora Operator app).

Container tracking is stopped, so the old Shipments tab is gone; the old To do tab lives inside Jobs.

## My work - which jobs I follow
Each operator picks, on the phone, the **Shipment Types**, **branches** and **clients** they work on -
several of each, nothing ticked in a row = all. No manager approval.
- They see **their own jobs** (assigned to them, else made by them) **and every job that fits** -
  and so does anyone else whose picks fit. There is no "Take it" button.
- **Nothing picked yet** = what their login allows today: its Shipment Types, all branches, all
  clients. The Shipment Types offered are only those of their login.
- It is the same rule as **Job Owners** on the website: the picks also decide who owns a new job
  that arrives with no owner (the most specific rule wins). A Tenant Admin or Manager can still
  change it there.
- Managers and customer admins see every job of the company; nothing to pick.

## Pushes
- **New job in ERP** and **A job needs you** go to the job's owner **and every operator whose My
  work fits** it (grouped: "3 new jobs in ERP"). Each job is told once.
- The 2 PM / 6 PM "checklists not sent yet" reminder counts the jobs each person sees.
- A job with no owner and nobody following it: the managers hear at once ("A job has no owner").
- Ticket replies and a ticket moving forward reach the customer - see the Tickets page.
- Nothing 10 PM - 7 AM India time.

## Team view (managers)
A manager's My work tab shows **Team**: what each operator follows ("Not picked yet" = their
login's Shipment Types), and **Nobody follows** - each Shipment Type at a branch that no operator
follows ("only some clients" when the ones who do follow it picked particular clients). The same
list shows on the manager's Home. Operators change their own picks; a manager can change someone's
on the website (Job Owners).

## Home
Hello and today's numbers for the jobs I follow: **Need you**, **Checklists to send**, **On the way**,
**Checklists sent**, **Came in today**, **Into the ERP today** (managers also: **No owner** in the last
24 hours). A number opens its list in Jobs. Below: what My work is set to, and Help.

## Jobs
- **To do** - jobs in the ERP whose checklist is not sent yet; swipe right = Checklist sent (Undo for
  5 seconds). **Needs you** on top: jobs that stopped before the ERP. A manager also sees a row per
  operator. Anyone who sees the job may swipe it.
- **On the way** - today's jobs still being read or going into the ERP.
- **Sent** - checklists sent today, with Undo.
- A job someone else owns shows their name. Tapping a stopped or on-the-way job opens it on the website.
- Every job card (19 Dec 2026, from the team's sample) shows the **BL / AWB number big** (house number
  first - HBL / HAWB - else MBL / MAWB; the ERP job number when there is none), the client, the
  job's **status** and a footer: Shipment Type, **Mail received** (when Cargora picked the mail up) and
  **Job created** (when the ERP job number was made; on Sent, when the checklist was sent). Search
  finds jobs by the BL / AWB number too.
- The status is **Cargora's own word, exactly as the website shows it** (AI - ERP Submitted, Failed,
  Job Already Exists, Missing Documents, GK1 Review, Ready for Submission...) - never a word of the
  app's own; only its colour is the app's (red = stopped, amber = a person checks, green = in the ERP).
- **Needs you** includes **Job Already Exists** - the ERP already has a job for that importer + invoice.

## Help - tickets to our support team
- **Help** lists the company's tickets: **Open / In Progress / Fixed / Archived** with counts, and
  **Company / Raised by me**. A Fixed ticket moves to **Archived** a week after it was fixed (or
  sooner if our team archives it); a comment on it brings it back to Fixed. Anyone in the company can raise one and sees all of the company's.
- **New ticket** is one tap (19 Dec 2026): tap the mic and speak (English or Tamil - the choice is
  remembered), add photos if they help, press **Send**. The ticket is made at once - no questions,
  no form. The AI writes the title and details in clear English from what was said, and picks the
  type, how urgent and the job number. What was heard shows in a box and can be corrected or typed
  instead. Photos alone are fine too ("Photo from the app"). If the AI is down the person's own words
  become the ticket. Our team can change anything on our side.
- The job can be given by any number the person has: Cargora's job number (JOB-1A2B3C), the ERP
  job number, or the job's BL / AWB or invoice number. It is checked only against the company's own
  jobs.
- Every ticket in the list and on its own screen shows its job's **job number** (the ERP job number
  once it is in the ERP, with Cargora's own) and **BL / AWB number** in bold, like the Jobs cards - so
  the person can find the job in Jobs and see if it is fixed. A number that matches none of the
  company's jobs is shown as typed.
- A ticket shows its status changes, the company's messages and **our replies** (signed
  "Cargora Support"), photos, and a box to write back. Our internal notes are never shown.

On our side the ticket appears in Production Support > Tickets marked **From customer** - see
the Tickets page for the Reply to customer / Internal note buttons.

## Fast screens
Every screen shows the last copy it saved on the phone straight away and refreshes from the server
behind it (pull down to refresh at once). The saved copies are cleared on Log out and when another
person signs in on the phone. The Home / Jobs list on the server reads its jobs in a few bulk
queries (19 Dec 2026: a manager's list went from about 20 seconds to about 1.5).

## Rules
- Only the customer roles can use `/customer/tickets` (operator, manager, tenant admin); our
  support team cannot, and customers cannot open our `/support/items` list.
- A ticket id from another company answers "not found", so ids reveal nothing.
- The customer's AI chat is given no customer list and no staff names.

## Building
Voice, camera/gallery and photo upload are native modules (expo-audio, expo-image-picker,
expo-file-system), so the Help tab needs a **new APK** - an over-the-air update to the old
Operator app is not enough. Uploads go through expo-file-system's `uploadAsync`, never `fetch`
(Expo's fetch cannot send a file part). Every request sends `X-Requested-With: XMLHttpRequest`.

## Where in the code
- Phone: `mobile/operator-app/src/app/(tabs)/` - `index.tsx` (Home), `jobs.tsx`, `mywork.tsx`, `help.tsx`;
  `src/app/help/new.tsx`, `src/app/help/[id].tsx`.
- Server: `backend/app/api/v1/operator_app.py` (`/operator/app/todo`, `/operator/app/my-work`),
  `backend/app/core/operator_todo.py`, `backend/app/core/my_work.py`, `backend/app/api/v1/customer_tickets.py`.
