/** Sales Dashboard (2026-12-23: the pipeline is the big band at the top - each stage opens the page that moves it
 * on). Sales Home (2026-12-22, replaces the dashboard of zeros): who to call or visit next, and why. Five numbers, the
 * "no next step" bar with Plan first calls, Work these first (lead score), the pipeline with ERP fit, meetings
 * today and this week, past demos to give feedback on, and one line for this month (backend GET /sales/home). */
import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { CalendarClock, ChevronRight, MapPin, Plus, Trophy, Video } from "lucide-react";
import * as S from "../../api/sales";
import { Button } from "../../components/ui/Button";
import { Card } from "../../components/ui/Card";
import { InviteModal, NextDemo, daysTo } from "./ComingDemos";
import { CeoView, ViewSwitch, firstView, type View } from "./CeoView";
import { Company, JobsBadge, ErpPill, ErrorText, Section, edgeOf, istDateTime, rupees, useLoad, useSales } from "./crm";
import { LeadFormModal } from "./LeadsPage";
import { PhoneSetup } from "./PhoneApp";
import { NextStepModal, STEP_LABEL, ScoreBadge, dueText } from "./leadParts";
import { DemoFeedbackModal } from "./modals";

const TZ = "Asia/Kolkata";
const TODAY = new Intl.DateTimeFormat("en-GB", { timeZone: TZ, weekday: "short", day: "numeric", month: "short" });
const HOUR = new Intl.DateTimeFormat("en-GB", { timeZone: TZ, hour: "numeric", hourCycle: "h23" });
const DAYNAME = new Intl.DateTimeFormat("en-GB", { timeZone: TZ, weekday: "short" });
const TIME = new Intl.DateTimeFormat("en-US", { timeZone: TZ, hour: "numeric", minute: "2-digit", hour12: true });
/** The pipeline band at the top (2026-12-23): the driving numbers. Each stage opens the menu page that moves it on. */
const FUNNEL: { key: S.Stage[]; label: string; todo: string; to: string; wash: string }[] = [
  { key: ["new"], label: "New", todo: "Call and introduce", to: "/sales/outreach", wash: "bg-brand-50 text-brand-900 hover:bg-brand-100" },
  { key: ["trying"], label: "Trying", todo: "Call again", to: "/sales/leads?stage=trying&sort=best", wash: "bg-orange-100 text-orange-900 hover:bg-orange-200" },
  { key: ["discussion"], label: "Discussion", todo: "Book a demo", to: "/sales/followup", wash: "bg-brand-100 text-brand-900 hover:bg-brand-200" },
  { key: ["demo_scheduled"], label: "Demo", todo: "Complete it, get the result", to: "/sales/demo", wash: "bg-cyan-100 text-cyan-900 hover:bg-cyan-200" },
  { key: ["decision_pending"], label: "Decision", todo: "Follow up to decide", to: "/sales/followup", wash: "bg-amber-100 text-amber-900 hover:bg-amber-200" },
  { key: ["implementation_pending"], label: "Implementation", todo: "Being set up by Support", to: "/sales/customers", wash: "bg-accent-100 text-accent-900 hover:bg-accent-200" },
  { key: ["won"], label: "Won", todo: "Customers", to: "/sales/customers", wash: "bg-emerald-100 text-emerald-900 hover:bg-emerald-200" },
];

function greeting() {
  const h = Number(HOUR.format(new Date()));
  return h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening";
}

function Tile({ label, value, note, tone = "text-emerald-700", red, onClick }: {
  label: string; value: number; note: string; tone?: string; red?: boolean; onClick?: () => void;
}) {
  return (
    <Card className={`p-4 ${edgeOf(red ? "rose" : "brand")} ${onClick ? "cursor-pointer hover:border-slate-300" : ""}`} onClick={onClick} role={onClick ? "button" : undefined}>
      <p className="text-xs font-medium text-slate-500">{label}</p>
      <p className={`mt-1 text-3xl font-bold ${red ? "text-rose-600" : "text-ink"}`}>{value}</p>
      <p className={`mt-1 text-xs font-semibold ${red ? "text-rose-600" : tone}`}>{note}</p>
    </Card>
  );
}

