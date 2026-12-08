import type { ComponentType } from "react";
import { Navigate, useNavigate } from "react-router-dom";
import {
  AlertTriangle,
  ArrowRight,
  BarChart3,
  Bell,
  Boxes,
  Briefcase,
  Building2,
  CalendarCheck,
  CheckCircle2,
  Clock,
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
  Package,
  Phone,
  Plane,
  Play,
  Ship,
  Smartphone,
  Sparkles,
  Timer,
  TrendingUp,
  Users,
} from "lucide-react";
import { useAuth } from "../auth/useAuth";
import { ROLE_HOME } from "../auth/roleHome";
import { Button } from "../components/ui/Button";
import { BrandLogo } from "../components/BrandLogo";

// Public home page of cargora.axioralabs.ai, for the owner of an Indian customs brokerage
// (CHA). Copy agreed with the founder (sales). Signed-in users never see it - they go to their
// own portal. The demo form lives on /why-cargora.html, which also has the full 19-step import
// and 11-step export lifecycles.

type Icon = ComponentType<{ className?: string }>;

const PHONE = "70122 65395";
const PHONE_LINK = "tel:+917012265395";
const WHATSAPP_LINK = "https://wa.me/917012265395";
const DEMO_LINK = "/why-cargora.html#demo";

const HERO_TILES: { Icon: Icon; title: string; body: string; tone: string }[] = [
  { Icon: Cpu, title: "AI Document Reading", body: "Reads pre-alerts, emails and documents.", tone: "bg-brand-50 text-brand-600" },
  { Icon: FileCheck2, title: "Cross-Document Checks", body: "Finds missing or mismatched details.", tone: "bg-violet-50 text-violet-600" },
  { Icon: Monitor, title: "ERP Preparation", body: "Prepares ERP data and checklists.", tone: "bg-accent-50 text-accent-500" },
  { Icon: Bell, title: "Live IGM / BE / OOC Alerts", body: "Get updates on IGM, BE, examination and OOC.", tone: "bg-emerald-50 text-emerald-600" },
  { Icon: Container, title: "Container Tracking", body: "Track container movement and shipment status.", tone: "bg-cyan-50 text-cyan-700" },
];

const CHALLENGES = [
  "Reading pre-alert emails and attachments",
  "Checking invoices, packing lists and Bills of Lading",
  "Creating jobs and entering data into ERP",
  "Checking IGM, Bill of Entry and customs status",
  "Following up on queries, examinations and OOC",
  "Tracking containers and delivery status",
];

const MEET = [
  "Automatically reads pre-alert emails and documents",
  "Creates jobs and prepares checklists",
  "Extracts and validates shipment information",
  "Prepares data for ERP entry and submission",
  "Tracks shipment and customs status",
  "Sends alerts for important updates",
];

const STEPS: { Icon: Icon; title: string; body: string }[] = [
  { Icon: Mail, title: "Receive Pre-Alerts", body: "Reads incoming emails and attachments." },
  { Icon: FileText, title: "Process Documents", body: "Reads invoices, packing lists, BLs and other shipment documents." },
  { Icon: FileCheck2, title: "Validate Information", body: "Checks documents and flags missing or mismatched details." },
  { Icon: Monitor, title: "Prepare ERP Data", body: "Prepares job information and checklists for review and submission." },
  { Icon: Ship, title: "Track Shipments", body: "Monitors customs and shipment updates and sends alerts." },
  { Icon: Users, title: "Keep Operations Moving", body: "Your team handles approvals, payments, customer coordination and exceptions." },
];

const FEATURES: { Icon: Icon; title: string; body: string }[] = [
  { Icon: Cpu, title: "AI Document Processing", body: "Automatically reads and extracts shipment information." },
  { Icon: FileCheck2, title: "Cross-Document Validation", body: "Identifies missing or mismatched details." },
  { Icon: Monitor, title: "ERP Automation", body: "Prepares job data and reduces repetitive ERP entry." },
  { Icon: Bell, title: "Live Customs Alerts", body: "Get updates on IGM, BE queries, examinations and OOC." },
  { Icon: Container, title: "Container Tracking", body: "Track container movement and shipment milestones." },
  { Icon: BarChart3, title: "Cargora AI Insights", body: "Get visibility into job volumes, operations and business performance." },
];

const VISIBILITY = ["IGM updates", "BE queries", "Examination updates", "OOC status", "Container movement", "Port and delivery milestones"];

