/** Production Support - Cargora Brain, the page to show a customer: simple numbers, no field names. */
import { useEffect, useState } from "react";
import { Brain, CheckCheck, Clock, FileCheck2, Zap } from "lucide-react";
import * as brainApi from "../../api/brain";
import type { BrainCustomer } from "../../api/brain";
import { Alert } from "../../components/ui/Alert";
import { BrainFilters, WeekBars, count, pct, useBrainFilters } from "./brainUi";
import { EmptyRow, Pager, SectionCard, StatTile, SupportFrame, T, mins, usePaged } from "./supportUi";

export function BrainCustomerPage() {
  const f = useBrainFilters();
  const [data, setData] = useState<BrainCustomer | null>(null);
  const [error, setError] = useState(false);

  useEffect(() => {
    if (!f.tenant) return;
    let live = true;
    setData(null); setError(false);
    brainApi.getCustomer({ tenant_id: f.tenant, date_from: f.from, date_to: f.to, stream: f.stream || undefined, importer: f.importer || undefined })
      .then((d) => live && setData(d)).catch(() => live && setError(true));
    return () => { live = false; };
  }, [f.tenant, f.from, f.to, f.stream, f.importer]);

  const t = data?.volume.total;
  const a = data?.after?.total.jobs ? data.after : null;
  const jobs = usePaged(a?.jobs ?? [], data);
  return (
    <SupportFrame title={data ? `Cargora Brain - ${data.customer}` : "Cargora Brain"} icon={<Brain className="h-6 w-6" />}
      subtitle="How Cargora is performing on your shipments.">
      <div className="space-y-4">
        <BrainFilters f={f} importers={data?.volume.importers ?? []} />
        {(error || f.failed) && <Alert>Could not load. Please try again.</Alert>}
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">
          <StatTile tone="slate" icon={<FileCheck2 className="h-5 w-5" />} label="Jobs entered in the ERP" value={count(t?.jobs)} />
          {a && <StatTile tone="green" icon={<CheckCheck className="h-5 w-5" />} label="Values kept as Cargora entered them" value={pct(a.total.kept_pct)}
            sub={`${count(a.total.jobs)} jobs checked in the ERP`} />}
          <StatTile tone="violet" icon={<Zap className="h-5 w-5" />} label="Entered by Cargora on its own" value={pct(t?.by_itself_pct)}
            sub={t && `${count(t.by_itself)} of ${count(t.jobs)} jobs`} />
          <StatTile tone="blue" icon={<Clock className="h-5 w-5" />} label="Usual time, job created to ERP" value={mins(t?.minutes)} sub="Half of the jobs are faster" />
        </div>
        {a && (
          <SectionCard title="Values kept as Cargora entered them, week by week"
            extra={<span className="text-xs text-slate-500">The Excel Cargora entered, against the final Excel from the ERP</span>}>
            <WeekBars weeks={a.weeks.map((w) => ({ week: w.week, jobs: w.jobs, value: w.kept_pct }))} />
          </SectionCard>
        )}
        <SectionCard padded={false} title="By shipment type">
          <div className={T.wrap}>
            <table className={T.table}>
              <thead className={T.thead}><tr><th className={T.th}>Shipment type</th><th className={T.thRight}>Jobs</th><th className={T.thRight}>Entered on its own</th><th className={T.thRight}>Usual time</th>
                {a && <><th className={T.thRight}>Jobs checked</th><th className={T.thRight}>Values kept</th></>}</tr></thead>
              <tbody>
                {!data?.volume.streams.length && <EmptyRow cols={a ? 6 : 4} loading={!data && !error} text="No job in this period." />}
                {data?.volume.streams.map((s) => {
                  const k = a?.streams.find((x) => x.stream === s.stream);
                  return (
                    <tr key={s.stream} className="border-b border-slate-100">
                      <td className={`${T.td} font-medium`}>{s.stream}</td><td className={T.tdRight}>{count(s.jobs)}</td>
                      <td className={T.tdRight}>{pct(s.by_itself_pct)}</td><td className={T.tdRight}>{mins(s.minutes)}</td>
                      {a && <><td className={T.tdRight}>{count(k?.jobs ?? 0)}</td><td className={T.tdRight}>{pct(k?.kept_pct)}</td></>}
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </SectionCard>
        {a && (
          <SectionCard padded={false} title="Job by job">
            <div className={T.wrap}>
              <table className={T.table}>
                <thead className={T.thead}><tr><th className={T.thSno}>S.No</th><th className={T.th}>Job</th><th className={T.th}>Importer / exporter</th><th className={T.thRight}>Total fields</th><th className={T.thRight}>Modified</th><th className={T.thRight}>Modified %</th></tr></thead>
                <tbody>
                  {jobs.shown.map((j, i) => (
                    <tr key={j.erp_job_no} className="border-b border-slate-100"><td className={T.tdSno}>{(jobs.page - 1) * jobs.size + i + 1}</td>
                      <td className={`${T.td} whitespace-nowrap font-medium`}>{j.erp_job_no}</td><td className={T.td}>{j.importer}</td>
                      <td className={T.tdRight}>{j.values}</td><td className={T.tdRight}>{j.changed}</td><td className={T.tdRight}>{pct(j.changed_pct)}</td></tr>
                  ))}
                </tbody>
              </table>
            </div>
            <Pager {...jobs} />
          </SectionCard>
        )}
      </div>
    </SupportFrame>
  );
}