/** What each morning starts with (30 Dec 2026, Viswa): who we are talking to, late first, and demos - the ones that
 * are over and still need a result first. */
function Morning({ data, onFeedback }: { data: S.Home; onFeedback: (d: S.Demo) => void }) {
  const talk = data.discussion_pending;
  const demos = data.demo_pending;
  const more = (n: number, shown: number) => n > shown ? <p className="mt-2 text-xs text-slate-500">{n - shown} more in the list.</p> : null;
  return (
    <div className="grid gap-5 lg:grid-cols-2">
      <Section title={`Discussion pending · ${talk.count}`} actions={<Link to="/sales/leads?stage=discussion" className="text-sm font-semibold text-brand-600 hover:text-brand-700">See all ›</Link>}>
        {talk.leads.length === 0 ? <p className="text-sm text-slate-500">No lead in Discussion.</p> : (
          <ul className="-mx-2 divide-y divide-slate-100">
            {talk.leads.map((l) => {
              const due = dueText(l.next_step_at);
              return (
                <li key={l.id}>
                  <Link to={`/sales/lead/${l.id}`} className="flex items-center gap-3 rounded-lg px-2 py-2.5 hover:bg-slate-50">
                    <span className="min-w-0 flex-1">
                      <Company id={l.id} name={l.company} className="font-semibold text-ink" />
                      <span className="block truncate text-xs text-slate-500">{[l.next_step_type ? STEP_LABEL[l.next_step_type] : "", l.contact_name].filter(Boolean).join(" · ") || "-"}</span>
                    </span>
                    <span className={`shrink-0 text-sm ${due.late || !l.next_step_at ? "font-semibold text-rose-600" : "text-slate-500"}`}>{l.next_step_at ? due.text : "No next step"}</span>
                  </Link>
                </li>
              );
            })}
          </ul>
        )}
        {more(talk.count, talk.leads.length)}
      </Section>
      <Section edge="cyan" title={`Demo pending · ${demos.count}`} actions={<Link to="/sales/demo" className="text-sm font-semibold text-brand-600 hover:text-brand-700">See all ›</Link>}>
        {demos.demos.length === 0 ? <p className="text-sm text-slate-500">No demo booked.</p> : (
          <ul className="-mx-2 divide-y divide-slate-100">
            {demos.demos.map((d) => (
              <li key={d.id || d.lead_id} className="flex items-center gap-3 px-2 py-2.5">
                <Link to={`/sales/lead/${d.lead_id}`} className="min-w-0 flex-1 hover:underline">
                  <Company id={d.lead_id} name={d.company} className="font-semibold text-ink" />
                  <span className={`block truncate text-xs ${d.over ? "font-semibold text-rose-600" : "text-slate-500"}`}>{d.at ? istDateTime(d.at) : "No demo date"}</span>
                </Link>
                {d.over ? <Button size="sm" onClick={() => onFeedback(d as S.Demo)}>Did it happen?</Button>
                  : !d.id && <Link to={`/sales/lead/${d.lead_id}?do=demo`} className="shrink-0 text-sm font-semibold text-brand-600 hover:text-brand-700">Set date ›</Link>}
              </li>
            ))}
          </ul>
        )}
        {more(demos.count, demos.demos.length)}
      </Section>
    </div>
  );
}

