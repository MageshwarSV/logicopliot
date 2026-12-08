import type { ComponentType, ReactNode } from "react";
import { Navigate, useNavigate } from "react-router-dom";
import {
  AlertTriangle,
  ArrowRight,
  BarChart3,
  Bell,
  Bot,
  Briefcase,
  Building2,
  CalendarCheck,
  Check,
  CheckCircle2,
  Coins,
  Container,
  Cpu,
  Database,
  FileCheck2,
  FileText,
  Gauge,
  HeartHandshake,
  Home,
  LogIn,
  Mail,
  MessageCircle,
  Monitor,
  Phone,
  Plane,
  Play,
  ShieldCheck,
  Ship,
  Sparkles,
  ThumbsUp,
  Timer,
  TrendingUp,
  UserCheck,
  Users,
  Zap,
} from "lucide-react";
import { useAuth } from "../auth/useAuth";
import { ROLE_HOME } from "../auth/roleHome";
import { Button } from "../components/ui/Button";
import { BrandLogo } from "../components/BrandLogo";

// Public home page of cargora.axioralabs.ai, for the owner of an Indian customs brokerage
// (CHA). Copy agreed with the founder (sales): the AI does the work, people review and approve.
// Signed-in users never see it - they go to their own portal. The demo form lives on
// /why-cargora.html, which also has the 19-step import and 11-step export lifecycles.

type Icon = ComponentType<{ className?: string }>;

const PHONE = "70122 65395";
const PHONE_LINK = "tel:+917012265395";
const WHATSAPP_LINK = "https://wa.me/917012265395";
const DEMO_LINK = "/why-cargora.html#demo";

const AI_DOES = [
  "Reads pre-alert emails and attachments",
  "Checks invoices, packing lists and Bills of Lading",
  "Creates the job and prepares the checklist",
  "Validates data across every document",
  "Prepares the ERP entry for submission",
  "Tracks IGM, BE, examination, OOC and containers",
];
const TEAM_DOES = [
  "Reviews the checklist",
  "Approves with one click",
  "Handles exceptions and customer calls",
  "Grows the business",
];

const STEPS: { Icon: Icon; title: string; body: string; who: "ai" | "you" }[] = [
  { Icon: Mail, title: "Receive pre-alerts", body: "Reads incoming emails and attachments.", who: "ai" },
  { Icon: FileText, title: "Process documents", body: "Invoices, packing lists, BLs and other shipment documents.", who: "ai" },
  { Icon: FileCheck2, title: "Validate information", body: "Flags missing or mismatched details.", who: "ai" },
  { Icon: Monitor, title: "Prepare ERP data", body: "Job information and checklist ready for review.", who: "ai" },
  { Icon: UserCheck, title: "You review and approve", body: "One look, one click. Exceptions come to you.", who: "you" },
  { Icon: Ship, title: "Track to clearance", body: "Customs and shipment updates, with alerts.", who: "ai" },
];

const METRICS: { value: string; label: string }[] = [
  { value: "2,500+", label: "more shipments at 4S Logistics, same team" },
  { value: "26 s", label: "median time to read a job's documents" },
  { value: "97%", label: "of jobs sent to the ERP entered by Cargora" },
  { value: "207k", label: "field values filled that operators would have typed" },
];

const BENEFITS: { Icon: Icon; title: string; body: string }[] = [
  { Icon: TrendingUp, title: "More capacity", body: "Handle more shipments with less repetitive work." },
  { Icon: Coins, title: "Better margins", body: "Reduce manual effort and improve efficiency." },
  { Icon: Timer, title: "Faster operations", body: "Less time on document handling and data entry." },
  { Icon: Gauge, title: "Better visibility", body: "Know job status, pending work and shipment updates." },
  { Icon: HeartHandshake, title: "Focus on customers", body: "More time for customer service and business development." },
];

const WHO = ["Customs House Agents (CHAs)", "Customs Clearing Agents", "Freight Forwarders", "Import and Export Operators", "Logistics Service Providers"];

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

