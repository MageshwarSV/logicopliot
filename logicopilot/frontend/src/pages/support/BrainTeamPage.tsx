/** Production Support - Cargora Brain for our own team: what is different in the ERP from what Cargora entered. */
import { useCallback, useEffect, useState } from "react";
import { Brain, RefreshCw } from "lucide-react";
import * as brainApi from "../../api/brain";
import type { BrainTeam } from "../../api/brain";
import { Alert } from "../../components/ui/Alert";
import { Button } from "../../components/ui/Button";
import { FilterField, FilterSelect } from "../../components/ui/FilterBar";
import { Tabs } from "../../components/ui/Tabs";
import { BrainNightly } from "./BrainNightly";
import { BrainSuggestions, FixFirst } from "./BrainSuggestions";
import { BrainFilters, BrainJobs, BrainScore, EMPTY, ExcludeButton, ShareTable, WeekBars, count, pct, useBrainFilters } from "./brainUi";
import { EmptyRow, Pager, SectionCard, SupportFrame, T, usePaged } from "./supportUi";

export function BrainTeamPage() {
  const f = useBrainFilters();
  const [branch, setBranch] = useState("");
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

  const exclude = async (key: string, on: boolean) => {
    try { await brainApi.saveSetting({ tenant_id: tenant, field: key, erp_own: on }); await load(); }
    catch { setError("Not saved. Please try again."); }
  };
  const compare = async () => {
    try { await brainApi.refreshBrain(); await load(); } catch { setError("Could not start. Please try again."); }
  };

  const loading = !data && !error && !f.failed;
  const counted = (data?.after.fields ?? []).filter((x) => !x.excluded).length;
  return (
    <SupportFrame title="Cargora Brain - Team" icon={<Brain className="h-6 w-6" />}
      subtitle="What is changed in the ERP after Cargora's entry. For our team only."
      actions={<Button variant="secondary" size="sm" onClick={compare} disabled={!data || data.refreshing}>
        <RefreshCw className="mr-1.5 h-4 w-4" />{data?.refreshing ? "Comparing…" : "Compare new files"}
      </Button>}>
      <div className="space-y-4">
        <BrainFilters f={f} importers={data?.volume.importers ?? []}>
          <FilterField label="Branch" width="w-28">
            <FilterSelect value={branch} onChange={(e) => setBranch(e.target.value)}>
              <option value="">All</option>
              {(data?.branches ?? (branch ? [branch] : [])).map((x) => <option key={x} value={x}>{x}</option>)}
            </FilterSelect>
          </FilterField>
        </BrainFilters>
        {(error || f.failed) && <Alert>{error || "Could not load. Please try again."}</Alert>}
        {data && <BrainNightly key={tenant} tenant={tenant} value={data.nightly} onSaved={load} />}
        <BrainScore total={data?.after.total} before={data?.before} entered={data?.volume.total.jobs} />
        <Tabs value={tab} onChange={setTab} items={[{ key: "overview", label: "Overview" }, { key: "jobs", label: "Jobs", count: data?.after.total.jobs },
          { key: "columns", label: "Columns", count: data ? counted : undefined },
          { key: "excluded", label: "Excluded", count: data ? data.after.fields.length - counted : undefined }, { key: "suggestions", label: "Suggestions" }]} />
        {tab === "overview" && (
          <>
            <div className="grid grid-cols-1 items-start gap-4 xl:grid-cols-2">
              <SectionCard title="Correct, week by week">
                <WeekBars weeks={(data?.after.weeks ?? []).map((w) => ({ week: w.week, jobs: w.jobs, value: w.kept_pct }))} />
              </SectionCard>
              <FixFirst data={data} loading={loading} onAll={() => setTab("suggestions")} />
            </div>
            <ShareTable branch title="By branch and shipment type" rows={data?.after.groups ?? []} loading={loading} />
          </>
        )}
        {tab === "jobs" && <BrainJobs rows={data?.after.jobs ?? []} loading={loading} tenant={tenant} />}
        {(tab === "columns" || tab === "excluded") && <Columns key={tab} data={data} loading={loading} excluded={tab === "excluded"} exclude={exclude} />}
        {tab === "suggestions" && <BrainSuggestions data={data} loading={loading} exclude={exclude} />}
      </div>
    </SupportFrame>
  );
}

/** The columns that are different, with an example. excluded = the ones the ERP changes by itself, out of the %. */
function Columns({ data, loading, excluded, exclude }: { data: BrainTeam | null; loading: boolean; excluded: boolean; exclude: (key: string, on: boolean) => void }) {
  const [sheet, setSheet] = useState("");
  const all = (data?.after.fields ?? []).filter((x) => x.excluded === excluded);
  const rows = all.filter((x) => !sheet || x.sheet === sheet);
  const paged = usePaged(rows, sheet);
  return (
    <SectionCard padded={false} title={excluded ? "Excluded columns, not in the %" : "Columns that are different"} extra={
      <span className="flex flex-wrap items-center gap-2">
        {!excluded && sheet && rows.length > 0 && <Button variant="secondary" size="sm" onClick={() => exclude(`${sheet}|*`, true)}>Exclude the whole sheet</Button>}
        <span className="w-48"><FilterSelect aria-label="Sheet" value={sheet} onChange={(e) => setSheet(e.target.value)}>
          <option value="">All sheets</option>
          {[...new Set([...all.map((x) => x.sheet), ...(sheet ? [sheet] : [])])].sort().map((x) => <option key={x} value={x}>{x}</option>)}
        </FilterSelect></span>
      </span>}>
      <div className={T.wrap}><table className={T.table}>
        <thead className={T.thead}><tr><th className={T.thSno}>S.No</th><th className={T.th}>Sheet</th><th className={T.th}>Column</th><th className={T.thRight}>Jobs</th><th className={T.thRight}>Share of jobs</th><th className={T.th}>Before (example)</th><th className={T.th}>After</th><th className={T.th}>In the %</th></tr></thead>
        <tbody>
          {!paged.shown.length && <EmptyRow cols={8} loading={loading} text={excluded ? "No excluded column in this period." : "No column here."} />}
          {paged.shown.map((x, i) => (
            <tr key={x.key} className="border-b border-slate-100"><td className={T.tdSno}>{(paged.page - 1) * paged.size + i + 1}</td>
              <td className={T.td}>{x.sheet}</td><td className={`${T.td} font-medium`}>{x.column}</td><td className={T.tdRight}>{count(x.jobs)}</td><td className={T.tdRight}>{pct(x.pct)}</td>
              <td className={`${T.td} max-w-56 break-words`}>{x.from || EMPTY}</td><td className={`${T.td} max-w-56 break-words`}>{x.to || EMPTY}</td>
              <td className={T.td}><ExcludeButton on={excluded} name={`${x.sheet} ${x.column}`} onClick={() => exclude(x.key, !excluded)} /></td></tr>
          ))}
        </tbody></table></div>
      <Pager {...paged} />
    </SectionCard>
  );
}
