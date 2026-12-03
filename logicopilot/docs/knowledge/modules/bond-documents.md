---
title: Bond documents
category: modules
module: bond-documents
owner: Ashraf
status: ready
summary: The three-form pack printed when a warehoused import moves to the importer's own private bonded warehouse - what each form says, where every value comes from, and what has to be typed.
---
# Bond documents

## What it does
When a warehoused import is moved to the importer's **own private bonded warehouse**, three
forms are printed and submitted together. The job screen's **Bond documents** button opens them
filled in, ready to print or save as PDF.

1. **NOTE FOR ORDER** (आदेश हेतु टिप्पणी) - the broker's covering note, bilingual, 16 numbered
   fields, signed by T.A. / SUPDT / AC (Bonds).
2. **FORM** - the transfer form of the Warehoused Goods (Removal) Regulations
   (*See clause (iv) of sub-regulation (1) of regulation 2*). Landscape. **Part A** is filled at
   the dispatch warehouse, 14 columns; **Part B** by the recipient.
3. **SPACE CERTIFICATE** - on the **importer's** letterhead, certifying there is room for the
   goods. Two layouts, because customers write it differently: a label/value list, or a one-row
   table naming the CHA.

## Switching it on
Off until a Tenant Admin turns it on: **Master Data > Bonded Warehouses**, the switch at the
top. Only a few customers ever move goods to their own private bonded warehouse, so the rest
should not find the feature on their screens at all.

Off hides the button from every job **and refuses the pack itself** - a link someone kept would
otherwise go on printing bond paperwork for a customer who has stopped using it. The switch
sits on the tenant (`tenants.bond_documents_enabled`), beside `print_allowed` and
`auto_erp_allowed`, and is off by default like both of them.

## Where every value comes from
Three sources meet on those forms, and keeping them apart is the whole design.

| Source | What | Where it is set |
|---|---|---|
| The customer's warehouse | general bond no & date, the section it is filed under, warehouse code, licence, address, IEC, transit insurance, CFS, who the certificate is addressed to, letterhead | Tenant Admin > Master Data > **Bonded Warehouses** |
| The job | packages, gross weight, HBL/AWB, invoice no & date, invoice value, consignee, supplier, job reference | read from the job's own fields |
| Typed on the form | **warehouse B/E no & date, assessable value, duty amount**, the goods description, marks and numbers, T.No./TB No., the covering letter's date, certificate ref & date, the answers to questions 9-15, and the FORM's despatch columns (time of removal, vehicle, container, one-time-lock) | shaded boxes **on the printed form itself** |

Those four typed values are not an oversight. They come off the **bill of entry assessment**,
which happens after filing, and Cargora never sees them: a finished ERP run brings back only
`ERP_Job_No` in `erp_captured`, never a B/E number. The invoice value is **not** the assessable
value, so it is never substituted for one.

## Business rules
| Rule | Why |
|---|---|
| A warehouse is keyed on the customer **and** the warehouse code | One customer has several. Foxconn Hon Hai files against CDL1R019 at Sriperumbudur and against Plot 133 at Devanahalli, on different general bonds |
| A customer with two warehouses and no choice made prints **blank**, and the page asks | Picking the first would put one branch's bond number on the other branch's declaration |
| A blank copy of a field never beats a filled one | The HBL number is marked on the bill of lading and copied onto the invoice and packing list; the copies are often empty |
| Nothing is guessed - an unknown value prints an empty box | That is what the paper pack does today, and a guessed value on a customs form is a wrong declaration |
| The Note for Order's questions 9-15 are **typed, never fixed** | The five real packs disagree: question 9 is "YES" on Flextronics and blank on Foxconn and Yuzhan, question 13 is "N.A" on one and "N.Ap" on another. A hardcoded "N.A" would put an answer on a customs form that the importer never gave, and nobody could change it |
| The letterhead's position is asked, not inferred | Flextronics prints it across the top of the certificate, Yuzhan at the foot |
| The customer is matched past punctuation and company form | Same rule as [returnable packaging](extraction.md): "PVT LTD" on one document and "PRIVATE LIMITED" on the next are one customer |
| Two gates, both required: the tenant switch is on AND this customer has a bonded warehouse | Either alone would show a button that opens an empty pack |
| The **Bond documents** button appears only for a customer that has a bonded warehouse on file | Moving a warehoused import to the importer's own warehouse is a small minority of jobs; every other customer would get a button opening a pack with no bond, no warehouse and no licence |
| The master-data screen's customer box still offers **every** consignee | It is where a new customer's warehouse is added, so it cannot be limited to the ones already added |
| A warehouse is switched on or off from its own card, and all of them together | Opening the editor to find a tick box is a lot of clicks for a switch somebody flips while a bond is being renewed |
| A warehouse is switched off, never deleted | A bond number that printed on a filed declaration has to stay readable |
| The typed values are saved on the job | A reprint weeks later produces the same paper |

## The FORM is landscape
It is landscape **on screen as well as on paper**. Squeezed into a portrait sheet its fourteen
columns wrap into slivers, and then what you check before printing is not what prints. Each
column carries the share of the width it has on the paper form, measured off the printed sheet:
left to the browser they come out even, and column (12) *Registration No. and details of means
of transport* - the widest box on the paper - ends up as narrow as (8) *Value*, which only ever
holds a number.

## Printing
Each sheet is one page, and two separate things had to be got right for that.

The screen stacks the sheets with a gap and a top padding, and those few millimetres have to be
reset for print or every sheet starts below the top of its page and sheds the bottom.

A sheet must also **not** be forced to the full page height when printing. 297mm is 793.7 CSS
px, which rounds up to 794 - one pixel TALLER than the page it sits on - and that sliver starts
a page of its own. With `min-height` dropped for print each sheet is its own content height:
measured at **260.3mm, 183.4mm and 236.8mm** against pages of 297, 210 and 297, so every one
has room to spare and `break-after: page` does the rest.

Measured rather than guessed, by printing the same markup through headless Chrome and checking
each page's text: 6 pages at worst, 3 now, with every footer present down to
`F. No: 484/03/2015-LC`.

The browser prints it, exactly as the E-Docket does: `@page` gives A4, the FORM names its own
landscape page, and **Download PDF** is the same dialog with *Save as PDF* chosen. There is no
PDF library, so what is on screen and what comes out of the printer cannot drift apart.

## Where in the code
| What | Where |
|---|---|
| Assembling a job's pack | `backend/app/core/bond_documents.py` (`pack_for_job`, `choose_profile`, `pick_value`) |
| The warehouse profile | `backend/app/models/bond_profile.py` |
| API | `backend/app/api/v1/bond_documents.py` (per job), `backend/app/api/v1/master_data_bond.py` (master data) |
| The three forms | `frontend/src/pages/jobs/BondDocumentsPage.tsx` |
| Master data screen | `frontend/src/pages/tenant-admin/BondedWarehousesPage.tsx` |
| Typed values on the job | `jobs.bond_state`, the same shape as `jobs.edocket_state` |

## Design decisions
- **Three sources, never mixed.** A standing value, a job value and an assessed value fail in
  different ways; a form that cannot say which is which ends up printing an invoice total where
  an assessable value belongs.
- **Keyed on the warehouse, not just the customer.** The first real pack analysed had two
  Foxconn entries with different bonds - the feature would have been wrong on day one otherwise.
- **The browser prints it.** The E-Docket already proved it, and it keeps the screen honest.
