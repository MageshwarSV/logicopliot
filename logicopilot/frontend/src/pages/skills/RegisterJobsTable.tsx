/** ERP Job Register > All jobs (16 Dec 2026): every row of the customer's register with every column of the
 *  table, newest job first, a page at a time - search by job no / party / BE / quotation / customer /
 *  invoice / MBL / HBL, filter by report, branch and quotation. Columns come from the server, so a new
 *  register column shows here by itself. */
import { useEffect, useState } from "react";
import { Table2 } from "lucide-react";
import { Card } from "../../components/ui/Card";
import { Input, Select } from "../../components/ui/Input";
import { SectionHeading } from "../../components/ui/SectionHeading";
import { DataTable, type Column } from "../../components/ui/DataTable";
import { Pagination } from "../../components/ui/Pagination";
import { Alert } from "../../components/ui/Alert";
import { FilterSelect } from "../../components/ui/FilterBar";
import * as api from "../../api/erpRegister";
import { apiError } from "../../api/onboardingTemplate";

type Row = api.RegisterJobsPage["rows"][number];
const SIZES = [25, 50, 100, 200];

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

  const columns: Column<Row>[] = (data?.columns ?? []).map((c) => ({
    header: c.label,
    className: "whitespace-nowrap",
    render: (r: Row) => {
      const v = r[c.key];
      const text = v === null || v === undefined || v === "" ? "" : String(v);
      return <span className="block max-w-xs truncate" title={text}>{text || "—"}</span>;
    },
  }));

  return (
    <Card className="px-5 py-4">
      <SectionHeading icon={<Table2 className="h-5 w-5" />} title={`All jobs${data ? ` (${data.total})` : ""}`} />
      <div className="mb-3 flex flex-wrap items-end gap-3">
        <div className="min-w-64 flex-1">
          <Input label="Search" placeholder="Job no, party, BE, quotation, customer, invoice, MBL, HBL" value={typed}
            onChange={(e) => setTyped(e.target.value)} />
        </div>
        <Select label="Report" value={report} onChange={(e) => setReport(e.target.value)}>
          <option value="">All</option><option value="pending">Pending</option><option value="completed">Completed</option>
        </Select>
        <Select label="Branch" value={branch} onChange={(e) => setBranch(e.target.value)}>
          <option value="">All</option>
          {(data?.branches ?? []).map((b) => <option key={b} value={b}>{b}</option>)}
        </Select>
        <Select label="Quotation" value={quotation} onChange={(e) => setQuotation(e.target.value)}>
          <option value="">All</option>
          <option value="has">With quotation + branch</option>
          <option value="empty">Empty (no quotation or branch)</option>
          <option value="missing">Empty - import with BE (the robot's queue)</option>
        </Select>
      </div>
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
    </Card>
  );
}
