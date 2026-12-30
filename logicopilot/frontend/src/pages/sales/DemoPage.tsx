/** Sales > Demo (2026-12-23, the phone app's "Final Menu & Goals" 2 on the website): complete demos and push to a
 * decision - demos only. Booked / need a result / done this month; demos whose time passed with no result (Give
 * result - moves the lead to Decision Pending), upcoming demos, and completed demos with their result and where the
 * lead is now. Backend GET /sales/demos?view=upcoming and ?view=completed. */
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { CalendarClock, CheckCheck, MessageSquareText } from "lucide-react";
import * as S from "../../api/sales";
import { Button } from "../../components/ui/Button";
import { StatCard } from "../../components/ui/Card";
import { DataTable } from "../../components/ui/DataTable";
import { DemoRows, InviteModal, NextDemo } from "./ComingDemos";
import { Company, ErrorText, PhoneList, Section, StagePill, istDateTime, useLoad } from "./crm";
import { DemoFeedbackModal } from "./modals";

const RESULT: Record<string, string> = {
  very_interested: "Loved it", interested: "Liked it", another_demo: "Needs another demo",
  technical_discussion: "Technical talk next", not_interested: "Not a fit", no_show: "No show",
};
const resultOf = (d: S.Demo) => (d.status === "no_show" ? "No show" : RESULT[d.outcome] ?? "Done");
function monthStart(): number {
  const ist = new Date(Date.now() + 330 * 60000);
  return Date.UTC(ist.getUTCFullYear(), ist.getUTCMonth(), 1) - 330 * 60000;
}
const stop = (e: { stopPropagation: () => void }) => e.stopPropagation();

export function DemoPage() {
  const nav = useNavigate();
  const coming = useLoad(() => S.listDemos("upcoming"));
  const done = useLoad(() => S.listDemos("completed"));
  const [feedback, setFeedback] = useState<S.Demo | null>(null);
  const [invite, setInvite] = useState<S.Demo | null>(null);
  const now = Date.now() - 3600000;           // a demo is asked about an hour after its start; till then it is still on
  const planned = coming.data?.demos ?? [];
  const noResult = planned.filter((d) => new Date(d.at).getTime() < now).sort((a, b) => a.at.localeCompare(b.at));
  const upcoming = planned.filter((d) => new Date(d.at).getTime() >= now);
  const completed = done.data?.demos ?? [];
  const from = monthStart();
  const thisMonth = completed.filter((d) => d.status === "done" && new Date(d.at).getTime() >= from).length;
  const open = (d: S.Demo) => nav(`/sales/lead/${d.lead_id}`);
  const reload = () => { coming.reload(); done.reload(); };

  return (
    <div className="space-y-5">
      <div className="grid grid-cols-3 gap-2 sm:gap-4">
        <StatCard edge label="Booked" value={coming.data ? upcoming.length : "…"} icon={<CalendarClock className="h-5 w-5" />} tone="brand" />
        <StatCard edge label="Need a result" value={coming.data ? noResult.length : "…"} icon={<MessageSquareText className="h-5 w-5" />} tone="accent" />
        <StatCard edge label="Done this month" value={done.data ? thisMonth : "…"} icon={<CheckCheck className="h-5 w-5" />} tone="emerald" />
      </div>
      <ErrorText msg={coming.error ?? done.error} />

      <Section edge="cyan" title={`Upcoming demos · ${upcoming.length}`}>
          {upcoming.length === 0 ? <p className="text-sm text-slate-500">No demo booked. Book demos from Follow up - each demo is a step to a decision.</p> : (
            <div className="space-y-2.5">
              <NextDemo demo={upcoming[0]} onInvite={setInvite} />
              <DemoRows demos={upcoming.slice(1)} onInvite={setInvite} />
            </div>
          )}
      </Section>

      {noResult.length > 0 && (
        <Section edge="rose" title={`Demo done? No result yet · ${noResult.length}`}>
            <PhoneList rows={noResult} keyFor={(d) => d.id} to={(d) => `/sales/lead/${d.lead_id}`} title={(d) => <Company id={d.lead_id} name={d.company} />} empty=""
              sub={(d) => <span className="font-medium text-rose-600">{istDateTime(d.at)}{d.with_name ? ` · with ${d.with_name}` : ""}</span>} action={(d) => <Button size="sm" onClick={() => setFeedback(d)}>Give result</Button>} />
            <div className="hidden md:block"><DataTable rows={noResult} keyFor={(d) => d.id} onRowClick={open}
              columns={[
                { header: "When", render: (d) => <span className="font-medium text-rose-600">{istDateTime(d.at)}</span> },
                { header: "Company", render: (d) => <Company id={d.lead_id} name={d.company} className="font-medium text-ink" /> },
                { header: "With", render: (d) => d.with_name || "-" },
                { header: "", className: "text-right", render: (d) => (
                  <span onClick={stop}><Button size="sm" onClick={() => setFeedback(d)}>Give result</Button></span>) },
              ]} /></div>
        </Section>
      )}

      <Section edge="emerald" title={`Completed · ${done.data?.counts.completed ?? completed.length}`}>
          <PhoneList rows={completed.slice(0, 50)} keyFor={(d) => d.id} to={(d) => `/sales/lead/${d.lead_id}`} title={(d) => <Company id={d.lead_id} name={d.company} />} empty="No demo completed yet."
            sub={(d) => `${istDateTime(d.at)} · ${resultOf(d)}`} right={(d) => d.stage && <StagePill stage={d.stage} />} />
          <div className="hidden md:block"><DataTable rows={completed.slice(0, 50)} keyFor={(d) => d.id} onRowClick={open} emptyMessage="No demo completed yet."
            columns={[
              { header: "When", render: (d) => istDateTime(d.at) },
              { header: "Company", render: (d) => <Company id={d.lead_id} name={d.company} className="font-medium text-ink" /> },
              { header: "Result", render: (d) => <div><div className="font-medium">{resultOf(d)}</div>{d.outcome_note && <div className="text-xs text-slate-500">{d.outcome_note}</div>}</div> },
              { header: "Lead now", render: (d) => (d.stage ? <StagePill stage={d.stage} /> : "-") },
            ]} /></div>
        {completed.length > 50 && <p className="mt-2 text-xs text-slate-500">The latest 50 shown - the Calendar has the rest.</p>}
      </Section>

      {invite && <InviteModal demo={invite} onClose={() => setInvite(null)} onDone={reload} />}
      {feedback && <DemoFeedbackModal demo={feedback} onClose={() => setFeedback(null)} onDone={() => { setFeedback(null); reload(); }} />}
    </div>
  );
}
