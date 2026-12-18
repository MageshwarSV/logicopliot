---
title: Billing - page ledger, plans, invoices and SaaS Finance
category: business-logic
module: billing
owner: Senthil
status: ready
summary: How Cargora counts billable pages (PDF and Excel), turns them into a monthly GST tax invoice, and how SaaS Finance, Tenant Admins and payments use it.
---
# Billing - page ledger, plans, invoices and SaaS Finance

## What it does
Cargora bills each customer (tenant) every calendar month for:
- a **platform fee** from the customer's plan (Monthly, Quarterly, Semi-Annually or Annually - see Platform plans), and
- **usage**: every page the AI read, in two price tiers (Tier 1 up to a page limit, Tier 2 beyond).

GST is added and a proper **tax invoice** is raised for each finished month. SaaS Finance (Axiora's
finance team) sees every customer's usage, invoices and payments; a Tenant Admin sees and pays their
own. The actual rates are set per tenant by the Super Admin - they are not written here.

## How it works
1. **A page is read → one ledger row.** At every place pages are read (email-pulled job, manual upload
   or re-upload on Document Capture, Smart Upload, assigning an Unclassified page, Excel intake,
   reclassify), `record_billable_pages` writes a row to `billable_page_events`: tenant, job id, job
   reference, shipment type and page count. A count of 0 writes nothing.
2. **The ledger is permanent.** It has no foreign key to the job and copies the job reference and
   shipment type at write time, so it survives a page or the whole job being deleted later.
3. **Usage is summed from the ledger** (`compute_usage`), never from the documents' current page
   counts - a delete would otherwise erase cost already incurred. Usage is split by shipment type
   and into original vs re-run pages.
4. **The bill** (`calculate_bill`): platform fee × (days live / days in month) + Tier 1 pages × Tier 1
   rate + Tier 2 pages × Tier 2 rate, then GST on the subtotal.
5. **Invoices are raised lazily.** There is no scheduler. `ensure_invoices_finalized` runs whenever
   billing data is opened (Tenant usage page, invoice lists, SaaS Finance Invoices page) and creates
   an invoice for every **fully ended** month that has none yet. The running month is always shown
   live and never invoiced early.
6. **Tax invoice details** (`tax_invoice.py`): numbered per financial year (`<prefix>/2026-27/0001`),
   one series shared with manual invoices. Axiora's details (from Invoice Settings) and the customer's
   details (from their billing details) are **frozen on the invoice** when it is raised. GST is split
   into CGST + SGST (same state) or IGST (different state). Amount in words is in Indian style.
7. **Payment.** An invoice starts **unpaid**. A Tenant Admin can pay online with **Pay now** (Razorpay)
   when the gateway is configured, or by bank transfer; SaaS Finance (or Super Admin) can **mark paid**
   by hand for transfers.

```mermaid
flowchart TD
  R("Pages read<br/>email, upload, Smart Upload,<br/>Excel intake, reclassify"):::intake
  L[("billable_page_events<br/>permanent ledger")]:::store
  U("Monthly usage<br/>by shipment type,<br/>original vs re-run"):::axiora
  B("Bill<br/>platform fee x days live,<br/>plus Tier 1 and Tier 2 pages,<br/>plus GST"):::axiora
  I("Tax invoice<br/>for each fully ended month"):::axiora
  P{"How paid?"}:::rule
  D(["Paid"]):::done
  R --> L --> U --> B --> I --> P
  P -- "Pay now - Razorpay" --> D
  P -- "bank transfer, Finance marks paid" --> D
```

## What counts as a page
- **PDF / images:** every page read, blank pages included, once per pass. A large file read in
  several passes is still one original pass.
