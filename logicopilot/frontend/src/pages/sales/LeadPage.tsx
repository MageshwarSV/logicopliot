/** One lead (2026-12-22 redesign): the header (ERP, stage, interest, score, owner, Won / Lost, a clickable stage
 * bar, quick actions), the Activity timeline on the left (activities + demos in one list, "Add a note or log a
 * call" on top) with Details and Commercials, and on the right the ONE Next step, People and the Pitch for the
 * lead's ERP (from the ERP list). Backend GET /sales/leads/{id}. */
import { useState, type ReactNode } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import {
  ArrowLeft, CalendarClock, Check, Mail, MessageCircle, NotebookPen, Pause, Pencil, Phone, Plus, Presentation, RotateCcw, Star, Trash2, Trophy, XCircle,
} from "lucide-react";
import * as S from "../../api/sales";
import { Button } from "../../components/ui/Button";
import { Card } from "../../components/ui/Card";
import { EmptyState } from "../../components/ui/EmptyState";
import { Input, Select } from "../../components/ui/Input";
import { Modal } from "../../components/ui/Modal";
import { Pill } from "../../components/ui/StatusBadge";
import { Tabs } from "../../components/ui/Tabs";
import {
  BUSINESS_LABEL, ErpPill, ErrorText, FIT_LABEL, KIND_LABEL, LOST_LABEL, ONBOARDING_LABEL, OUTCOME_LABEL, PLAN_LABEL, SOURCE_LABEL, STAGE_LABEL,
  Section, StagePill, TextArea, apiError, edgeOf, istDate, istDateTime, plainDate, rupees, telOf, todayIst, useLoad, useSales, waOf,
} from "./crm";
import { LeadFormModal } from "./LeadsPage";
import { INTEREST_LABEL, NextStepModal, STEP_LABEL, ScoreBadge, dueText } from "./leadParts";
import {
  DemoFeedbackModal, DemoModal, DemoMoveModal, FollowUpDoneModal, FollowUpModal, HandoverModal, LostModal, ProposalModal, WonModal,
} from "./modals";
import { AfterCallModal } from "./PhoneApp";
import { RoleSelect } from "./RoleSelect";

type Dialog =
  | { k: "edit" } | { k: "demo"; demo?: S.Demo } | { k: "feedback"; demo: S.Demo } | { k: "move"; demo: S.Demo; cancel?: boolean }
  | { k: "fu"; fu?: S.FollowUp } | { k: "fuDone"; fu: S.FollowUp } | { k: "next" } | { k: "person"; person?: S.Contact }
  | { k: "proposal" } | { k: "call" } | { k: "won" } | { k: "lost" } | { k: "handover" } | null;

/** The stage bar: the way forward (On Hold and Lost are buttons). */
const BAR: { stage: S.Stage; label: string }[] = [
  { stage: "new", label: "New" }, { stage: "trying", label: "Trying" }, { stage: "discussion", label: "Discussion" }, { stage: "demo_scheduled", label: "Demo" },
  { stage: "decision_pending", label: "Decision" }, { stage: "implementation_pending", label: "Implementation" }, { stage: "won", label: "Won" },
];
const INTEREST_TONE = { hot: "rose", warm: "amber", cold: "slate" } as const;

