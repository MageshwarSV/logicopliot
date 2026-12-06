/** Quotation skill on ERP Field Configuration (self-healing level 3): which quotation names worked in
 *  the ERP per branch, learned from Cargora's own jobs, and the switch for the check before sending. */
import { useEffect, useState } from "react";
import { FileSearch } from "lucide-react";
import * as rulesApi from "../../api/erpRules";
import type { QuotationStats } from "../../api/erpRules";
import { Card } from "../../components/ui/Card";
import { DataTable } from "../../components/ui/DataTable";
import { SectionHeading } from "../../components/ui/SectionHeading";
import { StatusBadge } from "../../components/ui/StatusBadge";
import { Toggle } from "../../components/ui/Toggle";

export function QuotationSkillCard({ groupId }: { groupId: string }) {
  const [st, setSt] = useState<QuotationStats | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { setSt(null); if (groupId) rulesApi.getQuotationStats(groupId).then(setSt).catch(() => setSt(null)); }, [groupId]);
  if (!st || !st.importer_box) return null;
  const flip = async (on: boolean) => {
    setBusy(true);
    try { const r = await rulesApi.setQuotationCheck(groupId, on); setSt({ ...st, on: r.on }); } finally { setBusy(false); }
  };
  return (
    <Card className="mb-6 p-5">
      <SectionHeading icon={<FileSearch />} title="Quotation check before sending"
        actions={<Toggle checked={st.on} disabled={busy} onChange={() => flip(!st.on)} label={st.on ? "On" : "Off"} />} />
      <p className="mb-3 text-sm text-slate-600">
        The ERP picks the quotation from the importer and its branch code ({st.importer_box} + {st.branch_box}). Learned from
        this template's own jobs: which pairs went into the ERP and which the ERP could not find a quotation for. When on, a job
        with an empty importer or branch code, or a pair that has never gone in and failed before, stops before the ERP with
        the branch code that works for that importer - instead of the robot getting stuck on the quotation screen.
      </p>
      {st.rows.length === 0 ? <p className="text-sm text-slate-500">Nothing learned yet.</p> : (
        <div className="overflow-hidden rounded-xl border border-slate-200">
          <DataTable headClassName="bg-slate-50" rows={st.rows} keyFor={(r) => `${r.importer}|${r.branch}`} columns={[
            { header: "ERP importer", render: (r) => <span className="font-medium text-ink">{r.importer}</span> },
            { header: "Branch code", render: (r) => r.branch || "—" },
            { header: "Went in", render: (r) => <span className="tabular-nums">{r.worked}</span> },
            { header: "Not found", render: (r) => <span className="tabular-nums">{r.failed}</span> },
            { header: "Result", render: (r) => <StatusBadge status={r.worked ? "Goes in" : "Never went in"} tone={r.worked ? "emerald" : "rose"} /> },
          ]} />
        </div>
      )}
    </Card>
  );
}
