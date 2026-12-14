import { Fragment, useEffect, useLayoutEffect, useRef, useState, type ComponentType, type ReactNode } from "react";
import { Navigate, useNavigate } from "react-router-dom";
import {
  AlertTriangle,
  Mail,
  MapPin,
  ArrowRight,
  BarChart3,
  Brain,
  Briefcase,
  Building2,
  CalendarCheck,
  Check,
  CheckCircle2,
  Database,
  FileText,
  Globe,
  IndianRupee,
  KeyRound,
  Layers,
  Lock,
  LogIn,
  MessageCircle,
  Mic,
  MousePointerClick,
  Phone,
  Plane,
  Play,
  Plug,
  Rocket,
  Server,
  ShieldCheck,
  Ship,
  Sparkles,
  Trash2,
  TrendingUp,
  UserCheck,
  Users,
  X,
  ChevronsRight,
  Coins,
  Copy,
  CloudDownload,
  History,
  Laptop,
  ListChecks,
  Monitor,
  Paperclip,
  Printer,
  Search,
  Send,
  Settings,
  Tag,
  Target,
  XCircle,
  Zap,
  LoaderCircle,
  Package,
} from "lucide-react";
import { useAuth } from "../auth/useAuth";
import { ROLE_HOME } from "../auth/roleHome";
import { Button } from "../components/ui/Button";
import { BrandLogo } from "../components/BrandLogo";

// Public home page of cargora.axioralabs.ai, for the owner of an Indian customs brokerage
// (CHA). Copy from the founder's brochure (10 Dec 2026): pre-alert to client checklist in
// 10 minutes, before / after Cargora, Skills, ERP by RPA or API, 7-day go-live, security,
// pricing and the 4S story. Signed-in users never see it - they go to their own portal.
// The demo form lives on /why-cargora.html.

type Icon = ComponentType<{ className?: string }>;
// team = a step the operator does: its "after" cell is highlighted (the operator keeps the decisions).
type Row = [icon: Icon, process: string, before: string, after: string, team?: boolean];
// The tinted colour of a card / icon tile - design tokens only.
type Tone = "brand" | "accent" | "cyan" | "emerald" | "violet";
const TONE: Record<Tone, { tile: string; card: string; ring: string }> = {
  brand: { tile: "bg-brand-100 text-brand-600", card: "bg-brand-50/70", ring: "ring-brand-100" },
  accent: { tile: "bg-accent-100 text-accent-600", card: "bg-accent-50/70", ring: "ring-accent-100" },
  cyan: { tile: "bg-cyan-100 text-cyan-700", card: "bg-cyan-50/70", ring: "ring-cyan-100" },
  emerald: { tile: "bg-emerald-100 text-emerald-600", card: "bg-emerald-50/70", ring: "ring-emerald-100" },
  violet: { tile: "bg-violet-100 text-violet-600", card: "bg-violet-50/70", ring: "ring-violet-100" },
};
type Result = { Icon: Icon; title: string; body: string; tone: Tone };

const PHONE = "70122 65395";
const PHONE_LINK = "tel:+917012265395";
const WHATSAPP_LINK = "https://wa.me/917012265395";
const DEMO_LINK = "/why-cargora.html#demo";
const COMPANY = "AXIORA LABS AI (OPC) PRIVATE LIMITED";
const EMAIL = "sales@axioralabs.ai";
// The office - also in index.html's structured data and the footers of why-cargora.html and 4s.html.
const ADDRESS = ["Workvilla, 110/1 Arcade Centre", "Mahatma Gandhi Road, Nungambakkam", "Chennai 600034"];
const REGISTERED_OFFICE = ["N No.105, O No.51, Armenian Street,", "George Town, Mannady,", "Chennai, Tamil Nadu 600001"];
const GSTIN = "33ABGCA3833P1ZF";
const NOTIFY_PHONE = "+91 99442 72404";
const NOTIFY_LINK = "tel:+919944272404";

const CORE_ROWS: Row[] = [
  [Mail, "Pre-alert email", "Manually check emails", "AI automatically receives emails"],
  [Paperclip, "Document download", "Manually download attachments", "AI automatically collects documents"],
  [Layers, "Document sorting", "Manually identify and group documents", "AI classifies and organises documents"],
  [Database, "Data entry", "Manually enter shipment details", "AI extracts shipment data"],
  [ShieldCheck, "Data validation", "Manually cross-check documents", "AI validates across documents"],
  [AlertTriangle, "Error identification", "Manual checking", "AI highlights discrepancies"],
  [Monitor, "ERP entry", "Operator manually enters data", "AI prepares and submits data to ERP"],
  [ListChecks, "Checklist preparation", "Manually prepare checklist", "AI generates checklist"],
  [Search, "Final review", "Repeated manual verification", "Operator performs the final review and corrections.", true],
  [Send, "Client communication", "Manually send checklist", "Operator reviews, approves and sends it to the client.", true],
];

const SMART_ROWS: Row[] = [
  [Tag, "Customer-specific CTH lookup", "Operators search each customer's CTH reference dump by hand.", "Upload the customer's CTH dump once. AI searches by part code and description and fills the Dump CTH Number."],
  [FileText, "Product description formatting", "Operators combine part number, description, purpose and batch for every item. The format varies by client and branch.", "Cargora AI builds every item's description from the invoice, in each client's configured format."],
  [Layers, "Missing document detection", "Manually check that every mandatory document has arrived.", "AI identifies missing documents and alerts operators."],
  [Copy, "Duplicate job detection", "Risk of a duplicate job when a pre-alert is received again.", "AI identifies repeat pre-alerts and stops duplicate jobs."],
  [ShieldCheck, "Cross-document verification", "Manually compare invoice, packing list, BL and other documents.", "AI cross-checks the documents and highlights mismatches."],
  [Settings, "Client-specific instructions", "Operators remember different instructions for each client.", "Cargora AI Skills apply the approved client-specific instructions automatically."],
  [History, "Complete audit trail", "Manually track who changed or verified shipment details.", "A complete record of job processing, changes and approvals."],
];

const EXTRA_ROWS: Row[] = [
  [Laptop, "E-Docket", "Handwrite or type the job docket.", "E-Docket filled from the job data, ready to print."],
  [Printer, "Printing", "Collect and print documents one by one.", "One-click or automatic office printing: E-Docket, cross-verification sheet and all documents in order."],
  [FileText, "Bond notice / bond documents", "Prepare Note for Order, Transfer Form and Space Certificate by hand.", "The complete bond pack filled from the job and the warehouse master, ready to print."],
  [Mail, "Ex-Bond mails", "Sort Ex-Bond approvals out of the pre-alert inbox by hand.", "AI recognises Ex-Bond mails and keeps them out of new jobs."],
  [CloudDownload, "Customer document retrieval", "Search old emails and folders when a customer asks for documents.", "Shipment documents classified and stored in the customer's own AWS S3 or Google Drive, easy to find and share."],
];

const CORE_RESULT: Result[] = [
  { Icon: Zap, title: "Faster operations", body: "From hours to minutes", tone: "accent" },
  { Icon: Target, title: "Higher accuracy", body: "Fewer errors, fewer reworks", tone: "brand" },
  { Icon: Users, title: "More productivity", body: "Your team focuses on exceptions and decisions", tone: "cyan" },
];
const SMART_RESULT: Result[] = [
  { Icon: Target, title: "Accuracy", body: "Consistent checks and fewer errors.", tone: "brand" },
  { Icon: ShieldCheck, title: "Reliability", body: "Client-specific rules applied consistently.", tone: "cyan" },
  { Icon: Zap, title: "Speed", body: "Less manual checking and rework.", tone: "accent" },
  { Icon: Brain, title: "Intelligence", body: "AI Skills that apply your company's operational knowledge.", tone: "brand" },
];
const EXTRA_RESULT: Result[] = [
  { Icon: Zap, title: "Faster processing", body: "From job to print, in less time.", tone: "accent" },
  { Icon: ShieldCheck, title: "Fewer manual steps", body: "Automated, accurate and consistent.", tone: "cyan" },
  { Icon: Layers, title: "Complete documentation", body: "All customs documents, ready and in order.", tone: "violet" },
];

const DESCRIPTION_EXAMPLES: [client: string, text: string][] = [
  ["Flextronics", "(CIS1-12-5995-01)RESISTOR-RES 604 OHM 1% 1/10W 0402"],
  ["Flextronics (another branch)", "(RILS-6600001086)Integrated Circuit-IC-BUCK… (Parts for Mfg of gaining access to internet Set top Box)"],
  ["Vestas", "29226599 CABLE -400-18-W1 (PARTS FOR WIND TURBINE GENERATOR)"],
  ["Yuzhan", "[1A31L3R00-000-GA][4500001206][DISPLAY ASSY](FOR MANUFACTURING OF MOBILE PHONE DISPLAY ASSEMBLY)"],
];