- **Re-run:** an admin's explicit reclassify re-reads pages and is billed again, marked as a re-run.
- **Excel sheets** ("Excel by sheet" templates, billed **at intake** in `excel_intake.py`):
  - pages = rows with data ÷ 20, rounded up, **minimum 1** per non-empty sheet
    (`Sheet.billable_pages`, `ROWS_PER_BILLED_PAGE = 20`). Every non-empty row counts, including
    title and address rows;
  - the same whether the sheet lands in a slot or in Unclassified; assigning it from Unclassified
    later is **not** billed again;
  - an **empty sheet is free**;
  - a workbook on the template's **ignore list** (internal sheets like DSRImportTemplate) counts
    **1 page per sheet**, with no AI call;
  - a re-run is billed as a re-run, the same as PDF.

## Business rules
| Rule | Why |
|---|---|
| Every page read is billed, whatever happens to the job later (rejected, failed, deleted) - except a duplicate job Cargora made (below) | The AI and server cost is spent the moment the page is read |
| Bill from the permanent ledger, not live page counts | Deleting pages or jobs must not erase incurred cost |
| A duplicate job (flagged Possible Duplicate, archived or not, also after it is deleted) is **not counted as a job and its pages are not billed** (owner's decision, 18 Dec 2026; replaces "pages billed" of the same day). Approve as a separate shipment, or a re-read that finds no duplicate, bills its pages again | A second job for a shipment Cargora already had is Cargora's mistake, not the customer's. The ledger row is kept, marked `not_billed = duplicate` |
| A job the ERP says already exists ("Job Already Exists") **is billed** | The customer made that job themselves; Cargora did the work |
| Excel: 20 rows = 1 page, min 1 per non-empty sheet (agreed 2026-11-19, re-confirmed 2026-11-23) | Classification and server work cost money even when a sheet is not extracted. A "40 table rows" variant was tried and dropped - **do not change without the owner's explicit confirmation** |
| "Not Required" (unmatched) pages go through the normal tiers | A separate flat rate was tried on 2026-11-09 and reverted the same day; the columns stay but are always 0 |
| **Billing starts on the go-live date** (`billing_start_date`, Pricing & Plans → Billing start date). No date yet = work not started: nothing is billed (no platform fee, no page charges) and no invoice is raised (since 1 Dec 2026) | A customer still onboarding must not get invoices. Set the date when their work actually starts |
| Platform fee pro-rated only in the go-live month | Go-live on the 15th of a 31-day month bills 17/31; earlier months bill nothing |
| No invoice for months before go-live, or before pricing was saved | Never manufacture invoices for history that was never billed |
| An unpaid monthly invoice for a month before go-live (or with no go-live date) can be **deleted** (Invoices → Delete) | Removes an invoice raised by mistake; it is not raised again while the go-live date is later. Any other invoice cannot be deleted |
| A raised invoice keeps the seller/buyer details it was raised with | A tax invoice must not change after issue |
| The server works out the online payment amount | The browser never sends an amount, so it cannot change one |

## Subscription plans and pricing
- Each tenant's numbers live in `tenant_billing_configs` (one row per tenant, created on first save).
  A tenant with no row uses the standard rates from `default_billing_config`.
- **SaaS Finance** edits them on **Pricing & Plans** (since 29 Nov 2026; a Super Admin can too).
  A Tenant Admin cannot. The Super Admin menu no longer has a Pricing tab or Billing & Usage.
- The same row records which **TrackContainer.in** plan the tenant is on (Starter / Professional,
  with price and container limit). These are stored for reference; the Cargora usage invoice is
  computed from the platform fee, page tiers and GST only.

## Platform plans (from 30 Nov 2026)
SaaS Finance → Pricing & Plans → **Platform plan**. Each customer is on one plan:

| Plan | Price per month | Billed | Discount |
| --- | --- | --- | --- |
| Monthly | ₹8,999 | ₹8,999 every month | - |
| Quarterly | ₹7,499 | ₹22,497 every 3 months | 16.67% |
| Semi-Annually | ₹6,999 | ₹41,994 every 6 months | 22.22% |
| Annually | ₹4,999 | ₹59,988 every 12 months | 44.45% |

- Picking a plan fills its standard price; **Price per month** can be changed for a negotiated
  deal. **Special price until** (optional) ends that deal by itself: the price holds up to and
  including that date's month, then the plan's standard price is billed. New customers start on
  Monthly at ₹8,999.
- **4S Logistics** (our first customer): Monthly at ₹4,999 with Special price until 28 Feb 2027
  (December, January, February), then ₹8,999 - unless it moves to a yearly plan first.
- **Plan starts** is set to the current month when the plan is changed (editable). A longer
  plan's cycles count from the later of Plan starts and go-live.
- **Monthly**: the fee on every month's invoice, pro-rated in the go-live month (as before).
- **Quarterly / Semi-Annually / Annually**: cycles counted from the later of the go-live month
  and Plan starts (else the month pricing was first saved). The whole period's fee (price x months) is on
  the cycle's **first month's invoice** - "Cargora platform fee – Quarterly plan (December 2026 –
  February 2027)". The other months' invoices carry ₹0 for it, with the line "covered by the
  Quarterly plan (...)". No proration on these plans.