export function LeadPage() {
  const { id = "" } = useParams();
  const { data: lead, error, reload, setData } = useLoad(() => S.getLead(id), [id]);
  const [tab, setTab] = useState("activity");
  const [params] = useSearchParams();
  // Demo / Follow up pages (2026-12-23) open a lead straight at its demo booking or the hand-over
  const [dialog, setDialog] = useState<Dialog>(() =>
    params.get("do") === "demo" ? { k: "demo" } : params.get("do") === "handover" ? { k: "handover" } : null);
  const [msg, setMsg] = useState<string | null>(null);
  const [kind, setKind] = useState("note");
  if (error) return <div className="space-y-3"><BackLink /><ErrorText msg={error} /></div>;
  if (!lead) return <p className="text-sm text-slate-500">Loading…</p>;
  const open = S.OPEN_STAGES.includes(lead.stage);
  const done = () => { setDialog(null); reload(); };
  const run = async (f: () => Promise<S.LeadFull>) => { setMsg(null); try { setData(await f()); } catch (e) { setMsg(apiError(e, "Could not save.")); } };
  const lastProposal = lead.proposals[0];
  const wa = waOf(lead.phone);
  const at = BAR.findIndex((b) => b.stage === lead.stage);
  const line = [lead.address || [lead.area, lead.city].filter(Boolean).join(", "), lead.website,
    lead.streams.join(", "), lead.business_type ? BUSINESS_LABEL[lead.business_type] : ""]
    .filter(Boolean).join(" · ");
  const pickStage = (s: S.Stage) => {
    if (!open || s === lead.stage) return;
    if (s === "won") setDialog({ k: "won" });
    else if (s === "implementation_pending" && !lead.customer) setDialog({ k: "handover" });   // sales ends here
    else void run(() => S.setStage(lead.id, s));
  };

  return (
    <div className="space-y-5">
      <BackLink />
      {/* the three things done with a lead on the phone, first */}
      <div className="grid grid-cols-3 gap-2 sm:hidden">
        {lead.phone ? <a href={telOf(lead.phone)} data-lead={lead.id} className="inline-flex min-h-12 items-center justify-center gap-1.5 rounded-xl bg-emerald-700 text-sm font-semibold text-white"><Phone className="h-4 w-4" />Call</a> : <span />}
        {wa ? <a href={wa} target="_blank" rel="noreferrer" className="inline-flex min-h-12 items-center justify-center gap-1.5 rounded-xl bg-brand-600 text-sm font-semibold text-white"><MessageCircle className="h-4 w-4" />WhatsApp</a> : <span />}
        <Button variant="accent" className="min-h-12 !px-2" onClick={() => setDialog({ k: "call" })}><NotebookPen className="h-4 w-4" />Log call</Button>
      </div>
      <Card className={`p-5 ${edgeOf("brand")}`}>
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="text-2xl font-bold text-ink">{lead.company}</h2>
              {lead.erp ? <ErpPill erp={`${lead.erp}${lead.erp_fit !== "unknown" ? ` · ${FIT_LABEL[lead.erp_fit]}` : ""}`} fit={lead.erp_fit} /> : <Pill>ERP ?</Pill>}
              <StagePill stage={lead.stage} />
              {lead.interest && <Pill tone={INTEREST_TONE[lead.interest]}>{INTEREST_LABEL[lead.interest]}</Pill>}
            </div>
            <p className="mt-1 text-sm text-slate-600">{line || "No address or size yet - Edit to add them."}</p>
          </div>
          <div className="flex flex-wrap items-center gap-3">
            <span className="inline-flex items-center gap-2 text-sm text-slate-600"><ScoreBadge score={lead.score} />Owner <b className="text-ink">{lead.owner_name || "nobody yet"}</b></span>
            {open && <>
              <Button variant="accent" onClick={() => setDialog({ k: "won" })}><span className="inline-flex items-center gap-1.5"><Trophy className="h-4 w-4" />Won</span></Button>
              <Button variant="secondary" onClick={() => setDialog({ k: "lost" })}><span className="inline-flex items-center gap-1.5"><XCircle className="h-4 w-4" />Lost</span></Button>
              {lead.stage !== "on_hold" && <Button variant="ghost" onClick={() => void run(() => S.setStage(lead.id, "on_hold"))}><span className="inline-flex items-center gap-1.5"><Pause className="h-4 w-4" />On hold</span></Button>}
            </>}
            {lead.stage === "lost" && (
              <Button variant="secondary" onClick={() => void run(() => S.reopenLead(lead.id))}><span className="inline-flex items-center gap-1.5"><RotateCcw className="h-4 w-4" />Reopen</span></Button>
            )}
          </div>
        </div>

        <JobsAMonth key={lead.jobs_month ?? 0} lead={lead} onSaved={reload} />
        <div className="mt-4 sm:hidden">
          <div className="grid grid-cols-7 gap-1" aria-hidden>
            {BAR.map((b, i) => <span key={b.stage} className={`h-2.5 rounded-full ${i === at ? "bg-accent-500" : at >= 0 && i < at ? "bg-brand-600" : "bg-slate-200"}`} />)}
          </div>
          {open ? (
            <select aria-label="Stage" value={lead.stage} onChange={(e) => pickStage(e.target.value as S.Stage)} className="mt-2 min-h-11 w-full rounded-lg border border-slate-200 bg-white px-3 text-sm font-semibold text-ink">
              {[...BAR.map((b) => b.stage), ...(BAR.some((b) => b.stage === lead.stage) ? [] : [lead.stage])].map((s) => <option key={s} value={s}>Stage: {STAGE_LABEL[s]}</option>)}
            </select>
          ) : <p className="mt-2 text-sm font-semibold text-ink">{STAGE_LABEL[lead.stage]}</p>}
        </div>
        <div className="mt-4 hidden grid-cols-7 gap-1 sm:grid" role="group" aria-label="Stage">
          {BAR.map((b, i) => {
            const now = i === at;
            const past = at >= 0 && i < at;
            return (
              <button key={b.stage} type="button" disabled={!open} onClick={() => pickStage(b.stage)}
                title={open ? `Move to ${STAGE_LABEL[b.stage]}` : STAGE_LABEL[b.stage]}
                className={`truncate rounded-md px-2 py-1.5 text-xs font-semibold transition ${now ? "bg-brand-600 text-white" : past ? "bg-brand-100 text-brand-800" : "bg-slate-100 text-slate-500"} ${open && !now ? "hover:bg-brand-200" : ""}`}>
                {b.label}
              </button>
            );
          })}
        </div>
        {lead.stage === "trying" && <p className="mt-2 text-sm text-slate-600">{lead.no_answer_count ? `Not reached yet - ${lead.no_answer_count} of ${S.TRIES} attempts made.` : "Not reached yet."}</p>}
        {lead.stage === "on_hold" && <p className="mt-2 text-sm text-slate-600">On hold - the next talk moves it again.</p>}

        <div className="mt-4 flex flex-wrap gap-2">
          {lead.phone && <a href={telOf(lead.phone)} data-lead={lead.id} className="hidden items-center gap-1.5 rounded-lg bg-brand-600 px-3 sm:inline-flex py-1.5 text-sm font-semibold text-white hover:bg-brand-700"><Phone className="h-4 w-4" />Call</a>}
          {wa && <span className="hidden sm:contents"><QuickLink href={wa} external icon={<MessageCircle className="h-4 w-4" />}>WhatsApp</QuickLink></span>}
          {lead.email && <QuickLink href={`mailto:${lead.email}`} icon={<Mail className="h-4 w-4" />}>Email</QuickLink>}
          {open && <Button size="sm" variant="secondary" onClick={() => setDialog({ k: "demo" })}><span className="inline-flex items-center gap-1.5"><Presentation className="h-4 w-4" />Book demo / meeting</span></Button>}
          <Button size="sm" variant="secondary" className="hidden sm:inline-flex" onClick={() => setDialog({ k: "call" })}><span className="inline-flex items-center gap-1.5"><NotebookPen className="h-4 w-4" />Log call</span></Button>
          <Button size="sm" variant="secondary" onClick={() => setDialog({ k: "edit" })}><span className="inline-flex items-center gap-1.5"><Pencil className="h-4 w-4" />Edit</span></Button>
        </div>
        {lead.stage === "lost" && (
          <p className="mt-4 rounded-lg bg-rose-50 px-3.5 py-2.5 text-sm text-rose-700">
            Lost: {LOST_LABEL[lead.lost_reason] ?? lead.lost_reason}{lead.lost_competitor ? ` (to ${lead.lost_competitor})` : ""}{lead.lost_remarks ? ` - ${lead.lost_remarks}` : ""}
          </p>
        )}
        <ErrorText msg={msg} />
      </Card>

      <div className="grid gap-5 lg:grid-cols-3">
        <div className="space-y-4 lg:col-span-2">
          <Tabs value={tab} onChange={setTab} items={[
            { key: "activity", label: "Activity", count: lead.activities.length + lead.demos.length },
            { key: "details", label: "Details" },
            { key: "commercials", label: "Commercials", count: lead.proposals.length },
          ]} />
          {tab === "activity" && <Timeline lead={lead} onSaved={setData} kind={kind} setKind={setKind} onDemo={(d) => setDialog(d)} />}
          {tab === "details" && <Overview lead={lead} />}
          {tab === "commercials" && <Commercials lead={lead} onNew={() => setDialog({ k: "proposal" })} onChanged={reload} onHandover={() => pickStage("implementation_pending")} />}
        </div>
        <div className="space-y-4">
          <NextStepBox lead={lead} onDone={(fu) => setDialog(fu.kind === "call" ? { k: "call" } : { k: "fuDone", fu: { ...fu, company: lead.company } })}
            onMove={(fu) => setDialog({ k: "fu", fu })} onSet={() => setDialog({ k: "next" })} />
          <People lead={lead} onAdd={() => setDialog({ k: "person" })} onEdit={(p) => setDialog({ k: "person", person: p })} />
          <Pitch lead={lead} />
        </div>
      </div>

      {dialog?.k === "handover" && <HandoverModal lead={lead} onClose={() => setDialog(null)} onDone={done} />}
      {dialog?.k === "call" && <AfterCallModal leadId={lead.id} onClose={() => setDialog(null)} onDone={done} />}
      {dialog?.k === "edit" && <LeadFormModal lead={lead} onClose={() => setDialog(null)} onSaved={done} />}
      {dialog?.k === "demo" && <DemoModal lead={lead} demo={dialog.demo} onClose={() => setDialog(null)} onDone={done} />}
      {dialog?.k === "feedback" && <DemoFeedbackModal demo={{ ...dialog.demo, company: lead.company }} decider={lead.decision_maker} onClose={() => setDialog(null)} onDone={done} />}
      {dialog?.k === "move" && <DemoMoveModal demo={dialog.demo} cancel={dialog.cancel} onClose={() => setDialog(null)} onDone={done} />}
      {dialog?.k === "fu" && <FollowUpModal leadId={lead.id} followup={dialog.fu} onClose={() => setDialog(null)} onDone={done} />}
      {dialog?.k === "fuDone" && <FollowUpDoneModal followup={dialog.fu} onClose={() => setDialog(null)} onDone={done} />}
      {dialog?.k === "next" && <NextStepModal ids={[lead.id]} onClose={() => setDialog(null)} onDone={done} />}
      {dialog?.k === "person" && <PersonModal lead={lead} person={dialog.person} onClose={() => setDialog(null)} onDone={done} />}
      {dialog?.k === "proposal" && <ProposalModal lead={lead} last={lastProposal} onClose={() => setDialog(null)} onDone={done} />}
      {dialog?.k === "won" && <WonModal lead={lead} last={lastProposal} onClose={() => setDialog(null)} onDone={done} />}
      {dialog?.k === "lost" && <LostModal lead={lead} onClose={() => setDialog(null)} onDone={done} />}
    </div>
  );
}

