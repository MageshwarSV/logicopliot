---
title: Which document the freight and misc charges are read from
category: business-logic
module: freight-source
owner: Ashraf Ali
status: ready
summary: A real freight certificate is used when the job has one; the air waybill or bill of lading is used only when it does not.
---
# Which document the freight and misc charges are read from

## What it does
A shipment's freight can be written in two places: a **freight certificate** from the
forwarder, or the **carrier's own rated document** - the air waybill on an air job, the bill
of lading on a sea one. The rule is the customer's own, in their words:

> if freight has what, put it; if no freight, put the BL.

So the carrier's document is allowed to fill the Freight Certificate slot, because a shipment
that arrives without a certificate would otherwise have no freight at all. But when a real
certificate is there too, the certificate wins.

## Two parts, because the fault had two halves

**1. Placement.** The carrier's document no longer fills the Freight Certificate slot when a
real certificate is on the job. A rated air waybill *is* the carrier's charge sheet, so the
keyword backstop that recognises freight wording fires on nearly every one of them - and that
put the waybill in the Freight Certificate slot beside the real certificate. Operators saw
"Fright Certificate 2" and "Fright Certificate 3" which were in fact the Master and House
waybills.

**2. Which reading the entry takes.** Where both are still present - every job filed before
this, and any job where both land in the slot anyway - the certificate's reading is used.
Before, nothing chose between them: the winner was decided by an internal row id, which is
effectively a coin toss.

Decided **per charge**. A certificate that states the freight but says nothing about other
charges does not mean there are none - that charge still falls back to the carrier's document.

Between two genuine certificates, **a figure beats a zero**: a commercial invoice that drifted
into the slot reading 0.00 must not beat a forwarder's bill of supply reading a real amount. A
zero still wins where it is the only answer a certificate gave.

## Why this mattered more than it looks
The amount and its currency come from different places - the amount is read per document,
the currency is worked out once for the whole job. These certificates state each charge in
its own currency **and** in a "charges in INR" column, and the INR figure is the one that is
meant to be used.

So on jobs where the currency already said INR, the entry was taking the carrier's foreign
figure instead: a freight of 443.63 declared where the real figure was 45,405.53. A
hundredfold **under**-declaration, which is the direction customs treats least kindly.

## Limits
- A job with no freight certificate is completely unaffected: the carrier's document fills
  the slot and its figures are read, exactly as before.
- Applies to every mode - a sea job can carry a rated bill of lading for the same reason.
- Nothing stored is rewritten. Jobs **already filed keep the figures they were filed with**;
  this decides what an entry reads from now on.
