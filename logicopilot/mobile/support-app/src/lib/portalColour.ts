// The portal's colour - the same one the website's sidebar uses: Production Support for the Support
// side, Sales for the Sales side (2026-12-21). The SaaS Admin sets them (website: Platform Settings >
// Design System, GET /portal-themes), so the app reads them instead of having its own. The last ones
// seen are kept on the phone, so the app opens in the right colour before it has asked again.
import * as SecureStore from "expo-secure-store";
import { useEffect, useState } from "react";

import { api } from "./api";
import { useAuth } from "./auth";

type Portal = "support" | "sales";
const KEY = "cargora.portalColour";            // the Support colour (kept under its old key)
const KEY_SALES = "cargora.portalColour.sales";
const FALLBACK: Record<Portal, string> = { support: "#3B4A6B", sales: "#C2410C" };   // the website's built-in ones
const HEX = /^#[0-9a-fA-F]{6}$/;

const current: Record<Portal, string | null> = { support: null, sales: null };
let asked = false;
const listeners = new Set<() => void>();

function set(p: Portal, c: string) {
  if (!HEX.test(c) || c === current[p]) return;
  current[p] = c;
  SecureStore.setItemAsync(p === "sales" ? KEY_SALES : KEY, c).catch(() => undefined);
  listeners.forEach((f) => f());
}

/** The colour of the side showing now (useAuth().mode). enabled = false (not signed in yet): use the
 *  remembered colour, do not ask the server. */
export function usePortalColour(enabled = true): string {
  const { mode } = useAuth();
  const [, tick] = useState(0);
  useEffect(() => {
    const f = () => tick((n) => n + 1);
    listeners.add(f);
    for (const p of ["support", "sales"] as Portal[]) {
      if (!current[p]) SecureStore.getItemAsync(p === "sales" ? KEY_SALES : KEY)
        .then((v) => { if (v && !current[p]) set(p, v); }).catch(() => undefined);
    }
    if (enabled && !asked) {
      asked = true;
      api<{ themes: Record<string, string> }>("/portal-themes")
        .then((t) => {
          if (t.themes?.support) set("support", t.themes.support);
          if (t.themes?.sales) set("sales", t.themes.sales);
        })
        .catch(() => { asked = false; });          // try again next time a screen opens
    }
    return () => { listeners.delete(f); };
  }, [enabled]);
  return current[mode] ?? FALLBACK[mode];
}

/** A darker (amount < 0) or lighter (> 0) shade of a #rrggbb colour, as on the website. */
export function shade(hex: string, amount: number): string {
  const n = parseInt(hex.slice(1), 16);
  const ch = (v: number) => Math.round(amount < 0 ? v * (1 + amount) : v + (255 - v) * amount);
  const r = ch((n >> 16) & 255), g = ch((n >> 8) & 255), b = ch(n & 255);
  return `#${((1 << 24) | (r << 16) | (g << 8) | b).toString(16).slice(1)}`;
}