function BackLink() {
  return <Link to="/sales/leads" className="inline-flex items-center gap-1.5 text-sm font-medium text-brand-600 hover:text-brand-700"><ArrowLeft className="h-4 w-4" />Leads</Link>;
}

function QuickLink({ href, icon, children, external }: { href: string; icon: ReactNode; children: ReactNode; external?: boolean }) {
  return (
    <a href={href} {...(external ? { target: "_blank", rel: "noreferrer" } : {})}
       className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-sm font-medium text-slate-700 hover:bg-slate-50">
      {icon}{children}
    </a>
  );
}

function Pair({ k, v }: { k: string; v: ReactNode }) {
  return <div className="flex gap-2"><dt className="shrink-0 text-slate-500">{k}:</dt><dd className="min-w-0 break-words text-slate-800">{v}</dd></div>;
}

/** The ONE next step: what and when (red when late), Done / Reschedule; an open lead without one says so in red. */
function NextStepBox({ lead, onDone, onMove, onSet }: { lead: S.LeadFull; onDone: (f: S.FollowUp) => void; onMove: (f: S.FollowUp) => void; onSet: () => void }) {
  const open = S.OPEN_STAGES.includes(lead.stage);
  const f = lead.next_followup;
  if (!open) return null;
  if (!f) {
    return (
      <Card className="border-rose-200 bg-rose-50 p-4">
        <p className="text-xs font-semibold uppercase tracking-wider text-rose-700">Next step</p>
        <p className="mt-1 font-semibold text-rose-800">None - every open lead needs one.</p>
        {lead.no_followup_reason && <p className="mt-1 text-sm text-rose-700">Reason given: {lead.no_followup_reason}</p>}
        <Button size="sm" className="mt-3" onClick={onSet}><span className="inline-flex items-center gap-1.5"><Plus className="h-4 w-4" />Set next step</span></Button>
      </Card>
    );
  }
  const due = dueText(f.due_at);
  const label = STEP_LABEL[f.step ?? (lead.next_step_type || "call") as S.NextStep];
  const what = f.note && f.note !== label ? `${label}: ${f.note}` : label;
  return (
    <Card className={`p-4 ${due.late ? "border-rose-200 bg-rose-50" : "border-brand-200 bg-brand-50"}`}>
      <p className={`text-xs font-semibold uppercase tracking-wider ${due.late ? "text-rose-700" : "text-brand-700"}`}>Next step</p>
      <p className="mt-1 font-semibold text-ink">{what}</p>
      <p className={`text-sm ${due.late ? "font-semibold text-rose-700" : "text-slate-600"}`}>
        {due.late ? `Was due ${istDateTime(f.due_at)} · ${due.text}` : istDateTime(f.due_at)}{f.owner_name ? ` · ${f.owner_name}` : ""}
      </p>
      <div className="mt-3 flex gap-2">
        <Button size="sm" onClick={() => onDone(f)}><span className="inline-flex items-center gap-1"><Check className="h-4 w-4" />Done</span></Button>
        <Button size="sm" variant="secondary" onClick={() => onMove(f)}><span className="inline-flex items-center gap-1"><CalendarClock className="h-4 w-4" />Reschedule</span></Button>
      </div>
    </Card>
  );
}

