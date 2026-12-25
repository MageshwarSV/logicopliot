/** Production Support - Cargora Brain, the page to show a customer: how much was modified after Cargora's entry, no field names. */
import { useEffect, useState } from "react";
import { Brain, FileCheck2, ListChecks, PencilLine, Percent } from "lucide-react";
import * as brainApi from "../../api/brain";
import type { BrainCustomer } from "../../api/brain";
import { Alert } from "../../components/ui/Alert";
import { BrainFilters, WeekBars, count, pct, useBrainFilters } from "./brainUi";
import { EmptyRow, Pager, SectionCard, StatTile, SupportFrame, T, usePaged } from "./supportUi";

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

  const a = data?.after.total;
  const jobs = usePaged(data?.after.jobs ?? [], data);
  const loading = !data && !error;
  return (
    <SupportFrame title={data ? `Cargora Brain - ${data.customer}` : "Cargora Brain"} icon={<Brain className="h-6 w-6" />}
      subtitle="How much is modified in the ERP after Cargora's entry.">
      <div className="space-y-4">
        <BrainFilters f={f} importers={data?.volume.importers ?? []} />
        {(error || f.failed) && <Alert>Could not load. Please try again.</Alert>}
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">
          <StatTile tone="slate" icon={<FileCheck2 className="h-5 w-5" />} label="Jobs compared" value={count(a?.jobs)}
            sub={data && `of ${count(data.volume.total.jobs)} entered in the ERP`} />
          <StatTile tone="blue" icon={<ListChecks className="h-5 w-5" />} label="Total fields" value={count(a?.values)} />
          <StatTile tone="violet" icon={<PencilLine className="h-5 w-5" />} label="Modified fields" value={count(a?.changed)} />
          <StatTile tone="amber" icon={<Percent className="h-5 w-5" />} label="Modified %" value={pct(a?.changed_pct)} />
        </div>
        <SectionCard title="Modified %, week by week"
          extra={<span className="text-xs text-slate-500">The Excel Cargora entered, against the final Excel from the ERP</span>}>
          <WeekBars weeks={(data?.after.weeks ?? []).map((w) => ({ week: w.week, jobs: w.jobs, value: w.changed_pct }))} />
        </SectionCard>
        <SectionCard padded={false} title="By shipment type">
          <div className={T.wrap}>
            <table className={T.table}>
              <thead className={T.thead}><tr><th className={T.th}>Shipment type</th><th className={T.thRight}>Jobs compared</th><th className={T.thRight}>Total fields</th><th className={T.thRight}>Modified</th><th className={T.thRight}>Modified %</th></tr></thead>
              <tbody>
                {!data?.after.streams.length && <EmptyRow cols={5} loading={loading} text="No compared job in this period." />}
                {data?.after.streams.map((s) => (
                  <tr key={s.stream} className="border-b border-slate-100">
                    <td className={`${T.td} font-medium`}>{s.stream}</td><td className={T.tdRight}>{count(s.jobs)}</td><td className={T.tdRight}>{count(s.values)}</td>
                    <td className={T.tdRight}>{count(s.changed)}</td><td className={`${T.tdRight} font-semibold`}>{pct(s.changed_pct)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </SectionCard>
        <SectionCard padded={false} title="Job by job">
          <div className={T.wrap}>
            <table className={T.table}>
              <thead className={T.thead}><tr><th className={T.thSno}>S.No</th><th className={T.th}>Job</th><th className={T.th}>Importer / exporter</th><th className={T.th}>Shipment type</th><th className={T.thRight}>Total fields</th><th className={T.thRight}>Modified</th><th className={T.thRight}>Modified %</th></tr></thead>
              <tbody>
                {!jobs.shown.length && <EmptyRow cols={7} loading={loading} text="No compared job here. Its final Excel is not downloaded yet." />}
                {jobs.shown.map((j, i) => (
                  <tr key={j.erp_job_no} className="border-b border-slate-100"><td className={T.tdSno}>{(jobs.page - 1) * jobs.size + i + 1}</td>
                    <td className={`${T.td} whitespace-nowrap font-medium`}>{j.erp_job_no}</td><td className={T.td}>{j.importer}</td><td className={T.td}>{j.stream}</td>
                    <td className={T.tdRight}>{j.values}</td><td className={T.tdRight}>{j.changed}</td><td className={`${T.tdRight} font-semibold`}>{pct(j.changed_pct)}</td></tr>
                ))}
              </tbody>
            </table>
          </div>
          <Pager {...jobs} />
        </SectionCard>
      </div>
    </SupportFrame>
  );
}
