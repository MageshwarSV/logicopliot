/** One lead: header with quick actions, the status, and five tabs - Overview, Activities, Demos,
 * Follow-ups, Commercials (backend GET /sales/leads/{id}). */
import { useState, type ReactNode } from "react";
import { Link, useParams } from "react-router-dom";
import {
  ArrowLeft, CalendarPlus, CheckCircle2, Mail, MessageCircle, Pencil, Phone, Presentation, RotateCcw, Trophy, XCircle,
} from "lucide-react";
import * as S from "../../api/sales";
import { Button } from "../../components/ui/Button";
import { Card } from "../../components/ui/Card";
import { EmptyState } from "../../components/ui/EmptyState";
import { Select } from "../../components/ui/Input";
import { Pill } from "../../components/ui/StatusBadge";
import { Tabs } from "../../components/ui/Tabs";
import {
  BUSINESS_LABEL, ErpPill, ErrorText, KIND_ICON, KIND_LABEL, LOST_LABEL, ONBOARDING_LABEL, OUTCOME_LABEL, PLAN_LABEL, SOURCE_LABEL, STAGE_LABEL,
  Section, StagePill, TextArea, apiError, istDate, istDateTime, isOverdue, plainDate, rupees, telOf, todayIst, useLoad, useSales, waOf,
} from "./crm";
import { LeadFormModal } from "./LeadsPage";
import {
  CancelFollowUpModal, DemoFeedbackModal, DemoModal, DemoMoveModal, FollowUpDoneModal, FollowUpModal, LostModal, ProposalModal, WonModal,
} from "./modals";

type Dialog =
  | { k: "edit" } | { k: "demo"; demo?: S.Demo } | { k: "feedback"; demo: S.Demo } | { k: "move"; demo: S.Demo; cancel?: boolean }
  | { k: "fu"; fu?: S.FollowUp } | { k: "fuDone"; fu: S.FollowUp } | { k: "fuCancel"; fu: S.FollowUp }
  | { k: "proposal" } | { k: "won" } | { k: "lost" } | null;

