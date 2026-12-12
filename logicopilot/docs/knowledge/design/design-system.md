---
title: Cargora design system (the UI rule book)
category: design
module: design-system
owner: Senthil
status: ready
summary: One look for every portal - layout, colours, Inter, Lucide icons, buttons, cards, tables, filters, status colours, spacing - and the checklist every new or changed page must pass.
---
# Cargora design system

## The rule
Every page in every portal is built from **the same layout, design tokens and shared components**.
Only the **left sidebar colour**, the **portal name** under the logo and the **role's menu** change
from portal to portal. A new page follows this book from its first commit, and a changed page is
moved onto it while it is being changed - design is never a separate round of fixes afterwards.

Decided 2026-12-06 (Option C). Light mode only - `dark:` classes never apply (index.css
`@custom-variant dark`), even on a computer set to dark mode. Printed forms (dockets, letterheads, bond pack)
copy the customer's paper and are outside this book; so are the phone apps.

## Portals and their sidebar colour
Set centrally by the SaaS Admin in **Platform Settings > Design System > Portal menu colours**
(one colour per portal, from a fixed palette of dark colours that keep white text readable; users
and customers cannot change it). Saved in `system_settings.portal_themes`; every signed-in user reads
it through `GET /portal-themes`, only the SaaS Admin saves it (`PUT /portal-themes`). The colour is
looked up as *customer override (later) → portal setting → default*
(`backend/app/core/portal_themes.resolve`), so customer branding can be added without rebuilding
anything. The sidebar shows the logo, a pill with the portal name, the menu and an avatar in a
lighter shade of the portal colour; a page with its own rail (the job screen) keeps a light rail.

| Portal | Who | Default sidebar | Token |
|---|---|---|---|
| SaaS Admin | Super Admin | Brand Blue | `portal-saas` |
| Tenant Admin | Tenant Admin | Dark Navy | `portal-tenant` |
| Operations | Gate Keeper 1, Gate Keeper 2, Manager, Admin; a Tenant Admin's Jobs tab | Cargora Navy | `portal-operations` |
| Finance | SaaS Finance | Green | `portal-finance` |
| Support | Production Support | Slate Blue | `portal-support` |
| Product | Skill Studio, Knowledge Hub | Purple | `portal-product` |
| Sales | Sales | Orange | `portal-sales` |

## Layout
- One shell for every portal: `components/AppShell.tsx` (portal and colour: `utils/portal.ts`).
  A module with its own menu (Knowledge Hub, Skill Studio, customer Skills) passes it as AppShell's
  `menu` (styled with `components/sideNav.ts`) plus `portal` / `portalLabel` - it never builds its
  own sidebar. Sales keeps its phone layout (bottom bar) but its desktop menu and header use the
  same sidebar style and the Sales colour; the public IRN page (no login) uses the Operations default. Sidebar 256 px: logo (`BrandLogo`), the
  portal pill, the role's menu, the user menu at the bottom.
- Top bar: page title + one-line subtitle on the left; search, notifications and the page's own
  buttons on the right. The main action is the right-most button.
- Content on the light page background (`bg-slate-50`), padding `p-6 lg:p-8`, sections `gap-6`,
  items inside a card `gap-4`.
- Order on a page: filter bar → number boxes → tabs → table / cards. A page-wide status (e.g. "Last synced")
  sits in the top bar on the right, with a small icon.
- Numbers are shown with thousand separators (`toLocaleString("en-IN")`); tables have a light
  `bg-slate-50` header row with rounded ends.
- Labels on screen come from the template's `display_label` - never hard-coded (team rule 2).

## Colours (tokens in `frontend/src/index.css`)
Never write a hex code or an arbitrary colour in a className - use the token names.

The Cargora AI brand palette (12 Dec 2026): navy `#09153A` (`ink`), blue `#2C65EB` (`brand-600`), cyan
`#5BC5E4` (`cyan-500`), orange `#F09035` (`accent-500`), yellow `#F6C549` (`sun-500`). Keep navy and blue
dominant, cyan for technology accents, orange and yellow for growth highlights, and generous white space.
One central set of colours for the website, the portals and the phone apps: nobody invents a new shade
of blue or orange for one page.

