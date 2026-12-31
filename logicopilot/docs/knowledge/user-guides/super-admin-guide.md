---
title: Super Admin guide
category: user-guides
module: templates
owner: Senthil
status: ready
summary: For Axiora's Super Admin - tenants and tenant admins, templates and their naming standard, template creation, document processing, email puller, platform settings and users, ERP scripts, system alerts and the Knowledge Hub.
---
# Super Admin guide

## Who this is for
You are a **Super Admin** at Axiora. You create customers (tenants), build and tune the templates
that read their documents, connect mailboxes and keep the platform running. Customers' own admins
(Tenant Admins) manage their users and master data - see the *Tenant Admin guide*.

Your left menu is grouped (since 30 Nov 2026):

| Group | Pages |
| --- | --- |
| Customers | Tenants, Tenant Admins |
| Templates | All Templates, Template Creation, Data Transformation, Filter Pages, Extraction Corrections |
| Platform Master Data | Indian Customs Tariff (ICEGATE) - master lists shared by every customer |
| ERP & Integrations | Email Puller, Mail intake, ERP Script Management, ERP Field Configuration, Entry Browser |
| Platform Settings | Platform Users, Controls, Workers, AI & Extraction, OpenAI Keys, API Cost & Usage, Reference Data |

A group opens by itself when you are on one of its pages. Jobs are no longer in this menu (they
still open from links, such as the dashboard). Customer pricing and Billing & Usage moved to the
**SaaS Finance** app (Pricing & Plans), where Finance users can edit pricing.

## 1. How to create and manage a tenant
1. Open **Customers → Tenants** and press **+ New Tenant**.
2. Fill **Company name**, **Region**, **Currency**, **Headquarters city**, **State**, and the first
   admin's **Admin full name**, **Admin email (username)** and **Temporary password**.
3. The page shows totals on top (**Total Tenants**, **Active**, **Disabled**, **Total Users**), a
   search, **Status** and **State** filters, and **Created: dd-Mon-yyyy** under each name.
4. Each row has quick buttons (**IRN Link**, **Auto ERP**, **Printing**) and a **⋯** menu:
   - **Edit tenant** - name, headquarters city, billing address and state code.
   - **Users** - the tenant's accounts.
   - **IRN link** / **Generate IRN link** - a standalone, no-login link that shows only this
     tenant's IRN Document Process jobs.
   - **Auto ERP settings** - allow sending jobs to the ERP straight after extraction, with no
     review. Turning it off stops every template at once; the template choices are kept.
   - **Printing settings** - see section 10.
   - **Disable tenant** / **Enable tenant** - switch the customer off without deleting anything.
   - **Delete tenant**.

### Tenant Admins
**Customers → Tenant Admins** lists each customer's own administrators. Totals on top (**Total
Admins**, **Active**, **Disabled**, **Tenants**), search, **Tenant** and **Status** filters, a
sortable table with **Created At**, and **+ New Tenant Admin**. The **⋯** menu on a row:
**Edit**, **Reset Password**, **Disable** / **Enable** and **Delete**. Axiora's own staff are on
**Platform Settings → Platform Users** (section 7).

## 2. How to manage templates (All Templates)
1. Open **Templates → All Templates**. Search, filter by **Tenant**, sort the columns; each name
   shows **Created: dd-Mon-yyyy**. The **Jobs** column shows how many jobs have run on each template
   (every status); click its heading to sort busiest first.
2. The **⋯** menu on a row: **View / Edit**, **Document Processing** (that template's processing
   settings - section 4), **Rename**, **Duplicate** (to the same or another tenant) and **Delete**.
   **Delete** works only for a template with no jobs: a template that has run jobs shows
   "Delete - not allowed, has N jobs", and the server refuses it too, so no job is ever lost.
3. **New Template** opens template creation in a new browser tab.
4. The top of the page shows the **AI model used by every template**. It is set per server, not
   per template.

### Template naming standard
**Rename** checks the new name against the naming standard:
- Starts with the shipment mode (e.g. *Air Import*).
- Title Case, short (40 characters or fewer).
- No dates in the name.
- No customer name - it already shows in the Tenant column.
- No "copy / test / final".
- Not already used by this customer.

Good examples: *Air Import*, *Air Import – Bangalore*, *Sea Import – Excel*, *Sea Export*.

Other pages under **Templates**: **Data Transformation** (review and approve a template's marks
and transformations - a template must be approved before Tenant Admins can assign it to users),
**Filter Pages** (pages removed from every document before classification, such as a supplier's
terms and conditions) and **Extraction Corrections** (where a prompt needs work: fields operators keep correcting, fields
the AI leaves blank, and fields the team changes in the ERP - filter by template and period).

## 3. How to onboard a customer (Steps 0-6)
**Templates → Template Creation** walks through one template from the customer's ERP Excel and one sample of
each document. Every step saves on the live template. Full detail: *Customer onboarding (Steps
0-6)*.
- **Step 0 - Choose Template**: pick the template, upload the ERP Excel (.xlsx) and one sample per
  document. **Import current setup** fills later steps for a template already on Excel entry.
