/** Production Support - Cargora Brain for our own team: what people still change, before and after the ERP entry. */
import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Brain, CheckCheck, FileCheck2, PencilLine, RefreshCw, Zap } from "lucide-react";
import * as brainApi from "../../api/brain";
import type { BrainTeam } from "../../api/brain";
import { Alert, InfoNote } from "../../components/ui/Alert";
import { Button } from "../../components/ui/Button";
import { FilterField, FilterSelect } from "../../components/ui/FilterBar";
import { Tabs } from "../../components/ui/Tabs";
import { Toggle } from "../../components/ui/Toggle";
import { BrainFilters, WeekBars, count, pct, useBrainFilters } from "./brainUi";
import { EmptyRow, Pager, SectionCard, StatTile, SupportFrame, T, mins, usePaged } from "./supportUi";

const ROW = "border-b border-slate-100";

export function BrainTeamPage() {
  const f = useBrainFilters();
  const [branch, setBranch] = useState("");
  const [tab, setTab] = useState("before");
  const [data, setData] = useState<BrainTeam | null>(null);
  const [error, setError] = useState("");
  const { tenant, from, to, stream } = f;

  const load = useCallback(async () => {
    if (!tenant) return;
    try {
      setData(await brainApi.getTeam({ tenant_id: tenant, date_from: from, date_to: to, stream: stream || undefined, branch: branch || undefined }));
      setError("");
    } catch { setError("Could not load. Please try again."); }
  }, [tenant, from, to, stream, branch]);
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

  const b = data?.before.total, a = data?.after.total;
  const beforeFields = usePaged(data?.before.fields ?? [], data);
  const afterFields = usePaged(data?.after.fields ?? [], `${tenant}${from}${to}${stream}${branch}`);
  const jobs = usePaged(data?.after.jobs ?? [], `${tenant}${from}${to}${stream}${branch}`);
  return (
    <SupportFrame title="Cargora Brain - Team" icon={<Brain className="h-6 w-6" />}
      subtitle="What people still change after Cargora. For our team only.">
      <div className="space-y-4">
        <BrainFilters f={f}>
          <FilterField label="Branch" width="w-32">
            <FilterSelect value={branch} onChange={(e) => setBranch(e.target.value)}>
              <option value="">All</option>
              {(data?.branches ?? (branch ? [branch] : [])).map((x) => <option key={x} value={x}>{x}</option>)}
            </FilterSelect>
          </FilterField>
        </BrainFilters>
        {(error || f.failed) && <Alert>{error || "Could not load. Please try again."}</Alert>}
        <Tabs value={tab} onChange={setTab} items={[{ key: "before", label: "Before the ERP entry" }, { key: "after", label: "After the ERP entry" }]} />

        {tab === "before" && (
          <>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">
              <StatTile tone="slate" icon={<FileCheck2 className="h-5 w-5" />} label="Jobs entered in the ERP" value={count(b?.jobs)} sub={b && `Usual time ${mins(b.minutes)}`} />
              <StatTile tone="green" icon={<CheckCheck className="h-5 w-5" />} label="Jobs with no change" value={pct(b?.clean_pct)} sub={b && `${count(b.clean_jobs)} jobs`} />
              <StatTile tone="amber" icon={<PencilLine className="h-5 w-5" />} label="Values typed by a person" value={count(b?.changed)} sub={b && `of ${count(b.values)} values`} />
              <StatTile tone="violet" icon={<Zap className="h-5 w-5" />} label="Entered on its own" value={pct(b?.by_itself_pct)} sub={b && `${count(b.by_itself)} jobs`} />
            </div>
            <SectionCard title="Jobs with no change, week by week">
              <WeekBars weeks={(data?.before.weeks ?? []).map((w) => ({ week: w.week, jobs: w.jobs, value: w.clean_pct }))} />
            </SectionCard>
            <SectionCard padded={false} title="By shipment type">
              <div className={T.wrap}><table className={T.table}>
                <thead className={T.thead}><tr><th className={T.th}>Shipment type</th><th className={T.thRight}>Jobs</th><th className={T.thRight}>No change</th><th className={T.thRight}>Values typed</th><th className={T.thRight}>On its own</th><th className={T.thRight}>Usual time</th></tr></thead>
                <tbody>
                  {!data?.before.streams.length && <EmptyRow cols={6} loading={!data && !error} text="No job in this period." />}
                  {data?.before.streams.map((s) => (
                    <tr key={s.stream} className={ROW}><td className={`${T.td} font-medium`}>{s.stream}</td><td className={T.tdRight}>{count(s.jobs)}</td>
                      <td className={T.tdRight}>{pct(s.clean_pct)}</td><td className={T.tdRight}>{count(s.changed)}</td>
                      <td className={T.tdRight}>{pct(s.by_itself_pct)}</td><td className={T.tdRight}>{mins(s.minutes)}</td></tr>
                  ))}
                </tbody></table></div>
            </SectionCard>
            <SectionCard padded={false} title="Fields people type most">
              <div className={T.wrap}><table className={T.table}>
                <thead className={T.thead}><tr><th className={T.thSno}>S.No</th><th className={T.th}>Field</th><th className={T.thRight}>Jobs</th><th className={T.thRight}>Share of jobs</th><th className={T.thRight}>Values</th></tr></thead>
                <tbody>
                  {!beforeFields.shown.length && <EmptyRow cols={5} loading={!data && !error} text="Nothing was typed in this period." />}
                  {beforeFields.shown.map((x, i) => (
                    <tr key={x.field} className={ROW}><td className={T.tdSno}>{(beforeFields.page - 1) * beforeFields.size + i + 1}</td><td className={`${T.td} font-medium`}>{x.field}</td>
                      <td className={T.tdRight}>{count(x.jobs)}</td><td className={T.tdRight}>{pct(x.pct)}</td><td className={T.tdRight}>{count(x.values)}</td></tr>
                  ))}
                </tbody></table></div>
              <Pager {...beforeFields} />
            </SectionCard>
          </>
        )}

        {tab === "after" && (
          <>
            <InfoNote>
              Only jobs whose final file was downloaded from the ERP are here. The comparison shows what is different, not who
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
              <StatTile tone="slate" icon={<FileCheck2 className="h-5 w-5" />} label="Jobs compared" value={count(a?.jobs)} />
              <StatTile tone="amber" icon={<PencilLine className="h-5 w-5" />} label="Values different" value={pct(a?.changed_pct)} sub={a && `${count(a.changed)} of ${count(a.values)}`} />
              <StatTile tone="violet" icon={<PencilLine className="h-5 w-5" />} label="Fields changed in a usual job" value={a?.topics ?? "-"} />
              <StatTile tone="green" icon={<CheckCheck className="h-5 w-5" />} label="Jobs with no difference" value={count(a?.clean_jobs)} />
            </div>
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
            <SectionCard padded={false} title="Jobs with the most changes">
              <div className={T.wrap}><table className={T.table}>
                <thead className={T.thead}><tr><th className={T.th}>Job</th><th className={T.th}>Importer</th><th className={T.th}>Shipment type</th><th className={T.thRight}>Fields</th><th className={T.thRight}>Values</th><th className={T.thRight}>Lines added / removed</th></tr></thead>
                <tbody>
                  {!jobs.shown.length && <EmptyRow cols={6} loading={!data && !error} text="No compared job in this period." />}
                  {jobs.shown.map((j) => (
                    <tr key={j.job_id} className={ROW}><td className={`${T.td} whitespace-nowrap`}><Link to={`/jobs/${j.job_id}`} className={T.link}>{j.erp_job_no}</Link></td>
                      <td className={T.td}>{j.importer}</td><td className={T.td}>{j.stream}</td><td className={T.tdRight}>{j.topics}</td>
                      <td className={T.tdRight}>{j.changed} of {j.values}</td><td className={T.tdRight}>{j.lines_added} / {j.lines_removed}</td></tr>
                  ))}
                </tbody></table></div>
              <Pager {...jobs} />
            </SectionCard>
          </>
        )}
      </div>
    </SupportFrame>
  );
}
