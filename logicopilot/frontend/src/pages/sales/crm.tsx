/** Shared pieces of the Sales CRM (pages/sales/*): labels, IST dates, loading, the signed-in
 * person's level and the team, and small form parts built on components/ui. */
import { createContext, useCallback, useContext, useEffect, useState, type ReactNode, type TextareaHTMLAttributes } from "react";
import { Link, useLocation } from "react-router-dom";
import { Mail, MessageCircle, MoreHorizontal, Phone, Users, type LucideIcon } from "lucide-react";
import { apiError } from "../../api/onboardingTemplate";
import * as S from "../../api/sales";
import { Card } from "../../components/ui/Card";
import { SectionHeading } from "../../components/ui/SectionHeading";
import { Pill, type Tone } from "../../components/ui/StatusBadge";

export { apiError };

// ------------------------------------------------------------------ labels

export const STAGE_LABEL: Record<S.Stage, string> = {
  new: "New", trying: "Trying", discussion: "Discussion", demo_scheduled: "Demo Scheduled", decision_pending: "Decision Pending",
  on_hold: "On Hold", implementation_pending: "Implementation Pending", won: "Won", lost: "Lost",
};
const STAGE_TONE: Record<S.Stage, Tone> = {
  new: "slate", trying: "amber", discussion: "brand", demo_scheduled: "violet", decision_pending: "amber", on_hold: "slate", implementation_pending: "accent",
  won: "emerald", lost: "rose",
};
export const SOURCE_LABEL: Record<string, string> = {
  reference: "Reference", website: "Website", whatsapp: "WhatsApp", linkedin: "LinkedIn", cold_call: "Cold call", event: "Event",
  other: "Other", agent: "Collected (maps)", import: "Imported list",
};
export const BUSINESS_LABEL: Record<string, string> = {
  cha: "CHA", customs_broker: "Customs Broker", freight_forwarder: "Freight Forwarder", logistics: "Logistics",
};
export const KIND_LABEL: Record<string, string> = {
  call: "Call", whatsapp: "WhatsApp", email: "Email", meeting: "Meeting", note: "Note", stage: "Status", demo: "Demo",
  followup: "Follow-up", proposal: "Commercials", added: "Added", edit: "Edited", assign: "Assigned", customer: "Customer",
  website: "Website", meeting_old: "Meeting",
};
export const KIND_ICON: Record<string, LucideIcon> = { call: Phone, whatsapp: MessageCircle, email: Mail, meeting: Users };
export const OUTCOME_LABEL: Record<string, string> = {
  very_interested: "Very interested", interested: "Interested", another_demo: "Requires another demo",
  technical_discussion: "Technical discussion required", not_interested: "Not interested", no_show: "No show",
};
export const LOST_LABEL: Record<string, string> = {
  pricing: "Pricing", existing_solution: "Existing solution", no_budget: "No budget", not_interested: "Not interested",
  requirements_not_met: "Product requirements not met", no_response: "No response", other: "Other",
};
export const ONBOARDING_LABEL: Record<string, string> = { not_started: "Not started", in_progress: "In progress", live: "Live" };
export const LEVEL_LABEL: Record<S.Level, string> = { admin: "Admin", manager: "Sales Manager", executive: "Sales Executive" };
export const PLAN_LABEL: Record<string, string> = { annual: "Annual", half_yearly: "Half-yearly", monthly: "Monthly" };

/** Each stage's own wash (design tokens). */
export const STAGE_WASH: Record<S.Stage, string> = {
  new: "bg-brand-100 text-brand-900", trying: "bg-orange-100 text-orange-900", discussion: "bg-brand-50 text-brand-900", demo_scheduled: "bg-cyan-100 text-cyan-900",
  decision_pending: "bg-amber-100 text-amber-900", on_hold: "bg-slate-200 text-slate-800",
  implementation_pending: "bg-accent-100 text-accent-900", won: "bg-emerald-100 text-emerald-900", lost: "bg-rose-100 text-rose-900",
};

export function StagePill({ stage }: { stage: S.Stage }) {
  return <Pill tone={STAGE_TONE[stage] ?? "slate"}>{STAGE_LABEL[stage] ?? stage}</Pill>;
}

// ------------------------------------------------------------------ IST dates (brief: every date and time in IST)

