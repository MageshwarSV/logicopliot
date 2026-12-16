import type { ReactNode } from "react";
import { Info } from "lucide-react";

export function Alert({ children }: { children: ReactNode }) {
  return (
    <div className="rounded-lg border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-sm text-rose-700 dark:border-rose-500/20 dark:bg-rose-500/10 dark:text-rose-300">
      {children}
    </div>
  );
}

/** A calm information note (design system): brand wash, an info icon, body text. Use for "how this works" /
 *  "what happens next" lines; Alert stays for errors. */
export function InfoNote({ children, className = "" }: { children: ReactNode; className?: string }) {
  return (
    <div className={`flex items-start gap-2.5 rounded-lg border border-brand-100 bg-brand-50/60 px-3.5 py-2.5 text-sm text-slate-700 ${className}`}>
      <Info className="mt-0.5 h-4 w-4 shrink-0 text-brand-600" />
      <div className="min-w-0">{children}</div>
    </div>
  );
}
