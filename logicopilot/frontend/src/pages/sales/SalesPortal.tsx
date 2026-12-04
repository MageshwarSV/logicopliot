/** Sales portal (/sales) - Axiora's own pipeline of customs brokers. Mobile-first: Visha calls and taps
 * the outcome, Pandian and the founder book and run meetings. Its own shell (no Cargora menus): bottom
 * tabs on a phone, a side menu on a desktop. Backend: app/api/v1/sales.py. */
import { type FormEvent, type ReactNode, useCallback, useEffect, useMemo, useState } from "react";
import { Link, NavLink, Route, Routes, useNavigate, useParams } from "react-router-dom";
import { useAuth } from "../../auth/useAuth";
import { apiError } from "../../api/onboardingTemplate";
import * as S from "../../api/sales";
import { formatDate, formatDateTime, formatTime } from "../../utils/dateTime";

// ------------------------------------------------------------------ small pieces

const STAGE_LABEL: Record<S.Stage, string> = {
  new: "New", called: "Called", qualified: "Qualified", appointment: "Meeting booked",
  demo: "Demo done", pilot: "Pilot", won: "Won", lost: "Lost",
};
const STAGE_CLS: Record<S.Stage, string> = {
  new: "bg-slate-100 text-slate-700", called: "bg-sky-100 text-sky-800", qualified: "bg-indigo-100 text-indigo-800",
  appointment: "bg-amber-100 text-amber-800", demo: "bg-violet-100 text-violet-800", pilot: "bg-teal-100 text-teal-800",
  won: "bg-green-100 text-green-800", lost: "bg-rose-100 text-rose-700",
};
const OUTCOMES: { key: S.Outcome; label: string; cls: string }[] = [
  { key: "no_answer", label: "No answer", cls: "bg-slate-100 text-slate-800" },
  { key: "busy", label: "Busy", cls: "bg-slate-100 text-slate-800" },
  { key: "call_back", label: "Call back", cls: "bg-sky-100 text-sky-900" },
  { key: "interested", label: "Interested", cls: "bg-green-600 text-white" },
  { key: "not_interested", label: "Not interested", cls: "bg-rose-100 text-rose-800" },
  { key: "wrong_number", label: "Wrong number", cls: "bg-rose-100 text-rose-800" },
];
const LOST_REASONS = ["Not interested", "Too small", "Price", "Has another tool", "Does it in-house", "Closed / moved", "Other"];

const rupees = (n: number) => `₹${Math.round(n).toLocaleString("en-IN")}`;
const inputCls = "w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-[15px] focus:border-lime-600 focus:outline-none";
const btn = "rounded-lg px-4 py-2.5 text-sm font-semibold disabled:opacity-50";
const btnMain = `${btn} bg-lime-700 text-white hover:bg-lime-800`;
const btnSoft = `${btn} border border-slate-300 bg-white text-slate-800 hover:bg-slate-50`;

