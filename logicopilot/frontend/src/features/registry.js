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

  { path: "/super-admin/template-list", navLabel: "All Templates", group: "Templates", order: 2 },
  // (Customer Template Mapping / template creation removed from the menu 2026-11-29: it opens
  // from All Templates - New Template in a new window, View / Edit in place.)
  // Where a template's marks and transformations are reviewed and approved - the work of
  // whoever built the template, not the customer's.
  { path: "/super-admin/data-transformation", navLabel: "Data Transformation", group: "Templates", order: 5 },
  // Pages removed from every document before classification (a supplier's terms and
  // conditions, a recurring cover sheet) - the page existed but had no menu entry.
  // The global Indian Customs Tariff (ICEGATE) CTH master - every tenant, every stream.
  { path: "/super-admin/customs-tariff", navLabel: "Indian Customs Tariff (ICEGATE)", group: "Document Rules", order: 5.4 },
  { path: "/super-admin/filter-pages", navLabel: "Filter Pages", group: "Document Rules", order: 5.5 },
  // Per template: start extraction automatically, hold it for a large zip, Excel by sheet and
  // the Excel files never used - how documents are processed, so Super Admin only.
  { path: "/super-admin/document-processing", navLabel: "Document Processing", group: "Document Rules", order: 5.6 },
  // Fields operators keep correcting on many different jobs - where an extraction prompt needs
  // work (app/core/field_edits.py).
  { path: "/super-admin/extraction-corrections", navLabel: "Extraction Corrections", group: "Templates", order: 5.7 },
  // (Templates > Screen Designer removed 2026-11-29 - not used; the same page is Customer
  // Onboarding > Step 5 - Screen Designer.)

  // Connect any Gmail/Zoho mailbox (independent of any operator user) and assign it a
  // Tenant + Template - replaces the old per-user mailbox card on the Tenant Admin's own
  // "New User" form.
  // Customer Onboarding (2026-11-24): the new step-by-step onboarding, built alongside the
  // existing wizard (which stays untouched until this replaces it). Step 1 - ERP fields.
  { path: "/super-admin/onboarding/start", navLabel: "Step 0 - Choose Template", group: "Customer Onboarding", order: 5.94 },
  { path: "/super-admin/onboarding/erp-fields", navLabel: "Step 1 - ERP Field Mapping", group: "Customer Onboarding", order: 5.95 },
  { path: "/super-admin/onboarding/document-mapping", navLabel: "Step 2 - Document Mapping", group: "Customer Onboarding", order: 5.96 },
  // Recommended workflow (2026-11-26): 3 Prompts & Test, 4 Field Configuration, 5 Screen Designer
  // (layout once the fields are final), 6 Template Settings & Go Live.
  { path: "/super-admin/onboarding/prompts", navLabel: "Step 3 - Prompts & Test", group: "Customer Onboarding", order: 5.965 },
  { path: "/super-admin/onboarding/field-config", navLabel: "Step 4 - Field Configuration", group: "Customer Onboarding", order: 5.97 },
  { path: "/super-admin/onboarding/screen-designer", navLabel: "Step 5 - Screen Designer", group: "Customer Onboarding", order: 5.98 },
  { path: "/super-admin/onboarding/template-settings", navLabel: "Step 6 - Template Settings & Go Live", group: "Customer Onboarding", order: 5.99 },

  { path: "/super-admin/email-puller", navLabel: "Email Puller", group: "ERP & Integrations", order: 6 },
  { path: "/super-admin/erp-scripts", navLabel: "ERP Script Management", group: "ERP & Integrations", order: 7 },
  // What each ERP Excel column accepts, checked before anything goes to the ERP (erp_rules.py).
  { path: "/super-admin/erp-column-rules", navLabel: "ERP Field Configuration", group: "ERP & Integrations", order: 7.5 },
  { path: "/super-admin/entry-browser", navLabel: "Entry Browser", group: "ERP & Integrations", order: 8 },

  // (Jobs removed from the Super Admin menu 2026-11-29; jobs still open from links, e.g. the dashboard.)

  { path: "/super-admin/billing", navLabel: "Billing & Usage", group: "Finance & System", order: 11 },
  // OpenAI's real daily cost next to the pages it paid for - collected nightly (app/core/api_cost.py).
  { path: "/super-admin/api-cost", navLabel: "API Cost & Usage", group: "Finance & System", order: 11.5 },
  // Platform Settings (2026-11-29): its own menu - the platform's users, then each settings tab
  // (kill switches, workers, AI, keys, pricing, reference data) as its own item. Super Admin only.
  { path: "/super-admin/platform-team", navLabel: "Platform Users", group: "Platform Settings", order: 13 },
  { path: "/super-admin/settings/controls", navLabel: "Controls", group: "Platform Settings", order: 13.1 },
  { path: "/super-admin/settings/workers", navLabel: "Workers", group: "Platform Settings", order: 13.2 },
  { path: "/super-admin/settings/ai", navLabel: "AI & Extraction", group: "Platform Settings", order: 13.3 },
  { path: "/super-admin/settings/keys", navLabel: "OpenAI Keys", group: "Platform Settings", order: 13.4 },
  { path: "/super-admin/settings/pricing", navLabel: "Pricing", group: "Platform Settings", order: 13.5 },
  { path: "/super-admin/settings/reference", navLabel: "Reference Data", group: "Platform Settings", order: 13.6 },
].sort((a, b) => a.order - b.order);

// The groups, in render order - every item's own `group` must be one of these.
export const SUPER_ADMIN_FEATURE_GROUPS = [
  "Customers",
  "Templates",
  "Document Rules",
  "Customer Onboarding",
  "ERP & Integrations",
  "Finance & System",
  "Platform Settings",
];