- The plans and prices are in `core/billing.py` (`PLATFORM_PLANS`). Changing a customer's plan
  affects invoices raised after the change only.

## Manual invoices
SaaS Finance → Invoices → Manual: one-off invoices. **Draft** (editable, no number) → **Issue** (takes
the next number from the shared series) → **Paid / Unpaid** → **Cancel** (number kept).
They print with the same tax-invoice layout.

An issued invoice can still be **edited while it is unpaid**: it keeps its number and Axiora's details
as issued; the customer's details and the CGST + SGST / IGST split are taken again. Its date must stay
in the same financial year as its number. A paid invoice must be marked unpaid first; a cancelled one
cannot be edited.

The customer's Tenant Admin sees issued, paid and cancelled manual invoices (never drafts) on their
**Invoices** page under **Other invoices**, with **View / Download**. They pay these by bank transfer.

## Invoice email (from 1 Dec 2026)
SaaS Finance → Invoices → **Email** (monthly and manual invoices; a manual one once issued) opens a
box with everything filled in and editable:
- **To**: the customer's *Invoice email - To* (Customers → customer → Billing details).
- **CC**: the customer's *Invoice email - CC* + the organisation CC on **Invoice Settings → Invoice email**.
- **From**: Invoice Settings' sender name and email (default *Axiora Labs <sales@axioralabs.ai>*).
- **Subject and message**: a summary (number, date, period, amount, due date, pay-online link for a
  monthly invoice, bank details).
- **Attachment**: the tax invoice as a PDF - the same page as Preview, printed by a headless browser,
  so the PDF and the screen are always the same.

Addresses may be typed plainly or pasted as `"Name" <email>`; the same address twice is sent once.
Send records when and to whom (**Emailed …** under the status). A failed send records nothing and
says why. Sending goes through the billing mailbox in the server settings (`BILLING_SMTP_HOST`,
`BILLING_SMTP_PORT`, `BILLING_SMTP_USER`, `BILLING_SMTP_PASSWORD`; empty = the general `SMTP_*`). The
mailbox must be allowed to send as the sender email. The app server needs Playwright's Chromium
(`venv/bin/playwright install --with-deps chromium`) to make the PDF.