/** "2026-12-05T11:00" for <input type="datetime-local"> in the phone's own time (IST here). */
function localInput(d: Date): string {
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`;
}
const toIso = (local: string) => new Date(local).toISOString();
function tomorrowAt(h: number): string {
  const d = new Date();
  d.setDate(d.getDate() + 1);
  d.setHours(h, 0, 0, 0);
  return localInput(d);
}

function StageChip({ stage }: { stage: S.Stage }) {
  return <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${STAGE_CLS[stage]}`}>{STAGE_LABEL[stage]}</span>;
}
function Card({ title, children, right }: { title?: string; children: ReactNode; right?: ReactNode }) {
  return (
    <section className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
      {(title || right) && (
        <div className="mb-3 flex items-center justify-between gap-2">
          {title && <h2 className="text-sm font-semibold uppercase tracking-wide text-slate-500">{title}</h2>}
          {right}
        </div>
      )}
      {children}
    </section>
  );
}
function ErrorLine({ msg }: { msg: string | null }) {
  return msg ? <p className="rounded-lg bg-rose-50 px-3 py-2 text-sm text-rose-700">{msg}</p> : null;
}
function Loading() {
  return <p className="py-10 text-center text-sm text-slate-500">Loading…</p>;
}
function useLoad<T>(fn: () => Promise<T>, deps: unknown[] = []) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const reload = useCallback(() => {
    fn().then((d) => { setData(d); setError(null); }).catch((e) => setError(apiError(e, "Could not load.")));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
  useEffect(() => { reload(); }, [reload]);
  return { data, error, reload };
}

function LeadRow({ lead, hint }: { lead: S.Lead; hint?: string }) {
  return (
    <Link to={`/sales/lead/${lead.id}`} className="flex items-center gap-3 border-b border-slate-100 py-3 last:border-0">
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-2">
          <span className="truncate font-medium text-slate-900">{lead.company}</span>
          <StageChip stage={lead.stage} />
          {lead.interest === "hot" && <span className="text-xs font-semibold text-rose-600">HOT</span>}
          {lead.do_not_call && <span className="text-xs font-semibold text-rose-600">Do not call</span>}
        </div>
        <div className="mt-0.5 truncate text-xs text-slate-500">
          {[lead.area || lead.city, lead.contact_name, lead.jobs_total ? `${lead.jobs_total} jobs/month` : "", lead.owner_name].filter(Boolean).join(" · ")}
        </div>
        {(hint || lead.next_action_note) && (
          <div className="mt-0.5 truncate text-xs text-lime-800">{hint || lead.next_action_note}</div>
        )}
      </div>
      {lead.phone && !lead.do_not_call && (
        <a href={`tel:${lead.phone}`} onClick={(e) => e.stopPropagation()}
           className="shrink-0 rounded-full bg-lime-700 px-3 py-2 text-xs font-semibold text-white">Call</a>
      )}
    </Link>
  );
}

// ------------------------------------------------------------------ Today

function TodayView() {
  const { data, error } = useLoad(S.getToday);
  if (error) return <ErrorLine msg={error} />;
  if (!data) return <Loading />;
  const when = (l: S.Lead) => (l.next_action_at ? `${formatDateTime(l.next_action_at)} - ${l.next_action_note}` : "");
  return (
    <div className="space-y-4">
      <Card title={`Meetings today (${data.meetings.length})`}>
        {data.meetings.length === 0 ? <p className="text-sm text-slate-500">No meetings today.</p> : data.meetings.map((m) => (
          <Link key={m.id} to={`/sales/lead/${m.lead_id}`} className="block border-b border-slate-100 py-2 last:border-0">
            <div className="font-medium">{formatTime(m.at)} · {m.company}</div>
            <div className="text-xs text-slate-500">{[m.with_name, m.place || m.address].filter(Boolean).join(" · ")}</div>
          </Link>
        ))}
      </Card>
      {data.late.length > 0 && (
        <Card title={`Late (${data.late.length})`}>
          {data.late.map((l) => <LeadRow key={l.id} lead={l} hint={when(l)} />)}
        </Card>
      )}
      <Card title={`Calls due today (${data.due.length})`}>
        {data.due.length === 0 ? <p className="text-sm text-slate-500">Nothing due. Call new leads below.</p>
          : data.due.map((l) => <LeadRow key={l.id} lead={l} hint={when(l)} />)}
      </Card>
      <Card title={`New leads to call (${data.new.length})`} right={<Link to="/sales/new" className="text-sm font-semibold text-lime-700">+ Add</Link>}>
        {data.new.length === 0 ? <p className="text-sm text-slate-500">No new leads. Add one or import a list.</p>
          : data.new.map((l) => <LeadRow key={l.id} lead={l} />)}
      </Card>
    </div>
  );
}

// ------------------------------------------------------------------ Leads

function LeadsView() {
  const [q, setQ] = useState("");
  const [stage, setStage] = useState("open");
  const [mine, setMine] = useState(false);
  const { user } = useAuth();
  const { data, error } = useLoad(() => S.listLeads({ q: q || undefined, stage, owner: mine ? user?.id : undefined }), [q, stage, mine]);
  const chips: [string, string][] = [["open", "Open"], ["", "All"], ...S.STAGES.map((s) => [s, STAGE_LABEL[s]] as [string, string])];
  return (
    <div className="space-y-3">
      <div className="flex gap-2">
        <input className={inputCls} placeholder="Search company, phone, area, person…" value={q} onChange={(e) => setQ(e.target.value)} />
        <Link to="/sales/new" className={`${btnMain} shrink-0`}>+ Lead</Link>
      </div>
      <div className="-mx-1 flex gap-1.5 overflow-x-auto pb-1">
        {chips.map(([k, label]) => (
          <button key={k || "all"} type="button" onClick={() => setStage(k)}
                  className={`shrink-0 rounded-full px-3 py-1.5 text-xs font-medium ${stage === k ? "bg-lime-700 text-white" : "bg-white text-slate-700 ring-1 ring-slate-200"}`}>
            {label}{k && k !== "open" && data?.stages[k] ? ` ${data.stages[k]}` : ""}
          </button>
        ))}
        <button type="button" onClick={() => setMine(!mine)}
                className={`shrink-0 rounded-full px-3 py-1.5 text-xs font-medium ${mine ? "bg-slate-800 text-white" : "bg-white text-slate-700 ring-1 ring-slate-200"}`}>Mine</button>
      </div>
      <div className="flex gap-4 text-sm font-medium text-lime-700 lg:hidden">
        <Link to="/sales/pipeline">Pipeline board</Link><Link to="/sales/import">Import a list</Link>
      </div>
      <ErrorLine msg={error} />
      {!data ? <Loading /> : (
        <Card title={`${data.total} leads`}>
          {data.leads.length === 0 ? <p className="text-sm text-slate-500">No leads here.</p> : data.leads.map((l) => <LeadRow key={l.id} lead={l} />)}
        </Card>
      )}
    </div>
  );
}

// ------------------------------------------------------------------ New lead

function NewLeadView() {
  const nav = useNavigate();
  const [f, setF] = useState({ company: "", phone: "", contact_name: "", contact_role: "", area: "", address: "", email: "", website: "", cb_license: "", notes: "" });
  const [error, setError] = useState<string | null>(null);
  const [dup, setDup] = useState<S.Lead | null>(null);
  const [busy, setBusy] = useState(false);
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });
  async function save(e: FormEvent) {
    e.preventDefault();
    setBusy(true); setError(null); setDup(null);
    try {
      const lead = await S.addLead(f);
      nav(`/sales/lead/${lead.id}`);
    } catch (err) {
      const d = (err as { response?: { status?: number; data?: { detail?: { message?: string; lead?: S.Lead } } } }).response;
      if (d?.status === 409 && d.data?.detail?.lead) setDup(d.data.detail.lead);
      else setError(apiError(err, "Could not save."));
    } finally { setBusy(false); }
  }
  const field = (k: keyof typeof f, label: string, type = "text") => (
    <label className="block text-sm"><span className="mb-1 block font-medium text-slate-700">{label}</span>
      <input className={inputCls} type={type} value={f[k]} onChange={set(k)} /></label>
  );
  return (
    <form onSubmit={save} className="space-y-4">
      <Card title="New lead">
        <div className="space-y-3">
          {field("company", "Company *")}
          {field("phone", "Phone", "tel")}
          <div className="grid grid-cols-2 gap-3">{field("contact_name", "Contact person")}{field("contact_role", "Role")}</div>
          {field("area", "Area (e.g. Parrys, Meenambakkam)")}
          {field("address", "Address")}
          <div className="grid grid-cols-2 gap-3">{field("email", "Email", "email")}{field("website", "Website")}</div>
          {field("cb_license", "Customs broker licence no.")}
          <label className="block text-sm"><span className="mb-1 block font-medium text-slate-700">Notes</span>
            <textarea className={inputCls} rows={3} value={f.notes} onChange={set("notes")} /></label>
        </div>
      </Card>
      {dup && (
        <p className="rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-900">
          We already have this lead: <Link className="font-semibold underline" to={`/sales/lead/${dup.id}`}>{dup.company}</Link>
          {dup.owner_name ? ` (${dup.owner_name})` : ""}.
        </p>
      )}
      <ErrorLine msg={error} />
      <button className={`${btnMain} w-full`} disabled={busy || !f.company.trim()}>Save lead</button>
    </form>
  );
}

