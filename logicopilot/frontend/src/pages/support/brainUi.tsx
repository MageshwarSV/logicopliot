/** Shared by the two Cargora Brain pages: the filter row (customer, period, shipment type) and the weekly bars. */
import { useEffect, useState, type ReactNode } from "react";
import * as brainApi from "../../api/brain";
import { Button } from "../../components/ui/Button";
import { FilterField, FilterSelect } from "../../components/ui/FilterBar";
import { PeriodPicker, rangeFor, type Period } from "./supportUi";

const STREAMS = ["Air Import", "Sea Import", "Air Export", "Sea Export"];

export function useBrainFilters() {
  const [customers, setCustomers] = useState<{ id: string; name: string }[]>([]);
  const [tenant, setTenant] = useState("");
  const [period, setPeriod] = useState<Period>("month");
  const [stream, setStreamOnly] = useState("");
  const [importer, setImporter] = useState("");
  const setStream = (v: string) => { setStreamOnly(v); setImporter(""); };
  const setCustomer = (v: string) => { setTenant(v); setImporter(""); };
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    brainApi.getCustomers().then((c) => { setCustomers(c); setTenant((t) => t || c[0]?.id || ""); }).catch(() => setFailed(true));
  }, []);
  const [from, to] = rangeFor(period);
  return { customers, tenant, setCustomer, period, setPeriod, stream, setStream, importer, setImporter, from, to, failed };
}

export function BrainFilters({ f, importers, children }: {
  f: ReturnType<typeof useBrainFilters>; importers: { name: string; jobs: number }[]; children?: ReactNode;
}) {
  const known = !f.importer || importers.some((i) => i.name === f.importer);
  return (
    <div className="flex flex-wrap items-end gap-3">
      <PeriodPicker value={f.period} onChange={f.setPeriod} />
      <FilterField label="Customer" width="w-56">
        <FilterSelect value={f.tenant} onChange={(e) => f.setCustomer(e.target.value)}>
          {f.customers.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
        </FilterSelect>
      </FilterField>
      <FilterField label="Shipment type" width="w-44">
        <FilterSelect value={f.stream} onChange={(e) => f.setStream(e.target.value)}>
          <option value="">All types</option>
          {STREAMS.map((s) => <option key={s} value={s}>{s}</option>)}
        </FilterSelect>
      </FilterField>
      <FilterField label="Importer / exporter" width="w-72">
        <FilterSelect value={f.importer} onChange={(e) => f.setImporter(e.target.value)}>
          <option value="">All</option>
          {!known && <option value={f.importer}>{f.importer}</option>}
          {importers.map((i) => <option key={i.name} value={i.name}>{i.name} ({i.jobs})</option>)}
        </FilterSelect>
      </FilterField>
      {children}
    </div>
  );
}

export const pct = (v: number | null | undefined) => (v == null ? "-" : `${v}%`);
export const count = (v: number | null | undefined) => (v == null ? "-" : v.toLocaleString("en-IN"));

function weekLabel(iso: string): string {
  return new Date(`${iso}T00:00:00`).toLocaleDateString("en-GB", { day: "2-digit", month: "short" });
}

/** One percentage per week on a fixed 0-100 scale; each bar carries its number and its job count. */
export function WeekBars({ weeks }: { weeks: { week: string; jobs: number; value: number | null }[] }) {
  if (!weeks.length) return <p className="py-8 text-center text-sm text-slate-500">No job in this period.</p>;
  return (
    <div className="flex items-end gap-4 overflow-x-auto">
      {weeks.map((w) => (
        <div key={w.week} className="flex min-w-16 flex-1 flex-col items-center" title={`Week of ${weekLabel(w.week)}: ${pct(w.value)} of ${w.jobs} jobs`}>
          <span className="text-sm font-semibold tabular-nums text-slate-900">{pct(w.value)}</span>
          <div className="mt-1 flex h-36 w-full items-end justify-center border-b border-slate-200">
            <div className="w-10 rounded-t bg-brand-600" style={{ height: `${w.value ?? 0}%` }} />
          </div>
          <span className="mt-1.5 text-xs text-slate-600">{weekLabel(w.week)}</span>
          <span className="text-xs tabular-nums text-slate-500">{count(w.jobs)} jobs</span>
        </div>
      ))}
    </div>
  );
}

export const EMPTY = <span className="text-slate-500">empty</span>;

/** Out of the percentage, or back in. */
export function ExcludeButton({ on, name, onClick }: { on: boolean; name: string; onClick: () => void }) {
  return <Button variant="secondary" size="sm" onClick={onClick} aria-label={`${on ? "Include" : "Exclude"} ${name}`}>{on ? "Include" : "Exclude"}</Button>;
}
