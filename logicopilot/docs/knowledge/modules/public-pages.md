---
title: Public pages and Book a demo
category: modules
module: public-pages
owner: Senthil
status: draft
summary: Customer case studies on Cargora's own site, open without a login, with a Book a demo form that drops a hot lead into the Sales portal.
---
# Public pages and Book a demo

## What it does
Case studies are plain web pages anyone can open without logging in, on phones too, so the sales
team can send them on WhatsApp or email. The first one is **4S Logistics**:
`/case-studies/4s.html` (the short address `/case-studies/4s` forwards there).

Each page ends with **Book a demo**: name, company and phone (required), city and jobs a month.

## Home page
`/` (`frontend/src/pages/HomePage.tsx`) is the public home page for a CHA owner; signed-in users go
straight to their own portal. Since 10 Dec 2026 it follows the founder's brochure: "From pre-alert to
client checklist in just 10 minutes", Before vs after Cargora AI (process, smart checks, additional
automation - E-Docket, printing, bond documents, Ex-Bond mails), Skills, capacity, ERP by RPA or API,
go-live in 7 days, security, pricing and the 4S story. Its Book a demo buttons go to
`/why-cargora.html#demo`.

- Platform plan prices on the page are the standard ones in Billing (`PLATFORM_PLANS`) - change both
  together. Per-page rates are shown as "Ask for a quote" until they are agreed.
- The ERP block (Works with your existing ERP) sits in the hero, right under the subtitle; "Who can use" names Customs House Agents only.
- The hero (12 Dec 2026): the message on the left (headline, subtitle, Book a 30-minute demo, See how it
  works); on the right the flow Pre-alert email > AI processing > Post to your ERP > Client checklist, a drawn
  Jobs screen on a laptop (sample values, as in the founder's design), a stopwatch "Just 10 minutes" badge and Speed / Accuracy / Higher
  profits; under it the "Works with your existing ERP" line and the 4S Live chip. The ERP detail (No API
  required / API integration) is its own section right after the hero (`#erp`).
- The hero is animated (the founder's workflow animation, built from page elements - not a GIF, so it stays
  sharp): every 1.4 s the next flow card lights up and the laptop shows AI Processing (filling bar) > Data
  Extracted > Posting to ERP > Posted to ERP, then the Wurth job turns ERP Submitted and the 10-minutes badge
  pulses; it loops. Visitors who ask for reduced motion see it still. Stages: `HERO_STAGES` in HomePage.tsx.
  Polish: the screen message crossfades in and out, a light pulse runs along the step line, the
  arrow before the lit step lights up, the lit card glows, the progress bar shimmers, the tick pops,
  the document tags float, the Wurth row flashes green when posted and the stopwatch has a slow
  spinning ring. The `hero-*` animation classes live in index.css, and all of them stop for reduced motion.
- The hero fits exactly one screen at 100% zoom on laptops and desktops (1024 px wide and up): when the
  window is shorter than the hero, `useFitToScreen` in HomePage.tsx zooms the whole hero down - same layout,
  nothing cut, no scrolling. Phones and tablets scroll normally.
- Every other section fits one laptop screen too (1470 x 760 checked): the page is up to 96rem wide, the
  before / after tables use compact rows, and each table is its own section (before / after, Cargora AI
  Intelligence `#smart`, product description, advanced features). "From individual knowledge to company
  intelligence" is its own band after Skills. Keep a new section under one screen's height.
- Since 12 Dec 2026 the before / after, Cargora AI Intelligence (smart checks), product description, advanced
  features, Skills and Business Impact sections follow the brand slides: navy headings with the key words in
  blue and an orange underline, each before / after table with an icon per row, tinted Before (rose) and
  After (emerald) columns and a results panel beside it. They are page elements built from the design
  tokens - never pictures of the slides - so they stay sharp and readable on phones.

## Search and link previews (SEO)
- The home page's title, description, canonical address, link-preview tags (WhatsApp, LinkedIn,
  Google) and structured data (company and product) are in `frontend/index.html`. The preview picture
  is `frontend/public/brand/cargora-og.png` (1200 x 630).
- Every other path is the signed-in app: a small script in `index.html` marks it "noindex" and gives it
  the short tab title "Cargora AI".
- `frontend/public/robots.txt` lets search engines read only `/`, `why-cargora.html`, the case studies
  and their pictures; `frontend/public/sitemap.xml` lists those pages. **A new public page goes into
  both**, with its own title and description in its `<head>`.
- Change the home page's headline and its description together, so search results match the page.
- The company's office address and sales email appear in four places - change them together: the
  home page (`PHONE` / `EMAIL` / `ADDRESS` in `HomePage.tsx`: contact section and footer), the
  structured data in `index.html`, and the footers of `why-cargora.html` and `case-studies/4s.html`.

## What happens to a demo request
- A new company becomes a lead in the **Sales CRM** with source *website*, marked **hot**, with a
  call follow-up due now. The request is in its history.
- A company or phone we already have gets a note on that lead instead, and is made hot again
  (never a second lead). The visitor is not told either way.
- The lead's owner - or, with no owner, every sales user and Super Admin - gets a phone
  notification (when phone notifications are set up on the server).

## Business rules
- Numbers on a case study come from that customer's production records, with the dates in the
  page's small print, and the customer's permission is needed before it is shared.
- Spam guards: a hidden field that only bots fill (their request is thanked and dropped), at most
  5 requests an hour from one address and 30 an hour in all.

## Adding a case study
Put the page in `frontend/public/case-studies/<name>.html` and send its form to the same endpoint
with `page: "case-studies/<name>"`; the short address `/case-studies/<name>` works by itself.

## Where in the code
| What | Where |
|---|---|
| Demo request endpoint | `backend/app/api/v1/public_site.py` |
| Pages | `frontend/public/case-studies/` |
| Short address | `frontend/src/routes/routes.tsx` (`CaseStudyRedirect`) |

## Logo (one place)
Cargora's logo is kept in ONE place: the files in `frontend/public/brand/` (`cargora-logo.png` full logo
for light backgrounds, `cargora-mark.png` the mark for dark ones, `favicon.png` the tab icon) and
`frontend/src/brand.ts` (name, tagline, file paths). Screens show it through `components/BrandLogo.tsx`.
To change the logo, replace those files under the same names - nothing else needs editing.