// ------------------------------------------------------------------ Lead page

function LeadView() {
  const { id = "" } = useParams();
  const { data: lead, error, reload } = useLoad(() => S.getLead(id), [id]);
  const team = useLoad(S.getTeam);
  const [msg, setMsg] = useState<string | null>(null);
  const [panel, setPanel] = useState<"" | "call_back" | "qualify" | "book" | "lost" | "edit">("");
  const [note, setNote] = useState("");
  const [memo, setMemo] = useState("");

  async function act(p: Promise<unknown>, done = "") {
    setMsg(null);
    try { await p; setPanel(""); setNote(""); setMemo(""); reload(); if (done) setMsg(done); }
    catch (e) { setMsg(apiError(e, "Could not save.")); }
  }
  if (error) return <ErrorLine msg={error} />;
  if (!lead) return <Loading />;
  const closed = lead.stage === "won" || lead.stage === "lost";
  const tel = lead.phone.replace(/\s/g, "");
  const wa = tel.replace(/\D/g, "").slice(-10);

  return (
    <div className="space-y-4">
      <Card>
        <div className="flex flex-wrap items-center gap-2">
          <h1 className="text-lg font-semibold text-slate-900">{lead.company}</h1>
          <StageChip stage={lead.stage} />
          {lead.interest && <span className="rounded-full bg-slate-100 px-2 py-0.5 text-xs font-medium uppercase">{lead.interest}</span>}
        </div>
        <div className="mt-1 text-sm text-slate-600">
          {[lead.contact_name && `${lead.contact_name}${lead.contact_role ? ` (${lead.contact_role})` : ""}`, lead.area || lead.city].filter(Boolean).join(" · ")}
        </div>
        {lead.next_action_at && !closed && (
          <div className="mt-1 text-sm text-lime-800">Next: {formatDateTime(lead.next_action_at)} - {lead.next_action_note}</div>
        )}
        {lead.lost_reason && <div className="mt-1 text-sm text-rose-700">Lost: {lead.lost_reason}</div>}
        {lead.do_not_call && <div className="mt-1 text-sm font-semibold text-rose-700">Do not call</div>}
        <div className="mt-3 grid grid-cols-3 gap-2">
          {lead.phone && !lead.do_not_call ? <a href={`tel:${tel}`} className={`${btnMain} text-center`}>Call</a> : <span />}
          {wa.length === 10 && !lead.do_not_call ? <a href={`https://wa.me/91${wa}`} target="_blank" rel="noreferrer" className={`${btnSoft} text-center`}>WhatsApp</a> : <span />}
          {(lead.address || lead.area) ? (
            <a href={`https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(`${lead.company} ${lead.address || lead.area} ${lead.city}`)}`}
               target="_blank" rel="noreferrer" className={`${btnSoft} text-center`}>Map</a>) : <span />}
        </div>
        <div className="mt-3 grid grid-cols-2 gap-x-4 gap-y-1 text-xs text-slate-500">
          {lead.phone && <span>Phone: {lead.phone}</span>}
          {lead.alt_phone && <span>Alt: {lead.alt_phone}</span>}
          {lead.email && <span>Email: {lead.email}</span>}
          {lead.website && <span>Web: {lead.website}</span>}
          {lead.cb_license && <span>Licence: {lead.cb_license}</span>}
          <span>Owner: {lead.owner_name || "nobody"}</span>
          <span>Source: {lead.source}</span>
          <span>Score: {lead.score}</span>
        </div>
      </Card>

      <ErrorLine msg={msg} />

      {!closed && !lead.do_not_call && (
        <Card title="After the call - tap one">
          <div className="grid grid-cols-2 gap-2">
            {OUTCOMES.map((o) => (
              <button key={o.key} type="button" className={`${btn} ${o.cls}`}
                      onClick={() => (o.key === "call_back" ? setPanel("call_back") : act(S.logCall(lead.id, { outcome: o.key, note }), `Saved: ${o.label}`))}>
                {o.label}
              </button>
            ))}
          </div>
          <input className={`${inputCls} mt-2`} placeholder="Note (optional)" value={note} onChange={(e) => setNote(e.target.value)} />
          {panel === "call_back" && <CallBack onSave={(at) => act(S.logCall(lead.id, { outcome: "call_back", call_back_at: at, note }), "Call back saved")} />}
        </Card>
      )}

      <Card title="The 5 questions" right={!closed && <button type="button" className="text-sm font-semibold text-lime-700" onClick={() => setPanel(panel === "qualify" ? "" : "qualify")}>{lead.jobs_total ? "Edit" : "Ask"}</button>}>
        {panel === "qualify" ? <Qualify lead={lead} onSave={(b) => act(S.qualify(lead.id, b), "Answers saved")} /> : (
          <dl className="grid grid-cols-2 gap-2 text-sm">
            {S.STREAMS.map((s) => <div key={s}><dt className="text-xs text-slate-500">{s}</dt><dd className="font-medium">{lead.streams[s] ? `${lead.streams[s]} jobs/month` : "-"}</dd></div>)}
            <div><dt className="text-xs text-slate-500">ERP</dt><dd className="font-medium">{lead.erp || "-"}</dd></div>
            <div><dt className="text-xs text-slate-500">Data-entry staff</dt><dd className="font-medium">{lead.data_entry_staff ?? "-"}</dd></div>
            <div className="col-span-2"><dt className="text-xs text-slate-500">Decision maker</dt><dd className="font-medium">{lead.decision_maker || "-"}</dd></div>
            {lead.jobs_total > 0 && <div className="col-span-2 text-xs text-slate-500">{lead.jobs_total} jobs a month ≈ {rupees(lead.monthly_value)} a month</div>}
          </dl>
        )}
      </Card>

      <Card title="Meetings" right={!closed && <button type="button" className="text-sm font-semibold text-lime-700" onClick={() => setPanel(panel === "book" ? "" : "book")}>+ Book</button>}>
        {panel === "book" && <Book lead={lead} team={team.data ?? []} onSave={(b) => act(S.book(lead.id, b), "Meeting booked")} />}
        {lead.appointments.length === 0 && panel !== "book" && <p className="text-sm text-slate-500">No meetings yet.</p>}
        {lead.appointments.map((a) => (
          <div key={a.id} className="border-b border-slate-100 py-2 last:border-0">
            <div className="flex items-center justify-between gap-2">
              <span className="font-medium">{formatDateTime(a.at)}</span>
              <span className="text-xs text-slate-500">{a.status.replace("_", " ")}</span>
            </div>
            <div className="text-xs text-slate-500">{[a.with_name, a.place, a.note].filter(Boolean).join(" · ")}</div>
            {a.outcome_note && <div className="text-xs text-slate-700">Result: {a.outcome_note}</div>}
            {a.status === "planned" && (
              <div className="mt-2 flex gap-2">
                <button type="button" className={`${btn} bg-green-600 py-1.5 text-white`} onClick={() => {
                  const r = window.prompt("How did it go? (optional)") ?? "";
                  void act(S.updateAppointment(a.id, { status: "done", outcome_note: r }), "Meeting done");
                }}>Done</button>
                <button type="button" className={`${btnSoft} py-1.5`} onClick={() => act(S.updateAppointment(a.id, { status: "no_show" }))}>No show</button>
                <button type="button" className={`${btnSoft} py-1.5`} onClick={() => act(S.updateAppointment(a.id, { status: "cancelled" }))}>Cancel</button>
              </div>
            )}
          </div>
        ))}
      </Card>

      {!closed && (
        <Card title="Move on">
          <div className="grid grid-cols-3 gap-2">
            <button type="button" className={`${btn} bg-teal-100 text-teal-900`} onClick={() => act(S.setStage(lead.id, { stage: "pilot" }), "Pilot")}>Pilot</button>
            <button type="button" className={`${btn} bg-green-600 text-white`} onClick={() => window.confirm(`${lead.company} is won?`) && act(S.setStage(lead.id, { stage: "won" }), "Won!")}>Won</button>
            <button type="button" className={`${btn} bg-rose-100 text-rose-800`} onClick={() => setPanel(panel === "lost" ? "" : "lost")}>Lost</button>
          </div>
          {panel === "lost" && (
            <div className="mt-3 grid grid-cols-2 gap-2">
              {LOST_REASONS.map((r) => (
                <button key={r} type="button" className={`${btnSoft} py-2`} onClick={() => act(S.setStage(lead.id, { stage: "lost", lost_reason: r, note }), "Marked lost")}>{r}</button>
              ))}
            </div>
          )}
        </Card>
      )}

      <Card title="Note">
        <div className="flex gap-2">
          <input className={inputCls} placeholder="Write a note…" value={memo} onChange={(e) => setMemo(e.target.value)} />
          <button type="button" className={btnMain} disabled={!memo.trim()} onClick={() => act(S.addNote(lead.id, memo.trim()))}>Add</button>
        </div>
      </Card>

      <Card title="Details" right={<button type="button" className="text-sm font-semibold text-lime-700" onClick={() => setPanel(panel === "edit" ? "" : "edit")}>{panel === "edit" ? "Close" : "Edit"}</button>}>
        {panel === "edit" ? <EditLead lead={lead} team={team.data ?? []} onSave={(b) => act(S.patchLead(lead.id, b), "Saved")} />
          : <p className="whitespace-pre-wrap text-sm text-slate-700">{lead.notes || lead.address || "Tap Edit to change the details, owner or do-not-call."}</p>}
      </Card>

      <Card title="History">
        {lead.activities.map((a) => (
          <div key={a.id} className="border-b border-slate-100 py-2 text-sm last:border-0">
            <div className="text-slate-800">{a.note || a.outcome || a.kind}</div>
            <div className="text-xs text-slate-500">{a.by} · {formatDateTime(a.at)}</div>
          </div>
        ))}
      </Card>
    </div>
  );
}

