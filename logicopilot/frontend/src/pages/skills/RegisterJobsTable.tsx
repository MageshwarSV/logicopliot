/** ERP Job Register > All jobs (16 Dec 2026): every row of the customer's register with every column of the
 *  table, newest job first, a page at a time - search by job no / party / BE / quotation / customer /
 *  invoice / MBL / HBL, filter by report, branch and quotation. Columns come from the server, so a new
 *  register column shows here by itself. */
import { useEffect, useState } from "react";
import { ArrowDown, ArrowUp, Columns3, Download, Minus, Plus, Table2 } from "lucide-react";
import { Card } from "../../components/ui/Card";
import { Input } from "../../components/ui/Input";
import { SectionHeading } from "../../components/ui/SectionHeading";
import { DataTable, type Column } from "../../components/ui/DataTable";
import { Pagination } from "../../components/ui/Pagination";
import { Alert } from "../../components/ui/Alert";
import { Button } from "../../components/ui/Button";
import { Modal } from "../../components/ui/Modal";
import { FilterBar, FilterField, FilterSelect } from "../../components/ui/FilterBar";
import { Tabs } from "../../components/ui/Tabs";
import { Pill } from "../../components/ui/StatusBadge";
import * as api from "../../api/erpRegister";
import { apiError } from "../../api/onboardingTemplate";

type Row = api.RegisterJobsPage["rows"][number];
const SIZES = [25, 50, 100, 200];
const COLS_KEY = "erp-register-columns";
// The columns shown until the user picks their own (Columns > Reset comes back here; Add all shows every one).
const DEFAULT_COLS = ["erp_job_no", "job_date", "branch", "stream", "party_name", "party_branch", "be_sb_no", "be_sb_date",
  "quotation", "quotation_branch", "report", "pending_for"];
