/** Self-healing level 3 on ERP Field Configuration: value fixes learned from people's corrections to
 *  refused jobs. Only the SaaS Admin approves; an approved fix is used when the ERP Excel is built and
 *  the job's history says so (docs: Production Support > Self-healing level 3). */
import { useEffect, useState } from "react";
import { Check, Undo2, Wand2, X } from "lucide-react";
import * as rulesApi from "../../api/erpRules";
import type { ValueFix } from "../../api/erpRules";
import { Button } from "../../components/ui/Button";
import { Card } from "../../components/ui/Card";
import { DataTable } from "../../components/ui/DataTable";
import { SectionHeading } from "../../components/ui/SectionHeading";
import { StatusBadge } from "../../components/ui/StatusBadge";

const STATUS_WORD: Record<ValueFix["status"], string> = { suggested: "Waiting for approval", approved: "Approved", retired: "Retired" };

export function ValueFixesCard({ groupId }: { groupId: string }) {
  const [items, setItems] = useState<ValueFix[]>([]);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const load = () => { if (groupId) rulesApi.listValueFixes(groupId).then(setItems).catch(() => setItems([])); };
  useEffect(load, [groupId]); // eslint-disable-line react-hooks/exhaustive-deps

  const decide = async (f: ValueFix, action: "approve" | "retire" | "suggest") => {
    setBusy(f.id); setError("");
    try { await rulesApi.decideValueFix(f.id, action); load(); }
    catch { setError("Could not save the decision."); }
    finally { setBusy(""); }
  };
  if (!groupId || items.length === 0) return null;
  const waiting = items.filter((f) => f.status === "suggested").length;
  return (
    <Card className="mb-6 p-5">
      <SectionHeading icon={<Wand2 />} title={<>Value fixes learned from corrections {waiting > 0 && <span className="text-sm font-normal text-slate-500">({waiting} waiting)</span>}</>} />
      <p className="mb-3 text-sm text-slate-600">
        When the ERP refused a value and a person corrected it before it went in, Cargora suggests the fix here. An approved fix
        changes exactly that value in that box's ERP column for every new job, and the job's history notes it. Nothing is
        applied before you approve.
      </p>
      {error && <p className="mb-2 text-sm text-rose-600">{error}</p>}
      <div className="overflow-hidden rounded-xl border border-slate-200">
        <DataTable headClassName="bg-slate-50" rows={items} keyFor={(f) => f.id} columns={[
          { header: "Box", render: (f) => <span className="font-medium text-ink">{f.field}</span> },
          { header: "Refused value", render: (f) => <span className="font-mono text-rose-700">{f.from}</span> },
          { header: "Send instead", render: (f) => <span className="font-mono text-emerald-700">{f.to}</span> },
          { header: "Seen", render: (f) => <span className="tabular-nums">{f.seen}x</span> },
          { header: "Status", render: (f) => <StatusBadge status={STATUS_WORD[f.status]} tone={f.status === "approved" ? "emerald" : f.status === "retired" ? "slate" : "amber"} /> },
          { header: "", render: (f) => (
            <div className="flex justify-end gap-2">
              {f.status !== "approved" && <Button size="sm" isLoading={busy === f.id} onClick={() => decide(f, "approve")}><Check className="h-4 w-4" />Approve</Button>}
              {f.status !== "retired" && <Button size="sm" variant="secondary" disabled={busy === f.id} onClick={() => decide(f, "retire")}><X className="h-4 w-4" />Retire</Button>}
              {f.status === "retired" && <Button size="sm" variant="ghost" disabled={busy === f.id} onClick={() => decide(f, "suggest")}><Undo2 className="h-4 w-4" />Back to waiting</Button>}
            </div>
          ) },
        ]} />
      </div>
    </Card>
  );
}