function CallBack({ onSave }: { onSave: (iso: string) => void }) {
  const [at, setAt] = useState(tomorrowAt(11));
  return (
    <div className="mt-3 flex gap-2">
      <input type="datetime-local" className={inputCls} value={at} onChange={(e) => setAt(e.target.value)} />
      <button type="button" className={btnMain} disabled={!at} onClick={() => onSave(toIso(at))}>Save</button>
    </div>
  );
}

function Qualify({ lead, onSave }: { lead: S.LeadFull; onSave: (b: Parameters<typeof S.qualify>[1]) => void }) {
  const [streams, setStreams] = useState<Record<string, string>>(Object.fromEntries(S.STREAMS.map((s) => [s, lead.streams[s] ? String(lead.streams[s]) : ""])));
  const [erp, setErp] = useState(lead.erp);
  const [staff, setStaff] = useState(lead.data_entry_staff == null ? "" : String(lead.data_entry_staff));
  const [dm, setDm] = useState(lead.decision_maker);
  const [contact, setContact] = useState(lead.contact_name);
  const [role, setRole] = useState(lead.contact_role);
  const [interest, setInterest] = useState<string>(lead.interest || "warm");
  return (
    <div className="space-y-3">
      <p className="text-xs text-slate-500">1. Which work do you do, and 2. how many jobs a month in each?</p>
      <div className="grid grid-cols-2 gap-2">
        {S.STREAMS.map((s) => (
          <label key={s} className="text-sm"><span className="mb-1 block text-slate-700">{s}</span>
            <input className={inputCls} inputMode="numeric" placeholder="jobs/month" value={streams[s]}
                   onChange={(e) => setStreams({ ...streams, [s]: e.target.value.replace(/\D/g, "") })} /></label>
        ))}
      </div>
      <label className="block text-sm"><span className="mb-1 block text-slate-700">3. Which ERP / software?</span>
        <input className={inputCls} list="erp-list" value={erp} onChange={(e) => setErp(e.target.value)} />
        <datalist id="erp-list"><option value="Live IMPEX (Softlink)" /><option value="ICEGATE only" /><option value="Excel" /><option value="Own software" /></datalist></label>
      <label className="block text-sm"><span className="mb-1 block text-slate-700">4. How many people do data entry?</span>
        <input className={inputCls} inputMode="numeric" value={staff} onChange={(e) => setStaff(e.target.value.replace(/\D/g, ""))} /></label>
      <label className="block text-sm"><span className="mb-1 block text-slate-700">5. Who decides?</span>
        <input className={inputCls} placeholder="e.g. Mr. Kumar (MD)" value={dm} onChange={(e) => setDm(e.target.value)} /></label>
      <div className="grid grid-cols-2 gap-2">
        <input className={inputCls} placeholder="Contact person" value={contact} onChange={(e) => setContact(e.target.value)} />
        <input className={inputCls} placeholder="Their role" value={role} onChange={(e) => setRole(e.target.value)} />
      </div>
      <div className="grid grid-cols-3 gap-2">
        {["hot", "warm", "cold"].map((i) => (
          <button key={i} type="button" onClick={() => setInterest(i)}
                  className={`${btn} uppercase ${interest === i ? "bg-slate-800 text-white" : "bg-slate-100 text-slate-700"}`}>{i}</button>
        ))}
      </div>
      <button type="button" className={`${btnMain} w-full`} onClick={() => onSave({
        streams, erp, data_entry_staff: staff ? Number(staff) : null, decision_maker: dm, contact_name: contact, contact_role: role, interest,
      })}>Save answers</button>
    </div>
  );
}

