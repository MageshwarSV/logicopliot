import type { ReactNode } from "react";

/** The fixed status colours of the design system (docs/knowledge/design/design-system.md). */
export type Tone = "slate" | "amber" | "brand" | "emerald" | "rose" | "violet" | "accent";

const TONE: Record<Tone, string> = {
  slate: "bg-slate-100 text-slate-700",
  amber: "bg-amber-50 text-amber-700",
  brand: "bg-brand-50 text-brand-700",
  emerald: "bg-emerald-50 text-emerald-700",
  rose: "bg-rose-50 text-rose-700",
  violet: "bg-violet-50 text-violet-700",
  accent: "bg-accent-50 text-accent-700",
};

/** A small rounded label in one of the fixed tones. */
export function Pill({ tone = "slate", children, className = "" }: { tone?: Tone; children: ReactNode; className?: string }) {
  return <span className={`inline-flex items-center gap-1 whitespace-nowrap rounded-full px-2.5 py-0.5 text-xs font-semibold ${TONE[tone]} ${className}`}>{children}</span>;
}

// Words -> tone, so the same status has the same colour on every page.
const RULES: [RegExp, Tone][] = [
  [/fail|reject|error|exception/i, "rose"],
  [/duplicate|info/i, "violet"],
  [/missing/i, "accent"],
  [/submitted|done|complete|success|paid|active/i, "emerald"],
  [/review|wait|pending|hold|queued/i, "amber"],
  [/ready|approved|progress|running|processing/i, "brand"],
];

/** A job / record status with its fixed colour, e.g. <StatusBadge status="In Review" />. */
export function statusTone(status: string): Tone {
  return RULES.find(([re]) => re.test(status))?.[1] ?? "slate";
}

export function StatusBadge({ status, tone, className }: { status: string; tone?: Tone; className?: string }) {
  return <Pill tone={tone ?? statusTone(status)} className={className}>{status}</Pill>;
}