export function LeadPage() {
  const { id = "" } = useParams();
  const { me } = useSales();
  const { data: lead, error, reload, setData } = useLoad(() => S.getLead(id), [id]);
  const [tab, setTab] = useState("overview");
  const [dialog, setDialog] = useState<Dialog>(null);
  const [msg, setMsg] = useState<string | null>(null);
  if (error) return <div className="space-y-3"><BackLink /><ErrorText msg={error} /></div>;
  if (!lead) return <p className="text-sm text-slate-500">Loading…</p>;
  const open = S.OPEN_STAGES.includes(lead.stage);
  const done = () => { setDialog(null); reload(); };
  const run = async (f: () => Promise<S.LeadFull>) => { setMsg(null); try { setData(await f()); } catch (e) { setMsg(apiError(e, "Could not save.")); } };
  const lastProposal = lead.proposals[0];
  const wa = waOf(lead.phone);

  return (
    <div className="space-y-5">
      <BackLink />
      <Card className="p-5">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="text-2xl font-bold text-ink">{lead.company}</h2>
              <StagePill stage={lead.stage} />
              {lead.business_type && <Pill>{BUSINESS_LABEL[lead.business_type]}</Pill>}
            </div>
            <p className="mt-1 text-sm text-slate-600">
              {[lead.contact_name && `${lead.contact_name}${lead.contact_role ? ` (${lead.contact_role})` : ""}`, lead.phone, lead.email].filter(Boolean).join(" · ") || "No contact yet"}
            </p>
            <p className="mt-1 text-sm text-slate-500">
              Salesperson: <b className="text-slate-700">{lead.owner_name || "Unassigned"}</b>
              {lead.next_followup && <> · Next: <span className={isOverdue(lead.next_followup.due_at) ? "font-semibold text-rose-600" : ""}>
                {KIND_LABEL[lead.next_followup.kind]} {istDateTime(lead.next_followup.due_at)}</span></>}
              {open && !lead.next_followup && (lead.no_followup_reason
                ? <> · No follow-up: {lead.no_followup_reason}</>
                : <> · <span className="font-semibold text-amber-700">No next follow-up planned</span></>)}
            </p>
          </div>
          {open && (
            <div className="flex items-end gap-2">
              <div className="w-52">
                <Select label="Status" value={lead.stage} onChange={(e) => void run(() => S.setStage(lead.id, e.target.value as S.Stage))}>
                  {S.OPEN_STAGES.map((s) => <option key={s} value={s}>{STAGE_LABEL[s]}</option>)}
                </Select>
              </div>
              <Button variant="accent" onClick={() => setDialog({ k: "won" })}><span className="inline-flex items-center gap-1.5"><Trophy className="h-4 w-4" />Won</span></Button>
              <Button variant="secondary" onClick={() => setDialog({ k: "lost" })}><span className="inline-flex items-center gap-1.5"><XCircle className="h-4 w-4" />Lost</span></Button>
            </div>
          )}
          {lead.stage === "lost" && me?.sees_all && (
            <Button variant="secondary" onClick={() => void run(() => S.reopenLead(lead.id))}><span className="inline-flex items-center gap-1.5"><RotateCcw className="h-4 w-4" />Reopen</span></Button>
          )}
        </div>
        <div className="mt-4 flex flex-wrap gap-2 border-t border-slate-100 pt-4">
          {lead.phone && <QuickLink href={telOf(lead.phone)} icon={<Phone className="h-4 w-4" />}>Call</QuickLink>}
          {wa && <QuickLink href={wa} external icon={<MessageCircle className="h-4 w-4" />}>WhatsApp</QuickLink>}
          {lead.email && <QuickLink href={`mailto:${lead.email}`} icon={<Mail className="h-4 w-4" />}>Email</QuickLink>}
          {open && <Button size="sm" variant="secondary" onClick={() => setDialog({ k: "demo" })}><span className="inline-flex items-center gap-1.5"><Presentation className="h-4 w-4" />Schedule demo</span></Button>}
          {open && <Button size="sm" variant="secondary" onClick={() => setDialog({ k: "fu" })}><span className="inline-flex items-center gap-1.5"><CalendarPlus className="h-4 w-4" />Add follow-up</span></Button>}
          <Button size="sm" variant="secondary" onClick={() => setDialog({ k: "edit" })}><span className="inline-flex items-center gap-1.5"><Pencil className="h-4 w-4" />Edit lead</span></Button>
        </div>
        {lead.stage === "lost" && (
          <p className="mt-4 rounded-lg bg-rose-50 px-3.5 py-2.5 text-sm text-rose-700">
            Lost: {LOST_LABEL[lead.lost_reason] ?? lead.lost_reason}{lead.lost_competitor ? ` (to ${lead.lost_competitor})` : ""}{lead.lost_remarks ? ` - ${lead.lost_remarks}` : ""}
          </p>
        )}
        <ErrorText msg={msg} />
      </Card>

      <Tabs value={tab} onChange={setTab} items={[
        { key: "overview", label: "Overview" },
        { key: "activities", label: "Activities", count: lead.activities.length },
        { key: "demos", label: "Demos", count: lead.demos.length },
        { key: "followups", label: "Follow-ups", count: lead.followups.filter((f) => f.status === "open").length },
        { key: "commercials", label: "Commercials", count: lead.proposals.length },
      ]} />

      {tab === "overview" && <Overview lead={lead} />}
      {tab === "activities" && <Activities lead={lead} onSaved={setData} />}
      {tab === "demos" && (
        <Section title="Demos" actions={open && <Button size="sm" onClick={() => setDialog({ k: "demo" })}>Schedule demo</Button>}>
          {lead.demos.length === 0 ? <EmptyState title="No demos yet" /> : (
            <ul className="space-y-3">
              {lead.demos.map((d) => (
                <li key={d.id} className="rounded-xl border border-slate-200 p-4">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-semibold text-ink">{istDateTime(d.at)}</span>
                      <Pill tone={d.status === "planned" ? "violet" : d.status === "done" ? "emerald" : "slate"}>{d.status === "planned" ? "Scheduled" : d.status === "done" ? "Completed" : d.status === "no_show" ? "No show" : "Cancelled"}</Pill>
                      <span className="text-sm text-slate-500">{d.demo_type === "online" ? "Online" : "In person"} · {d.with_name}</span>
                    </div>
                    <div className="flex gap-2">
                      {d.status === "planned" && <>
                        <Button size="sm" onClick={() => setDialog({ k: "feedback", demo: d })}>Add feedback</Button>
                        <Button size="sm" variant="secondary" onClick={() => setDialog({ k: "move", demo: d })}>Reschedule</Button>
                        <Button size="sm" variant="ghost" onClick={() => setDialog({ k: "move", demo: d, cancel: true })}>Cancel</Button>
                      </>}
                      <Button size="sm" variant="ghost" onClick={() => setDialog({ k: "demo", demo: d })}>Details</Button>
                    </div>
                  </div>
                  {d.outcome && <p className="mt-2 text-sm"><b>{OUTCOME_LABEL[d.outcome]}</b>{d.outcome_note ? ` - ${d.outcome_note}` : ""}</p>}
                  {!d.outcome && d.outcome_note && <p className="mt-2 text-sm text-slate-600">{d.outcome_note}</p>}
                  <dl className="mt-2 grid gap-x-6 gap-y-1 text-sm text-slate-600 sm:grid-cols-2">
                    {d.attendees && <Pair k="Attendees" v={d.attendees} />}
                    {d.streams.length > 0 && <Pair k="Shown" v={d.streams.join(", ")} />}
                    {d.place && <Pair k={d.demo_type === "online" ? "Link" : "Place"} v={d.place} />}
                    {d.note && <Pair k="Notes" v={d.note} />}
                  </dl>
                </li>
              ))}
            </ul>
          )}
        </Section>
      )}
      {tab === "followups" && (
        <Section title="Follow-ups" actions={open && <Button size="sm" onClick={() => setDialog({ k: "fu" })}>Add follow-up</Button>}>
          {lead.followups.length === 0 ? <EmptyState title="No follow-ups yet" /> : (
            <ul className="divide-y divide-slate-100">
              {lead.followups.map((f) => (
                <li key={f.id} className="flex flex-wrap items-center gap-3 py-3">
                  <FuIcon kind={f.kind} />
                  <div className="min-w-0 flex-1">
                    <div className="text-sm">
                      <b className="text-ink">{KIND_LABEL[f.kind]}</b>{" "}
                      <span className={f.status === "open" && isOverdue(f.due_at) ? "font-semibold text-rose-600" : "text-slate-600"}>{istDateTime(f.due_at)}</span>
                      <span className="text-slate-500"> · {f.owner_name || "Unassigned"}</span>
                    </div>
                    {f.note && <div className="text-sm text-slate-600">{f.note}</div>}
                    {f.status !== "open" && <div className="text-sm text-slate-500">{f.status === "done" ? "Done" : "Cancelled"} {istDateTime(f.done_at)} by {f.done_by_name}: {f.outcome}</div>}
                  </div>
                  {f.status === "open" ? (
                    <div className="flex gap-2">
                      {isOverdue(f.due_at) && <Pill tone="rose">Overdue</Pill>}
                      <Button size="sm" onClick={() => setDialog({ k: "fuDone", fu: { ...f, company: lead.company } })}><span className="inline-flex items-center gap-1"><CheckCircle2 className="h-4 w-4" />Done</span></Button>
                      <Button size="sm" variant="secondary" onClick={() => setDialog({ k: "fu", fu: f })}>Change</Button>
                      <Button size="sm" variant="ghost" onClick={() => setDialog({ k: "fuCancel", fu: f })}>Cancel</Button>
                    </div>
                  ) : <Pill tone={f.status === "done" ? "emerald" : "slate"}>{f.status === "done" ? "Completed" : "Cancelled"}</Pill>}
                </li>
              ))}
            </ul>
          )}
        </Section>
      )}
      {tab === "commercials" && <Commercials lead={lead} onNew={() => setDialog({ k: "proposal" })} onChanged={reload} />}

      {dialog?.k === "edit" && <LeadFormModal lead={lead} onClose={() => setDialog(null)} onSaved={done} />}
      {dialog?.k === "demo" && <DemoModal lead={lead} demo={dialog.demo} onClose={() => setDialog(null)} onDone={done} />}
      {dialog?.k === "feedback" && <DemoFeedbackModal demo={{ ...dialog.demo, company: lead.company }} onClose={() => setDialog(null)} onDone={done} />}
      {dialog?.k === "move" && <DemoMoveModal demo={dialog.demo} cancel={dialog.cancel} onClose={() => setDialog(null)} onDone={done} />}
      {dialog?.k === "fu" && <FollowUpModal leadId={lead.id} followup={dialog.fu} onClose={() => setDialog(null)} onDone={done} />}
      {dialog?.k === "fuDone" && <FollowUpDoneModal followup={dialog.fu} onClose={() => setDialog(null)} onDone={done} />}
      {dialog?.k === "fuCancel" && <CancelFollowUpModal followup={dialog.fu} onClose={() => setDialog(null)} onDone={done} />}
      {dialog?.k === "proposal" && <ProposalModal lead={lead} last={lastProposal} onClose={() => setDialog(null)} onDone={done} />}
      {dialog?.k === "won" && <WonModal lead={lead} last={lastProposal} onClose={() => setDialog(null)} onDone={done} />}
      {dialog?.k === "lost" && <LostModal lead={lead} onClose={() => setDialog(null)} onDone={done} />}
    </div>
  );
}