function Heading({ eyebrow, title, sub, center = false }: { eyebrow: string; title: ReactNode; sub?: string; center?: boolean }) {
  return (
    <div className={center ? "mx-auto max-w-3xl text-center" : "max-w-3xl"}>
      <Eyebrow>{eyebrow}</Eyebrow>
      <h2 className="mt-4 text-3xl font-bold tracking-tight text-ink sm:text-[2.6rem] sm:leading-tight">{title}</h2>
      {sub && <p className="mt-4 text-lg leading-relaxed text-slate-600">{sub}</p>}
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
    { no: "CJ-14872", Icon: Ship, mode: "Sea Import", ref: "IGM 2568734", who: "ABC Industries", status: "Ready to approve", tone: "bg-amber-50 text-amber-700 ring-amber-200" },
    { no: "CJ-14871", Icon: Plane, mode: "Air Import", ref: "IGM 5619042", who: "Global Traders", status: "ERP submitted", tone: "bg-emerald-50 text-emerald-700 ring-emerald-200" },
    { no: "CJ-14870", Icon: Ship, mode: "Sea Import", ref: "IGM 2568730", who: "Prime Components", status: "Documents checked", tone: "bg-brand-50 text-brand-700 ring-brand-200" },
    { no: "CJ-14869", Icon: Ship, mode: "Sea Export", ref: "SB 8834120", who: "Southern Exports", status: "Tracking", tone: "bg-cyan-50 text-cyan-700 ring-cyan-200" },
  ];
  const menu: { Icon: Icon; label: string }[] = [
    { Icon: Home, label: "Dashboard" },
    { Icon: Briefcase, label: "Jobs" },
    { Icon: Ship, label: "Shipments" },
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
            <span className="rounded-md bg-white px-2.5 py-1 text-xs text-slate-500 ring-1 ring-slate-200">All imports</span>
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
              <div key={no} className="grid grid-cols-[5rem_1fr_auto] items-center gap-3 border-b border-slate-100 px-4 py-2.5 text-xs text-slate-600 last:border-0 lg:grid-cols-[5rem_7rem_6.5rem_1fr_auto]">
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

function ContactLinks() {
  return (
    <div className="flex flex-wrap items-center justify-center gap-x-8 gap-y-2 text-base font-semibold">
      <a href={PHONE_LINK} className="inline-flex items-center gap-2 text-white hover:text-cyan-200">
        <Phone className="h-5 w-5" /> Call {PHONE}
      </a>
      <a href={WHATSAPP_LINK} target="_blank" rel="noreferrer" className="inline-flex items-center gap-2 text-white hover:text-cyan-200">
        <MessageCircle className="h-5 w-5" /> WhatsApp {PHONE}
      </a>
    </div>
  );
}

export function HomePage() {
  const { user } = useAuth();
  const navigate = useNavigate();
  if (user) return <Navigate to={ROLE_HOME[user.role]} replace />;

  return (
    <div className="min-h-svh overflow-x-clip bg-white text-ink antialiased">
      {/* Top bar */}
      <header className="sticky top-0 z-30 border-b border-slate-200/70 bg-white/80 backdrop-blur-xl">
        <div className="mx-auto flex h-16 max-w-7xl items-center justify-between gap-4 px-5">
          <div className="flex items-center gap-4">
            <BrandLogo size={34} />
            <span className="hidden border-l border-slate-200 pl-4 text-xs leading-tight text-slate-500 sm:block">
              A product by<br /><span className="font-semibold text-ink">Axiora Labs</span>
            </span>
          </div>
          <nav className="hidden items-center gap-1 text-sm font-medium text-slate-600 lg:flex">
            {[["#product", "Product"], ["#how", "How it works"], ["#features", "Features"], ["#benefits", "Benefits"], ["#contact", "Contact"]].map(([href, label]) => (
              <a key={href} href={href} className="rounded-lg px-3 py-2 hover:bg-slate-100 hover:text-ink">{label}</a>
            ))}
          </nav>
          <div className="flex items-center gap-2">
            <Button variant="ghost" size="sm" onClick={() => navigate("/login")}>
              <LogIn className="h-4 w-4" /> Login
            </Button>
            <Button size="sm" onClick={goDemo} className="hidden sm:inline-flex">Book a demo</Button>
          </div>
        </div>
      </header>

      {/* 1. Hero */}
      <section className="relative">
        <div className="pointer-events-none absolute inset-0 bg-[linear-gradient(to_right,var(--color-slate-200)_1px,transparent_1px),linear-gradient(to_bottom,var(--color-slate-200)_1px,transparent_1px)] bg-[size:56px_56px] opacity-60 [mask-image:radial-gradient(ellipse_70%_55%_at_50%_0%,black,transparent)]" />
        <div className="pointer-events-none absolute left-1/2 top-[-12rem] h-[34rem] w-[60rem] -translate-x-1/2 rounded-full bg-gradient-to-r from-brand-200 via-cyan-100 to-accent-100 opacity-60 blur-3xl" />

        <div className="relative mx-auto max-w-7xl px-5 pb-8 pt-16 text-center sm:pt-24">
          <a href="#proof" className="inline-flex items-center gap-2 rounded-full bg-white py-1 pl-1 pr-3 text-sm font-medium text-slate-700 shadow-sm ring-1 ring-slate-200 hover:ring-brand-300">
            <span className="rounded-full bg-accent-500 px-2.5 py-0.5 text-xs font-bold text-white">Live</span>
            2,500+ more shipments at 4S Logistics, same team
            <ArrowRight className="h-4 w-4 text-slate-400" />
          </a>

          <h1 className="mx-auto mt-7 max-w-4xl text-4xl font-extrabold tracking-tight text-ink sm:text-6xl sm:leading-[1.05]">
            What if you could earn{" "}
            <span className="bg-gradient-to-r from-brand-600 via-brand-500 to-cyan-500 bg-clip-text text-transparent">50% more profit</span>{" "}
            in just 3 months?
          </h1>

          <p className="mx-auto mt-6 max-w-2xl text-lg leading-relaxed text-slate-600 sm:text-xl">
            Cargora AI reads the documents, validates the data, prepares the ERP entry and tracks every
            shipment, from pre-alert to final billing.{" "}
            <span className="font-semibold text-ink">Your team just reviews and approves.</span>
          </p>

          <div className="mt-9 flex flex-wrap justify-center gap-3">
            <Button onClick={goDemo} className="h-12 px-7 text-base">
              <CalendarCheck className="h-5 w-5" /> Book a free demo
            </Button>
            <Button variant="secondary" onClick={() => document.getElementById("how")?.scrollIntoView({ behavior: "smooth" })} className="h-12 px-7 text-base">
              <Play className="h-5 w-5" /> See how it works
            </Button>
          </div>

          <div className="mt-6 flex flex-wrap justify-center gap-x-6 gap-y-2 text-sm text-slate-500">
            {["More shipments", "Better margins", "Same team", "Works with your ERP"].map((t) => (
              <span key={t} className="flex items-center gap-1.5"><Check className="h-4 w-4 text-emerald-600" /> {t}</span>
            ))}
          </div>

          <div className="relative mx-auto mt-16 max-w-5xl">
            <div className="pointer-events-none absolute -inset-6 rounded-[2rem] bg-gradient-to-b from-brand-200/70 via-cyan-100/50 to-transparent blur-2xl" />
            <div className="relative">
              <ProductWindow />
              <FloatCard className="-right-20 top-14" Icon={Bot} tone="bg-brand-50 text-brand-600" title="Checklist prepared by AI" body="CJ-14872 · 38 fields filled, 0 mismatches" />
              <FloatCard className="-right-16 -bottom-8" Icon={ThumbsUp} tone="bg-emerald-50 text-emerald-600" title="Approved by operator" body="Sent to ERP in one click" />
              <FloatCard className="-left-24 bottom-8" Icon={Bell} tone="bg-accent-50 text-accent-500" title="BE query raised" body="Alert sent to the operator's phone" />
            </div>
          </div>
        </div>

        <p className="relative mx-auto max-w-7xl px-5 pb-16 pt-6 text-center text-sm text-slate-500">
          Built for Customs House Agents (CHAs) · Air and Sea · Import and Export
        </p>
      </section>

      {/* Metrics band */}
      <section id="proof" className="scroll-mt-20 border-y border-slate-200 bg-slate-50">
        <div className="mx-auto grid max-w-7xl grid-cols-2 divide-slate-200 px-5 lg:grid-cols-4 lg:divide-x">
          {METRICS.map(({ value, label }) => (
            <div key={value} className="px-4 py-10 text-center lg:px-8">
              <p className="bg-gradient-to-br from-ink to-brand-700 bg-clip-text text-4xl font-extrabold tracking-tight text-transparent sm:text-5xl">{value}</p>
              <p className="mx-auto mt-2 max-w-[16rem] text-sm text-slate-600">{label}</p>
            </div>
          ))}
        </div>
      </section>

      {/* 2 + 3. The challenge -> AI does the work, people approve */}
      <section id="product" className="mx-auto max-w-7xl scroll-mt-20 px-5 py-24">
        <Heading
          center
          eyebrow="Meet Cargora AI"
          title={<>More shipments. More work. <span className="text-brand-600">Same team.</span></>}
          sub="As your business grows, so does the repetitive work. Cargora AI works alongside your team and takes it off their desks, so they focus on decisions, customers and growth."
        />
        <div className="mt-14 grid gap-6 lg:grid-cols-[1.4fr_1fr]">
          <div className="rounded-3xl bg-gradient-to-br from-brand-600 to-ink p-8 text-white shadow-xl shadow-brand-900/20">
            <div className="flex items-center gap-3">
              <span className="flex h-11 w-11 items-center justify-center rounded-xl bg-white/15"><Bot className="h-6 w-6" /></span>
              <div>
                <p className="text-sm font-semibold uppercase tracking-widest text-cyan-200">Cargora AI does</p>
                <p className="text-xl font-bold">The repetitive work</p>
              </div>
            </div>
            <ul className="mt-6 grid gap-3 sm:grid-cols-2">
              {AI_DOES.map((t) => (
                <li key={t} className="flex items-start gap-2.5 rounded-xl bg-white/[0.07] p-3 ring-1 ring-white/10">
                  <Zap className="mt-0.5 h-4 w-4 shrink-0 text-accent-300" />
                  <span className="text-sm text-white/90">{t}</span>
                </li>
              ))}
            </ul>
          </div>
          <div className="rounded-3xl bg-white p-8 ring-1 ring-slate-200">
            <div className="flex items-center gap-3">
              <span className="flex h-11 w-11 items-center justify-center rounded-xl bg-emerald-50 text-emerald-600"><UserCheck className="h-6 w-6" /></span>
              <div>
                <p className="text-sm font-semibold uppercase tracking-widest text-emerald-700">Your team</p>
                <p className="text-xl font-bold text-ink">Reviews and approves</p>
              </div>
            </div>
            <ul className="mt-6 space-y-3">
              {TEAM_DOES.map((t) => (
                <li key={t} className="flex items-center gap-3 text-slate-700">
                  <CheckCircle2 className="h-5 w-5 shrink-0 text-emerald-600" /> {t}
                </li>
              ))}
            </ul>
            <p className="mt-6 rounded-xl bg-slate-50 p-4 text-sm text-slate-600 ring-1 ring-slate-200">
              Nothing goes to customs without a person's approval. You stay in control, the AI does the typing and chasing.
            </p>
          </div>
        </div>
      </section>

      {/* 4. How it works */}
      <section id="how" className="scroll-mt-20 bg-slate-50 py-24">
        <div className="mx-auto max-w-7xl px-5">
          <Heading center eyebrow="How it works" title="From pre-alert to job completion" sub="Five steps run by the AI. One step for your team." />
          <ol className="relative mt-16 grid gap-6 sm:grid-cols-2 lg:grid-cols-6">
            <div className="pointer-events-none absolute left-[8%] right-[8%] top-7 hidden h-px bg-gradient-to-r from-brand-200 via-brand-400 to-brand-200 lg:block" />
            {STEPS.map(({ Icon, title, body, who }, i) => (
              <li key={title} className="relative text-center">
                <span className={`relative mx-auto flex h-14 w-14 items-center justify-center rounded-2xl shadow-lg ring-4 ring-slate-50 ${who === "you" ? "bg-emerald-600 text-white shadow-emerald-600/30" : "bg-white text-brand-600 shadow-brand-900/10 ring-1"}`}>
                  <Icon className="h-6 w-6" />
                </span>
                <p className={`mt-4 text-xs font-bold uppercase tracking-widest ${who === "you" ? "text-emerald-700" : "text-brand-600"}`}>
                  {String(i + 1).padStart(2, "0")} · {who === "you" ? "Your team" : "Cargora AI"}
                </p>
                <h3 className="mt-1 text-base font-semibold text-ink">{title}</h3>
                <p className="mt-1 text-sm text-slate-600">{body}</p>
              </li>
            ))}
          </ol>
          <p className="mt-12 text-center text-sm text-slate-600">
            See all 19 import steps and 11 export steps:{" "}
            <a href="/why-cargora.html#lifecycle" className="font-semibold text-brand-700 hover:underline">the full job lifecycle <ArrowRight className="inline h-3.5 w-3.5" /></a>
          </p>
        </div>
      </section>

      {/* 5. Features - bento grid */}
      <section id="features" className="mx-auto max-w-7xl scroll-mt-20 px-5 py-24">
        <Heading eyebrow="Product features" title="Everything your customs team needs in one platform" />
        <div className="mt-14 grid gap-5 lg:grid-cols-3">
          <div className="rounded-3xl bg-gradient-to-br from-brand-50 to-white p-8 ring-1 ring-brand-100 lg:col-span-2">
            <span className="flex h-12 w-12 items-center justify-center rounded-xl bg-brand-600 text-white"><Cpu className="h-6 w-6" /></span>
            <h3 className="mt-5 text-2xl font-bold text-ink">AI document processing</h3>
            <p className="mt-2 max-w-xl text-slate-600">Automatically reads and extracts shipment information from pre-alerts, emails and attachments.</p>
            <div className="mt-6 flex flex-wrap gap-2">
              {["Commercial invoice", "Packing list", "Bill of Lading", "Airway bill", "Certificate of origin", "Mail body", "Zip & Excel"].map((d) => (
                <span key={d} className="inline-flex items-center gap-1.5 rounded-full bg-white px-3 py-1.5 text-sm font-medium text-slate-700 ring-1 ring-slate-200">
                  <FileText className="h-3.5 w-3.5 text-brand-600" /> {d}
                </span>
              ))}
            </div>
          </div>
          <FeatureCard Icon={ShieldCheck} title="Cross-document validation" body="Identifies missing or mismatched details before they reach customs." />
          <FeatureCard Icon={Monitor} title="ERP automation" body="Prepares job data and removes repetitive ERP entry." />
          <FeatureCard Icon={Bell} title="Live customs alerts" body="Updates on IGM, BE queries, examinations and OOC." />
          <FeatureCard Icon={Container} title="Container tracking" body="Container movement and shipment milestones, followed for you." />
          <div className="rounded-3xl bg-ink p-8 text-white lg:col-span-3 lg:flex lg:items-center lg:justify-between lg:gap-10">
            <div>
              <span className="flex h-12 w-12 items-center justify-center rounded-xl bg-white/10"><BarChart3 className="h-6 w-6 text-cyan-200" /></span>
              <h3 className="mt-5 text-2xl font-bold">Cargora AI Insights</h3>
              <p className="mt-2 max-w-xl text-white/75">Visibility into job volumes, operations and business performance, by shipment type and branch.</p>
            </div>
            <div className="mt-6 flex h-28 items-end gap-2 lg:mt-0 lg:w-80" aria-hidden>
              {[40, 55, 48, 70, 62, 85, 78, 100].map((h, i) => (
                <span key={i} className="flex-1 rounded-t-md bg-gradient-to-t from-brand-600 to-cyan-400" style={{ height: `${h}%` }} />
              ))}
            </div>
          </div>
        </div>
      </section>

      {/* 6. Live shipment visibility */}
      <section className="relative overflow-hidden bg-ink text-white">
        <div className="pointer-events-none absolute -right-40 -top-40 h-[30rem] w-[30rem] rounded-full bg-brand-600/30 blur-3xl" />
        <div className="relative mx-auto grid max-w-7xl gap-12 px-5 py-24 lg:grid-cols-2 lg:items-center">
          <div>
            <Eyebrow light>Live shipment visibility</Eyebrow>
            <h2 className="mt-4 text-3xl font-bold tracking-tight sm:text-[2.6rem] sm:leading-tight">Know what is happening. Without constant follow-up.</h2>
            <p className="mt-4 text-lg text-white/75">Important updates come to your phone, so your team acts on time.</p>
            <div className="mt-8 flex flex-wrap gap-2">
              {["IGM updates", "BE queries", "Examination", "OOC status", "Container movement", "Port and delivery"].map((v) => (
                <span key={v} className="rounded-full bg-white/10 px-3.5 py-1.5 text-sm font-medium ring-1 ring-white/15">{v}</span>
              ))}
            </div>
          </div>
          <div className="mx-auto w-full max-w-sm rounded-[2.5rem] bg-white/5 p-3 ring-1 ring-white/15" aria-hidden>
            <div className="space-y-3 rounded-[2rem] bg-slate-900 p-5">
              <p className="text-center text-xs text-white/50">Cargora Operator · today</p>
              {[
                { Icon: Ship, tone: "bg-brand-600", title: "IGM filed", body: "MSKU 4471203 · IGM 2568734" },
                { Icon: AlertTriangle, tone: "bg-amber-500", title: "BE query raised", body: "CJ-14871 · reply needed" },
                { Icon: Container, tone: "bg-cyan-600", title: "Container port-in", body: "TGHU 8812045 · Chennai port" },
                { Icon: CheckCircle2, tone: "bg-emerald-600", title: "Out of charge", body: "CJ-14868 · cleared" },
              ].map(({ Icon, tone, title, body }) => (
                <div key={title} className="flex items-center gap-3 rounded-2xl bg-white/[0.06] p-3 ring-1 ring-white/10">
                  <span className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-xl ${tone}`}><Icon className="h-5 w-5" /></span>
                  <div>
                    <p className="text-sm font-semibold">{title}</p>
                    <p className="text-xs text-white/60">{body}</p>
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>
      </section>

      {/* 7. Benefits */}
      <section id="benefits" className="mx-auto max-w-7xl scroll-mt-20 px-5 py-24">
        <Heading center eyebrow="Business benefits" title="Grow your business with your existing team" />
        <div className="mt-14 grid gap-5 sm:grid-cols-2 lg:grid-cols-5">
          {BENEFITS.map(({ Icon, title, body }) => (
            <div key={title} className="group rounded-2xl bg-white p-6 ring-1 ring-slate-200 transition hover:-translate-y-1 hover:shadow-xl hover:shadow-brand-900/10 hover:ring-brand-200">
              <span className="flex h-11 w-11 items-center justify-center rounded-xl bg-emerald-50 text-emerald-600 group-hover:bg-emerald-600 group-hover:text-white"><Icon className="h-5 w-5" /></span>
              <h3 className="mt-4 font-semibold text-ink">{title}</h3>
              <p className="mt-1 text-sm text-slate-600">{body}</p>
            </div>
          ))}
        </div>
      </section>

      {/* 8. Customer success */}
      <section className="mx-auto max-w-7xl px-5 pb-24">
        <div className="relative overflow-hidden rounded-3xl bg-gradient-to-br from-brand-600 via-brand-700 to-ink p-10 text-white sm:p-14">
          <div className="pointer-events-none absolute -bottom-24 -right-24 h-80 w-80 rounded-full bg-cyan-400/20 blur-3xl" />
          <div className="relative grid gap-10 lg:grid-cols-[1.4fr_1fr] lg:items-center">
            <div>
              <Eyebrow light><Building2 className="h-3.5 w-3.5" /> Customer success</Eyebrow>
              <p className="mt-5 text-3xl font-bold leading-tight sm:text-4xl">
                "<span className="text-accent-300">2,500+</span> more shipments. Same team. Same office."
              </p>
              <p className="mt-4 max-w-2xl text-white/80">
                Cargora AI is live at 4S Logistics, a leading customs-clearance operation in Chennai, helping
                the business handle an additional 2,500 shipments with its existing employees and office.
              </p>
              <a href="/case-studies/4s.html" className="mt-6 inline-flex items-center gap-2 font-semibold text-white hover:text-cyan-200">
                Read the 4S case study <ArrowRight className="h-4 w-4" />
              </a>
            </div>
            <div className="grid grid-cols-2 gap-3">
              {[["768", "jobs in 7 weeks"], ["4,947", "pages read"], ["97%", "jobs opened from email"], ["4", "shipment types live"]].map(([v, l]) => (
                <div key={l} className="rounded-2xl bg-white/10 p-5 ring-1 ring-white/15">
                  <p className="text-3xl font-bold">{v}</p>
                  <p className="mt-1 text-sm text-white/70">{l}</p>
                </div>
              ))}
            </div>
          </div>
        </div>
      </section>

      {/* 9. Who it is for */}
      <section className="border-t border-slate-200 bg-slate-50 py-24">
        <div className="mx-auto max-w-7xl px-5">
          <Heading center eyebrow="Who can use Cargora AI?" title="Built for the logistics and customs industry" />
          <div className="mt-12 flex flex-wrap justify-center gap-3">
            {WHO.map((w) => (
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

      {/* 10. Final call to action */}
      <section id="contact" className="scroll-mt-20 px-5 py-24">
        <div className="relative mx-auto max-w-5xl overflow-hidden rounded-[2rem] bg-ink px-6 py-16 text-center text-white sm:px-16">
          <div className="pointer-events-none absolute inset-0 bg-[linear-gradient(to_right,var(--color-white)_1px,transparent_1px),linear-gradient(to_bottom,var(--color-white)_1px,transparent_1px)] bg-[size:48px_48px] opacity-[0.04]" />
          <div className="pointer-events-none absolute left-1/2 top-0 h-64 w-[40rem] -translate-x-1/2 rounded-full bg-brand-600/40 blur-3xl" />
          <div className="relative">
            <h2 className="text-3xl font-bold tracking-tight sm:text-5xl">Ready to handle more shipments?</h2>
            <p className="mx-auto mt-5 max-w-2xl text-lg text-white/80">
              Share 2-3 recent pre-alerts. We show how Cargora AI reads your documents, prepares the job and
              tracks shipment updates, with your existing team and ERP.
            </p>
            <Button variant="accent" onClick={goDemo} className="mt-9 h-12 px-8 text-base">
              <CalendarCheck className="h-5 w-5" /> Book a 30-minute demo
            </Button>
            <div className="mt-8">
              <ContactLinks />
            </div>
          </div>
        </div>
      </section>

      <footer className="border-t border-slate-200">
        <div className="mx-auto grid max-w-7xl gap-8 px-5 py-12 sm:grid-cols-[2fr_1fr_1fr]">
          <div>
            <BrandLogo size={32} />
            <p className="mt-3 max-w-sm text-sm text-slate-500">An AI Customs Clearance Workforce by Axiora Labs AI.</p>
          </div>
          <div className="text-sm">
            <p className="font-semibold text-ink">Product</p>
            <ul className="mt-3 space-y-2 text-slate-500">
              <li><a href="#how" className="hover:text-brand-700">How it works</a></li>
              <li><a href="#features" className="hover:text-brand-700">Features</a></li>
              <li><a href="/why-cargora.html" className="hover:text-brand-700">Why Cargora</a></li>
              <li><a href="/case-studies/4s.html" className="hover:text-brand-700">4S case study</a></li>
            </ul>
          </div>
          <div className="text-sm">
            <p className="font-semibold text-ink">Contact</p>
            <ul className="mt-3 space-y-2 text-slate-500">
              <li><a href={PHONE_LINK} className="hover:text-brand-700">Call {PHONE}</a></li>
              <li><a href={WHATSAPP_LINK} target="_blank" rel="noreferrer" className="hover:text-brand-700">WhatsApp {PHONE}</a></li>
              <li><a href="/login" className="hover:text-brand-700">Login</a></li>
            </ul>
          </div>
        </div>
        <p className="border-t border-slate-200 py-5 text-center text-xs text-slate-400">© {new Date().getFullYear()} Axiora Labs AI. All rights reserved.</p>
      </footer>
    </div>
  );
}

function FeatureCard({ Icon, title, body }: { Icon: Icon; title: string; body: string }) {
  return (
    <div className="rounded-3xl bg-white p-8 ring-1 ring-slate-200 transition hover:shadow-xl hover:shadow-brand-900/10 hover:ring-brand-200">
      <span className="flex h-12 w-12 items-center justify-center rounded-xl bg-brand-50 text-brand-600"><Icon className="h-6 w-6" /></span>
      <h3 className="mt-5 text-xl font-bold text-ink">{title}</h3>
      <p className="mt-2 text-slate-600">{body}</p>
    </div>
  );
}