function Book({ lead, team, onSave }: { lead: S.LeadFull; team: S.Member[]; onSave: (b: { at: string; with_id: string; place: string; note: string }) => void }) {
  const { user } = useAuth();
  const [at, setAt] = useState(tomorrowAt(11));
  const [who, setWho] = useState(user?.id ?? "");
  const [place, setPlace] = useState(lead.address || lead.area || "");
  const [note, setNote] = useState("");
  return (
    <div className="mb-3 space-y-2 rounded-lg bg-slate-50 p-3">
      <input type="datetime-local" className={inputCls} value={at} onChange={(e) => setAt(e.target.value)} />
      <select className={inputCls} value={who} onChange={(e) => setWho(e.target.value)}>
        {team.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
      </select>
      <input className={inputCls} placeholder="Place (their office, online…)" value={place} onChange={(e) => setPlace(e.target.value)} />
      <input className={inputCls} placeholder="Note" value={note} onChange={(e) => setNote(e.target.value)} />
      <button type="button" className={`${btnMain} w-full`} disabled={!at} onClick={() => onSave({ at: toIso(at), with_id: who, place, note })}>Book meeting</button>
    </div>
  );
}

function EditLead({ lead, team, onSave }: { lead: S.LeadFull; team: S.Member[]; onSave: (b: Partial<S.Lead>) => void }) {
  const keys = ["company", "phone", "alt_phone", "contact_name", "contact_role", "area", "address", "email", "website", "cb_license"] as const;
  const [f, setF] = useState<Record<string, string>>(Object.fromEntries(keys.map((k) => [k, lead[k] ?? ""])));
  const [notes, setNotes] = useState(lead.notes);
  const [owner, setOwner] = useState(lead.owner_id ?? "");
  const [dnc, setDnc] = useState(lead.do_not_call);
  return (
    <div className="space-y-2">
      {keys.map((k) => (
        <label key={k} className="block text-sm"><span className="mb-0.5 block text-xs text-slate-500">{k.replace("_", " ")}</span>
          <input className={inputCls} value={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.value })} /></label>
      ))}
      <label className="block text-sm"><span className="mb-0.5 block text-xs text-slate-500">notes</span>
        <textarea className={inputCls} rows={3} value={notes} onChange={(e) => setNotes(e.target.value)} /></label>
      <label className="block text-sm"><span className="mb-0.5 block text-xs text-slate-500">owner</span>
        <select className={inputCls} value={owner} onChange={(e) => setOwner(e.target.value)}>
          <option value="">Nobody</option>
          {team.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
        </select></label>
      <label className="flex items-center gap-2 py-1 text-sm"><input type="checkbox" checked={dnc} onChange={(e) => setDnc(e.target.checked)} />
        Do not call (they asked us not to - DPDP Act)</label>
      <button type="button" className={`${btnMain} w-full`} onClick={() => onSave({ ...f, notes, owner_id: owner || null, do_not_call: dnc })}>Save details</button>
    </div>
  );
}

