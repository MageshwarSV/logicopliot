/** Outreach on a phone (28 Dec 2026, Senthil: simple, to reach 20-50 calls a day): the day's goal, ONE lead at a time
 * with a big Call button, and one tap for the result - the next lead comes by itself. Only "Spoke" asks more.
 * A company tapped in the list below opens where it is, with the same buttons (30 Dec 2026): nothing jumps to the top.
 * Who to call: my call-backs due by today first, then today's New leads (GET /sales/today). */
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ChevronDown, MessageCircle, Phone, PhoneCall, SkipForward } from "lucide-react";
import * as S from "../../api/sales";
import { Button } from "../../components/ui/Button";
import { Card } from "../../components/ui/Card";
import { ErpBadge, Company, JobsBadge, ErrorText, apiError, edgeOf, istInput, istToIso, telOf, useLoad, useSales, waOf } from "./crm";
import { AfterCallModal } from "./PhoneApp";

const GOALS = [20, 30, 40, 50];
const CALLED = "sales-outreach-called";      // the phone may close the app during a call: remember who was called
const stored = () => { try { return localStorage.getItem(CALLED) ?? ""; } catch { return ""; } };
const remember = (id: string) => { try { if (id) localStorage.setItem(CALLED, id); else localStorage.removeItem(CALLED); } catch { /* private window */ } };

/** Tomorrow at 11 AM, or Monday when tomorrow is a Sunday (IST). */
function nextWorkday(): string {
  const day = (n: number) => new Date(`${istInput(n, 11)}:00+05:30`).toLocaleDateString("en-US", { weekday: "short", timeZone: "Asia/Kolkata" });
  return istInput(day(1) === "Sun" ? 2 : 1, 11);
}

type Row = S.Lead & { pick_id?: string };
/** `end`: these two close the lead's next step, so they ask once more. */
const QUICK: { key: S.CallResult; label: string; end?: boolean }[] = [
  { key: "no_answer", label: "Ringing – Not Picked" }, { key: "busy", label: "Busy, call back" },
  { key: "wrong_number", label: "Wrong number", end: true }, { key: "not_interested", label: "Not interested", end: true },
];

