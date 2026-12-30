import type { HTMLAttributes, ReactNode } from "react";

export function Card({ className = "", ...rest }: HTMLAttributes<HTMLDivElement>) {
  return (
    <div
      className={`overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm shadow-slate-900/5 dark:border-slate-800 dark:bg-slate-900 ${className}`}
      {...rest}
    />
  );
}

const STAT_CARD_TONES = {
  indigo: "bg-brand-50 text-brand-600 dark:bg-brand-500/10 dark:text-brand-400",
  blue: "bg-cyan-50 text-cyan-600 dark:bg-cyan-500/10 dark:text-cyan-400",
  emerald: "bg-emerald-50 text-emerald-600 dark:bg-emerald-500/10 dark:text-emerald-400",
  amber: "bg-amber-50 text-amber-600 dark:bg-amber-500/10 dark:text-amber-400",
  rose: "bg-rose-50 text-rose-600 dark:bg-rose-500/10 dark:text-rose-400",
  violet: "bg-violet-50 text-violet-600 dark:bg-violet-500/10 dark:text-violet-400",
  // Design-system tones (logo colours).
  brand: "bg-brand-50 text-brand-600",
  cyan: "bg-cyan-50 text-cyan-600",
  accent: "bg-accent-50 text-accent-600",
} as const;

// `tinted`: the whole box takes a light wash of its tone (the design system's number box).
const STAT_CARD_WASH: Record<keyof typeof STAT_CARD_TONES, string> = {
  indigo: "border-brand-100 bg-brand-50/40", blue: "border-cyan-100 bg-cyan-50/40",
  emerald: "border-emerald-100 bg-emerald-50/40", amber: "border-amber-100 bg-amber-50/40",
  rose: "border-rose-100 bg-rose-50/40", violet: "border-violet-100 bg-violet-50/40",
  brand: "border-brand-100 bg-brand-50/40", cyan: "border-cyan-100 bg-cyan-50/40", accent: "border-accent-100 bg-accent-50/40",
};

const STAT_CARD_EDGE: Record<keyof typeof STAT_CARD_TONES, string> = {
  indigo: "border-t-brand-600", blue: "border-t-cyan-600", emerald: "border-t-emerald-600", amber: "border-t-amber-500", rose: "border-t-rose-500",
  violet: "border-t-violet-500", brand: "border-t-brand-600", cyan: "border-t-cyan-600", accent: "border-t-accent-600",
};

export function StatCard({
  label, value, icon, tone = "indigo", labelExtra, valueCaption, onClick, active, tinted = false, badge, edge = false,
}: {
  label: string;
  value: ReactNode;
  icon?: ReactNode;
  /** Defaults to indigo - every existing call site keeps its current look unchanged. */
  tone?: keyof typeof STAT_CARD_TONES;
  /** Small extra content beside the label, e.g. an info tooltip trigger. */
  labelExtra?: ReactNode;
  /** Small caption under the value, e.g. "(1,126 + 5)" - kept off the label line so a long
   *  label plus a caption never wrap into each other in a narrow card. */
  valueCaption?: ReactNode;
  /** A small pill beside the number, e.g. a share "5%" (design system number box). */
  badge?: ReactNode;
  /** Makes the card a filter toggle - e.g. "show me just the jobs this number is counting."
   *  Omit for a plain, non-interactive stat. */
  onClick?: () => void;
  /** Highlights the card as the currently-applied filter. Ignored without onClick. */
  active?: boolean;
  /** Design-system number box: a light wash of the tone and a round icon. */
  tinted?: boolean;
  /** A line in the tone's colour on top of the box (Sales CRM). */
  edge?: boolean;
}) {
  return (
    <Card
      className={`flex h-full min-h-[92px] items-center gap-4 p-5 ${tinted ? STAT_CARD_WASH[tone] : ""} ${edge ? `rounded-t-none border-t-4 max-sm:gap-2 max-sm:p-3 ${STAT_CARD_EDGE[tone]}` : ""} ${
        onClick ? "cursor-pointer transition-colors hover:border-slate-300 dark:hover:border-slate-700" : ""
      } ${active ? "ring-2 ring-brand-500" : ""}`}
      onClick={onClick}
      role={onClick ? "button" : undefined}
      tabIndex={onClick ? 0 : undefined}
      onKeyDown={
        onClick
          ? (e) => {
              if (e.key === "Enter" || e.key === " ") {
                e.preventDefault();
                onClick();
              }
            }
          : undefined
      }
    >
      {icon && (
        <div className={`${edge ? "hidden sm:flex" : "flex"} h-11 w-11 shrink-0 items-center justify-center ${tinted ? "rounded-full" : "rounded-xl"} ${STAT_CARD_TONES[tone]}`}>
          {icon}
        </div>
      )}
      <div className="min-w-0 flex-1">
        <p className="flex flex-wrap items-center gap-1 text-sm leading-tight text-slate-500 dark:text-slate-400">
          {label}
          {labelExtra}
        </p>
        <p className="flex items-baseline gap-2 text-2xl font-bold tracking-tight tabular-nums text-ink">
          {typeof value === "number" ? value.toLocaleString("en-IN") : value}
          {badge && <span className="rounded-full bg-white/80 px-2 py-0.5 text-xs font-semibold ring-1 ring-slate-200">{badge}</span>}
        </p>
        {valueCaption && <p className="text-xs text-slate-400">{valueCaption}</p>}
      </div>
    </Card>
  );
}
