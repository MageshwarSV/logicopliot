/** Calendar (2026-12-22): Meetings & Demos and Follow-ups in one dated list - Today, Overdue, Upcoming, Done.
 * A follow-up row is the lead's next step (Done / Cancel); a demo row has Feedback / Reschedule / Cancel. */
import { useMemo, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { Check, Plus, Presentation, X } from "lucide-react";
import * as S from "../../api/sales";
import { Button } from "../../components/ui/Button";
import { Card } from "../../components/ui/Card";
import { DataTable } from "../../components/ui/DataTable";
import { FilterSelect } from "../../components/ui/FilterBar";
import { Pill } from "../../components/ui/StatusBadge";
import { Tabs } from "../../components/ui/Tabs";
import { Company, ErrorText, KIND_LABEL, LeadActions, OUTCOME_LABEL, StagePill, istDateTime, todayIst, useLoad, useSales } from "./crm";
import { STEP_LABEL } from "./leadParts";
import {
  CancelFollowUpModal, DemoFeedbackModal, DemoModal, DemoMoveModal, FollowUpDoneModal, FollowUpModal, LeadPickerModal,
} from "./modals";

type View = "today" | "overdue" | "upcoming" | "done";
type Row = { key: string; at: string; fu?: S.FollowUp; demo?: S.Demo };
const DEMO_STATUS: Record<S.Demo["status"], string> = { planned: "Scheduled", done: "Completed", cancelled: "Cancelled", no_show: "No show" };
const FU_VIEW: Record<View, string> = { today: "today", overdue: "overdue", upcoming: "upcoming", done: "completed" };

export function CalendarPage() {
  const [params, setParams] = useSearchParams();
  const view = (params.get("view") as View) || "today";
  const owner = params.get("owner") ?? "";
  const { me, team } = useSales();
  const nav = useNavigate();
  const fus = useLoad(() => S.listFollowUps(FU_VIEW[view], owner), [view, owner]);
  const demos = useLoad(() => S.listDemos("all"), []);
  const [dlg, setDlg] = useState<
    | { k: "fuDone" | "fuCancel"; f: S.FollowUp } | { k: "feedback" | "move" | "cancel" | "details"; d: S.Demo }
    | { k: "pick"; what: "fu" | "demo" } | { k: "newFu" | "newDemo"; lead: S.Lead } | null>(null);
  const set = (k: string, v: string) => { const p = new URLSearchParams(params); if (v) p.set(k, v); else p.delete(k); setParams(p, { replace: true }); };

  const today = todayIst();
  const day = (iso: string) => new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(new Date(iso));
  const demoIn = (v: View, d: S.Demo) => {
    if (v === "done") return d.status !== "planned";
    if (d.status !== "planned") return false;
    const k = day(d.at);
    return v === "today" ? k === today : v === "overdue" ? k < today : k > today;
  };
  const allDemos = demos.data?.demos ?? [];
  const rows: Row[] = useMemo(() => {
    const out: Row[] = [
      ...(fus.data?.followups ?? []).map((f) => ({ key: `f-${f.id}`, at: view === "done" ? f.done_at ?? f.due_at : f.due_at, fu: f })),
      ...allDemos.filter((d) => demoIn(view, d)).map((d) => ({ key: `d-${d.id}`, at: d.at, demo: d })),
    ];
    return out.sort((a, b) => (view === "done" ? b.at.localeCompare(a.at) : a.at.localeCompare(b.at)));
  }, [fus.data, allDemos, view]); // eslint-disable-line react-hooks/exhaustive-deps
  const c = fus.data?.counts ?? {};
  const n = (v: View) => v === "done" ? undefined : (c[FU_VIEW[v]] ?? 0) + allDemos.filter((d) => demoIn(v, d)).length;
  const reload = () => { setDlg(null); fus.reload(); demos.reload(); };

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Tabs value={view} onChange={(v) => set("view", v)} items={[
          { key: "today", label: "Today", count: n("today") }, { key: "overdue", label: "Overdue", count: n("overdue") },
          { key: "upcoming", label: "Upcoming", count: n("upcoming") }, { key: "done", label: "Done" },
        ]} />
        <div className="flex flex-wrap items-center gap-2">
          {me?.sees_all && (
            <div className="w-48">
              <FilterSelect value={owner} onChange={(e) => set("owner", e.target.value)} aria-label="Whose">
                <option value="">Everyone</option>
                <option value="me">Mine</option>
                {team.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
              </FilterSelect>
            </div>
          )}
          <Button variant="secondary" onClick={() => setDlg({ k: "pick", what: "demo" })}><span className="inline-flex items-center gap-1.5"><Presentation className="h-4 w-4" />Book demo</span></Button>
          <Button onClick={() => setDlg({ k: "pick", what: "fu" })}><span className="inline-flex items-center gap-1.5"><Plus className="h-4 w-4" />Plan a call</span></Button>
        </div>
      </div>
      <ErrorText msg={fus.error || demos.error} />
      <Card>
        <DataTable rows={rows} keyFor={(r) => r.key} onRowClick={(r) => nav(`/sales/lead/${r.fu?.lead_id ?? r.demo?.lead_id}`)}
          emptyMessage={view === "overdue" ? "Nothing overdue." : view === "today" ? "Nothing for today." : "Nothing here."}
          columns={[
            { header: "When (IST)", render: (r) => <span className={view === "overdue" ? "font-semibold text-rose-600" : "font-medium text-ink"}>{istDateTime(r.at)}</span> },
            { header: "What", render: (r) => r.demo
              ? <Pill tone="violet">{r.demo.demo_type === "online" ? "Online demo" : "In-person demo"}</Pill>
              : <Pill tone={view === "overdue" ? "rose" : "brand"}>{r.fu?.step ? STEP_LABEL[r.fu.step] : KIND_LABEL[r.fu?.kind ?? "call"]}</Pill> },
            { header: "Lead", render: (r) => { const x = r.fu ?? r.demo; return (
              <div><Company id={x?.lead_id} name={x?.company} className="font-medium text-ink" /><div className="text-xs text-slate-500">{[x?.contact_name, x?.phone].filter(Boolean).join(" · ")}</div></div>); } },
            { header: "Stage", render: (r) => { const st = r.fu?.stage ?? r.demo?.stage; return st ? <StagePill stage={st} /> : "-"; } },
            { header: "Who", render: (r) => r.demo ? r.demo.with_name : r.fu?.owner_name || "-" },
            { header: view === "done" ? "Outcome" : "Notes", className: "whitespace-normal", render: (r) => r.demo
              ? <span className="text-sm">{r.demo.status !== "planned" ? `${DEMO_STATUS[r.demo.status]}${r.demo.outcome ? `: ${OUTCOME_LABEL[r.demo.outcome] ?? r.demo.outcome}` : ""}` : r.demo.attendees || r.demo.note || "-"}</span>
              : view === "done" ? <span className="text-sm"><span className="text-slate-500">{r.fu?.status === "done" ? "Done" : "Cancelled"}: </span>{r.fu?.outcome}</span>
                : <span className="text-sm text-slate-600">{r.fu?.note || "-"}</span> },
            { header: "", render: (r) => {
              if (r.fu && r.fu.status === "open") return (
                <div className="flex items-center gap-0.5" onClick={(e) => e.stopPropagation()}>
                  <LeadActions lead={{ id: r.fu.lead_id, phone: r.fu.phone ?? "" }} />
                  <Button size="sm" variant="ghost" onClick={() => setDlg({ k: "fuDone", f: r.fu! })} aria-label="Done"><Check className="h-4 w-4 text-emerald-600" /></Button>
                  <Button size="sm" variant="ghost" onClick={() => setDlg({ k: "fuCancel", f: r.fu! })} aria-label="Cancel"><X className="h-4 w-4 text-slate-400" /></Button>
                </div>);
              if (r.demo && r.demo.status === "planned") return (
                <div className="flex gap-2" onClick={(e) => e.stopPropagation()}>
                  <Button size="sm" onClick={() => setDlg({ k: "feedback", d: r.demo! })}>{view === "overdue" ? "How did it go?" : "Feedback"}</Button>
                  <Button size="sm" variant="secondary" onClick={() => setDlg({ k: "move", d: r.demo! })}>Reschedule</Button>
                  <Button size="sm" variant="ghost" onClick={() => setDlg({ k: "cancel", d: r.demo! })}>Cancel</Button>
                </div>);
              if (r.demo) return <div onClick={(e) => e.stopPropagation()}><Button size="sm" variant="ghost" onClick={() => setDlg({ k: "details", d: r.demo! })}>Details</Button></div>;
              return null;
            } },
          ]} />
      </Card>
      {dlg?.k === "fuDone" && <FollowUpDoneModal followup={dlg.f} onClose={() => setDlg(null)} onDone={reload} />}
      {dlg?.k === "fuCancel" && <CancelFollowUpModal followup={dlg.f} onClose={() => setDlg(null)} onDone={reload} />}
      {dlg?.k === "feedback" && <DemoFeedbackModal demo={dlg.d} onClose={() => setDlg(null)} onDone={reload} />}
      {(dlg?.k === "move" || dlg?.k === "cancel") && <DemoMoveModal demo={dlg.d} cancel={dlg.k === "cancel"} onClose={() => setDlg(null)} onDone={reload} />}
      {dlg?.k === "details" && <DemoModal lead={{ id: dlg.d.lead_id, company: dlg.d.company ?? "", erp: dlg.d.erp, jobs_month: dlg.d.jobs_month, pain_points: dlg.d.pain_points, streams: dlg.d.streams }}
        demo={dlg.d} onClose={() => setDlg(null)} onDone={reload} />}
      {dlg?.k === "pick" && <LeadPickerModal title={dlg.what === "demo" ? "Book a demo" : "Plan a call"} onClose={() => setDlg(null)}
        onPick={(l) => setDlg({ k: dlg.what === "demo" ? "newDemo" : "newFu", lead: l })} />}
      {dlg?.k === "newFu" && <FollowUpModal leadId={dlg.lead.id} onClose={() => setDlg(null)} onDone={reload} />}
      {dlg?.k === "newDemo" && <DemoModal lead={dlg.lead} onClose={() => setDlg(null)} onDone={reload} />}
    </div>
  );
}
