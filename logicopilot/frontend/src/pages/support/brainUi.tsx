/** Shared by the Cargora Brain pages: the filter row, the headline number, the weekly bars and the job list. */
import { useEffect, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { ArrowDown, ArrowUp, Search } from "lucide-react";
import * as brainApi from "../../api/brain";
import type { BrainAfter, BrainAfterJob, BrainBefore } from "../../api/brain";
import { Button } from "../../components/ui/Button";
import { FilterField, FilterSelect } from "../../components/ui/FilterBar";
import { HelpDot } from "../../components/ui/HelpDot";
import { SearchSelect } from "../../components/ui/SearchSelect";
import { DATE_PRESETS, presetRange } from "../../utils/dateRanges";
import { Badge, EmptyRow, Pager, SectionCard, T, usePaged } from "./supportUi";

export const pct = (v: number | null | undefined) => (v == null ? "-" : `${v}%`);
export const count = (v: number | null | undefined) => (v == null ? "-" : v.toLocaleString("en-IN"));
export const EMPTY = <span className="text-slate-500">empty</span>;
const STREAMS = ["Air Import", "Sea Import", "Air Export", "Sea Export"];
const DATE = "rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-900 outline-none focus:border-brand-500";

// ---------------------------------------------------------------- filters

interface Kept { tenant: string; preset: string; from: string; to: string; stream: string; importer: string }
const KEY = "cargora-brain-filters";

/** The last choice in this browser tab, so Team and Customer open on the same customer, period and importer. */
function start(): Kept {
  let kept: Partial<Kept> = {};
  try { kept = JSON.parse(sessionStorage.getItem(KEY) ?? "{}") ?? {}; } catch { /* nothing kept */ }
  const preset = DATE_PRESETS.some(([k]) => k === kept.preset) && (kept.preset !== "custom" || (kept.from && kept.to)) ? kept.preset! : "this_month";
  const [from, to] = presetRange(preset) ?? [kept.from!, kept.to!];
  return { tenant: kept.tenant ?? "", preset, from, to, stream: kept.stream ?? "", importer: kept.importer ?? "" };
}

export function useBrainFilters() {
  const [customers, setCustomers] = useState<{ id: string; name: string }[]>([]);
  const [failed, setFailed] = useState(false);
  const [kept, setKept] = useState(start);
  const set = (change: Partial<Kept>) => setKept((k) => ({ ...k, ...change }));
  useEffect(() => {
    try { sessionStorage.setItem(KEY, JSON.stringify(kept)); } catch { /* private window */ }
  }, [kept]);
  useEffect(() => {
    brainApi.getCustomers().then((c) => {
      setCustomers(c);
      setKept((k) => (c.some((x) => x.id === k.tenant) ? k : { ...k, tenant: c[0]?.id ?? "", importer: "" }));
    }).catch(() => setFailed(true));
  }, []);
  // Nothing is asked for before the customer list is here: a kept customer may be gone.
  return { ...kept, tenant: customers.length ? kept.tenant : "", customers, failed, set };
}

export function BrainFilters({ f, importers, children }: {
  f: ReturnType<typeof useBrainFilters>; importers: { name: string; jobs: number }[]; children?: ReactNode;
}) {
  const day = (from: string, to: string) => { if (from && to) f.set({ from: from <= to ? from : to, to: from <= to ? to : from }); };
  return (
    <div className="flex flex-wrap items-end gap-3 rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
      <FilterField label="Period" width="w-36">
        <FilterSelect value={f.preset} onChange={(e) => {
          const r = presetRange(e.target.value);
          f.set(r ? { preset: e.target.value, from: r[0], to: r[1] } : { preset: "custom" });
        }}>
          {DATE_PRESETS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
        </FilterSelect>
      </FilterField>
      {f.preset === "custom" && (
        <div className="flex items-center gap-2">
          <input type="date" aria-label="From" value={f.from} className={DATE} onChange={(e) => day(e.target.value, f.to)} />
          <span className="text-sm text-slate-600">to</span>
          <input type="date" aria-label="To" value={f.to} className={DATE} onChange={(e) => day(f.from, e.target.value)} />
        </div>
      )}
      <FilterField label="Customer" width="w-52">
        <FilterSelect value={f.tenant} onChange={(e) => f.set({ tenant: e.target.value, importer: "" })}>
          {f.customers.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
        </FilterSelect>
      </FilterField>
      {children}
      <FilterField label="Shipment type" width="w-36">
        <FilterSelect value={f.stream} onChange={(e) => f.set({ stream: e.target.value, importer: "" })}>
          <option value="">All types</option>
          {STREAMS.map((s) => <option key={s} value={s}>{s}</option>)}
        </FilterSelect>
      </FilterField>
      <div className="min-w-64 max-w-md flex-1">
        <SearchSelect compact label="Importer / exporter" value={f.importer} onChange={(v) => f.set({ importer: v })} placeholder="All - type to search" emptyText="No importer with this name"
          options={importers.map((i) => ({ value: i.name, label: i.name, hint: `${i.jobs} job${i.jobs === 1 ? "" : "s"}` }))} />
      </div>
    </div>
  );
}

// ---------------------------------------------------------------- the headline

const dayMonth = (iso: string) => new Date(`${iso}T00:00:00`).toLocaleDateString("en-GB", { day: "2-digit", month: "short" });

/** Up or down against the period before. Both sides carry their job count: only downloaded jobs are compared. */
function Move({ now, before }: { now: number | null | undefined; before: BrainBefore | undefined }) {
  if (now == null || before?.kept_pct == null) return null;
  const by = Math.round((now - before.kept_pct) * 10) / 10;
  const Arrow = by >= 0 ? ArrowUp : ArrowDown;
  return (
    <span className="inline-flex flex-wrap items-center gap-2 text-sm text-slate-600">
      <Badge tone={by > 0 ? "green" : by < 0 ? "red" : "slate"} dot={false}>
        {by !== 0 && <Arrow className="h-3.5 w-3.5" aria-hidden />}{by === 0 ? "Same" : `${by > 0 ? "Up" : "Down"} ${Math.abs(by)} points`}
      </Badge>
      {before.kept_pct}% in {dayMonth(before.from)} - {dayMonth(before.to)} ({count(before.jobs)} jobs)
    </span>
  );
}

export function BrainScore({ total, before, entered }: { total: BrainAfter | undefined; before: BrainBefore | undefined; entered: number | undefined }) {
  const facts: [string, ReactNode][] = [
    ["Jobs compared", <>{count(total?.jobs)} <span className="text-sm font-normal text-slate-500">of {count(entered)}</span></>],
    ["Total fields", count(total?.values)], ["Modified fields", count(total?.changed)],
  ];
  return (
    <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
      <div className="flex flex-wrap items-end justify-between gap-x-10 gap-y-4">
        <div>
          <p className="flex items-center gap-2 text-sm font-medium text-slate-600">
            Correct
            <HelpDot title="Correct %" how={[]} what="The Excel Cargora entered, against the final Excel downloaded from the ERP: the share of fields that stayed as Cargora entered them. Only jobs whose final Excel is downloaded are counted. It shows what is different, not who changed it." />
          </p>
          <div className="mt-1 flex flex-wrap items-end gap-x-4 gap-y-2">
            <span className="text-4xl font-bold leading-none tabular-nums text-ink">{pct(total?.kept_pct)}</span>
            <Move now={total?.kept_pct} before={before} />
          </div>
        </div>
        <dl className="flex flex-wrap gap-x-10 gap-y-3">
          {facts.map(([label, value]) => (
            <div key={label}><dt className="text-xs text-slate-500">{label}</dt><dd className="mt-0.5 text-lg font-semibold tabular-nums text-slate-900">{value}</dd></div>
          ))}
        </dl>
      </div>
      <div className="mt-4 h-2.5 overflow-hidden rounded-full bg-slate-100" role="progressbar" aria-label="Correct, towards 100%" aria-valuemin={0} aria-valuemax={100} aria-valuenow={total?.kept_pct ?? 0}>
        <div className="h-full rounded-full bg-brand-600" style={{ width: `${total?.kept_pct ?? 0}%` }} />
      </div>
      <p className="mt-1.5 text-right text-xs text-slate-500">Goal 100%</p>
    </section>
  );
}

/** Green from 90, amber from 70, red below. */
export function CorrectBadge({ value }: { value: number | null }) {
  if (value == null) return <>-</>;
  return <Badge tone={value >= 90 ? "green" : value >= 70 ? "amber" : "red"}>{value}%</Badge>;
}

// ---------------------------------------------------------------- weekly bars, tables

/** One percentage per week on a fixed 0-100 scale; each bar carries its number and its job count. */
export function WeekBars({ weeks }: { weeks: { week: string; jobs: number; value: number | null }[] }) {
  if (!weeks.length) return <p className="py-8 text-center text-sm text-slate-500">No compared job in this period.</p>;
  return (
    <div className="flex items-end gap-4 overflow-x-auto">
      {weeks.map((w) => (
        <div key={w.week} className="flex min-w-16 flex-1 flex-col items-center" title={`Week of ${dayMonth(w.week)}: ${pct(w.value)}, ${w.jobs} jobs`}>
          <span className="text-sm font-semibold tabular-nums text-slate-900">{pct(w.value)}</span>
          <div className="mt-1 flex h-36 w-full items-end justify-center border-b border-slate-200">
            <div className="w-10 rounded-t bg-brand-600" style={{ height: `${w.value ?? 0}%` }} />
          </div>
          <span className="mt-1.5 text-xs text-slate-600">{dayMonth(w.week)}</span>
          <span className="text-xs tabular-nums text-slate-500">{count(w.jobs)} jobs</span>
        </div>
      ))}
    </div>
  );
}

export function ShareTable({ title, rows, branch = false, loading }: {
  title: string; rows: (BrainAfter & { stream: string; branch?: string })[]; branch?: boolean; loading: boolean;
}) {
  return (
    <SectionCard padded={false} title={title}>
      <div className={T.wrap}><table className={T.table}>
        <thead className={T.thead}><tr>{branch && <th className={T.th}>Branch</th>}<th className={T.th}>Shipment type</th><th className={T.thRight}>Jobs</th><th className={T.thRight}>Total fields</th><th className={T.thRight}>Modified</th><th className={T.thRight}>Correct</th></tr></thead>
        <tbody>
          {!rows.length && <EmptyRow cols={branch ? 6 : 5} loading={loading} text="No compared job in this period." />}
          {rows.map((g) => (
            <tr key={`${g.branch}${g.stream}`} className="border-b border-slate-100">{branch && <td className={`${T.td} font-medium`}>{g.branch}</td>}<td className={T.td}>{g.stream}</td>
              <td className={T.tdRight}>{count(g.jobs)}</td><td className={T.tdRight}>{count(g.values)}</td><td className={T.tdRight}>{count(g.changed)}</td>
              <td className={T.tdRight}><CorrectBadge value={g.kept_pct} /></td></tr>
          ))}
        </tbody></table></div>
    </SectionCard>
  );
}

type JobRow = Pick<BrainAfterJob, "erp_job_no" | "importer" | "stream" | "values" | "changed" | "kept_pct"> & { job_id?: string };

/** The compared jobs, the lowest first. tenant = the job number opens its changes in a new tab (our team only). */
export function BrainJobs({ rows, loading, tenant }: { rows: JobRow[]; loading: boolean; tenant?: string }) {
  const [q, setQ] = useState("");
  const words = q.toLowerCase().split(/\s+/).filter(Boolean);
  const found = rows.filter((j) => { const text = `${j.erp_job_no} ${j.importer}`.toLowerCase(); return words.every((w) => text.includes(w)); });
  const jobs = usePaged(found, q);
  return (
    <SectionCard padded={false} title="Jobs, the lowest first" extra={
      <span className="relative block w-64 max-w-full">
        <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
        <input aria-label="Search a job" placeholder="Job number or importer" value={q} onChange={(e) => setQ(e.target.value)} className={`${DATE} w-full pl-9`} />
      </span>}>
      <div className={T.wrap}><table className={T.table}>
        <thead className={T.thead}><tr><th className={T.thSno}>S.No</th><th className={T.th}>Job</th><th className={T.th}>Importer / exporter</th><th className={T.th}>Shipment type</th><th className={T.thRight}>Total fields</th><th className={T.thRight}>Modified</th><th className={T.thRight}>Correct</th></tr></thead>
        <tbody>
          {!jobs.shown.length && <EmptyRow cols={7} loading={loading} text={q ? "No job with this number or importer." : "No compared job here. Its final Excel is not downloaded yet."} />}
          {jobs.shown.map((j, i) => (
            <tr key={j.erp_job_no} className="border-b border-slate-100"><td className={T.tdSno}>{(jobs.page - 1) * jobs.size + i + 1}</td>
              <td className={`${T.td} whitespace-nowrap font-medium`}>{tenant && j.job_id
                ? <Link to={`/support/brain/job/${tenant}/${j.job_id}`} target="_blank" rel="noopener" title="Opens the job's changes in a new tab" className={T.link}>{j.erp_job_no}</Link>
                : j.erp_job_no}</td>
              <td className={T.td}>{j.importer}</td><td className={T.td}>{j.stream}</td><td className={T.tdRight}>{count(j.values)}</td>
              <td className={T.tdRight}>{count(j.changed)}</td><td className={T.tdRight}><CorrectBadge value={j.kept_pct} /></td></tr>
          ))}
        </tbody></table></div>
      <Pager {...jobs} />
    </SectionCard>
  );
}

/** Out of the percentage, or back in. */
export function ExcludeButton({ on, name, onClick }: { on: boolean; name: string; onClick: () => void }) {
  return <Button variant="secondary" size="sm" onClick={onClick} aria-label={`${on ? "Include" : "Exclude"} ${name}`}>{on ? "Include" : "Exclude"}</Button>;
}