const QUOTE_TABS = [
  { key: "", label: "All" }, { key: "has", label: "With quotation" }, { key: "empty", label: "No quotation" },
  { key: "missing", label: "Robot queue (import with BE)" },
];
const isDate = (k: string) => k.endsWith("_date") || k.endsWith("_at");
const fmtDate = (v: string) => {
  const d = new Date(v);
  return Number.isNaN(d.getTime()) ? v : d.toLocaleString("en-IN", v.length > 10
    ? { day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" } : { day: "2-digit", month: "short", year: "numeric" });
};
const readCols = (): string[] => { try { return JSON.parse(localStorage.getItem(COLS_KEY) || "[]"); } catch { return []; } };

export function RegisterJobsTable({ tenantId }: { tenantId: string }) {
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(50);
  const [q, setQ] = useState("");
  const [typed, setTyped] = useState("");
  const [report, setReport] = useState("");
  const [branch, setBranch] = useState("");
  const [quotation, setQuotation] = useState("");
  const [data, setData] = useState<api.RegisterJobsPage | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [applied, setApplied] = useState<string[]>(readCols);       // [] = every column
  const [choosing, setChoosing] = useState(false);
  const [exporting, setExporting] = useState(false);

  useEffect(() => { const t = window.setTimeout(() => { setQ(typed); setPage(1); }, 400); return () => window.clearTimeout(t); }, [typed]);
  useEffect(() => { setPage(1); }, [tenantId, report, branch, quotation, pageSize]);
  useEffect(() => {
    if (!tenantId) return;
    let live = true;
    setLoading(true);
    api.getRegisterJobs(tenantId, { page, pageSize, q, report, branch, quotation })
      .then((d) => { if (live) { setData(d); setError(""); } })
      .catch((e) => { if (live) setError(apiError(e, "Could not load the jobs.")); })
      .finally(() => { if (live) setLoading(false); });
    return () => { live = false; };
  }, [tenantId, page, pageSize, q, report, branch, quotation]);

  const all = data?.columns ?? [];
  const known = new Set(all.map((c) => c.key));
  const shownKeys = applied.filter((k) => known.has(k));
  const defaults = DEFAULT_COLS.filter((k) => known.has(k));
  const shown = (shownKeys.length ? shownKeys : defaults.length ? defaults : all.map((c) => c.key)).map((k) => all.find((c) => c.key === k)!);
  const apply = (keys: string[]) => {
    setApplied(keys);
    localStorage.setItem(COLS_KEY, JSON.stringify(keys));
    setChoosing(false);
  };
  const exportNow = async () => {
    setExporting(true);
    try { await api.exportRegisterJobs(tenantId, { columns: shown.map((c) => c.key), q, report, branch, quotation }); }
    catch (e) { setError(apiError(e, "Could not export the jobs.")); }
    finally { setExporting(false); }
  };

  const columns: Column<Row>[] = shown.map((c) => ({
    header: c.label,
    className: "whitespace-nowrap",
    render: (r: Row) => {
      const v = r[c.key];
      const text = v === null || v === undefined || v === "" ? "" : String(v);
      if (!text) return <span className="text-slate-300">—</span>;
      if (c.key === "erp_job_no") return <span className="font-mono text-xs font-medium text-ink">{text}</span>;
      if (c.key === "report") return <Pill tone={text === "completed" ? "emerald" : "amber"}>{text}</Pill>;
      if (c.key === "stream") return <Pill tone="brand">{text}</Pill>;
      if (isDate(c.key)) return <span className="tabular-nums text-slate-600">{fmtDate(text)}</span>;
      const strong = c.key === "party_name" || c.key === "quotation";
      return <span className={`block max-w-xs truncate ${strong ? "font-medium text-ink" : ""}`} title={text}>{text}</span>;
    },
  }));

  const reset = () => { setTyped(""); setReport(""); setBranch(""); setQuotation(""); };
  return (
    <div className="flex flex-col gap-4">
    <Tabs items={QUOTE_TABS} value={quotation} onChange={setQuotation} />
    <FilterBar onReset={typed || report || branch || quotation ? reset : undefined}>
      <div className="min-w-72 flex-1">
        <Input label="Search" placeholder="Job no, party, BE, quotation, customer, invoice, MBL, HBL" value={typed}
          onChange={(e) => setTyped(e.target.value)} />
      </div>
      <FilterField label="Report" width="w-40">
        <FilterSelect value={report} onChange={(e) => setReport(e.target.value)}>
          <option value="">All</option><option value="pending">Pending</option><option value="completed">Completed</option>
        </FilterSelect>
      </FilterField>
      <FilterField label="Branch" width="w-40">
        <FilterSelect value={branch} onChange={(e) => setBranch(e.target.value)}>
          <option value="">All</option>
          {(data?.branches ?? []).map((b) => <option key={b} value={b}>{b}</option>)}
        </FilterSelect>
      </FilterField>
    </FilterBar>
    <Card className="px-5 py-4">
      <SectionHeading icon={<Table2 className="h-5 w-5" />} title={`Jobs${data ? ` (${data.total.toLocaleString("en-IN")})` : ""}`}
        actions={<div className="flex gap-2">
          <Button variant="secondary" size="sm" disabled={!all.length} onClick={() => setChoosing(true)}>
            <Columns3 className="h-4 w-4" /> Columns{shownKeys.length ? ` (${shownKeys.length})` : ""}
          </Button>
          <Button variant="secondary" size="sm" disabled={exporting || !data?.total} onClick={() => void exportNow()}
            title="Every row the filters show, in the columns shown">
            <Download className="h-4 w-4" /> {exporting ? "Exporting…" : "Export Excel"}
          </Button>
        </div>} />
      {error && <Alert>{error}</Alert>}
      <div className={loading ? "opacity-60" : ""}>
        <DataTable columns={columns} rows={data?.rows ?? []} keyFor={(r) => r.id}
          emptyMessage={loading ? "Loading…" : "No jobs match."} />
      </div>
      {data && (
        <div className="mt-3">
          <Pagination page={page} pageSize={pageSize} total={data.total} onPageChange={setPage} noun="jobs" showEnds
            extra={
              <label className="mr-3 flex items-center gap-2 text-xs text-slate-500">Rows per page
                <FilterSelect value={pageSize} onChange={(e) => setPageSize(Number(e.target.value))} className="py-1">
                  {SIZES.map((n) => <option key={n} value={n}>{n}</option>)}
                </FilterSelect>
              </label>
            } />
        </div>
      )}
      <Modal open={choosing} onClose={() => setChoosing(false)} title="Customize columns" maxWidth="max-w-3xl">
        {choosing && <ColumnChooser all={all} applied={shown.map((c) => c.key)} onApply={apply} onCancel={() => setChoosing(false)} />}
      </Modal>
    </Card>
    </div>
  );
}

/** Available columns on the left, applied ones (in their order) on the right: add, remove, move, Apply. */
function ColumnChooser({ all, applied, onApply, onCancel }: {
  all: { key: string; label: string }[]; applied: string[]; onApply: (keys: string[]) => void; onCancel: () => void;
}) {
  const [cols, setCols] = useState<string[]>(applied);
  const [find, setFind] = useState("");
  const label = (k: string) => all.find((c) => c.key === k)?.label ?? k;
  const available = all.filter((c) => !cols.includes(c.key) && (!find.trim() || c.label.toLowerCase().includes(find.trim().toLowerCase())));
  const move = (i: number, by: number) => setCols((xs) => {
    const j = i + by;
    if (j < 0 || j >= xs.length) return xs;
    const out = [...xs];
    [out[i], out[j]] = [out[j], out[i]];
    return out;
  });
  const box = "flex h-80 flex-col overflow-y-auto rounded-lg border border-slate-200";
  return (
    <div className="flex flex-col gap-4">
      <div className="grid gap-4 sm:grid-cols-2">
        <div>
          <p className="mb-1.5 text-sm font-medium text-ink">Available ({available.length})</p>
          <Input label="Find a column" value={find} onChange={(e) => setFind(e.target.value)} placeholder="e.g. invoice" />
          <ul className={`${box} mt-2`}>
            {available.map((c) => (
              <li key={c.key} className="flex items-center justify-between gap-2 border-b border-slate-100 px-3 py-1.5 text-sm">
                <span className="text-slate-700">{c.label}</span>
                <Button size="sm" variant="ghost" title="Add" onClick={() => setCols((xs) => [...xs, c.key])}><Plus className="h-4 w-4" /></Button>
              </li>))}
            {!available.length && <li className="px-3 py-3 text-sm text-slate-500">Every column is applied.</li>}
          </ul>
        </div>
        <div>
          <p className="mb-1.5 text-sm font-medium text-ink">Applied, in this order ({cols.length})</p>
          <div className="flex gap-2">
            <Button size="sm" variant="secondary" onClick={() => setCols(all.map((c) => c.key))}>Add all</Button>
            <Button size="sm" variant="secondary" onClick={() => setCols([])}>Remove all</Button>
          </div>
          <ul className={`${box} mt-2`}>
            {cols.map((k, i) => (
              <li key={k} className="flex items-center gap-1 border-b border-slate-100 px-3 py-1.5 text-sm">
                <span className="w-6 text-xs text-slate-400">{i + 1}</span>
                <span className="flex-1 text-ink">{label(k)}</span>
                <Button size="sm" variant="ghost" title="Move up" disabled={i === 0} onClick={() => move(i, -1)}><ArrowUp className="h-4 w-4" /></Button>
                <Button size="sm" variant="ghost" title="Move down" disabled={i === cols.length - 1} onClick={() => move(i, 1)}><ArrowDown className="h-4 w-4" /></Button>
                <Button size="sm" variant="ghost" title="Remove" onClick={() => setCols((xs) => xs.filter((x) => x !== k))}><Minus className="h-4 w-4" /></Button>
              </li>))}
            {!cols.length && <li className="px-3 py-3 text-sm text-slate-500">No column chosen - add from the left.</li>}
          </ul>
        </div>
      </div>
      <p className="text-xs text-slate-500">The table and Export Excel use these columns. Kept in this browser.</p>
      <div className="flex justify-end gap-2">
        <Button variant="ghost" onClick={() => onApply([])}>Reset to the standard columns</Button>
        <Button variant="secondary" onClick={onCancel}>Cancel</Button>
        <Button disabled={!cols.length} onClick={() => onApply(cols)}>Apply</Button>
      </div>
    </div>
  );
}