function BackLink() {
  return <Link to="/sales/leads" className="inline-flex items-center gap-1.5 text-sm font-medium text-brand-600 hover:text-brand-700"><ArrowLeft className="h-4 w-4" />All leads</Link>;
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

function FuIcon({ kind }: { kind: string }) {
  const I = KIND_ICON[kind] ?? Phone;
  return <span className="grid h-9 w-9 shrink-0 place-items-center rounded-full bg-brand-50 text-brand-600"><I className="h-4 w-4" /></span>;
}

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

function Activities({ lead, onSaved }: { lead: S.LeadFull; onSaved: (l: S.LeadFull) => void }) {
  const [kind, setKind] = useState("call");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function save() {
    setBusy(true); setError(null);
    try { onSaved(await S.addActivity(lead.id, { kind, note })); setNote(""); }
    catch (e) { setError(apiError(e, "Could not save.")); } finally { setBusy(false); }
  }
  return (
    <div className="grid gap-5 lg:grid-cols-3">
      <Section title="Log an activity" className="lg:col-span-1">
        <div className="space-y-3">
          <Select label="What happened" value={kind} onChange={(e) => setKind(e.target.value)}>
            {["call", "whatsapp", "email", "meeting", "note"].map((k) => <option key={k} value={k}>{KIND_LABEL[k]}</option>)}
          </Select>
          <TextArea label="Notes" value={note} onChange={(e) => setNote(e.target.value)} rows={4} />
          <ErrorText msg={error} />
          <Button className="w-full" isLoading={busy} disabled={!note.trim()} onClick={() => void save()}>Save</Button>
        </div>
      </Section>
      <Section title="History" className="lg:col-span-2">
        <ol className="space-y-3">
          {lead.activities.map((a) => (
            <li key={a.id} className="flex gap-3">
              <Pill tone={a.kind === "stage" ? "violet" : a.kind === "note" ? "slate" : "brand"} className="mt-0.5 shrink-0">{KIND_LABEL[a.kind] ?? a.kind}</Pill>
              <div className="min-w-0">
                <p className="whitespace-pre-line break-words text-sm text-slate-800">{a.note || (a.outcome ? OUTCOME_LABEL[a.outcome] ?? a.outcome : "")}</p>
                <p className="text-xs text-slate-500">{istDateTime(a.at)} · {a.by}</p>
              </div>
            </li>
          ))}
        </ol>
      </Section>
    </div>
  );
}

function Commercials({ lead, onNew, onChanged }: { lead: S.LeadFull; onNew: () => void; onChanged: () => void }) {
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
                  {PLAN_LABEL[p.plan] ?? p.plan} · platform {rupees(p.platform_fee)}/month · ₹{p.price_page}/page up to {p.tier_pages.toLocaleString("en-IN")} pages, ₹{p.price_page_above} above · about {p.est_pages.toLocaleString("en-IN")} pages a month
                </p>
                <p className="text-xs text-slate-500">{istDate(p.created_at)} by {p.created_by_name}{p.expected_close ? ` · expected close ${plainDate(p.expected_close)}` : ""}</p>
                {p.notes && <p className="mt-2 whitespace-pre-line text-sm text-slate-700">{p.notes}</p>}
                {open && i === 0 && (
                  <div className="mt-3 space-y-2 border-t border-slate-100 pt-3">
                    <div className="flex flex-wrap gap-2">
                      {!p.shared_at && <Button size="sm" variant="secondary" onClick={() => void save(p, { shared_at: todayIst() })}>Mark shared today</Button>}
                      {lead.stage !== "implementation_pending" && <Button size="sm" variant="secondary" onClick={async () => { await S.setStage(lead.id, "implementation_pending").catch((e) => setError(apiError(e, "Could not save."))); onChanged(); }}>Agreed - implementation pending</Button>}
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
