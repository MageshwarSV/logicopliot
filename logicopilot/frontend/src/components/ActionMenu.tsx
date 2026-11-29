import { useEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";

export interface ActionItem {
  label: string;
  icon?: ReactNode;
  onClick: () => void;
  danger?: boolean;
  disabled?: boolean;
  /** Draw a divider above this item. */
  divider?: boolean;
}

/** A row's "⋯" menu, opened in a portal at the button so a scrolling table never clips it.
 *  Closes on outside click, scroll, resize and Escape. */
export function ActionMenu({ label, items }: { label: string; items: ActionItem[] }) {
  const [pos, setPos] = useState<{ top: number; right: number; up: boolean } | null>(null);
  const btn = useRef<HTMLButtonElement | null>(null);
  useEffect(() => {
    if (!pos) return;
    const close = () => setPos(null);
    const key = (e: KeyboardEvent) => { if (e.key === "Escape") close(); };
    window.addEventListener("scroll", close, true);
    window.addEventListener("resize", close);
    window.addEventListener("keydown", key);
    return () => {
      window.removeEventListener("scroll", close, true);
      window.removeEventListener("resize", close);
      window.removeEventListener("keydown", key);
    };
  }, [pos]);
  const open = () => {
    const r = btn.current?.getBoundingClientRect();
    if (!r) return;
    const up = window.innerHeight - r.bottom < 60 + items.length * 40;
    setPos({ top: up ? r.top - 6 : r.bottom + 6, right: window.innerWidth - r.right, up });
  };
  return (
    <>
      <button ref={btn} type="button" aria-label={label} aria-haspopup="menu" aria-expanded={!!pos}
        onClick={() => (pos ? setPos(null) : open())}
        className={`inline-flex h-9 w-9 items-center justify-center rounded-lg border bg-white text-slate-600 shadow-sm transition hover:bg-slate-50 hover:text-slate-900 dark:bg-slate-900 dark:text-slate-300 dark:hover:bg-slate-800 ${pos ? "border-indigo-400 ring-2 ring-indigo-100 dark:ring-indigo-500/20" : "border-slate-200 dark:border-slate-700"}`}>
        <svg viewBox="0 0 24 24" fill="currentColor" className="h-4 w-4" aria-hidden><circle cx="5" cy="12" r="1.7" /><circle cx="12" cy="12" r="1.7" /><circle cx="19" cy="12" r="1.7" /></svg>
      </button>
      {pos && createPortal(
        <>
          <div className="fixed inset-0 z-40" onClick={() => setPos(null)} />
          <div role="menu" style={{ top: pos.top, right: pos.right, transform: pos.up ? "translateY(-100%)" : undefined }}
            className="fixed z-50 w-52 overflow-hidden rounded-xl border border-slate-200 bg-white py-1 shadow-xl shadow-slate-900/10 dark:border-slate-700 dark:bg-slate-900">
            {items.map((it) => (
              <div key={it.label}>
                {it.divider && <div className="my-1 border-t border-slate-100 dark:border-slate-800" />}
                <button role="menuitem" type="button" disabled={it.disabled}
                  onClick={() => { setPos(null); it.onClick(); }}
                  className={`flex w-full items-center gap-2.5 px-3.5 py-2 text-left text-sm disabled:opacity-50 ${it.danger
                    ? "text-rose-600 hover:bg-rose-50 dark:text-rose-400 dark:hover:bg-rose-500/10"
                    : "text-slate-700 hover:bg-slate-50 dark:text-slate-200 dark:hover:bg-slate-800"}`}>
                  <span className={`flex h-4 w-4 items-center justify-center ${it.danger ? "" : "text-slate-500"}`}>{it.icon}</span>{it.label}
                </button>
              </div>
            ))}
          </div>
        </>,
        document.body,
      )}
    </>
  );
}
