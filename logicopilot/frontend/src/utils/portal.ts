/** Which portal a page belongs to, and its sidebar colour (design system Step 3).
 *  The colour comes from the SaaS Admin's setting (/portal-themes), fetched once and shared;
 *  until it arrives, the defaults below (the same as backend app/core/portal_themes.py). */
import { useEffect, useState } from "react";
import { getPortalThemes } from "../api/portalThemes";

export type Portal = "saas" | "tenant" | "operations" | "finance" | "support" | "product" | "sales";

export const PORTAL_LABEL: Record<Portal, string> = {
  saas: "SaaS Admin", tenant: "Tenant Admin", operations: "Operations", finance: "Finance",
  support: "Support", product: "Product", sales: "Sales",
};

export const PORTAL_DEFAULT: Record<Portal, string> = {
  saas: "#0a4fd6", tenant: "#0f1b3d", operations: "#09153a", finance: "#166534",
  support: "#3b4a6b", product: "#5b21b6", sales: "#0b2a5e",
};

/** The portal of a signed-in role. A Tenant Admin in the jobs workspace tab is in Operations. */
export function portalFor(role: string | undefined, jobsWorkspace = false): Portal {
  switch (role) {
    case "super_admin": return "saas";
    case "tenant_admin": return jobsWorkspace ? "operations" : "tenant";
    case "saas_finance": return "finance";
    case "support": return "support";
    case "developer": return "support";
    case "sales": return "sales";
    default: return "operations";            // operator, gk2, manager, admin
  }
}

let cache: Record<string, string> | null = null;
let loading: Promise<void> | null = null;
const listeners = new Set<() => void>();

/** After the SaaS Admin saves, every open sidebar takes the new colours at once. */
export function setPortalThemes(themes: Record<string, string>) {
  cache = themes;
  listeners.forEach((f) => f());
}

/** {portal: hex} - the saved colours, or the defaults until they arrive. */
export function usePortalThemes(): Record<string, string> {
  const [, tick] = useState(0);
  useEffect(() => {
    const f = () => tick((n) => n + 1);
    listeners.add(f);
    if (!cache && !loading) {
      loading = getPortalThemes().then((t) => setPortalThemes(t.themes)).catch(() => undefined).finally(() => { loading = null; });
    }
    return () => { listeners.delete(f); };
  }, []);
  return cache ?? PORTAL_DEFAULT;
}

/** A lighter / darker shade of a hex colour (amount -1..1), for the sidebar's gentle gradient. */
export function shade(hex: string, amount: number): string {
  const n = parseInt(hex.slice(1), 16);
  const ch = [(n >> 16) & 255, (n >> 8) & 255, n & 255].map((c) =>
    Math.round(amount >= 0 ? c + (255 - c) * amount : c * (1 + amount)));
  return `#${ch.map((c) => c.toString(16).padStart(2, "0")).join("")}`;
}
