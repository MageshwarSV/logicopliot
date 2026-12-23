/** Production Support - Invoice checks: Invoice No / Invoice Date that the printed-value check
 *  changed to the PDF's printed value, or could not find on the PDF (backend
 *  app/core/printed_check.py). These jobs still went to the ERP; this list is for checking the
 *  ERP entry against the PDF. */
import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import axios from "axios";
import { FileSearch } from "lucide-react";
import { Alert } from "../../components/ui/Alert";
import { Tabs } from "../../components/ui/Tabs";
import * as supportApi from "../../api/support";
import type { InvoiceCheckRow } from "../../api/support";
import { Badge, EmptyRow, Pager, ROW_EDGE, SectionCard, SupportFrame, T, formatWhen, usePaged } from "./supportUi";

const DAYS = [{ key: "1", label: "Today" }, { key: "7", label: "Last 7 days" }, { key: "30", label: "Last 30 days" }];
const SHOW = [{ key: "", label: "All" }, { key: "unsure", label: "Not found on PDF" }, { key: "corrected", label: "Corrected" }];

export function SupportInvoiceChecksPage() {
  const [days, setDays] = useState("7");
  const [show, setShow] = useState("");
  const [rows, setRows] = useState<InvoiceCheckRow[] | null>(null);
  const [counts, setCounts] = useState({ corrected: 0, unsure: 0 });
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    setRows(null);
    try {
      const data = await supportApi.getInvoiceChecks(Number(days), show);
      setRows(data.items);
      setCounts(data.counts);
    } catch (err) {
      setError(axios.isAxiosError(err) ? (err.response?.data?.detail ?? "Could not load.") : "Could not load.");
    }
  }, [days, show]);

  useEffect(() => { load(); }, [load]);
  const paged = usePaged(rows ?? [], `${days}-${show}`);

  return (
    <SupportFrame title="Invoice checks" icon={<FileSearch className="h-6 w-6" />}
      subtitle="Invoice No / Invoice Date changed to what the PDF prints, or not found on the PDF. The job still went to the ERP - check its entry.">
      <div className="space-y-4">
        <div className="flex flex-wrap items-center gap-3">
          <Tabs items={DAYS} value={days} onChange={setDays} />
          <Tabs items={SHOW.map((s) => ({ ...s, label: s.key ? `${s.label} (${counts[s.key as "unsure" | "corrected"]})` : s.label }))}
            value={show} onChange={setShow} />
        </div>
        {error && <Alert>{error}</Alert>}
        <SectionCard padded={false} title={<>Values <span className="text-sm font-normal text-slate-500">({rows?.length ?? 0})</span></>}>
          <div className={T.wrap}>
            <table className={T.table}>
              <thead className={T.thead}>
                <tr>
                  <th className={T.thSno}>S.No</th><th className={T.th}>Job</th><th className={T.th}>Customer</th>
                  <th className={T.th}>Field</th><th className={T.th}>Read</th><th className={T.th}>Sent</th>
                  <th className={T.th}>Result</th><th className={T.th}>File</th><th className={T.th}>Received</th>
                </tr>
              </thead>
              <tbody>
                {paged.shown.length === 0 && <EmptyRow cols={9} loading={!rows} text="Nothing to check." />}
                {paged.shown.map((r, i) => (
                  <tr key={`${r.job_id}-${r.field}-${r.invoice}-${i}`} className={`${T.row} ${ROW_EDGE[r.status === "unsure" ? "red" : "amber"]}`}>
                    <td className={T.tdSno}>{(paged.page - 1) * paged.size + i + 1}</td>
                    <td className={`${T.td} whitespace-nowrap`}>
                      <Link to={`/jobs/${r.job_id}`} className={T.link}>{r.reference}</Link>
                      {r.erp_job_no && r.erp_job_no !== r.reference && <div className="text-xs text-slate-500">{r.erp_job_no}</div>}
                    </td>
                    <td className={T.td}>{r.client}<div className="text-xs text-slate-500">{r.template}</div></td>
                    <td className={`${T.td} whitespace-nowrap`}>{r.field}{r.invoice ? <div className="text-xs text-slate-500">Invoice {r.invoice}</div> : null}</td>
                    <td className={`${T.td} font-mono text-xs`}>{r.read}</td>
                    <td className={`${T.td} font-mono text-xs font-semibold text-slate-900`}>{r.used}</td>
                    <td className={T.td}>
                      {r.status === "unsure"
                        ? <Badge tone="red" title={r.note}>Not found on PDF</Badge>
                        : <Badge tone="amber" title={r.note}>Corrected</Badge>}
                    </td>
                    <td className={`${T.td} max-w-56 truncate text-xs`} title={r.file}>{r.file}</td>
                    <td className={`${T.td} whitespace-nowrap`}>{formatWhen(r.created_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Pager {...paged} />
        </SectionCard>
      </div>
    </SupportFrame>
  );
}
