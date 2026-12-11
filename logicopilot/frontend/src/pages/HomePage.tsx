import { useEffect, type ComponentType, type ReactNode } from "react";
import { Navigate, useNavigate } from "react-router-dom";
import {
  AlertTriangle,
  Mail,
  MapPin,
  ArrowRight,
  ArrowRightLeft,
  BarChart3,
  Bell,
  Bot,
  Brain,
  Briefcase,
  Building2,
  CalendarCheck,
  Check,
  CheckCircle2,
  Database,
  FileText,
  Globe,
  Home,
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
  ThumbsUp,
  Trash2,
  TrendingUp,
  UserCheck,
  Users,
  X,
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
// team = a step the operator does: its "after" cell is bold, in the accent colour.
type Row = [process: string, before: string, after: string, team?: boolean];

const PHONE = "70122 65395";
const PHONE_LINK = "tel:+917012265395";
const WHATSAPP_LINK = "https://wa.me/917012265395";
const DEMO_LINK = "/why-cargora.html#demo";
const COMPANY = "AXIORA LABS AI (OPC) PRIVATE LIMITED";
const EMAIL = "sales@axioralabs.ai";
// The office - also in index.html's structured data and the footers of why-cargora.html and 4s.html.
const ADDRESS = ["Workvilla, 110/1 Arcade Centre", "Mahatma Gandhi Road, Nungambakkam", "Chennai 600034"];

const CORE_ROWS: Row[] = [
  ["Pre-alert email", "Manually check emails", "AI automatically receives emails"],
  ["Document download", "Manually download attachments", "AI automatically collects documents"],
  ["Document sorting", "Manually identify and group documents", "AI classifies and organises documents"],
  ["Data entry", "Manually enter shipment details", "AI extracts shipment data"],
  ["Data validation", "Manually cross-check documents", "AI validates across documents"],
  ["Error identification", "Manual checking", "AI highlights discrepancies"],
  ["ERP entry", "Operator manually enters data", "AI prepares and submits data to ERP"],
  ["Checklist preparation", "Manually prepare checklist", "AI generates checklist"],
  ["Final review", "Repeated manual verification", "Operator performs the final review and corrections.", true],
  ["Client communication", "Manually send checklist", "Operator reviews, approves and sends it to the client.", true],
];

const SMART_ROWS: Row[] = [
  ["Customer-specific CTH dump", "Operators search each customer's CTH reference dump by hand.", "Upload the customer's CTH dump once. AI searches by part code and description and fills the Dump CTH Number."],
  ["Product description formatting", "Operators combine part number, description, purpose and batch for every item. The format varies by client and branch.", "Cargora AI builds every item's description from the invoice, in each client's configured format."],
  ["Missing document detection", "Manually check that every mandatory document has arrived.", "AI identifies missing documents and alerts operators."],
  ["Duplicate job detection", "Risk of a duplicate job when a pre-alert is received again.", "AI identifies repeat pre-alerts and stops duplicate jobs."],
  ["Cross-document verification", "Manually compare invoice, packing list, BL and other documents.", "AI cross-checks the documents and highlights mismatches."],
  ["Client-specific instructions", "Operators remember different instructions for each client.", "Cargora AI Skills apply the approved client-specific instructions automatically."],
  ["Audit trail", "Manually track who changed or verified shipment details.", "A record of job processing, changes and approvals."],
];

const EXTRA_ROWS: Row[] = [
  ["E-Docket", "Handwrite or type the job docket.", "E-Docket filled from the job data, ready to print."],
  ["Printing", "Collect and print documents one by one.", "One-click or automatic office printing: E-Docket, cross-verification sheet and all documents in order."],
  ["Bond notice / bond documents", "Prepare Note for Order, Transfer Form and Space Certificate by hand.", "The complete bond pack filled from the job and the warehouse master, ready to print."],
  ["Ex-Bond mails", "Sort Ex-Bond approvals out of the pre-alert inbox by hand.", "AI recognises Ex-Bond mails and keeps them out of new jobs."],
  ["Customer document retrieval", "Search old emails and folders when a customer asks for documents.", "Shipment documents classified and stored in the customer's own AWS S3 or Google Drive, easy to find and share."],
];

const DESCRIPTION_EXAMPLES: [client: string, text: string][] = [
  ["Flextronics", "(CIS1-12-5995-01)RESISTOR-RES 604 OHM 1% 1/10W 0402"],
  ["Flextronics (another branch)", "(RILS-6600001086)Integrated Circuit-IC-BUCK… (Parts for Mfg of gaining access to internet Set top Box)"],
  ["Vestas", "29226599 CABLE -400-18-W1 (PARTS FOR WIND TURBINE GENERATOR)"],
  ["Yuzhan", "[1A31L3R00-000-GA][4500001206][DISPLAY ASSY](FOR MANUFACTURING OF MOBILE PHONE DISPLAY ASSEMBLY)"],
];

const SKILLS: { Icon: Icon; title: string; body: string }[] = [
  { Icon: Mic, title: "Teach AI", body: "Give instructions by voice or text. Cargora AI turns them into Skills." },
  { Icon: UserCheck, title: "Learn from corrections", body: "Spots repeated operator corrections and suggests new Skills." },
  { Icon: Database, title: "Learn from ERP", body: "Compares AI-prepared data with the final ERP data and finds the differences." },
  { Icon: Layers, title: "Client-specific", body: "Apply a Skill to one client, branch or shipment type, or across the company." },
  { Icon: ShieldCheck, title: "You stay in control", body: "Review, approve and switch on Skills. Turn them off any time." },
  { Icon: TrendingUp, title: "Continuous learning", body: "Every approved Skill improves future jobs and cuts manual corrections." },
];

const WITHOUT_SKILLS = ["Knowledge stays with employees", "Repeated corrections", "Depends on experienced staff", "Different working practices"];
const WITH_SKILLS = ["Knowledge stays with the company", "Skills reused automatically", "Less dependency on individuals", "Consistent processing"];

// before / after bar widths are % of the card's bar track
const CAPACITY: { Icon: Icon; label: string; before: string; after: string; change: string; beforeW: number; afterW: number }[] = [
  { Icon: TrendingUp, label: "Monthly jobs", before: "5,000", after: "7,500–9,000", change: "Up to 80% more jobs", beforeW: 55, afterW: 100 },
  { Icon: Users, label: "Document specialists", before: "100", after: "50", change: "Half the manual effort", beforeW: 100, afterW: 50 },
  { Icon: Building2, label: "Office & infrastructure", before: "Same", after: "Same", change: "No new space or systems", beforeW: 100, afterW: 100 },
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

function Eyebrow({ children, light = false }: { children: ReactNode; light?: boolean }) {
  return (
    <span className={`inline-flex items-center gap-2 rounded-full px-3 py-1 text-xs font-semibold uppercase tracking-widest ring-1 ${light ? "bg-white/10 text-cyan-200 ring-white/15" : "bg-brand-50 text-brand-700 ring-brand-100"}`}>
      {children}
    </span>
  );
}

// The one heading style for every section: an icon tile and a bold title in the brand gradient,
// with an optional dark line under it.
function SectionTitle({ Icon, title, sub }: { Icon: Icon; title: ReactNode; sub?: ReactNode }) {
  return (
    <div className="mx-auto max-w-4xl text-center">
      <h2 className="flex flex-wrap items-center justify-center gap-3 text-3xl font-extrabold tracking-tight sm:text-5xl sm:leading-tight">
        <span className="flex h-12 w-12 shrink-0 items-center justify-center rounded-xl bg-gradient-to-br from-brand-600 to-cyan-500 text-white shadow-lg shadow-brand-900/20"><Icon className="h-6 w-6" /></span>
        <span className="bg-gradient-to-r from-brand-600 via-brand-500 to-cyan-500 bg-clip-text text-transparent">{title}</span>
      </h2>
      {sub && <p className="mt-4 text-xl font-bold text-ink sm:text-2xl">{sub}</p>}
    </div>
  );
}

// An illustration of the product drawn with page elements: sample values, not a screenshot.
function ProductWindow() {
  const stats: { Icon: Icon; n: string; label: string; tone: string }[] = [
    { Icon: Briefcase, n: "42", label: "New jobs", tone: "text-brand-600 bg-brand-50" },
    { Icon: UserCheck, n: "28", label: "To approve", tone: "text-amber-600 bg-amber-50" },
    { Icon: CheckCircle2, n: "66", label: "ERP submitted", tone: "text-emerald-600 bg-emerald-50" },
    { Icon: AlertTriangle, n: "7", label: "Alerts", tone: "text-rose-600 bg-rose-50" },
  ];
  const jobs: { no: string; Icon: Icon; mode: string; ref: string; who: string; status: string; tone: string }[] = [
    { no: "CJ-14872", Icon: Ship, mode: "Sea Import", ref: "BL MSKU 4471203", who: "ABC Industries", status: "Checklist ready", tone: "bg-amber-50 text-amber-700 ring-amber-200" },
    { no: "CJ-14871", Icon: Plane, mode: "Air Import", ref: "HAWB 4711987", who: "Global Traders", status: "ERP submitted", tone: "bg-emerald-50 text-emerald-700 ring-emerald-200" },
    { no: "CJ-14870", Icon: Ship, mode: "Sea Import", ref: "BL TGHU 8812045", who: "Prime Components", status: "Documents checked", tone: "bg-brand-50 text-brand-700 ring-brand-200" },
    { no: "CJ-14869", Icon: Plane, mode: "Air Export", ref: "INV EX-014838", who: "Southern Exports", status: "Approved", tone: "bg-cyan-50 text-cyan-700 ring-cyan-200" },
  ];
  const menu: { Icon: Icon; label: string }[] = [
    { Icon: Home, label: "Dashboard" },
    { Icon: Briefcase, label: "Jobs" },
    { Icon: Brain, label: "Skills" },
    { Icon: Bell, label: "Alerts" },
    { Icon: BarChart3, label: "Insights" },
    { Icon: Database, label: "Masters" },
  ];
  return (
    <div className="overflow-hidden rounded-2xl bg-white shadow-2xl shadow-brand-900/20 ring-1 ring-slate-900/10" aria-hidden>
      <div className="flex items-center gap-2 border-b border-slate-200 bg-slate-50 px-4 py-2.5">
        <span className="h-3 w-3 rounded-full bg-rose-300" />
        <span className="h-3 w-3 rounded-full bg-amber-300" />
        <span className="h-3 w-3 rounded-full bg-emerald-300" />
        <span className="ml-3 rounded-md bg-white px-3 py-0.5 text-xs text-slate-400 ring-1 ring-slate-200">cargora.axioralabs.ai</span>
      </div>
      <div className="flex text-left">
        <div className="hidden w-44 shrink-0 flex-col gap-1 bg-ink p-3 text-white/75 md:flex">
          <p className="mb-3 flex items-center gap-2 px-2 pt-1 text-sm font-bold text-white"><Sparkles className="h-4 w-4 text-accent-300" /> Cargora AI</p>
          {menu.map(({ Icon, label }, i) => (
            <span key={label} className={`flex items-center gap-2 rounded-lg px-2.5 py-2 text-sm ${i === 0 ? "bg-white/10 text-white" : ""}`}>
              <Icon className="h-4 w-4" /> {label}
            </span>
          ))}
        </div>
        <div className="min-w-0 flex-1 bg-slate-50/60 p-4 sm:p-5">
          <div className="flex items-center justify-between">
            <p className="text-base font-semibold text-ink">Operations overview</p>
            <span className="rounded-md bg-white px-2.5 py-1 text-xs text-slate-500 ring-1 ring-slate-200">All shipment types</span>
          </div>
          <div className="mt-4 grid grid-cols-2 gap-3 lg:grid-cols-4">
            {stats.map(({ Icon, n, label, tone }) => (
              <div key={label} className="rounded-xl bg-white p-3 ring-1 ring-slate-200">
                <span className={`flex h-8 w-8 items-center justify-center rounded-lg ${tone}`}><Icon className="h-4 w-4" /></span>
                <p className="mt-2 text-xl font-bold text-ink">{n}</p>
                <p className="text-xs text-slate-500">{label}</p>
              </div>
            ))}
          </div>
          <div className="mt-4 overflow-hidden rounded-xl bg-white ring-1 ring-slate-200">
            <p className="border-b border-slate-100 px-4 py-2.5 text-sm font-semibold text-ink">Recent jobs</p>
            {jobs.map(({ no, Icon, mode, ref, who, status, tone }) => (
              <div key={no} className="grid grid-cols-[5rem_1fr_auto] items-center gap-3 border-b border-slate-100 px-4 py-2.5 text-xs text-slate-600 last:border-0 lg:grid-cols-[5rem_7rem_7.5rem_1fr_auto]">
                <span className="font-semibold text-ink">{no}</span>
                <span className="flex items-center gap-1.5"><Icon className="h-3.5 w-3.5 text-brand-600" />{mode}</span>
                <span className="hidden lg:block">{ref}</span>
                <span className="hidden truncate lg:block">{who}</span>
                <span className={`rounded-full px-2 py-0.5 font-semibold ring-1 ${tone}`}>{status}</span>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}

function FloatCard({ className, Icon, tone, title, body }: { className: string; Icon: Icon; tone: string; title: string; body: string }) {
  return (
    <div className={`absolute hidden w-64 items-start gap-3 rounded-xl bg-white p-3.5 text-left shadow-xl shadow-brand-900/10 ring-1 ring-slate-200 lg:flex ${className}`} aria-hidden>
      <span className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-lg ${tone}`}><Icon className="h-5 w-5" /></span>
      <div>
        <p className="text-sm font-semibold text-ink">{title}</p>
        <p className="text-xs text-slate-500">{body}</p>
      </div>
    </div>
  );
}

// Before / after list drawn as a grid (a marketing page, not a data table): one card per
// process on phones, three columns from md up.
// A heading above one of the before / after lists: bold, in the brand gradient.
function GroupHeading({ Icon, children }: { Icon: Icon; children: ReactNode }) {
  return (
    <h3 className="flex items-center justify-center gap-3 pt-10 text-center text-3xl font-extrabold tracking-tight sm:text-4xl">
      <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-gradient-to-br from-brand-600 to-cyan-500 text-white shadow-lg shadow-brand-900/20"><Icon className="h-6 w-6" /></span>
      <span className="bg-gradient-to-r from-brand-600 via-brand-500 to-cyan-500 bg-clip-text text-transparent">{children}</span>
    </h3>
  );
}

function Compare({ title, rows }: { title: string; rows: Row[] }) {
  return (
    <div className="overflow-hidden rounded-3xl bg-white ring-1 ring-slate-200">
      <div className="hidden grid-cols-[1fr_1.3fr_1.5fr] gap-4 border-b border-slate-200 bg-slate-50 px-6 py-3 text-xs font-bold uppercase tracking-widest md:grid">
        <span className="text-ink">{title}</span>
        <span className="text-rose-600">Before Cargora AI</span>
        <span className="text-emerald-700">After Cargora AI</span>
      </div>
      <p className="border-b border-slate-200 bg-slate-50 px-5 py-3 text-xs font-bold uppercase tracking-widest text-ink md:hidden">{title}</p>
      {rows.map(([process, before, after, team]) => (
        <div key={process} className="grid gap-2 border-b border-slate-100 px-5 py-4 last:border-0 md:grid-cols-[1fr_1.3fr_1.5fr] md:gap-4 md:px-6">
          <p className="font-semibold text-ink">{process}</p>
          <p className="flex items-start gap-2 text-sm text-slate-500"><X className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" /> {before}</p>
          <p className={`flex items-start gap-2 text-sm ${team ? "font-bold text-accent-600" : "text-slate-700"}`}>{team ? <UserCheck className="mt-0.5 h-4 w-4 shrink-0 text-accent-500" /> : <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600" />} {after}</p>
        </div>
      ))}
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

export function HomePage() {
  const { user } = useAuth();
  const navigate = useNavigate();
  // The search title (index.html) belongs to this page only; the app's tabs just say "Cargora AI".
  useEffect(() => {
    document.title = "Cargora AI | AI Customs Clearance Software for Customs Brokers";
    return () => { document.title = "Cargora AI"; };
  }, []);
  if (user) return <Navigate to={ROLE_HOME[user.role]} replace />;

  return (
    <div className="min-h-svh overflow-x-clip bg-white text-ink antialiased">
      {/* Top bar */}
      <header className="sticky top-0 z-30 border-b border-slate-200/70 bg-white/80 backdrop-blur-xl">
        <div className="mx-auto flex h-20 max-w-7xl items-center justify-between gap-4 px-5">
          <div className="flex items-center gap-4">
            <a href="/" aria-label="Cargora AI home" onClick={(e) => { e.preventDefault(); window.scrollTo({ top: 0, behavior: "smooth" }); }} className="inline-flex"><BrandLogo size={64} /></a>
          </div>
          <nav className="hidden items-center gap-0.5 text-sm font-medium text-slate-600 xl:flex">
            {[["#compare", "How It Works"], ["#skills", "Cargora AI Skills"], ["#impact", "Business Impact"], ["#erp", "ERP Integration"], ["#pricing", "Pricing"], ["#story", "Customer Success"]].map(([href, label]) => (
              <a key={href} href={href} className="whitespace-nowrap rounded-lg px-2.5 py-2 hover:bg-slate-100 hover:text-ink">{label}</a>
            ))}
          </nav>
          <div className="flex items-center gap-2">
            <Button variant="ghost" size="sm" onClick={() => navigate("/login")}>
              <LogIn className="h-4 w-4" /> Login
            </Button>
            <Button size="sm" onClick={goDemo} className="hidden whitespace-nowrap sm:inline-flex">Book a demo</Button>
          </div>
        </div>
      </header>

      {/* 1. Hero */}
      <section className="relative">
        <div className="pointer-events-none absolute inset-0 bg-[linear-gradient(to_right,var(--color-slate-200)_1px,transparent_1px),linear-gradient(to_bottom,var(--color-slate-200)_1px,transparent_1px)] bg-[size:56px_56px] opacity-60 [mask-image:radial-gradient(ellipse_70%_55%_at_50%_0%,black,transparent)]" />
        <div className="pointer-events-none absolute left-1/2 top-[-12rem] h-[34rem] w-[60rem] -translate-x-1/2 rounded-full bg-gradient-to-r from-brand-200 via-cyan-100 to-accent-100 opacity-60 blur-3xl" />

        <div className="relative mx-auto max-w-7xl px-5 pb-8 pt-16 text-center sm:pt-24">
          <a href="#story" className="inline-flex items-center gap-2 rounded-full bg-white py-1 pl-1 pr-3 text-sm font-medium text-slate-700 shadow-sm ring-1 ring-slate-200 hover:ring-brand-300">
            <span className="rounded-full bg-accent-500 px-2.5 py-0.5 text-xs font-bold text-white">Live</span>
            At 4S Logistics, Chennai · 7,500+ shipment jobs a month
            <ArrowRight className="h-4 w-4 text-slate-400" />
          </a>

          <p className="mt-7 text-sm font-semibold uppercase tracking-widest text-brand-600">Cargora AI · An AI Customs Clearance Workforce</p>
          <h1 className="mx-auto mt-3 max-w-4xl text-4xl font-extrabold tracking-tight text-ink sm:text-6xl sm:leading-[1.05]">
            From pre-alert to client checklist in{" "}
            <span className="bg-gradient-to-r from-brand-600 via-brand-500 to-cyan-500 bg-clip-text text-transparent">just 10 minutes.</span>
          </h1>

          <p className="mx-auto mt-6 max-w-2xl text-lg leading-relaxed text-slate-600 sm:text-xl">
            AI does the heavy lifting.{" "}
            <span className="font-semibold text-ink">Your team reviews, approves and sends the checklist to the client.</span>
          </p>

          {/* ERP - right under the subtitle */}
          <div id="erp" className="mx-auto mt-10 max-w-5xl scroll-mt-24 text-left">
            <div className="text-center">
              <span className="inline-flex items-center gap-2 rounded-full bg-accent-500 px-4 py-1.5 text-sm font-bold uppercase tracking-widest text-white shadow-md shadow-accent-500/30">
                <Plug className="h-4 w-4" /> Works with your existing ERP
              </span>
              <p className="mt-4 text-2xl font-bold text-ink sm:text-3xl">Keep your ERP. Add Cargora AI's intelligence.</p>
            </div>
            <div className="mt-6 grid gap-4 md:grid-cols-2">
              <div className="rounded-2xl bg-gradient-to-br from-brand-50 to-white p-6 ring-1 ring-brand-100">
                <div className="flex items-center gap-3">
                  <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-brand-600 text-white"><MousePointerClick className="h-5 w-5" /></span>
                  <h3 className="text-xl font-bold text-ink">No API required</h3>
                </div>
                <p className="mt-3 text-slate-600">Cargora AI uses intelligent RPA to work with your existing ERP through its own screens, just like an operator.</p>
              </div>
              <div className="rounded-2xl bg-white p-6 ring-1 ring-slate-200">
                <div className="flex items-center gap-3">
                  <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-cyan-50 text-cyan-700"><Plug className="h-5 w-5" /></span>
                  <h3 className="text-xl font-bold text-ink">API integration</h3>
                </div>
                <p className="mt-3 text-slate-600">Connect Cargora AI directly with your ERP for seamless data exchange.</p>
              </div>
            </div>
            <p className="mt-5 text-center font-semibold text-ink">No ERP replacement. No major system changes. Just smarter operations with Cargora AI.</p>
          </div>

          <div className="mt-9 flex flex-wrap justify-center gap-3">
            <Button onClick={goDemo} className="h-12 px-7 text-base">
              <CalendarCheck className="h-5 w-5" /> Book a 30-minute demo
            </Button>
            <Button variant="secondary" onClick={() => document.getElementById("compare")?.scrollIntoView({ behavior: "smooth" })} className="h-12 px-7 text-base">
              <Play className="h-5 w-5" /> Before & after Cargora AI
            </Button>
          </div>

          <div className="mt-6 flex flex-wrap justify-center gap-x-6 gap-y-2 text-sm text-slate-500">
            {["More jobs, same team", "Works with your ERP", "No API needed", "Live in 7 days"].map((t) => (
              <span key={t} className="flex items-center gap-1.5"><Check className="h-4 w-4 text-emerald-600" /> {t}</span>
            ))}
          </div>

          <div className="relative mx-auto mt-16 max-w-5xl">
            <div className="pointer-events-none absolute -inset-6 rounded-[2rem] bg-gradient-to-b from-brand-200/70 via-cyan-100/50 to-transparent blur-2xl" />
            <div className="relative">
              <ProductWindow />
              <FloatCard className="-right-20 top-14" Icon={Bot} tone="bg-brand-50 text-brand-600" title="Checklist prepared by AI" body="CJ-14872 · 38 fields filled, 0 mismatches" />
              <FloatCard className="-right-16 -bottom-8" Icon={ThumbsUp} tone="bg-emerald-50 text-emerald-600" title="Approved by operator" body="Checklist sent to the client" />
              <FloatCard className="-left-24 bottom-8" Icon={Brain} tone="bg-accent-50 text-accent-500" title="Skill applied" body="Client's description format, Chennai branch" />
            </div>
          </div>
        </div>

        <p className="relative mx-auto max-w-7xl px-5 pb-16 pt-6 text-center text-sm text-slate-500">
          Built for Customs House Agents (CHAs) · Air and Sea · Import and Export
        </p>
      </section>

      {/* 2. Before vs after */}
      <section id="compare" className="scroll-mt-20 border-t border-slate-200 bg-slate-50 py-24">
        <div className="mx-auto max-w-7xl space-y-8 px-5">
          <SectionTitle Icon={ArrowRightLeft} title="Before Cargora AI vs After Cargora AI" sub="Every repetitive step moves to the AI. Your team keeps the decisions." />
          <Compare title="Process" rows={CORE_ROWS} />
          <GroupHeading Icon={ShieldCheck}>Smart checks</GroupHeading>
          <Compare title="Check" rows={SMART_ROWS} />

          <div className="rounded-3xl bg-white p-6 ring-1 ring-slate-200 sm:p-8">
            <h3 className="text-xl font-bold text-ink">Client-Specific Product Description</h3>
            <div className="mt-5 divide-y divide-slate-100 rounded-2xl ring-1 ring-slate-200">
              {DESCRIPTION_EXAMPLES.map(([client, text]) => (
                <div key={client} className="grid gap-1 px-4 py-3 sm:grid-cols-[14rem_1fr] sm:gap-4">
                  <p className="text-sm font-semibold text-ink">{client}</p>
                  <p className="break-words font-mono text-sm text-slate-700">{text}</p>
                </div>
              ))}
            </div>
          </div>

          <GroupHeading Icon={Sparkles}>Advanced Customs Operations Features</GroupHeading>
          <Compare title="Feature" rows={EXTRA_ROWS} />
        </div>
      </section>

      {/* 3. Skills */}
      <section id="skills" className="mx-auto max-w-7xl scroll-mt-20 px-5 py-24">
        <div className="mx-auto max-w-4xl text-center">
          <span className="inline-flex h-14 w-14 items-center justify-center rounded-2xl bg-gradient-to-br from-brand-600 to-cyan-500 text-white shadow-lg shadow-brand-900/20"><Brain className="h-7 w-7" /></span>
          <h2 className="mt-5 text-4xl font-extrabold tracking-tight sm:text-6xl sm:leading-[1.05]">
            <span className="bg-gradient-to-r from-brand-600 via-brand-500 to-cyan-500 bg-clip-text text-transparent">Cargora AI Document Specialist Skills</span>
          </h2>
          <p className="mt-5 text-2xl font-bold text-ink sm:text-3xl">AI that learns and preserves your company's knowledge.</p>
          <p className="mx-auto mt-4 max-w-3xl text-lg leading-relaxed text-slate-600">
            Every CHA has different clients, branches and working practices, and much of that knowledge sits with experienced document specialists. Cargora AI captures it as reusable AI Skills: it learns your team's practices, suggests Skills for future jobs, and takes new instructions by voice or text.
          </p>
        </div>
        <div className="mt-14 grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
          {SKILLS.map(({ Icon, title, body }) => (
            <div key={title} className="group rounded-2xl bg-white p-6 ring-1 ring-slate-200 transition hover:-translate-y-1 hover:shadow-xl hover:shadow-brand-900/10 hover:ring-brand-200">
              <span className="flex h-11 w-11 items-center justify-center rounded-xl bg-brand-50 text-brand-600 group-hover:bg-brand-600 group-hover:text-white"><Icon className="h-5 w-5" /></span>
              <h3 className="mt-4 font-semibold text-ink">{title}</h3>
              <p className="mt-1 text-sm text-slate-600">{body}</p>
            </div>
          ))}
        </div>

        <h3 className="mt-20 text-center text-3xl font-extrabold tracking-tight sm:text-5xl sm:leading-tight">
          <span className="bg-gradient-to-r from-brand-600 via-brand-500 to-cyan-500 bg-clip-text text-transparent">From individual knowledge to company intelligence</span>
        </h3>
        <div className="mx-auto mt-8 grid max-w-4xl gap-5 md:grid-cols-2">
          <div className="rounded-3xl bg-slate-50 p-7 ring-1 ring-slate-200">
            <p className="text-sm font-bold uppercase tracking-widest text-rose-600">Without Cargora AI Skills</p>
            <ul className="mt-4 space-y-3">
              {WITHOUT_SKILLS.map((t) => (
                <li key={t} className="flex items-center gap-3 text-slate-600"><X className="h-5 w-5 shrink-0 text-rose-400" /> {t}</li>
              ))}
            </ul>
          </div>
          <div className="rounded-3xl bg-gradient-to-br from-brand-600 to-ink p-7 text-white shadow-xl shadow-brand-900/20">
            <p className="text-sm font-bold uppercase tracking-widest text-cyan-200">With Cargora AI Skills</p>
            <ul className="mt-4 space-y-3">
              {WITH_SKILLS.map((t) => (
                <li key={t} className="flex items-center gap-3 text-white/90"><CheckCircle2 className="h-5 w-5 shrink-0 text-accent-300" /> {t}</li>
              ))}
            </ul>
          </div>
        </div>
        <p className="mt-8 text-center text-lg font-semibold text-ink">Your company's knowledge stays with your company, not just with individual employees.</p>
      </section>

      {/* 4. Capacity */}
      <section id="impact" className="relative scroll-mt-20 overflow-hidden bg-ink text-white">
        <div className="pointer-events-none absolute -left-40 top-0 h-[30rem] w-[30rem] rounded-full bg-brand-600/30 blur-3xl" />
        <div className="pointer-events-none absolute -right-40 bottom-0 h-[26rem] w-[26rem] rounded-full bg-accent-500/20 blur-3xl" />
        <div className="pointer-events-none absolute inset-0 bg-[linear-gradient(to_right,var(--color-white)_1px,transparent_1px),linear-gradient(to_bottom,var(--color-white)_1px,transparent_1px)] bg-[size:56px_56px] opacity-[0.03]" />
        <div className="relative mx-auto max-w-7xl px-5 py-24">
          <div className="mx-auto max-w-3xl text-center">
            <Eyebrow light>Business impact</Eyebrow>
            <h2 className="mt-5 text-4xl font-extrabold tracking-tight sm:text-6xl sm:leading-[1.05]">
              More jobs. Same team.{" "}
              <span className="bg-gradient-to-r from-accent-300 via-accent-400 to-amber-300 bg-clip-text text-transparent">Higher profits.</span>
            </h2>
            <p className="mt-5 text-lg text-white/75 sm:text-xl">Double your team's capacity. Reduce manpower dependency. Increase profit margins.</p>
          </div>

          <div className="mt-16 grid gap-6 lg:grid-cols-3">
            {CAPACITY.map(({ Icon, label, before, after, change, beforeW, afterW }) => (
              <div key={label} className="group relative overflow-hidden rounded-3xl bg-white/[0.06] p-7 ring-1 ring-white/10 backdrop-blur transition hover:-translate-y-1 hover:bg-white/[0.09] hover:ring-white/20">
                <div className="flex items-center gap-3">
                  <span className="flex h-11 w-11 items-center justify-center rounded-xl bg-gradient-to-br from-brand-500 to-cyan-500 shadow-lg shadow-brand-900/40"><Icon className="h-5 w-5" /></span>
                  <p className="text-lg font-semibold">{label}</p>
                </div>

                <div className="mt-7 flex items-end justify-between gap-3">
                  <div>
                    <p className="text-xs font-semibold uppercase tracking-widest text-white/50">Before</p>
                    <p className="mt-1 text-3xl font-bold text-white/60">{before}</p>
                  </div>
                  <ArrowRight className="mb-2 h-6 w-6 shrink-0 text-white/40" />
                  <div className="text-right">
                    <p className="text-xs font-semibold uppercase tracking-widest text-cyan-200">With Cargora AI</p>
                    <p className="mt-1 whitespace-nowrap text-3xl font-extrabold text-accent-300 xl:text-4xl">{after}</p>
                  </div>
                </div>

                <div className="mt-6 space-y-2" aria-hidden>
                  <div className="h-2 rounded-full bg-white/10"><div className="h-2 rounded-full bg-white/35" style={{ width: `${beforeW}%` }} /></div>
                  <div className="h-2 rounded-full bg-white/10"><div className="h-2 rounded-full bg-gradient-to-r from-accent-500 to-amber-300" style={{ width: `${afterW}%` }} /></div>
                </div>

                <p className="mt-6 inline-flex items-center gap-2 rounded-full bg-emerald-500/15 px-3 py-1 text-sm font-semibold text-emerald-300 ring-1 ring-emerald-400/30">
                  <CheckCircle2 className="h-4 w-4" /> {change}
                </p>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* 6. Go live in 7 days */}
      <section className="border-y border-slate-200 bg-slate-50 py-24">
        <div className="mx-auto max-w-7xl px-5">
          <SectionTitle Icon={Rocket} title="Go Live in 7 Days" sub="One week. Ready to transform your operations." />
          <ol className="relative mt-16 grid gap-6 sm:grid-cols-2 lg:grid-cols-4">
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
      <section className="mx-auto max-w-7xl px-5 py-24">
        <SectionTitle Icon={Lock} title="Enterprise-Grade Data Security" sub="Your data. Your control. Secure by design." />
        <div className="mt-14 grid gap-5 sm:grid-cols-2 lg:grid-cols-5">
          {SECURITY.map(({ Icon, title, body }) => (
            <div key={title} className="rounded-2xl bg-white p-6 ring-1 ring-slate-200">
              <span className="flex h-11 w-11 items-center justify-center rounded-xl bg-emerald-50 text-emerald-600"><Icon className="h-5 w-5" /></span>
              <h3 className="mt-4 font-semibold text-ink">{title}</h3>
              <p className="mt-1 text-sm text-slate-600">{body}</p>
            </div>
          ))}
        </div>
      </section>

      {/* 8. Pricing */}
      <section id="pricing" className="scroll-mt-20 border-t border-slate-200 bg-slate-50 py-24">
        <div className="mx-auto max-w-7xl px-5">
          <SectionTitle Icon={IndianRupee} title="Cargora AI Pricing" sub="A platform plan plus the pages you process." />

          <p className="mt-14 text-sm font-bold uppercase tracking-widest text-ink">1. Platform fee · choose a plan</p>
          <div className="mt-4 grid gap-5 sm:grid-cols-2 lg:grid-cols-4">
            {PLANS.map(({ name, month, billed, saving, best }) => (
              <div key={name} className={`relative rounded-3xl p-7 ${best ? "bg-gradient-to-br from-brand-600 to-ink text-white shadow-xl shadow-brand-900/20" : "bg-white ring-1 ring-slate-200"}`}>
                {best && <span className="absolute right-5 top-5 rounded-full bg-accent-500 px-2.5 py-0.5 text-xs font-bold text-white">Best value</span>}
                <p className={`text-sm font-semibold ${best ? "text-cyan-200" : "text-brand-600"}`}>{name}</p>
                <p className="mt-3 text-4xl font-extrabold tracking-tight">{month}<span className={`text-base font-medium ${best ? "text-white/70" : "text-slate-500"}`}> /month</span></p>
                <p className={`mt-2 text-sm ${best ? "text-white/80" : "text-slate-600"}`}>{billed}</p>
                <p className={`mt-4 text-sm font-semibold ${best ? "text-accent-300" : "text-emerald-700"}`}>{saving ? `Save ${saving}` : "No commitment"}</p>
              </div>
            ))}
          </div>

          <div className="mt-10 grid gap-5 lg:grid-cols-2">
            <div className="rounded-3xl bg-white p-7 ring-1 ring-slate-200">
              <p className="text-sm font-bold uppercase tracking-widest text-ink">2. Usage · pay only for pages processed</p>
              <div className="mt-5 divide-y divide-slate-100 rounded-2xl ring-1 ring-slate-200">
                {[["First 50,000 pages a month", "Ask for a quote"], ["Above 50,000 pages a month", "Ask for a quote"]].map(([tier, rate]) => (
                  <div key={tier} className="flex items-center justify-between gap-4 px-4 py-3">
                    <span className="flex items-center gap-2 text-slate-700"><FileText className="h-4 w-4 text-brand-600" /> {tier}</span>
                    <span className="text-sm font-semibold text-ink">{rate}</span>
                  </div>
                ))}
              </div>
              <p className="mt-3 text-xs text-slate-500">GST extra. A monthly GST invoice, with your usage visible any time.</p>
            </div>
            <div className="rounded-3xl bg-white p-7 ring-1 ring-slate-200">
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
      <section id="story" className="mx-auto max-w-7xl scroll-mt-20 px-5 py-24">
        <SectionTitle Icon={Building2} title="Customer Success Story" sub="Proven in real customs operations." />
        <div className="relative mt-12 overflow-hidden rounded-3xl bg-gradient-to-br from-brand-600 via-brand-700 to-ink p-10 text-white sm:p-14">
          <div className="pointer-events-none absolute -bottom-24 -right-24 h-80 w-80 rounded-full bg-cyan-400/20 blur-3xl" />
          <div className="relative grid gap-10 lg:grid-cols-[1.3fr_1fr] lg:items-center">
            <div>
              {/* 4S logo (customer's permission needed): frontend/public/customers/4s-logo.png - hidden until the file is there */}
              <span className="inline-flex rounded-2xl bg-white px-5 py-3 shadow-lg shadow-ink/30">
                <img src="/customers/4s-logo.png" alt="4S Logisticsolutions" className="h-16 w-auto" onError={(e) => { (e.currentTarget.parentElement as HTMLElement).style.display = "none"; }} />
              </span>
              <p className="mt-6 text-3xl font-extrabold leading-tight sm:text-5xl">Cargora AI is live at <span className="text-accent-300">4S Logistics</span>, Chennai.</p>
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
      <section className="border-t border-slate-200 bg-slate-50 py-20">
        <div className="mx-auto max-w-7xl px-5">
          <SectionTitle Icon={Users} title="Who Can Use Cargora AI?" sub="Built for Customs House Agents." />
          <div className="mt-10 flex flex-wrap justify-center gap-3">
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
      <section id="contact" className="scroll-mt-20 px-5 py-24">
        <div className="relative mx-auto max-w-5xl overflow-hidden rounded-[2rem] bg-ink px-6 py-16 text-center text-white sm:px-16">
          <div className="pointer-events-none absolute inset-0 bg-[linear-gradient(to_right,var(--color-white)_1px,transparent_1px),linear-gradient(to_bottom,var(--color-white)_1px,transparent_1px)] bg-[size:48px_48px] opacity-[0.04]" />
          <div className="pointer-events-none absolute left-1/2 top-0 h-64 w-[40rem] -translate-x-1/2 rounded-full bg-brand-600/40 blur-3xl" />
          <div className="relative">
            <h2 className="text-3xl font-bold tracking-tight sm:text-5xl">Ready to transform your customs operations?</h2>
            <p className="mx-auto mt-5 max-w-2xl text-lg text-white/80">
              See Cargora AI in action with a personalised 30-minute demo. Discover how your team can process
              more shipments, reduce manual work and improve profit margins.
            </p>
            <Button variant="accent" onClick={goDemo} className="mt-9 h-12 px-8 text-base">
              <CalendarCheck className="h-5 w-5" /> Book a 30-minute demo
            </Button>
            <div className="mt-8">
              <ContactLinks />
            </div>
            <p className="mt-8 text-sm font-semibold text-white/60">Let's automate your next shipment!</p>
          </div>
        </div>
      </section>

      <footer className="border-t border-slate-200">
        <div className="mx-auto grid max-w-7xl gap-8 px-5 py-12 sm:grid-cols-[2fr_1fr_1fr]">
          <div>
            <a href="/" aria-label="Cargora AI home" onClick={(e) => { e.preventDefault(); window.scrollTo({ top: 0, behavior: "smooth" }); }} className="inline-flex"><BrandLogo size={56} /></a>
            <p className="mt-3 max-w-sm text-sm text-slate-500">Cargora AI, an AI Customs Clearance Workforce by {COMPANY}.</p>
          </div>
          <div className="text-sm">
            <p className="font-semibold text-ink">Product</p>
            <ul className="mt-3 space-y-2 text-slate-500">
              <li><a href="#compare" className="hover:text-brand-700">How It Works</a></li>
              <li><a href="#skills" className="hover:text-brand-700">Cargora AI Skills</a></li>
              <li><a href="#pricing" className="hover:text-brand-700">Pricing</a></li>
              <li><a href="/why-cargora.html" className="hover:text-brand-700">Why Cargora AI</a></li>
              <li><a href="/case-studies/4s.html" className="hover:text-brand-700">4S case study</a></li>
            </ul>
          </div>
          <div className="text-sm">
            <p className="font-semibold text-ink">Contact</p>
            <ul className="mt-3 space-y-2 text-slate-500">
              <li><a href={PHONE_LINK} className="hover:text-brand-700">Call {PHONE}</a></li>
              <li><a href={WHATSAPP_LINK} target="_blank" rel="noreferrer" className="hover:text-brand-700">WhatsApp {PHONE}</a></li>
              <li><a href={`mailto:${EMAIL}`} className="inline-flex items-center gap-1.5 hover:text-brand-700"><Mail className="h-3.5 w-3.5" /> {EMAIL}</a></li>
              <li><address className="flex gap-1.5 not-italic"><MapPin className="mt-0.5 h-3.5 w-3.5 shrink-0" /><span>{ADDRESS.map((l) => <span key={l} className="block">{l}</span>)}</span></address></li>
              <li><a href="https://cargora.axioralabs.ai/" className="inline-flex items-center gap-1.5 hover:text-brand-700"><Globe className="h-3.5 w-3.5" /> cargora.axioralabs.ai</a></li>
              <li><a href="/login" className="hover:text-brand-700">Login</a></li>
            </ul>
          </div>
        </div>
        <p className="border-t border-slate-200 py-5 text-center text-xs text-slate-400">© {new Date().getFullYear()} {COMPANY}. All rights reserved.</p>
      </footer>
    </div>
  );
}