function People({ lead, onAdd, onEdit }: { lead: S.LeadFull; onAdd: () => void; onEdit: (p: S.Contact) => void }) {
  const icon = "grid h-8 w-8 place-items-center rounded-lg text-slate-500 hover:bg-slate-100";
  return (
    <Section title="People" actions={<Button size="sm" variant="ghost" onClick={onAdd}><span className="inline-flex items-center gap-1"><Plus className="h-4 w-4" />Add</span></Button>}>
      {lead.contacts.length === 0 ? <p className="text-sm text-slate-500">Nobody yet{lead.contact_name ? ` - main contact: ${lead.contact_name}` : ""}.</p> : (
        <ul className="divide-y divide-slate-100">
          {lead.contacts.map((p) => {
            const w = waOf(p.phone);
            return (
              <li key={p.id} className="flex items-start gap-2 py-2.5">
                <button type="button" className="min-w-0 flex-1 text-left" onClick={() => onEdit(p)}>
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="font-semibold text-ink">{p.name}</span>
                    {p.is_decision_maker && <Pill tone="amber"><Star className="h-3 w-3" />Decision maker</Pill>}
                  </div>
                  <div className="text-sm text-slate-500">{[p.role, p.phone, p.email].filter(Boolean).join(" · ")}</div>
                </button>
                {p.phone && <a href={telOf(p.phone)} data-lead={p.lead_id} className={icon} aria-label={`Call ${p.name}`}><Phone className="h-4 w-4" /></a>}
                {w && <a href={w} target="_blank" rel="noreferrer" className={icon} aria-label={`WhatsApp ${p.name}`}><MessageCircle className="h-4 w-4" /></a>}
                {p.email && <a href={`mailto:${p.email}`} className={icon} aria-label={`Email ${p.name}`}><Mail className="h-4 w-4" /></a>}
              </li>
            );
          })}
        </ul>
      )}
    </Section>
  );
}

