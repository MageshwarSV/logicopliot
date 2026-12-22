import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { Check, CheckCircle2, FileText, X } from "lucide-react";
import { Alert } from "../../components/ui/Alert";
import { Button } from "../../components/ui/Button";
import type { JobFieldValue } from "../../types/jobs";

/** One product line of one invoice, as the bulk windows see it: its own values (cells), its
 *  reference / picker values (lookedUp: CTH, Dump CTH ...) and its typed per-line values (ask:
 *  IGST Levy Sr No ...). */
export interface BulkLine {
  n: number;
  cells: JobFieldValue[];
  lookedUp: JobFieldValue[];
  ask: JobFieldValue[];
}
/** One invoice of the job (every file of the open document's kind), with its product lines. */
export interface BulkInvoice {
  id: string;
  label: string;
  lines: BulkLine[];
}

/** Which invoices a bulk update reaches: "all" (the default) or one invoice's id. Back to the
 *  given default each time the window opens. */
export function useBulkScope(open: boolean, invoices: BulkInvoice[], defaultScope = "all") {
  const [scope, setScope] = useState(defaultScope);
  useEffect(() => {
    if (open) setScope(invoices.some((i) => i.id === defaultScope) ? defaultScope : "all");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, defaultScope]);
  const inScope = useMemo(
    () => (scope === "all" ? invoices : invoices.filter((i) => i.id === scope)),
    [scope, invoices],
  );
  const multi = invoices.length > 1;
  const total = (list: BulkInvoice[]) => list.reduce((n, i) => n + i.lines.length, 0);
  const options = [
    { value: "all", label: `All invoices${multi ? ` (${invoices.length} · ${total(invoices)} products)` : ""}` },
    ...(multi ? invoices.map((i) => ({ value: i.id, label: `${i.label} (${i.lines.length} products)` })) : []),
  ];
  // A range names its invoice only when it could mean more than one.
  const rangeNeedsInvoice = multi && scope === "all";
  return { scope, setScope, inScope, multi, options, rangeNeedsInvoice };
}

/** "INV-1: 30, INV-2: 40" - how a change spread over the invoices. */
export function perInvoice(labels: string[]): string {
  const by = new Map<string, number>();
  for (const l of labels) by.set(l, (by.get(l) ?? 0) + 1);
  return by.size > 1 ? ` (${[...by.entries()].map(([l, n]) => `${l}: ${n}`).join(", ")})` : "";
}

/** The products' bulk-update window (Bulk Update PQU, Apply CTH, Apply Country): one window with
 *  a brand header (icon, title, what it does), the job and its product count, three tabs - All
 *  Products | By Selection (Range) | By Existing <value> - the picked tab's panel, and Cancel /
 *  Apply. Look only: each window keeps its own rules for what it saves; Apply runs the open
 *  tab's own apply. Drawn over everything, the Product Table popup included. */
export interface BulkTab<K extends string> {
  key: K;
  label: string;
  icon: ReactNode;
}

