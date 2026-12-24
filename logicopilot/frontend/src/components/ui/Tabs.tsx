import type { ReactNode } from "react";

export interface TabItem {
  key: string;
  label: string;
  icon?: ReactNode;
  count?: number;
  /** A small status label after the name, e.g. <Pill tone="amber">2 off</Pill>. */
  badge?: ReactNode;
}

/** Pill tabs (design system): All / Air Import / ... The active tab is filled with the primary
 *  colour. Use for switching a page's view; use a FilterBar for narrowing a list. */
export function Tabs({ items, value, onChange, className = "" }: {
  items: TabItem[];
  value: string;
  onChange: (key: string) => void;
  className?: string;
}) {
  return (
    <div role="tablist" className={`flex flex-wrap items-center gap-1.5 ${className}`}>
      {items.map((t) => {
        const on = t.key === value;
        return (
          <button key={t.key} type="button" role="tab" aria-selected={on} onClick={() => onChange(t.key)}
            className={`inline-flex items-center gap-2 rounded-lg px-3.5 py-2 text-sm font-medium transition-colors ${on
              ? "bg-brand-600 text-white shadow-sm"
              : "text-slate-600 hover:bg-slate-100 hover:text-ink"}`}>
            {t.icon}
            {t.label}
            {t.count != null && (
              <span className={`rounded-full px-1.5 text-xs font-semibold ${on ? "bg-white/20 text-white" : "bg-slate-100 text-slate-600"}`}>{t.count}</span>
            )}
            {t.badge}
          </button>
        );
      })}
    </div>
  );
}