- **Step 1 - ERP Field Mapping**: sort every ERP column by where its value comes from.
- **Step 2 - Document Mapping**: draw each field's box on the sample documents.
- **Step 3 - Prompts & Test**: tune the extraction prompts and test them.
- **Step 4 - Field Configuration**: field-level settings.
- **Step 5 - Screen Designer**: lay out the job screen once the fields are final.
- **Step 6 - Template Settings & Go Live**: final settings and go live.

## 4. How to set document processing
Open **All Templates → ⋯ → Document Processing** on the template's row. The page opens for that
template only (**← All Templates** goes back). Set:
- **Start extraction automatically** (**Auto**).
- **Hold extraction for a large zip** / **Use the large-job lane** (**Large lane**), with the size
  at which a zip counts as large. With the lane on, also the number of documents at which any
  job counts as large (30 by default).
- **Read Excel by sheet**.
- **Excel files not used** - file-name parts that send an Excel file straight to "not used"
  without the AI reading it.
Save, or **Discard** / **Reset to default**. These apply to every job of the template, from email
and Smart Upload alike.

**Platform Master Data → Indian Customs Tariff (ICEGATE)** holds the CTH master used by every
tenant.

## 5. How to connect a mailbox (Email Puller)
1. Open **ERP & Integrations → Email Puller** and press **+ Connect mailbox**.
2. Enter the **Mailbox email** and an **App password** created in that mailbox's own account
   settings (Gmail or Zoho).
3. Assign the mailbox a **Tenant** and a **Template**. Mailboxes are independent of any operator.
4. Disconnect a mailbox from its row when it is no longer used.

After connecting Cargora's mailbox, its pre-alerts can come automatically from the customer's own mailbox instead of being forwarded by hand: **Mail intake (auto-forward)** - see [Mail intake](../modules/mail-intake.md).

## 6. ERP scripts (owned by Mageshwar)
**ERP & Integrations → ERP Script Management** holds, per tenant, the recorded steps the ERP robot
replays to enter a job. **+ New ERP Script** names the script, links the templates whose fields
feed that ERP form and opens the recorder; **Mark ready** / **Set draft**, **Duplicate** and
**Delete** manage it. An operator can only be assigned a template that has a ready script.
The robot and its scripts are owned by **Mageshwar** - agree any change with him first.

Related: **ERP Field Configuration** (what each ERP Excel column accepts - checked before anything
is sent) and **Entry Browser**.

## 7. How to use Platform Settings
Each page is its own menu item under **Platform Settings** (the same pages also show as tabs):
- **Platform Users** - Axiora's own staff: **Finance** and **Production Support** accounts (add,
  edit, disable), and the Super Admins (read-only).
- **Controls** - **Email Work** and **Extraction** cards with **Stop** / **Resume** and their worker
  counts; **Queues Overview** (waiting and running per queue); **Server Monitoring** (each server's
  role, workers and last heartbeat). **Last refreshed** and an **Auto refresh (5s)** switch at the
  top. Stop really pauses that work for every tenant.
  **IRN Documents Upload** on / off switch (2026-12-02): off (the default) hides that step from
  the job screen's Job Progress menu, so Cross Docs Verification goes straight to Final Submit;
  on shows it as before. Screen only, remembered in the browser where it is pressed
  (`frontend/src/features/irnStep.ts`).
- **Workers** - **Worker Capacity Management**: Email Poller and ERP Script workers (current, most
  allowed, a − / + box, **Save**; **Auto** on ERP lets the server choose). **Extraction Workers**
  shows the live count only - it is set per server in .env (`EXTRACTION_WORKERS`). Below: the
  queue cards with **Refresh Now**, then **Large jobs**.
- **AI & Extraction** - extraction engine, per-tenant AI processing.
- **OpenAI Keys** - key pool and spend.
- **API Cost & Usage** - real daily AI cost next to the pages it paid for. **Spent on our own tests**: type the day
  and the amount; it stays in the OpenAI spend and is left out of the cost per page.
- **Reference Data**.

## 8. System alerts
A banner at the top of every Super Admin screen appears when something needs attention now: the AI
service is unavailable (mail reading paused), a queue's oldest item has waited too long, or a
queue has no worker. It refreshes every 30 seconds and disappears when all is well. Check
**Platform Settings → Controls** (Queues Overview, Server Monitoring) for detail.

## 9. Knowledge Hub
The **book icon** in the header opens the **Knowledge Hub** in a new tab, already signed in. It
holds these guides and the team's documentation (**Home**), plus **Database**, **API endpoints**,
**Settings (.env)** and **Change History**, which are read live from the code. Only Super Admins
see the icon.

## 10. Office printing for a customer
Tenants → **Printing** → **Allow office printing**. Off by default; turning it off stops all printing
for that customer (waiting prints are cancelled, agents and printers are kept). The same panel shows
and manages that customer's agents, printers, people and prints. See
[Office printing](/knowledge/p/modules/office-printing).

## Common questions
**Can I edit job values?** Yes - as Super Admin you can correct values on a job, but the job
actions (submit, approve) belong to operators and Gate Keeper 2.

**Why can't a Tenant Admin pick my new template for a user?** It must be approved under **Data
Transformation** first.

**Where do I change the AI model?** It is set per server by the developers, not on a screen.

**Who changes an ERP script?** Mageshwar owns the ERP robot and scripts.