export function BulkModal<K extends string>({
  open,
  onClose,
  icon,
  title,
  subtitle,
  jobRef,
  total,
  scopeOptions,
  scope,
  onScope,
  tabs,
  tab,
  onTab,
  panelIcon,
  panelTitle,
  panelText,
  error,
  success,
  applyLabel,
  onApply,
  applying,
  applyDisabled,
  wide,
  children,
}: {
  open: boolean;
  onClose: () => void;
  icon: ReactNode;
  title: string;
  subtitle: string;
  jobRef?: string;
  total: number;
  /** Apply to: All invoices / one invoice - shown when the job has more than one invoice. */
  scopeOptions?: { value: string; label: string }[];
  scope?: string;
  onScope?: (v: string) => void;
  tabs: BulkTab<K>[];
  tab: K;
  onTab: (k: K) => void;
  panelIcon: ReactNode;
  panelTitle: string;
  panelText: string;
  error?: string | null;
  success?: string | null;
  applyLabel: string;
  onApply: () => void;
  applying?: boolean;
  applyDisabled?: boolean;
  /** A wider window, for a tab whose table needs the room (Apply CTH's Material Name column). */
  wide?: boolean;
  children: ReactNode;
}) {
  // Apply & Close: the window closes once the apply reports success; an error keeps it open
  // (the window says what went wrong). A plain Apply never closes.
  const closeAfter = useRef(false);
  const [which, setWhich] = useState<"apply" | "close" | null>(null);
  useEffect(() => {
    if (!open) closeAfter.current = false;
  }, [open]);
  useEffect(() => {
    if (success && closeAfter.current) {
      closeAfter.current = false;
      onClose();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [success]);
  useEffect(() => {
    if (error) closeAfter.current = false;
  }, [error]);
  useEffect(() => {
    if (!applying) setWhich(null);
  }, [applying]);
  const run = (close: boolean) => {
    closeAfter.current = close;
    setWhich(close ? "close" : "apply");
    onApply();
  };
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !applying) {
        e.stopPropagation();
        onClose();
      }
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [open, applying, onClose]);
  if (!open) return null;

  return createPortal(
    <div className="fixed inset-0 z-50 flex items-start justify-center p-4 sm:items-center">
      <div className="absolute inset-0 bg-slate-900/50 backdrop-blur-sm" onClick={applying ? undefined : onClose} aria-hidden="true" />
      <div
        role="dialog"
        aria-modal="true"
        aria-label={title}
        className={`relative flex max-h-[calc(100vh-2rem)] w-full ${wide ? "max-w-6xl" : "max-w-3xl"} flex-col overflow-hidden rounded-2xl bg-white shadow-xl`}
      >
        {/* Header */}
        <div className="flex shrink-0 items-center gap-4 border-b border-slate-100 bg-gradient-to-r from-white via-white to-brand-50 px-6 py-5">
          <span className="flex h-12 w-12 shrink-0 items-center justify-center rounded-xl bg-brand-100 text-brand-600">{icon}</span>
          <div className="min-w-0 flex-1">
            <h2 className="text-xl font-semibold text-ink">{title}</h2>
            <p className="text-sm text-slate-500">{subtitle}</p>
          </div>
          <button
            type="button"
            onClick={onClose}
            disabled={applying}
            aria-label="Close"
            className="rounded-lg p-2 text-slate-500 hover:bg-slate-100 hover:text-ink disabled:opacity-50"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <div className="flex min-h-0 flex-1 flex-col gap-5 overflow-y-auto px-6 py-5">
          {/* Which job, how many products */}
          <div className="flex flex-wrap items-center gap-4 rounded-xl bg-brand-50/70 px-4 py-2.5 text-sm">
            {jobRef && (
              <>
                <span className="inline-flex items-center gap-2 text-slate-600">
                  <FileText className="h-4 w-4 text-brand-600" />
                  Document: <span className="font-semibold text-ink">{jobRef}</span>
                </span>
                <span className="h-5 w-px bg-brand-200" />
              </>
            )}
            <span className="inline-flex items-center gap-2 text-slate-600">
              Total Products:
              <span className="rounded-full bg-brand-100 px-2.5 py-0.5 text-sm font-semibold text-brand-700">{total}</span>
            </span>
            {scopeOptions && scopeOptions.length > 1 && onScope && (
              <label className="ml-auto inline-flex items-center gap-2 text-slate-600">
                Apply to:
                <select
                  value={scope}
                  disabled={applying}
                  onChange={(e) => onScope(e.target.value)}
                  className="rounded-lg border border-brand-200 bg-white px-2.5 py-1.5 text-sm font-medium text-ink outline-none focus:border-brand-500"
                >
                  {scopeOptions.map((o) => (
                    <option key={o.value} value={o.value}>{o.label}</option>
                  ))}
                </select>
              </label>
            )}
          </div>

          {/* Tabs */}
          <div role="tablist" className="grid gap-2 sm:grid-cols-3">
            {tabs.map((t) => {
              const on = t.key === tab;
              return (
                <button
                  key={t.key}
                  type="button"
                  role="tab"
                  aria-selected={on}
                  disabled={applying}
                  onClick={() => onTab(t.key)}
                  className={`flex items-center justify-center gap-2 rounded-t-xl border-x border-t px-3 py-3 text-sm font-semibold transition-colors ${
                    on
                      ? "border-brand-200 border-b-2 border-b-brand-600 bg-brand-50 text-brand-700"
                      : "border-slate-200 border-b-2 border-b-transparent bg-white text-slate-600 hover:bg-slate-50 hover:text-ink"
                  }`}
                >
                  <span className={on ? "text-brand-600" : "text-slate-500"}>{t.icon}</span>
                  {t.label}
                </button>
              );
            })}
          </div>

          {error && <Alert>{error}</Alert>}
          {success && (
            <div className="flex items-start gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-sm text-emerald-700">
              <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" />
              <span>{success}</span>
            </div>
          )}

          {/* The open tab */}
          <div className="flex flex-col gap-4 rounded-2xl border border-brand-100 bg-gradient-to-b from-brand-50/60 to-white p-5">
            <div className="flex items-start gap-4">
              <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-brand-100 text-brand-600">{panelIcon}</span>
              <div>
                <p className="text-base font-semibold text-ink">{panelTitle}</p>
                <p className="text-sm text-slate-500">{panelText}</p>
              </div>
            </div>
            {children}
          </div>
        </div>

        {/* Footer */}
        <div className="flex shrink-0 items-center justify-between gap-3 border-t border-slate-100 px-6 py-4">
          <Button variant="secondary" onClick={onClose} disabled={applying}>
            Cancel
          </Button>
          <div className="flex items-center gap-2">
            <Button variant="secondary" onClick={() => run(false)} isLoading={applying && which === "apply"} disabled={applyDisabled || applying}
              title="Apply and keep this window open for another change">
              <Check className="h-4 w-4" />
              {applyLabel}
            </Button>
            <Button onClick={() => run(true)} isLoading={applying && which !== "apply"} disabled={applyDisabled || applying}
              title="Apply and close this window">
              <CheckCircle2 className="h-4 w-4" />
              Apply &amp; Close
            </Button>
          </div>
        </div>
      </div>
    </div>,
    document.body,
  );
}

/** A hint line inside a tab. */
export function BulkHint({ children }: { children: ReactNode }) {
  return <p className="rounded-lg bg-white/70 px-3 py-2 text-xs text-slate-500 ring-1 ring-slate-100">{children}</p>;
}