| Use | Token |
|---|---|
| Primary - main buttons, links, active tab, focus ring | `brand-600` (hover `brand-700`, tint `brand-50`) |
| Technology accents - charts, AI highlights | `cyan-500` |
| Highlight - the one important action on a page, "new" | `accent-500` (orange) |
| Growth highlight - small badges, never text on white | `sun-500` (yellow) |
| Headings | `ink` |
| Body text / muted text | `slate-700` / `slate-500` |
| Borders / dividers | `slate-200` |
| Page background / card | `slate-50` / `white` |
| Success | `emerald-600` on `emerald-50` |
| Warning | `amber-700` on `amber-50` |
| Error | `rose-600` on `rose-50` |
| Info / duplicate | `violet-600` on `violet-50` |

Indigo and violet are **not** primary colours any more.

### Fixed status colours
| Status | Colour |
|---|---|
| Draft, Unassigned | slate |
| In Review, Waiting, Pending | amber |
| Ready, Approved, In progress | brand |
| ERP Submitted, Done, Completed | emerald |
| Failed, Rejected, Error | rose |
| Duplicate, Info | violet |
| Missing documents | accent (orange) |

## Typography - Inter
| Element | Classes |
|---|---|
| Page title | `text-2xl font-bold text-ink` |
| Section / card heading | `text-base font-semibold text-ink` |
| Body | `text-sm text-slate-700` |
| Label above a field | `text-xs font-medium text-slate-600` |
| Small / help text | `text-xs text-slate-500` |
| Big number (number box) | `text-2xl font-bold tabular-nums` |

## Spacing, corners, shadows
- Spacing in steps of 4 px (Tailwind 1 = 4 px): 2, 3, 4, 6, 8.
- Corners: cards, boxes, tables, pop-ups `rounded-xl`; buttons, inputs, selects `rounded-lg`;
  pills and badges `rounded-full`.
- One shadow for raised things: `shadow-sm`; pop-ups `shadow-xl`. No other shadows.

## Components
Use the shared component; write a new one in `components/ui/` only when none fits, then use it
everywhere. See them all live: **SaaS Admin > Platform Settings > Design System**.

| Need | Component | Notes |
|---|---|---|
| Page header | `AppShell` `title` / `subtitle` / `actions` | the main action is the right-most button |
| Button | `ui/Button` | `primary`, `secondary`, `ghost`, `danger`, `accent` (orange, at most once per page); sizes `sm` / `md`; `isLoading` |
| Card | `ui/Card` | white, rounded, `border-slate-200` |
| Number box | `ui/Card` `StatCard` with `tinted` | tinted wash + round icon + label + big number (thousand separators) + optional `badge` (e.g. a share %); tones `brand`, `emerald`, `rose`, `violet`, `amber`, `cyan`, `accent` |
| Section / card heading | `ui/SectionHeading` | Lucide icon in brand blue, title, optional actions |
| Tabs | `ui/Tabs` | pill tabs, optional icon and count; the active tab is filled |
| Filters | `ui/FilterBar` + `DateRangeFilter` (`inline` = label beside, one row) + `FilterField` + `FilterSelect` | quick picks Today ... Last Month, Custom (weeks start Monday); the apply button is primary; Reset link |
| Table | `ui/DataTable` | `headClassName="bg-slate-50"` for the light header row; empty message; `ui/Pagination` below |
| Status / tag | `ui/StatusBadge`, `Pill` | the colour comes from the status word (fixed table above) |
| Form field | `ui/Input`, `ui/Select`, `ui/Textarea` (in `Input.tsx`) | label above, error below in rose; Textarea takes a grey `hint` below |
| Pop-up | `ui/Modal` | buttons bottom-right, primary (or danger) last |
| Empty page / card | `ui/EmptyState` | icon, title, one line why, one action |
| Logo | `BrandLogo` | from `src/brand.ts` + `public/brand/` only. Current logo (12 Dec 2026): three slanted bars (cyan-blue, blue, orange-yellow) with "Cargora AI" ("AI" in blue); tagline "Accuracy. Speed. Scale.". The picture is wide (about 5 x its height) - keep its height small (sidebar 38 px) |

