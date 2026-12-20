import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { ArrowRight, Sparkles } from "lucide-react";
import * as annApi from "../api/announcements";
import type { Announcement } from "../api/announcements";
import { Modal } from "./ui/Modal";
import { Button } from "./ui/Button";
import { pollWhileVisible } from "../utils/visiblePoll";

/** Announcements only change with a deploy - a slow re-check is plenty. */
const POLL_MS = 30 * 60_000;
const PULSE = "whatsnew-pulse";
/** Every page draws its own header, so keep the list between pages instead of asking again. */
const REUSE_MS = 5 * 60_000;
let memo: { at: number; items: Announcement[] } | null = null;

function when(d: string): string {
  const dt = new Date(`${d}T00:00:00`);
  return Number.isNaN(dt.getTime()) ? d : dt.toLocaleDateString("en-IN", { day: "numeric", month: "short" });
}

/** **bold** inside a line; everything else stays plain text. */
function Inline({ text }: { text: string }) {
  const parts = text.split(/(\*\*[^*]+\*\*)/g);
  return (
    <>
      {parts.map((p, i) =>
        /^\*\*[^*]+\*\*$/.test(p) ? <strong key={i} className="font-semibold text-slate-800">{p.slice(2, -2)}</strong> : p,
      )}
    </>
  );
}

/** An announcement's text: plain lines, "- " lines as bullets, **bold** inside a line. */
function Body({ text }: { text: string }) {
  const blocks: { bullets: boolean; lines: string[] }[] = [];
  for (const raw of text.split("\n")) {
    const line = raw.trim();
    if (!line) continue;
    const bullet = /^[-*]\s+/.test(line);
    const clean = line.replace(/^[-*]\s+/, "");
    const last = blocks[blocks.length - 1];
    if (last && last.bullets === bullet) last.lines.push(clean);
    else blocks.push({ bullets: bullet, lines: [clean] });
  }
  return (
    <div className="space-y-2 text-sm leading-relaxed text-slate-600">
      {blocks.map((b, i) =>
        b.bullets ? (
          <ul key={i} className="list-disc space-y-1 pl-5">
            {b.lines.map((l, j) => <li key={j}><Inline text={l} /></li>)}
          </ul>
        ) : (
          b.lines.map((l, j) => <p key={`${i}-${j}`}><Inline text={l} /></p>)
        ),
      )}
    </div>
  );
}

function Picture({ name, title }: { name: string; title: string }) {
  if (!name) return null;
  return (
    <img
      src={`/whats-new/${encodeURIComponent(name)}`}
      alt={title}
      className="w-full rounded-xl border border-slate-200"
      onError={(e) => { e.currentTarget.style.display = "none"; }}
    />
  );
}

/**
 * The header's What's New icon: the list of recent screen changes, a one-time popup for a major
 * one, and a ring on the button a change points at (data-whatsnew="<key>") until it is clicked.
 * The announcements are files in docs/announcements/ - there is no admin screen.
 */