const BENEFITS: { Icon: Icon; title: string; body: string }[] = [
  { Icon: TrendingUp, title: "More Capacity", body: "Handle more shipments with less repetitive work." },
  { Icon: Coins, title: "Better Margins", body: "Reduce manual effort and improve efficiency." },
  { Icon: Timer, title: "Faster Operations", body: "Spend less time on document handling and data entry." },
  { Icon: Gauge, title: "Better Visibility", body: "Know job status, pending work and shipment updates." },
  { Icon: HeartHandshake, title: "Focus on Customers", body: "Give your team more time for customer service and business development." },
];

const WHO = ["Customs House Agents (CHAs)", "Customs Clearing Agents", "Freight Forwarders", "Import and Export Operators", "Logistics Service Providers"];
const SHIPMENT_TYPES: { Icon: Icon; label: string }[] = [
  { Icon: Plane, label: "Air Import" },
  { Icon: Plane, label: "Air Export" },
  { Icon: Ship, label: "Sea Import" },
  { Icon: Ship, label: "Sea Export" },
];

function goDemo() {
  window.location.href = DEMO_LINK;
}

function SectionTitle({ kicker, title, children }: { kicker: string; title: string; children?: string }) {
  return (
    <div className="max-w-3xl">
      <p className="text-sm font-semibold uppercase tracking-widest text-brand-600">{kicker}</p>
      <h2 className="mt-2 text-3xl font-bold tracking-tight text-ink sm:text-4xl">{title}</h2>
      {children && <p className="mt-3 text-lg text-slate-600">{children}</p>}
    </div>
  );
}

function Tick({ children }: { children: string }) {
  return (
    <li className="flex items-start gap-3">
      <CheckCircle2 className="mt-0.5 h-5 w-5 shrink-0 text-emerald-600" />
      <span className="text-base text-slate-700">{children}</span>
    </li>
  );
}