const SKILLS: { Icon: Icon; title: string; body: string; tone: Tone }[] = [
  { Icon: Mic, title: "Teach AI", body: "Give instructions by voice or text. Cargora AI turns them into Skills.", tone: "brand" },
  { Icon: UserCheck, title: "Learn from corrections", body: "Spots repeated operator corrections and suggests new Skills.", tone: "accent" },
  { Icon: Database, title: "Learn from checklists", body: "Compares the checklist at entry with the final checklist and turns repeated changes into Skills.", tone: "emerald" },
  { Icon: Layers, title: "Client-specific", body: "Apply a Skill to one client, branch or shipment type, or across the company.", tone: "violet" },
  { Icon: ShieldCheck, title: "You stay in control", body: "Review, approve and switch on Skills. Turn them off any time.", tone: "brand" },
  { Icon: TrendingUp, title: "Continuous learning", body: "Every approved Skill improves future jobs and cuts manual corrections.", tone: "accent" },
];

const WITHOUT_SKILLS = ["Knowledge stays with employees", "Repeated corrections", "Depends on experienced staff", "Different working practices"];
const WITH_SKILLS = ["Knowledge stays with the company", "Skills reused automatically", "Less dependency on individuals", "Consistent processing"];

// bar = how full the card's bar is (%); tone = the card's colour
const CAPACITY: { Icon: Icon; label: string; before: string; after: string; change: string; bar: number; tone: "brand" | "cyan" | "violet" }[] = [
  { Icon: TrendingUp, label: "Monthly jobs", before: "5,000", after: "7,500–9,000", change: "Up to 80% more jobs", bar: 88, tone: "brand" },
  { Icon: Users, label: "Document specialists", before: "100", after: "50", change: "Half the manual effort", bar: 50, tone: "cyan" },
  { Icon: Building2, label: "Office & infrastructure", before: "Same", after: "Same", change: "No new space or systems", bar: 100, tone: "violet" },
];

const GO_LIVE: [days: string, activity: string][] = [
  ["Days 1–2", "Workflow setup & configuration"],
  ["Days 3–4", "ERP integration & AI Skills"],
  ["Days 5–6", "Testing & operator training"],
  ["Day 7", "Go-live"],
];

const SECURITY: { Icon: Icon; title: string; body: string }[] = [
  { Icon: Lock, title: "Data privacy", body: "Your business and customer data stay private to your organisation." },
  { Icon: KeyRound, title: "Secure access", body: "Role-based access for employees and administrators." },
  { Icon: ShieldCheck, title: "Data encryption", body: "Protected in transit and at rest." },
  { Icon: Building2, title: "Tenant isolation", body: "Each customer's data is kept separate." },
  { Icon: Trash2, title: "Automatic data deletion", body: "Shipment documents and their data are deleted after 3 months, per the retention policy." },
];

const PLANS: { name: string; month: string; billed: string; saving?: string; best?: boolean }[] = [
  { name: "Monthly", month: "₹8,999", billed: "₹8,999 every month" },
  { name: "Quarterly", month: "₹7,499", billed: "₹22,497 every 3 months", saving: "16.67%" },
  { name: "Half-yearly", month: "₹6,999", billed: "₹41,994 every 6 months", saving: "22.22%" },
  { name: "Annual", month: "₹4,999", billed: "₹59,988 per year", saving: "44.45%", best: true },
];

const STORY: [value: string, label: string][] = [
  ["17 Oct 2026", "live since"],
  ["7,500+", "monthly shipment jobs"],
  ["250", "employees"],
  ["Live IMPEX", "ERP connected by RPA, no API"],
];

function goDemo() {
  window.location.href = DEMO_LINK;
}

// A section heading with an icon tile: navy title, the line under it, the orange underline.
function SectionTitle({ Icon, title, sub }: { Icon: Icon; title: ReactNode; sub?: ReactNode }) {
  return (
    <div className="mx-auto max-w-5xl text-center">
      <h2 className="flex flex-wrap items-center justify-center gap-3 text-3xl font-extrabold tracking-tight text-ink sm:text-4xl">
        <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-gradient-to-br from-brand-500 to-brand-700 text-white shadow-lg shadow-brand-900/20"><Icon className="h-5 w-5" /></span>
        {title}
      </h2>
      {sub && <p className="mt-2 text-base font-semibold text-slate-600 sm:text-lg">{sub}</p>}
      <span className="mx-auto mt-2.5 block h-1 w-24 rounded-full bg-gradient-to-r from-accent-500 to-sun-500" aria-hidden />
    </div>
  );
}

// The hero animation, one stage every 1.4 s on a loop (the founder's workflow animation, built from
// page elements so it stays sharp): the flow card lit, what the laptop screen shows, and whether the
// Wurth job has reached the ERP. Reduced motion: stays on the first stage.
type Screen = "list" | "ai" | "extracted" | "posting" | "posted";
const HERO_STAGES: { lit: number | null; screen: Screen; posted: boolean; badge?: boolean }[] = [
  { lit: null, screen: "list", posted: false },
  { lit: 0, screen: "list", posted: false },
  { lit: 1, screen: "ai", posted: false },
  { lit: 1, screen: "extracted", posted: false },
  { lit: 2, screen: "posting", posted: false },
  { lit: 2, screen: "posted", posted: false },
  { lit: 3, screen: "list", posted: true },
  { lit: null, screen: "list", posted: true, badge: true },
];
function useHeroStage() {
  const [i, setI] = useState(0);
  useEffect(() => {
    if (window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) return;
    const t = window.setInterval(() => setI((n) => (n + 1) % HERO_STAGES.length), 1400);
    return () => window.clearInterval(t);
  }, []);
  return HERO_STAGES[i];
}

// The four steps above the laptop: each card draws its own coloured icon; the lit one glows.
function FlowStep({ step, lit = false }: { step: 0 | 1 | 2 | 3; lit?: boolean }) {
  const label = ["Pre-alert Email", "AI Processing & Data Extraction", "Post to your ERP", "Client Checklist"][step];
  const icon = [
    <span key="m" className="relative"><Mail className="h-11 w-11 text-brand-600" strokeWidth={1.6} /><span className="absolute -right-1 -top-0.5 h-3.5 w-3.5 rounded-full bg-accent-500 ring-2 ring-white" /></span>,
    <span key="a" className="flex h-12 w-12 items-center justify-center rounded-xl bg-gradient-to-br from-brand-500 to-brand-700 text-xl font-black text-white shadow-lg shadow-brand-600/40 ring-4 ring-brand-100">AI</span>,
    <span key="e" className="flex h-11 w-12 items-center justify-center rounded-lg border-[3px] border-brand-600 text-base font-black text-brand-600">ERP</span>,
    <span key="c" className="relative"><ListChecks className="h-11 w-11 text-brand-600" strokeWidth={1.6} /><CheckCircle2 className="absolute -bottom-1 -right-2 h-6 w-6 rounded-full bg-white fill-emerald-500 text-white" /></span>,
  ][step];
  return (
    <div className={`relative flex h-full min-w-0 flex-col items-center justify-center gap-2 rounded-2xl bg-white/95 px-1 py-3 text-center shadow-xl transition duration-500 ease-out sm:px-2 sm:py-4 ${lit ? "-translate-y-1.5 shadow-cyan-400/50 ring-4 ring-cyan-300" : "shadow-brand-900/10 ring-1 ring-brand-100"}`}>
      {lit && <span className="hero-ring pointer-events-none absolute inset-0 rounded-2xl ring-4 ring-cyan-300" />}
      <span className={`flex h-12 items-center justify-center transition duration-500 ease-out ${lit ? "scale-110" : ""}`}>{icon}</span>
      <p className="text-[10px] font-bold leading-tight text-ink sm:text-sm">{label}</p>
    </div>
  );
}