function PersonModal({ lead, person, onClose, onDone }: { lead: S.LeadFull; person?: S.Contact; onClose: () => void; onDone: () => void }) {
  const [f, setF] = useState<S.ContactIn>({ name: person?.name ?? "", role: person?.role ?? "", phone: person?.phone ?? "", email: person?.email ?? "",
    is_decision_maker: person?.is_decision_maker ?? false });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const go = async (fn: () => Promise<unknown>) => {
    setBusy(true); setError(null);
    try { await fn(); onDone(); } catch (e) { setError(apiError(e, "Could not save.")); setBusy(false); }
  };
  return (
    <Modal open onClose={busy ? () => undefined : onClose} title={person ? person.name : `Add a person - ${lead.company}`} maxWidth="max-w-lg">
      <div className="grid gap-4">
        <div className="grid gap-4 sm:grid-cols-2">
          <Input label="Name *" value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} autoFocus />
          <RoleSelect value={f.role} onChange={(role) => setF({ ...f, role })} />
          <Input label="Mobile" inputMode="tel" value={f.phone} onChange={(e) => setF({ ...f, phone: e.target.value })} />
          <Input label="Email" type="email" value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} />
        </div>
        <label className="flex items-center gap-2 text-sm text-slate-700">
          <input type="checkbox" className="h-4 w-4 accent-brand-600" checked={f.is_decision_maker} onChange={(e) => setF({ ...f, is_decision_maker: e.target.checked })} />
          Decision maker (one per lead)
        </label>
        <ErrorText msg={error} />
        <div className="flex justify-between gap-2">
          {person ? <Button variant="secondary" disabled={busy} onClick={() => window.confirm(`Remove ${person.name}?`) && void go(() => S.deleteContact(person.id))}>
            <span className="inline-flex items-center gap-1.5"><Trash2 className="h-4 w-4" />Remove</span></Button> : <span />}
          <div className="flex gap-2">
            <Button variant="secondary" onClick={onClose} disabled={busy}>Cancel</Button>
            <Button isLoading={busy} disabled={!f.name.trim()} onClick={() => void go(() => person ? S.editContact(person.id, f) : S.addContact(lead.id, f))}>Save</Button>
          </div>
        </div>
      </div>
    </Modal>
  );
}

/** What to say, from the ERP list - the lead's ERP decides it. */
function Pitch({ lead }: { lead: S.LeadFull }) {
  const e = lead.erp_info;
  if (!e) {
    return (
      <Section title="Pitch">
        <p className="text-sm text-slate-600">{lead.erp ? `${lead.erp} is not on the ERP list yet - add it under Setup > ERP list.` : "Ask which ERP they use: it decides the pitch and how fast they go live."}</p>
      </Section>
    );
  }
  const points = e.pitch.split("\n").map((x) => x.trim()).filter(Boolean);
  return (
    <Section title={`Pitch for ${e.name}`}>
      {points.length ? <ul className="list-disc space-y-1 pl-5 text-sm text-slate-700">{points.map((x) => <li key={x}>{x}</li>)}</ul>
        : <p className="text-sm text-slate-500">No pitch written yet (Setup &gt; ERP list).</p>}
      {(e.reference_customer || e.golive_days != null) && (
        <p className="mt-3 rounded-lg bg-emerald-50 px-3 py-2 text-sm text-emerald-800">
          <Trophy className="mr-1 inline h-4 w-4" />
          {e.reference_customer && <>Reference: <b>{e.reference_customer}</b></>}{e.reference_customer && e.golive_days != null && " · "}
          {e.golive_days != null && <>live in about {e.golive_days} days</>}
        </p>
      )}
      {(e.demo_url || e.brochure_url) && (
        <div className="mt-3 flex flex-wrap gap-3 text-sm">
          {e.demo_url && <a className="font-medium text-brand-700 hover:underline" href={e.demo_url} target="_blank" rel="noreferrer">Demo video</a>}
          {e.brochure_url && <a className="font-medium text-brand-700 hover:underline" href={e.brochure_url} target="_blank" rel="noreferrer">Brochure</a>}
        </div>
      )}
    </Section>
  );
}