export function OutreachCalls() {
  const { me } = useSales();
  const { data, error, reload, setData } = useLoad(S.getToday);
  const [open, setOpen] = useState(stored);            // opened in the list, or just called
  const [called, setCalled] = useState(stored);
  const [later, setLater] = useState<string[]>([]);    // call-backs skipped for now
  const [sure, setSure] = useState<S.CallResult | "">("");
  const [sheet, setSheet] = useState<{ lead: Row; result: S.CallResult } | null>(null);     // Spoke, or the last attempt: the sheet asks more
  const [goalOpen, setGoalOpen] = useState(false);
  const [busy, setBusy] = useState("");
  const [msg, setMsg] = useState<string | null>(null);
  const [saved, setSaved] = useState("");
  useEffect(() => { setSure(""); }, [called]);
  useEffect(() => { if (!saved) return; const t = setTimeout(() => setSaved(""), 5000); return () => clearTimeout(t); }, [saved]);
  // back from a call that closed the app: the company called is in sight again
  const loaded = !!data;
  useEffect(() => { if (loaded && open) document.getElementById(`call-${open}`)?.scrollIntoView({ block: "center" }); }, [loaded]); // eslint-disable-line react-hooks/exhaustive-deps
  if (error) return <ErrorText msg={error} />;
  if (!data || !me) return <p className="text-sm text-slate-500">Loading…</p>;

  const backs: Row[] = data.due.filter((l) => l.phone && ["call", "wait"].includes(l.next_followup?.step ?? "call")
    && (!l.next_followup?.owner_id || l.next_followup.owner_id === me.id));
  const all = [...backs.filter((l) => !later.includes(l.id)), ...data.new_leads.filter((l) => l.phone), ...backs.filter((l) => later.includes(l.id))];
  const lead = all[0];
  const goal = data.new_batch.target;
  const made = data.done_today.calls;

  const run = async (what: string, f: () => Promise<void>) => {
    setBusy(what); setMsg(null);
    try { await f(); } catch (e) { setMsg(apiError(e, "Could not save.")); } finally { setBusy(""); }
  };
  const next = async (text: string) => {
    remember(""); setCalled(""); setOpen(""); setSaved(text); setSheet(null);
    setData(await S.getToday());
  };
  const quick = (l: Row, r: (typeof QUICK)[number]) => {
    if (r.end && sure !== r.key) { setSure(r.key); return; }
    if (!r.end && (l.no_answer_count ?? 0) + 1 >= S.TRIES) { setSheet({ lead: l, result: r.key }); return; }
    void run(r.key, async () => {
      await S.afterCall(l.id, { kind: "call", result: r.key, next_step: r.end ? "" : "call", when: r.end ? null : istToIso(nextWorkday()),
        note: "", erp: "", no_next_reason: r.end ? r.label : "", demo: null, jobs_month: null });
      await next(`${l.company}: ${r.label}`);
    });
  };
  const skip = (l: Row) => void run("skip", async () => {
    remember(""); setCalled(""); setOpen(""); setSaved("");
    if (l.pick_id) setData(await S.skipPick(l.pick_id)); else setLater((x) => [...x.filter((i) => i !== l.id), l.id]);
  });
  const place = (l: Row) => l.area || l.city;
  /** Call, then what happened; WhatsApp, Details, Skip - the same for the first lead and for one opened in the list. */
  const actions = (l: Row) => (
    <>
      <a href={telOf(l.phone)} onClick={() => { remember(l.id); setOpen(l.id); setCalled(l.id); setSaved(""); }}
        className={`flex min-h-14 items-center justify-center gap-2 rounded-xl text-lg font-bold ${called === l.id ? "border border-slate-200 text-slate-700" : "bg-emerald-700 text-white"}`}>
        {called === l.id ? <PhoneCall className="h-5 w-5" /> : <Phone className="h-6 w-6" />}{called === l.id ? "Call again" : "Call"}</a>
      {called === l.id && (
        <div className="grid grid-cols-2 gap-2">
          <p className="col-span-2 text-sm font-medium text-slate-700">What happened?</p>
          <Button className="col-span-2 min-h-12" disabled={!!busy} onClick={() => setSheet({ lead: l, result: "spoke" })}>Spoke</Button>
          {QUICK.map((r) => (
            <Button key={r.key} variant={sure === r.key ? "danger" : "secondary"} className="min-h-12" disabled={!!busy} isLoading={busy === r.key} onClick={() => quick(l, r)}>
              {sure === r.key ? "Tap again to save" : r.label}</Button>
          ))}
          <p className="col-span-2 text-xs text-slate-500">Not picked or busy: the next call is planned for the next working day, 11 AM.</p>
        </div>
      )}
      <div className="flex items-center justify-between border-t border-slate-100 pt-3 text-sm font-medium text-slate-600">
        {waOf(l.phone) ? <a href={waOf(l.phone)} target="_blank" rel="noreferrer" className="inline-flex min-h-10 items-center gap-1.5"><MessageCircle className="h-4 w-4 text-emerald-600" />WhatsApp</a> : <span />}
        <Link to={`/sales/lead/${l.id}`} className="inline-flex min-h-10 items-center">Details</Link>
        <button type="button" className="inline-flex min-h-10 items-center gap-1.5" disabled={!!busy} onClick={() => skip(l)}><SkipForward className="h-4 w-4" />Skip</button>
      </div>
    </>
  );

  return (
    <div className="space-y-4">
      <Card className={`p-4 ${edgeOf("accent")}`}>
        <div className="flex items-end justify-between gap-3">
          <p className="text-sm font-medium text-slate-600"><span className="text-4xl font-bold tabular-nums text-ink">{made}</span> of {goal} calls today</p>
          <button type="button" className="min-h-10 text-sm font-semibold text-brand-700" onClick={() => setGoalOpen(!goalOpen)}>Change goal</button>
        </div>
        <div role="progressbar" aria-label="Calls today" aria-valuemin={0} aria-valuemax={goal} aria-valuenow={Math.min(made, goal)} className="mt-2 h-3 overflow-hidden rounded-full bg-slate-200">
          <div className={`h-full rounded-full ${made >= goal ? "bg-emerald-500" : "bg-accent-500"}`} style={{ width: `${goal ? Math.min(100, (made / goal) * 100) : 0}%` }} />
        </div>
        {made >= goal && goal > 0 && <p className="mt-2 text-sm font-semibold text-emerald-700">Goal reached for today.</p>}
        {goalOpen && (
          <div className="mt-3 grid grid-cols-4 gap-2" role="group" aria-label="Calls a day">
            {GOALS.map((g) => (
              <button key={g} type="button" aria-pressed={g === goal} disabled={!!busy} onClick={() => void run("goal", async () => { await S.setMyGoal(g); setGoalOpen(false); reload(); })}
                className={`min-h-11 rounded-lg border text-base font-semibold ${g === goal ? "border-brand-600 bg-brand-600 text-white" : "border-slate-200 text-slate-700"}`}>{g}</button>
            ))}
          </div>
        )}
      </Card>

      {(saved || msg) && <p role="status" className={`fixed inset-x-4 bottom-24 z-30 rounded-lg px-4 py-3 text-sm font-semibold text-white shadow-lg ${msg ? "bg-rose-700" : "bg-emerald-700"}`}>{msg || `Saved - ${saved}`}</p>}

      {!lead ? (
        <Card className="space-y-3 p-5 text-center">
          <p className="text-base font-semibold text-ink">Nobody left to call today.</p>
          <Link to="/sales/leads?stage=new" className="inline-block text-sm font-semibold text-brand-700">See all New leads</Link>
        </Card>
      ) : (
        <Card className={`space-y-4 p-5 ${edgeOf("emerald")}`}>
          <div>
            <p className="text-xs font-semibold text-accent-700">{lead.pick_id ? "New lead" : (lead.no_answer_count ? `Call back · ${lead.no_answer_count} of ${S.TRIES} attempts made` : "Call due")}</p>
            <h2 className="mt-1 text-2xl font-bold text-ink">{lead.company} <JobsBadge id={lead.id} /></h2>
            <p className="mt-1.5 flex"><ErpBadge erp={lead.erp} /></p>
            <p className="mt-1 text-base text-slate-600">{[lead.contact_name, place(lead)].filter(Boolean).join(" · ")}</p>
          </div>
          {actions(lead)}
        </Card>
      )}

      {all.length > 1 && (
        <Card className="p-4">
          <h3 className="mb-1 text-sm font-bold text-ink">Next to call · {all.length - 1}</h3>
          <ul className="divide-y divide-slate-100">
            {all.slice(1).map((l) => (
              <li key={l.id} id={`call-${l.id}`} className={open === l.id ? "-mx-2 my-2 rounded-xl border-2 border-emerald-600 bg-white px-3 pb-3" : ""}>
                <button type="button" aria-expanded={open === l.id} className="flex min-h-12 w-full items-center gap-3 py-2 text-left" onClick={() => { setOpen(open === l.id ? "" : l.id); setSaved(""); setMsg(null); }}>
                  <span className="min-w-0 flex-1"><Company id={l.id} name={l.company} className="text-sm font-medium text-ink" /><span className="mt-0.5 flex"><ErpBadge erp={l.erp} /></span></span>
                  <span className="shrink-0 text-xs text-slate-500">{place(l)}</span>
                  <ChevronDown className={`h-4 w-4 shrink-0 text-slate-500 ${open === l.id ? "rotate-180" : ""}`} />
                </button>
                {open === l.id && <div className="space-y-3 pt-1">{l.contact_name && <p className="text-sm text-slate-600">{l.contact_name}</p>}{actions(l)}</div>}
              </li>
            ))}
          </ul>
        </Card>
      )}
      {sheet && <AfterCallModal leadId={sheet.lead.id} result={sheet.result} onClose={() => setSheet(null)} onDone={() => void run("sheet", () => next(sheet.lead.company))} />}
    </div>
  );
}
