/** Production Support - Cargora Brain for our own team: what is different in the ERP from what Cargora entered. */
import { Fragment, useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Brain, CheckCheck, FileCheck2, PencilLine, RefreshCw } from "lucide-react";
import * as brainApi from "../../api/brain";
import type { BrainAfterJob, BrainJobChange, BrainTeam } from "../../api/brain";
import { Alert, InfoNote } from "../../components/ui/Alert";
import { Button } from "../../components/ui/Button";
import { FilterField, FilterSelect } from "../../components/ui/FilterBar";
import { Toggle } from "../../components/ui/Toggle";
import { BrainFilters, WeekBars, count, pct, useBrainFilters } from "./brainUi";
import { EmptyRow, Pager, SectionCard, StatTile, SupportFrame, T, usePaged } from "./supportUi";

const ROW = "border-b border-slate-100";

/** One job's modified fields: what Cargora entered, what the ERP has now. */
function JobChanges({ tenant, job }: { tenant: string; job: BrainAfterJob }) {
  const [rows, setRows] = useState<BrainJobChange[] | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => { brainApi.getJob(tenant, job.job_id).then(setRows).catch(() => setFailed(true)); }, [tenant, job.job_id]);
  if (failed) return <Alert>Could not load this job.</Alert>;
  if (!rows) return <p className="text-sm text-slate-500">Loading…</p>;
  return (
    <div className="space-y-3">
      <Link to={`/jobs/${job.job_id}`} className={T.link}>Open the job</Link>
      <table className="w-full text-sm">
        <thead className="text-left text-xs text-slate-500"><tr><th className="py-1.5 pr-4">Field</th><th className="py-1.5 pr-4 text-right">Modified</th><th className="py-1.5 pr-4">Cargora entered</th><th className="py-1.5">In the ERP now</th></tr></thead>
        <tbody>
          {rows.filter((x) => !x.erp_own).map((x) => (
            <tr key={x.field} className="border-t border-slate-200 align-top"><td className="py-1.5 pr-4 font-medium">{x.field}</td><td className="py-1.5 pr-4 text-right tabular-nums">{x.values} of {x.of}</td>
              <td className="max-w-72 break-words py-1.5 pr-4">{x.from || <span className="text-slate-500">empty</span>}</td>
              <td className="max-w-72 break-words py-1.5">{x.to || <span className="text-slate-500">empty</span>}</td></tr>
          ))}
        </tbody>
      </table>
      {(job.lines_added > 0 || job.lines_removed > 0) && <p className="text-xs text-slate-600">Lines added in the ERP: {job.lines_added}, removed: {job.lines_removed}. Not in the count above.</p>}
    </div>
  );
}

