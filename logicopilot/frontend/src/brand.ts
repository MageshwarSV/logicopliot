/** The ONE place for Cargora's brand. To change the logo, replace the files in
 *  frontend/public/brand/ (same names) - every screen, the browser tab icon included, uses them
 *  through this file and components/BrandLogo.tsx. To change the name or tagline, edit here.
 *
 *  cargora-logo.png  the full logo (mark + name + tagline), for light backgrounds
 *  cargora-mark.png  the mark alone, shown with the name in white on dark backgrounds
 *  favicon.png       the browser tab icon (64 x 64)
 *  Same mark elsewhere: public/sales-icons/ (Sales app), mobile/support-app and mobile/operator-app assets (phone apps, next app build),
 *  erp-extension/icons/. Made from one source picture with white turned transparent. */
export const BRAND = {
  name: "Cargora AI",
  tagline: "An AI Customs Clearance Workforce",
  logo: "/brand/cargora-logo.png",
  mark: "/brand/cargora-mark.png",
  favicon: "/brand/favicon.png",
} as const;