// An illustration of the product, drawn with page components (not a screenshot, no real data).
function ProductPreview() {
  const stats: { Icon: Icon; n: string; label: string; tone: string }[] = [
    { Icon: Briefcase, n: "42", label: "New Jobs", tone: "bg-brand-50 text-brand-600" },
    { Icon: Users, n: "28", label: "In Review", tone: "bg-amber-50 text-amber-600" },
    { Icon: CheckCircle2, n: "66", label: "ERP Submitted", tone: "bg-emerald-50 text-emerald-600" },
    { Icon: AlertTriangle, n: "7", label: "Alerts", tone: "bg-rose-50 text-rose-600" },
  ];
  const jobs: { no: string; Icon: Icon; mode: string; ref: string; who: string; status: string; tone: string }[] = [
    { no: "CJ-14872", Icon: Ship, mode: "Sea Import", ref: "IGM 2568734", who: "ABC Industries", status: "ERP Ready", tone: "bg-emerald-50 text-emerald-700" },
    { no: "CJ-14871", Icon: Plane, mode: "Air Import", ref: "IGM 5619042", who: "Global Traders", status: "In Review", tone: "bg-amber-50 text-amber-700" },
    { no: "CJ-14870", Icon: Ship, mode: "Sea Import", ref: "IGM 2568730", who: "Prime Components", status: "Documents Checked", tone: "bg-brand-50 text-brand-700" },
  ];
  const menu: { Icon: Icon; label: string }[] = [
    { Icon: Home, label: "Dashboard" },
    { Icon: Briefcase, label: "Jobs" },
    { Icon: Ship, label: "Shipments" },
    { Icon: Bell, label: "Alerts" },
    { Icon: BarChart3, label: "Reports" },
    { Icon: Database, label: "Masters" },
  ];
  const flow: { Icon: Icon; label: string }[] = [
    { Icon: Mail, label: "Pre-Alert" },
    { Icon: FileText, label: "Document Check" },
    { Icon: Monitor, label: "ERP Ready" },
    { Icon: Ship, label: "Shipment Tracking" },
  ];
  return (
    <div className="flex overflow-hidden rounded-3xl border border-slate-200 bg-white shadow-2xl shadow-brand-900/15" aria-hidden>
      <div className="hidden w-40 shrink-0 flex-col gap-1 bg-ink p-3 text-white/85 sm:flex">
        <p className="mb-3 px-2 pt-1 text-base font-bold text-white">Cargora AI</p>
        {menu.map(({ Icon, label }, i) => (
          <span key={label} className={`flex items-center gap-2 rounded-lg px-2 py-1.5 text-sm ${i === 0 ? "bg-brand-600 text-white" : ""}`}>
            <Icon className="h-4 w-4" /> {label}
          </span>
        ))}
      </div>
      <div className="min-w-0 flex-1 p-4">
        <p className="text-lg font-bold text-ink">Operations Overview</p>
        <div className="mt-3 grid grid-cols-2 gap-2 lg:grid-cols-4">
          {stats.map(({ Icon, n, label, tone }) => (
            <div key={label} className={`flex items-center gap-2 rounded-xl p-2.5 ${tone}`}>
              <Icon className="h-5 w-5 shrink-0" />
              <div>
                <p className="text-lg font-bold leading-none text-ink">{n}</p>
                <p className="text-xs text-slate-600">{label}</p>
              </div>
            </div>
          ))}
        </div>
        <div className="mt-3 rounded-xl border border-slate-200">
          <p className="border-b border-slate-200 px-3 py-2 text-sm font-semibold text-ink">Recent Jobs</p>
          {jobs.map(({ no, Icon, mode, ref, who, status, tone }) => (
            <div key={no} className="grid grid-cols-[4.5rem_1fr_auto] items-center gap-2 border-b border-slate-100 px-3 py-2 text-xs text-slate-600 last:border-0 md:grid-cols-[4.5rem_6rem_6rem_1fr_auto]">
              <span className="font-medium text-ink">{no}</span>
              <span className="flex items-center gap-1"><Icon className="h-3.5 w-3.5 text-brand-600" />{mode}</span>
              <span className="hidden md:block">{ref}</span>
              <span className="hidden truncate md:block">{who}</span>
              <span className={`rounded-full px-2 py-0.5 font-semibold ${tone}`}>{status}</span>
            </div>
          ))}
        </div>
        <div className="mt-3 rounded-xl border border-slate-200 p-3">
          <p className="text-sm font-semibold text-ink">Import Workflow</p>
          <div className="mt-2 flex flex-wrap items-center gap-1.5">
            {flow.map(({ Icon, label }, i) => (
              <span key={label} className="flex items-center gap-1.5">
                <span className={`flex items-center gap-1.5 rounded-lg px-2 py-1.5 text-xs font-medium ${i < 3 ? "bg-emerald-50 text-emerald-700" : "bg-brand-50 text-brand-700"}`}>
                  <Icon className="h-4 w-4" /> {label}
                </span>
                {i < flow.length - 1 && <ArrowRight className="h-3.5 w-3.5 text-slate-400" />}
              </span>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}

function ContactLinks({ light = false }: { light?: boolean }) {
  const tone = light ? "text-white hover:text-cyan-200" : "text-ink hover:text-brand-700";
  return (
    <div className="flex flex-wrap items-center gap-x-6 gap-y-2 text-lg font-semibold">
      <a href={PHONE_LINK} className={`inline-flex items-center gap-2 ${tone}`}>
        <Phone className="h-5 w-5" /> Call {PHONE}
      </a>
      <a href={WHATSAPP_LINK} target="_blank" rel="noreferrer" className={`inline-flex items-center gap-2 ${tone}`}>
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
    <div className="min-h-svh bg-white text-ink">
      {/* Top bar */}
      <header className="sticky top-0 z-20 border-b border-slate-200 bg-white/95 backdrop-blur">
        <div className="mx-auto flex max-w-7xl items-center justify-between gap-4 px-5 py-3">
          <div className="flex items-center gap-4">
            <BrandLogo size={36} />
            <span className="hidden border-l border-slate-200 pl-4 text-xs leading-tight text-slate-500 sm:block">
              A Product by<br /><span className="text-sm font-bold text-ink">Axiora Labs</span>
            </span>
          </div>
          <nav className="hidden items-center gap-7 text-sm font-medium text-slate-600 lg:flex">
            <a href="#product" className="hover:text-brand-700">Product</a>
            <a href="#how" className="hover:text-brand-700">How It Works</a>
            <a href="#features" className="hover:text-brand-700">Features</a>
            <a href="#benefits" className="hover:text-brand-700">Benefits</a>
            <a href="#contact" className="hover:text-brand-700">Contact</a>
          </nav>
          <Button size="sm" onClick={() => navigate("/login")}>
            <LogIn className="h-4 w-4" /> Login
          </Button>
        </div>
      </header>

      {/* 1. Hero */}
      <section className="bg-gradient-to-b from-brand-50 via-white to-white">
        <div className="mx-auto grid max-w-7xl items-center gap-10 px-5 pb-10 pt-12 lg:grid-cols-[1fr_1.15fr] lg:pt-16">
          <div>
            <h1 className="text-4xl font-extrabold leading-tight tracking-tight sm:text-5xl">
              What If You Could Earn{" "}
              <span className="bg-gradient-to-r from-brand-600 to-cyan-500 bg-clip-text text-transparent">50% More Profit</span>{" "}
              in Just 3 Months?
            </h1>
            <p className="mt-5 text-xl text-slate-700">
              Cargora AI handles your complete shipment workflow, <b className="text-ink">from pre-alert to final billing.</b>
            </p>
            <p className="mt-3 text-base text-slate-600">
              Automate document processing, data validation, ERP preparation and shipment tracking. Let your
              existing team focus on customers, business growth and important decisions.
            </p>
            <div className="mt-7 flex flex-wrap gap-3">
              <Button onClick={goDemo} className="px-6 text-base">
                <CalendarCheck className="h-5 w-5" /> Book a Free Demo
              </Button>
              <Button variant="secondary" onClick={() => document.getElementById("how")?.scrollIntoView({ behavior: "smooth" })} className="px-6 text-base">
                <Play className="h-5 w-5" /> Explore How It Works
              </Button>
            </div>
            <div className="mt-7 flex flex-wrap gap-x-6 gap-y-3 text-base font-semibold text-ink">
              <span className="flex items-center gap-2"><Boxes className="h-6 w-6 text-brand-600" /> More Shipments</span>
              <span className="flex items-center gap-2"><Gauge className="h-6 w-6 text-brand-600" /> Better Margins</span>
              <span className="flex items-center gap-2"><Users className="h-6 w-6 text-brand-600" /> Same Team</span>
            </div>
            <p className="mt-5 text-sm italic text-slate-500">
              Built for Customs House Agents (CHAs), freight forwarders and logistics teams.
            </p>
          </div>
          <ProductPreview />
        </div>

        <div className="mx-auto grid max-w-7xl gap-3 px-5 pb-8 sm:grid-cols-2 lg:grid-cols-5">
          {HERO_TILES.map(({ Icon, title, body, tone }) => (
            <div key={title} className="flex gap-3 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
              <span className={`flex h-11 w-11 shrink-0 items-center justify-center rounded-xl ${tone}`}>
                <Icon className="h-6 w-6" />
              </span>
              <div>
                <p className="font-semibold text-ink">{title}</p>
                <p className="mt-0.5 text-sm text-slate-600">{body}</p>
              </div>
            </div>
          ))}
        </div>

        <div className="mx-auto max-w-7xl px-5 pb-12">
          <div className="flex flex-col gap-5 rounded-3xl bg-gradient-to-r from-brand-700 to-ink px-6 py-5 text-white md:flex-row md:items-center md:justify-between">
            <span className="flex items-center gap-3 text-xl font-bold">
              <Building2 className="h-9 w-9" /> Already Live at <span className="text-accent-300">4S Logistics</span>
            </span>
            <span className="flex items-center gap-3 text-lg font-semibold">
              <Package className="h-7 w-7" /> <span><span className="text-accent-300">2,500+</span> More Shipments. Same Team. Same Office.</span>
            </span>
            <a href={WHATSAPP_LINK} target="_blank" rel="noreferrer" className="inline-flex items-center gap-2 rounded-full bg-accent-500 px-5 py-2.5 font-bold text-white hover:bg-accent-600">
              <MessageCircle className="h-5 w-5" /> Call / WhatsApp: {PHONE}
            </a>
          </div>
        </div>
      </section>

      {/* 2. The challenge */}
      <section className="mx-auto max-w-7xl px-5 py-16">
        <div className="grid gap-10 lg:grid-cols-2 lg:items-center">
          <div>
            <SectionTitle kicker="The challenge" title="More Shipments. More Work. Same Team.">
              As your business grows, your team has more work to handle:
            </SectionTitle>
            <p className="mt-6 rounded-2xl bg-accent-50 p-5 text-lg font-semibold text-ink">
              Your team should focus on growing the business, not repetitive work.
            </p>
          </div>
          <ul className="grid gap-3 sm:grid-cols-2">
            {CHALLENGES.map((c) => (
              <li key={c} className="flex items-start gap-3 rounded-2xl border border-slate-200 p-4">
                <Clock className="mt-0.5 h-5 w-5 shrink-0 text-accent-500" />
                <span className="text-slate-700">{c}</span>
              </li>
            ))}
          </ul>
        </div>
      </section>

      {/* 3. Meet Cargora AI */}
      <section id="product" className="scroll-mt-20 bg-slate-50 py-16">
        <div className="mx-auto grid max-w-7xl gap-10 px-5 lg:grid-cols-2 lg:items-center">
          <div>
            <SectionTitle kicker="Meet Cargora AI" title="Let AI Handle the Repetitive Work.">
              Cargora AI works alongside your existing team and handles repetitive customs-clearance activities. From receiving a pre-alert to preparing the job for ERP submission, Cargora AI helps move the work forward.
            </SectionTitle>
          </div>
          <div className="rounded-3xl border border-slate-200 bg-white p-6 shadow-sm">
            <ul className="space-y-3">
              {MEET.map((m) => <Tick key={m}>{m}</Tick>)}
            </ul>
            <p className="mt-5 flex items-center gap-2 border-t border-slate-200 pt-4 font-semibold text-ink">
              <Users className="h-5 w-5 text-brand-600" /> Your operators review, approve and handle exceptions.
            </p>
          </div>
        </div>
      </section>

      {/* 4. How it works */}
      <section id="how" className="mx-auto max-w-7xl scroll-mt-20 px-5 py-16">
        <SectionTitle kicker="How Cargora AI works" title="From Pre-Alert to Job Completion" />
        <ol className="mt-10 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {STEPS.map(({ Icon, title, body }, i) => (
            <li key={title} className="relative rounded-2xl border border-slate-200 p-6">
              <span className="text-4xl font-extrabold text-brand-100">{String(i + 1).padStart(2, "0")}</span>
              <span className="absolute right-6 top-6 flex h-11 w-11 items-center justify-center rounded-xl bg-brand-600 text-white">
                <Icon className="h-6 w-6" />
              </span>
              <h3 className="mt-2 text-lg font-semibold text-ink">{title}</h3>
              <p className="mt-1 text-slate-600">{body}</p>
            </li>
          ))}
        </ol>
        <p className="mt-6 text-sm text-slate-600">
          See all 19 import steps and 11 export steps:{" "}
          <a href="/why-cargora.html#lifecycle" className="font-semibold text-brand-700 hover:underline">the full job lifecycle</a>.
        </p>
      </section>

      {/* 5. Features */}
      <section id="features" className="scroll-mt-20 bg-slate-50 py-16">
        <div className="mx-auto max-w-7xl px-5">
          <SectionTitle kicker="Product features" title="Everything Your Customs Team Needs in One Platform" />
          <div className="mt-10 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {FEATURES.map(({ Icon, title, body }) => (
              <div key={title} className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
                <span className="flex h-12 w-12 items-center justify-center rounded-xl bg-brand-50">
                  <Icon className="h-6 w-6 text-brand-600" />
                </span>
                <h3 className="mt-4 text-lg font-semibold text-ink">{title}</h3>
                <p className="mt-1 text-slate-600">{body}</p>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* 6. Live shipment visibility */}
      <section className="bg-ink text-white">
        <div className="mx-auto grid max-w-7xl gap-8 px-5 py-14 lg:grid-cols-2 lg:items-center">
          <div>
            <p className="text-sm font-semibold uppercase tracking-widest text-cyan-200">Live shipment visibility</p>
            <h2 className="mt-2 text-3xl font-bold tracking-tight sm:text-4xl">Know What Is Happening. Without Constant Follow-Up.</h2>
            <p className="mt-5 flex items-start gap-3 text-lg font-semibold text-accent-200">
              <Smartphone className="mt-0.5 h-6 w-6 shrink-0" /> Important updates come to your phone, helping your team act on time.
            </p>
          </div>
          <div className="grid gap-3 sm:grid-cols-2">
            {VISIBILITY.map((v) => (
              <span key={v} className="flex items-center gap-3 rounded-2xl bg-white/10 px-4 py-3 font-semibold ring-1 ring-white/15">
                <Bell className="h-5 w-5 text-accent-300" /> {v}
              </span>
            ))}
          </div>
        </div>
      </section>

      {/* 7. Benefits */}
      <section id="benefits" className="mx-auto max-w-7xl scroll-mt-20 px-5 py-16">
        <SectionTitle kicker="Business benefits" title="Grow Your Business with Your Existing Team." />
        <div className="mt-10 grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
          {BENEFITS.map(({ Icon, title, body }) => (
            <div key={title} className="rounded-2xl border border-slate-200 p-5">
              <Icon className="h-8 w-8 text-emerald-600" />
              <h3 className="mt-3 text-lg font-semibold text-ink">{title}</h3>
              <p className="mt-1 text-sm text-slate-600">{body}</p>
            </div>
          ))}
        </div>
      </section>

      {/* 8. Customer success */}
      <section className="mx-auto max-w-7xl px-5 pb-16">
        <div className="flex flex-col gap-6 rounded-3xl border border-brand-100 bg-brand-50 p-8 md:flex-row md:items-center">
          <span className="flex h-20 w-20 shrink-0 items-center justify-center rounded-2xl bg-brand-600">
            <Building2 className="h-10 w-10 text-white" />
          </span>
          <div>
            <p className="text-sm font-semibold uppercase tracking-widest text-brand-700">Customer success</p>
            <h2 className="mt-1 text-2xl font-bold tracking-tight text-ink">Cargora AI Is Already Live at 4S Logistics</h2>
            <p className="mt-2 text-3xl font-bold tracking-tight">
              <span className="text-accent-500">2,500+</span> More Shipments. Same Team. Same Office.
            </p>
            <p className="mt-2 max-w-3xl text-slate-600">
              Cargora AI is implemented in a leading customs-clearance operation in Chennai, helping the business
              handle an additional 2,500 shipments with its existing employees and office infrastructure.{" "}
              <a href="/case-studies/4s.html" className="font-semibold text-brand-700 hover:underline">Read the 4S case study</a>
            </p>
          </div>
        </div>
      </section>

      {/* 9. Who can use it */}
      <section className="bg-slate-50 py-16">
        <div className="mx-auto grid max-w-7xl gap-10 px-5 lg:grid-cols-2 lg:items-center">
          <SectionTitle kicker="Who can use Cargora AI?" title="Built for the Logistics and Customs Industry" />
          <div>
            <ul className="grid gap-3 sm:grid-cols-2">
              {WHO.map((w) => <Tick key={w}>{w}</Tick>)}
            </ul>
            <p className="mt-6 font-semibold text-ink">Supports these workflows:</p>
            <div className="mt-3 flex flex-wrap gap-2">
              {SHIPMENT_TYPES.map(({ Icon, label }) => (
                <span key={label} className="inline-flex items-center gap-2 rounded-full border border-slate-200 bg-white px-4 py-2 font-semibold text-ink">
                  <Icon className="h-4 w-4 text-brand-600" /> {label}
                </span>
              ))}
            </div>
          </div>
        </div>
      </section>

      {/* 10. Final call to action */}
      <section id="contact" className="scroll-mt-20 bg-gradient-to-br from-brand-700 to-ink text-white">
        <div className="mx-auto max-w-7xl px-5 py-16 text-center">
          <Sparkles className="mx-auto h-10 w-10 text-accent-300" />
          <h2 className="mt-3 text-3xl font-bold tracking-tight sm:text-4xl">Ready to Handle More Shipments?</h2>
          <p className="mx-auto mt-3 max-w-2xl text-lg text-white/90">
            See how Cargora AI works with your existing team and ERP workflow.
          </p>
          <p className="mx-auto mt-2 max-w-2xl text-white/80">
            Share 2-3 recent pre-alerts. We will demonstrate how Cargora AI reads your documents, prepares the job
            and tracks shipment updates.
          </p>
          <Button variant="accent" onClick={goDemo} className="mt-8 px-8 text-base">
            <CalendarCheck className="h-5 w-5" /> Book a 30-Minute Demo
          </Button>
          <div className="mt-8 flex justify-center">
            <ContactLinks light />
          </div>
        </div>
      </section>

      <footer className="border-t border-slate-200">
        <div className="mx-auto flex max-w-7xl flex-col gap-3 px-5 py-6 text-sm text-slate-500 sm:flex-row sm:items-center sm:justify-between">
          <p><b className="text-ink">CARGORA AI</b> · An AI Customs Clearance Workforce by Axiora Labs AI · © {new Date().getFullYear()}</p>
          <div className="flex gap-5">
            <a href="/why-cargora.html" className="hover:text-brand-700">Why Cargora</a>
            <a href="/case-studies/4s.html" className="hover:text-brand-700">4S case study</a>
            <a href="/login" className="hover:text-brand-700">Login</a>
          </div>
        </div>
      </footer>
    </div>
  );
}