/** A demo whose time passed while a later one is booked was rescheduled: the next one's time. */
function movedTo(d: S.Demo, all: S.Demo[]): string {
  if (d.status !== "planned" || new Date(d.at).getTime() > Date.now()) return "";
  return all.filter((x) => x.status !== "cancelled" && x.at > d.at).sort((a, b) => a.at.localeCompare(b.at))[0]?.at ?? "";
}

type Item = { at: string; key: string; node: ReactNode };
const DEMO_STATUS: Record<S.Demo["status"], string> = { planned: "Scheduled", done: "Completed", no_show: "No show", cancelled: "Cancelled" };

/** Everything that happened, newest first: activities (calls, notes, stage changes, follow-ups planned) and demos
 * (with their buttons), and "Add a note" on top (a call: Log call). */
function Timeline({ lead, onSaved, kind, setKind, onDemo }: {
  lead: S.LeadFull; onSaved: (l: S.LeadFull) => void; kind: string; setKind: (k: string) => void;
  onDemo: (d: Dialog) => void;
}) {
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function save() {
    setBusy(true); setError(null);
    try { onSaved(await S.addActivity(lead.id, { kind, note })); setNote(""); setKind("note"); }
    catch (e) { setError(apiError(e, "Could not save.")); } finally { setBusy(false); }
  }
  const items: Item[] = [
    ...lead.activities.map((a) => ({ at: a.at ?? "", key: `a-${a.id}`, node: (
      <>
        <p className="text-xs text-slate-500">{istDateTime(a.at)} · {KIND_LABEL[a.kind] ?? a.kind} · {a.by}</p>
        <p className="whitespace-pre-line break-words text-sm text-slate-800">{a.note || (a.outcome ? OUTCOME_LABEL[a.outcome] ?? a.outcome : "")}</p>
      </>) })),
    ...lead.demos.map((d) => ({ d, moved: movedTo(d, lead.demos) })).map(({ d, moved }) => ({ at: d.at, key: `d-${d.id}`, node: (
      <>
        <p className="text-xs text-slate-500">{istDateTime(d.at)} · {d.demo_type === "online" ? "Online demo" : "In-person demo"} · {d.with_name}</p>
        <div className="flex flex-wrap items-center gap-2">
          <p className="text-sm font-semibold text-ink">Demo {d.attendees ? `to ${d.attendees}` : ""}</p>
          <Pill tone={moved ? "slate" : d.status === "planned" ? "violet" : d.status === "done" ? "emerald" : "slate"}>{moved ? `Moved to ${istDateTime(moved)}` : DEMO_STATUS[d.status]}</Pill>
        </div>
        {d.outcome && <p className="text-sm"><b>{OUTCOME_LABEL[d.outcome]}</b>{d.outcome_note ? ` - ${d.outcome_note}` : ""}</p>}
        {!d.outcome && (d.outcome_note || d.note) && <p className="text-sm text-slate-600">{d.outcome_note || d.note}</p>}
        {d.status === "planned" && !moved && (
          <div className="mt-2 flex flex-wrap gap-2">
            <Button size="sm" onClick={() => onDemo({ k: "feedback", demo: d })}>{new Date(d.at).getTime() < Date.now() ? "How did it go?" : "Add feedback"}</Button>
            <Button size="sm" variant="secondary" onClick={() => onDemo({ k: "move", demo: d })}>Reschedule</Button>
            <Button size="sm" variant="ghost" onClick={() => onDemo({ k: "move", demo: d, cancel: true })}>Cancel</Button>
            <Button size="sm" variant="ghost" onClick={() => onDemo({ k: "demo", demo: d })}>Details</Button>
          </div>
        )}
      </>) })),
  ].sort((a, b) => b.at.localeCompare(a.at));
  return (
    <Card className="p-5">
      <div className="space-y-2 rounded-xl border border-slate-200 p-3">
        <textarea rows={note ? 3 : 1} value={note} onChange={(e) => setNote(e.target.value)} placeholder="Add a note…"
          className="w-full resize-none border-0 p-1 text-sm outline-none placeholder:text-slate-400" />
        {(note || kind !== "note") && (
          <div className="flex flex-wrap items-center gap-2">
            <div className="w-40"><Select label="What" value={kind} onChange={(e) => setKind(e.target.value)}>
              {["note", "whatsapp", "email", "meeting"].map((k) => <option key={k} value={k}>{KIND_LABEL[k]}</option>)}
            </Select></div>
            <Button size="sm" className="mt-6" isLoading={busy} disabled={!note.trim()} onClick={() => void save()}>Save</Button>
          </div>
        )}
        <ErrorText msg={error} />
      </div>
      {items.length === 0 ? <div className="mt-4"><EmptyState title="Nothing yet" /></div> : (
        <ol className="mt-4 space-y-4 border-l-2 border-slate-100 pl-4">
          {items.map((it) => (
            <li key={it.key} className="relative">
              <span className="absolute -left-[1.4rem] top-1.5 h-2.5 w-2.5 rounded-full bg-brand-500" />
              {it.node}
            </li>
          ))}
        </ol>
      )}
    </Card>
  );
}

