---
title: Cargora AI app (for customers)
category: modules
module: cargora-ai-app
owner: Senthil
status: draft
summary: The phone app for customer staff (operators, managers, tenant admins) - Help tab with tickets to our support team; Home, Jobs and My work to follow.
---
# Cargora AI app (for customers)

## What it is
One phone app for the people at a customer company - operators, managers and the tenant admin -
who sign in with their own Cargora login. It is the former **Cargora Operator** app
(`logicopilot/mobile/operator-app`), being renamed **Cargora AI**. The separate Manager app is
retired once this one is ready.

Planned tabs: **Home - Jobs - Help**. Built in steps (decided 19 Dec 2026):
1. **Help** - tickets to Axiora's support team (built, below).
2. Home + Jobs + **My work** (each operator picks their Shipment Types, branches and clients).
3. Pushes to customers (replies, their jobs) and the manager's team view.
4. A new APK named "Cargora AI".

Container tracking is stopped, so there is no Shipments tab in the new app.

## Help - tickets to our support team
- **Help** lists the company's tickets: **Open / In Progress / Fixed** with counts, and
  **Company / Raised by me**. Anyone in the company can raise one and sees all of the company's.
- **New ticket**: speak (English or Tamil - the choice is remembered) or type. The AI writes the
  ticket in clear English, asks at most three short questions, and fills the card: problem or new
  need, title, details, how urgent, job number, photos. Nothing is sent until **Send to support**.
- A job number is checked only against the company's own jobs. Open tickets of the same company
  that look the same are shown, so the person can add to one instead.
- A ticket shows its status changes, the company's messages and **our replies** (signed
  "Cargora Support"), photos, and a box to write back. Our internal notes are never shown.

On our side the ticket appears in Production Support > Tickets marked **From customer** - see
the Tickets page for the Reply to customer / Internal note buttons.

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
- Phone: `mobile/operator-app/src/app/(tabs)/help.tsx`, `src/app/help/new.tsx`, `src/app/help/[id].tsx`.
- Server: `backend/app/api/v1/customer_tickets.py`.
