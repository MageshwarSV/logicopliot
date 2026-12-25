/** Production Support - Cargora Brain, the page to show a customer: simple numbers, no field names, no job numbers. */
import { useEffect, useState } from "react";
import { Brain, CheckCheck, Clock, FileCheck2, Zap } from "lucide-react";
import * as brainApi from "../../api/brain";
import type { BrainCustomer } from "../../api/brain";
import { Alert } from "../../components/ui/Alert";
import { BrainFilters, WeekBars, count, pct, useBrainFilters } from "./brainUi";
import { EmptyRow, SectionCard, StatTile, SupportFrame, T, mins } from "./supportUi";

export function BrainCustomerPage() {
  const f = useBrainFilters();
  const [data, setData] = useState<BrainCustomer | null>(null);
  const [error, setError] = useState(false);

  useEffect(() => {
    if (!f.tenant) return;
    let live = true;
    setData(null); setError(false);
    brainApi.getCustomer({ tenant_id: f.tenant, date_from: f.from, date_to: f.to, stream: f.stream || undefined })
      .then((d) => live && setData(d)).catch(() => live && setError(true));
    return () => { live = false; };
  }, [f.tenant, f.from, f.to, f.stream]);

  const t = data?.before.total;
  return (
    <SupportFrame title={data ? `Cargora Brain - ${data.customer}` : "Cargora Brain"} icon={<Brain className="h-6 w-6" />}
      subtitle="How Cargora is performing on your shipments.">
      <div className="space-y-4">
        <BrainFilters f={f} />
        {(error || f.failed) && <Alert>Could not load. Please try again.</Alert>}
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">
          <StatTile tone="slate" icon={<FileCheck2 className="h-5 w-5" />} label="Jobs entered in the ERP" value={count(t?.jobs)} />
          <StatTile tone="green" icon={<CheckCheck className="h-5 w-5" />} label="Jobs with no change in Cargora" value={pct(t?.clean_pct)}
            sub={t && `${count(t.clean_jobs)} of ${count(t.jobs)} jobs`} />
          <StatTile tone="violet" icon={<Zap className="h-5 w-5" />} label="Entered by Cargora on its own" value={pct(t?.by_itself_pct)}
            sub={t && `${count(t.by_itself)} of ${count(t.jobs)} jobs`} />
          <StatTile tone="blue" icon={<Clock className="h-5 w-5" />} label="Usual time, job created to ERP" value={mins(t?.minutes)} sub="Half of the jobs are faster" />
        </div>
        <SectionCard title="Jobs with no change in Cargora, week by week">
          <WeekBars weeks={(data?.before.weeks ?? []).map((w) => ({ week: w.week, jobs: w.jobs, value: w.clean_pct }))} />
        </SectionCard>
        <SectionCard padded={false} title="By shipment type">
          <div className={T.wrap}>
            <table className={T.table}>
              <thead className={T.thead}><tr><th className={T.th}>Shipment type</th><th className={T.thRight}>Jobs</th><th className={T.thRight}>No change in Cargora</th><th className={T.thRight}>Entered on its own</th><th className={T.thRight}>Usual time</th></tr></thead>
              <tbody>
                {!data?.before.streams.length && <EmptyRow cols={5} loading={!data && !error} text="No job in this period." />}
                {data?.before.streams.map((s) => (
                  <tr key={s.stream} className="border-b border-slate-100">
                    <td className={`${T.td} font-medium`}>{s.stream}</td><td className={T.tdRight}>{count(s.jobs)}</td>
                    <td className={T.tdRight}>{pct(s.clean_pct)}</td><td className={T.tdRight}>{pct(s.by_itself_pct)}</td>
                    <td className={T.tdRight}>{mins(s.minutes)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </SectionCard>
        {data?.after && data.after.total.jobs > 0 && (
          <SectionCard title="After the ERP entry" extra={<span className="text-xs text-slate-500">{count(data.after.total.jobs)} jobs checked against the final ERP data</span>}>
            <div className="mb-5 grid grid-cols-1 gap-3 sm:grid-cols-2">
              <StatTile tone="green" icon={<CheckCheck className="h-5 w-5" />} label="Values kept as Cargora entered them" value={pct(data.after.total.kept_pct)} />
              <StatTile tone="blue" icon={<FileCheck2 className="h-5 w-5" />} label="Fields changed in a usual job" value={data.after.total.topics ?? "-"} />
            </div>
            <WeekBars weeks={data.after.weeks.map((w) => ({ week: w.week, jobs: w.jobs, value: w.kept_pct }))} />
          </SectionCard>
        )}
      </div>
    </SupportFrame>
  );
}