// ------------------------------------------------------------------ Meetings

function MeetingsView() {
  const [mine, setMine] = useState(false);
  const { data, error } = useLoad(() => S.listAppointments(mine), [mine]);
  const days = useMemo(() => {
    const out: [string, S.Appointment[]][] = [];
    for (const a of data ?? []) {
      const d = formatDate(a.at, { year: true });
      const last = out[out.length - 1];
      if (last && last[0] === d) last[1].push(a); else out.push([d, [a]]);
    }
    return out;
  }, [data]);
  return (
    <div className="space-y-3">
      <div className="flex gap-2">
        <button type="button" onClick={() => setMine(false)} className={`rounded-full px-3 py-1.5 text-xs font-medium ${!mine ? "bg-lime-700 text-white" : "bg-white ring-1 ring-slate-200"}`}>Everyone</button>
        <button type="button" onClick={() => setMine(true)} className={`rounded-full px-3 py-1.5 text-xs font-medium ${mine ? "bg-lime-700 text-white" : "bg-white ring-1 ring-slate-200"}`}>Mine</button>
      </div>
      <ErrorLine msg={error} />
      {!data ? <Loading /> : days.length === 0 ? <Card><p className="text-sm text-slate-500">No meetings in the next 30 days.</p></Card> : days.map(([d, list]) => (
        <Card key={d} title={d}>
          {list.map((a) => (
            <Link key={a.id} to={`/sales/lead/${a.lead_id}`} className="block border-b border-slate-100 py-2 last:border-0">
              <div className="flex justify-between gap-2"><span className="font-medium">{formatTime(a.at)} · {a.company}</span>
                <span className="text-xs text-slate-500">{a.status.replace("_", " ")}</span></div>
              <div className="text-xs text-slate-500">{[a.with_name, a.place || a.address, a.phone].filter(Boolean).join(" · ")}</div>
            </Link>
          ))}
        </Card>
      ))}
    </div>
  );
}

// ------------------------------------------------------------------ Pipeline

function PipelineView() {
  const { data, error } = useLoad(() => S.listLeads({ stage: "" }));
  if (error) return <ErrorLine msg={error} />;
  if (!data) return <Loading />;
  return (
    <div className="flex gap-3 overflow-x-auto pb-2">
      {S.STAGES.map((s) => {
        const list = data.leads.filter((l) => l.stage === s);
        const value = list.reduce((n, l) => n + l.monthly_value, 0);
        return (
          <div key={s} className="w-64 shrink-0 rounded-xl bg-slate-100 p-2">
            <div className="mb-2 flex items-center justify-between px-1">
              <StageChip stage={s} /><span className="text-xs text-slate-600">{list.length}{value ? ` · ${rupees(value)}/m` : ""}</span>
            </div>
            <div className="space-y-2">
              {list.map((l) => (
                <Link key={l.id} to={`/sales/lead/${l.id}`} className="block rounded-lg bg-white p-2 text-sm shadow-sm">
                  <div className="font-medium">{l.company}</div>
                  <div className="text-xs text-slate-500">{[l.jobs_total ? `${l.jobs_total} jobs` : "", l.owner_name].filter(Boolean).join(" · ")}</div>
                </Link>
              ))}
            </div>
          </div>
        );
      })}
    </div>
  );
}

