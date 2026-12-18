// The Support portal's colour - the same one the website's Production Support sidebar uses. The
// SaaS Admin sets it (website: Platform Settings > Design System, GET /portal-themes), so the app
// reads it instead of having its own. The last one seen is kept on the phone, so the app opens in
// the right colour before it has asked again.
import * as SecureStore from "expo-secure-store";
import { useEffect, useState } from "react";

import { api } from "./api";

const KEY = "cargora.portalColour";
const FALLBACK = "#3B4A6B";                    // the website's built-in Support colour
const HEX = /^#[0-9a-fA-F]{6}$/;

let current: string | null = null;
let asked = false;
const listeners = new Set<(c: string) => void>();

function set(c: string) {
  if (!HEX.test(c) || c === current) return;
  current = c;
  SecureStore.setItemAsync(KEY, c).catch(() => undefined);
  listeners.forEach((f) => f(c));
}

/** enabled = false (not signed in yet): use the remembered colour, do not ask the server. */
export function usePortalColour(enabled = true): string {
  const [colour, setColour] = useState(current ?? FALLBACK);
  useEffect(() => {
    listeners.add(setColour);
    if (!current) SecureStore.getItemAsync(KEY).then((v) => { if (v && !current) set(v); }).catch(() => undefined);
    if (enabled && !asked) {
      asked = true;
      api<{ themes: Record<string, string> }>("/portal-themes")
        .then((t) => { if (t.themes?.support) set(t.themes.support); })
        .catch(() => { asked = false; });          // try again next time a screen opens
    }
    return () => { listeners.delete(setColour); };
  }, [enabled]);
  return colour;
}

/** A darker (amount < 0) or lighter (> 0) shade of a #rrggbb colour, as on the website. */
export function shade(hex: string, amount: number): string {
  const n = parseInt(hex.slice(1), 16);
  const ch = (v: number) => Math.round(amount < 0 ? v * (1 + amount) : v + (255 - v) * amount);
  const r = ch((n >> 16) & 255), g = ch((n >> 8) & 255), b = ch(n & 255);
  return `#${((1 << 24) | (r << 16) | (g << 8) | b).toString(16).slice(1)}`;
}