export function WhatsNew() {
  const navigate = useNavigate();
  const [items, setItemsState] = useState<Announcement[]>(memo?.items ?? []);
  const setItems = useCallback((next: Announcement[] | ((prev: Announcement[]) => Announcement[])) => {
    setItemsState((prev) => {
      const v = typeof next === "function" ? next(prev) : next;
      memo = { at: memo?.at ?? Date.now(), items: v };
      return v;
    });
  }, []);
  const [open, setOpen] = useState(false);
  const wrapRef = useRef<HTMLDivElement>(null);

  const load = useCallback(async (force = false) => {
    if (!force && memo && Date.now() - memo.at < REUSE_MS) return;
    try {
      const fresh = (await annApi.list()).items;
      memo = { at: Date.now(), items: fresh };
      setItems(fresh);
    } catch {
      /* not signed in yet, or the server is restarting - the next check tries again */
    }
  }, [setItems]);

  useEffect(() => {
    void load();
    return pollWhileVisible(() => void load(true), POLL_MS);
  }, [load]);

  const markLocal = useCallback((keys: string[], kind: "seen" | "used") => {
    setItems((prev) => prev.map((a) => (keys.includes(a.key) ? { ...a, [kind]: true } : a)));
    void annApi.mark(keys, kind).catch(() => undefined);
  }, [setItems]);

  const unseen = items.filter((a) => !a.seen).length;
  const popup = items.find((a) => a.type === "major" && !a.seen) ?? null;

  // Opening the list counts as seeing everything in it.
  function toggle() {
    const next = !open;
    setOpen(next);
    if (next) {
      const keys = items.filter((a) => !a.seen).map((a) => a.key);
      if (keys.length) markLocal(keys, "seen");
    }
  }

  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent) => {
      if (wrapRef.current && !wrapRef.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, [open]);

  // The ring on highlighted buttons. Screens render their buttons later (and again), so watch the
  // page; clicking the button marks the announcement used and the ring goes for good.
  const rings = useMemo(
    () => items.filter((a) => a.highlight && !a.used).map((a) => [a.highlight, a.key] as const),
    [items],
  );
  useEffect(() => {
    if (!rings.length) return;
    const byTarget = new Map(rings);
    const paint = () => {
      for (const [target] of rings) {
        document.querySelectorAll(`[data-whatsnew="${CSS.escape(target)}"]`).forEach((el) => el.classList.add(PULSE));
      }
    };
    paint();
    const obs = new MutationObserver(paint);
    obs.observe(document.body, { childList: true, subtree: true });
    const onClick = (e: MouseEvent) => {
      const el = (e.target as Element | null)?.closest?.("[data-whatsnew]");
      const target = el?.getAttribute("data-whatsnew");
      const key = target ? byTarget.get(target) : undefined;
      if (!key || !target) return;
      document.querySelectorAll(`[data-whatsnew="${CSS.escape(target)}"]`).forEach((x) => x.classList.remove(PULSE));
      markLocal([key], "used");
    };
    document.addEventListener("click", onClick, true);
    return () => {
      obs.disconnect();
      document.removeEventListener("click", onClick, true);
      for (const [target] of rings) {
        document.querySelectorAll(`[data-whatsnew="${CSS.escape(target)}"]`).forEach((el) => el.classList.remove(PULSE));
      }
    };
  }, [rings, markLocal]);

  function showMe(a: Announcement) {
    markLocal([a.key], "seen");
    setOpen(false);
    if (a.link) navigate(a.link);
  }

  return (
    <div ref={wrapRef} className="relative">
      <button
        type="button"
        onClick={toggle}
        title="What's New - recent changes to the screens"
        aria-label="What's New"
        className="relative flex h-9 w-9 items-center justify-center rounded-lg text-slate-500 transition-colors hover:bg-slate-100 hover:text-slate-700"
      >
        <Sparkles className="h-5 w-5" />
        {unseen > 0 && (
          <span className="absolute -right-0.5 -top-0.5 flex h-4 min-w-4 items-center justify-center rounded-full bg-accent-500 px-1 text-[10px] font-semibold text-white">
            {unseen}
          </span>
        )}
      </button>

      {open && (
        <div className="absolute right-0 z-50 mt-2 w-[26rem] overflow-hidden rounded-xl border border-slate-200 bg-white shadow-xl">
          <div className="flex items-center gap-2 border-b border-slate-200 px-4 py-3">
            <Sparkles className="h-4 w-4 text-accent-500" />
            <p className="text-sm font-semibold text-slate-900">What's New</p>
          </div>
          <div className="max-h-[70vh] divide-y divide-slate-100 overflow-y-auto">
            {items.length === 0 && <p className="px-4 py-8 text-center text-sm text-slate-500">Nothing new right now.</p>}
            {items.map((a) => (
              <div key={a.key} className="space-y-2 px-4 py-4">
                <div className="flex items-center gap-2 text-xs text-slate-500">
                  <span>{when(a.date)}</span>
                  {a.type === "major" && (
                    <span className="rounded-full bg-accent-50 px-2 py-0.5 font-semibold text-accent-600">New</span>
                  )}
                  {a.audience && (a.audience.roles.length > 0 || a.audience.customers.length > 0) && (
                    <span className="truncate" title="Who sees this (shown to Super Admin only)">
                      For: {[...a.audience.customers, ...a.audience.roles].join(", ")}
                    </span>
                  )}
                </div>
                <p className="text-sm font-semibold text-slate-900">{a.title}</p>
                <Body text={a.body} />
                <Picture name={a.image} title={a.title} />
                {a.link && (
                  <button
                    type="button"
                    onClick={() => showMe(a)}
                    className="inline-flex items-center gap-1 text-sm font-medium text-brand-600 hover:text-brand-700"
                  >
                    Show me <ArrowRight className="h-4 w-4" />
                  </button>
                )}
              </div>
            ))}
          </div>
        </div>
      )}

      {popup && (
        <Modal open onClose={() => markLocal([popup.key], "seen")} title={popup.title} maxWidth="max-w-lg">
          <div className="space-y-4">
            <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wide text-accent-600">
              <Sparkles className="h-4 w-4" /> What's New · {when(popup.date)}
            </div>
            <Picture name={popup.image} title={popup.title} />
            <Body text={popup.body} />
            <div className="flex justify-end gap-2 pt-2">
              {popup.link ? (
                <>
                  <Button variant="secondary" onClick={() => markLocal([popup.key], "seen")}>Got it</Button>
                  <Button onClick={() => showMe(popup)}>Show me <ArrowRight className="h-4 w-4" /></Button>
                </>
              ) : (
                <Button onClick={() => markLocal([popup.key], "seen")}>Got it</Button>
              )}
            </div>
          </div>
        </Modal>
      )}
    </div>
  );
}