## Icons - Lucide only
- `lucide-react`, size 16 (inline, buttons) or 20 (menus, headings), stroke 1.75.
- No new hand-drawn `<svg>` icons and no other icon set. Older icon sets are replaced during migration.

## Wording
Shipment Type (never "Stream"), skill (never "rule"), Role (never "User type"). Short labels, sentence
case, no jargon a customs broker would not use.

## Don'ts
- No hex colours, `style={{ color }}`, or arbitrary classes like `bg-[#123456]`.
- No hand-styled `<button>`, `<table>` or card divs when a shared component exists.
- No new icon set, no one-off SVG icons, no new fonts.
- No `dark:` classes in new code (light mode only).
- No page-specific layout shell.

## Checklist - before a page is handed over
1. Built inside `AppShell`; title + subtitle in the top bar.
2. Only tokens - no hex, no arbitrary colours.
3. Buttons, cards, tables, badges, inputs, pop-ups from `components/ui`.
4. Icons from Lucide; sizes 16 / 20.
5. Status colours from the table above.
6. Spacing and corners as above; one shadow.
7. Labels from the template; wording rules kept.
8. Nothing of the page's behaviour, permissions or data changed by a restyle.
9. Knowledge Hub page updated in the same commit (team rule 1).

## Pages moved onto the design system
Existing pages move over in batches, most used first; a restyle never changes behaviour.

| Batch | Pages | Status |
|---|---|---|
| 1 | Jobs workspace: New Jobs, Missing Documents, ERP Failed, ERP Submitted (Jobs list), Duplicate Jobs | done |
| 2 | Productivity & Growth, Executive Dashboard, Live Job Monitoring, Manager / Operator dashboards, job activity chart | done |
| 3 | Users, Masters, Master Data (Importer, Quotation, CTH, Returnable Packaging, Bonded Warehouses, Customs Tariff, Zip Passwords, Shipments) | done |
| 4 | Finance (SaaS Finance + Tenant Admin billing, invoices, reports, User Job Summary), Support (tiles and section cards use the shared pieces), Sales pages | done |
| 5 | Super Admin pages (tenants, templates list, onboarding steps, data transformation, document processing, settings, costs, ERP column rules, ERP learning / screen map), Skill Studio, customer Skills, Knowledge Hub | done |
| 6 | Mageshwar's areas (job screen, ERP scripts + recorder, Entry Browser, Template Settings, Screen Designer, ERP field mapping / configuration / document mapping, branch logins, template wizard, field editor) + shared components | done on SIT - colours only; tell Mageshwar before production |

Every page now uses the logo colours (no indigo or sky as a main colour). Not changed on purpose: the
printed forms (e-docket, docket forms, bond documents) and the Knowledge Hub's category tags.

## Guardrails - keeping it consistent
- **Design check** (`logicopilot/deploy/design-check.sh`, warning only): looks at the lines a change
  ADDS and flags hex colours, old main colours (indigo / sky / fuchsia), `dark:` classes, hand-drawn
  `<svg>` icons, the old icon set, hand-styled buttons and hand-built tables.
  - `npm run design-check` - before handing a page over (checks `origin/main..HEAD`).
  - `npm run design-debt` - what is left in the whole frontend from before the design system.
  - `deploy.sh` runs it on the incoming commits and lists the warnings, like the docs warning.
- **Design review (optional)**: for a new or redesigned page, a screenshot with **test data only**
  is checked against this book and fixed before it is shown. Never real customer jobs.
- Old hand-built buttons, tables and icons are swapped for the shared pieces when a page is next
  changed (the "design debt" count goes down over time).

## Where in the code
| What | Where |
|---|---|
| Tokens (colours, font) | `frontend/src/index.css` (`@theme`) |
| Font | `@fontsource-variable/inter`, imported in `frontend/src/main.tsx` |
| Icons | `lucide-react` |
| Logo | `frontend/src/brand.ts`, `frontend/public/brand/`, `components/BrandLogo.tsx`; the same mark in `frontend/public/sales-icons/` (Sales app), `mobile/*/assets/` (phone apps - new icon at their next build) and `erp-extension/icons/` |
| Shell | `frontend/src/components/AppShell.tsx` |
| Components | `frontend/src/components/ui/` |
| Date quick picks | `frontend/src/utils/dateRanges.ts` |
