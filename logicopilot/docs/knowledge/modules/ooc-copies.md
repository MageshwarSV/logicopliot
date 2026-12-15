---
title: OOC Copy Automation
category: modules
module: ooc-copies
owner: Senthil
status: draft
summary: ICEGATE copy mails (final OOC, first copy, e-Gatepass, LEO) read from the customer's ICEGATE mailbox - first step shows what arrives; the automation is built on top.
---
# OOC Copy Automation

## What it does
ICEGATE mails the customs broker a copy at each stage of a Bill of Entry or Shipping Bill. The
most important is the **final OOC (Out of Charge) copy**. For 4S these mails arrive in a separate
mailbox that never gets pre-alerts (imp1@).

Super Admin > ERP & Integrations > **OOC Copy Automation**:

- Choose the customer's ICEGATE mailbox (any mailbox connected under Mail intake).
- See the mails read in the chosen period, by type: final OOC copy, first copy, e-Gatepass,
  e-Transhipment (BOE); LEO, first copy, e-Gatepass (SB); examination instructions, BE
  submission information, BE number generated, amendments, other.
- See the latest final OOC copies with the **Bill of Entry number and date**, read from the
  subject (e.g. "... No9606705Dt15122026" = BE 9606705 of 15-12-2026).

Sorting is plain text matching on the subject - no AI.

## Now and next
First step is **read-only**: it reads the Mail intake log, saves nothing and sends nothing.
Keep the ICEGATE mailbox in Mail intake **Watch only**, so no ICEGATE mail is copied into Cargora
as a pre-alert. The automation itself (what happens to each OOC copy) is built on this page next.
