/** Mail intake (18 Dec 2026). Did every mailbox read in the last cycle, how many of today's mails
 *  did not become a job and why, how many wait for a person to route them, how many duplicates are
 *  held. Refreshed every minute (the server works it out once a minute).
 *  compact (the Dashboard Overview): only the numbers - the whole card opens the Mail intake tab,
 *  which shows it in full (reasons, unreadable mailboxes, the last 24 hours list). */
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ChevronRight, Mail } from "lucide-react";
import * as supportApi from "../../api/support";
import type { MailIntake } from "../../api/support";
import { Badge, SectionCard, formatWhen } from "./supportUi";

const STATUS: Record<MailIntake["status"], { tone: "green" | "amber" | "red"; label: string }> = {
  ok: { tone: "green", label: "Mail is coming in" },
  warn: { tone: "amber", label: "Needs a look" },
  down: { tone: "red", label: "Mail is not being read" },
};

function Box({ label, value, sub, bad }: { label: string; value: string | number; sub?: string; bad?: boolean }) {
  return (
    <div className={`rounded-lg border px-3 py-2.5 ${bad ? "border-rose-200 bg-rose-50" : "border-slate-100"}`}>
      <p className="text-xs text-slate-500">{label}</p>
      <p className={`text-xl font-semibold tabular-nums ${bad ? "text-rose-700" : "text-ink"}`}>{value}</p>
      {sub && <p className="text-xs text-slate-500">{sub}</p>}
    </div>
  );
}

export function MailIntakeCard({ compact = false }: { compact?: boolean }) {
  const [data, setData] = useState<MailIntake | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    const load = () => supportApi.getMailIntake().then((d) => { setData(d); setFailed(false); }).catch(() => setFailed(true));
    load();
    const t = window.setInterval(load, 60000);
    return () => window.clearInterval(t);
  }, []);

  const notJobs = (data?.today_not_jobs ?? []).reduce((n, x) => n + x.count, 0);
  const st = data ? STATUS[data.status] : null;
  const card = (
    <SectionCard title="Mail intake" icon={<Mail className="h-5 w-5" />}
      extra={<>
        {st && <Badge tone={st.tone}>{st.label}</Badge>}
        {data?.last_cycle_at && <span className="text-xs text-slate-500">Last read {formatWhen(data.last_cycle_at)}</span>}
        {compact && <span className="inline-flex items-center text-sm font-medium text-brand-700">Details <ChevronRight className="h-4 w-4" /></span>}
      </>}>
      {failed && !data && <p className="text-sm text-slate-500">Could not load the mail intake status.</p>}
      {data && (
        <div className="space-y-4">
          <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
            <Box label="Mailboxes read" value={`${data.mailboxes_ok} / ${data.mailboxes_total}`}
              sub={data.last_cycle_stale ? "No read for 15+ min" : "in the last cycle"}
              bad={data.last_cycle_stale || data.mailbox_errors.length > 0} />
            <Box label="Mails today" value={data.today_received} sub={`${data.today_jobs} became jobs`} />
            <Box label="Did not become a job" value={notJobs} sub="today" bad={notJobs > 0} />
            <Box label="Waiting to be routed" value={data.waiting_route}
              sub={data.waiting_route_since ? `oldest ${formatWhen(data.waiting_route_since)}` : "customer not found"} bad={data.waiting_route > 0} />
            <Box label="Held as duplicate" value={data.held_duplicates}
              sub={data.held_duplicates_since ? `oldest ${formatWhen(data.held_duplicates_since)}` : "waiting for a decision"} />
          </div>
          {!compact && data.mailbox_errors.length > 0 && (
            <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-700">
              <p className="font-medium">Mailboxes that could not be read in the last cycle:</p>
              <ul className="mt-1 list-disc pl-5">{data.mailbox_errors.map((e) => <li key={e} className="break-all">{e}</li>)}</ul>
            </div>
          )}
          {!compact && data.today_not_jobs.length > 0 && (
            <div className="flex flex-wrap gap-2">
              {data.today_not_jobs.map((x) => <Badge key={x.key} tone="amber">{x.label}: {x.count}</Badge>)}
            </div>
          )}
          {!compact && data.recent_problems.length > 0 && (
            <div>
              <p className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-slate-500">Last 24 hours - mails that did not become a job</p>
              <ul className="divide-y divide-slate-100 text-sm">
                {data.recent_problems.map((p, i) => (
                  <li key={i} className="flex flex-wrap items-baseline gap-x-3 gap-y-0.5 py-1.5">
                    <span className="w-28 shrink-0 text-xs text-slate-500">{formatWhen(p.at)}</span>
                    <span className="font-medium text-ink">{p.reason}</span>
                    <span className="min-w-0 flex-1 truncate text-slate-600" title={`${p.sender} - ${p.subject}`}>{p.sender}{p.subject ? ` - ${p.subject}` : ""}</span>
                    {p.note && <span className="w-full text-xs text-slate-500">{p.note}</span>}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}
    </SectionCard>
  );
  if (!compact) return card;
  return (
    <Link to="/support?tab=mail" className="block rounded-xl transition-shadow hover:shadow-md" title="Open Mail intake details">
      {card}
    </Link>
  );
}
