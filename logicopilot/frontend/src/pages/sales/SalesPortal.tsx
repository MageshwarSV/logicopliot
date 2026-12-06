/** Sales portal (/sales) - Axiora's own pipeline of customs brokers. Mobile-first: the telecaller calls
 * and taps the outcome, Pandian and the founder book and run meetings, all from a phone. Its own shell
 * (no Cargora menus): a bottom bar on a phone, a side menu on a desktop. Backend: app/api/v1/sales.py -
 * every business rule (call outcomes, follow-ups, stages, duplicates, do-not-call, values) lives there. */
import { type FormEvent, type ReactNode, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, NavLink, Route, Routes, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { useAuth } from "../../auth/useAuth";
import { apiError } from "../../api/onboardingTemplate";
import * as S from "../../api/sales";
import * as Pwa from "./salesPwa";
import { Toaster, toast } from "sonner";
import { formatDate, formatDateTime, formatTime } from "../../utils/dateTime";
import {
  AlarmIcon, ArrowLeft, BarsIcon, BoardIcon, BriefIcon, CalIcon, Card, ChartIcon, CheckIcon, ChevronRight, Chip, Empty,
  ErrorLine, HomeIcon, ListIcon, Loading, LogoutIcon, MonitorIcon, PageTitle, PencilIcon, PersonIcon, PhoneIcon,
  BellIcon, PinIcon, PlaneIcon, XIcon, TargetIcon, StarIcon, PlusIcon, SearchIcon, Sheet, StageBadge, TempBadge, TrophyIcon, UploadIcon, UsersIcon,
  WalletIcon, WhatsAppIcon, btnBad, btnGood, btnOutline, btnPrimary, btnSoft, cx, inputCls, labelCls, money,
} from "./salesUi";
import { BrandLogo } from "../../components/BrandLogo";
import { sideLink } from "../../components/sideNav";
import { PORTAL_DEFAULT, shade, usePortalThemes } from "../../utils/portal";

// ------------------------------------------------------------------ shared

const OUTCOMES: { key: S.Outcome; label: string; cls: string }[] = [
  { key: "no_answer", label: "No answer", cls: btnSoft },
  { key: "busy", label: "Busy", cls: btnSoft },
  { key: "call_back", label: "Call back", cls: "inline-flex min-h-12 items-center justify-center rounded-xl bg-violet-50 px-4 text-[15px] font-semibold text-violet-700 hover:bg-violet-100" },
  { key: "interested", label: "Interested", cls: "inline-flex min-h-12 items-center justify-center rounded-xl bg-emerald-600 px-4 text-[15px] font-semibold text-white hover:bg-emerald-700" },
  { key: "not_interested", label: "Not interested", cls: btnBad },
  { key: "wrong_number", label: "Wrong number", cls: btnBad },
];
const LOST_REASONS = ["Not interested", "Too small", "Price", "Has another tool", "Does it in-house", "Closed / moved", "Other"];
const OPEN: S.Stage[] = ["new", "called", "qualified", "appointment", "demo", "pilot"];
const STAGE_NAMES: Record<S.Stage, string> = {
  new: "New", called: "Called", qualified: "Qualified", appointment: "Meeting booked", demo: "Demo done", pilot: "Pilot", won: "Won", lost: "Lost",
};
const WEEKDAY = new Intl.DateTimeFormat("en-GB", { weekday: "short", day: "numeric", month: "short" });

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
const sameDay = (a: Date, b: Date) => a.toDateString() === b.toDateString();
function dayLabel(iso: string): string {
  const d = new Date(iso), now = new Date(), tm = new Date();
  tm.setDate(now.getDate() + 1);
  const base = WEEKDAY.format(d);
  return sameDay(d, now) ? `${base} (Today)` : sameDay(d, tm) ? `${base} (Tomorrow)` : base;
}
const telOf = (phone: string) => phone.replace(/[^\d+]/g, "");
const waOf = (phone: string) => { const d = phone.replace(/\D/g, "").slice(-10); return d.length === 10 ? `https://wa.me/91${d}` : ""; };
const mapOf = (l: { company: string; address: string; area: string; city: string }) =>
  (l.address || l.area) ? `https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(`${l.company} ${l.address || l.area} ${l.city}`)}` : "";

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

function useDebounced(value: string, ms = 300): string {
  const [v, setV] = useState(value);
  useEffect(() => { const t = setTimeout(() => setV(value.trim()), ms); return () => clearTimeout(t); }, [value, ms]);
  return v;
}

function CallButton({ phone }: { phone: string }) {
  return (
    <a href={`tel:${telOf(phone)}`} onClick={(e) => e.stopPropagation()} aria-label="Call"
       className="grid h-11 w-11 shrink-0 place-items-center rounded-full bg-emerald-50 text-emerald-600 hover:bg-emerald-100 active:bg-emerald-200">
      <PhoneIcon className="h-5 w-5" />
    </a>
  );
}

/** One lead as a card: name, place, ERP, volume, temperature, owner - and a call button. */
function LeadCard({ lead, hint }: { lead: S.Lead; hint?: string }) {
  const nav = useNavigate();
  const go = () => nav(`/sales/lead/${lead.id}`);
  const meta = [lead.area || lead.city, lead.erp].filter(Boolean).join(" · ");
  return (
    <div role="link" tabIndex={0} onClick={go} onKeyDown={(e) => e.key === "Enter" && go()}
         className="flex min-w-0 cursor-pointer items-center gap-3 rounded-2xl border border-slate-100 bg-white p-4 shadow-[0_1px_3px_rgba(15,23,42,0.06)] transition hover:border-violet-200">
      <div className="min-w-0 flex-1">
        <div className="truncate text-[15px] font-semibold text-slate-900">{lead.company}</div>
        <div className="mt-0.5 truncate text-sm text-slate-500">
          {meta}{lead.jobs_total ? `${meta ? " · " : ""}${lead.jobs_total} jobs/month` : ""}
        </div>
        <div className="mt-2 flex flex-wrap items-center gap-1.5">
          <TempBadge temp={lead.interest} />
          {lead.stage !== "new" && <StageBadge stage={lead.stage} />}
          {lead.do_not_call && <span className="rounded-md bg-rose-50 px-2 py-0.5 text-xs font-semibold text-rose-600">Do not call</span>}
          {lead.owner_name && <span className="truncate text-xs text-slate-400">{lead.owner_name}</span>}
        </div>
        {hint && <div className="mt-1.5 truncate text-xs font-medium text-violet-700">{hint}</div>}
      </div>
      {lead.phone && !lead.do_not_call && <CallButton phone={lead.phone} />}
    </div>
  );
}

function MeetingCard({ m }: { m: S.Appointment }) {
  const status = m.status === "planned" ? null : m.status.replace("_", " ");
  return (
    <Link to={`/sales/lead/${m.lead_id}`}
          className="flex items-center gap-3 rounded-2xl border border-slate-100 bg-white p-3 shadow-[0_1px_3px_rgba(15,23,42,0.06)] transition hover:border-violet-200">
      <div className={cx("grid w-20 shrink-0 place-items-center self-stretch rounded-xl px-2 py-3 text-center text-sm font-bold",
        m.status === "planned" ? "bg-violet-50 text-violet-700" : "bg-slate-50 text-slate-500")}>{formatTime(m.at)}</div>
      <div className="min-w-0 flex-1">
        <div className="truncate font-semibold text-slate-900">{m.company}</div>
        {(m.place || m.address) && <div className="mt-1 flex items-center gap-1.5 text-sm text-slate-500"><PinIcon className="h-4 w-4 shrink-0" /><span className="truncate">{m.place || m.address}</span></div>}
        <div className="mt-0.5 flex items-center gap-1.5 text-sm text-slate-500"><UsersIcon className="h-4 w-4 shrink-0" /><span className="truncate">{m.with_name || "Nobody yet"}</span>
          {status && <span className="ml-1 shrink-0 rounded-md bg-slate-100 px-1.5 py-0.5 text-xs font-medium capitalize text-slate-600">{status}</span>}</div>
      </div>
      <ChevronRight className="h-5 w-5 shrink-0 text-slate-300" />
    </Link>
  );
}

// ------------------------------------------------------------------ Today

type TodayKey = "meetings" | "late" | "due" | "new";

function TodayView() {
  const { data, error } = useLoad(S.getToday);
  const [open, setOpen] = useState<TodayKey | null>(null);
  if (error) return <ErrorLine msg={error} />;
  if (!data) return <Loading />;
  const when = (l: S.Lead) => (l.next_action_at ? `${formatDateTime(l.next_action_at)} · ${l.next_action_note}` : "");
  const tiles: { key: TodayKey; title: string; count: number; unit: string; icon: ReactNode; tint: string; ic: string }[] = [
    { key: "meetings", title: "Meetings today", count: data.meetings.length, unit: "meeting", icon: <CalIcon />, tint: "bg-violet-50/70", ic: "bg-violet-100 text-violet-600" },
    { key: "late", title: "Late (follow-up)", count: data.late.length, unit: "lead", icon: <AlarmIcon />, tint: "bg-rose-50/70", ic: "bg-rose-100 text-rose-600" },
    { key: "due", title: "Calls due today", count: data.due.length, unit: "lead", icon: <PhoneIcon />, tint: "bg-emerald-50/70", ic: "bg-emerald-100 text-emerald-600" },
    { key: "new", title: "New leads to call", count: data.new.length, unit: "lead", icon: <UsersIcon />, tint: "bg-sky-50/70", ic: "bg-sky-100 text-sky-600" },
  ];
  const shown: TodayKey = open ?? (data.late.length ? "late" : data.due.length ? "due" : data.meetings.length ? "meetings" : "new");
  const nextMeeting = data.meetings[0];
  const nextCall = data.late[0] ?? data.due[0] ?? data.new[0];
  return (
    <div>
      <GetAppBanner />
      <PageTitle title="Today" sub="Your calls, meetings and follow-ups."
                 right={<span className="inline-flex shrink-0 items-center gap-1.5 rounded-full border border-violet-200 bg-white px-3 py-1.5 text-sm font-semibold text-violet-700"><CalIcon className="h-4 w-4" />{WEEKDAY.format(new Date())}</span>} />
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">
        {tiles.map((t) => (
          <button key={t.key} type="button" onClick={() => setOpen(t.key)}
                  className={cx("flex items-center gap-3 rounded-2xl p-4 text-left transition", t.tint,
                    shown === t.key ? "ring-2 ring-violet-500" : "ring-1 ring-transparent hover:ring-slate-200")}>
            <span className={cx("grid h-11 w-11 shrink-0 place-items-center rounded-xl", t.ic)}>{t.icon}</span>
            <span className="min-w-0 flex-1">
              <span className="block font-semibold text-slate-900">{t.title}</span>
              <span className="block text-sm text-slate-500">{t.count} {t.unit}{t.count === 1 ? "" : "s"}</span>
            </span>
            <ChevronRight className="h-5 w-5 shrink-0 text-slate-400" />
          </button>
        ))}
      </div>

      {(nextMeeting || nextCall) && (
        <div className="mt-6">
          <h2 className="mb-2 text-lg font-bold text-slate-900">Next up</h2>
          {nextMeeting ? (
            <Link to={`/sales/lead/${nextMeeting.lead_id}`} className="flex items-center gap-3 rounded-2xl border border-slate-100 bg-white p-4 shadow-[0_1px_3px_rgba(15,23,42,0.06)]">
              <div className="min-w-0 flex-1">
                <div className="flex items-center gap-2">
                  <span className="rounded-lg bg-slate-100 px-2 py-0.5 text-sm font-bold text-slate-800">{formatTime(nextMeeting.at)}</span>
                  <span className="rounded-lg bg-violet-50 px-2 py-0.5 text-sm font-semibold text-violet-700">Meeting</span>
                </div>
                <div className="mt-2 truncate text-[17px] font-semibold text-slate-900">{nextMeeting.company}</div>
                {(nextMeeting.place || nextMeeting.address) && <div className="mt-0.5 flex items-center gap-1.5 text-sm text-slate-500"><PinIcon className="h-4 w-4 shrink-0" /><span className="truncate">{nextMeeting.place || nextMeeting.address}</span></div>}
              </div>
              <ChevronRight className="h-5 w-5 shrink-0 text-slate-400" />
            </Link>
          ) : nextCall && <LeadCard lead={nextCall} hint={when(nextCall) || "Call now"} />}
        </div>
      )}

      <div className="mt-6">
        <div className="mb-2 flex items-center justify-between">
          <h2 className="text-lg font-bold text-slate-900">{tiles.find((t) => t.key === shown)?.title}</h2>
          {shown === "new" && <Link to="/sales/new" className="text-sm font-semibold text-violet-700">+ Add lead</Link>}
        </div>
        <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
          {shown === "meetings" && (data.meetings.length ? data.meetings.map((m) => <MeetingCard key={m.id} m={m} />) : <Empty>No meetings today.</Empty>)}
          {shown === "late" && (data.late.length ? data.late.map((l) => <LeadCard key={l.id} lead={l} hint={when(l)} />) : <Empty>Nothing late. Well done.</Empty>)}
          {shown === "due" && (data.due.length ? data.due.map((l) => <LeadCard key={l.id} lead={l} hint={when(l)} />) : <Empty>No calls due. Call new leads instead.</Empty>)}
          {shown === "new" && (data.new.length ? data.new.map((l) => <LeadCard key={l.id} lead={l} />) : <Empty>No new leads. Add one or import a list.</Empty>)}
        </div>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ Leads

function LeadsView() {
  const { user } = useAuth();
  const [q, setQ] = useState("");
  const [stage, setStage] = useState("open");
  const [mine, setMine] = useState(false);
  const [temp, setTemp] = useState("");
  const search = useDebounced(q);
  const { data, error } = useLoad(() => S.listLeads({ q: search || undefined, stage, owner: mine ? user?.id : undefined }), [search, stage, mine]);
  const openCount = data ? OPEN.reduce((n, s) => n + (data.stages[s] ?? 0), 0) : 0;
  const allCount = data ? Object.values(data.stages).reduce((n, v) => n + v, 0) : 0;
  const leads = (data?.leads ?? []).filter((l) => !temp || l.interest === temp);
  return (
    <div>
      <PageTitle title="Leads" right={<span className="hidden sm:block"><Link to="/sales/new" className={btnPrimary}><PlusIcon className="h-5 w-5" />Add lead</Link></span>} />
      <div className="relative">
        <SearchIcon className="pointer-events-none absolute left-3.5 top-1/2 h-5 w-5 -translate-y-1/2 text-slate-400" />
        <input className={cx(inputCls, "pl-11")} type="search" placeholder="Search company, phone, area, person" value={q} onChange={(e) => setQ(e.target.value)} />
      </div>
      <div className="no-scrollbar -mx-4 mt-3 flex gap-2 overflow-x-auto px-4 pb-1 lg:mx-0 lg:flex-wrap lg:px-0">
        <Chip active={stage === "open"} onClick={() => setStage("open")}>Open{data ? ` (${openCount})` : ""}</Chip>
        <Chip active={stage === ""} onClick={() => setStage("")}>All{data ? ` (${allCount})` : ""}</Chip>
        <Chip active={mine} onClick={() => setMine(!mine)}>Mine</Chip>
        {(["hot", "warm", "cold"] as const).map((t) => (
          <Chip key={t} active={temp === t} onClick={() => setTemp(temp === t ? "" : t)}><span className="capitalize">{t}</span></Chip>
        ))}
      </div>
      <div className="no-scrollbar -mx-4 mt-2 flex gap-2 overflow-x-auto px-4 pb-1 lg:mx-0 lg:flex-wrap lg:px-0">
        {S.STAGES.map((s) => (
          <Chip key={s} active={stage === s} onClick={() => setStage(stage === s ? "open" : s)}>
            {STAGE_NAMES[s]}{data?.stages[s] ? ` ${data.stages[s]}` : ""}
          </Chip>
        ))}
      </div>
      <div className="mt-4"><ErrorLine msg={error} /></div>
      {!data ? <Loading /> : (
        <>
          <p className="mb-2 text-sm text-slate-500">{leads.length} lead{leads.length === 1 ? "" : "s"}</p>
          {leads.length === 0 ? <Empty>No leads here.</Empty> : (
            <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">{leads.map((l) => <LeadCard key={l.id} lead={l} />)}</div>
          )}
        </>
      )}
    </div>
  );
}

// ------------------------------------------------------------------ New lead

function Field({ label, children }: { label: string; children: ReactNode }) {
  return <label className="block"><span className={labelCls}>{label}</span>{children}</label>;
}

/** A Google Maps "Share" text -> name, address, area, phone, map link. Typed by a person in the app;
 * nothing is fetched from Google. Lines: name, address, link (the order varies a little by phone). */
function parseMapsShare(text: string): Partial<Record<"company" | "address" | "area" | "phone" | "source_ref", string>> {
  const url = text.match(/https?:\/\/\S+/)?.[0] ?? "";
  const lines = text.replace(url, "").split(/\r?\n/).map((l) => l.trim().replace(/^["“]|["”]$/g, "")).filter(Boolean);
  if (!lines.length) return url ? { source_ref: url } : {};
  const phone = text.match(/(?:\+91[\s-]?|\b0)?(?:[6-9]\d{4}[\s-]?\d{5}|44[\s-]?\d{4}[\s-]?\d{4})\b/)?.[0] ?? "";
  const [company, ...rest] = lines.filter((l) => l !== phone);
  const address = rest.join(", ");
  const parts = address.split(",").map((p) => p.trim());
  const at = parts.findIndex((p) => /chennai/i.test(p));
  const area = at > 0 ? parts[at - 1] : "";
  return { company, address, area, ...(phone ? { phone } : {}), ...(url ? { source_ref: url } : {}) };
}

function NewLeadView() {
  const nav = useNavigate();
  const [f, setF] = useState({ company: "", phone: "", contact_name: "", contact_role: "", area: "", address: "", email: "", website: "", cb_license: "", notes: "", source_ref: "" });
  const [share, setShare] = useState("");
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
      const d = (err as { response?: { status?: number; data?: { detail?: { lead?: S.Lead } } } }).response;
      if (d?.status === 409 && d.data?.detail?.lead) setDup(d.data.detail.lead);
      else setError(apiError(err, "Could not save."));
    } finally { setBusy(false); }
  }
  return (
    <form onSubmit={save} className="mx-auto max-w-2xl">
      <PageTitle title="New lead" sub="Only the company name is needed. Add what you know." />
      <div className="space-y-4">
        <Card title="Paste from Google Maps">
          <p className="mb-2 text-sm text-slate-500">In the Google Maps app open the broker, tap Share, Copy, then paste here.</p>
          <textarea className={inputCls} rows={3} value={share} placeholder="Name, address and the maps link"
                    onChange={(e) => { setShare(e.target.value); const m = parseMapsShare(e.target.value); setF((old) => ({ ...old, ...m })); }} />
          {f.source_ref && <p className="mt-2 text-xs text-emerald-700">Filled from Google Maps. Check the details below.</p>}
        </Card>
        <Card title="Company">
          <div className="space-y-4">
            <Field label="Company name *"><input className={inputCls} value={f.company} onChange={set("company")} /></Field>
            <Field label="Phone"><input className={inputCls} type="tel" inputMode="tel" value={f.phone} onChange={set("phone")} /></Field>
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label="Area"><input className={inputCls} placeholder="e.g. Parrys, Meenambakkam" value={f.area} onChange={set("area")} /></Field>
              <Field label="Customs broker licence no."><input className={inputCls} value={f.cb_license} onChange={set("cb_license")} /></Field>
            </div>
            <Field label="Address"><input className={inputCls} value={f.address} onChange={set("address")} /></Field>
          </div>
        </Card>
        <Card title="Contact">
          <div className="space-y-4">
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label="Contact person"><input className={inputCls} value={f.contact_name} onChange={set("contact_name")} /></Field>
              <Field label="Their role"><input className={inputCls} value={f.contact_role} onChange={set("contact_role")} /></Field>
              <Field label="Email"><input className={inputCls} type="email" inputMode="email" value={f.email} onChange={set("email")} /></Field>
              <Field label="Website"><input className={inputCls} inputMode="url" value={f.website} onChange={set("website")} /></Field>
            </div>
            <Field label="Notes"><textarea className={inputCls} rows={3} value={f.notes} onChange={set("notes")} /></Field>
          </div>
        </Card>
        {dup && (
          <p className="rounded-xl bg-amber-50 px-4 py-3 text-sm text-amber-900">
            We already have this lead: <Link className="font-semibold underline" to={`/sales/lead/${dup.id}`}>{dup.company}</Link>
            {dup.owner_name ? ` (${dup.owner_name})` : ""}.
          </p>
        )}
        <ErrorLine msg={error} />
        <button className={cx(btnPrimary, "w-full")} disabled={busy || !f.company.trim()}>{busy ? "Saving…" : "Save lead"}</button>
      </div>
    </form>
  );
}

// ------------------------------------------------------------------ Lead page

type SheetKind = "" | "call_back" | "qualify" | "book" | "lost" | "edit" | "done";

function LeadView() {
  const { id = "" } = useParams();
  const [params, setParams] = useSearchParams();
  const nav = useNavigate();
  const { data: lead, error, reload } = useLoad(() => S.getLead(id), [id]);
  const team = useLoad(S.getTeam);
  const [sheet, setSheet] = useState<SheetKind>(params.get("book") ? "book" : "");
  const [doneId, setDoneId] = useState("");
  const [tab, setTab] = useState<"details" | "activity" | "meetings">("details");
  const [note, setNote] = useState("");
  const [memo, setMemo] = useState("");
  const close = useCallback(() => { setSheet(""); if (params.get("book")) setParams({}, { replace: true }); }, [params, setParams]);

  async function act(p: Promise<unknown>, done = "") {
    try { await p; close(); setNote(""); setMemo(""); reload(); if (done) toast.success(done); }
    catch (e) { toast.error(apiError(e, "Could not save.")); }
  }
  if (error) return <ErrorLine msg={error} />;
  if (!lead) return <Loading />;
  const closed = lead.stage === "won" || lead.stage === "lost";
  const wa = waOf(lead.phone), map = mapOf(lead);
  const answered = lead.jobs_total > 0 && !!lead.erp && !!lead.decision_maker;
  const planned = lead.appointments.find((a) => a.status === "planned");
  const contact = [lead.contact_name && `${lead.contact_name}${lead.contact_role ? ` (${lead.contact_role})` : ""}`, lead.area || lead.city].filter(Boolean).join(" · ");

  return (
    <div className={cx("mx-auto max-w-3xl", !closed && "pb-20")}>
      <div className="mb-3 flex items-center justify-between">
        <button type="button" onClick={() => nav(-1)} className="grid h-10 w-10 place-items-center rounded-full text-slate-700 hover:bg-slate-100" aria-label="Back"><ArrowLeft /></button>
        <button type="button" onClick={() => setSheet("edit")} className="inline-flex h-10 items-center gap-1.5 rounded-full px-3 text-sm font-semibold text-violet-700 hover:bg-violet-50"><PencilIcon className="h-4 w-4" />Edit</button>
      </div>

      <h1 className="text-2xl font-bold leading-tight tracking-tight text-slate-900">{lead.company}</h1>
      <div className="mt-2 flex flex-wrap items-center gap-1.5">
        <StageBadge stage={lead.stage} />
        <TempBadge temp={lead.interest} />
        {lead.do_not_call && <span className="rounded-md bg-rose-50 px-2 py-0.5 text-xs font-semibold text-rose-600">Do not call</span>}
        {lead.referred_by && <span className="rounded-md bg-amber-50 px-2 py-0.5 text-xs font-semibold text-amber-700">Referred by {lead.referred_by}</span>}
        {!closed && (
          <button type="button" onClick={() => act(S.patchLead(lead.id, { focus: !lead.focus }), lead.focus ? "Taken out of Focus" : "Added to Focus")}
                  className={cx("inline-flex items-center gap-1 rounded-md px-2 py-0.5 text-xs font-semibold", lead.focus ? "bg-violet-600 text-white" : "bg-slate-100 text-slate-600 hover:bg-violet-50")}>
            <StarIcon className="h-3.5 w-3.5" />{lead.focus ? "In Focus" : "Add to Focus"}
          </button>
        )}
      </div>
      {contact && <p className="mt-2 text-sm text-slate-600">{contact}</p>}
      {lead.lost_reason && <p className="mt-1 text-sm font-medium text-rose-600">Lost: {lead.lost_reason}</p>}

      <div className="mt-5 grid grid-cols-3 gap-2">
        <QuickAction label="Call" href={lead.phone && !lead.do_not_call ? `tel:${telOf(lead.phone)}` : ""} cls="bg-emerald-600 text-white" icon={<PhoneIcon className="h-6 w-6" />} />
        <QuickAction label="WhatsApp" href={!lead.do_not_call ? wa : ""} cls="bg-emerald-50 text-emerald-600" icon={<WhatsAppIcon className="h-6 w-6" />} external />
        <QuickAction label="Map" href={map} cls="bg-violet-50 text-violet-600" icon={<PinIcon className="h-6 w-6" />} external />
      </div>


      {!closed && !lead.do_not_call && (
        <Card className="mt-4" title="After the call, tap one">
          <div className="grid grid-cols-2 gap-2">
            {OUTCOMES.map((o) => (
              <button key={o.key} type="button" className={o.cls}
                      onClick={() => (o.key === "call_back" ? setSheet("call_back") : act(S.logCall(lead.id, { outcome: o.key, note }), `Saved: ${o.label}`))}>
                {o.label}
              </button>
            ))}
          </div>
          <input className={cx(inputCls, "mt-3")} placeholder="Note about the call (optional)" value={note} onChange={(e) => setNote(e.target.value)} />
        </Card>
      )}

      <div className="mt-5 flex border-b border-slate-200">
        {(["details", "activity", "meetings"] as const).map((t) => (
          <button key={t} type="button" onClick={() => setTab(t)}
                  className={cx("flex-1 border-b-2 py-3 text-sm font-semibold capitalize", tab === t ? "border-violet-600 text-violet-700" : "border-transparent text-slate-500")}>
            {t}{t === "meetings" && lead.appointments.length ? ` (${lead.appointments.length})` : ""}
          </button>
        ))}
      </div>

      {tab === "details" && (
        <div className="mt-4 space-y-4">
          <Card title="The 5 questions"
                action={answered ? <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2.5 py-1 text-xs font-semibold text-emerald-700"><CheckIcon className="h-3.5 w-3.5" />Completed</span>
                  : !closed && <button type="button" className="text-sm font-semibold text-violet-700" onClick={() => setSheet("qualify")}>Ask now</button>}>
            <dl className="divide-y divide-slate-100 text-sm">
              <QRow icon={<PlaneIcon className="h-4 w-4" />} label="Shipment types" value={S.STREAMS.filter((s) => lead.streams[s]).join(", ")} />
              <QRow icon={<BarsIcon className="h-4 w-4" />} label="Jobs per month" value={lead.jobs_total ? String(lead.jobs_total) : ""} />
              <QRow icon={<MonitorIcon className="h-4 w-4" />} label="ERP / software" value={lead.erp} />
              <QRow icon={<UsersIcon className="h-4 w-4" />} label="Data-entry people" value={lead.data_entry_staff == null ? "" : String(lead.data_entry_staff)} />
              <QRow icon={<PersonIcon className="h-4 w-4" />} label="Decision maker" value={lead.decision_maker} />
            </dl>
            {lead.jobs_total > 0 && <p className="mt-3 rounded-xl bg-slate-50 px-3 py-2 text-sm text-slate-600">{lead.jobs_total} jobs a month ≈ <b className="text-slate-900">{money(lead.monthly_value)}</b> a month</p>}
            {answered && !closed && <button type="button" className={cx(btnOutline, "mt-3 w-full")} onClick={() => setSheet("qualify")}>Edit answers</button>}
          </Card>

          {!closed && (
            <div>
              <h3 className="mb-2 text-sm font-semibold text-slate-900">Next step</h3>
              {planned ? (
                <button type="button" onClick={() => setTab("meetings")} className="flex w-full items-center gap-3 rounded-2xl bg-violet-50 p-4 text-left">
                  <span className="grid h-10 w-10 shrink-0 place-items-center rounded-xl bg-white text-violet-600"><CalIcon /></span>
                  <span className="min-w-0 flex-1"><span className="block font-semibold text-violet-800">Meeting booked</span>
                    <span className="block truncate text-sm text-slate-600">{formatDateTime(planned.at)}{planned.with_name ? ` · ${planned.with_name}` : ""}</span></span>
                  <ChevronRight className="h-5 w-5 text-violet-400" />
                </button>
              ) : lead.next_action_at ? (
                <div className="flex items-center gap-3 rounded-2xl bg-violet-50 p-4">
                  <span className="grid h-10 w-10 shrink-0 place-items-center rounded-xl bg-white text-violet-600"><AlarmIcon /></span>
                  <span className="min-w-0"><span className="block font-semibold text-violet-800">{lead.next_action_note || "Follow up"}</span>
                    <span className="block text-sm text-slate-600">{formatDateTime(lead.next_action_at)}</span></span>
                </div>
              ) : (
                <button type="button" onClick={() => setSheet("book")} className={cx(btnOutline, "w-full")}><CalIcon className="h-5 w-5" />Book a meeting</button>
              )}
            </div>
          )}

          <Card title="Contact details" action={<button type="button" className="text-sm font-semibold text-violet-700" onClick={() => setSheet("edit")}>Edit</button>}>
            <dl className="grid grid-cols-2 gap-x-4 gap-y-3 text-sm">
              <Info label="Phone" value={lead.phone} />
              <Info label="Other phone" value={lead.alt_phone} />
              <Info label="Email" value={lead.email} />
              <Info label="Website" value={lead.website} />
              <Info label="Address" value={lead.address} />
              <Info label="Licence no." value={lead.cb_license} />
              <Info label="Owner" value={lead.owner_name || "Nobody yet"} />
              <Info label="Source" value={`${lead.source} · score ${lead.score}`} />
            </dl>
            {lead.notes && <p className="mt-3 whitespace-pre-wrap rounded-xl bg-slate-50 px-3 py-2 text-sm text-slate-700">{lead.notes}</p>}
          </Card>
        </div>
      )}

      {tab === "activity" && (
        <div className="mt-4 space-y-4">
          <div className="flex gap-2">
            <input className={inputCls} placeholder="Write a note" value={memo} onChange={(e) => setMemo(e.target.value)} />
            <button type="button" className={cx(btnPrimary, "shrink-0")} disabled={!memo.trim()} onClick={() => act(S.addNote(lead.id, memo.trim()), "Note added")}>Add</button>
          </div>
          <ol className="relative ml-1.5 space-y-4 border-l-2 border-slate-100 pl-5">
            {lead.activities.map((a) => (
              <li key={a.id} className="relative">
                <span className={cx("absolute -left-[27px] top-1 h-3 w-3 rounded-full ring-4 ring-white",
                  a.kind === "call" ? "bg-emerald-500" : a.kind === "meeting" ? "bg-violet-500" : a.kind === "stage" ? "bg-amber-500" : "bg-slate-300")} />
                <div className="text-sm text-slate-900">{a.note || a.outcome || a.kind}</div>
                <div className="text-xs text-slate-500">{a.by} · {formatDateTime(a.at)}</div>
              </li>
            ))}
          </ol>
        </div>
      )}

      {tab === "meetings" && (
        <div className="mt-4 space-y-3">
          {!closed && <button type="button" className={cx(btnPrimary, "w-full")} onClick={() => setSheet("book")}><PlusIcon className="h-5 w-5" />Book meeting</button>}
          {lead.appointments.length === 0 && <Empty>No meetings yet.</Empty>}
          {lead.appointments.map((a) => (
            <Card key={a.id}>
              <div className="flex items-start justify-between gap-2">
                <div className="min-w-0">
                  <div className="font-semibold text-slate-900">{dayLabel(a.at)}, {formatTime(a.at)}</div>
                  <div className="mt-1 text-sm text-slate-500">{[a.with_name, a.place].filter(Boolean).join(" · ")}</div>
                  {a.note && <div className="mt-1 text-sm text-slate-600">{a.note}</div>}
                  {a.outcome_note && <div className="mt-1 text-sm text-slate-800">Result: {a.outcome_note}</div>}
                </div>
                <span className={cx("shrink-0 rounded-full px-2.5 py-0.5 text-xs font-semibold capitalize",
                  a.status === "planned" ? "bg-violet-50 text-violet-700" : a.status === "done" ? "bg-emerald-50 text-emerald-700" : "bg-slate-100 text-slate-600")}>{a.status.replace("_", " ")}</span>
              </div>
              {a.status === "planned" && (
                <div className="mt-3 grid grid-cols-3 gap-2">
                  <button type="button" className={btnGood} onClick={() => { setDoneId(a.id); setSheet("done"); }}>Done</button>
                  <button type="button" className={btnSoft} onClick={() => act(S.updateAppointment(a.id, { status: "no_show" }), "Marked no show")}>No show</button>
                  <button type="button" className={btnSoft} onClick={() => act(S.updateAppointment(a.id, { status: "cancelled" }), "Meeting cancelled")}>Cancel</button>
                </div>
              )}
            </Card>
          ))}
        </div>
      )}

      {!closed && (
        <div className="fixed inset-x-0 bottom-[calc(4.5rem+env(safe-area-inset-bottom))] z-20 border-t border-slate-100 bg-white/95 px-4 py-3 backdrop-blur lg:bottom-0 lg:left-64">
          <div className="mx-auto grid max-w-3xl grid-cols-3 gap-2">
            <button type="button" className={cx(btnSoft, "bg-violet-50 text-violet-700 hover:bg-violet-100")} onClick={() => act(S.setStage(lead.id, { stage: "pilot" }), "Moved to Pilot")}>Pilot</button>
            <button type="button" className={btnGood} onClick={() => window.confirm(`Mark ${lead.company} as won?`) && act(S.setStage(lead.id, { stage: "won" }), "Won!")}>Won</button>
            <button type="button" className={btnBad} onClick={() => setSheet("lost")}>Lost</button>
          </div>
        </div>
      )}

      <Sheet open={sheet === "call_back"} onClose={close} title="When should we call back?">
        <CallBack onSave={(at) => act(S.logCall(lead.id, { outcome: "call_back", call_back_at: at, note }), "Call back saved")} />
      </Sheet>
      <Sheet open={sheet === "qualify"} onClose={close} title="The 5 questions">
        <Qualify lead={lead} onSave={(b) => act(S.qualify(lead.id, b), "Answers saved")} />
      </Sheet>
      <Sheet open={sheet === "book"} onClose={close} title="Book a meeting">
        <Book lead={lead} team={team.data ?? []} onSave={(b) => act(S.book(lead.id, b), "Meeting booked")} />
      </Sheet>
      <Sheet open={sheet === "lost"} onClose={close} title="Why did we lose it?">
        <div className="grid grid-cols-2 gap-2">
          {LOST_REASONS.map((r) => <button key={r} type="button" className={btnOutline} onClick={() => act(S.setStage(lead.id, { stage: "lost", lost_reason: r, note }), "Marked lost")}>{r}</button>)}
        </div>
      </Sheet>
      <Sheet open={sheet === "done"} onClose={close} title="How did the meeting go?">
        <MeetingDone onSave={(outcome_note, interest) => act(S.updateAppointment(doneId, { status: "done", outcome_note, interest }), "Meeting done")} />
      </Sheet>
      <Sheet open={sheet === "edit"} onClose={close} title="Edit details">
        <EditLead lead={lead} team={team.data ?? []} onSave={(b) => act(S.patchLead(lead.id, b), "Details saved")} />
      </Sheet>
    </div>
  );
}

function QuickAction({ label, href, cls, icon, external }: { label: string; href: string; cls: string; icon: ReactNode; external?: boolean }) {
  const inner = (
    <>
      <span className={cx("grid h-14 w-14 place-items-center rounded-full shadow-sm", href ? cls : "bg-slate-100 text-slate-300")}>{icon}</span>
      <span className={cx("text-sm font-medium", href ? "text-slate-700" : "text-slate-300")}>{label}</span>
    </>
  );
  return href
    ? <a href={href} target={external ? "_blank" : undefined} rel={external ? "noreferrer" : undefined} className="flex flex-col items-center gap-1.5">{inner}</a>
    : <span className="flex flex-col items-center gap-1.5" aria-disabled="true">{inner}</span>;
}
function QRow({ icon, label, value }: { icon: ReactNode; label: string; value: string }) {
  return (
    <div className="flex items-start gap-3 py-2.5">
      <span className="mt-0.5 text-slate-400">{icon}</span>
      <dt className="w-28 shrink-0 text-slate-500 sm:w-36">{label}</dt>
      <dd className={cx("min-w-0 flex-1 text-right font-medium", value ? "text-slate-900" : "text-slate-300")}>{value || "-"}</dd>
    </div>
  );
}
function Info({ label, value }: { label: string; value: string }) {
  return <div className="min-w-0"><dt className="text-xs text-slate-500">{label}</dt><dd className={cx("truncate", value ? "text-slate-900" : "text-slate-300")}>{value || "-"}</dd></div>;
}

function CallBack({ onSave }: { onSave: (iso: string) => void }) {
  const [at, setAt] = useState(tomorrowAt(11));
  return (
    <div className="space-y-4">
      <Field label="Date and time they gave"><input type="datetime-local" className={inputCls} value={at} onChange={(e) => setAt(e.target.value)} /></Field>
      <button type="button" className={cx(btnPrimary, "w-full")} disabled={!at} onClick={() => onSave(toIso(at))}>Save call back</button>
    </div>
  );
}

function MeetingDone({ onSave }: { onSave: (note: string, interest: string) => void }) {
  const [note, setNote] = useState("");
  const [interest, setInterest] = useState("");
  return (
    <div className="space-y-4">
      <Field label="What happened (optional)"><textarea className={inputCls} rows={3} placeholder="e.g. wants a pilot on Air Import" value={note} onChange={(e) => setNote(e.target.value)} /></Field>
      <TempPicker value={interest} onChange={setInterest} />
      <button type="button" className={cx(btnPrimary, "w-full")} onClick={() => onSave(note, interest)}>Mark meeting done</button>
    </div>
  );
}

function TempPicker({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  const cls: Record<string, string> = { hot: "bg-rose-600 text-white", warm: "bg-amber-500 text-white", cold: "bg-sky-600 text-white" };
  return (
    <div>
      <span className={labelCls}>How keen are they?</span>
      <div className="grid grid-cols-3 gap-2">
        {["hot", "warm", "cold"].map((i) => (
          <button key={i} type="button" onClick={() => onChange(value === i ? "" : i)}
                  className={cx("min-h-12 rounded-xl text-[15px] font-semibold capitalize", value === i ? cls[i] : "bg-slate-100 text-slate-700")}>{i}</button>
        ))}
      </div>
    </div>
  );
}

function Qualify({ lead, onSave }: { lead: S.LeadFull; onSave: (b: Parameters<typeof S.qualify>[1]) => void }) {
  const [streams, setStreams] = useState<Record<string, boolean>>(Object.fromEntries(S.STREAMS.map((s) => [s, !!lead.streams[s]])));
  const [jobs, setJobs] = useState(lead.jobs_total ? String(lead.jobs_total) : "");
  const [erp, setErp] = useState(lead.erp);
  const [staff, setStaff] = useState(lead.data_entry_staff == null ? "" : String(lead.data_entry_staff));
  const [dm, setDm] = useState(lead.decision_maker);
  const [contact, setContact] = useState(lead.contact_name);
  const [role, setRole] = useState(lead.contact_role);
  const [interest, setInterest] = useState<string>(lead.interest || "warm");
  const num = (v: string) => v.replace(/\D/g, "");
  return (
    <div className="space-y-5">
      <div>
        <p className="mb-2 text-sm font-semibold text-slate-900">1. Which shipment types do they handle?</p>
        <div className="space-y-2">
          {S.STREAMS.map((s) => (
            <div key={s} className="flex items-center justify-between gap-3 rounded-xl border border-slate-200 px-3 py-2">
              <span className="text-[15px] font-medium text-slate-800">{s}</span>
              <div className="grid shrink-0 grid-cols-2 gap-1.5">
                <button type="button" onClick={() => setStreams({ ...streams, [s]: true })}
                        className={cx("min-h-10 w-16 rounded-lg text-sm font-semibold", streams[s] ? "bg-emerald-600 text-white" : "bg-slate-100 text-slate-600")}>Yes</button>
                <button type="button" onClick={() => setStreams({ ...streams, [s]: false })}
                        className={cx("min-h-10 w-16 rounded-lg text-sm font-semibold", !streams[s] ? "bg-slate-700 text-white" : "bg-slate-100 text-slate-600")}>No</button>
              </div>
            </div>
          ))}
        </div>
      </div>
      <Field label="2. Total jobs per month (all work together)">
        <input className={inputCls} inputMode="numeric" placeholder="e.g. 300" value={jobs} onChange={(e) => setJobs(num(e.target.value))} />
      </Field>
      <Field label="3. Which ERP or software?">
        <input className={inputCls} list="erp-list" value={erp} onChange={(e) => setErp(e.target.value)} />
        <datalist id="erp-list"><option value="Live IMPEX (Softlink)" /><option value="ICEGATE only" /><option value="Excel" /><option value="Own software" /></datalist>
      </Field>
      <Field label="4. How many people do data entry?"><input className={inputCls} inputMode="numeric" value={staff} onChange={(e) => setStaff(num(e.target.value))} /></Field>
      <Field label="5. Who decides?"><input className={inputCls} placeholder="e.g. Mr. Kumar (MD)" value={dm} onChange={(e) => setDm(e.target.value)} /></Field>
      <div className="grid grid-cols-2 gap-3">
        <Field label="Contact person"><input className={inputCls} value={contact} onChange={(e) => setContact(e.target.value)} /></Field>
        <Field label="Their role"><input className={inputCls} value={role} onChange={(e) => setRole(e.target.value)} /></Field>
      </div>
      <TempPicker value={interest} onChange={setInterest} />
      <button type="button" className={cx(btnPrimary, "w-full")} onClick={() => onSave({
        streams, jobs_month: jobs ? Number(jobs) : null, erp, data_entry_staff: staff ? Number(staff) : null, decision_maker: dm, contact_name: contact, contact_role: role, interest,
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
    <div className="space-y-4">
      <p className="text-sm text-slate-500">With <b className="text-slate-800">{lead.company}</b></p>
      <Field label="Date and time"><input type="datetime-local" className={inputCls} value={at} onChange={(e) => setAt(e.target.value)} /></Field>
      <div>
        <span className={labelCls}>Who goes</span>
        <div className="flex flex-wrap gap-2">
          {team.map((m) => <Chip key={m.id} active={who === m.id} onClick={() => setWho(m.id)}>{m.name}</Chip>)}
        </div>
      </div>
      <Field label="Place"><input className={inputCls} placeholder="Their office, online…" value={place} onChange={(e) => setPlace(e.target.value)} /></Field>
      <Field label="Note"><input className={inputCls} value={note} onChange={(e) => setNote(e.target.value)} /></Field>
      <button type="button" className={cx(btnPrimary, "w-full")} disabled={!at} onClick={() => onSave({ at: toIso(at), with_id: who, place, note })}>Book meeting</button>
    </div>
  );
}

const EDIT_FIELDS: [keyof S.Lead, string][] = [
  ["company", "Company"], ["phone", "Phone"], ["alt_phone", "Other phone"], ["contact_name", "Contact person"], ["contact_role", "Their role"],
  ["area", "Area"], ["address", "Address"], ["email", "Email"], ["website", "Website"], ["cb_license", "Licence no."],
];
function EditLead({ lead, team, onSave }: { lead: S.LeadFull; team: S.Member[]; onSave: (b: Partial<S.Lead>) => void }) {
  const [f, setF] = useState<Record<string, string>>(Object.fromEntries(EDIT_FIELDS.map(([k]) => [k, String(lead[k] ?? "")])));
  const [notes, setNotes] = useState(lead.notes);
  const [owner, setOwner] = useState(lead.owner_id ?? "");
  const [dnc, setDnc] = useState(lead.do_not_call);
  return (
    <div className="space-y-4">
      <div className="grid gap-4 sm:grid-cols-2">
        {EDIT_FIELDS.map(([k, label]) => (
          <Field key={k} label={label}><input className={inputCls} value={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.value })} /></Field>
        ))}
      </div>
      <Field label="Notes"><textarea className={inputCls} rows={3} value={notes} onChange={(e) => setNotes(e.target.value)} /></Field>
      <Field label="Owner">
        <select className={inputCls} value={owner} onChange={(e) => setOwner(e.target.value)}>
          <option value="">Nobody</option>
          {team.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
        </select>
      </Field>
      <label className="flex items-start gap-3 rounded-xl bg-rose-50 p-3 text-sm text-rose-900">
        <input type="checkbox" className="mt-0.5 h-5 w-5 accent-rose-600" checked={dnc} onChange={(e) => setDnc(e.target.checked)} />
        <span><b>Do not call.</b> They asked us not to call again. The lead leaves every call list (DPDP Act).</span>
      </label>
      <button type="button" className={cx(btnPrimary, "w-full")} onClick={() => onSave({ ...f, notes, owner_id: owner || null, do_not_call: dnc })}>Save details</button>
    </div>
  );
}

// ------------------------------------------------------------------ Meetings

function MeetingsView() {
  const [mine, setMine] = useState(false);
  const [picker, setPicker] = useState(false);
  const { data, error } = useLoad(() => S.listAppointments(mine), [mine]);
  const days = useMemo(() => {
    const out: [string, S.Appointment[]][] = [];
    for (const a of data ?? []) {
      const d = formatDate(a.at, { year: true });
      const last = out.at(-1);
      if (last && last[0] === d) last[1].push(a); else out.push([d, [a]]);
    }
    return out;
  }, [data]);
  return (
    <div className="mx-auto max-w-3xl">
      <PageTitle title="Meetings" sub="The last 7 days and the next 30." />
      <div className="flex gap-2">
        <Chip active={!mine} onClick={() => setMine(false)}>All{!mine && data ? ` (${data.length})` : ""}</Chip>
        <Chip active={mine} onClick={() => setMine(true)}>Mine{mine && data ? ` (${data.length})` : ""}</Chip>
      </div>
      <button type="button" className={cx(btnPrimary, "mt-4 w-full")} onClick={() => setPicker(true)}><PlusIcon className="h-5 w-5" />Book meeting</button>
      <div className="mt-4"><ErrorLine msg={error} /></div>
      {!data ? <Loading /> : days.length === 0 ? <Empty>No meetings yet.</Empty> : (
        <div className="space-y-5">
          {days.map(([d, list]) => (
            <div key={d}>
              <h2 className="mb-2 text-sm font-semibold text-slate-900">{dayLabel(list[0].at)}</h2>
              <div className="space-y-2">{list.map((a) => <MeetingCard key={a.id} m={a} />)}</div>
            </div>
          ))}
        </div>
      )}
      <Sheet open={picker} onClose={() => setPicker(false)} title="Book a meeting with…">
        <LeadPicker />
      </Sheet>
    </div>
  );
}

/** Book from the Meetings page: find the lead, then its own booking form opens. */
function LeadPicker() {
  const nav = useNavigate();
  const [q, setQ] = useState("");
  const search = useDebounced(q);
  const { data } = useLoad(() => S.listLeads({ q: search || undefined, stage: "open" }), [search]);
  return (
    <div>
      <div className="relative">
        <SearchIcon className="pointer-events-none absolute left-3.5 top-1/2 h-5 w-5 -translate-y-1/2 text-slate-400" />
        <input className={cx(inputCls, "pl-11")} type="search" placeholder="Search company" value={q} onChange={(e) => setQ(e.target.value)} />
      </div>
      <div className="mt-3 max-h-[50dvh] space-y-1 overflow-y-auto">
        {(data?.leads ?? []).slice(0, 30).map((l) => (
          <button key={l.id} type="button" onClick={() => nav(`/sales/lead/${l.id}?book=1`)}
                  className="flex w-full items-center gap-3 rounded-xl px-3 py-3 text-left hover:bg-slate-50">
            <span className="min-w-0 flex-1"><span className="block truncate font-medium text-slate-900">{l.company}</span>
              <span className="block truncate text-sm text-slate-500">{[l.area || l.city, l.contact_name].filter(Boolean).join(" · ")}</span></span>
            <ChevronRight className="h-5 w-5 text-slate-300" />
          </button>
        ))}
        {data && data.leads.length === 0 && <Empty>No open lead matches.</Empty>}
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ Pipeline

function PipelineView() {
  const { data, error } = useLoad(() => S.listLeads({ stage: "" }));
  if (error) return <ErrorLine msg={error} />;
  if (!data) return <Loading />;
  return (
    <div>
      <PageTitle title="Pipeline" sub="Every lead by stage, with its value a month." />
      <div className="space-y-4 lg:flex lg:gap-3 lg:space-y-0 lg:overflow-x-auto lg:pb-2">
        {S.STAGES.map((s) => {
          const list = data.leads.filter((l) => l.stage === s);
          const value = list.reduce((n, l) => n + l.monthly_value, 0);
          return (
            <div key={s} className="rounded-2xl bg-slate-50 p-3 lg:w-72 lg:shrink-0">
              <div className="mb-2 flex items-center justify-between px-1">
                <StageBadge stage={s} />
                <span className="text-xs font-medium text-slate-500">{list.length}{value ? ` · ${money(value)}/m` : ""}</span>
              </div>
              <div className="space-y-2">
                {list.length === 0 && <p className="px-1 py-2 text-xs text-slate-400">None</p>}
                {list.map((l) => (
                  <Link key={l.id} to={`/sales/lead/${l.id}`} className="block rounded-xl bg-white p-3 text-sm shadow-sm ring-1 ring-slate-100 hover:ring-violet-200">
                    <div className="truncate font-semibold text-slate-900">{l.company}</div>
                    <div className="mt-1 flex items-center gap-1.5 text-xs text-slate-500">
                      <TempBadge temp={l.interest} />
                      <span className="truncate">{[l.jobs_total ? `${l.jobs_total} jobs` : "", l.owner_name].filter(Boolean).join(" · ")}</span>
                    </div>
                  </Link>
                ))}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ Analysis

function HBar({ label, value, max, right, color = "bg-violet-500" }: { label: string; value: number; max: number; right: string; color?: string }) {
  return (
    <div className="py-1.5">
      <div className="flex items-baseline justify-between gap-3 text-sm"><span className="truncate text-slate-700">{label}</span><span className="shrink-0 font-semibold text-slate-900">{right}</span></div>
      <div className="mt-1.5 h-2.5 rounded-full bg-slate-100">
        <div className={cx("h-2.5 rounded-full", color)} style={{ width: `${max > 0 && value > 0 ? Math.max(3, (value / max) * 100) : 0}%` }} />
      </div>
    </div>
  );
}
function Kpi({ icon, value, label, tint }: { icon: ReactNode; value: string; label: string; tint: string }) {
  return (
    <div className={cx("rounded-2xl p-4", tint)}>
      <div className="mb-3">{icon}</div>
      <div className="text-2xl font-bold tracking-tight text-slate-900">{value}</div>
      <div className="text-sm leading-snug text-slate-600">{label}</div>
    </div>
  );
}
function Stat({ label, value, small }: { label: string; value: string; small?: boolean }) {
  return (
    <div className={cx("rounded-xl", small ? "bg-white p-2" : "bg-slate-50 p-3")}>
      <div className={cx("font-bold text-slate-900", small ? "text-lg" : "text-xl")}>{value}</div>
      <div className="text-xs text-slate-500">{label}</div>
    </div>
  );
}

const FUNNEL_COLORS = ["bg-violet-500", "bg-indigo-500", "bg-sky-500", "bg-teal-500", "bg-emerald-500", "bg-lime-500"];
type ATab = "overview" | "market" | "funnel" | "team";

function AnalysisView() {
  const { data, error } = useLoad(S.getAnalysis);
  const [tab, setTab] = useState<ATab>("overview");
  if (error) return <ErrorLine msg={error} />;
  if (!data) return <Loading />;
  const f = data.funnel;
  const funnel: [string, number][] = [["Leads", f.leads], ["Called", f.called], ["Qualified", f.qualified], ["Met", f.meetings], ["Demo", f.demos], ["Won", f.won]];
  const maxStream = Math.max(0, ...data.streams.map((s) => s.leads));
  const maxErp = Math.max(0, ...data.erps.map((e) => e.leads));
  const maxLost = Math.max(0, ...data.lost_reasons.map((e) => e.leads));
  /** On a phone one tab shows at a time; on a desktop every panel shows. */
  const on = (...tabs: ATab[]) => (tabs.includes(tab) ? "" : "hidden lg:block");
  return (
    <div>
      <PageTitle title="Analysis" sub="Live from the leads and the answers to the 5 questions." />
      <div className="no-scrollbar -mx-4 mb-4 flex overflow-x-auto border-b border-slate-200 px-4 lg:hidden">
        {(["overview", "market", "funnel", "team"] as const).map((t) => (
          <button key={t} type="button" onClick={() => setTab(t)}
                  className={cx("shrink-0 border-b-2 px-4 py-3 text-sm font-semibold capitalize", tab === t ? "border-violet-600 text-violet-700" : "border-transparent text-slate-500")}>{t}</button>
        ))}
      </div>

      <div className={cx("grid grid-cols-2 gap-3 xl:grid-cols-4", tab === "overview" ? "" : "hidden lg:grid")}>
        <Kpi tint="bg-violet-50/70" icon={<UsersIcon className="h-6 w-6 text-violet-600" />} value={String(data.leads)} label="Total leads" />
        <Kpi tint="bg-emerald-50/70" icon={<WalletIcon className="h-6 w-6 text-emerald-600" />} value={money(data.open_pipeline_value)} label="Open pipeline (per month)" />
        <Kpi tint="bg-amber-50/70" icon={<TrophyIcon className="h-6 w-6 text-amber-500" />} value={money(data.won_value)} label={`Won (per month) · ${f.won} customer${f.won === 1 ? "" : "s"}`} />
        <Kpi tint="bg-sky-50/70" icon={<PhoneIcon className="h-6 w-6 text-sky-600" />} value={String(data.calls_last_7_days)} label="Calls (last 7 days)" />
      </div>

      <div className="mt-4 grid grid-cols-1 gap-4 lg:grid-cols-2">
        <Card title="Sales funnel" className={on("overview", "funnel")}>
          <div className="space-y-1.5">
            {funnel.map(([k, v], i) => {
              const prev = i > 0 ? funnel[i - 1][1] : 0;
              return (
                <div key={k} className="flex items-center gap-3">
                  <span className="w-16 shrink-0 text-sm text-slate-600">{k}</span>
                  <div className="flex h-8 min-w-0 flex-1 justify-center">
                    <div className={cx("h-8 rounded-lg", FUNNEL_COLORS[i])} style={{ width: `${f.leads ? Math.max(4, (v / f.leads) * 100) : 4}%` }} />
                  </div>
                  <span className="w-12 shrink-0 text-right text-sm font-semibold text-slate-900">{v}
                    {i > 0 && prev > 0 && <span className="block text-[11px] font-normal text-slate-400">{Math.round((v / prev) * 100)}%</span>}</span>
                </div>
              );
            })}
          </div>
        </Card>

        <Card title="Market size" className={on("market")}>
          <div className="grid grid-cols-2 gap-3">
            <Stat label="Jobs a month we know of" value={data.market.jobs_per_month_known.toLocaleString("en-IN")} />
            <Stat label="Average per broker" value={String(data.market.avg_jobs_per_lead)} />
            <Stat label="Worth (known)" value={`${money(data.market.monthly_value_known)}/m`} />
            <Stat label="If every lead is average" value={`${money(data.market.monthly_value_estimated_all)}/m`} />
          </div>
          <p className="mt-3 text-xs leading-relaxed text-slate-500">
            {data.qualified_leads} of {data.leads} leads have answered the 5 questions. Value = jobs × {data.assumptions.pages_per_job} pages a job
            × ₹{data.assumptions.price_per_page.toFixed(2)} a page; the pages a job is a guess until we see a customer's own documents.
          </p>
        </Card>

        <Card title="Brokers by shipment type" className={on("overview", "market")}>
          {data.streams.map((s) => <HBar key={s.stream} label={s.stream} value={s.leads} max={maxStream} right={`${s.leads} broker${s.leads === 1 ? "" : "s"}`} />)}
        </Card>

        <Card title="ERP / software used" className={on("market")}>
          {data.erps.length === 0 ? <Empty>None yet.</Empty> : data.erps.map((e) => <HBar key={e.erp} label={e.erp} value={e.leads} max={maxErp} right={String(e.leads)} color="bg-sky-500" />)}
        </Card>

        <Card title="Why we lose" className={on("funnel")}>
          {data.lost_reasons.length === 0 ? <Empty>No lost leads yet.</Empty> : data.lost_reasons.map((e) => <HBar key={e.reason} label={e.reason} value={e.leads} max={maxLost} right={String(e.leads)} color="bg-rose-400" />)}
        </Card>

        <Card title="Team" className={on("team")}>
          {data.people.length === 0 ? <Empty>No calls yet.</Empty> : (
            <div className="space-y-2">
              {data.people.map((p) => (
                <div key={p.name} className="rounded-xl bg-slate-50 p-3">
                  <div className="font-semibold text-slate-900">{p.name}</div>
                  <div className="mt-2 grid grid-cols-3 gap-2 text-center">
                    <Stat label="Calls" value={String(p.calls)} small />
                    <Stat label="Interested" value={String(p.interested)} small />
                    <Stat label="Meetings" value={String(p.meetings_booked)} small />
                  </div>
                </div>
              ))}
            </div>
          )}
        </Card>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ Import

const IMPORT_COLS = ["company", "phone", "contact_name", "area", "address", "email", "website", "cb_license",
  "contact_role", "city", "erp", "jobs_month", "interest", "referred_by", "notes"] as const;

/** One line a lead: comma or tab separated (paste from Excel). A first line that names the columns is used as the header. */
function parseList(text: string): S.LeadIn[] {
  const lines = text.split(/\r?\n/).map((l) => l.trim()).filter(Boolean);
  if (!lines.length) return [];
  // a row is split on tabs (from Excel), else on | (notes may have commas), else on commas
  const sep = lines[0].includes("\t") ? "\t" : lines[0].includes("|") ? "|" : ",";
  const split = (l: string) => l.split(sep).map((c) => c.trim().replace(/^"|"$/g, ""));
  let cols: string[] = [...IMPORT_COLS];
  const first = split(lines[0]).map((c) => c.toLowerCase().replace(/\s+/g, "_"));
  if (first.includes("company")) { cols = first; lines.shift(); }
  return lines.map((l) => {
    const cells = split(l);
    const row: Record<string, string> = {};
    cols.forEach((c, i) => { if ((IMPORT_COLS as readonly string[]).includes(c) && cells[i]) row[c] = cells[i]; });
    const jobs = Number((row.jobs_month ?? "").replace(/\D/g, ""));
    const interest = (row.interest ?? "").toLowerCase();
    const { jobs_month: _j, interest: _i, ...rest } = row;
    return { ...rest, company: row.company ?? "", ...(jobs ? { jobs_month: jobs } : {}),
             ...(["hot", "warm", "cold"].includes(interest) ? { interest: interest as S.Lead["interest"] } : {}) };
  }).filter((r) => r.company);
}

/** The Chennai Customs licensed-broker list (PDF): read it, check the rows, import them. */
function LicencePdfCard() {
  const [rows, setRows] = useState<S.LeadIn[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  async function read(file: File | undefined) {
    if (!file) return;
    setBusy(true); setError(null); setDone(null); setRows(null);
    try { setRows((await S.parseLicencePdf(file)).rows); }
    catch (e) { setError(apiError(e, "Could not read the PDF.")); }
    finally { setBusy(false); }
  }
  async function save() {
    if (!rows) return;
    setBusy(true); setError(null);
    try {
      const out = await S.importLeads(rows, "import");
      setDone(`${out.added} added, ${out.updated} filled in (licence numbers), ${out.skipped} already there.`);
      setRows(null);
    } catch (e) { setError(apiError(e, "Import failed.")); }
    finally { setBusy(false); }
  }
  return (
    <Card title="Customs licence list (PDF)">
      <p className="text-sm text-slate-600">
        Upload the Chennai Customs list of licensed customs brokers. Every broker on it becomes a lead with its licence
        number; brokers we already have get the licence number added.
      </p>
      <label className={cx(btnOutline, "mt-3 w-full cursor-pointer")}>
        <UploadIcon className="h-5 w-5" />{busy ? "Reading…" : "Choose the PDF"}
        <input type="file" accept="application/pdf,.pdf" className="sr-only" disabled={busy} onChange={(e) => { void read(e.target.files?.[0]); e.target.value = ""; }} />
      </label>
      <div className="mt-3 space-y-3">
        <ErrorLine msg={error} />
        {done && <p className="rounded-xl bg-emerald-50 px-4 py-3 text-sm text-emerald-800">{done}</p>}
        {rows && (
          <>
            <p className="text-sm text-slate-700">Found <b>{rows.length}</b> brokers. Check the first few:</p>
            <div className="divide-y divide-slate-100 rounded-xl border border-slate-100">
              {rows.slice(0, 8).map((r, i) => (
                <div key={i} className="px-3 py-2 text-sm">
                  <div className="font-medium text-slate-900">{r.company}</div>
                  <div className="truncate text-xs text-slate-500">{[r.cb_license, r.address, r.phone].filter(Boolean).join(" · ")}</div>
                </div>
              ))}
            </div>
            <button type="button" className={cx(btnPrimary, "w-full")} disabled={busy} onClick={save}>Import {rows.length} brokers</button>
          </>
        )}
      </div>
    </Card>
  );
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
    <div className="mx-auto max-w-3xl space-y-4">
      <PageTitle title="Import" sub="Collect brokers automatically, upload the Customs licence list, or paste a list." />
      <CollectCard />
      <LicencePdfCard />
      <Card title="Paste a list">
        <p className="mb-3 text-sm text-slate-600">
          Columns, in this order or named in a first header line: <span className="break-words font-mono text-xs text-slate-800">{IMPORT_COLS.join(", ")}</span>.
          A company or phone we already have is not added again; it only gets the details it was missing
          (for example, paste the Chennai Customs licence list as <span className="font-mono text-xs">company, cb_license</span>).
        </p>
        <textarea className={cx(inputCls, "font-mono text-sm")} rows={10} value={text} onChange={(e) => setText(e.target.value)}
                  placeholder={"company | phone | contact_name | area | notes\nSri Murugan Logistics | 9840012345 | Mr. Kumar | Parrys | asked to call Tuesday"} />
        <button type="button" className={cx(btnPrimary, "mt-3 w-full")} disabled={busy || rows.length === 0} onClick={go}>
          <UploadIcon className="h-5 w-5" />Import {rows.length} lead{rows.length === 1 ? "" : "s"}
        </button>
      </Card>
      <ErrorLine msg={error} />
      {result && (
        <Card title="Done">
          <p className="text-sm text-slate-700"><b>{result.added}</b> added, <b>{result.updated}</b> filled in, <b>{result.skipped}</b> already there.</p>
          {result.skipped_list.slice(0, 20).map((s, i) => <div key={i} className="mt-1 text-xs text-slate-500">{s.company} = {s.same_as}</div>)}
        </Card>
      )}
    </div>
  );
}

function SourceToggle({ on, disabled, onClick, title, sub }: { on: boolean; disabled?: boolean; onClick: () => void; title: string; sub: string }) {
  return (
    <button type="button" onClick={onClick} disabled={disabled}
            className={cx("flex w-full items-start gap-3 rounded-xl border p-3 text-left disabled:opacity-60",
              on ? "border-violet-300 bg-violet-50" : "border-slate-200 bg-white")}>
      <span className={cx("mt-0.5 grid h-5 w-5 shrink-0 place-items-center rounded-md border",
        on ? "border-violet-600 bg-violet-600 text-white" : "border-slate-300 bg-white")}>{on && <CheckIcon className="h-3.5 w-3.5" />}</span>
      <span className="min-w-0"><span className="block text-sm font-semibold text-slate-900">{title}</span>
        <span className="block text-xs text-slate-500">{sub}</span></span>
    </button>
  );
}

/** The collecting agent: Google Maps listings of Chennai customs brokers + their websites -> leads.
 * Everyone sees the runs; only the Super Admin starts one (it spends Google credit). */
function CollectCard() {
  const { user } = useAuth();
  const { data, error, reload } = useLoad(S.getCollect);
  const [areas, setAreas] = useState<string[] | null>(null);
  const [cap, setCap] = useState(0);
  const [useGoogle, setUseGoogle] = useState(true);
  const [useOsm, setUseOsm] = useState(true);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const running = data?.runs.some((r) => r.status === "running");
  useEffect(() => {
    if (!running) return;
    const t = setInterval(reload, 4000);
    return () => clearInterval(t);
  }, [running, reload]);
  if (error) return <ErrorLine msg={error} />;
  if (!data) return <Loading />;
  const chosen = areas ?? data.areas;
  const googleOk = data.configured && data.left_this_month > 0;
  const perRun = Math.min(data.max_searches, data.left_this_month);
  const max = Math.min(cap || perRun, perRun);
  const isAdmin = user?.role === "super_admin";
  const google = useGoogle && googleOk;
  const sources = [google && "google", useOsm && "osm"].filter(Boolean) as string[];
  async function start() {
    setBusy(true); setMsg(null);
    try { await S.startCollect({ areas: chosen, terms: data!.terms, max_searches: max, sources }); reload(); }
    catch (e) { setMsg(apiError(e, "Could not start.")); }
    finally { setBusy(false); }
  }
  return (
    <Card title="Collect brokers automatically">
      <p className="text-sm text-slate-600">
        Finds customs brokers and CHAs in Chennai, reads their own websites for email, phone, services and licence
        number, and adds them to Leads as New (marked agent). Firms we already have only get their missing details.
        Free sources only.
      </p>
      {isAdmin && (
        <div className="mt-4 space-y-4">
          <div className="space-y-2">
            <SourceToggle on={google} disabled={!googleOk} onClick={() => setUseGoogle(!useGoogle)} title="Google Maps listings"
              sub={!data.configured ? "Off: the Google key is not set on this server (GOOGLE_PLACES_API_KEY)."
                : `${data.left_this_month} of ${data.monthly_limit} free searches left this month. Never goes past the free amount.`} />
            <SourceToggle on={useOsm} onClick={() => setUseOsm(!useOsm)} title="OpenStreetMap"
              sub="Free open map data for all of Chennai. Fewer brokers than Google. © OpenStreetMap contributors." />
          </div>
          {google && (
            <>
              <div>
                <div className="mb-1.5 flex items-center justify-between">
                  <span className={labelCls}>Google Maps areas ({chosen.length})</span>
                  <button type="button" className="text-sm font-semibold text-violet-700"
                          onClick={() => setAreas(chosen.length === data.areas.length ? [] : data.areas)}>
                    {chosen.length === data.areas.length ? "Clear" : "All"}
                  </button>
                </div>
                <div className="flex flex-wrap gap-2">
                  {data.areas.map((a) => (
                    <Chip key={a} active={chosen.includes(a)} onClick={() => setAreas(chosen.includes(a) ? chosen.filter((x) => x !== a) : [...chosen, a])}>{a}</Chip>
                  ))}
                </div>
              </div>
              <Field label={`Stop after this many Google searches (most ${perRun})`}>
                <input className={inputCls} inputMode="numeric" value={String(max)}
                       onChange={(e) => setCap(Math.min(perRun, Number(e.target.value.replace(/\D/g, "")) || 0))} />
              </Field>
              <p className="text-xs text-slate-500">Searches: {data.terms.join(", ")}. Each search returns up to 20 businesses.</p>
            </>
          )}
          <ErrorLine msg={msg} />
          <button type="button" className={cx(btnPrimary, "w-full")}
                  disabled={busy || running || sources.length === 0 || (google && (chosen.length === 0 || max < 1))} onClick={start}>
            <SearchIcon className="h-5 w-5" />{running ? "Collecting…" : "Collect now"}
          </button>
        </div>
      )}
      {data.runs.length > 0 && (
        <div className="mt-5 space-y-2">
          <h3 className="text-sm font-semibold text-slate-900">Runs</h3>
          {data.runs.map((r) => (
            <div key={r.id} className="rounded-xl bg-slate-50 p-3 text-sm">
              <div className="flex items-center justify-between gap-2">
                <span className="font-medium text-slate-900">{formatDateTime(r.started_at)} · {r.started_by}</span>
                <span className={cx("rounded-full px-2.5 py-0.5 text-xs font-semibold capitalize",
                  r.status === "done" ? "bg-emerald-100 text-emerald-700" : r.status === "failed" ? "bg-rose-100 text-rose-700" : "bg-violet-100 text-violet-700")}>{r.status}</span>
              </div>
              <div className="mt-1 text-slate-600">
                {(r.sources ?? []).map((x) => (x === "osm" ? "OpenStreetMap" : "Google")).join(" + ")} · {r.searches} searches · {r.found} found · {r.websites_checked} websites · <b>{r.added} added</b> · {r.updated} filled in · {r.skipped} already there
              </div>
              {r.error && <div className="mt-1 text-rose-700">{r.error}</div>}
              {r.status === "running" && r.log.length > 0 && <div className="mt-1 text-xs text-slate-500">{r.log.at(-1)}</div>}
            </div>
          ))}
        </div>
      )}
    </Card>
  );
}

// ------------------------------------------------------------------ phone: Focus, quick add, goal

const STEP_LABEL: Record<"hot" | "demo" | "confirm" | "won", string> = { hot: "Hot / Referral", demo: "Demo", confirm: "Confirm", won: "Won" };
const STEPS4 = ["hot", "demo", "confirm", "won"] as const;
type AxiosLike = { response?: { status?: number; data?: { detail?: { lead?: S.Lead } } } };

function useIsWide(): boolean {
  const q = "(min-width: 1024px)";
  const [wide, setWide] = useState(() => window.matchMedia(q).matches);
  useEffect(() => {
    const m = window.matchMedia(q);
    const f = () => setWide(m.matches);
    m.addEventListener("change", f);
    return () => m.removeEventListener("change", f);
  }, []);
  return wide;
}

/** /sales: the full Today on a laptop, the one-lead Focus on a phone. */
function HomeView() {
  return useIsWide() ? <TodayView /> : <FocusView />;
}

function GoalBar({ goal }: { goal: S.Goal | null }) {
  if (!goal) return <div className="h-[104px] animate-pulse rounded-2xl bg-violet-100" />;
  const pct = Math.min(100, Math.round((goal.won / Math.max(1, goal.target)) * 100));
  return (
    <Link to="/sales/goal" className="block rounded-2xl bg-violet-600 p-4 text-white shadow-sm shadow-violet-600/30">
      <div className="flex items-baseline justify-between gap-3">
        <span className="text-2xl font-bold">{goal.won} / {goal.target} <span className="text-base font-medium opacity-90">customers</span></span>
        <span className="shrink-0 text-sm opacity-90">{goal.started ? `${goal.days_left} days left` : `starts ${formatDate(goal.start_date)}`}</span>
      </div>
      <div className="mt-3 h-2 rounded-full bg-white/25"><div className="h-2 rounded-full bg-white" style={{ width: `${pct}%` }} /></div>
    </Link>
  );
}

function StepStrip({ step }: { step: S.Step }) {
  const at = STEPS4.indexOf(step as (typeof STEPS4)[number]);
  return (
    <div className="grid grid-cols-4 gap-1.5">
      {STEPS4.map((s, i) => (
        <div key={s} className="min-w-0">
          <div className={cx("h-1.5 rounded-full", i < at ? "bg-emerald-500" : i === at ? "bg-violet-600" : "bg-slate-200")} />
          <div className={cx("mt-1 truncate text-[11px] font-semibold", i === at ? "text-violet-700" : i < at ? "text-emerald-700" : "text-slate-400")}>{STEP_LABEL[s]}</div>
        </div>
      ))}
    </div>
  );
}

function FocusView() {
  const [params, setParams] = useSearchParams();
  const { data, error, reload } = useLoad(S.getFocus);
  const goal = useLoad(S.getGoal);
  const [skipped, setSkipped] = useState<string[]>(() => { try { return JSON.parse(sessionStorage.getItem("sales-skip") || "[]"); } catch { return []; } });
  const [sheet, setSheet] = useState<"" | "demo" | "confirm" | "won" | "lost">("");
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  const [at, setAt] = useState(tomorrowAt(11));
  const [place, setPlace] = useState("");
  useEffect(() => { sessionStorage.setItem("sales-skip", JSON.stringify(skipped)); }, [skipped]);
  // swipe the card: left = next lead (same as Not now), right = back to the lead before. Never a stage change.
  const [dx, setDx] = useState(0);
  const [leaving, setLeaving] = useState<0 | 1 | -1>(0);
  const drag = useRef<{ x: number; y: number; on: boolean } | null>(null);
  const swiped = useRef(false);

  const ordered = useMemo(() => {
    if (!data) return [];
    const pin = params.get("lead");
    const fresh = data.leads.filter((l) => !skipped.includes(l.id));
    const later = skipped.map((id) => data.leads.find((l) => l.id === id)).filter(Boolean) as S.FocusLead[];
    const all = [...fresh, ...later];
    const p = all.find((l) => l.id === pin);
    return p ? [p, ...all.filter((l) => l !== p)] : all;
  }, [data, skipped, params]);

  if (error) return <ErrorLine msg={error} />;
  if (!data) return <Loading />;
  const lead = ordered[0];
  const close = () => { setSheet(""); setNote(""); };
  const clearPin = () => { if (params.get("lead")) setParams({}, { replace: true }); };
  const run = async (p: Promise<unknown>, msg: string) => {
    setBusy(true);
    try { await p; toast.success(msg); close(); clearPin(); reload(); goal.reload(); }
    catch (e) { toast.error(apiError(e, "Could not save.")); }
    setBusy(false);
  };
  const notNow = () => { clearPin(); setSkipped((s) => [...s.filter((x) => x !== lead.id), lead.id]); };
  const back = () => {
    const last = skipped[skipped.length - 1];
    if (!last) { toast("This is the first lead."); return; }
    setSkipped((s) => s.slice(0, -1));
    setParams({ lead: last }, { replace: true });
  };
  const swipe = {
    onPointerDown: (e: React.PointerEvent) => {
      if (e.pointerType === "mouse" && e.button !== 0) return;
      drag.current = { x: e.clientX, y: e.clientY, on: false };
      swiped.current = false;
    },
    onPointerMove: (e: React.PointerEvent<HTMLDivElement>) => {
      const d = drag.current;
      if (!d) return;
      const mx = e.clientX - d.x, my = e.clientY - d.y;
      if (!d.on) {
        if (Math.abs(mx) > 10 && Math.abs(mx) > Math.abs(my)) { d.on = true; swiped.current = true; e.currentTarget.setPointerCapture(e.pointerId); }
        else if (Math.abs(my) > 10) { drag.current = null; return; }     // scrolling the page
      }
      if (d.on) setDx(mx);
    },
    onPointerUp: () => {
      const d = drag.current;
      drag.current = null;
      if (!d?.on) return;
      if (Math.abs(dx) < 90) { setDx(0); return; }
      const dir = dx < 0 ? -1 : 1;
      if (dir === 1 && !skipped.length) { setDx(0); toast("This is the first lead."); return; }
      setLeaving(dir);
      setTimeout(() => { if (dir < 0) notNow(); else back(); setLeaving(0); setDx(0); }, 170);
    },
    onPointerCancel: () => { drag.current = null; setDx(0); },
    onClickCapture: (e: React.MouseEvent) => { if (swiped.current) { e.preventDefault(); e.stopPropagation(); swiped.current = false; } },
  };
  const cardStyle = {
    transform: `translateX(${leaving ? leaving * 480 : dx}px) rotate(${(leaving ? leaving * 480 : dx) / 28}deg)`,
    transition: drag.current?.on ? "none" : "transform 170ms ease-out",
    opacity: leaving ? 0 : 1 - Math.min(0.4, Math.abs(dx) / 600),
    touchAction: "pan-y" as const,
  };

  if (!lead) {
    return (
      <div className="space-y-4">
        <GetAppBanner />
        <GoalBar goal={goal.data} />
        <div className="rounded-2xl border border-dashed border-slate-200 p-6 text-center">
          <p className="font-semibold text-slate-900">Nothing in Focus</p>
          <p className="mt-1 text-sm text-slate-500">Add a referral, or mark a lead Hot - it comes here.</p>
          <Link to="/sales/add" className={cx(btnPrimary, "mt-4 w-full")}><PlusIcon className="h-5 w-5" />Add a lead</Link>
        </div>
      </div>
    );
  }
  const step = lead.step;
  const meta = [lead.jobs_total ? `${lead.jobs_total} jobs/month` : "", lead.erp, lead.area].filter(Boolean).join(" · ");
  const wa = waOf(lead.phone);
  return (
    <div className="space-y-4">
      <GetAppBanner />
      <GoalBar goal={goal.data} />
      <div key={lead.id} {...swipe} style={cardStyle}
           className="select-none rounded-3xl border border-slate-100 bg-white p-5 shadow-[0_2px_8px_rgba(15,23,42,0.06)] animate-[fadein_160ms_ease-out]">
        <div className="mb-4 flex items-center justify-between text-xs font-medium text-slate-400">
          <span>Lead 1 of {ordered.length}</span>
          <button type="button" className="font-semibold text-slate-500 hover:text-rose-600"
                  onClick={() => run(S.patchLead(lead.id, { focus: false }), "Taken out of Focus")}>Take out of Focus</button>
        </div>
        <StepStrip step={step} />
        <h1 className="mt-5 text-2xl font-bold leading-tight tracking-tight text-slate-900">{lead.company}</h1>
        {lead.contact_name && <p className="mt-1 text-[15px] text-slate-700">{lead.contact_name}{lead.contact_role ? ` (${lead.contact_role})` : ""}</p>}
        <div className="mt-2 flex flex-wrap items-center gap-1.5">
          {lead.referred_by && <span className="rounded-md bg-amber-50 px-2 py-0.5 text-xs font-semibold text-amber-700">Referred by {lead.referred_by}</span>}
          <TempBadge temp={lead.interest} />
        </div>
        {meta && <p className="mt-2 text-sm text-slate-500">{meta}</p>}
        {lead.demo && (
          <p className="mt-3 flex items-center gap-2 rounded-xl bg-violet-50 px-3 py-2 text-sm font-medium text-violet-800">
            <CalIcon className="h-4 w-4 shrink-0" />Demo {dayLabel(lead.demo.at)} {formatTime(lead.demo.at)}{lead.demo.place ? ` · ${lead.demo.place}` : ""}
          </p>
        )}
        <div className="mt-4 grid grid-cols-2 gap-2">
          {lead.phone ? <a href={`tel:${telOf(lead.phone)}`} className={cx(btnGood, "w-full")}><PhoneIcon className="h-5 w-5" />Call</a>
            : <span className={cx(btnSoft, "w-full opacity-50")}>No phone</span>}
          {wa ? <a href={wa} target="_blank" rel="noreferrer" className={cx(btnSoft, "w-full")}><WhatsAppIcon className="h-5 w-5" />WhatsApp</a>
            : <Link to={`/sales/lead/${lead.id}`} className={cx(btnSoft, "w-full")}>Details</Link>}
        </div>

        <div className="mt-5">
          {step === "hot" && (
            <button type="button" className={cx(btnPrimary, "min-h-14 w-full text-base")} onClick={() => { setPlace(lead.address || lead.area || ""); setSheet("demo"); }}>
              Book demo <ChevronRight className="h-5 w-5" />
            </button>
          )}
          {step === "demo" && (
            <button type="button" className={cx(btnPrimary, "min-h-14 w-full text-base")} onClick={() => setSheet("confirm")}>
              Owner said yes - Confirm <ChevronRight className="h-5 w-5" />
            </button>
          )}
          {step === "confirm" && (data.can_mark_won ? (
            <button type="button" className={cx(btnPrimary, "min-h-14 w-full bg-emerald-600 text-base hover:bg-emerald-700")} onClick={() => setSheet("won")}>
              <TrophyIcon className="h-5 w-5" />Mark Won
            </button>
          ) : (
            <p className="rounded-xl bg-emerald-50 px-4 py-3 text-center text-sm font-medium text-emerald-800">Owner said yes. Waiting for {data.won_by_names} to mark Won.</p>
          ))}
        </div>
        <div className="mt-3 grid grid-cols-3 gap-2 text-sm">
          <button type="button" onClick={notNow} className="min-h-11 rounded-xl font-semibold text-slate-600 hover:bg-slate-50">Not now</button>
          <Link to={`/sales/lead/${lead.id}`} className="grid min-h-11 place-items-center rounded-xl font-semibold text-slate-600 hover:bg-slate-50">Details</Link>
          <button type="button" onClick={() => setSheet("lost")} className="min-h-11 rounded-xl font-semibold text-rose-600 hover:bg-rose-50">Lost</button>
        </div>
      </div>
      {ordered.length > 1 && <p className="text-center text-xs text-slate-400">Swipe the card ← next lead · → back</p>}

      <Sheet open={sheet === "demo"} onClose={close} title="Book the demo">
        <div className="space-y-4">
          <p className="text-sm text-slate-500">With <b className="text-slate-800">{lead.company}</b></p>
          <Field label="Date and time"><input type="datetime-local" className={inputCls} value={at} onChange={(e) => setAt(e.target.value)} /></Field>
          <Field label="Where"><input className={inputCls} value={place} onChange={(e) => setPlace(e.target.value)} placeholder="Office address or Google Meet" /></Field>
          <Field label="Note (optional)"><input className={inputCls} value={note} onChange={(e) => setNote(e.target.value)} /></Field>
          <button type="button" className={cx(btnPrimary, "w-full")} disabled={busy || !at}
                  onClick={() => run(S.nextStep(lead.id, { action: "demo", at: toIso(at), place, note }), "Demo booked")}>Book demo</button>
        </div>
      </Sheet>
      <Sheet open={sheet === "confirm"} onClose={close} title="Did the owner say yes?">
        <div className="space-y-4">
          <Field label="What did they agree to? (optional)"><input className={inputCls} value={note} onChange={(e) => setNote(e.target.value)} placeholder="e.g. Air Import first, price OK" /></Field>
          <button type="button" className={cx(btnPrimary, "w-full")} disabled={busy}
                  onClick={() => run(S.nextStep(lead.id, { action: "confirm", note }), "Moved to Confirm")}>Yes - move to Confirm</button>
          <button type="button" className={cx(btnOutline, "w-full")} onClick={close}>Not yet</button>
        </div>
      </Sheet>
      <Sheet open={sheet === "won"} onClose={close} title="Mark Won">
        <div className="space-y-4">
          <p className="text-sm text-slate-500"><b className="text-slate-800">{lead.company}</b> signed. Everyone on the team gets told.</p>
          <Field label="Plan / start date (optional)"><input className={inputCls} value={note} onChange={(e) => setNote(e.target.value)} placeholder="e.g. starts 15 Dec, Air Import" /></Field>
          <button type="button" className={cx(btnPrimary, "w-full bg-emerald-600 hover:bg-emerald-700")} disabled={busy}
                  onClick={() => run(S.nextStep(lead.id, { action: "won", note }), "Won! One more customer")}><TrophyIcon className="h-5 w-5" />Won</button>
        </div>
      </Sheet>
      <Sheet open={sheet === "lost"} onClose={close} title="Why did we lose it?">
        <div className="grid grid-cols-2 gap-2">
          {LOST_REASONS.map((r) => <button key={r} type="button" className={btnOutline} disabled={busy}
                                           onClick={() => run(S.setStage(lead.id, { stage: "lost", lost_reason: r }), "Marked lost")}>{r}</button>)}
        </div>
      </Sheet>
    </div>
  );
}

/** The smallest add: company, owner, phone, referral / hot. Goes straight into Focus. */
function QuickAddView() {
  const { user } = useAuth();
  const nav = useNavigate();
  const me = user?.full_name || user?.email || "";
  const [company, setCompany] = useState("");
  const [owner, setOwner] = useState("");
  const [phone, setPhone] = useState("");
  const [referral, setReferral] = useState(true);
  const [hot, setHot] = useState(false);
  const [refBy, setRefBy] = useState(me);
  const [busy, setBusy] = useState(false);
  const [dup, setDup] = useState<S.Lead | null>(null);
  const save = async () => {
    setBusy(true); setDup(null);
    try {
      const l = await S.addLead({ company, phone, contact_name: owner, referred_by: referral ? refBy.trim() || me : "", interest: hot ? "hot" : "", focus: true });
      toast.success("Added to Focus");
      nav(`/sales/focus?lead=${l.id}`);
    } catch (e) {
      const d = (e as AxiosLike).response?.data?.detail;
      if (d && typeof d === "object" && d.lead) setDup(d.lead);
      else toast.error(apiError(e, "Could not add."));
    }
    setBusy(false);
  };
  const focusDup = async () => {
    if (!dup) return;
    try { await S.patchLead(dup.id, { focus: true }); nav(`/sales/focus?lead=${dup.id}`); } catch (e) { toast.error(apiError(e, "Could not save.")); }
  };
  return (
    <div className="mx-auto max-w-lg space-y-4">
      <PageTitle title="Add a lead" sub="Just enough to start. Details later on the web." />
      <Field label="Company"><input className={inputCls} value={company} onChange={(e) => setCompany(e.target.value)} placeholder="e.g. Bay Customs Brokers" autoFocus /></Field>
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        <Field label="Owner name"><input className={inputCls} value={owner} onChange={(e) => setOwner(e.target.value)} placeholder="e.g. Mr. Kumar" /></Field>
        <Field label="Phone"><input className={inputCls} inputMode="tel" value={phone} onChange={(e) => setPhone(e.target.value)} placeholder="98400 12345" /></Field>
      </div>
      <div className="grid grid-cols-2 gap-2">
        <button type="button" onClick={() => setReferral(!referral)} className={cx("min-h-12 rounded-xl text-[15px] font-semibold", referral ? "bg-amber-500 text-white" : "bg-slate-100 text-slate-700")}>{referral ? "✓ " : ""}Referral</button>
        <button type="button" onClick={() => setHot(!hot)} className={cx("min-h-12 rounded-xl text-[15px] font-semibold", hot ? "bg-rose-500 text-white" : "bg-slate-100 text-slate-700")}>{hot ? "✓ " : ""}Hot</button>
      </div>
      {referral && <Field label="Referred by"><input className={inputCls} value={refBy} onChange={(e) => setRefBy(e.target.value)} /></Field>}
      {dup && (
        <div className="rounded-xl bg-amber-50 p-3 text-sm text-amber-900">
          Already a lead: <b>{dup.company}</b>{dup.owner_name ? ` (${dup.owner_name})` : ""}.
          <div className="mt-2 grid grid-cols-2 gap-2">
            <button type="button" className={btnPrimary} onClick={focusDup}>Put it in Focus</button>
            <Link to={`/sales/lead/${dup.id}`} className={btnOutline}>Open it</Link>
          </div>
        </div>
      )}
      <button type="button" className={cx(btnPrimary, "w-full")} disabled={busy || !company.trim()} onClick={save}><PlusIcon className="h-5 w-5" />Add & focus</button>
      <Link to="/sales/new" className="block text-center text-sm font-semibold text-violet-700">Full form (address, email, Google Maps paste)</Link>
    </div>
  );
}

function GoalView() {
  const { data: goal, error, reload } = useLoad(S.getGoal);
  const [edit, setEdit] = useState(false);
  if (error) return <ErrorLine msg={error} />;
  if (!goal) return <Loading />;
  const tiles: { key: keyof S.Goal["steps"]; tint: string }[] = [
    { key: "hot", tint: "bg-amber-50 text-amber-800" }, { key: "demo", tint: "bg-violet-50 text-violet-800" },
    { key: "confirm", tint: "bg-sky-50 text-sky-800" }, { key: "won", tint: "bg-emerald-50 text-emerald-800" },
  ];
  return (
    <div className="mx-auto max-w-3xl space-y-4">
      <PageTitle title="Goal" sub={`${formatDate(goal.start_date)} – ${formatDate(goal.end_date)}`}
                 right={goal.can_edit ? <button type="button" className={cx(btnOutline, "min-h-10")} onClick={() => setEdit(true)}><PencilIcon className="h-4 w-4" />Change</button> : undefined} />
      <GoalBar goal={goal} />
      <div className="grid grid-cols-4 gap-2">
        {tiles.map((t, i) => (
          <div key={t.key} className={cx("relative rounded-2xl p-3 text-center", t.tint)}>
            <div className="text-2xl font-bold">{goal.steps[t.key]}</div>
            <div className="text-[11px] font-semibold leading-tight">{STEP_LABEL[t.key]}</div>
            {i < 3 && <ChevronRight className="absolute -right-2.5 top-1/2 z-10 h-4 w-4 -translate-y-1/2 text-slate-300" />}
          </div>
        ))}
      </div>
      <Card title="This week">
        <div className="flex items-baseline justify-between">
          <span className="text-slate-600">Demos done</span>
          <span className="text-lg font-bold text-slate-900">{goal.demos_this_week} <span className="text-sm font-medium text-slate-500">/ {goal.demos_week_target}</span></span>
        </div>
        <div className="mt-2 h-2 rounded-full bg-slate-100"><div className="h-2 rounded-full bg-violet-600" style={{ width: `${Math.min(100, (goal.demos_this_week / Math.max(1, goal.demos_week_target)) * 100)}%` }} /></div>
        <p className="mt-2 text-xs text-slate-500">About 2 demos for every customer won.</p>
      </Card>
      <Card title="Referrals">
        {goal.referrers.length === 0 ? <p className="text-sm text-slate-500">No referrals yet.</p> : (
          <div className="divide-y divide-slate-100">
            {goal.referrers.map((r) => (
              <div key={r.name} className="flex items-center justify-between py-2.5 text-[15px]">
                <span className="font-medium text-slate-800">{r.name}</span>
                <span className="text-slate-600">{r.referred} referred · <b className="text-emerald-700">{r.won} won</b></span>
              </div>
            ))}
          </div>
        )}
      </Card>
      <p className="text-center text-xs text-slate-400">Marks Won: {goal.won_by_names}</p>
      {goal.can_edit && (
        <Sheet open={edit} onClose={() => setEdit(false)} title="Change the goal">
          {edit && <GoalForm goal={goal} onSaved={() => { setEdit(false); reload(); }} />}
        </Sheet>
      )}
    </div>
  );
}

function GoalForm({ goal, onSaved }: { goal: S.Goal; onSaved: () => void }) {
  const team = useLoad(S.getTeam);
  const [target, setTarget] = useState(String(goal.target));
  const [start, setStart] = useState(goal.start_date);
  const [end, setEnd] = useState(goal.end_date);
  const [wonBy, setWonBy] = useState<string[]>(goal.won_by);
  const [busy, setBusy] = useState(false);
  const save = async () => {
    setBusy(true);
    try { await S.saveGoal({ target: Number(target), start_date: start, end_date: end, won_by: wonBy }); toast.success("Goal saved"); onSaved(); }
    catch (e) { toast.error(apiError(e, "Could not save.")); }
    setBusy(false);
  };
  return (
    <div className="space-y-4">
      <Field label="Customers to win"><input className={inputCls} inputMode="numeric" value={target} onChange={(e) => setTarget(e.target.value.replace(/\D/g, ""))} /></Field>
      <div className="grid grid-cols-2 gap-3">
        <Field label="From"><input type="date" className={inputCls} value={start} onChange={(e) => setStart(e.target.value)} /></Field>
        <Field label="To"><input type="date" className={inputCls} value={end} onChange={(e) => setEnd(e.target.value)} /></Field>
      </div>
      <div>
        <span className={labelCls}>Who can mark Won</span>
        <div className="flex flex-wrap gap-2">
          {(team.data ?? []).map((m) => (
            <Chip key={m.id} active={wonBy.includes(m.id)} onClick={() => setWonBy(wonBy.includes(m.id) ? wonBy.filter((x) => x !== m.id) : [...wonBy, m.id])}>{m.name}</Chip>
          ))}
        </div>
        <p className="mt-1.5 text-xs text-slate-500">Nobody picked = the Super Admin.</p>
      </div>
      <button type="button" className={cx(btnPrimary, "w-full")} disabled={busy || !target || !start || !end} onClick={save}>Save</button>
    </div>
  );
}

// ------------------------------------------------------------------ phone app & notifications

const openAppSheet = () => window.dispatchEvent(new Event("sales:app-sheet"));

/** Top of Focus / Today on a phone: "Put the app on your phone" until installed, then
 * "Turn on notifications" until this phone gets them. Hidden once done (or dismissed). */
function GetAppBanner() {
  const installed = Pwa.isInstalled();
  const [hidden, setHidden] = useState(() => localStorage.getItem(installed ? "sales-notify-banner" : "sales-app-banner") === "no");
  const [needsNotify, setNeedsNotify] = useState(false);
  useEffect(() => {
    if (!installed || !Pwa.pushSupported()) return;
    let live = true;
    (async () => {
      const sub = await Pwa.currentSub().catch(() => null);
      const st = await S.getPush(sub?.endpoint ?? "").catch(() => null);
      if (live) setNeedsNotify(!!st?.configured && !(sub && st.this_phone));
    })();
    return () => { live = false; };
  }, [installed]);
  if (hidden || (installed && !needsNotify)) return null;
  const title = installed ? "Turn on notifications" : "Put Axiora Sales on your phone";
  const sub = installed ? "Demos, call-backs and wins - with a number on the app icon." : "Opens like an app, reminds you of calls and meetings.";
  return (
    <div className="mb-4 flex items-center gap-3 rounded-2xl bg-violet-50 p-3 lg:hidden">
      <span className="grid h-10 w-10 shrink-0 place-items-center rounded-xl bg-violet-600 text-white"><BellIcon className="h-5 w-5" /></span>
      <button type="button" onClick={openAppSheet} className="min-w-0 flex-1 text-left">
        <span className="block text-sm font-semibold text-slate-900">{title}</span>
        <span className="block text-xs text-slate-600">{sub}</span>
      </button>
      <button type="button" aria-label="Hide" onClick={() => { localStorage.setItem(installed ? "sales-notify-banner" : "sales-app-banner", "no"); setHidden(true); }}
              className="grid h-9 w-9 shrink-0 place-items-center rounded-full text-slate-400 hover:bg-violet-100"><XIcon className="h-4 w-4" /></button>
    </div>
  );
}

function AppSheetBody() {
  const [, force] = useState(0);
  const [status, setStatus] = useState<S.PushStatus | null>(null);
  const [on, setOn] = useState(false);
  const [busy, setBusy] = useState(false);
  const installed = Pwa.isInstalled();
  const ios = Pwa.isIos();

  const refresh = useCallback(async () => {
    const sub = await Pwa.currentSub().catch(() => null);
    const st = await S.getPush(sub?.endpoint ?? "").catch(() => null);
    setStatus(st);
    setOn(!!sub && !!st?.this_phone);
  }, []);
  useEffect(() => { refresh(); return Pwa.onPwaChange(() => force((n) => n + 1)); }, [refresh]);

  const run = async (f: () => Promise<void>, ok: string) => {
    setBusy(true);
    try { await f(); toast.success(ok); } catch (e) { toast.error(e instanceof Error && !("response" in e) ? e.message : apiError(e, "Something went wrong.")); }
    setBusy(false);
    refresh();
  };

  return (
    <div className="space-y-5">
      <section>
        <h3 className="mb-2 font-semibold text-slate-900">The app</h3>
        {installed ? (
          <p className="flex items-center gap-2 text-sm text-emerald-700"><CheckIcon className="h-5 w-5" />Installed - you are using the app.</p>
        ) : Pwa.canInstall() ? (
          <button type="button" className={cx(btnPrimary, "w-full")} disabled={busy}
                  onClick={() => run(async () => { if (!(await Pwa.install())) throw new Error("Not installed."); }, "Installed. Open Axiora Sales from your home screen.")}>
            Install the app
          </button>
        ) : ios ? (
          <ol className="list-decimal space-y-1 pl-5 text-sm text-slate-700">
            <li>Open this page in <b>Safari</b>.</li>
            <li>Tap the <b>Share</b> button (square with an arrow).</li>
            <li>Tap <b>Add to Home Screen</b>, then <b>Add</b>.</li>
            <li>Open <b>Axiora Sales</b> from the home screen and turn on notifications there.</li>
          </ol>
        ) : (
          <p className="text-sm text-slate-700">Open the browser menu (⋮) and tap <b>Install app</b> or <b>Add to Home screen</b>.</p>
        )}
      </section>

      <section>
        <h3 className="mb-1 font-semibold text-slate-900">Notifications</h3>
        <p className="mb-3 text-sm text-slate-500">Morning summary at 9:00, 30 minutes before your meetings, when a call-back is due, and when someone books a meeting or gives a lead to you.</p>
        {status && !status.configured ? (
          <p className="rounded-xl bg-amber-50 p-3 text-sm text-amber-800">Not set up on the server yet - ask the admin.</p>
        ) : ios && !installed ? (
          <p className="rounded-xl bg-slate-50 p-3 text-sm text-slate-600">On iPhone, notifications work inside the installed app. Add it to the Home Screen first (above).</p>
        ) : !Pwa.pushSupported() ? (
          <p className="rounded-xl bg-slate-50 p-3 text-sm text-slate-600">This browser cannot show notifications. Use Chrome on Android or the installed app on iPhone.</p>
        ) : on ? (
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
            <button type="button" className={btnPrimary} disabled={busy} onClick={() => run(Pwa.sendTest, "Sent. Tap it - it should open Meetings.")}>Send a test</button>
            <button type="button" className={btnOutline} disabled={busy} onClick={() => run(Pwa.turnOff, "Notifications off on this phone.")}>Turn off</button>
          </div>
        ) : (
          <button type="button" className={cx(btnPrimary, "w-full")} disabled={busy || !status}
                  onClick={() => run(() => Pwa.turnOn(status!.public_key), "Notifications on. Send a test to check.")}>
            <BellIcon className="h-5 w-5" />Turn on notifications
          </button>
        )}
        {status && status.phones > 0 && <p className="mt-2 text-xs text-slate-400">On for {status.phones} device{status.phones === 1 ? "" : "s"} of yours.</p>}
      </section>
    </div>
  );
}

// ------------------------------------------------------------------ shell

const NAV: { to: string; label: string; icon: (p: { className?: string }) => ReactNode }[] = [
  { to: "/sales", label: "Today", icon: HomeIcon },
  { to: "/sales/focus", label: "Focus", icon: StarIcon },
  { to: "/sales/goal", label: "Goal", icon: TargetIcon },
  { to: "/sales/leads", label: "Leads", icon: ListIcon },
  { to: "/sales/new", label: "Add", icon: PlusIcon },
  { to: "/sales/meetings", label: "Meetings", icon: CalIcon },
  { to: "/sales/analysis", label: "Analysis", icon: ChartIcon },
  { to: "/sales/pipeline", label: "Pipeline", icon: BoardIcon },
  { to: "/sales/import", label: "Import", icon: UploadIcon },
];
/** The phone is for closing: Focus, a quick add, the goal. Everything else is in the menu. */
const PHONE_NAV = [
  { to: "/sales", label: "Focus", icon: StarIcon },
  { to: "/sales/add", label: "Add", icon: PlusIcon },
  { to: "/sales/goal", label: "Goal", icon: TargetIcon },
];

export function SalesPortal() {
  const { user, logout } = useAuth();
  const nav = useNavigate();
  const [menu, setMenu] = useState(false);
  const [appSheet, setAppSheet] = useState(false);
  const name = user?.full_name || user?.email || "";
  useEffect(() => {
    Pwa.setupSalesPwa();
    const open = () => setAppSheet(true);
    window.addEventListener("sales:app-sheet", open);
    Pwa.markSeen();
    const seen = () => { if (document.visibilityState === "visible") Pwa.markSeen(); };
    document.addEventListener("visibilitychange", seen);
    return () => { window.removeEventListener("sales:app-sheet", open); document.removeEventListener("visibilitychange", seen); };
  }, []);
  const signOut = async () => { await logout(); nav("/login"); };
  // Design system: the Sales portal colour (set by the SaaS Admin) on the desktop menu and avatar.
  const colour = usePortalThemes().sales ?? PORTAL_DEFAULT.sales;
  return (
    <div className="min-h-dvh overflow-x-hidden bg-white text-slate-900 lg:bg-slate-50">
      {/* phone / tablet header */}
      <header className="sticky top-0 z-30 flex items-center justify-between border-b border-slate-100 bg-white/95 px-4 py-3 backdrop-blur lg:hidden">
        <Link to="/sales" className="flex items-center gap-2"><BrandLogo size={34} /><span className="rounded-full px-2 py-0.5 text-xs font-semibold text-white" style={{ background: colour }}>Sales</span></Link>
        <div className="flex items-center gap-1">
        <button type="button" onClick={() => setAppSheet(true)} aria-label="App and notifications"
                className="grid h-10 w-10 place-items-center rounded-full text-slate-600 hover:bg-slate-100"><BellIcon className="h-5 w-5" /></button>
        <button type="button" onClick={() => setMenu(true)} aria-label="Menu"
                className="grid h-10 w-10 place-items-center rounded-full text-sm font-bold uppercase text-white" style={{ background: colour }}>{name.slice(0, 1) || "?"}</button>
        </div>
      </header>

      {/* desktop side menu */}
      <aside className="fixed inset-y-0 left-0 z-30 hidden w-64 flex-col px-3 py-5 text-white lg:flex"
        style={{ background: `linear-gradient(180deg, ${shade(colour, 0.08)} 0%, ${colour} 45%, ${shade(colour, -0.25)} 100%)` }}>
        <Link to="/sales" className="mb-6 block px-2">
          <BrandLogo dark size={38} />
          <span className="mt-3 inline-flex rounded-full bg-white/15 px-3 py-1 text-xs font-semibold text-white ring-1 ring-white/20">Sales</span>
        </Link>
        <nav className="space-y-1">
          {NAV.map((n) => (
            <NavLink key={n.to} to={n.to} end={n.to === "/sales"}
                     className={({ isActive }) => sideLink(isActive)}>
              <n.icon className="h-5 w-5" />{n.label}
            </NavLink>
          ))}
        </nav>
        <div className="mt-auto border-t border-white/15 pt-4">
          <button type="button" onClick={() => setAppSheet(true)} className={sideLink(false)}><BellIcon className="h-5 w-5" />App &amp; notifications</button>
          {user?.role === "super_admin" && <Link to="/super-admin" className={sideLink(false)}><BriefIcon className="h-5 w-5" />Super Admin</Link>}
          <div className="flex items-center gap-3 px-3 py-2">
            <span className="grid h-9 w-9 shrink-0 place-items-center rounded-full text-sm font-bold uppercase text-white ring-2 ring-white/40" style={{ background: shade(colour, 0.3) }}>{name.slice(0, 1)}</span>
            <span className="min-w-0 flex-1 truncate text-sm font-medium text-white">{name}</span>
            <button type="button" onClick={signOut} className="grid h-9 w-9 place-items-center rounded-full text-white/80 hover:bg-white/10" aria-label="Sign out"><LogoutIcon className="h-5 w-5" /></button>
          </div>
        </div>
      </aside>

      <main className="mx-auto w-full max-w-6xl px-4 pb-[calc(6rem+env(safe-area-inset-bottom))] pt-5 lg:pb-10 lg:pl-72 lg:pr-8 lg:pt-8 xl:max-w-7xl">
        <Routes>
          <Route index element={<HomeView />} />
          <Route path="today" element={<TodayView />} />
          <Route path="focus" element={<FocusView />} />
          <Route path="add" element={<QuickAddView />} />
          <Route path="goal" element={<GoalView />} />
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

      {/* phone / tablet bottom bar */}
      <nav className="fixed inset-x-0 bottom-0 z-30 border-t border-slate-200 bg-white pb-[env(safe-area-inset-bottom)] lg:hidden">
        <div className="mx-auto grid h-[4.5rem] max-w-md grid-cols-3">
          {PHONE_NAV.map((n) => n.to === "/sales/add" ? (
            <NavLink key={n.to} to={n.to} className="flex select-none flex-col items-center justify-center text-[11px] font-semibold text-slate-500 transition active:scale-95 [-webkit-tap-highlight-color:transparent]">
              <span className="grid h-12 w-12 -translate-y-2 place-items-center rounded-full bg-violet-600 text-white shadow-lg shadow-violet-600/30"><PlusIcon className="h-6 w-6" /></span>
              <span className="-mt-1.5">Add</span>
            </NavLink>
          ) : (
            <NavLink key={n.to} to={n.to} end={n.to === "/sales"}
                     className={({ isActive }) => cx("flex select-none flex-col items-center justify-center gap-0.5 text-[11px] font-semibold transition active:scale-95 [-webkit-tap-highlight-color:transparent]",
                       isActive ? "text-violet-700" : "text-slate-500")}>
              {({ isActive }) => (<>
                <span className={cx("grid h-8 w-14 place-items-center rounded-full transition-colors duration-200", isActive && "bg-violet-100")}><n.icon className="h-6 w-6" /></span>
                {n.label}
              </>)}
            </NavLink>
          ))}
        </div>
      </nav>

      <Sheet open={menu} onClose={() => setMenu(false)} title={name}>
        <div className="space-y-1" onClick={() => setMenu(false)}>
          <p className="px-3 pb-1 text-xs font-semibold uppercase tracking-wide text-slate-400">Full portal</p>
          <MenuLink to="/sales/today" icon={<HomeIcon />}>Today (calls and follow-ups)</MenuLink>
          <MenuLink to="/sales/leads" icon={<ListIcon />}>All leads</MenuLink>
          <MenuLink to="/sales/meetings" icon={<CalIcon />}>Meetings</MenuLink>
          <MenuLink to="/sales/analysis" icon={<ChartIcon />}>Analysis</MenuLink>
          <MenuLink to="/sales/pipeline" icon={<BoardIcon />}>Pipeline board</MenuLink>
          <MenuLink to="/sales/import" icon={<UploadIcon />}>Import a list</MenuLink>
          <button type="button" onClick={() => setAppSheet(true)} className="flex w-full items-center gap-3 rounded-xl px-3 py-3.5 text-left text-[15px] font-medium text-slate-800 hover:bg-slate-50"><span className="text-slate-500"><BellIcon /></span>App &amp; notifications</button>
          {user?.role === "super_admin" && <MenuLink to="/super-admin" icon={<BriefIcon />}>Super Admin</MenuLink>}
          <button type="button" onClick={signOut} className="flex w-full items-center gap-3 rounded-xl px-3 py-3.5 text-left text-[15px] font-medium text-rose-600 hover:bg-rose-50"><LogoutIcon />Sign out</button>
        </div>
      </Sheet>
      <Toaster position="top-center" richColors closeButton offset={16} mobileOffset={{ top: "calc(env(safe-area-inset-top) + 12px)" }}
               toastOptions={{ className: "rounded-2xl text-[15px]" }} />
      <Sheet open={appSheet} onClose={() => setAppSheet(false)} title="App & notifications">
        {appSheet && <AppSheetBody />}
      </Sheet>
    </div>
  );
}
function MenuLink({ to, icon, children }: { to: string; icon: ReactNode; children: ReactNode }) {
  return <Link to={to} className="flex items-center gap-3 rounded-xl px-3 py-3.5 text-[15px] font-medium text-slate-800 hover:bg-slate-50"><span className="text-slate-500">{icon}</span>{children}</Link>;
}

export default SalesPortal;