export function HomePage() {
  const { data, error, reload } = useLoad(S.getHome);
  const { me } = useSales();
  const [picked, setPicked] = useState<View | null>(null);
  const nav = useNavigate();
  const [adding, setAdding] = useState(false);
  const [planning, setPlanning] = useState<string[] | null>(null);
  const [feedback, setFeedback] = useState<S.Demo | null>(null);
  const [invite, setInvite] = useState<S.Demo | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  if (error) return <ErrorText msg={error} />;
  if (!data) return <p className="text-sm text-slate-500">Loading…</p>;
  const view = picked ?? firstView(me?.level);
  const t = data.tiles;
  const next = data.ceo.coming[0];
  const planFirst = async () => {
    const r = await S.listLeads({ stage: "open", fit: "ready", contact: "never", due: "none", sort: "best" });
    if (!r.leads.length) setMsg("No Ready-ERP lead is waiting for a first call.");
    else setPlanning(r.leads.map((l) => l.id));
  };
  const openTotal = data.fits.ready + data.fits.coming + data.fits.other || 1;
  return (
    <div className="space-y-5">
      {/* the navy band goes on from the top bar; the first cards lie over its edge */}
      <div className="-mx-4 -mt-4 bg-ink px-4 pb-14 pt-4 sm:-mx-6 sm:-mt-6 sm:px-6 lg:-mx-8 lg:-mt-8 lg:px-8">
      <PhoneSetup />
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div className="flex w-full items-start justify-between gap-3 sm:w-auto sm:items-center sm:gap-6">
        <div>
          <h2 className="text-2xl font-bold text-white">{greeting()}, {data.name.split(" ")[0]}</h2>
          <p className="text-sm text-brand-200">{TODAY.format(new Date())} · {data.due_today} call{data.due_today === 1 ? "" : "s"} due · {data.meetings_today} meeting{data.meetings_today === 1 ? "" : "s"} today</p>
        </div>
        <Button variant="accent" className="shrink-0 !px-3" onClick={() => setAdding(true)}><span className="inline-flex items-center gap-1.5"><Plus className="h-4 w-4" />Add lead</span></Button>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <ViewSwitch view={view} onPick={setPicked} />
          <Link to="/sales/customers" className="inline-flex min-h-11 items-center gap-1 whitespace-nowrap rounded-lg bg-emerald-700 px-2 text-sm font-semibold text-white hover:bg-emerald-800">
            <Trophy className="h-4 w-4" /><span className="text-lg font-bold tabular-nums">{data.pipeline.won}</span>live customer{data.pipeline.won === 1 ? "" : "s"}</Link>
        </div>
      </div>
      </div>

      <div className="-mt-10 space-y-5">
      {next && (view === "sales" || daysTo(next.at) <= 0) && <NextDemo demo={next} onInvite={setInvite} />}
      {view === "ceo" ? <CeoView data={data} onSaved={reload} onInvite={setInvite} /> : <>
      <Morning data={data} onFeedback={setFeedback} />

      <Card className={`p-5 ${edgeOf("accent")}`}>
        <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-lg font-bold text-ink">Pipeline</h3>
          <Link to="/sales/pipeline" className="text-sm font-semibold text-brand-600 hover:text-brand-700">Open the board ›</Link>
        </div>
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-7">
          {FUNNEL.map((f, i) => (
            <Link key={f.label} to={f.to} className={`relative rounded-2xl px-2 py-5 text-center transition-colors ${f.wash}`}>
              <div className="text-4xl font-bold tabular-nums">{f.key.reduce((n, k) => n + (data.pipeline[k] ?? 0), 0)}</div>
              <div className="mt-2 text-sm font-semibold">{f.label}</div>
              <div className="mt-1 text-xs opacity-80">{f.todo} ›</div>
              {i < FUNNEL.length - 1 && <ChevronRight className="absolute -right-3 top-1/2 hidden h-5 w-5 -translate-y-1/2 text-slate-300 xl:block" />}
            </Link>
          ))}
        </div>
        <div className="mt-5 flex flex-wrap items-center gap-x-4 gap-y-2">
          <p className="text-xs text-slate-500">ERP fit across open leads</p>
          <div className="flex h-2.5 min-w-40 flex-1 overflow-hidden rounded-full bg-slate-200">
            <div className="bg-emerald-500" style={{ width: `${(data.fits.ready / openTotal) * 100}%` }} />
            <div className="bg-amber-500" style={{ width: `${(data.fits.coming / openTotal) * 100}%` }} />
          </div>
          <p className="flex flex-wrap gap-x-3 text-xs text-slate-600">
            <Link to="/sales/leads?stage=open&fit=ready&sort=best" className="hover:underline"><span className="mr-1 inline-block h-2 w-2 rounded-full bg-emerald-500" />Ready {data.fits.ready}</Link>
            <Link to="/sales/leads?stage=open&fit=coming&sort=best" className="hover:underline"><span className="mr-1 inline-block h-2 w-2 rounded-full bg-amber-500" />Coming {data.fits.coming}</Link>
            <span><span className="mr-1 inline-block h-2 w-2 rounded-full bg-slate-300" />Other / unknown {data.fits.other}</span>
          </p>
        </div>
      </Card>

      <div className="grid grid-cols-2 gap-4 md:grid-cols-3 xl:grid-cols-5">
        <Tile label="Customers (won + implementing)" value={t.customers} note={`+${t.customers_month} this month`} onClick={() => nav("/sales/customers")} />
        <Tile label="Leads on a ready ERP" value={t.ready} note={`of ${t.open} open`} onClick={() => nav("/sales/leads?stage=open&fit=ready&sort=best")} />
        <Tile label="Calls this week" value={t.calls} note={`${t.connected} connected`} />
        <Tile label="Demos this week" value={t.demos} note={`${t.demos_booked_today} booked today`} onClick={() => nav("/sales/calendar")} />
        <Tile label="No next step" value={t.no_next} note={t.no_next ? "fix ›" : "all planned"} red={t.no_next > 0} onClick={() => nav("/sales/leads?due=none&sort=best")} />
      </div>

      {msg && <p className="rounded-lg bg-emerald-50 px-3.5 py-2.5 text-sm text-emerald-800">{msg}</p>}
      {t.no_next > 0 && (
        <div className="flex flex-wrap items-center gap-3 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">
          <b>{t.no_next} lead{t.no_next === 1 ? " has" : "s have"} no next step.</b>
          <span className="text-amber-800">{data.first_calls > 0 ? `${data.first_calls} of them are on a Ready ERP and never called - plan 10 first calls a day.` : "Open them and set what happens next."}</span>
          <div className="ml-auto flex gap-2">
            {data.first_calls > 0 && <Button size="sm" onClick={() => void planFirst()}>Plan first calls ›</Button>}
            <Button size="sm" variant="secondary" onClick={() => nav("/sales/leads?due=none&sort=best")}>Open them</Button>
          </div>
        </div>
      )}

      <div className="grid gap-5 xl:grid-cols-5">
        <Section className="xl:col-span-3" title="Work these first"
          actions={<Link to="/sales/leads?stage=open&sort=best" className="text-sm font-semibold text-brand-600 hover:text-brand-700">Open as call list ›</Link>}>
          {data.work_first.length === 0 ? <p className="text-sm text-slate-500">No open leads yet.</p> : (
            <ul className="-mx-2 divide-y divide-slate-100">
              {data.work_first.map((l) => {
                const due = dueText(l.next_step_at);
                return (
                  <li key={l.id}>
                    <Link to={`/sales/lead/${l.id}`} className="flex items-center gap-3 rounded-lg px-2 py-2.5 hover:bg-slate-50">
                      <ScoreBadge score={l.score} />
                      <div className="min-w-0 flex-1">
                        {l.why.length > 0 && <p className="truncate text-xs font-semibold text-accent-700">{l.why.join(" · ")}</p>}
                        <Company id={l.id} name={l.company} className="font-semibold text-ink" />
                        <p className="truncate text-xs text-slate-500">{[l.contact_name, l.area || l.city].filter(Boolean).join(" · ")}</p>
                      </div>
                      <ErpPill erp={l.erp} fit={l.erp_fit} />
                      <span className={`w-24 text-right text-sm ${due.late ? "font-semibold text-rose-600" : "text-slate-500"}`}>{l.next_step_at ? due.text : "-"}</span>
                    </Link>
                  </li>
                );
              })}
            </ul>
          )}
        </Section>

        <div className="space-y-5 xl:col-span-2">
          <Section title="Today & this week" actions={<Link to="/sales/calendar" className="text-sm font-semibold text-brand-600 hover:text-brand-700">Calendar ›</Link>}>
            {data.meetings.length === 0 ? <p className="text-sm text-slate-500">No meetings in the next 7 days.</p> : (
              <ul className="divide-y divide-slate-100">
                {data.meetings.map((m) => {
                  const d = new Date(m.at);
                  const sameDay = TODAY.format(d) === TODAY.format(new Date());
                  const online = m.demo_type === "online" || /^https?:/.test(m.place);
                  return (
                    <li key={m.id} className="flex items-center gap-3 py-2.5">
                      <div className="min-w-0 flex-1">
                        <p className="truncate text-sm font-semibold text-ink">{sameDay ? "" : `${DAYNAME.format(d)} `}{TIME.format(d)} · <Link to={`/sales/lead/${m.lead_id}`} className="hover:underline">{m.company}</Link> <JobsBadge id={m.lead_id} /></p>
                        <p className="truncate text-xs text-slate-500">{m.followup ? (m.step === "demo" ? "Demo" : "Meeting") : online ? "Online demo" : "In-person demo"}{m.with_name ? ` for ${m.with_name}` : ""}{m.area ? `, ${m.area}` : ""}{m.note ? ` - ${m.note}` : ""}</p>
                      </div>
                      {online && /^https?:/.test(m.place) ? (
                        <a href={m.place} target="_blank" rel="noreferrer"><Button size="sm" variant="secondary"><span className="inline-flex items-center gap-1"><Video className="h-4 w-4" />Join</span></Button></a>
                      ) : m.place || m.area ? (
                        <a href={`https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(`${m.company ?? ""} ${m.place || m.area}`)}`} target="_blank" rel="noreferrer">
                          <Button size="sm" variant="secondary"><span className="inline-flex items-center gap-1"><MapPin className="h-4 w-4" />Map</span></Button></a>
                      ) : (
                        <Link to={`/sales/lead/${m.lead_id}`}><Button size="sm" variant="secondary"><span className="inline-flex items-center gap-1"><CalendarClock className="h-4 w-4" />Set date</span></Button></Link>
                      )}
                    </li>
                  );
                })}
              </ul>
            )}
          </Section>
        </div>
      </div>

      <p className="text-sm text-slate-500">
        This month: <b className="text-ink">{data.month.leads}</b> new leads · <b className="text-ink">{data.month.demos}</b> demos done ·
        {" "}<b className="text-ink">{data.month.won}</b> won{data.month.value ? <> · <b className="text-ink">{rupees(data.month.value)}</b>/month</> : null}
      </p>
      </>}
      </div>

      {adding && <LeadFormModal onClose={() => setAdding(false)} onSaved={(id) => nav(`/sales/lead/${id}`)} />}
      {planning && planning.length > 0 && (
        <NextStepModal ids={planning} spreadDefault={10} title={`Plan first calls - ${planning.length} Ready-ERP leads never called`}
          onClose={() => setPlanning(null)} onDone={(text) => { setPlanning(null); setMsg(text); reload(); }} />)}
      {invite && <InviteModal demo={invite} onClose={() => setInvite(null)} onDone={reload} />}
      {feedback && <DemoFeedbackModal demo={feedback} onClose={() => setFeedback(null)} onDone={() => { setFeedback(null); reload(); }} />}
    </div>
  );
}

