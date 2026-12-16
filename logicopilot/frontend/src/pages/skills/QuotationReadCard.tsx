/** Super Admin > ERP & Integrations > ERP Job Register > Quotation read robot (OOC Copy Automation): per customer, on / off, the
 *  queue of import jobs still without their ERP quotation name + branch, "Read quotation now" and the last
 *  runs. The robot uses the spare read-only login, never Save; off by default. */
import { useEffect, useState } from "react";
import { Bot, Play } from "lucide-react";
import * as api from "../../api/erpRegister";
import { apiError } from "../../api/onboardingTemplate";
import { Button } from "../../components/ui/Button";
import { Card } from "../../components/ui/Card";
import { Pill, StatusBadge } from "../../components/ui/StatusBadge";
import { Toggle } from "../../components/ui/Toggle";

const TRIGGER: Record<string, string> = { ooc: "an OOC copy waited", after_register: "after a register read",
  every: "every few hours", manual: "Read quotation now" };

export function QuotationReadCard({ tenant }: { tenant: string }) {
  const [state, setState] = useState<api.QuotationReadState | null>(null);
  const [error, setError] = useState("");
  const [note, setNote] = useState("");
  const load = () => { if (tenant) api.getQuotationRead(tenant).then(setState).catch(() => setState(null)); };
  useEffect(() => { setNote(""); setError(""); load(); }, [tenant]);   // eslint-disable-line react-hooks/exhaustive-deps
  const going = state?.runs.find((r) => r.status === "requested" || r.status === "running");
  useEffect(() => {
    if (!going) return;
    const t = window.setInterval(load, 15000);
    return () => window.clearInterval(t);
  }, [going?.id, going?.status]);                                      // eslint-disable-line react-hooks/exhaustive-deps

  const flip = async () => {
    if (!state) return;
    setError("");
    try { const r = await api.setQuotationRead(tenant, !state.on); setState({ ...state, on: r.on }); }
    catch (e) { setError(apiError(e, "Could not switch the robot.")); }
  };
  const readNow = async () => {
    setError(""); setNote("");
    try { await api.readQuotationNow(tenant); setNote("Asked the robot to read the queue - it starts after any register read."); load(); }
    catch (e) { setError(apiError(e, "Could not start the robot.")); }
  };
  if (!state) return null;
  const q = state.queue;
  const waiting = q.ooc_waiting + q.before_ooc + q.other;
  return (
    <Card className="p-4">
      <div className="flex flex-wrap items-center gap-3">
        <Bot className="h-5 w-5 text-brand-600" aria-hidden />
        <h4 className="font-semibold text-slate-900">Quotation read robot (OOC copies)</h4>
        <span className="flex items-center gap-2 text-sm text-slate-600">
          <Toggle checked={state.on} onChange={() => void flip()} label="Quotation read robot on or off" />
          {state.on ? "On" : "Off"}
        </span>
        <Button size="sm" variant="secondary" onClick={() => void readNow()} disabled={!!going || waiting === 0}>
          <Play className="h-4 w-4" aria-hidden />{going ? `Reading… (${going.status})` : "Read quotation now"}
        </Button>
      </div>
      <p className="mt-2 text-xs text-slate-500">
        Opens each import job with a BE number but no quotation name or branch in Live IMPEX (spare read-only login: Entity, Customer,
        Edit, read, Cancel - never Save), after each register read, every {state.every_hours} hours in the daytime
        ({state.day_batch} jobs), at night ({state.night_batch} jobs) and at once when an OOC copy waits. Switch it off once Live IMPEX's
        Pending Jobs report carries the branch.
      </p>
      <div className="mt-3 flex flex-wrap gap-2 text-sm">
        <Pill tone={q.ooc_waiting ? "amber" : "slate"}>{q.ooc_waiting} with an OOC copy waiting</Pill>
        <Pill tone="brand">{q.before_ooc} before OOC</Pill>
        <Pill tone="slate">{q.other} other (night)</Pill>
        <Pill tone="emerald">{q.read} read</Pill>
        <Pill tone="slate">{q.skipped_past_ooc} skipped - past OOC</Pill>
        {q.gave_up > 0 && <Pill tone="rose">{q.gave_up} given up after 10 tries</Pill>}
      </div>
      {state.runs.length > 0 && (
        <ul className="mt-3 space-y-1 text-xs text-slate-600">
          {state.runs.slice(0, 4).map((r) => (
            <li key={r.id} className="flex flex-wrap items-center gap-2">
              <StatusBadge status={r.status} />
              <span>{r.created_at ? new Date(r.created_at).toLocaleString() : ""}</span>
              <span>{TRIGGER[r.trigger] ?? r.trigger}</span>
              {r.counts.jobs !== undefined && (
                <span>{r.counts.found ?? 0} of {r.counts.jobs} read{r.counts.not_yet ? `, ${r.counts.not_yet} not entered yet` : ""}{r.counts.failed ? `, ${r.counts.failed} failed` : ""}</span>
              )}
              {r.error && <span className="text-rose-600" title={r.error}>{r.error.slice(-120)}</span>}
            </li>))}
        </ul>
      )}
      {note && <p className="mt-2 text-sm text-emerald-700">{note}</p>}
      {error && <p className="mt-2 text-sm text-rose-600">{error}</p>}
    </Card>
  );
}
