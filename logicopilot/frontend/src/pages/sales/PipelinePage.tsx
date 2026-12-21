/** Pipeline board: one column a stage. Drag a card to another column to move the lead (Won and Lost open
 * their own dialogs, which ask what they need); "+ Add Lead" adds a lead straight into that stage. */
import { useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { Plus } from "lucide-react";
import * as S from "../../api/sales";
import { Button } from "../../components/ui/Button";
import { FilterBar, FilterField, FilterSelect } from "../../components/ui/FilterBar";
import { presetRange } from "../../utils/dateRanges";
import { ErrorText, STAGE_LABEL, STAGE_WASH, apiError, istDateTime, isOverdue, useLoad, useSales } from "./crm";
import { LeadFormModal } from "./LeadsPage";
import { HandoverModal, LostModal, WonModal } from "./modals";

export function PipelinePage() {
  const { me, team } = useSales();
  const nav = useNavigate();
  const [owner, setOwner] = useState("");
  const [period, setPeriod] = useState("all");
  const range = period === "all" ? null : presetRange(period);
  const filters: S.LeadFilters = { owner, ...(range ? { created_from: range[0], created_to: range[1] } : {}) };
  const { data, error, reload, setData } = useLoad(() => S.listLeads(filters), [owner, period]);
  const [msg, setMsg] = useState<string | null>(null);
  const [drag, setDrag] = useState<string | null>(null);
  const [over, setOver] = useState<S.Stage | null>(null);
  const [adding, setAdding] = useState<S.Stage | null>(null);
  const [closing, setClosing] = useState<{ k: "won" | "lost"; lead: S.Lead } | null>(null);
  const [handing, setHanding] = useState<S.Lead | null>(null);
  const cols = useMemo(() => {
    const by: Record<string, S.Lead[]> = Object.fromEntries(S.STAGES.map((s) => [s, []]));
    (data?.leads ?? []).forEach((l) => by[l.stage]?.push(l));
    return by;
  }, [data]);

  async function move(id: string, to: S.Stage) {
    const lead = data?.leads.find((l) => l.id === id);
    if (!lead || lead.stage === to) return;
    if (to === "won" || to === "lost") { setClosing({ k: to, lead }); return; }
    if (!S.OPEN_STAGES.includes(lead.stage)) { setMsg(`${lead.company} is ${STAGE_LABEL[lead.stage]} - a Sales Manager reopens it from the lead's page.`); return; }
    setMsg(null);
    if (to === "implementation_pending") {        // sales ends here: moves straight on if already handed over, else the form
      try { await S.setStage(id, to); reload(); } catch { setHanding(lead); }
      return;
    }
    setData((d) => d && { ...d, leads: d.leads.map((l) => (l.id === id ? { ...l, stage: to } : l)) });   // move at once, then save
    try { await S.setStage(id, to); } catch (e) { setMsg(apiError(e, "Could not move the lead.")); }
    reload();
  }

  return (
    <div className="space-y-4">
      <FilterBar onReset={() => { setOwner(""); setPeriod("all"); }}>
        <FilterField label="Assigned to" width="w-48">
          <FilterSelect value={owner} onChange={(e) => setOwner(e.target.value)}>
            <option value="">{me?.sees_all ? "All assigned" : "Mine and unassigned"}</option>
            <option value="me">Mine</option>
            <option value="none">Unassigned</option>
            {me?.sees_all && team.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
          </FilterSelect>
        </FilterField>
        <FilterField label="Created" width="w-44">
          <FilterSelect value={period} onChange={(e) => setPeriod(e.target.value)}>
            <option value="all">Any time</option>
            <option value="this_week">This week</option>
            <option value="this_month">This month</option>
            <option value="last_month">Last month</option>
          </FilterSelect>
        </FilterField>
      </FilterBar>
      <ErrorText msg={error ?? msg} />
      <p className="text-xs text-slate-500">Drag a card to another column to move the lead.{data && data.total > data.leads.length ? ` Showing the latest ${data.leads.length} of ${data.total}.` : ""}</p>
      <div className="-mx-1 overflow-x-auto px-1 pb-2">
        <div className="flex gap-3">
          {S.STAGES.map((stage) => (
            <section key={stage} aria-label={STAGE_LABEL[stage]}
              onDragOver={(e) => { e.preventDefault(); setOver(stage); }} onDragLeave={() => setOver((o) => (o === stage ? null : o))}
              onDrop={(e) => { e.preventDefault(); setOver(null); const id = e.dataTransfer.getData("text/plain") || drag; if (id) void move(id, stage); setDrag(null); }}
              className={`flex w-64 shrink-0 flex-col rounded-2xl border bg-slate-50 ${over === stage ? "border-brand-400 ring-2 ring-brand-200" : "border-slate-200"}`}>
              <header className={`flex items-center justify-between rounded-t-2xl px-3.5 py-2.5 ${STAGE_WASH[stage]}`}>
                <span className="text-sm font-semibold leading-tight">{STAGE_LABEL[stage]}</span>
                <span className="text-lg font-bold tabular-nums">{cols[stage].length}</span>
              </header>
              <div className="flex max-h-[60vh] min-h-24 flex-col gap-2 overflow-y-auto p-2">
                {cols[stage].map((l) => (
                  <Link key={l.id} to={`/sales/lead/${l.id}`} draggable
                    onDragStart={(e) => { e.dataTransfer.setData("text/plain", l.id); e.dataTransfer.effectAllowed = "move"; setDrag(l.id); }}
                    onDragEnd={() => setDrag(null)}
                    className={`block cursor-grab rounded-xl border border-slate-200 bg-white px-3 py-2.5 shadow-sm transition hover:border-brand-300 active:cursor-grabbing ${drag === l.id ? "opacity-50" : ""}`}>
                    <span className="block truncate text-sm font-semibold text-ink">{l.company}</span>
                    <span className="block truncate text-xs text-slate-500">{[l.city, l.jobs_month ? `${l.jobs_month.toLocaleString("en-IN")} jobs` : ""].filter(Boolean).join(" · ") || "-"}</span>
                    <span className="mt-1 flex items-center justify-between gap-2 text-xs">
                      <span className="truncate text-slate-500">{l.owner_name || "Unassigned"}</span>
                      {l.next_followup && <span className={`whitespace-nowrap ${isOverdue(l.next_followup.due_at) ? "font-semibold text-rose-600" : "text-slate-400"}`}>{istDateTime(l.next_followup.due_at)}</span>}
                    </span>
                  </Link>
                ))}
                {cols[stage].length === 0 && <p className="px-1 py-3 text-center text-xs text-slate-400">No leads</p>}
              </div>
              {S.OPEN_STAGES.includes(stage) && (
                <Button size="sm" variant="ghost" className="m-2 mt-0" onClick={() => setAdding(stage)}>
                  <span className="inline-flex items-center gap-1 text-brand-600"><Plus className="h-4 w-4" />Add Lead</span>
                </Button>
              )}
            </section>
          ))}
        </div>
      </div>
      {adding && <LeadFormModal onClose={() => setAdding(null)} onSaved={(id) => {
        const to = adding === "implementation_pending" ? "decision_pending" : adding; setAdding(null);
        void (to !== "new" ? S.setStage(id, to).catch((e) => setMsg(apiError(e, "Added, but could not set its stage."))) : Promise.resolve()).then(reload);
        if (adding === "implementation_pending") void S.getLead(id).then(setHanding);
      }} />}
      {closing?.k === "won" && <WonModal lead={closing.lead} onClose={() => setClosing(null)} onDone={() => { setClosing(null); nav(`/sales/lead/${closing.lead.id}`); }} />}
      {handing && <HandoverModal lead={handing} onClose={() => { setHanding(null); reload(); }} onDone={() => { setHanding(null); reload(); }} />}
      {closing?.k === "lost" && <LostModal lead={closing.lead} onClose={() => setClosing(null)} onDone={() => { setClosing(null); reload(); }} />}
    </div>
  );
}