/** The average jobs a month: one number, asked in the talk, changed with one tap. */
function JobsAMonth({ lead, onSaved }: { lead: S.LeadFull; onSaved: () => void }) {
  const { reloadJobs } = useSales();
  const [open, setOpen] = useState(false);
  const [n, setN] = useState(lead.jobs_month ? String(lead.jobs_month) : "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const save = async () => {
    setBusy(true); setError(null);
    try { await S.setJobs(lead.id, Number(n)); setOpen(false); reloadJobs(); onSaved(); } catch (e) { setError(apiError(e, "Could not save.")); } finally { setBusy(false); }
  };
  if (!open) return (
    <button type="button" onClick={() => setOpen(true)} className="mt-3 inline-flex min-h-11 items-center gap-2 rounded-lg border border-slate-200 bg-white px-3 text-sm text-slate-600 hover:bg-slate-50">
      Jobs a month <b className="text-lg tabular-nums text-ink">{lead.jobs_month ? lead.jobs_month.toLocaleString("en-IN") : "Add"}</b><Pencil className="h-4 w-4 text-brand-600" /></button>
  );
  return (
    <form className="mt-3" onSubmit={(e) => { e.preventDefault(); void save(); }}>
      <div className="flex items-end gap-2">
        <div className="w-36"><Input label="Jobs a month" inputMode="numeric" autoFocus value={n} onChange={(e) => setN(e.target.value.replace(/\D/g, ""))} /></div>
        <Button type="submit" isLoading={busy} disabled={!Number(n)}>Save</Button>
        <Button type="button" variant="ghost" onClick={() => setOpen(false)}>Cancel</Button>
      </div>
      <ErrorText msg={error} />
    </form>
  );
}

/** Details (the old Overview). */
function Overview({ lead }: { lead: S.LeadFull }) {
  return (
    <div className="grid gap-5 lg:grid-cols-2">
      <Section title="Company">
        <dl className="space-y-2 text-sm">
          <Pair k="Company" v={lead.company} />
          <Pair k="Business type" v={BUSINESS_LABEL[lead.business_type] ?? "-"} />
          <Pair k="City" v={[lead.area, lead.city].filter(Boolean).join(", ") || "-"} />
          <Pair k="Website" v={lead.website ? <a className="text-brand-600 hover:text-brand-700" href={lead.website.startsWith("http") ? lead.website : `https://${lead.website}`} target="_blank" rel="noreferrer">{lead.website}</a> : "-"} />
          {lead.address && <Pair k="Address" v={lead.address} />}
          {lead.cb_license && <Pair k="CB licence" v={lead.cb_license} />}
          <Pair k="Contact" v={lead.contact_name ? `${lead.contact_name}${lead.contact_role ? `, ${lead.contact_role}` : ""}` : "-"} />
          <Pair k="Mobile" v={lead.phone || "-"} />
          <Pair k="Email" v={lead.email || "-"} />
        </dl>
      </Section>
      <Section title="Business">
        <dl className="space-y-2 text-sm">
          <Pair k="Shipment types" v={lead.streams.length ? lead.streams.join(", ") : "-"} />
          <Pair k="Jobs a month" v={lead.jobs_month ?? "-"} />
          <Pair k="Estimated value" v={lead.monthly_value ? `${rupees(lead.monthly_value)} a month` : "-"} />
          <Pair k="Current ERP" v={<ErpPill erp={lead.erp} fit={lead.erp_fit} />} />
          <Pair k="Documentation operators" v={lead.data_entry_staff ?? "-"} />
          <Pair k="Pain points / requirements" v={lead.pain_points || "-"} />
        </dl>
      </Section>
      <Section title="Lead">
        <dl className="space-y-2 text-sm">
          <Pair k="Source" v={SOURCE_LABEL[lead.source] ?? lead.source} />
          {lead.referred_by && <Pair k="Referred by" v={lead.referred_by} />}
          <Pair k="Salesperson" v={lead.owner_name || "Unassigned"} />
          <Pair k="Created" v={`${istDateTime(lead.created_at)} by ${lead.created_by_name}`} />
          <Pair k="Updated" v={`${istDateTime(lead.updated_at)}${lead.updated_by_name ? ` by ${lead.updated_by_name}` : ""}`} />
          {lead.notes && <Pair k="Notes" v={<span className="whitespace-pre-line">{lead.notes}</span>} />}
        </dl>
      </Section>
      {lead.customer && (
        <Section title="Customer" icon={<Trophy />}>
          <dl className="space-y-2 text-sm">
            <Pair k="Plan" v={`${PLAN_LABEL[lead.customer.plan] ?? lead.customer.plan} · ${rupees(lead.customer.platform_fee)}/month + ₹${lead.customer.price_page}/page`} />
            <Pair k="Estimated revenue" v={`${rupees(lead.customer.est_revenue)} a month`} />
            <Pair k="Starts" v={plainDate(lead.customer.start_date)} />
            <Pair k="Onboarding" v={ONBOARDING_LABEL[lead.customer.onboarding]} />
            {lead.customer.handover_notes && <Pair k="Handover" v={lead.customer.handover_notes} />}
          </dl>
        </Section>
      )}
    </div>
  );
}