// What the laptop screen shows while a job moves through: working (a filling bar) or done (a tick).
function ScreenMessage({ screen }: { screen: Screen }) {
  // Keep the last message while fading out, so the screen crossfades back to the list.
  const last = useRef<Exclude<Screen, "list">>("ai");
  if (screen !== "list") last.current = screen;
  const shown = last.current;
  const on = screen !== "list";
  const m = {
    ai: { text: "AI Processing…", working: true },
    extracted: { text: "Data Extracted", working: false },
    posting: { text: "Posting to ERP…", working: true },
    posted: { text: "Posted to ERP", working: false },
  }[shown];
  return (
    <div className={`absolute inset-0 z-10 flex items-center justify-center bg-gradient-to-br from-brand-700 to-ink text-white transition duration-500 ease-out ${on ? "scale-100 opacity-100" : "pointer-events-none scale-[0.97] opacity-0"}`}>
      <div key={shown} className="hero-pop flex flex-col items-center gap-3">
        {m.working ? (
          shown === "ai"
            ? <span className="hero-glow flex h-14 w-14 items-center justify-center rounded-2xl bg-gradient-to-br from-brand-400 to-brand-600 text-2xl font-black shadow-lg shadow-cyan-400/40 ring-4 ring-cyan-300/50">AI</span>
            : <span className="hero-glow flex h-12 w-16 items-center justify-center rounded-lg border-[3px] border-cyan-300 text-lg font-black text-cyan-200">ERP</span>
        ) : (
          <CheckCircle2 className="hero-check h-14 w-14 rounded-full fill-emerald-500 text-white shadow-lg shadow-emerald-400/50" />
        )}
        <p className={`text-xl font-extrabold ${m.working ? "text-white" : "text-emerald-300"}`}>{m.text}</p>
        {m.working && (
          <span className="h-2.5 w-48 overflow-hidden rounded-full bg-white/15 ring-1 ring-cyan-300/40">
            <span className="hero-fill relative block h-full overflow-hidden rounded-full bg-gradient-to-r from-cyan-400 to-brand-400">
              <span className="hero-shimmer absolute inset-y-0 w-1/3 bg-gradient-to-r from-transparent via-white/70 to-transparent" />
            </span>
          </span>
        )}
      </div>
    </div>
  );
}

// The Jobs screen on a laptop, drawn with page elements: sample values, not a screenshot.
function JobsWindow({ screen = "list", posted = false }: { screen?: Screen; posted?: boolean }) {
  const menu: [Icon, string][] = [[Briefcase, "Jobs"], [FileText, "Missing Documents"], [Monitor, "ERP Submitted"], [CheckCircle2, "ERP Verified"], [Brain, "AI Skills"]];
  const jobs: { no: string; who: string; mode: string; status: string; done: boolean }[] = [
    { no: "CHA-78456", who: "Flextronics", mode: "Air Import", status: "Ready for Review", done: true },
    { no: "CHA-78455", who: "Vestas", mode: "Sea Import", status: "Ready for Review", done: true },
    { no: "CHA-78454", who: "Wurth", mode: "Air Import", status: posted ? "ERP Submitted" : "AI Processing", done: posted },
    { no: "CHA-78453", who: "Flextronics", mode: "Sea Export", status: "ERP Submitted", done: true },
  ];
  return (
    <div aria-hidden>
      <div className="rounded-t-2xl bg-ink p-2 shadow-2xl shadow-brand-900/30 ring-1 ring-slate-700">
        <div className="flex overflow-hidden rounded-lg text-left">
          <div className="hidden w-28 shrink-0 flex-col gap-1 bg-gradient-to-b from-ink to-brand-900 p-2.5 text-white/80 sm:flex">
            <p className="mb-2 px-1 pt-1 text-sm font-bold italic text-white">Cargora AI</p>
            {menu.map(([I, label], i) => (
              <span key={label} className={`flex items-center gap-1.5 rounded-lg px-1.5 py-1.5 text-[10px] font-medium ${i === 0 ? "bg-brand-600 text-white shadow-md shadow-brand-600/40" : ""}`}>
                <I className="h-3.5 w-3.5 shrink-0" /> {label}
              </span>
            ))}
          </div>
          <div className="relative min-w-0 flex-1 bg-white p-4">
            <ScreenMessage screen={screen} />
            <div className="flex items-center justify-between">
              <p className="text-xl font-extrabold text-ink">Jobs</p>
              <span className="flex items-center gap-1 rounded-full bg-emerald-500 px-2.5 py-0.5 text-xs font-bold text-white"><span className="h-2 w-2 rounded-full border-2 border-white" /> Live</span>
            </div>
            <div className="mt-3 flex flex-wrap gap-1 text-[10px] font-semibold">
              <span className="rounded-full bg-brand-600 px-3 py-1 text-white">All Jobs (204)</span>
              <span className="px-2 py-1 text-ink">AI Completed (47)</span>
              <span className="px-2 py-1 text-ink">Needs Review (157)</span>
            </div>
            <div className="mt-2 grid grid-cols-[4rem_1fr_auto] gap-1.5 rounded-md bg-slate-100 px-2 py-1.5 text-[11px] font-semibold text-ink md:grid-cols-[4rem_1fr_4.25rem_auto]">
              <span>Job No.</span><span>Client</span><span className="hidden md:block">Shipment</span><span className="w-[6.5rem]">Status</span>
            </div>
            {jobs.map(({ no, who, mode, status, done }) => (
              <div key={no} className={`${posted && no === "CHA-78454" ? "hero-flash " : ""}grid grid-cols-[4rem_1fr_auto] items-center gap-1.5 border-b border-slate-100 px-2 py-2 text-[11px] font-medium text-ink last:border-0 md:grid-cols-[4rem_1fr_4.25rem_auto]`}>
                <span>{no}</span>
                <span className="truncate">{who}</span>
                <span className="hidden md:block">{mode}</span>
                <span className={`flex w-[6.5rem] items-center gap-1 whitespace-nowrap rounded-full px-1.5 py-0.5 text-[10px] font-semibold ${done ? "bg-emerald-50 text-emerald-800" : "bg-sun-100 text-accent-800"}`}>
                  {done ? <CheckCircle2 className="h-3.5 w-3.5 shrink-0 fill-emerald-500 text-white" /> : <LoaderCircle className="h-3.5 w-3.5 shrink-0 animate-spin text-accent-500" />} {status}
                </span>
              </div>
            ))}
          </div>
        </div>
      </div>
      {/* the laptop's base */}
      <div className="relative -mx-2 h-4 rounded-b-2xl sm:-mx-6 bg-gradient-to-b from-slate-200 to-slate-400 shadow-lg shadow-brand-900/20">
        <span className="absolute left-1/2 top-0 h-1.5 w-24 -translate-x-1/2 rounded-b-lg bg-slate-400" />
        <span className="absolute right-6 top-1.5 flex gap-1"><span className="h-1 w-3 rounded-full bg-ink/40" /><span className="h-1 w-3 rounded-full bg-ink/40" /></span>
      </div>
    </div>
  );
}

// A section heading in the brand style: navy words, the key words in brand blue, and the orange
// underline under the line beneath it.
function BrandHeading({ lead, hl, sub, as: Tag = "h2" }: { lead: ReactNode; hl: ReactNode; sub?: ReactNode; as?: "h2" | "h3" }) {
  return (
    <div className="mx-auto max-w-5xl text-center">
      <Tag className={`font-extrabold tracking-tight text-ink ${Tag === "h2" ? "text-3xl sm:text-4xl" : "text-2xl sm:text-3xl"}`}>
        {lead} <span className="text-brand-600">{hl}</span>
      </Tag>
      {sub && <p className="mt-2 text-base font-semibold text-slate-600 sm:text-lg">{sub}</p>}
      <span className="mx-auto mt-2.5 block h-1 w-24 rounded-full bg-gradient-to-r from-accent-500 to-sun-500" aria-hidden />
    </div>
  );
}

