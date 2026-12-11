/** Follow-ups: Today, Overdue (highlighted), Upcoming, Completed - mark done and plan the next. */
import { useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { Check, Plus, X } from "lucide-react";
import * as S from "../../api/sales";
import { Button } from "../../components/ui/Button";
import { Card } from "../../components/ui/Card";
import { DataTable } from "../../components/ui/DataTable";
import { FilterSelect } from "../../components/ui/FilterBar";
import { Pill } from "../../components/ui/StatusBadge";
import { Tabs } from "../../components/ui/Tabs";
import { ErrorText, KIND_LABEL, LeadActions, OUTCOME_LABEL, StagePill, istDateTime, useLoad, useSales } from "./crm";
import { CancelFollowUpModal, DemoMoveModal, DemoFeedbackModal, DemoModal, FollowUpDoneModal, FollowUpModal, LeadPickerModal } from "./modals";

export function FollowUpsPage() {
  const [params, setParams] = useSearchParams();
  const view = params.get("view") ?? "today";
  const owner = params.get("owner") ?? "";
  const { me, team } = useSales();
  const nav = useNavigate();
  const { data, error, reload } = useLoad(() => S.listFollowUps(view, owner), [view, owner]);
  const [doneFu, setDoneFu] = useState<S.FollowUp | null>(null);
  const [cancelFu, setCancelFu] = useState<S.FollowUp | null>(null);
  const [picking, setPicking] = useState(false);
  const [forLead, setForLead] = useState<S.Lead | null>(null);
  const set = (k: string, v: string) => { const p = new URLSearchParams(params); if (v) p.set(k, v); else p.delete(k); setParams(p, { replace: true }); };
  const c = data?.counts ?? {};
  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Tabs value={view} onChange={(v) => set("view", v)} items={[
          { key: "today", label: "Today", count: c.today ?? undefined },
          { key: "overdue", label: "Overdue", count: c.overdue ?? undefined },
          { key: "upcoming", label: "Upcoming", count: c.upcoming ?? undefined },
          { key: "completed", label: "Completed" },
        ]} />
        <div className="flex flex-wrap items-center gap-3">
        {me?.sees_all && (
          <div className="w-52">
            <FilterSelect value={owner} onChange={(e) => set("owner", e.target.value)} aria-label="Whose follow-ups">
              <option value="">Everyone</option>
              <option value="me">Mine</option>
              {team.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
            </FilterSelect>
          </div>
        )}
        <Button onClick={() => setPicking(true)}><span className="inline-flex items-center gap-1.5"><Plus className="h-4 w-4" />Add Follow-up</span></Button>
        </div>
      </div>
      <ErrorText msg={error} />
      <Card>
        {data && (
          <DataTable rows={data.followups} keyFor={(f) => f.id} onRowClick={(f) => nav(`/sales/lead/${f.lead_id}`)}
            emptyMessage={view === "overdue" ? "Nothing overdue." : view === "today" ? "Nothing due today." : "Nothing here."}
            columns={[
              { header: "Due", render: (f) => <span className={view === "overdue" ? "font-semibold text-rose-600" : ""}>{istDateTime(f.due_at)}</span> },
              { header: "Type", render: (f) => <Pill tone={view === "overdue" ? "rose" : "brand"}>{KIND_LABEL[f.kind]}</Pill> },
              { header: "Lead", render: (f) => <div><div className="font-medium text-ink">{f.company}</div><div className="text-xs text-slate-500">{[f.contact_name, f.phone].filter(Boolean).join(" · ")}</div></div> },
              { header: "Status", render: (f) => f.stage ? <StagePill stage={f.stage} /> : "-" },
              { header: "Assigned to", render: (f) => f.owner_name || <span className="text-slate-400">Unassigned</span> },
              { header: view === "completed" ? "Outcome" : "Notes", className: "whitespace-normal", render: (f) => view === "completed"
                ? <div className="max-w-md text-sm"><span className="text-slate-500">{f.status === "done" ? "Done" : "Cancelled"} {istDateTime(f.done_at)}: </span>{f.outcome}{f.next_action && <div className="text-xs text-slate-500">Next: {f.next_action}</div>}</div>
                : <span className="text-sm text-slate-600">{f.note || "-"}</span> },
              { header: "Actions", render: (f) => f.status === "open" ? (
                <div className="flex items-center gap-0.5" onClick={(e) => e.stopPropagation()}>
                  <LeadActions lead={{ id: f.lead_id, phone: f.phone ?? "" }} />
                  <Button size="sm" variant="ghost" onClick={() => setDoneFu(f)} title="Done" aria-label="Done"><Check className="h-4 w-4 text-emerald-600" /></Button>
                  <Button size="sm" variant="ghost" onClick={() => setCancelFu(f)} title="Cancel" aria-label="Cancel"><X className="h-4 w-4 text-slate-400" /></Button>
                </div>) : <Link to={`/sales/lead/${f.lead_id}`} className="font-medium text-brand-600" onClick={(e) => e.stopPropagation()}>Open</Link> },
            ]} />
        )}
      </Card>
      {doneFu && <FollowUpDoneModal followup={doneFu} onClose={() => setDoneFu(null)} onDone={() => { setDoneFu(null); reload(); }} />}
      {cancelFu && <CancelFollowUpModal followup={cancelFu} onClose={() => setCancelFu(null)} onDone={() => { setCancelFu(null); reload(); }} />}
      {picking && <LeadPickerModal title="Add follow-up" onClose={() => setPicking(false)} onPick={(l) => { setPicking(false); setForLead(l); }} />}
      {forLead && <FollowUpModal leadId={forLead.id} onClose={() => setForLead(null)} onDone={() => { setForLead(null); reload(); }} />}
    </div>
  );
}

/** Demos: upcoming in date order, completed with outcomes, cancelled. */
export function DemosPage() {
  const [params, setParams] = useSearchParams();
  const view = params.get("view") ?? "upcoming";
  const nav = useNavigate();
  const { data, error, reload } = useLoad(() => S.listDemos(view), [view]);
  const [dlg, setDlg] = useState<{ k: "feedback" | "move" | "cancel" | "details"; d: S.Demo } | null>(null);
  const [picking, setPicking] = useState(false);
  const [forLead, setForLead] = useState<S.Lead | null>(null);
  const c = data?.counts ?? {};
  const close = () => { setDlg(null); reload(); };
  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Tabs value={view} onChange={(v) => setParams({ view: v }, { replace: true })} items={[
          { key: "upcoming", label: "Upcoming", count: c.upcoming }, { key: "completed", label: "Completed", count: c.completed },
          { key: "cancelled", label: "Cancelled", count: c.cancelled }, { key: "all", label: "All demos" },
        ]} />
        <Button onClick={() => setPicking(true)}><span className="inline-flex items-center gap-1.5"><Plus className="h-4 w-4" />Schedule Demo</span></Button>
      </div>
      <ErrorText msg={error} />
      <Card>
        {data && (
          <DataTable rows={data.demos} keyFor={(d) => d.id} onRowClick={(d) => nav(`/sales/lead/${d.lead_id}`)}
            emptyMessage={view === "upcoming" ? "No demos scheduled." : "Nothing here."}
            columns={[
              { header: "Date (IST)", render: (d) => <span className={view === "upcoming" && new Date(d.at).getTime() < Date.now() ? "font-semibold text-rose-600" : "font-medium text-ink"}>{istDateTime(d.at)}</span> },
              { header: "Company", render: (d) => <div><div className="font-medium text-ink">{d.company}</div><div className="text-xs text-slate-500">{d.contact_name}</div></div> },
              { header: "Type", render: (d) => (d.demo_type === "online" ? "Online" : "In person") },
              { header: "Conducted by", render: (d) => d.with_name },
              { header: "Status", render: (d) => <Pill tone={DEMO_TONE[d.status]}>{DEMO_STATUS[d.status]}</Pill> },
              { header: "Shipment types", render: (d) => <span className="text-xs">{d.streams.join(", ") || "-"}</span> },
              { header: view === "upcoming" ? "Attendees" : "Outcome", className: "whitespace-normal", render: (d) => view === "upcoming"
                ? <span className="text-sm">{d.attendees || "-"}</span>
                : <span className="text-sm">{d.outcome ? (OUTCOME_LABEL[d.outcome] ?? d.outcome) : d.outcome_note || "-"}</span> },
              { header: "Actions", render: (d) => d.status === "planned" ? (
                <div className="flex gap-2" onClick={(e) => e.stopPropagation()}>
                  <Button size="sm" onClick={() => setDlg({ k: "feedback", d })}>Feedback</Button>
                  <Button size="sm" variant="secondary" onClick={() => setDlg({ k: "move", d })}>Reschedule</Button>
                  <Button size="sm" variant="ghost" onClick={() => setDlg({ k: "cancel", d })}>Cancel</Button>
                </div>) : (
                <div onClick={(e) => e.stopPropagation()}><Button size="sm" variant="ghost" onClick={() => setDlg({ k: "details", d })}>Details</Button></div>) },
            ]} />
        )}
      </Card>
      {dlg?.k === "feedback" && <DemoFeedbackModal demo={dlg.d} onClose={() => setDlg(null)} onDone={close} />}
      {(dlg?.k === "move" || dlg?.k === "cancel") && <DemoMoveModal demo={dlg.d} cancel={dlg.k === "cancel"} onClose={() => setDlg(null)} onDone={close} />}
      {dlg?.k === "details" && <DemoModal lead={{ id: dlg.d.lead_id, company: dlg.d.company ?? "", erp: dlg.d.erp, jobs_month: dlg.d.jobs_month, pain_points: dlg.d.pain_points, streams: dlg.d.streams }}
                                          demo={dlg.d} onClose={() => setDlg(null)} onDone={close} />}
      {picking && <LeadPickerModal title="Schedule a demo" onClose={() => setPicking(false)} onPick={(l) => { setPicking(false); setForLead(l); }} />}
      {forLead && <DemoModal lead={forLead} onClose={() => setForLead(null)} onDone={() => { setForLead(null); reload(); }} />}
    </div>
  );
}


const DEMO_STATUS: Record<S.Demo["status"], string> = { planned: "Scheduled", done: "Completed", cancelled: "Cancelled", no_show: "No show" };
const DEMO_TONE: Record<S.Demo["status"], "brand" | "emerald" | "slate" | "rose"> = { planned: "brand", done: "emerald", cancelled: "slate", no_show: "rose" };
