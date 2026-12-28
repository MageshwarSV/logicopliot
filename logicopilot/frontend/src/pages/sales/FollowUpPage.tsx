/** Sales > Follow up (2026-12-23, the phone app's "Final Menu & Goals" 3 on the website): follow up for demos and
 * purchase decisions. Decision - Decision Pending leads (stuck first): hand over to Support when they agree.
 * Book a demo - Discussion leads (stuck 7+ days with no demo first, then due today, then later); On Hold below.
 * Backend GET /sales/pipeline (100 a stage, best first). */
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { AlarmClock, CalendarPlus, Hourglass, Phone, Rocket } from "lucide-react";
import * as S from "../../api/sales";
import { Button } from "../../components/ui/Button";
import { StatCard } from "../../components/ui/Card";
import { DataTable } from "../../components/ui/DataTable";
import { Tabs } from "../../components/ui/Tabs";
import { ErpPill, ErrorText, FIT_LABEL, Section, telOf, useLoad } from "./crm";
import { STEP_LABEL, dueText } from "./leadParts";

type Part = "decision" | "demo";
const stop = (e: { stopPropagation: () => void }) => e.stopPropagation();

function endOfToday(): number {
  const ist = new Date(Date.now() + 330 * 60000);
  return Date.UTC(ist.getUTCFullYear(), ist.getUTCMonth(), ist.getUTCDate() + 1) - 330 * 60000;
}
const dueToday = (l: S.PipeLead, end: number) => !!l.next_step_at && new Date(l.next_step_at).getTime() < end;

function LeadTable({ rows, action, empty }: { rows: S.PipeLead[]; action: "handover" | "demo"; empty: string }) {
  const nav = useNavigate();
  return (
    <DataTable rows={rows} keyFor={(l) => l.id} onRowClick={(l) => nav(`/sales/lead/${l.id}`)} emptyMessage={empty}
      columns={[
        { header: "Company", render: (l) => (
          <div>
            <div className="font-medium text-ink">{l.company}</div>
            {l.erp && <div className="mt-1"><ErpPill erp={`${l.erp}${l.erp_fit !== "unknown" ? ` · ${FIT_LABEL[l.erp_fit]}` : ""}`} fit={l.erp_fit} /></div>}
          </div>) },
        { header: "Jobs / month", render: (l) => (l.jobs_month ? l.jobs_month.toLocaleString("en-IN") : "-") },
        { header: "Next step", render: (l) => {
          if (!l.next_step_type) return <span className="text-slate-400">None</span>;
          const d = dueText(l.next_step_at);
          return <div><div>{STEP_LABEL[l.next_step_type]}</div><div className={`text-xs ${d.late ? "font-semibold text-rose-600" : "text-slate-500"}`}>{d.text}</div></div>;
        } },
        { header: "Why it waits", render: (l) => (l.stuck
          ? <span className="font-semibold text-rose-600">{l.stuck.text}</span>
          : <span className="text-slate-500">{l.days_in_stage} days in this stage</span>) },
        { header: "Owner", render: (l) => l.owner_name || "-" },
        { header: "", className: "text-right", render: (l) => (
          <span className="inline-flex gap-2" onClick={stop}>
            {l.phone && <a href={telOf(l.phone)} data-lead={l.id} className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"><Phone className="h-3.5 w-3.5" />Call</a>}
            {action === "handover"
              ? <Button size="sm" onClick={() => nav(`/sales/lead/${l.id}?do=handover`)}><span className="inline-flex items-center gap-1"><Rocket className="h-3.5 w-3.5" />Agreed - hand over</span></Button>
              : <Button size="sm" onClick={() => nav(`/sales/lead/${l.id}?do=demo`)}><span className="inline-flex items-center gap-1"><CalendarPlus className="h-3.5 w-3.5" />Book demo</span></Button>}
          </span>) },
      ]} />
  );
}

export function FollowUpPage() {
  const { data, error } = useLoad(S.getPipeline);
  const [part, setPart] = useState<Part>("decision");
  const stage = (k: S.Stage) => data?.stages.find((x) => x.stage === k);
  const end = endOfToday();
  const deciding = stage("decision_pending")?.leads ?? [];
  const decidingCount = stage("decision_pending")?.count ?? 0;
  const talking = stage("discussion")?.leads ?? [];
  const talkingCount = stage("discussion")?.count ?? 0;
  const hold = stage("on_hold")?.leads ?? [];
  const stuck = talking.filter((l) => l.stuck);
  const due = talking.filter((l) => !l.stuck && dueToday(l, end));
  const later = talking.filter((l) => !l.stuck && !dueToday(l, end));
  const dueAll = [...deciding, ...talking].filter((l) => dueToday(l, end)).length;
  const more = (shown: number, total: number) =>
    total > shown ? <p className="mt-2 text-xs text-slate-500">Best {shown} of {total} shown - Leads has the rest.</p> : null;

  return (
    <div className="space-y-5">
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
        <StatCard label="To decide" value={data ? decidingCount : "…"} icon={<Hourglass className="h-5 w-5" />} tone="accent"
          onClick={() => setPart("decision")} active={part === "decision"} />
        <StatCard label="To book a demo" value={data ? talkingCount : "…"} icon={<CalendarPlus className="h-5 w-5" />} tone="brand"
          onClick={() => setPart("demo")} active={part === "demo"} />
        <StatCard label="Due today" value={data ? dueAll : "…"} icon={<AlarmClock className="h-5 w-5" />} tone="cyan" />
      </div>
      <Tabs value={part} onChange={(k) => setPart(k as Part)} items={[
        { key: "decision", label: "Decision", count: data ? decidingCount : undefined },
        { key: "demo", label: "Book a demo", count: data ? talkingCount : undefined },
      ]} />
      <ErrorText msg={error} />

      {part === "decision" ? (
        <Section title="Waiting for a decision" actions={<span className="text-xs text-slate-500">They have seen the demo - follow up until they decide.</span>}>
          <LeadTable rows={deciding} action="handover" empty="No lead waiting for a decision. After a demo, its result moves the lead here." />
          {more(deciding.length, decidingCount)}
        </Section>
      ) : (
        <>
          {stuck.length > 0 && (
            <Section title={`Stuck - book a demo · ${stuck.length}`}>
              <LeadTable rows={stuck} action="demo" empty="" />
            </Section>
          )}
          <Section title={`Due today · ${due.length}`}>
            <LeadTable rows={due} action="demo" empty="Nothing due today in Discussion." />
          </Section>
          <Section title={`Later · ${later.length}`}>
            <LeadTable rows={later} action="demo" empty="No other lead in Discussion." />
            {more(talking.length, talkingCount)}
          </Section>
          {hold.length > 0 && (
            <Section title={`On Hold · ${stage("on_hold")?.count ?? hold.length}`}>
              <LeadTable rows={hold} action="demo" empty="" />
            </Section>
          )}
        </>
      )}
    </div>
  );
}