export function BrainTeamPage() {
  const f = useBrainFilters();
  const [branch, setBranch] = useState("");
  const [open, setOpen] = useState("");
  const [data, setData] = useState<BrainTeam | null>(null);
  const [error, setError] = useState("");
  const { tenant, from, to, stream, importer } = f;

  const load = useCallback(async () => {
    if (!tenant) return;
    try {
      setData(await brainApi.getTeam({ tenant_id: tenant, date_from: from, date_to: to, stream: stream || undefined, branch: branch || undefined, importer: importer || undefined }));
      setError("");
    } catch { setError("Could not load. Please try again."); }
  }, [tenant, from, to, stream, branch, importer]);
  useEffect(() => { setData(null); load(); }, [load]);
  useEffect(() => { setBranch(""); }, [tenant]);
  useEffect(() => {
    if (!data?.refreshing) return;
    const t = setTimeout(load, 5000);
    return () => clearTimeout(t);
  }, [data, load]);

  const save = async (change: { field?: string; erp_own?: boolean; show_erp?: boolean }) => {
    try { await brainApi.saveSetting({ tenant_id: tenant, ...change }); await load(); }
    catch { setError("Not saved. Please try again."); }
  };
  const compare = async () => {
    try { await brainApi.refreshBrain(); await load(); } catch { setError("Could not start. Please try again."); }
  };

  const v = data?.volume.total, a = data?.after.total;
  const afterFields = usePaged(data?.after.fields ?? [], `${tenant}${from}${to}${stream}${branch}${importer}`);
  const jobs = usePaged(data?.after.jobs ?? [], `${tenant}${from}${to}${stream}${branch}${importer}`);
  return (
    <SupportFrame title="Cargora Brain - Team" icon={<Brain className="h-6 w-6" />}
      subtitle="What is changed in the ERP after Cargora's entry. For our team only.">
      <div className="space-y-4">
        <BrainFilters f={f} importers={data?.volume.importers ?? []}>
          <FilterField label="Branch" width="w-32">
            <FilterSelect value={branch} onChange={(e) => setBranch(e.target.value)}>
              <option value="">All</option>
              {(data?.branches ?? (branch ? [branch] : [])).map((x) => <option key={x} value={x}>{x}</option>)}
            </FilterSelect>
          </FilterField>
        </BrainFilters>
        {(error || f.failed) && <Alert>{error || "Could not load. Please try again."}</Alert>}
        <InfoNote>
          The Excel Cargora entered, against the final Excel downloaded from the ERP. Only downloaded jobs are here. It shows what is different, not who
          changed it. Switch on "ERP fills it" for a field the ERP fills by itself, and it is no longer counted.
        </InfoNote>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <span className="inline-flex items-center gap-3 text-sm text-slate-700">
            <Toggle checked={!!data?.show_erp} disabled={!data} label="Show these numbers on the customer page" onChange={() => save({ show_erp: !data?.show_erp })} />
            Show these numbers on the customer page
          </span>
          <Button variant="secondary" size="sm" onClick={compare} disabled={!data || data.refreshing}>
            <RefreshCw className="mr-1.5 h-4 w-4" />{data?.refreshing ? "Comparing…" : "Compare new files"}
          </Button>
        </div>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">
          <StatTile tone="slate" icon={<FileCheck2 className="h-5 w-5" />} label="Jobs compared" value={count(a?.jobs)} sub={v && `of ${count(v.jobs)} entered in the ERP`} />
          <StatTile tone="amber" icon={<PencilLine className="h-5 w-5" />} label="Values different" value={pct(a?.changed_pct)} sub={a && `${count(a.changed)} of ${count(a.values)}`} />
          <StatTile tone="violet" icon={<PencilLine className="h-5 w-5" />} label="Fields changed in a usual job" value={a?.topics ?? "-"} />
          <StatTile tone="green" icon={<CheckCheck className="h-5 w-5" />} label="Jobs with no difference" value={count(a?.clean_jobs)} />
        </div>
        <SectionCard padded={false} title="Job by job" extra={<span className="text-xs text-slate-500">Press a job to see what was modified</span>}>
          <div className={T.wrap}><table className={T.table}>
            <thead className={T.thead}><tr><th className={T.thSno}>S.No</th><th className={T.th}>Job</th><th className={T.th}>Importer / exporter</th><th className={T.th}>Shipment type</th><th className={T.thRight}>Total fields</th><th className={T.thRight}>Modified</th><th className={T.thRight}>Modified %</th></tr></thead>
            <tbody>
              {!jobs.shown.length && <EmptyRow cols={7} loading={!data && !error} text="No compared job here. Its final Excel is not downloaded yet." />}
              {jobs.shown.map((j, i) => (
                <Fragment key={j.job_id}>
                  <tr className={ROW}><td className={T.tdSno}>{(jobs.page - 1) * jobs.size + i + 1}</td>
                    <td className={`${T.td} whitespace-nowrap`}><button type="button" className={T.link} aria-expanded={open === j.job_id}
                      onClick={() => setOpen(open === j.job_id ? "" : j.job_id)}>{j.erp_job_no}</button></td>
                    <td className={T.td}>{j.importer}</td><td className={T.td}>{j.stream}</td><td className={T.tdRight}>{j.values}</td>
                    <td className={T.tdRight}>{j.changed}</td><td className={`${T.tdRight} font-semibold`}>{pct(j.changed_pct)}</td></tr>
                  {open === j.job_id && <tr className={ROW}><td colSpan={7} className="bg-slate-50 px-6 py-4"><JobChanges tenant={tenant} job={j} /></td></tr>}
                </Fragment>
              ))}
            </tbody></table></div>
          <Pager {...jobs} />
        </SectionCard>
        <SectionCard title="Values kept as Cargora entered them, week by week">
          <WeekBars weeks={(data?.after.weeks ?? []).map((w) => ({ week: w.week, jobs: w.jobs, value: w.kept_pct }))} />
        </SectionCard>
        <SectionCard padded={false} title="By branch and shipment type">
          <div className={T.wrap}><table className={T.table}>
            <thead className={T.thead}><tr><th className={T.th}>Branch</th><th className={T.th}>Shipment type</th><th className={T.thRight}>Jobs</th><th className={T.thRight}>Values different</th><th className={T.thRight}>Fields per job</th></tr></thead>
            <tbody>
              {!data?.after.groups.length && <EmptyRow cols={5} loading={!data && !error} text="No compared job in this period." />}
              {data?.after.groups.map((g) => (
                <tr key={`${g.branch}${g.stream}`} className={ROW}><td className={`${T.td} font-medium`}>{g.branch}</td><td className={T.td}>{g.stream}</td>
                  <td className={T.tdRight}>{count(g.jobs)}</td><td className={T.tdRight}>{pct(g.changed_pct)}</td><td className={T.tdRight}>{g.topics ?? "-"}</td></tr>
              ))}
            </tbody></table></div>
        </SectionCard>
        <SectionCard padded={false} title="Fields that are different">
          <div className={T.wrap}><table className={T.table}>
            <thead className={T.thead}><tr><th className={T.thSno}>S.No</th><th className={T.th}>Field</th><th className={T.thRight}>Jobs</th><th className={T.thRight}>Share</th><th className={T.th}>Cargora sent (example)</th><th className={T.th}>In the ERP now</th><th className={T.th}>ERP fills it</th></tr></thead>
            <tbody>
              {!afterFields.shown.length && <EmptyRow cols={7} loading={!data && !error} text="No difference in this period." />}
              {afterFields.shown.map((x, i) => (
                <tr key={x.field} className={`${ROW} ${x.erp_own ? "text-slate-500" : ""}`}><td className={T.tdSno}>{(afterFields.page - 1) * afterFields.size + i + 1}</td>
                  <td className={`${T.td} font-medium`}>{x.field}</td><td className={T.tdRight}>{count(x.jobs)}</td><td className={T.tdRight}>{pct(x.pct)}</td>
                  <td className={`${T.td} max-w-56 break-words`}>{x.from || <span className="text-slate-500">empty</span>}</td>
                  <td className={`${T.td} max-w-56 break-words`}>{x.to || <span className="text-slate-500">empty</span>}</td>
                  <td className={T.td}><Toggle checked={x.erp_own} label={`The ERP fills ${x.field} by itself`} onChange={() => save({ field: x.field, erp_own: !x.erp_own })} /></td></tr>
              ))}
            </tbody></table></div>
          <Pager {...afterFields} />
        </SectionCard>
      </div>
    </SupportFrame>
  );
}
