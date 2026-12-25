/** Production Support - Cargora Brain, one job in its own tab: every change by Excel sheet and column, before and after. */
import { useCallback, useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { Brain, CheckCheck, FileCheck2, PencilLine } from "lucide-react";
import * as brainApi from "../../api/brain";
import type { BrainAfterJob, BrainJobChange } from "../../api/brain";
import { Alert } from "../../components/ui/Alert";
import { Button } from "../../components/ui/Button";
import { FilterField, FilterSelect } from "../../components/ui/FilterBar";
import { EMPTY, ExcludeButton, count, pct } from "./brainUi";
import { EmptyRow, Pager, SectionCard, StatTile, SupportFrame, T, usePaged } from "./supportUi";

const names = (all: string[]) => [...new Set(all)].sort();

export function BrainJobPage() {
  const { tenantId = "", jobId = "" } = useParams();
  const [data, setData] = useState<{ job: BrainAfterJob; changes: BrainJobChange[] } | null>(null);
  const [error, setError] = useState("");
  const [sheet, setSheet] = useState("");
  const [column, setColumn] = useState("");
  const [show, setShow] = useState("counted");

  const load = useCallback(async () => {
    try { setData(await brainApi.getJob(tenantId, jobId)); setError(""); }
    catch { setError("Could not load this job. Please try again."); }
  }, [tenantId, jobId]);
  useEffect(() => { load(); }, [load]);

  const exclude = async (key: string, on: boolean) => {
    try { await brainApi.saveSetting({ tenant_id: tenantId, field: key, erp_own: on }); await load(); }
    catch { setError("Not saved. Please try again."); }
  };

  const job = data?.job, all = data?.changes ?? [];
  const inSheet = all.filter((x) => !sheet || x.sheet === sheet);
  const rows = inSheet.filter((x) => (!column || x.column === column) && (show === "all" || x.excluded === (show === "excluded")));
  const paged = usePaged(rows, `${sheet}|${column}|${show}`, 50);
  return (
    <SupportFrame title={job ? job.erp_job_no : "Cargora Brain"} icon={<Brain className="h-6 w-6" />} subtitle={job ? `${job.importer} - ${job.stream}` : "What was modified in the ERP"}>
      <div className="space-y-4">
        {error && <Alert>{error}</Alert>}
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          <StatTile tone="slate" icon={<FileCheck2 className="h-5 w-5" />} label="Total fields" value={count(job?.values)} />
          <StatTile tone="amber" icon={<PencilLine className="h-5 w-5" />} label="Modified" value={count(job?.changed)} />
          <StatTile tone="green" icon={<CheckCheck className="h-5 w-5" />} label="Correct" value={pct(job?.kept_pct)} sub="Without the excluded columns" />
        </div>
        <div className="flex flex-wrap items-end gap-3">
          <FilterField label="Sheet" width="w-56">
            <FilterSelect value={sheet} onChange={(e) => { setSheet(e.target.value); setColumn(""); }}>
              <option value="">All sheets</option>
              {names(all.map((x) => x.sheet)).map((x) => <option key={x} value={x}>{x}</option>)}
            </FilterSelect>
          </FilterField>
          <FilterField label="Column" width="w-64">
            <FilterSelect value={column} onChange={(e) => setColumn(e.target.value)}>
              <option value="">All columns</option>
              {names(inSheet.map((x) => x.column)).map((x) => <option key={x} value={x}>{x}</option>)}
            </FilterSelect>
          </FilterField>
          <FilterField label="Show" width="w-44">
            <FilterSelect value={show} onChange={(e) => setShow(e.target.value)}>
              <option value="counted">In the %</option>
              <option value="excluded">Excluded</option>
              <option value="all">All</option>
            </FilterSelect>
          </FilterField>
          {sheet && inSheet.some((x) => !x.excluded) && <Button variant="secondary" size="sm" onClick={() => exclude(`${sheet}|*`, true)}>Exclude the whole sheet</Button>}
          <Link to={`/jobs/${jobId}`} className={`${T.link} ml-auto text-sm`}>Open the job</Link>
        </div>
        <SectionCard padded={false} title="What was modified" extra={<span className="text-xs text-slate-500">Exclude applies to every job of this customer</span>}>
          <div className={T.wrap}><table className={T.table}>
            <thead className={T.thead}><tr><th className={T.thSno}>S.No</th><th className={T.th}>Sheet</th><th className={T.th}>Column</th><th className={T.th}>Invoice / item</th><th className={T.th}>Before (Cargora)</th><th className={T.th}>After (ERP)</th><th className={T.th}>In the %</th></tr></thead>
            <tbody>
              {!paged.shown.length && <EmptyRow cols={7} loading={!data && !error} text="Nothing here." />}
              {paged.shown.map((x, i) => (
                <tr key={`${x.key} ${x.before} ${x.after}`} className={`border-b border-slate-100 align-top ${x.excluded ? "text-slate-500" : ""}`}><td className={T.tdSno}>{(paged.page - 1) * paged.size + i + 1}</td>
                  <td className={T.td}>{x.sheet}</td><td className={`${T.td} font-medium`}>{x.column}</td>
                  <td className={T.td} title={x.lines.join(", ")}>{x.lines.length > 3 ? `${x.lines.length} lines` : x.lines.join(", ")}</td>
                  <td className={`${T.td} max-w-72 break-words`}>{x.before || EMPTY}</td><td className={`${T.td} max-w-72 break-words`}>{x.after || EMPTY}</td>
                  <td className={T.td}><ExcludeButton on={x.excluded} name={`${x.sheet} ${x.column}`} onClick={() => exclude(x.key, !x.excluded)} /></td></tr>
              ))}
            </tbody></table></div>
          <Pager {...paged} />
        </SectionCard>
        {job && (job.lines_added > 0 || job.lines_removed > 0) && <p className="text-xs text-slate-600">Invoice and item lines added in the ERP: {job.lines_added}, removed: {job.lines_removed}. Not in the count.</p>}
      </div>
    </SupportFrame>
  );
}
