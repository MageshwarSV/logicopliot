import type { ReactNode } from "react";
import { ArrowLeft, CheckCircle2, ChevronRight } from "lucide-react";

/** The shared look of the products' bulk-update windows (Bulk Update PQU, Apply CTH, Apply
 *  Country): a brand strip saying what changes and on how many products, the ways to do it as
 *  cards, a titled step with Back, and a success note. Look only - each window keeps its own
 *  rules for what it saves. */

export function BulkHeader({ icon, field, count, note }: {
  icon: ReactNode;
  /** The field being changed, as the screen names it. */
  field: string;
  count: number;
  /** An extra rule worth knowing before applying (e.g. only tariff codes accepted). */
  note?: string;
}) {
  return (
    <div className="flex items-center gap-4 rounded-xl border border-brand-100 bg-gradient-to-r from-brand-50 to-white px-4 py-3">
      <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg bg-brand-600 text-white shadow-sm">
        {icon}
      </span>
      <div className="min-w-0 flex-1">
        <p className="text-sm text-slate-600">
          Updates <span className="font-semibold text-brand-700">{field}</span> on this invoice's products
        </p>
        {note && <p className="mt-0.5 text-xs text-slate-500">{note}</p>}
      </div>
      <span className="shrink-0 rounded-full bg-white px-3 py-1 text-xs font-semibold text-brand-700 ring-1 ring-brand-200">
        {count} product{count === 1 ? "" : "s"}
      </span>
    </div>
  );
}

export function BulkChoice({ icon, title, text, onClick }: {
  icon: ReactNode;
  title: string;
  text: string;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="group flex h-full flex-col items-start gap-3 rounded-xl border border-slate-200 bg-white p-4 text-left shadow-sm transition-all hover:-translate-y-0.5 hover:border-brand-300 hover:bg-brand-50/60 hover:shadow-md"
    >
      <span className="flex h-9 w-9 items-center justify-center rounded-lg bg-brand-100 text-brand-600 transition-colors group-hover:bg-brand-600 group-hover:text-white">
        {icon}
      </span>
      <span className="flex w-full items-center justify-between gap-2 text-sm font-semibold text-ink">
        {title}
        <ChevronRight className="h-4 w-4 text-slate-300 transition-colors group-hover:text-brand-600" />
      </span>
      <span className="text-xs leading-relaxed text-slate-500">{text}</span>
    </button>
  );
}

/** The top of a step: Back to the choices, and which way was picked. */
export function BulkStep({ title, onBack, disabled }: { title: string; onBack: () => void; disabled?: boolean }) {
  return (
    <div className="flex items-center gap-3">
      <button
        type="button"
        onClick={onBack}
        disabled={disabled}
        className="inline-flex items-center gap-1 rounded-lg px-2 py-1 text-xs font-medium text-slate-500 hover:bg-slate-100 hover:text-ink disabled:opacity-50"
      >
        <ArrowLeft className="h-3.5 w-3.5" /> Back
      </button>
      <span className="text-sm font-semibold text-brand-700">{title}</span>
    </div>
  );
}

export function BulkSuccess({ children }: { children: ReactNode }) {
  return (
    <div className="flex items-start gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-sm text-emerald-700">
      <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" />
      <span>{children}</span>
    </div>
  );
}

/** A hint line under a step's title. */
export function BulkHint({ children }: { children: ReactNode }) {
  return <p className="rounded-lg bg-slate-50 px-3 py-2 text-xs text-slate-500">{children}</p>;
}