## Due date
Invoice Settings → **Due date**: **1st of next month** (default since 1 Dec 2026 - an invoice dated
1 Dec is due 1 Jan) or **days after the invoice date**. It applies to invoices raised from then on,
monthly and manual (a manual invoice's due date can still be changed by hand). Remember to make the
**Terms** text match (it prints on the invoice).

## Online payment (Razorpay)
1. The server creates an order for invoice total + the gateway charge passed on to the tenant (a
   percentage, plus GST on that charge).
2. The browser opens Razorpay's payment window (UPI / card / netbanking).
3. The server checks Razorpay's signature and asks Razorpay what was actually paid.
4. Razorpay's webhook reports the same payment directly (in case the tab is closed); it is applied
   only once (`apply_payment`). Only a Tenant Admin pays, and only their own invoices.
If the gateway keys are not set, the Pay now button is simply not offered.

## Screens
| Who | Screen |
|---|---|
| Tenant Admin | Billing & Usage (`frontend/src/pages/billing/BillingUsagePage.tsx`, per-job table `components/billing/JobBillingTable.tsx`), Invoices (`pages/tenant-admin/InvoicesPage.tsx` - monthly invoices with Pay now, plus Other invoices = manual) |
| SaaS Finance | `frontend/src/pages/saas-finance/`: Dashboard (`DashboardPage.tsx` - page-processing revenue only for a month: page usage net of GST, with the month's jobs, pages and average pages a job, a bar a day with three tabs - revenue, jobs or pages a day - and each day's jobs, pages and amount; a job counts once, on the day of its first billable page; platform fee and other services left out), Business Performance (`BusinessPerformancePage.tsx`, `BusinessAnalytics.tsx` - all revenue net of GST, investor view, monthly billing detail), Customers (view only), Customer detail, Usage & Billing, Invoices (+ Manual), Invoice print, Payments, Invoice Settings, Pricing & Plans (edit each customer's pricing, `components/TenantPricingForm.tsx`), Reports (CSV / Excel export) |

## Where in the code
| What | Where |
|---|---|
| Ledger, usage, bill, invoices | `backend/app/core/billing.py` - `record_billable_pages`, `compute_usage`, `list_job_billing`, `calculate_bill`, `_platform_fee_proration`, `default_billing_config`, `ensure_invoices_finalized` |
| Excel page rule | `core/excel_text.py` (`Sheet.billable_pages`, `ROWS_PER_BILLED_PAGE`), `core/excel_intake.py` |
| Tax invoice | `core/tax_invoice.py` - `financial_year`, `split_tax`, `amount_in_words`, `seller_snapshot`, `buyer_snapshot`, `printable` |
| Manual invoices | `core/manual_invoices.py`, `api/v1/manual_invoices.py` |
| Invoice email + due date rule | `core/invoice_email.py`, `api/v1/invoice_email.py`, `pages/saas-finance/InvoiceEmailModal.tsx` |
| Payments | `core/razorpay_gateway.py`, `api/v1/payments.py`; manual `mark_invoice_paid` in `api/v1/tenants.py` |
| Finance portal | `api/v1/saas_finance.py`, `core/finance_aggregation.py`, `core/finance_analytics.py`, `core/finance_export.py` |
| Tenant billing APIs | `api/v1/tenants.py` (billing-config, billing/usage, billing/jobs, billing/invoices, billing-details) |
| Tables | `billable_page_events`, `tenant_billing_configs`, `invoices`, `invoice_payments`, `invoice_settings`, `manual_invoices` |

## Settings
- Per tenant (`TenantBillingConfig`): `cargora_monthly_fee`, `cargora_tier1_rate_per_page`,
  `cargora_tier1_page_limit`, `cargora_tier2_rate_per_page`, `gst_percent`, `billing_start_date`,
  `trackcontainer_plan` (+ its price / limit fields)
- Invoice Settings (singleton): `number_prefix`, `due_rule` + `due_days`, `terms`, `sac_platform`,
  `sac_usage`, seller details, `bank_details`, `email_from_name`, `email_from`, `email_cc`
- Per customer (`Tenant`): `billing_email` (invoice email To), `billing_email_cc`
- Template: `excel_mode`, `excel_ignore_patterns`
- Server config: `razorpay_fee_percent`, `razorpay_fee_gst_percent` (gateway keys are secrets, kept
  out of docs)

## Design decisions
- **Append-only ledger** instead of reading page counts at month end.
- **Lazy month-end invoicing** instead of a scheduler - the codebase has no cron; it is a no-op once
  caught up.
- **SaaS Finance is view-mostly**: it cannot create, edit or delete tenants or change prices; its write
  actions are marking invoices paid, manual invoices, Invoice Settings and each customer's
  billing details (Bill To / Ship To).
