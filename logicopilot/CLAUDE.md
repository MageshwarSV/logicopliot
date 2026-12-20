# Cargora - team rules for every developer and every Claude session

This file is committed: it is the TEAM's rule book. Personal rules (deploy commands, server
access) stay in each person's own, uncommitted notes - never put servers, passwords or keys here.

## Rule 1 - Knowledge Hub: updated weekly, in one batch
The application changes daily; the Knowledge Hub is updated **once a week**, in one commit that
covers the week's changes - not in each code commit. Keep a note of what changed for that update.

- Pages live in `logicopilot/docs/knowledge/<category>/<name>.md` and show in
  Super Admin > Knowledge Hub (header book icon). How to write one:
  `logicopilot/docs/knowledge/admin/writing-docs.md`.
- New feature, changed rule, new setting, new screen: update the page that describes it.
  No page yet: create one, with the header (title, category, module, owner, status, summary).
  A module that is new gets a line in `logicopilot/docs/knowledge/_index.json`.
- Do not hand-write full lists of database tables, API endpoints or settings, or a change
  history - the Hub reads those live from the code. Naming the few settings that change a
  feature on its page is good. Write a clear docstring on the model / endpoint instead.
- Never put passwords, keys, tokens, server addresses or personal contact details in a page.
- `deploy.sh` lists incoming commits that changed the app without a docs page (a warning,
  not a block) - expected between weekly updates; use it as the list for the next one.

## Rule 1a - What's New announcements (only when Senthil asks)
A change users will notice on a screen can get a What's New announcement: one file in
`logicopilot/docs/announcements/`, format in its `README.md`. Write one only when Senthil asks,
show Senthil the text first, and keep it to a title and 2-4 plain lines.

## Rule 2 - Configurable, not hardcoded
Cargora is one document-to-system engine configured per customer, document type, rules and
target system (`docs/knowledge/business/product-vision.md`). Prefer template / settings driven
behaviour over customer- or logistics-specific code. Screen labels come from the template's
display_label - never hardcoded, never from an Excel file.

## Rule 3 - Owned areas
The ERP robot (`backend/app/core/browser.py` and the ERP scripts), the job screen
(`frontend/src/pages/jobs/JobRunPage.tsx`), the field editor and Template Settings are owned by
Mageshwar: agree a change with him first.

## Rule 4 - Design system (every new or changed page)
Every page in every portal follows the Cargora design system:
`logicopilot/docs/knowledge/design/design-system.md` (Knowledge Hub > Design System).

- Read it before any screen work, and run its checklist before handing a page over.
- One layout (`AppShell`), the design tokens in `frontend/src/index.css` (logo colours: `brand`,
  `cyan`, `accent`, `ink`; status emerald / amber / rose / violet), Inter, and Lucide icons only.
- Build from `frontend/src/components/ui/`. No hex colours or arbitrary colour classes, no
  hand-styled buttons / tables / cards, no one-off SVG icons, no new `dark:` classes (light mode only).
- Only the sidebar colour, the portal name and the role's menu differ between portals.
- A restyle never changes a page's behaviour, permissions or data.
- A better design idea goes into the shared tokens / components, not into one page.
- Before handing a page over, run `npm run design-check` in `frontend/` (logicopilot/deploy/design-check.sh) and clear its warnings
  (`deploy.sh` lists the same warnings for incoming commits).