// The results beside a before / after table: a blue heading and tinted cards.
function ResultPanel({ title, Icon, items }: { title: string; Icon: Icon; items: Result[] }) {
  return (
    <div className="flex flex-col gap-3">
      <p className="flex items-center gap-3 rounded-2xl bg-gradient-to-r from-brand-600 to-brand-700 px-4 py-3 text-base font-bold text-white shadow-lg shadow-brand-900/20">
        <Icon className="h-6 w-6 shrink-0" /> {title}
      </p>
      {items.map(({ Icon: I, title: t, body, tone }) => (
        <div key={t} className={`flex items-start gap-3 rounded-2xl px-4 py-3 ring-1 ${TONE[tone].card} ${TONE[tone].ring}`}>
          <span className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-xl ${TONE[tone].tile}`}><I className="h-5 w-5" /></span>
          <div>
            <p className="text-sm font-bold text-ink">{t}</p>
            <p className="text-sm text-slate-600">{body}</p>
          </div>
        </div>
      ))}
    </div>
  );
}

// Before / after drawn as a grid (a marketing page, not a data table): one card per row on phones,
// three tinted columns from md up, the results panel beside it from lg up.
function Compare({ title, rows, result }: { title: string; rows: Row[]; result: { title: string; Icon: Icon; items: Result[] } }) {
  return (
    <div className="grid items-start gap-5 lg:grid-cols-[1fr_17rem] xl:grid-cols-[1fr_19rem]">
      <div className="overflow-hidden rounded-3xl bg-white shadow-sm ring-1 ring-slate-200">
        <div className="hidden grid-cols-[0.8fr_1.3fr_1.5fr] text-sm font-bold md:grid">
          <span className="bg-brand-50 px-5 py-3 text-ink">{title}</span>
          <span className="bg-rose-50 px-5 py-3 text-rose-700">Before Cargora AI</span>
          <span className="flex items-center gap-2 bg-emerald-50 px-5 py-3 text-emerald-800"><Sparkles className="h-5 w-5 text-brand-600" /> After Cargora AI</span>
        </div>
        <p className="bg-brand-50 px-5 py-3 font-bold text-ink md:hidden">{title}</p>
        {rows.map(([I, process, before, after, team]) => (
          <div key={process} className="grid gap-2 border-t border-slate-100 px-5 py-3.5 md:grid-cols-[0.8fr_1.3fr_1.5fr] md:gap-0 md:px-0 md:py-0">
            <p className="flex items-center gap-3 text-sm font-bold text-ink md:px-5 md:py-1.5">
              <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-brand-50 text-brand-600"><I className="h-5 w-5" /></span>{process}
            </p>
            <p className="flex items-start gap-2 text-sm text-slate-600 md:bg-rose-50/40 md:px-5 md:py-2"><XCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" /> {before}</p>
            {team ? (
              <p className="flex items-start gap-2 rounded-xl bg-brand-50 px-3 py-2 text-sm font-semibold text-brand-800 ring-1 ring-brand-100 md:mx-2 md:my-1 md:py-1"><UserCheck className="mt-0.5 h-4 w-4 shrink-0 text-brand-600" /> {after}</p>
            ) : (
              <p className="flex items-start gap-2 text-sm font-medium text-ink md:bg-emerald-50/40 md:px-5 md:py-2"><CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600" /> {after}</p>
            )}
          </div>
        ))}
      </div>
      <ResultPanel {...result} />
    </div>
  );
}

function ContactLinks() {
  return (
    <div className="flex flex-wrap items-center justify-center gap-x-8 gap-y-2 text-base font-semibold">
      <a href={PHONE_LINK} className="inline-flex items-center gap-2 text-white hover:text-cyan-200">
        <Phone className="h-5 w-5" /> Call {PHONE}
      </a>
      <a href={WHATSAPP_LINK} target="_blank" rel="noreferrer" className="inline-flex items-center gap-2 text-white hover:text-cyan-200">
        <MessageCircle className="h-5 w-5" /> WhatsApp {PHONE}
      </a>
      <a href={`mailto:${EMAIL}`} className="inline-flex items-center gap-2 text-white hover:text-cyan-200">
        <Mail className="h-5 w-5" /> {EMAIL}
      </a>
    </div>
  );
}

// The hero fills exactly one screen at 100% zoom on a laptop / desktop: when the window is shorter
// than the hero's natural height, the whole hero is zoomed down (same layout, nothing cut, no scroll).
// Phones and tablets (< 1024 px wide) scroll normally.
const TOP_BAR = 80; // the sticky top bar's height (h-20)
function useFitToScreen() {
  const ref = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const fit = () => {
      el.style.zoom = "1";
      if (window.innerWidth < 1024) return;
      const z = Math.min(1, (window.innerHeight - TOP_BAR) / el.scrollHeight);
      el.style.zoom = String(Math.max(0.6, z));
    };
    fit();
    window.addEventListener("resize", fit);
    document.fonts?.ready.then(fit).catch(() => undefined);
    return () => window.removeEventListener("resize", fit);
  }, []);
  return ref;
}

export function HomePage() {
  const { user } = useAuth();
  const navigate = useNavigate();
  const heroFit = useFitToScreen();
  const hero = useHeroStage();
  // The search title (index.html) belongs to this page only; the app's tabs just say "Cargora AI".
  useEffect(() => {
    document.title = "Cargora AI | AI Customs Clearance Software for Customs Brokers";
    return () => { document.title = "Cargora AI"; };
  }, []);
  if (user) return <Navigate to={ROLE_HOME[user.role]} replace />;

  return (
    <div className="min-h-svh overflow-x-clip bg-white text-ink antialiased">
      {/* Top bar */}
      <header className="sticky top-0 z-30 border-b border-slate-200/70 bg-white/90 backdrop-blur-xl">
        <div className="mx-auto flex h-20 max-w-[96rem] items-center justify-between gap-4 px-5">
          <div className="flex shrink-0 items-center gap-5">
            <a href="/" aria-label="Cargora AI home" onClick={(e) => { e.preventDefault(); window.scrollTo({ top: 0, behavior: "smooth" }); }} className="inline-flex shrink-0"><BrandLogo size={38} /></a>
            <span className="hidden h-8 w-px bg-slate-300 xl:block" aria-hidden />
          </div>
          <nav className="hidden items-center text-sm font-semibold text-ink xl:flex 2xl:gap-1 2xl:text-[15px]">
            {[["#compare", "How It Works"], ["#skills", "AI Skills"], ["#smart", "Smart Checks"], ["#impact", "Business Impact"], ["#erp", "ERP Integration"], ["#pricing", "Pricing"], ["#story", "Customer Success"]].map(([href, label]) => (
              <a key={href} href={href} className="whitespace-nowrap rounded-lg px-2 py-2 hover:bg-brand-50 hover:text-brand-700 2xl:px-2.5">{label}</a>
            ))}
          </nav>
          <div className="flex items-center gap-3">
            <Button variant="ghost" onClick={() => navigate("/login")} className="text-[15px] font-semibold text-ink">
              <LogIn className="h-5 w-5" /> Login
            </Button>
            <span className="hidden sm:inline-flex"><Button onClick={goDemo} className="h-11 whitespace-nowrap rounded-xl px-5 text-[15px] shadow-lg shadow-brand-600/25">Book a Demo</Button></span>
          </div>
        </div>
      </header>

      {/* 1. Hero */}
      <section className="relative overflow-hidden bg-gradient-to-br from-brand-50 via-white to-cyan-50 lg:flex lg:min-h-[calc(100svh-5rem)] lg:flex-col lg:justify-center">
        <div className="pointer-events-none absolute -right-32 -top-32 h-[34rem] w-[34rem] rounded-full bg-cyan-100/80 blur-3xl" />
        <div className="pointer-events-none absolute left-1/3 top-10 h-[24rem] w-[30rem] rounded-full bg-brand-100/70 blur-3xl" />
        {/* the waves: blue bottom-left, orange bottom-right */}
        <div className="pointer-events-none absolute -bottom-24 -left-24 h-56 w-[34rem] rotate-6 rounded-[100%] bg-gradient-to-r from-brand-200 to-cyan-100 opacity-80" />
        <div className="pointer-events-none absolute -bottom-28 -right-20 h-64 w-[30rem] -rotate-12 rounded-[100%] bg-gradient-to-l from-accent-400 via-sun-300 to-transparent opacity-80" />

        <div ref={heroFit} className="relative w-full">
        <div className="relative mx-auto grid max-w-[96rem] items-center gap-10 px-5 pb-6 pt-10 sm:pt-14 lg:grid-cols-[0.85fr_1.15fr] lg:pt-6">
          {/* left: the message */}
          <div>
            <span className="inline-flex items-center gap-2 rounded-full bg-brand-100/80 px-5 py-2 text-sm font-extrabold uppercase tracking-wide text-brand-700 shadow-sm ring-1 ring-brand-200/70">
              <Sparkles className="h-5 w-5" /> AI Customs Clearance Workforce
            </span>
            <h1 className="mt-6 text-[2.6rem] font-black leading-[1.04] tracking-tighter text-ink sm:text-5xl xl:text-[3.6rem]">
              From pre-alert to client checklist in{" "}
              <span className="text-brand-600">just 10 minutes.</span>
            </h1>
            {/* the orange swoosh under "minutes" */}
            <span className="ml-[30%] mt-1 block h-4 w-[42%] rounded-[100%] border-t-[5px] border-accent-500" aria-hidden />
            <p className="max-w-xl text-lg leading-snug text-ink sm:text-xl">
              AI does the heavy lifting. Your team reviews, approves and sends the checklist to the client.
            </p>

            <div className="mt-8 flex flex-wrap gap-4">
              <Button onClick={goDemo} className="h-14 rounded-xl bg-gradient-to-r from-brand-600 to-brand-700 px-7 text-lg shadow-xl shadow-brand-600/30">
                <CalendarCheck className="h-6 w-6" /> Book a 30-minute demo <ArrowRight className="h-6 w-6" />
              </Button>
              <Button variant="secondary" onClick={() => document.getElementById("compare")?.scrollIntoView({ behavior: "smooth" })} className="h-14 rounded-xl px-7 text-lg shadow-lg shadow-brand-900/10">
                <Play className="h-6 w-6" /> See how it works
              </Button>
            </div>
          </div>

          {/* right: the flow, the laptop and the results */}
          <div className="relative min-w-0">
            <div className="relative">
              <span className="pointer-events-none absolute inset-x-6 top-1/2 h-24 -translate-y-1/2 rounded-[100%] border-2 border-cyan-300/70 shadow-[0_0_24px] shadow-cyan-300/60" aria-hidden />
              <span className="hero-flow pointer-events-none absolute inset-x-4 top-1/2 h-1.5 -translate-y-1/2 rounded-full bg-gradient-to-r from-transparent via-cyan-400 to-transparent bg-no-repeat" aria-hidden />
              <div className="relative grid grid-cols-[1fr_auto_1fr_auto_1fr_auto_1fr] items-stretch gap-1 sm:gap-2" aria-label="Pre-alert email, AI processing, post to your ERP, client checklist">
                {([0, 1, 2, 3] as const).map((i) => (
                  <Fragment key={i}>
                    {i > 0 && <ChevronsRight className={`h-6 w-6 self-center transition duration-500 ease-out sm:h-8 sm:w-8 ${hero.lit === i ? "scale-125 text-cyan-500 drop-shadow-md" : "text-brand-600"}`} strokeWidth={2.75} aria-hidden />}
                    <FlowStep step={i} lit={hero.lit === i} />
                  </Fragment>
                ))}
              </div>
            </div>

            <div className="relative mt-8 lg:pl-20 lg:pr-28">
              <span className="pointer-events-none absolute left-16 top-1/3 hidden h-40 w-56 -rotate-12 rounded-[100%] bg-gradient-to-r from-transparent via-cyan-300/60 to-brand-400/50 blur-xl lg:block" aria-hidden />
              <div className="absolute -left-2 top-4 z-10 hidden flex-col gap-3 lg:flex" aria-hidden>
                {([[FileText, "Invoice", "text-brand-600", "rotate-6"], [Package, "Packing List", "text-accent-500", "rotate-3"], [Ship, "BL", "text-brand-600", "-rotate-2"], [FileText, "Others", "text-violet-500", "-rotate-6"]] as const).map(([I, t, c, r], k) => (
                  <span key={t} style={{ animationDelay: `${k * -0.9}s` }} className={`hero-float flex w-32 items-center gap-2 rounded-xl bg-white px-3 py-2.5 text-sm font-bold text-ink shadow-xl shadow-brand-900/15 ring-1 ring-slate-200 ${r}`}>
                    <I className={`h-6 w-6 ${c}`} /> {t}
                  </span>
                ))}
              </div>
              <JobsWindow screen={hero.screen} posted={hero.posted} />
              {/* the stopwatch badge */}
              <div className="absolute -right-3 top-[18%] z-20 hidden flex-col items-center sm:flex" aria-hidden>
                <span className="h-3 w-8 rounded-t-md bg-ink" />
                <span className="-mt-px h-2 w-3 bg-ink" />
                <div className={`relative flex h-32 w-32 flex-col items-center justify-center rounded-full bg-white text-center shadow-2xl ring-[10px] ring-accent-500 transition duration-500 ${hero.badge ? "scale-110 shadow-accent-500/70" : "shadow-accent-500/40"}`}>
                  <span className="hero-spin pointer-events-none absolute -inset-5 rounded-full border-2 border-dashed border-accent-300" />
                  <span className="text-xl font-black italic leading-none text-ink">Just</span>
                  <span className="bg-gradient-to-b from-sun-500 to-accent-600 bg-clip-text text-5xl font-black italic leading-none text-transparent">10</span>
                  <span className="text-xl font-black italic leading-none text-ink">Minutes</span>
                </div>
                <span className="absolute -right-3 top-2 h-5 w-1.5 rotate-45 rounded-full bg-accent-500" />
                <span className="absolute right-3 -top-1 h-5 w-1.5 rotate-12 rounded-full bg-accent-500" />
              </div>
            </div>

            <div className="relative -mt-2 grid gap-4 rounded-2xl bg-white/95 p-4 shadow-xl shadow-brand-900/10 ring-1 ring-brand-100 sm:grid-cols-3 sm:divide-x sm:divide-slate-200">
              {([[Zap, "Speed", "Deliver customer checklists in minutes.", "text-accent-500 fill-sun-400"], [Target, "Accuracy", "Stop paying penalties.", "text-brand-600"], [BarChart3, "Higher Profits", "More jobs. Same team.", "text-brand-600"]] as const).map(([I, t, b, c]) => (
                <div key={t} className="flex min-w-0 items-center gap-2.5 sm:px-2">
                  <I className={`h-10 w-10 shrink-0 ${c}`} strokeWidth={2.25} />
                  <div>
                    <p className="whitespace-nowrap text-xl font-black leading-tight tracking-tight text-ink xl:text-[1.35rem]">{t}</p>
                    <p className="text-[13px] font-medium leading-snug text-ink">{b}</p>
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>

        <div className="relative mx-auto max-w-[96rem] px-5 pb-12 lg:pb-6">
          <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-center gap-x-7 gap-y-3 rounded-3xl bg-white/95 sm:rounded-full px-4 py-3 shadow-lg shadow-brand-900/10 ring-1 ring-slate-100">
            <a href="#erp" className="inline-flex items-center gap-2 rounded-full bg-accent-50 px-5 py-2 text-lg font-extrabold tracking-tight text-accent-600 hover:bg-accent-100">
              <Plug className="h-6 w-6" strokeWidth={2.5} /> Works with your existing ERP
            </a>
            <span className="hidden h-8 w-px bg-slate-300 lg:block" aria-hidden />
            {["No API required", "API integration", "No ERP replacement", "Live in 7 days"].map((t) => (
              <span key={t} className="flex items-center gap-2 text-lg font-semibold tracking-tight text-ink"><Check className="h-6 w-6 text-emerald-600" strokeWidth={3} /> {t}</span>
            ))}
          </div>
          <a href="#story" className="mx-auto mt-5 flex w-fit items-center gap-3 rounded-2xl bg-white/95 py-2 pl-2 pr-6 text-base font-semibold sm:rounded-full sm:text-lg tracking-tight text-ink shadow-lg shadow-brand-900/10 ring-1 ring-slate-100 hover:ring-brand-300">
            <span className="rounded-full bg-accent-500 px-4 py-1 text-lg font-bold text-white">Live</span>
            At 4S Logistics, Chennai · 7,500+ shipment jobs a month
          </a>
        </div>
        </div>
      </section>

      {/* ERP integration - the detail behind "Works with your existing ERP" */}
      <section id="erp" className="scroll-mt-20 border-t border-slate-200 py-12">
        <div className="mx-auto max-w-6xl px-5">
          <BrandHeading lead="Keep your ERP." hl="Add Cargora AI's intelligence." sub="No ERP replacement. No major system changes. Just smarter operations." />
          <div className="mt-8 grid gap-4 md:grid-cols-2">
            <div className="rounded-2xl bg-gradient-to-br from-brand-50 to-white p-6 ring-1 ring-brand-100">
              <div className="flex items-center gap-3">
                <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-brand-600 text-white"><MousePointerClick className="h-5 w-5" /></span>
                <h3 className="text-xl font-bold text-ink">No API required</h3>
              </div>
              <p className="mt-3 text-slate-600">Cargora AI uses intelligent RPA to work with your existing ERP through its own screens, just like an operator.</p>
            </div>
            <div className="rounded-2xl bg-gradient-to-br from-cyan-50 to-white p-6 ring-1 ring-cyan-100">
              <div className="flex items-center gap-3">
                <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-cyan-100 text-cyan-700"><Plug className="h-5 w-5" /></span>
                <h3 className="text-xl font-bold text-ink">API integration</h3>
              </div>
              <p className="mt-3 text-slate-600">Connect Cargora AI directly with your ERP for seamless data exchange.</p>
            </div>
          </div>
          <p className="mt-6 text-center text-sm text-slate-500">Built for Customs House Agents (CHAs) · Air and Sea · Import and Export</p>
        </div>
      </section>

      {/* 2. Before vs after */}
      <section id="compare" className="scroll-mt-20 border-t border-slate-200 bg-slate-50 py-8">
        <div className="mx-auto max-w-[96rem] space-y-6 px-5">
          <BrandHeading lead="Before Cargora AI vs" hl="After Cargora AI" sub="Every repetitive step moves to the AI. Your team keeps the decisions." />
          <Compare title="Process" rows={CORE_ROWS} result={{ title: "The result", Icon: Target, items: CORE_RESULT }} />
        </div>
      </section>

      <section id="smart" className="scroll-mt-20 border-t border-slate-200 py-8">
        <div className="mx-auto max-w-[96rem] space-y-6 px-5">
          <BrandHeading lead="Cargora AI" hl="Intelligence" sub="Built-in intelligence that understands your clients, checks every detail and prevents operational errors." />
          <Compare title="Smart check" rows={SMART_ROWS} result={{ title: "What Cargora AI brings to your operations", Icon: BarChart3, items: SMART_RESULT }} />
        </div>
      </section>

      <section className="border-t border-slate-200 bg-slate-50 py-8">
        <div className="mx-auto max-w-[96rem] px-5">
          <div className="rounded-3xl bg-white p-5 shadow-sm ring-1 ring-slate-200 sm:p-6">
            <h3 className="flex items-center gap-3 text-xl font-extrabold tracking-tight text-ink sm:text-2xl">
              <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-gradient-to-br from-brand-500 to-brand-700 text-white shadow-lg shadow-brand-900/20"><Layers className="h-5 w-5" /></span>
              Client-Specific Product Description
              <span className="text-sm font-semibold text-slate-500">One item, written the way each client wants it</span>
            </h3>
            <div className="mt-4 grid gap-2.5 xl:grid-cols-2">
              {DESCRIPTION_EXAMPLES.map(([client, text]) => (
                <div key={client} className="grid gap-2 sm:grid-cols-[12rem_1fr]">
                  <p className="flex items-center gap-2.5 rounded-xl bg-brand-50 px-3 py-2 text-sm font-bold text-ink"><Building2 className="h-4 w-4 shrink-0 text-brand-600" /> {client}</p>
                  <p className="break-words rounded-xl bg-slate-50 px-3 py-2 font-mono text-xs text-slate-700 ring-1 ring-slate-200">{text}</p>
                </div>
              ))}
            </div>
          </div>
        </div>
      </section>

      <section className="border-t border-slate-200 py-8">
        <div className="mx-auto max-w-[96rem] space-y-6 px-5">
          <BrandHeading lead="Advanced Customs" hl="Operations Features" sub="Powerful tools that complete your customs operations end to end." />
          <Compare title="Feature" rows={EXTRA_ROWS} result={{ title: "The result for your team", Icon: BarChart3, items: EXTRA_RESULT }} />
        </div>
      </section>

      {/* 3. Skills */}
      <section id="skills" className="mx-auto max-w-[96rem] scroll-mt-20 px-5 py-12">
        <BrandHeading lead="Cargora AI" hl="Document Specialist Skills" sub="AI that learns and preserves your company's knowledge." />
        <p className="mx-auto mt-4 max-w-4xl text-center text-base leading-relaxed text-slate-600">
          Every CHA has different clients, branches and working practices. Cargora AI captures this valuable know-how as reusable AI Skills, learns from your team, and keeps improving over time.
        </p>
        <div className="mt-8 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {SKILLS.map(({ Icon, title, body, tone }) => (
            <div key={title} className={`flex items-start gap-4 rounded-2xl p-5 ring-1 transition hover:-translate-y-1 hover:shadow-xl hover:shadow-brand-900/10 ${TONE[tone].card} ${TONE[tone].ring}`}>
              <span className={`flex h-12 w-12 shrink-0 items-center justify-center rounded-2xl ${TONE[tone].tile}`}><Icon className="h-6 w-6" /></span>
              <div>
                <h3 className="text-lg font-bold text-ink">{title}</h3>
                <p className="mt-1 text-sm text-slate-600">{body}</p>
              </div>
            </div>
          ))}
        </div>

      </section>

      <section className="border-t border-slate-200 bg-slate-50 py-12">
        <div className="mx-auto max-w-[96rem] px-5">
        <BrandHeading as="h3" lead="From individual knowledge to" hl="company intelligence" />
        <div className="mx-auto mt-8 grid max-w-5xl items-center gap-5 md:grid-cols-[1fr_auto_1fr]">
          <div className="overflow-hidden rounded-3xl bg-white shadow-sm ring-1 ring-slate-200">
            <p className="flex items-center gap-2 bg-rose-50 px-6 py-4 font-bold text-rose-700"><XCircle className="h-5 w-5" /> Without Cargora AI Skills</p>
            <ul className="space-y-3 px-6 py-5">
              {WITHOUT_SKILLS.map((t) => (
                <li key={t} className="flex items-center gap-3 text-slate-700"><X className="h-5 w-5 shrink-0 text-rose-400" /> {t}</li>
              ))}
            </ul>
          </div>
          <ChevronsRight className="mx-auto hidden h-10 w-10 text-brand-600 md:block" aria-hidden />
          <div className="relative overflow-hidden rounded-3xl bg-gradient-to-br from-brand-700 to-ink text-white shadow-xl shadow-brand-900/30">
            <p className="flex items-center gap-2 border-b border-white/10 px-6 py-4 font-bold"><CheckCircle2 className="h-5 w-5 text-emerald-400" /> With Cargora AI Skills</p>
            <ul className="relative space-y-3 px-6 py-5">
              {WITH_SKILLS.map((t) => (
                <li key={t} className="flex items-center gap-3 text-white/90"><CheckCircle2 className="h-5 w-5 shrink-0 text-cyan-300" /> {t}</li>
              ))}
            </ul>
            <span className="pointer-events-none absolute -bottom-12 -right-12 h-28 w-48 -rotate-12 rounded-full bg-gradient-to-r from-cyan-500 via-brand-500 to-accent-500 opacity-50 blur-2xl" aria-hidden />
          </div>
        </div>
        <p className="mx-auto mt-8 flex max-w-4xl items-center justify-center gap-3 rounded-full bg-white px-6 py-3 text-center text-base font-bold text-ink ring-1 ring-brand-100">
          <Layers className="h-6 w-6 shrink-0 text-brand-600" /> Your company's knowledge stays with your company, not just with individual employees.
        </p>
        </div>
      </section>

      {/* 4. Capacity */}
      <section id="impact" className="relative scroll-mt-20 overflow-hidden bg-ink text-white">
        <div className="pointer-events-none absolute -left-40 top-0 h-[30rem] w-[30rem] rounded-full bg-brand-600/30 blur-3xl" />
        <div className="pointer-events-none absolute -right-40 bottom-0 h-[26rem] w-[26rem] rounded-full bg-accent-500/20 blur-3xl" />
        <div className="relative mx-auto max-w-[96rem] px-5 py-12">
          <div className="mx-auto max-w-3xl text-center">
            <span className="inline-flex items-center gap-2 rounded-full px-4 py-1.5 text-sm font-bold uppercase tracking-widest text-white ring-1 ring-brand-400/60"><BarChart3 className="h-4 w-4 text-sun-500" /> Business impact</span>
            <h2 className="mt-4 text-3xl font-extrabold tracking-tight sm:text-4xl sm:leading-[1.1]">
              More jobs. Same team.<br />
              <span className="bg-gradient-to-r from-accent-500 to-sun-500 bg-clip-text text-transparent">Higher profits.</span>
            </h2>
            <span className="mx-auto mt-3 block h-1 w-40 rounded-full bg-gradient-to-r from-accent-500 to-sun-500" aria-hidden />
            <p className="mt-4 text-base text-white/80 sm:text-lg">Double your team's capacity. Reduce manpower dependency. Increase profit margins.</p>
          </div>

          <div className="mt-8 grid gap-5 lg:grid-cols-3">
            {CAPACITY.map(({ Icon, label, before, after, change, bar, tone }) => {
              const t = {
                brand: { card: "from-brand-600/25 ring-brand-500/50", tile: "bg-brand-600", chip: "bg-brand-600", bar: "from-accent-500 to-sun-500" },
                cyan: { card: "from-cyan-500/20 ring-cyan-400/50", tile: "bg-cyan-600", chip: "bg-cyan-700", bar: "from-cyan-400 to-cyan-300" },
                violet: { card: "from-violet-500/25 ring-violet-400/50", tile: "bg-violet-600", chip: "bg-violet-600", bar: "from-violet-400 to-violet-300" },
              }[tone];
              return (
                <div key={label} className={`rounded-3xl bg-gradient-to-br to-white/[0.03] p-6 ring-1 transition hover:-translate-y-1 ${t.card}`}>
                  <div className="flex items-center gap-3">
                    <span className={`flex h-12 w-12 items-center justify-center rounded-xl shadow-lg shadow-ink/40 ${t.tile}`}><Icon className="h-6 w-6" /></span>
                    <p className="text-xl font-bold">{label}</p>
                  </div>
                  <div className="mt-5 flex items-end justify-between gap-3">
                    <div>
                      <span className="rounded-md bg-white/10 px-2.5 py-1 text-xs font-bold uppercase tracking-widest text-cyan-200">Before</span>
                      <p className="mt-3 text-3xl font-extrabold text-white">{before}</p>
                    </div>
                    <ArrowRight className="mb-2 h-6 w-6 shrink-0 text-cyan-300" />
                    <div className="text-right">
                      <span className={`rounded-md px-2.5 py-1 text-xs font-bold uppercase tracking-widest text-white ${t.chip}`}>With Cargora AI</span>
                      <p className="mt-3 whitespace-nowrap text-3xl font-extrabold text-accent-400">{after}</p>
                    </div>
                  </div>
                  <div className="mt-5 h-3 rounded-full bg-white/10" aria-hidden>
                    <div className={`h-3 rounded-full bg-gradient-to-r ${t.bar}`} style={{ width: `${bar}%` }} />
                  </div>
                  <p className="mt-5 inline-flex items-center gap-2 rounded-xl bg-emerald-500/15 px-3 py-2 text-sm font-bold text-white ring-1 ring-emerald-400/30">
                    <CheckCircle2 className="h-5 w-5 text-emerald-400" /> {change}
                  </p>
                </div>
              );
            })}
          </div>

          <p className="mx-auto mt-8 flex max-w-4xl flex-wrap items-center justify-center gap-3 rounded-2xl px-6 py-3 text-center text-base font-bold sm:text-lg ring-1 ring-brand-400/50">
            <Coins className="h-7 w-7 shrink-0 text-sun-500" />
            <span><span className="text-accent-400">The result:</span> Higher productivity, lower cost and higher profits, with the same team.</span>
          </p>
        </div>
      </section>

      {/* 6. Go live in 7 days */}
      <section className="border-y border-slate-200 bg-slate-50 py-12">
        <div className="mx-auto max-w-[96rem] px-5">
          <SectionTitle Icon={Rocket} title="Go Live in 7 Days" sub="One week. Ready to transform your operations." />
          <ol className="relative mt-10 grid gap-6 sm:grid-cols-2 lg:grid-cols-4">
            <div className="pointer-events-none absolute left-[12%] right-[12%] top-7 hidden h-px bg-gradient-to-r from-brand-200 via-brand-400 to-brand-200 lg:block" />
            {GO_LIVE.map(([days, activity], i) => {
              const last = i === GO_LIVE.length - 1;
              return (
                <li key={days} className="relative text-center">
                  <span className={`relative mx-auto flex h-14 w-14 items-center justify-center rounded-2xl shadow-lg ring-4 ring-slate-50 ${last ? "bg-emerald-600 text-white shadow-emerald-600/30" : "bg-white text-brand-600 shadow-brand-900/10"}`}>
                    {last ? <Rocket className="h-6 w-6" /> : <span className="text-lg font-bold">{i + 1}</span>}
                  </span>
                  <p className={`mt-4 text-xs font-bold uppercase tracking-widest ${last ? "text-emerald-700" : "text-brand-600"}`}>{days}</p>
                  <h3 className="mt-1 text-base font-semibold text-ink">{activity}</h3>
                </li>
              );
            })}
          </ol>
        </div>
      </section>

      {/* 7. Security */}
      <section className="mx-auto max-w-[96rem] px-5 py-12">
        <SectionTitle Icon={Lock} title="Enterprise-Grade Data Security" sub="Your data. Your control. Secure by design." />
        <div className="mt-8 grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
          {SECURITY.map(({ Icon, title, body }) => (
            <div key={title} className="rounded-2xl bg-white p-5 ring-1 ring-slate-200">
              <span className="flex h-11 w-11 items-center justify-center rounded-xl bg-emerald-50 text-emerald-600"><Icon className="h-5 w-5" /></span>
              <h3 className="mt-4 font-semibold text-ink">{title}</h3>
              <p className="mt-1 text-sm text-slate-600">{body}</p>
            </div>
          ))}
        </div>
      </section>

      {/* 8. Pricing */}
      <section id="pricing" className="scroll-mt-20 border-t border-slate-200 bg-slate-50 py-10">
        <div className="mx-auto max-w-[96rem] px-5">
          <SectionTitle Icon={IndianRupee} title="Cargora AI Pricing" sub="A platform plan plus the pages you process." />

          <p className="mt-8 text-sm font-bold uppercase tracking-widest text-ink">1. Platform fee · choose a plan</p>
          <div className="mt-4 grid gap-5 sm:grid-cols-2 lg:grid-cols-4">
            {PLANS.map(({ name, month, billed, saving, best }) => (
              <div key={name} className={`relative rounded-3xl p-6 ${best ? "bg-gradient-to-br from-brand-600 to-ink text-white shadow-xl shadow-brand-900/20" : "bg-white ring-1 ring-slate-200"}`}>
                {best && <span className="absolute right-5 top-5 rounded-full bg-accent-500 px-2.5 py-0.5 text-xs font-bold text-white">Best value</span>}
                <p className={`text-sm font-semibold ${best ? "text-cyan-200" : "text-brand-600"}`}>{name}</p>
                <p className="mt-2 text-3xl font-extrabold tracking-tight xl:text-4xl">{month}<span className={`text-base font-medium ${best ? "text-white/70" : "text-slate-500"}`}> /month</span></p>
                <p className={`mt-2 text-sm ${best ? "text-white/80" : "text-slate-600"}`}>{billed}</p>
                <p className={`mt-3 text-sm font-semibold ${best ? "text-accent-300" : "text-emerald-700"}`}>{saving ? `Save ${saving}` : "No commitment"}</p>
              </div>
            ))}
          </div>

          <div className="mt-5 grid gap-5 lg:grid-cols-2">
            <div className="rounded-3xl bg-white p-6 ring-1 ring-slate-200">
              <p className="text-sm font-bold uppercase tracking-widest text-ink">2. Usage · pay only for pages processed</p>
              <div className="mt-4 divide-y divide-slate-100 rounded-2xl ring-1 ring-slate-200">
                {[["First 50,000 pages a month", "Ask for a quote"], ["Above 50,000 pages a month", "Ask for a quote"]].map(([tier, rate]) => (
                  <div key={tier} className="flex items-center justify-between gap-4 px-4 py-3">
                    <span className="flex items-center gap-2 text-slate-700"><FileText className="h-4 w-4 text-brand-600" /> {tier}</span>
                    <span className="text-sm font-semibold text-ink">{rate}</span>
                  </div>
                ))}
              </div>
              <p className="mt-3 text-xs text-slate-500">GST extra. A monthly GST invoice, with your usage visible any time.</p>
            </div>
            <div className="rounded-3xl bg-white p-6 ring-1 ring-slate-200">
              <p className="text-sm font-bold uppercase tracking-widest text-ink">RPA integration · server requirement</p>
              <p className="mt-4 text-slate-600">If your ERP does not support API integration, the client provides one dedicated server for RPA-based automation.</p>
              <p className="mt-4 flex items-center gap-3 rounded-2xl bg-brand-50 p-4 ring-1 ring-brand-100">
                <Server className="h-6 w-6 shrink-0 text-brand-600" />
                <span><span className="text-xl font-bold text-ink">₹2,264</span><span className="text-sm text-slate-600"> /month estimated, including GST</span></span>
              </p>
              <p className="mt-3 text-sm text-slate-600">No additional RPA server needed for API-based integration.</p>
            </div>
          </div>
        </div>
      </section>

      {/* 9. Customer success */}
      <section id="story" className="mx-auto max-w-[96rem] scroll-mt-20 px-5 py-12">
        <SectionTitle Icon={Building2} title="Customer Success Story" sub="Proven in real customs operations." />
        <div className="relative mt-8 overflow-hidden rounded-3xl bg-gradient-to-br from-brand-600 via-brand-700 to-ink p-8 text-white sm:p-10">
          <div className="pointer-events-none absolute -bottom-24 -right-24 h-80 w-80 rounded-full bg-cyan-400/20 blur-3xl" />
          <div className="relative grid gap-10 lg:grid-cols-[1.3fr_1fr] lg:items-center">
            <div>
              {/* 4S logo (customer's permission needed): frontend/public/customers/4s-logo.png - hidden until the file is there */}
              <span className="inline-flex rounded-2xl bg-white px-5 py-3 shadow-lg shadow-ink/30">
                <img src="/customers/4s-logo.png" alt="4S Logisticsolutions" className="h-16 w-auto" onError={(e) => { (e.currentTarget.parentElement as HTMLElement).style.display = "none"; }} />
              </span>
              <p className="mt-6 text-3xl font-extrabold leading-tight sm:text-4xl">Cargora AI is live at <span className="text-accent-300">4S Logistics</span>, Chennai.</p>
              <p className="mt-4 max-w-2xl text-white/80">
                Automating shipment document processing, validation and ERP entry. Connected to Live IMPEX by
                RPA (UI automation), with no ERP API.
              </p>
              <p className="mt-4 font-semibold text-accent-300">Proven in real customs operations. Ready to scale.</p>
              <a href="/case-studies/4s.html" className="mt-6 inline-flex items-center gap-2 font-semibold text-white hover:text-cyan-200">
                Read the 4S case study <ArrowRight className="h-4 w-4" />
              </a>
            </div>
            <div className="grid grid-cols-2 gap-3">
              {STORY.map(([v, l]) => (
                <div key={l} className="rounded-2xl bg-white/10 p-5 ring-1 ring-white/15">
                  <p className="text-2xl font-bold sm:text-3xl">{v}</p>
                  <p className="mt-1 text-sm text-white/70">{l}</p>
                </div>
              ))}
            </div>
          </div>
        </div>
      </section>

      {/* 10. Who it is for */}
      <section className="border-t border-slate-200 bg-slate-50 py-10">
        <div className="mx-auto max-w-[96rem] px-5">
          <SectionTitle Icon={Users} title="Who Can Use Cargora AI?" sub="Built for Customs House Agents." />
          <div className="mt-6 flex flex-wrap justify-center gap-3">
            {["Customs House Agents (CHAs)"].map((w) => (
              <span key={w} className="inline-flex items-center gap-2 rounded-full bg-white px-5 py-2.5 font-medium text-ink ring-1 ring-slate-200">
                <Users className="h-4 w-4 text-brand-600" /> {w}
              </span>
            ))}
          </div>
          <div className="mx-auto mt-6 flex max-w-2xl flex-wrap justify-center gap-3">
            {[{ Icon: Plane, l: "Air Import" }, { Icon: Plane, l: "Air Export" }, { Icon: Ship, l: "Sea Import" }, { Icon: Ship, l: "Sea Export" }].map(({ Icon, l }) => (
              <span key={l} className="inline-flex items-center gap-2 rounded-full bg-brand-600 px-5 py-2.5 font-semibold text-white">
                <Icon className="h-4 w-4" /> {l}
              </span>
            ))}
          </div>
        </div>
      </section>

      {/* 11. Final call to action */}
      <section id="contact" className="scroll-mt-20 px-5 py-12">
        <div className="relative mx-auto max-w-5xl overflow-hidden rounded-[2rem] bg-ink px-6 py-12 text-center text-white sm:px-16">
          <div className="pointer-events-none absolute inset-0 bg-[linear-gradient(to_right,var(--color-white)_1px,transparent_1px),linear-gradient(to_bottom,var(--color-white)_1px,transparent_1px)] bg-[size:48px_48px] opacity-[0.04]" />
          <div className="pointer-events-none absolute left-1/2 top-0 h-64 w-[40rem] -translate-x-1/2 rounded-full bg-brand-600/40 blur-3xl" />
          <div className="relative">
            <h2 className="text-3xl font-bold tracking-tight sm:text-4xl">Ready to transform your customs operations?</h2>
            <p className="mx-auto mt-5 max-w-2xl text-lg text-white/80">
              See Cargora AI in action with a personalised 30-minute demo. Discover how your team can process
              more shipments, reduce manual work and improve profit margins.
            </p>
            <Button variant="accent" onClick={goDemo} className="mt-7 h-12 px-8 text-base">
              <CalendarCheck className="h-5 w-5" /> Book a 30-minute demo
            </Button>
            <div className="mt-8">
              <ContactLinks />
            </div>
            <p className="mt-8 text-sm font-semibold text-white/60">Let's automate your next shipment!</p>
          </div>
        </div>
      </section>

      <footer className="border-t border-slate-200 bg-slate-50">
        <div className="mx-auto grid max-w-[96rem] gap-10 px-5 py-14 sm:grid-cols-2 lg:grid-cols-[1.4fr_0.8fr_1.1fr_1.1fr]">
          <div>
            <a href="/" aria-label="Cargora AI home" onClick={(e) => { e.preventDefault(); window.scrollTo({ top: 0, behavior: "smooth" }); }} className="inline-flex"><BrandLogo size={40} /></a>
            <p className="mt-4 max-w-sm text-sm leading-relaxed text-slate-500">Cargora AI, an AI Customs Clearance Workforce by {COMPANY}.</p>
            <a href="https://cargora.axioralabs.ai/" className="mt-4 inline-flex items-center gap-1.5 text-sm font-medium text-brand-700 hover:text-brand-800"><Globe className="h-4 w-4" /> cargora.axioralabs.ai</a>
          </div>
          <div className="text-sm">
            <p className="text-xs font-semibold uppercase tracking-wider text-ink">Product</p>
            <ul className="mt-4 space-y-2.5 text-slate-500">
              <li><a href="#compare" className="hover:text-brand-700">How It Works</a></li>
              <li><a href="#skills" className="hover:text-brand-700">Cargora AI Skills</a></li>
              <li><a href="#pricing" className="hover:text-brand-700">Pricing</a></li>
              <li><a href="/why-cargora.html" className="hover:text-brand-700">Why Cargora AI</a></li>
              <li><a href="/case-studies/4s.html" className="hover:text-brand-700">4S case study</a></li>
              <li><a href="/privacy.html" className="hover:text-brand-700">Privacy Policy</a></li>
              <li><a href="/terms.html" className="hover:text-brand-700">Terms of Service</a></li>
            </ul>
          </div>
          <div className="text-sm">
            <p className="text-xs font-semibold uppercase tracking-wider text-ink">Contact</p>
            <ul className="mt-4 space-y-3 text-slate-500">
              <li><a href={PHONE_LINK} className="inline-flex items-center gap-2 hover:text-brand-700"><Phone className="h-4 w-4 shrink-0" /> Call {PHONE}</a></li>
              <li><a href={WHATSAPP_LINK} target="_blank" rel="noreferrer" className="inline-flex items-center gap-2 hover:text-brand-700"><MessageCircle className="h-4 w-4 shrink-0" /> WhatsApp {PHONE}</a></li>
              <li><a href={`mailto:${EMAIL}`} className="inline-flex items-center gap-2 hover:text-brand-700"><Mail className="h-4 w-4 shrink-0" /> {EMAIL}</a></li>
              <li><address className="flex gap-2 not-italic"><MapPin className="mt-0.5 h-4 w-4 shrink-0" /><span>{ADDRESS.map((l) => <span key={l} className="block">{l}</span>)}</span></address></li>
              <li className="rounded-lg border border-slate-200 bg-white px-3 py-2.5 text-xs leading-relaxed">
                Cargora AI notifications come from <a href={NOTIFY_LINK} className="whitespace-nowrap font-semibold text-ink hover:text-brand-700">{NOTIFY_PHONE}</a>
              </li>
            </ul>
          </div>
          <div className="text-sm">
            <p className="text-xs font-semibold uppercase tracking-wider text-ink">Company</p>
            <div className="mt-4 space-y-3 text-slate-500">
              <p className="font-medium text-slate-700">{COMPANY}</p>
              <p className="inline-flex items-center gap-2"><FileText className="h-4 w-4 shrink-0" /> GSTIN: <span className="font-mono font-medium text-slate-700">{GSTIN}</span></p>
              <address className="flex gap-2 not-italic"><Building2 className="mt-0.5 h-4 w-4 shrink-0" /><span>
                <span className="block font-medium text-slate-600">Registered office</span>
                {REGISTERED_OFFICE.map((l) => <span key={l} className="block">{l}</span>)}
              </span></address>
            </div>
          </div>
        </div>
        <div className="border-t border-slate-200">
          <div className="mx-auto flex max-w-[96rem] flex-col items-center justify-between gap-2 px-5 py-5 text-xs text-slate-400 sm:flex-row">
            <p>© {new Date().getFullYear()} {COMPANY}. All rights reserved.</p>
            <p className="flex flex-wrap items-center justify-center gap-x-4 gap-y-1">
              <a href="/privacy.html" className="font-medium text-slate-500 hover:text-brand-700">Privacy Policy</a>
              <a href="/terms.html" className="font-medium text-slate-500 hover:text-brand-700">Terms of Service</a>
              <span>GSTIN {GSTIN}</span>
              <a href="/login" className="inline-flex items-center gap-1 font-medium text-slate-500 hover:text-brand-700"><LogIn className="h-3.5 w-3.5" /> Login</a>
            </p>
          </div>
        </div>
      </footer>
    </div>
  );
}