function Commercials({ lead, onNew, onChanged, onHandover }: { lead: S.LeadFull; onNew: () => void; onChanged: () => void; onHandover: () => void }) {
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);
  const open = S.OPEN_STAGES.includes(lead.stage);
  const save = async (p: S.Proposal, b: Parameters<typeof S.editProposal>[1]) => {
    setError(null);
    try { await S.editProposal(p.id, b); onChanged(); } catch (e) { setError(apiError(e, "Could not save.")); }
  };
  return (
    <div className="space-y-5">
      {lead.customer && (
        <Section title="Closed - won" icon={<Trophy />}>
          <p className="text-sm text-slate-700">{PLAN_LABEL[lead.customer.plan] ?? lead.customer.plan} at {rupees(lead.customer.platform_fee)}/month + ₹{lead.customer.price_page}/page,
            about {rupees(lead.customer.est_revenue)} a month, from {plainDate(lead.customer.start_date)} ({lead.customer.streams.join(", ")}).</p>
          {lead.customer.handover_notes && <p className="mt-2 text-sm text-slate-600">Handover: {lead.customer.handover_notes}</p>}
        </Section>
      )}
      <Section title="Proposals" actions={open && <Button size="sm" onClick={onNew}>{lead.proposals.length ? "New version" : "Create proposal"}</Button>}>
        <ErrorText msg={error} />
        {lead.proposals.length === 0 ? <EmptyState title="No proposal yet" text="Create one from the reference prices and adjust it for this customer." /> : (
          <ul className="space-y-3">
            {lead.proposals.map((p, i) => (
              <li key={p.id} className={`rounded-xl border p-4 ${i === 0 ? "border-brand-200" : "border-slate-200 opacity-80"}`}>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <b className="text-ink">Version {p.version}</b>
                    {i === 0 && <Pill tone="brand">Latest</Pill>}
                    {p.shared_at ? <Pill tone="emerald">Shared {plainDate(p.shared_at)}</Pill> : <Pill>Not shared</Pill>}
                  </div>
                  <span className="text-lg font-bold text-ink">{rupees(p.est_revenue)}<span className="text-sm font-normal text-slate-500"> / month</span></span>
                </div>
                <p className="mt-1 text-sm text-slate-600">
                  {PLAN_LABEL[p.plan] ?? p.plan} · platform {rupees(p.platform_fee)}/month · ₹{p.price_page}/page{p.tier_pages > 0 && p.price_page_above !== p.price_page ? ` up to ${p.tier_pages.toLocaleString("en-IN")} pages, ₹${p.price_page_above} above` : ""} · about {p.est_pages.toLocaleString("en-IN")} pages a month
                </p>
                <p className="text-xs text-slate-500">{istDate(p.created_at)} by {p.created_by_name}{p.expected_close ? ` · expected close ${plainDate(p.expected_close)}` : ""}</p>
                {p.notes && <p className="mt-2 whitespace-pre-line text-sm text-slate-700">{p.notes}</p>}
                {open && i === 0 && (
                  <div className="mt-3 space-y-2 border-t border-slate-100 pt-3">
                    <div className="flex flex-wrap gap-2">
                      {!p.shared_at && <Button size="sm" variant="secondary" onClick={() => void save(p, { shared_at: todayIst() })}>Mark shared today</Button>}
                      {lead.stage !== "implementation_pending" && <Button size="sm" variant="secondary" onClick={onHandover}>Agreed - hand over to Support</Button>}
                    </div>
                    <TextArea label="Negotiation notes" value={notes[p.id] ?? p.notes} onChange={(e) => setNotes({ ...notes, [p.id]: e.target.value })} rows={2} />
                    {(notes[p.id] ?? p.notes) !== p.notes && <Button size="sm" onClick={() => void save(p, { notes: notes[p.id] })}>Save notes</Button>}
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}
      </Section>
    </div>
  );
}