const TZ = "Asia/Kolkata";
const D = new Intl.DateTimeFormat("en-GB", { timeZone: TZ, day: "2-digit", month: "short", year: "numeric" });
const DS = new Intl.DateTimeFormat("en-GB", { timeZone: TZ, day: "2-digit", month: "short" });
const T = new Intl.DateTimeFormat("en-US", { timeZone: TZ, hour: "2-digit", minute: "2-digit", hour12: true });
const PARTS = new Intl.DateTimeFormat("en-CA", { timeZone: TZ, year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23" });

const ok = (v: string | null | undefined) => (v ? new Date(v) : null);
export const istDate = (v: string | null | undefined) => { const d = ok(v); return d ? D.format(d) : ""; };
export const istDateTime = (v: string | null | undefined) => { const d = ok(v); return d ? `${DS.format(d)}, ${T.format(d)}` : ""; };
/** "2026-12-11" for a plain date (no time). */
export const plainDate = (v: string | null | undefined) => (v ? D.format(new Date(`${v}T12:00:00+05:30`)) : "");

function istParts(d: Date) {
  const p = Object.fromEntries(PARTS.formatToParts(d).map((x) => [x.type, x.value]));
  return { y: p.year, m: p.month, d: p.day, h: p.hour, min: p.minute };
}
/** Value for <input type="datetime-local">, in IST, `days` ahead at `hour` (or now). */
export function istInput(days = 0, hour?: number): string {
  const base = new Date(Date.now() + days * 86400000);
  const p = istParts(base);
  return `${p.y}-${p.m}-${p.d}T${hour === undefined ? `${p.h}:${p.min}` : `${String(hour).padStart(2, "0")}:00`}`;
}
/** An IST datetime-local value -> ISO with the +05:30 offset (whatever the browser's own zone). */
export const istToIso = (local: string) => (local ? `${local}:00+05:30` : "");
/** ISO -> IST datetime-local value. */
export const isoToIstInput = (iso: string) => { const p = istParts(new Date(iso)); return `${p.y}-${p.m}-${p.d}T${p.h}:${p.min}`; };
export const todayIst = () => { const p = istParts(new Date()); return `${p.y}-${p.m}-${p.d}`; };
export const isOverdue = (iso: string | null | undefined) => !!iso && new Date(iso).getTime() < Date.now() - 60000;

// ------------------------------------------------------------------ money, phone links

const INR = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 0 });
export const rupees = (n: number | null | undefined) => `₹${INR.format(Math.round(n ?? 0))}`;
/** The numbers in a phone field: some leads hold two people's, "98400 00001 / 98400 00002". */
export const numbersOf = (phone: string) => phone.split(/[/,;|&\n]+/).map((n) => n.trim()).filter((n) => n.replace(/\D/g, "").length >= 10);
/** The same number, however it is written. */
export const phoneKey = (phone: string) => phone.replace(/\D/g, "").slice(-10);
export const telOf = (phone: string) => `tel:${(numbersOf(phone)[0] ?? phone).replace(/[^\d+]/g, "")}`;
export const waOf = (phone: string) => { const d = phone.replace(/\D/g, "").slice(-10); return d.length === 10 ? `https://wa.me/91${d}` : ""; };

// ------------------------------------------------------------------ loading