// ------------------------------------------------------------------ Analysis

function Bar({ label, value, max, right }: { label: string; value: number; max: number; right: string }) {
  return (
    <div className="py-1">
      <div className="flex justify-between text-sm"><span>{label}</span><span className="text-slate-600">{right}</span></div>
      <div className="mt-1 h-2 rounded bg-slate-100"><div className="h-2 rounded bg-lime-600" style={{ width: `${max ? Math.max(2, (value / max) * 100) : 0}%` }} /></div>
    </div>
  );
}

function AnalysisView() {
  const { data, error } = useLoad(S.getAnalysis);
  if (error) return <ErrorLine msg={error} />;
  if (!data) return <Loading />;
  const f = data.funnel;
  const funnel: [string, number][] = [["Leads", f.leads], ["Called", f.called], ["Qualified", f.qualified], ["Meetings", f.meetings], ["Demos", f.demos], ["Won", f.won]];
  const maxStream = Math.max(0, ...data.streams.map((s) => s.jobs));
  const tile = (label: string, value: string, sub?: string) => (
    <div className="rounded-xl border border-slate-200 bg-white p-3"><div className="text-xs text-slate-500">{label}</div>
      <div className="text-xl font-semibold text-slate-900">{value}</div>{sub && <div className="text-xs text-slate-500">{sub}</div>}</div>
  );
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        {tile("Leads", String(data.leads), `${data.qualified_leads} answered the 5 questions`)}
        {tile("Open pipeline", `${rupees(data.open_pipeline_value)}/m`)}
        {tile("Won", `${rupees(data.won_value)}/m`, `${f.won} customers`)}
        {tile("Calls in 7 days", String(data.calls_last_7_days))}
      </div>
      <Card title="Market (from the answers so far)">
        <div className="grid grid-cols-2 gap-3 text-sm">
          <div><div className="text-xs text-slate-500">Jobs a month we know of</div><div className="font-semibold">{data.market.jobs_per_month_known.toLocaleString("en-IN")}</div></div>
          <div><div className="text-xs text-slate-500">Average per broker</div><div className="font-semibold">{data.market.avg_jobs_per_lead}</div></div>
          <div><div className="text-xs text-slate-500">Worth (known)</div><div className="font-semibold">{rupees(data.market.monthly_value_known)}/m</div></div>
          <div><div className="text-xs text-slate-500">If every lead is average</div><div className="font-semibold">{rupees(data.market.monthly_value_estimated_all)}/m</div></div>
        </div>
        <p className="mt-3 text-xs text-slate-500">
          Assumes {data.assumptions.pages_per_job} pages a job × ₹{data.assumptions.price_per_page.toFixed(2)} a page. The pages per job is a guess until we see the customer's own documents.
        </p>
      </Card>
      <Card title="Funnel">{funnel.map(([k, v]) => <Bar key={k} label={k} value={v} max={f.leads} right={String(v)} />)}</Card>
      <Card title="Streams (jobs a month)">{data.streams.map((s) => <Bar key={s.stream} label={s.stream} value={s.jobs} max={maxStream} right={`${s.jobs} · ${s.leads} brokers`} />)}</Card>
      <div className="grid gap-4 lg:grid-cols-3">
        <Card title="ERPs">{data.erps.length === 0 ? <p className="text-sm text-slate-500">None yet.</p> : data.erps.map((e) => <div key={e.erp} className="flex justify-between py-1 text-sm"><span>{e.erp}</span><span>{e.leads}</span></div>)}</Card>
        <Card title="Lost reasons">{data.lost_reasons.length === 0 ? <p className="text-sm text-slate-500">None yet.</p> : data.lost_reasons.map((e) => <div key={e.reason} className="flex justify-between py-1 text-sm"><span>{e.reason}</span><span>{e.leads}</span></div>)}</Card>
        <Card title="People">
          {data.people.length === 0 ? <p className="text-sm text-slate-500">No calls yet.</p> : (
            <table className="w-full text-sm"><thead><tr className="text-left text-xs text-slate-500"><th>Name</th><th>Calls</th><th>Interested</th><th>Meetings</th></tr></thead>
              <tbody>{data.people.map((p) => <tr key={p.name}><td>{p.name}</td><td>{p.calls}</td><td>{p.interested}</td><td>{p.meetings_booked}</td></tr>)}</tbody></table>
          )}
        </Card>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ Import

const IMPORT_COLS = ["company", "phone", "contact_name", "area", "address", "email", "website", "cb_license"] as const;

/** One line a lead: comma or tab separated (paste from Excel). A first line that names the columns is used as the header. */
function parseList(text: string): S.LeadIn[] {
  const lines = text.split(/\r?\n/).map((l) => l.trim()).filter(Boolean);
  if (!lines.length) return [];
  const split = (l: string) => (l.includes("\t") ? l.split("\t") : l.split(",")).map((c) => c.trim().replace(/^"|"$/g, ""));
  let cols: string[] = [...IMPORT_COLS];
  const first = split(lines[0]).map((c) => c.toLowerCase().replace(/\s+/g, "_"));
  if (first.includes("company")) { cols = first; lines.shift(); }
  return lines.map((l) => {
    const cells = split(l);
    const row: Record<string, string> = {};
    cols.forEach((c, i) => { if ((IMPORT_COLS as readonly string[]).includes(c) && cells[i]) row[c] = cells[i]; });
    return { ...row, company: row.company ?? "" };
  }).filter((r) => r.company);
}

function ImportView() {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<Awaited<ReturnType<typeof S.importLeads>> | null>(null);
  const [error, setError] = useState<string | null>(null);
  const rows = useMemo(() => parseList(text), [text]);
  async function go() {
    setBusy(true); setError(null);
    try { setResult(await S.importLeads(rows)); setText(""); }
    catch (e) { setError(apiError(e, "Import failed.")); }
    finally { setBusy(false); }
  }
  return (
    <div className="space-y-4">
      <Card title="Import a list">
        <p className="mb-2 text-sm text-slate-600">
          Paste from Excel or a CSV, one company a line. Columns: <code className="text-xs">{IMPORT_COLS.join(", ")}</code>.
          A first line with these names is used as the header. Companies or phones we already have are skipped.
        </p>
        <textarea className={`${inputCls} font-mono text-xs`} rows={10} value={text} onChange={(e) => setText(e.target.value)}
                  placeholder={"company,phone,contact_name,area\nSri Murugan Logistics,9840012345,Mr. Kumar,Parrys"} />
        <button type="button" className={`${btnMain} mt-3 w-full`} disabled={busy || rows.length === 0} onClick={go}>
          Import {rows.length} lead{rows.length === 1 ? "" : "s"}
        </button>
      </Card>
      <ErrorLine msg={error} />
      {result && (
        <Card title="Done">
          <p className="text-sm">{result.added} added, {result.skipped} skipped as already there.</p>
          {result.skipped_list.slice(0, 20).map((s, i) => <div key={i} className="text-xs text-slate-500">{s.company} = {s.same_as}</div>)}
        </Card>
      )}
    </div>
  );
}

// ------------------------------------------------------------------ shell

const NAV: { to: string; label: string; icon: string; desktopOnly?: boolean }[] = [
  { to: "/sales", label: "Today", icon: "☀" },
  { to: "/sales/leads", label: "Leads", icon: "☰" },
  { to: "/sales/new", label: "Add", icon: "+" },
  { to: "/sales/meetings", label: "Meetings", icon: "◷" },
  { to: "/sales/analysis", label: "Analysis", icon: "▤" },
  { to: "/sales/pipeline", label: "Pipeline", icon: "▥", desktopOnly: true },
  { to: "/sales/import", label: "Import", icon: "⇪", desktopOnly: true },
];

export function SalesPortal() {
  const { user, logout } = useAuth();
  const nav = useNavigate();
  const navCls = ({ isActive }: { isActive: boolean }) =>
    `flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium ${isActive ? "bg-lime-700 text-white" : "text-slate-700 hover:bg-slate-100"}`;
  return (
    <div className="min-h-screen bg-slate-50 text-slate-900">
      <header className="sticky top-0 z-20 flex items-center justify-between border-b border-slate-200 bg-white px-4 py-3 lg:pl-60">
        <Link to="/sales" className="font-semibold text-lime-800">Axiora Sales</Link>
        <div className="flex items-center gap-3 text-sm">
          {user?.role === "super_admin" && <Link to="/super-admin" className="text-slate-500">Super Admin</Link>}
          <span className="hidden text-slate-500 sm:inline">{user?.full_name || user?.email}</span>
          <button type="button" className="text-slate-500" onClick={async () => { await logout(); nav("/login"); }}>Sign out</button>
        </div>
      </header>
      <aside className="fixed inset-y-0 left-0 z-10 hidden w-56 border-r border-slate-200 bg-white px-3 pt-16 lg:block">
        <nav className="space-y-1">
          {NAV.map((n) => <NavLink key={n.to} to={n.to} end={n.to === "/sales"} className={navCls}><span className="w-4 text-center">{n.icon}</span>{n.label}</NavLink>)}
        </nav>
      </aside>
      <main className="mx-auto max-w-3xl px-3 pb-24 pt-4 lg:ml-56 lg:max-w-none lg:px-8 lg:pb-8">
        <Routes>
          <Route index element={<TodayView />} />
          <Route path="leads" element={<LeadsView />} />
          <Route path="new" element={<NewLeadView />} />
          <Route path="lead/:id" element={<LeadView />} />
          <Route path="meetings" element={<MeetingsView />} />
          <Route path="pipeline" element={<PipelineView />} />
          <Route path="analysis" element={<AnalysisView />} />
          <Route path="import" element={<ImportView />} />
          <Route path="*" element={<TodayView />} />
        </Routes>
      </main>
      <nav className="fixed inset-x-0 bottom-0 z-20 grid grid-cols-5 border-t border-slate-200 bg-white lg:hidden">
        {NAV.filter((n) => !n.desktopOnly).map((n) => (
          <NavLink key={n.to} to={n.to} end={n.to === "/sales"}
                   className={({ isActive }) => `flex flex-col items-center py-2 text-[11px] ${isActive ? "text-lime-700" : "text-slate-500"}`}>
            <span className="text-lg leading-5">{n.icon}</span>{n.label}
          </NavLink>
        ))}
      </nav>
    </div>
  );
}

export default SalesPortal;
