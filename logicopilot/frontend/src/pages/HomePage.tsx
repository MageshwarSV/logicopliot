import type { ComponentType } from "react";
import { Navigate, useNavigate } from "react-router-dom";
import {
  Bell,
  BellRing,
  Bot,
  Boxes,
  Building2,
  CalendarCheck,
  ChartLine,
  CheckCircle2,
  ClipboardCheck,
  Coins,
  FileSearch,
  Gauge,
  Inbox,
  LifeBuoy,
  Mail,
  MessageCircle,
  Monitor,
  Phone,
  Printer,
  ScanSearch,
  ShieldCheck,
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
import { BRAND } from "../brand";

// Public home page of cargora.axioralabs.ai: what Cargora is and everything it does, for the
// owner of an Indian customs brokerage (CHA). Signed-in users never see it - they go straight
// to their own portal. The demo form lives on /why-cargora.html, which also has the 19-step
// import and 11-step export lifecycles.

type Icon = ComponentType<{ className?: string }>;

const PHONE = "70122 65395";
const PHONE_LINK = "tel:+917012265395";
const WHATSAPP_LINK = "https://wa.me/917012265395";
const DEMO_LINK = "/why-cargora.html#demo";

const PAINS: { Icon: Icon; text: string }[] = [
  { Icon: Mail, text: "Reading pre-alerts and documents" },
  { Icon: Monitor, text: "Job creation and ERP data entry" },
  { Icon: Users, text: "Following IGM, exam and out of charge" },
  { Icon: Printer, text: "Printing and updating jobs" },
];

const FLOW: { Icon: Icon; title: string; body: string }[] = [
  { Icon: Inbox, title: "Pre-alert arrives", body: "The job opens by itself from the email, with every attachment." },
  { Icon: FileSearch, title: "Documents read", body: "Invoice, packing list, B/L, AWB and more, read and sorted." },
  { Icon: ClipboardCheck, title: "Checked and filled", body: "Values cross-checked, then entered into your ERP." },
  { Icon: Ship, title: "Shipment tracked", body: "IGM, arrival, BE, exam and out of charge followed for you." },
  { Icon: Users, title: "Your team decides", body: "Operators review, approve and handle the exceptions." },
];

const FEATURES: { group: string; items: { Icon: Icon; title: string; body: string }[] }[] = [
  {
    group: "From email to ERP",
    items: [
      { Icon: Inbox, title: "Email intake", body: "Watches your mailbox, opens the job and assigns it. Zip and Excel attachments included." },
      { Icon: ScanSearch, title: "Reads every document", body: "Invoices, packing lists, B/L, AWB, line items. Facts in the mail body, like the MBL, are picked up too." },
      { Icon: ShieldCheck, title: "Checks before the ERP does", body: "Mandatory fields, values across documents, currency, and CTH against the Indian Customs Tariff." },
      { Icon: Bot, title: "Fills your ERP", body: "Enters the job into your existing ERP. The operator only checks and approves the checklist." },
    ],
  },
  {
    group: "Track every shipment",
    items: [
      { Icon: Ship, title: "Container and customs tracking", body: "IGM, inward, port-in, CFS-in and out, port-out, followed automatically for every container." },
      { Icon: ClipboardCheck, title: "Bill of Entry status", body: "Query, rejection, assessment, examination and out of charge, read as they happen." },
      { Icon: BellRing, title: "Alerts on the phone", body: "Operators get their own shipments on the Cargora phone app. Managers get a daily summary." },
      { Icon: Printer, title: "Auto print", body: "The papers your office prints for each job, printed by themselves when you switch it on." },
    ],
  },
  {
    group: "Run the business",
    items: [
      { Icon: ChartLine, title: "Owner dashboards", body: "Jobs, growth, drops and team productivity by shipment type and branch." },
      { Icon: MessageCircle, title: "WhatsApp snapshots", body: "The day's numbers sent to your management group on WhatsApp." },
      { Icon: Sparkles, title: "Skills, your way", body: "Teach Cargora how your office works. Each skill is reviewed and approved before it runs." },
      { Icon: LifeBuoy, title: "Watched and supported", body: "A support team and a watchdog watch every job, and fix and retry what fails." },
    ],
  },
];

const RESULTS: { Icon: Icon; title: string; body: string }[] = [
  { Icon: TrendingUp, title: "More shipments", body: "Handle more jobs with the team you have." },
  { Icon: Coins, title: "Higher margins", body: "Less manual effort and lower cost per job." },
  { Icon: Timer, title: "Faster operations", body: "Pre-alert to checklist in minutes, not hours." },
  { Icon: Gauge, title: "Better visibility", body: "Less status chasing and follow-up." },
];

const STEPS: { title: string; body: string }[] = [
  { title: "1. A demo on your documents", body: "Share 2-3 recent pre-alerts. We run them through Cargora in front of you." },
  { title: "2. A 30-day pilot", body: "One shipment type and one branch, with a target agreed at the start." },
  { title: "3. Go live", body: "Your mailbox and ERP connected, your team trained, more shipment types when ready." },
];

function goDemo() {
  window.location.href = DEMO_LINK;
}

function ContactLinks({ light = false }: { light?: boolean }) {
  const tone = light ? "text-white hover:text-cyan-200" : "text-ink hover:text-brand-700";
  return (
    <div className="flex flex-wrap items-center gap-x-6 gap-y-2 text-base font-semibold">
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
        <div className="mx-auto flex max-w-6xl items-center justify-between gap-4 px-5 py-3">
          <BrandLogo size={36} />
          <nav className="hidden items-center gap-6 text-sm font-medium text-slate-600 md:flex">
            <a href="#how" className="hover:text-brand-700">How it works</a>
            <a href="#features" className="hover:text-brand-700">Features</a>
            <a href="#proof" className="hover:text-brand-700">Customers</a>
            <a href="/why-cargora.html#lifecycle" className="hover:text-brand-700">Job lifecycle</a>
          </nav>
          <div className="flex items-center gap-2">
            <Button variant="secondary" size="sm" onClick={() => navigate("/login")}>Sign in</Button>
            <Button variant="accent" size="sm" onClick={goDemo}>Book a demo</Button>
          </div>
        </div>
      </header>

      {/* Hero */}
      <section className="bg-gradient-to-br from-brand-600 via-brand-800 to-ink text-white">
        <div className="mx-auto grid max-w-6xl gap-10 px-5 py-16 lg:grid-cols-[1.3fr_1fr] lg:py-20">
          <div>
            <p className="inline-flex rounded-full bg-white/15 px-3 py-1 text-sm font-semibold ring-1 ring-white/25">
              For CHA businesses · {BRAND.tagline}
            </p>
            <h1 className="mt-5 text-4xl font-bold leading-tight tracking-tight sm:text-5xl">
              What if you could earn <span className="text-accent-300">50% more profit</span> in just 3 months?
            </h1>
            <p className="mt-5 max-w-xl text-lg text-white/90">
              With your existing team and office space, powered by AI. Cargora reads every pre-alert,
              checks the documents, fills your ERP and follows each shipment until it is cleared.
            </p>
            <div className="mt-8 flex flex-wrap gap-3">
              <Button variant="accent" onClick={goDemo} className="px-6 text-base">
                <CalendarCheck className="h-5 w-5" /> Book a 30-minute demo
              </Button>
              <Button variant="secondary" onClick={() => navigate("/login")} className="px-6 text-base">
                Sign in
              </Button>
            </div>
            <div className="mt-6">
              <ContactLinks light />
            </div>
          </div>

          <div className="rounded-2xl bg-white/10 p-6 ring-1 ring-white/20 backdrop-blur-sm">
            <p className="text-sm font-semibold uppercase tracking-widest text-cyan-200">Too much time on repetitive work?</p>
            <ul className="mt-4 space-y-4">
              {PAINS.map(({ Icon, text }) => (
                <li key={text} className="flex items-center gap-3">
                  <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-white/15">
                    <Icon className="h-5 w-5" />
                  </span>
                  <span className="text-base font-medium">{text}</span>
                </li>
              ))}
            </ul>
            <p className="mt-5 border-t border-white/20 pt-4 text-base font-semibold text-accent-200">
              Cargora does all of this. Your team just verifies and sends.
            </p>
          </div>
        </div>
      </section>

      {/* How it works */}
      <section id="how" className="mx-auto max-w-6xl scroll-mt-20 px-5 py-16">
        <h2 className="text-3xl font-bold tracking-tight">
          Turn pre-alerts into checklists in <span className="text-brand-600">10 minutes</span>
        </h2>
        <p className="mt-2 max-w-2xl text-slate-600">Five steps, from the email in your inbox to a cleared shipment.</p>
        <ol className="mt-8 grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
          {FLOW.map(({ Icon, title, body }, i) => (
            <li key={title} className="rounded-2xl border border-slate-200 bg-slate-50 p-5">
              <div className="flex items-center gap-3">
                <span className="flex h-10 w-10 items-center justify-center rounded-full bg-brand-600 text-sm font-bold text-white">{i + 1}</span>
                <Icon className="h-6 w-6 text-brand-600" />
              </div>
              <h3 className="mt-4 text-lg font-semibold">{title}</h3>
              <p className="mt-1 text-sm text-slate-600">{body}</p>
            </li>
          ))}
        </ol>
      </section>

      {/* Features */}
      <section id="features" className="scroll-mt-20 bg-slate-50 py-16">
        <div className="mx-auto max-w-6xl px-5">
          <h2 className="text-3xl font-bold tracking-tight">Everything Cargora does for your office</h2>
          <p className="mt-2 max-w-2xl text-slate-600">
            One AI workforce for import and export, air and sea, every branch.
          </p>
          <div className="mt-10 space-y-10">
            {FEATURES.map(({ group, items }) => (
              <div key={group}>
                <h3 className="text-sm font-semibold uppercase tracking-widest text-brand-700">{group}</h3>
                <div className="mt-4 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
                  {items.map(({ Icon, title, body }) => (
                    <div key={title} className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
                      <span className="flex h-11 w-11 items-center justify-center rounded-xl bg-brand-50">
                        <Icon className="h-6 w-6 text-brand-600" />
                      </span>
                      <h4 className="mt-4 text-base font-semibold">{title}</h4>
                      <p className="mt-1 text-sm text-slate-600">{body}</p>
                    </div>
                  ))}
                </div>
              </div>
            ))}
          </div>
          <p className="mt-8 text-sm text-slate-600">
            See all 19 import steps and 11 export steps, and which ones Cargora handles:{" "}
            <a href="/why-cargora.html#lifecycle" className="font-semibold text-brand-700 hover:underline">the job lifecycle</a>.
          </p>
        </div>
      </section>

      {/* Phone alerts strip */}
      <section className="bg-ink text-white">
        <div className="mx-auto flex max-w-6xl flex-col gap-6 px-5 py-10 md:flex-row md:items-center md:justify-between">
          <div className="flex items-center gap-4">
            <span className="flex h-14 w-14 shrink-0 items-center justify-center rounded-2xl bg-accent-500">
              <Smartphone className="h-7 w-7" />
            </span>
            <p className="text-2xl font-bold">
              Know about <span className="text-accent-300">every query, exam and OOC</span> on your phone.
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            {["IGM", "BE query", "Examination", "Out of charge", "Container tracking"].map((t) => (
              <span key={t} className="inline-flex items-center gap-1.5 rounded-full bg-white/10 px-3 py-1.5 text-sm font-semibold ring-1 ring-white/20">
                <Bell className="h-4 w-4 text-accent-300" /> {t}
              </span>
            ))}
          </div>
        </div>
      </section>

      {/* Results */}
      <section className="mx-auto max-w-6xl px-5 py-16">
        <h2 className="text-3xl font-bold tracking-tight">The result for your business</h2>
        <div className="mt-8 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {RESULTS.map(({ Icon, title, body }) => (
            <div key={title} className="rounded-2xl border border-slate-200 p-5">
              <Icon className="h-8 w-8 text-emerald-600" />
              <h3 className="mt-3 text-lg font-semibold">{title}</h3>
              <p className="mt-1 text-sm text-slate-600">{body}</p>
            </div>
          ))}
        </div>
      </section>

      {/* Proof */}
      <section id="proof" className="mx-auto max-w-6xl scroll-mt-20 px-5 pb-16">
        <div className="flex flex-col gap-6 rounded-3xl border border-brand-100 bg-brand-50 p-8 md:flex-row md:items-center">
          <span className="flex h-20 w-20 shrink-0 items-center justify-center rounded-2xl bg-brand-600">
            <Building2 className="h-10 w-10 text-white" />
          </span>
          <div>
            <p className="text-sm font-semibold uppercase tracking-widest text-brand-700">Already live at 4S Logistics, Chennai</p>
            <p className="mt-2 text-3xl font-bold tracking-tight">
              <span className="text-accent-500">2,500</span> more shipments. Same team. Same office.
            </p>
            <p className="mt-2 max-w-3xl text-slate-600">
              A leading CHA in Chennai now handles an additional 2,500 shipments with its existing
              employees and office, powered by Cargora.{" "}
              <a href="/case-studies/4s.html" className="font-semibold text-brand-700 hover:underline">Read the 4S case study</a>
            </p>
          </div>
        </div>
      </section>

      {/* Demo */}
      <section className="bg-gradient-to-br from-brand-700 to-ink text-white">
        <div className="mx-auto max-w-6xl px-5 py-16">
          <div className="flex flex-col gap-6 md:flex-row md:items-end md:justify-between">
            <div>
              <h2 className="text-3xl font-bold tracking-tight">See Cargora working on your own shipments</h2>
              <p className="mt-2 max-w-2xl text-white/85">
                Share 2-3 recent pre-alerts. We show how Cargora reads them and prepares the job, in about 30 minutes.
              </p>
            </div>
            <Button variant="accent" onClick={goDemo} className="px-6 text-base">
              <CalendarCheck className="h-5 w-5" /> Book a 30-minute demo
            </Button>
          </div>
          <div className="mt-8 grid gap-4 md:grid-cols-3">
            {STEPS.map(({ title, body }) => (
              <div key={title} className="rounded-2xl bg-white/10 p-5 ring-1 ring-white/15">
                <p className="flex items-center gap-2 font-semibold">
                  <CheckCircle2 className="h-5 w-5 text-cyan-200" /> {title}
                </p>
                <p className="mt-1 text-sm text-white/85">{body}</p>
              </div>
            ))}
          </div>
          <div className="mt-8">
            <ContactLinks light />
          </div>
        </div>
      </section>

      <footer className="border-t border-slate-200">
        <div className="mx-auto flex max-w-6xl flex-col gap-3 px-5 py-6 text-sm text-slate-500 sm:flex-row sm:items-center sm:justify-between">
          <p className="flex items-center gap-2">
            <Boxes className="h-4 w-4" /> Cargora by Axiora Labs · © {new Date().getFullYear()}
          </p>
          <div className="flex gap-5">
            <a href="/why-cargora.html" className="hover:text-brand-700">Why Cargora</a>
            <a href="/case-studies/4s.html" className="hover:text-brand-700">4S case study</a>
            <a href="/login" className="hover:text-brand-700">Sign in</a>
          </div>
        </div>
      </footer>
    </div>
  );
}
