import { useEffect, useState } from "react";
import { RefreshCw, Sparkles } from "lucide-react";
import { Button } from "./ui/Button";
import { pollWhileVisible } from "../utils/visiblePoll";

/** How often an open tab checks for a new deploy. The check reads index.html (a few KB). */
const CHECK_MS = 10 * 60_000;
const MAIN_JS = /\/assets\/index-[\w-]+\.js/;

/** The main script this tab is running - its file name changes with every build. */
function running(): string | null {
  const el = document.querySelector<HTMLScriptElement>('script[type="module"][src*="/assets/index-"]');
  return el?.getAttribute("src")?.match(MAIN_JS)?.[0] ?? null;
}

let found = false;

/**
 * "Cargora has been updated - Refresh". People keep one Cargora tab open for days; after a deploy
 * that tab still runs the old screens (and has none of the new What's New announcements) until it
 * is reloaded. This notices the new build and asks - it never reloads by itself, so nothing being
 * typed is lost. Does nothing in local development (no built script to compare).
 */
export function UpdateNotice() {
  const [stale, setStale] = useState(found);

  useEffect(() => {
    const mine = running();
    if (!mine || found) return;
    const check = async () => {
      try {
        const res = await fetch(`/index.html?check=${Date.now()}`, { cache: "no-store" });
        if (!res.ok) return;
        const live = (await res.text()).match(MAIN_JS)?.[0];
        if (live && live !== mine) {
          found = true;
          setStale(true);
        }
      } catch {
        /* offline or the server is restarting - try again next time */
      }
    };
    return pollWhileVisible(() => void check(), CHECK_MS);
  }, []);

  if (!stale) return null;
  return (
    <div className="flex flex-wrap items-center justify-center gap-3 border-b border-brand-200 bg-brand-50 px-4 py-2 text-sm text-brand-800">
      <Sparkles className="h-4 w-4 text-accent-500" />
      <span>
        <span className="font-semibold">Cargora has been updated.</span> Refresh to get the latest screens and see what's new.
      </span>
      <Button size="sm" onClick={() => window.location.reload()}>
        <RefreshCw className="h-4 w-4" /> Refresh
      </Button>
    </div>
  );
}
