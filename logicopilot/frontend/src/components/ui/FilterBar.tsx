import type { ReactNode } from "react";
import { DATE_PRESETS, presetRange } from "../../utils/dateRanges";

// No width here: each use sets its own (a width in two places fights - the fields then stack).
const control = "rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-900 outline-none focus:border-brand-500 focus:ring-2 focus:ring-brand-500/30";

/** The filter row above a list (design system): fields side by side in a white card, a Reset
 *  link at the end. Put FilterField / DateRangeFilter inside. */
export function FilterBar({ children, onReset }: { children: ReactNode; onReset?: () => void }) {
  return (
    <div className="flex flex-wrap items-end gap-4 rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
      {children}
      {onReset && (
        <button type="button" onClick={onReset} className="ml-auto py-2 text-sm font-medium text-brand-600 hover:text-brand-700">Reset</button>
      )}
    </div>
  );
}

/** One labelled filter (a select or input of your own inside). */
export function FilterField({ label, children, width = "w-48" }: { label: string; children: ReactNode; width?: string }) {
  return (
    <label className={`flex flex-col gap-1.5 ${width}`}>
      <span className="text-xs font-medium text-slate-600">{label}</span>
      {children}
    </label>
  );
}

/** A plain select styled for a FilterBar. */
export function FilterSelect(props: React.SelectHTMLAttributes<HTMLSelectElement>) {
  return <select {...props} className={`${control} w-full ${props.className ?? ""}`} />;
}

/** Job date: quick picks (Today ... Last Month, Custom; weeks start on Monday) plus from / to.
 *  Picking a quick range calls onChange at once; editing a date switches the pick to Custom. */
export function DateRangeFilter({ from, to, preset, onChange, label = "Job date", inline = false }: {
  from: string;
  to: string;
  preset: string;
  onChange: (from: string, to: string, preset: string) => void;
  label?: string;
  /** The label beside the fields instead of above them (a one-row filter bar). */
  inline?: boolean;
}) {
  return (
    <div className={inline ? "flex flex-wrap items-center gap-3" : "flex flex-col gap-1.5"}>
      <span className={inline ? "text-sm font-semibold text-ink" : "text-xs font-medium text-slate-600"}>{label}</span>
      <div className="flex flex-wrap items-center gap-2 sm:flex-nowrap">
        <select aria-label={`${label} range`} value={preset} className={`${control} w-40 shrink-0`}
          onChange={(e) => { const r = presetRange(e.target.value); onChange(r ? r[0] : from, r ? r[1] : to, e.target.value); }}>
          {DATE_PRESETS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
        </select>
        <input type="date" aria-label="From" value={from} className={`${control} w-40 shrink-0`} onChange={(e) => onChange(e.target.value, to, "custom")} />
        <span className="text-sm font-medium text-slate-600">to</span>
        <input type="date" aria-label="To" value={to} min={from} className={`${control} w-40 shrink-0`} onChange={(e) => onChange(from, e.target.value, "custom")} />
      </div>
    </div>
  );
}
