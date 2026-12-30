/** Sales > Demo (2026-12-23, the phone app's "Final Menu & Goals" 2 on the website): complete demos and push to a
 * decision - demos only. Booked / need a result / done this month; demos whose time passed with no result (Give
 * result - moves the lead to Decision Pending), upcoming demos, and completed demos with their result and where the
 * lead is now. Backend GET /sales/demos?view=upcoming and ?view=completed. */
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { CalendarClock, CheckCheck, MessageSquareText, Video } from "lucide-react";
import * as S from "../../api/sales";
import { Button } from "../../components/ui/Button";
import { StatCard } from "../../components/ui/Card";
import { DataTable } from "../../components/ui/DataTable";
import { ErrorText, PhoneList, Section, StagePill, istDateTime, useLoad } from "./crm";
import { DemoFeedbackModal } from "./modals";

const RESULT: Record<string, string> = {
  very_interested: "Loved it", interested: "Liked it", another_demo: "Needs another demo",
  technical_discussion: "Technical talk next", not_interested: "Not a fit", no_show: "No show",
};
const resultOf = (d: S.Demo) => (d.status === "no_show" ? "No show" : RESULT[d.outcome] ?? "Done");
const isLink = (s: string) => /^https?:\/\//i.test(s.trim());
function monthStart(): number {
  const ist = new Date(Date.now() + 330 * 60000);
  return Date.UTC(ist.getUTCFullYear(), ist.getUTCMonth(), 1) - 330 * 60000;
}
const stop = (e: { stopPropagation: () => void }) => e.stopPropagation();

function Where({ d }: { d: S.Demo }) {
  if (d.demo_type === "online") {
    return isLink(d.place)
      ? <a href={d.place.trim()} target="_blank" rel="noreferrer" onClick={stop} className="inline-flex items-center gap-1 font-medium text-brand-700 hover:underline"><Video className="h-4 w-4" />Join</a>
      : <span className="text-slate-600">Online</span>;
  }
  return <span className="text-slate-600">{d.place || "At their office"}</span>;
}

export function DemoPage() {
  const nav = useNavigate();
  const coming = useLoad(() => S.listDemos("upcoming"));
  const done = useLoad(() => S.listDemos("completed"));
  const [feedback, setFeedback] = useState<S.Demo | null>(null);
  const now = Date.now();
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

      {noResult.length > 0 && (
        <Section edge="rose" title={`Demo done? No result yet · ${noResult.length}`}>
            <PhoneList rows={noResult} keyFor={(d) => d.id} to={(d) => `/sales/lead/${d.lead_id}`} title={(d) => d.company ?? ""} empty=""
              sub={(d) => <span className="font-medium text-rose-600">{istDateTime(d.at)}{d.with_name ? ` · with ${d.with_name}` : ""}</span>} action={(d) => <Button size="sm" onClick={() => setFeedback(d)}>Give result</Button>} />
            <div className="hidden md:block"><DataTable rows={noResult} keyFor={(d) => d.id} onRowClick={open}
              columns={[
                { header: "When", render: (d) => <span className="font-medium text-rose-600">{istDateTime(d.at)}</span> },
                { header: "Company", render: (d) => <span className="font-medium text-ink">{d.company}</span> },
                { header: "With", render: (d) => d.with_name || "-" },
                { header: "", className: "text-right", render: (d) => (
                  <span onClick={stop}><Button size="sm" onClick={() => setFeedback(d)}>Give result</Button></span>) },
              ]} /></div>
        </Section>
      )}

      <Section edge="cyan" title={`Upcoming demos · ${upcoming.length}`}>
          <PhoneList rows={upcoming} keyFor={(d) => d.id} to={(d) => `/sales/lead/${d.lead_id}`} title={(d) => d.company ?? ""} empty="No demo booked. Book demos from Follow up."
            sub={(d) => `${d.demo_type === "online" ? "Online" : "At their office"} · with ${d.with_name || "nobody yet"}`} right={(d) => <span className="font-medium text-cyan-700">{istDateTime(d.at)}</span>} />
          <div className="hidden md:block"><DataTable rows={upcoming} keyFor={(d) => d.id} onRowClick={open}
            emptyMessage="No demo booked. Book demos from Follow up - each demo is a step to a decision."
            columns={[
              { header: "When", render: (d) => <span className="font-medium text-ink">{istDateTime(d.at)}</span> },
              { header: "Company", render: (d) => <div><div className="font-medium text-ink">{d.company}</div><div className="text-xs text-slate-500">{d.contact_name}</div></div> },
              { header: "Where", render: (d) => <Where d={d} /> },
              { header: "Who joins", render: (d) => d.attendees || "-" },
              { header: "With", render: (d) => d.with_name || "-" },
            ]} /></div>
      </Section>

      <Section edge="emerald" title={`Completed · ${done.data?.counts.completed ?? completed.length}`}>
          <PhoneList rows={completed.slice(0, 50)} keyFor={(d) => d.id} to={(d) => `/sales/lead/${d.lead_id}`} title={(d) => d.company ?? ""} empty="No demo completed yet."
            sub={(d) => `${istDateTime(d.at)} · ${resultOf(d)}`} right={(d) => d.stage && <StagePill stage={d.stage} />} />
          <div className="hidden md:block"><DataTable rows={completed.slice(0, 50)} keyFor={(d) => d.id} onRowClick={open} emptyMessage="No demo completed yet."
            columns={[
              { header: "When", render: (d) => istDateTime(d.at) },
              { header: "Company", render: (d) => <span className="font-medium text-ink">{d.company}</span> },
              { header: "Result", render: (d) => <div><div className="font-medium">{resultOf(d)}</div>{d.outcome_note && <div className="text-xs text-slate-500">{d.outcome_note}</div>}</div> },
              { header: "Lead now", render: (d) => (d.stage ? <StagePill stage={d.stage} /> : "-") },
            ]} /></div>
        {completed.length > 50 && <p className="mt-2 text-xs text-slate-500">The latest 50 shown - the Calendar has the rest.</p>}
      </Section>

      {feedback && <DemoFeedbackModal demo={feedback} onClose={() => setFeedback(null)} onDone={() => { setFeedback(null); reload(); }} />}
    </div>
  );
}
