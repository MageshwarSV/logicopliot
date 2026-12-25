/** Production Support - Cargora Brain for our own team: what is different in the ERP from what Cargora entered. */
import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Brain, CheckCheck, FileCheck2, PencilLine, RefreshCw } from "lucide-react";
import * as brainApi from "../../api/brain";
import type { BrainTeam } from "../../api/brain";
import { Alert, InfoNote } from "../../components/ui/Alert";
import { Button } from "../../components/ui/Button";
import { FilterField, FilterSelect } from "../../components/ui/FilterBar";
import { Tabs } from "../../components/ui/Tabs";
import { BrainSuggestions } from "./BrainSuggestions";
import { BrainFilters, ExcludeButton, WeekBars, count, pct, useBrainFilters } from "./brainUi";
import { EmptyRow, Pager, SectionCard, StatTile, SupportFrame, T, usePaged } from "./supportUi";

const ROW = "border-b border-slate-100";

export function BrainTeamPage() {
  const f = useBrainFilters();
  const [branch, setBranch] = useState("");
  const [sheet, setSheet] = useState("");
  const [tab, setTab] = useState("overview");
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
  // Excluded in a job's own tab: the numbers here follow when this tab is looked at again.
  useEffect(() => {
    window.addEventListener("focus", load);
    return () => window.removeEventListener("focus", load);
  }, [load]);
  useEffect(() => {
    if (!data?.refreshing) return;
    const t = setTimeout(load, 5000);
    return () => clearTimeout(t);
  }, [data, load]);

  const save = async (change: { field: string; erp_own: boolean }) => {
    try { await brainApi.saveSetting({ tenant_id: tenant, ...change }); await load(); }
    catch { setError("Not saved. Please try again."); }
  };
  const exclude = (key: string, on: boolean) => { save({ field: key, erp_own: on }); };
  const compare = async () => {
    try { await brainApi.refreshBrain(); await load(); } catch { setError("Could not start. Please try again."); }
  };

  const v = data?.volume.total, a = data?.after.total;
  const allFields = data?.after.fields ?? [];
  const sheets = [...new Set(allFields.map((x) => x.sheet))].sort();
  const inSheet = allFields.filter((x) => !sheet || x.sheet === sheet);
  const sheetOut = inSheet.length > 0 && inSheet.every((x) => x.excluded);
  const afterFields = usePaged(inSheet, `${sheet}${tenant}${from}${to}${stream}${branch}${importer}`);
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
        {tab === "overview" && <InfoNote>
          The Excel Cargora entered, against the final Excel downloaded from the ERP. Only downloaded jobs are here. It shows what is different, not who
          changed it. Press Exclude on a column the ERP changes by itself, and it is no longer in the %.
        </InfoNote>}
        <div className="flex flex-wrap items-center justify-between gap-3">
          <Tabs value={tab} onChange={setTab} items={[{ key: "overview", label: "Overview" }, { key: "suggestions", label: "Suggestions" }]} />
          <Button variant="secondary" size="sm" onClick={compare} disabled={!data || data.refreshing}>
            <RefreshCw className="mr-1.5 h-4 w-4" />{data?.refreshing ? "Comparing…" : "Compare new files"}
          </Button>
        </div>
        {tab === "suggestions" && <BrainSuggestions data={data} loading={!data && !error} exclude={exclude} />}
        {tab === "overview" && <>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">
          <StatTile tone="slate" icon={<FileCheck2 className="h-5 w-5" />} label="Jobs compared" value={count(a?.jobs)} sub={v && `of ${count(v.jobs)} entered in the ERP`} />
          <StatTile tone="amber" icon={<PencilLine className="h-5 w-5" />} label="Values different" value={pct(a?.changed_pct)} sub={a && `${count(a.changed)} of ${count(a.values)}`} />
          <StatTile tone="violet" icon={<PencilLine className="h-5 w-5" />} label="Fields changed in a usual job" value={a?.topics ?? "-"} />
          <StatTile tone="green" icon={<CheckCheck className="h-5 w-5" />} label="Jobs with no difference" value={count(a?.clean_jobs)} />
        </div>
        <SectionCard padded={false} title="Job by job" extra={<span className="text-xs text-slate-500">Press a job: its changes open in a new tab</span>}>
          <div className={T.wrap}><table className={T.table}>
            <thead className={T.thead}><tr><th className={T.thSno}>S.No</th><th className={T.th}>Job</th><th className={T.th}>Importer / exporter</th><th className={T.th}>Shipment type</th><th className={T.thRight}>Total fields</th><th className={T.thRight}>Modified</th><th className={T.thRight}>Modified %</th></tr></thead>
            <tbody>
              {!jobs.shown.length && <EmptyRow cols={7} loading={!data && !error} text="No compared job here. Its final Excel is not downloaded yet." />}
              {jobs.shown.map((j, i) => (
                <tr key={j.job_id} className={ROW}><td className={T.tdSno}>{(jobs.page - 1) * jobs.size + i + 1}</td>
                  <td className={`${T.td} whitespace-nowrap`}><Link to={`/support/brain/job/${tenant}/${j.job_id}`} target="_blank" rel="noopener" title="Opens the job's changes in a new tab" className={T.link}>{j.erp_job_no}</Link></td>
                  <td className={T.td}>{j.importer}</td><td className={T.td}>{j.stream}</td><td className={T.tdRight}>{j.values}</td>
                  <td className={T.tdRight}>{j.changed}</td><td className={`${T.tdRight} font-semibold`}>{pct(j.changed_pct)}</td></tr>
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
        <SectionCard padded={false} title="Columns that are different" extra={
          <span className="flex flex-wrap items-center gap-2">
            <FilterSelect aria-label="Sheet" value={sheet} onChange={(e) => setSheet(e.target.value)}>
              <option value="">All sheets</option>
              {sheets.map((x) => <option key={x} value={x}>{x}</option>)}
            </FilterSelect>
            {sheet && inSheet.length > 0 && !sheetOut && <Button variant="secondary" size="sm" onClick={() => exclude(`${sheet}|*`, true)}>Exclude the whole sheet</Button>}
          </span>}>
          <div className={T.wrap}><table className={T.table}>
            <thead className={T.thead}><tr><th className={T.thSno}>S.No</th><th className={T.th}>Sheet</th><th className={T.th}>Column</th><th className={T.thRight}>Jobs</th><th className={T.thRight}>Share</th><th className={T.th}>Before (example)</th><th className={T.th}>After</th><th className={T.th}>In the %</th></tr></thead>
            <tbody>
              {!afterFields.shown.length && <EmptyRow cols={8} loading={!data && !error} text="No difference in this period." />}
              {afterFields.shown.map((x, i) => (
                <tr key={x.key} className={`${ROW} ${x.excluded ? "text-slate-500" : ""}`}><td className={T.tdSno}>{(afterFields.page - 1) * afterFields.size + i + 1}</td>
                  <td className={T.td}>{x.sheet}</td><td className={`${T.td} font-medium`}>{x.column}</td><td className={T.tdRight}>{count(x.jobs)}</td><td className={T.tdRight}>{pct(x.pct)}</td>
                  <td className={`${T.td} max-w-56 break-words`}>{x.from || <span className="text-slate-500">empty</span>}</td>
                  <td className={`${T.td} max-w-56 break-words`}>{x.to || <span className="text-slate-500">empty</span>}</td>
                  <td className={T.td}><ExcludeButton on={x.excluded} name={`${x.sheet} ${x.column}`} onClick={() => exclude(x.key, !x.excluded)} /></td></tr>
              ))}
            </tbody></table></div>
          <Pager {...afterFields} />
        </SectionCard>
        </>}
      </div>
    </SupportFrame>
  );
}