export function useLoad<T>(fn: () => Promise<T>, deps: unknown[] = []) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const reload = useCallback(() => {
    setLoading(true);
    fn().then((x) => { setData(x); setError(null); }).catch((e) => setError(apiError(e, "Could not load."))).finally(() => setLoading(false));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
  useEffect(() => { reload(); }, [reload]);
  return { data, error, loading, reload, setData };
}

// ------------------------------------------------------------------ who am I, the team

interface SalesCtx { me: S.Me | null; team: S.Member[]; reloadTeam: () => void; reloadMe: () => void; erps: S.SalesErp[]; reloadErps: () => void; jobs: Record<string, number>; reloadJobs: () => void }
const Ctx = createContext<SalesCtx>({ me: null, team: [], reloadTeam: () => {}, reloadMe: () => {}, erps: [], reloadErps: () => {}, jobs: {}, reloadJobs: () => {} });

export function SalesProvider({ children }: { children: ReactNode }) {
  const [me, setMe] = useState<S.Me | null>(null);
  const [team, setTeam] = useState<S.Member[]>([]);
  const [erps, setErps] = useState<S.SalesErp[]>([]);
  const reloadTeam = useCallback(() => { S.getTeam().then(setTeam).catch(() => {}); }, []);
  const reloadErps = useCallback(() => { S.listErps().then(setErps).catch(() => {}); }, []);
  const [jobs, setJobs] = useState<Record<string, number>>({});
  const reloadJobs = useCallback(() => { S.jobsOfLeads().then(setJobs).catch(() => {}); }, []);
  const { pathname } = useLocation();
  useEffect(reloadJobs, [pathname, reloadJobs]);
  const reloadMe = useCallback(() => { S.getMe().then(setMe).catch(() => {}); }, []);
  useEffect(() => { reloadMe(); reloadTeam(); reloadErps(); }, [reloadMe, reloadTeam, reloadErps]);
  return <Ctx.Provider value={{ me, team, reloadTeam, reloadMe, erps, reloadErps, jobs, reloadJobs }}>{children}</Ctx.Provider>;
}
export const useSales = () => useContext(Ctx);

/** The jobs a month, small and bright beside a company's name: who is big enough to come first. */
export function JobsBadge({ id }: { id?: string | null }) {
  const n = useSales().jobs[id ?? ""];
  return n ? <span title={`${n.toLocaleString("en-IN")} jobs a month`} className="inline-flex shrink-0 items-center whitespace-nowrap rounded-full bg-accent-500 px-2 py-0.5 align-middle text-xs font-bold leading-4 tabular-nums text-ink">{n.toLocaleString("en-IN")} jobs</span> : null;
}
/** The ERP they use, small and bright under a company's name (Outreach). */
export function ErpBadge({ erp }: { erp?: string }) {
  return erp?.trim()
    ? <span className="inline-flex max-w-full items-center rounded-full bg-cyan-700 px-2 py-0.5 text-xs font-bold leading-4 text-white"><span className="truncate">ERP: {erp}</span></span>
    : <span className="text-xs text-slate-500">ERP not known</span>;
}
/** A company's name with its jobs badge; the badge goes to the next line when a long name needs the room. */
export function Company({ id, name, className = "" }: { id?: string | null; name?: string; className?: string }) {
  return <span className="flex min-w-0 flex-wrap items-center gap-x-1.5 gap-y-0.5"><span className={`max-w-full truncate ${className}`}>{name}</span><JobsBadge id={id} /></span>;
}

// ------------------------------------------------------------------ ERP fit (2026-12-21)

export const FIT_LABEL: Record<S.ErpFit, string> = { ready: "Ready", coming: "Coming", other: "Other", unknown: "Unknown" };
const FIT_TONE: Record<S.ErpFit, Tone> = { ready: "emerald", coming: "amber", other: "slate", unknown: "slate" };

/** A lead's ERP, coloured by its ERP fit (green Ready, amber Coming, grey Other / not known). */
export function ErpPill({ erp, fit }: { erp: string; fit: S.ErpFit }) {
  if (!erp) return <span className="text-slate-400">Not known</span>;
  return <Pill tone={FIT_TONE[fit] ?? "slate"}>{erp}</Pill>;
}

const OTHER = "__other";
/** The ERP picker: one of the ERP list (admin keeps it in Sales > ERP list), "Not known", or Other with a typed name.
 *  The value stays text - the server files it under the list by name or alias. */
export function ErpPicker({ value, onChange, label = "Current ERP" }: { value: string; onChange: (v: string) => void; label?: string }) {
  const { erps } = useSales();
  const listed = erps.find((e) => e.name.toLowerCase() === value.trim().toLowerCase());
  const [typing, setTyping] = useState(!!value.trim() && !listed);
  useEffect(() => { if (value.trim() && erps.length && !listed) setTyping(true); }, [value, erps.length, listed]);
  const sel = typing ? OTHER : listed?.name ?? "";
  return (
    <div className="flex flex-col gap-1.5">
      <label className="text-sm font-medium text-slate-700">{label}</label>
      <select className={field} value={sel} aria-label={label}
        onChange={(e) => { const v = e.target.value; if (v === OTHER) { setTyping(true); onChange(""); } else { setTyping(false); onChange(v); } }}>
        <option value="">Not known</option>
        {erps.map((e) => <option key={e.id} value={e.name}>{e.name} - {FIT_LABEL[e.fit]}</option>)}
        <option value={OTHER}>Other (type it)</option>
      </select>
      {typing && <input className={field} value={value} onChange={(e) => onChange(e.target.value)} placeholder="The ERP's name" aria-label="Other ERP" />}
    </div>
  );
}

// ------------------------------------------------------------------ small form parts

const field = "w-full rounded-lg border border-slate-200 bg-white px-3.5 py-2.5 text-sm text-slate-900 outline-none placeholder:text-slate-400 focus:border-brand-500 focus:ring-2 focus:ring-brand-500/30";

export function TextArea({ label, ...rest }: { label: string } & TextareaHTMLAttributes<HTMLTextAreaElement>) {
  return (
    <label className="flex flex-col gap-1.5">
      <span className="text-sm font-medium text-slate-700">{label}</span>
      <textarea rows={3} {...rest} className={`${field} ${rest.className ?? ""}`} />
    </label>
  );
}

/** Tick boxes for the shipment types. */
export function StreamPicker({ value, onChange, label = "Shipment types" }: { value: string[]; onChange: (v: string[]) => void; label?: string }) {
  return (
    <fieldset className="flex flex-col gap-1.5">
      <legend className="mb-1.5 text-sm font-medium text-slate-700">{label}</legend>
      <div className="flex flex-wrap gap-2">
        {S.STREAMS.map((s) => {
          const on = value.includes(s);
          return (
            <label key={s} className={`inline-flex cursor-pointer items-center gap-2 rounded-lg border px-3 py-2 text-sm ${on ? "border-brand-300 bg-brand-50 font-medium text-brand-700" : "border-slate-200 bg-white text-slate-700"}`}>
              <input type="checkbox" className="h-4 w-4 accent-brand-600" checked={on}
                     onChange={() => onChange(on ? value.filter((x) => x !== s) : [...value, s])} />
              {s}
            </label>
          );
        })}
      </div>
    </fieldset>
  );
}

export function ErrorText({ msg }: { msg: string | null | undefined }) {
  return msg ? <p className="rounded-lg bg-rose-50 px-3.5 py-2.5 text-sm text-rose-700">{msg}</p> : null;
}

/** The coloured line on top of a card. The same meaning on every Sales page: red late, orange Trying / setup, blue-green demo. */
const EDGE = { brand: "border-t-brand-600", cyan: "border-t-cyan-600", rose: "border-t-rose-500", accent: "border-t-accent-600", emerald: "border-t-emerald-600", amber: "border-t-amber-500" };
export type Edge = keyof typeof EDGE;
export const edgeOf = (e: Edge) => `rounded-t-none border-t-4 ${EDGE[e]}`;

/** A list on a phone in place of a wide table (the table is for md and up). */
export function PhoneList<T>({ rows, keyFor, to, title, sub, right, action, empty }: {
  rows: T[]; keyFor: (r: T) => string; to: (r: T) => string; title: (r: T) => ReactNode; sub: (r: T) => ReactNode;
  right?: (r: T) => ReactNode; action?: (r: T) => ReactNode; empty: string;
}) {
  if (rows.length === 0) return <p className="py-2 text-sm text-slate-500 md:hidden">{empty}</p>;
  return (
    <ul className="-mx-2 divide-y divide-slate-100 md:hidden">
      {rows.map((r) => (
        <li key={keyFor(r)} className="px-2 py-2.5">
          <Link to={to(r)} className="flex min-h-11 items-center justify-between gap-3">
            <span className="min-w-0"><span className="block truncate font-semibold text-ink">{title(r)}</span><span className="block text-xs text-slate-500">{sub(r)}</span></span>
            {right && <span className="shrink-0 text-right text-sm">{right(r)}</span>}
          </Link>
          {action && <div className="mt-2 flex flex-wrap gap-2">{action(r)}</div>}
        </li>
      ))}
    </ul>
  );
}

export function Section({ title, icon, actions, children, className = "", edge = "brand" }: { title: ReactNode; icon?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string; edge?: Edge }) {
  return (
    <Card className={`p-5 ${edgeOf(edge)} ${className}`}>
      <SectionHeading icon={icon} title={title} actions={actions} className="mb-4" />
      {children}
    </Card>
  );
}

export const num = (v: string) => (v.trim() === "" ? null : Math.max(0, Number(v.replace(/[^\d.]/g, "")) || 0));

/** Call, WhatsApp, open - the row click opens the lead too, so these stop the click. */
export function LeadActions({ lead }: { lead: Pick<S.Lead, "id" | "phone"> }) {
  const wa = waOf(lead.phone);
  const icon = "grid h-8 w-8 place-items-center rounded-lg hover:bg-slate-100";
  return (
    <div className="flex items-center gap-0.5" onClick={(e) => e.stopPropagation()}>
      {lead.phone && <a href={telOf(lead.phone)} data-lead={lead.id} className={`${icon} text-emerald-600`} title="Call" aria-label="Call"><Phone className="h-4 w-4" /></a>}
      {wa && <a href={wa} target="_blank" rel="noreferrer" className={`${icon} text-emerald-600`} title="WhatsApp" aria-label="WhatsApp"><MessageCircle className="h-4 w-4" /></a>}
      <Link to={`/sales/lead/${lead.id}`} className={`${icon} text-slate-500`} title="Open the lead" aria-label="Open the lead"><MoreHorizontal className="h-4 w-4" /></Link>
    </div>
  );
}
