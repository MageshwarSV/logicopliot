// ---------------------------------------------------------------------------
// SUPER ADMIN NAV - grouped into labelled sections (2026-11-10, by explicit request,
// replacing the old single flat "Platform Features" list). "/super-admin" itself (the
// existing tenant+admin management page, unchanged) is NOT listed here - the universal
// "Dashboard" link above every role's own sidebar (AppShell's own dashboardPath) already
// points there, so listing it again here would render it twice. Pure data only (no component
// imports) so importing this never creates a cycle with AppShell. Route components are wired
// directly in routes.tsx.
// ---------------------------------------------------------------------------

export const superAdminFeatures = [
  { path: "/super-admin/tenants", navLabel: "Tenants", group: "Customers", order: 1.1 },
  // Customers' own administrators. Axiora's staff (Finance, Support) are Platform Settings > Platform Users.
  { path: "/super-admin/tenant-admins", navLabel: "Tenant Admins", group: "Customers", order: 1.2 },
  // Cargora BI Snapshots (2026-12-23): a customer's report request -> built -> tested -> approved per customer.
  { path: "/super-admin/bi-snapshots", navLabel: "BI Snapshot Library", group: "Customers", order: 1.3 },

  { path: "/super-admin/template-list", navLabel: "All Templates", group: "Templates", order: 2 },
  // Template Creation (2026-11-29, was the "Customer Onboarding" group with Steps 0-6): one item
  // opening Step 0; the steps are reached through each step page's own step bar. The path is
  // the whole /super-admin/onboarding area, so the item stays highlighted on every step.
  { path: "/super-admin/onboarding", navLabel: "Template Creation", group: "Templates", order: 2.5 },
  // (Customer Template Mapping / template creation removed from the menu 2026-11-29: it opens
  // from All Templates - New Template in a new window, View / Edit in place.)
  // Where a template's marks and transformations are reviewed and approved - the work of
  // whoever built the template, not the customer's.
  { path: "/super-admin/data-transformation", navLabel: "Data Transformation", group: "Templates", order: 5 },
  // Pages removed from every document before classification (a supplier's terms and
  // conditions, a recurring cover sheet) - the page existed but had no menu entry.
  // The global Indian Customs Tariff (ICEGATE) CTH master - every tenant, every stream.
  { path: "/super-admin/customs-tariff", navLabel: "Indian Customs Tariff (ICEGATE)", group: "Platform Master Data", order: 5.4 },
  // Port, customs house, unit, currency ... codes once for every customer (no job reads them yet).
  { path: "/super-admin/common-lists", navLabel: "Common Lists", group: "Platform Master Data", order: 5.41 },
  // Duty Types + government Notifications - the global lists the Product Master is checked against.
  { path: "/super-admin/duty-notifications", navLabel: "Duty Notifications", group: "Platform Master Data", order: 5.42 },
  // Each company's Product Master: copy the CTH dumps in (read only), upload product files with a mapping.
  { path: "/super-admin/product-master", navLabel: "Product Master setup", group: "Platform Master Data", order: 5.43 },
  // "For these jobs, this field is always this value" - every customer's, the trade-level ones, and the
  // final approval of what a customer approved (app/core/fixed_value_skills.py).
  { path: "/super-admin/fixed-value-skills", navLabel: "Fixed value skills", group: "Platform Master Data", order: 5.45 },
  { path: "/super-admin/filter-pages", navLabel: "Filter Pages", group: "Templates", order: 5.5 },
  // (Document Processing moved 2026-11-29: All Templates > ... > Document Processing, per template.)
  // Fields operators keep correcting on many different jobs - where an extraction prompt needs
  // work (app/core/field_edits.py).
  { path: "/super-admin/extraction-corrections", navLabel: "Extraction Corrections", group: "Templates", order: 5.7 },
  // (Templates > Screen Designer removed 2026-11-29 - not used; the same page is Customer
  // Onboarding > Step 5 - Screen Designer.)

  // Connect any Gmail/Zoho mailbox (independent of any operator user) and assign it a
  // Tenant + Template - replaces the old per-user mailbox card on the Tenant Admin's own
  // "New User" form.

  { path: "/super-admin/email-puller", navLabel: "Email Puller", group: "ERP & Integrations", order: 6 },
  // Mail intake (Dec 2026): the customer's own mailbox read for pre-alerts, copied into Cargora by rules.
  { path: "/super-admin/mail-intake", navLabel: "Mail Intake & Forwarding", group: "ERP & Integrations", order: 6.5 },
  // OOC Copy Automation (Dec 2026): ICEGATE copy mails (OOC / first copy / e-Gatepass / LEO) from the
  // customer's ICEGATE mailbox. First step read-only; the automation is built on this page.
  { path: "/super-admin/ooc-copies", navLabel: "OOC / LEO", group: "ERP & Integrations", order: 6.6 },
  // ICEGATE's first copy of a warehouse BE -> the Bond Documents pack (app/core/boe_first_copy.py); same mailboxes.
  { path: "/super-admin/first-copies", navLabel: "Bond First Copies", group: "ERP & Integrations", order: 6.65 },
  // ERP job register (moved out of Skill Studio 16 Dec 2026): Live IMPEX's job list read by the robot;
  // OOC Copy Automation matches against it.
  { path: "/super-admin/erp-register", navLabel: "ERP Job Register", group: "ERP & Integrations", order: 6.7 },
  { path: "/super-admin/erp-scripts", navLabel: "ERP Script Management", group: "ERP & Integrations", order: 7 },
  // What each ERP Excel column accepts, checked before anything goes to the ERP (erp_rules.py).
  { path: "/super-admin/erp-column-rules", navLabel: "ERP Field Configuration", group: "ERP & Integrations", order: 7.5 },
  { path: "/super-admin/entry-browser", navLabel: "Entry Browser", group: "ERP & Integrations", order: 8 },

  // (Jobs removed from the Super Admin menu 2026-11-29; jobs still open from links, e.g. the dashboard.)

  // OpenAI's real daily cost next to the pages it paid for - collected nightly (app/core/api_cost.py).
  // Everything that runs by itself, its time, last and next run (app/core/automatic_jobs.py). Read only.
  { path: "/super-admin/automatic-jobs", navLabel: "Automatic Jobs", group: "Platform Settings", order: 13.4 },
  { path: "/super-admin/api-cost", navLabel: "API Cost & Usage", group: "Platform Settings", order: 13.45 },
  // Platform Settings (2026-11-29): the platform's users, then one Settings item (2026-12-25) - the page's
  // own tabs open Controls, Workers, AI, Keys and Reference data, each at /super-admin/settings/<tab>.
  { path: "/super-admin/platform-team", navLabel: "Platform Users", group: "Platform Settings", order: 13 },
  { path: "/super-admin/settings", navLabel: "Settings", group: "Platform Settings", order: 13.1 },
  // The approved UI building blocks, live (docs/knowledge/design/design-system.md).
  { path: "/super-admin/design-system", navLabel: "Brand & Appearance", group: "Platform Settings", order: 13.9 },
].sort((a, b) => a.order - b.order);

// The groups, in render order - every item's own `group` must be one of these.
export const SUPER_ADMIN_FEATURE_GROUPS = [
  "Customers",
  "Templates",
  // Master lists shared by every customer (2026-11-29, was "Document Rules").
  "Platform Master Data",
  "ERP & Integrations",
  "Platform Settings",
];
