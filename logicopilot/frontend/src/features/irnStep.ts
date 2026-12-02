import { useEffect, useState } from "react";

/** IRN Documents Upload step on / off (2026-12-02) - screen only, nothing in the backend: IRN work
 *  is not in use for now.
 *
 *  Off (the default) = the job screen's Job Progress menu has no IRN step (GK1's "IRN Documents
 *  Upload", GK2's "IRN Processing") and goes Cross Docs Verification -> Final Submit. Nothing
 *  else changes: the backend already sends a job with no IRN choice straight to the ERP on Final
 *  Submit. On = the menu is exactly as before.
 *
 *  The switch is in Platform Settings -> Controls. There is no backend place to keep it, so it
 *  is remembered in the browser (localStorage) - pressing it changes that browser only; every
 *  other browser keeps the default. To change the default for everyone, change IRN_STEP_DEFAULT. */
export const IRN_STEP_DEFAULT = false;

const KEY = "cargora.irnStepEnabled";
const EVENT = "cargora:irn-step-changed";
// Used only when the browser refuses storage (a private window): the switch then lasts for this page.
let fallback: boolean | null = null;

export function irnStepEnabled(): boolean {
  try {
    const v = window.localStorage.getItem(KEY);
    if (v !== null) return v === "1";
  } catch {
    /* storage blocked - fall through */
  }
  return fallback ?? IRN_STEP_DEFAULT;
}

export function setIrnStepEnabled(on: boolean): void {
  fallback = on;
  try {
    window.localStorage.setItem(KEY, on ? "1" : "0");
  } catch {
    /* storage blocked - the fallback above holds it for this page */
  }
  window.dispatchEvent(new Event(EVENT));
}

/** The switch, kept live: a press on Controls, or in another tab of the same browser, shows at once. */
export function useIrnStepEnabled(): boolean {
  const [on, setOn] = useState(irnStepEnabled);
  useEffect(() => {
    const sync = () => setOn(irnStepEnabled());
    window.addEventListener(EVENT, sync);
    window.addEventListener("storage", sync);
    return () => {
      window.removeEventListener(EVENT, sync);
      window.removeEventListener("storage", sync);
    };
  }, []);
  return on;
}
