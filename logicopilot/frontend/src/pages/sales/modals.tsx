/** The CRM's dialogs, shared by the lead page and the Demos / Follow-ups lists. Each one calls the
 * API and hands back on success; the API's own message is shown on a refusal. */
import { useEffect, useState } from "react";
import * as S from "../../api/sales";
import { Button } from "../../components/ui/Button";
import { Input, Select } from "../../components/ui/Input";
import { Modal } from "../../components/ui/Modal";
import {
  ErpPicker, ErrorText, KIND_LABEL, LOST_LABEL, OUTCOME_LABEL, PLAN_LABEL, StreamPicker, TextArea, apiError, isoToIstInput, istInput, istToIso,
  num, rupees, todayIst, useSales,
} from "./crm";

function useSubmit() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const run = async (f: () => Promise<void>, fallback = "Could not save.") => {
    setBusy(true); setError(null);
    try { await f(); } catch (e) { setError(e instanceof Error && !("isAxiosError" in e) ? e.message : apiError(e, fallback)); } finally { setBusy(false); }
  };
  return { busy, error, setError, run };
}

function Footer({ onClose, busy, label, variant = "primary" }: { onClose: () => void; busy: boolean; label: string; variant?: "primary" | "danger" | "accent" }) {
  return (
    <div className="flex justify-end gap-2 border-t border-slate-100 pt-4">
      <Button type="button" variant="secondary" onClick={onClose}>Cancel</Button>
      <Button type="submit" isLoading={busy} variant={variant}>{label}</Button>
    </div>
  );
}

function PersonSelect({ label, value, onChange, allowNone }: { label: string; value: string; onChange: (v: string) => void; allowNone?: string }) {
  const { team } = useSales();
  return (
    <Select label={label} value={value} onChange={(e) => onChange(e.target.value)}>
      {allowNone && <option value="">{allowNone}</option>}
      {team.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
    </Select>
  );
}

/** Plan the next follow-up (a part of other dialogs too). */
function NextFields({ v, set, canAssign }: { v: { kind: string; due: string; note: string; owner: string }; set: (v: { kind: string; due: string; note: string; owner: string }) => void; canAssign: boolean }) {
  return (
    <div className="grid gap-4 sm:grid-cols-2">
      <Select label="Follow-up type" value={v.kind} onChange={(e) => set({ ...v, kind: e.target.value })}>
        {S.FOLLOWUP_KINDS.map((k) => <option key={k} value={k}>{KIND_LABEL[k]}</option>)}
      </Select>
      <Input label="Due (IST)" type="datetime-local" value={v.due} onChange={(e) => set({ ...v, due: e.target.value })} />
      {canAssign && <PersonSelect label="Assigned to" value={v.owner} onChange={(owner) => set({ ...v, owner })} allowNone="The lead's salesperson" />}
      <div className={canAssign ? "" : "sm:col-span-2"}><Input label="What to do" value={v.note} onChange={(e) => set({ ...v, note: e.target.value })} placeholder="Send pricing, call the MD…" /></div>
    </div>
  );
}
const nextBody = (v: { kind: string; due: string; note: string; owner: string }): S.NextFollowUp =>
  ({ kind: v.kind as S.FollowUpKind, due_at: istToIso(v.due), note: v.note.trim(), owner_id: v.owner || null });

// ------------------------------------------------------------------ follow-ups

export function FollowUpModal({ leadId, followup, onClose, onDone }: { leadId: string; followup?: S.FollowUp; onClose: () => void; onDone: () => void }) {
  const { me } = useSales();
  const [v, setV] = useState<{ kind: string; due: string; note: string; owner: string }>({ kind: followup?.kind ?? "call", due: followup ? isoToIstInput(followup.due_at) : istInput(1, 11), note: followup?.note ?? "", owner: followup?.owner_id ?? "" });
  const s = useSubmit();
  return (
    <Modal open onClose={onClose} title={followup ? "Change follow-up" : "Add follow-up"} maxWidth="max-w-xl">
      <form className="space-y-5" onSubmit={(e) => { e.preventDefault(); void s.run(async () => {
        if (!v.due) throw new Error("Pick when it is due.");
        if (followup) await S.editFollowUp(followup.id, { kind: v.kind, due_at: istToIso(v.due), note: v.note, ...(me?.sees_all && v.owner ? { owner_id: v.owner } : {}) });
        else await S.planFollowUp(leadId, nextBody(v));
        onDone();
      }); }}>
        <NextFields v={v} set={setV} canAssign={!!me?.sees_all} />
        <ErrorText msg={s.error} />
        <Footer onClose={onClose} busy={s.busy} label={followup ? "Save" : "Add follow-up"} />
      </form>
    </Modal>
  );
}

export function FollowUpDoneModal({ followup, onClose, onDone }: { followup: S.FollowUp; onClose: () => void; onDone: () => void }) {
  const { me } = useSales();
  const [outcome, setOutcome] = useState("");
  const [planNext, setPlanNext] = useState(true);
  const [v, setV] = useState({ kind: "call", due: istInput(2, 11), note: "", owner: "" });
  const [reason, setReason] = useState("");
  const s = useSubmit();
  return (
    <Modal open onClose={onClose} title={`${KIND_LABEL[followup.kind]} done${followup.company ? ` - ${followup.company}` : ""}`} maxWidth="max-w-xl">
      <form className="space-y-5" onSubmit={(e) => { e.preventDefault(); void s.run(async () => {
        await S.completeFollowUp(followup.id, { outcome, next: planNext ? nextBody(v) : null, no_next_reason: planNext ? "" : reason });
        onDone();
      }); }}>
        {followup.note && <p className="rounded-lg bg-slate-50 px-3.5 py-2.5 text-sm text-slate-600">Planned: {followup.note}</p>}
        <TextArea label="Discussion notes / outcome *" value={outcome} onChange={(e) => setOutcome(e.target.value)} autoFocus />
        <div className="space-y-3">
          <div className="flex gap-4 text-sm">
            <label className="inline-flex items-center gap-2"><input type="radio" className="accent-brand-600" checked={planNext} onChange={() => setPlanNext(true)} />Plan the next follow-up</label>
            <label className="inline-flex items-center gap-2"><input type="radio" className="accent-brand-600" checked={!planNext} onChange={() => setPlanNext(false)} />Nothing more planned</label>
          </div>
          {planNext ? <NextFields v={v} set={setV} canAssign={!!me?.sees_all} />
            : <Input label="Why nothing more is planned" value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Waiting for their board, demo booked…" />}
        </div>
        <ErrorText msg={s.error} />
        <Footer onClose={onClose} busy={s.busy} label="Mark done" />
      </form>
    </Modal>
  );
}

export function CancelFollowUpModal({ followup, onClose, onDone }: { followup: S.FollowUp; onClose: () => void; onDone: () => void }) {
  const [reason, setReason] = useState("");
  const s = useSubmit();
  return (
    <Modal open onClose={onClose} title="Cancel follow-up">
      <form className="space-y-5" onSubmit={(e) => { e.preventDefault(); void s.run(async () => { await S.editFollowUp(followup.id, { status: "cancelled", reason }); onDone(); }); }}>
        <Input label="Why" value={reason} onChange={(e) => setReason(e.target.value)} autoFocus />
        <ErrorText msg={s.error} />
        <Footer onClose={onClose} busy={s.busy} label="Cancel follow-up" variant="danger" />
      </form>
    </Modal>
  );
}

// ------------------------------------------------------------------ demos

export function DemoModal({ lead, demo, onClose, onDone }: { lead: Pick<S.Lead, "id" | "company" | "erp" | "jobs_month" | "pain_points" | "streams"> & Partial<Pick<S.Lead, "contact_name" | "phone">>; demo?: S.Demo; onClose: () => void; onDone: () => void }) {
  const { me } = useSales();
  const [f, setF] = useState({
    at: demo ? isoToIstInput(demo.at) : istInput(1, 11), demo_type: demo?.demo_type ?? "online", with_id: demo?.with_id ?? me?.id ?? "",
    place: demo?.place ?? me?.meet_link ?? "", attendees: demo?.attendees ?? "", streams: demo?.streams ?? lead.streams ?? [], erp: demo?.erp ?? lead.erp ?? "",
    manual_process: demo?.manual_process ?? "", jobs_month: String(demo?.jobs_month ?? lead.jobs_month ?? ""), pain_points: demo?.pain_points ?? lead.pain_points ?? "",
    note: demo?.note ?? "",
    remind: demo ? !!demo.remind : true, remind_name: demo?.remind?.name ?? lead.contact_name ?? "", remind_phone: demo?.remind?.phone ?? lead.phone ?? "",
  });
  useEffect(() => { if (me) setF((x) => ({ ...x, with_id: x.with_id || me.id, place: x.place || (!demo && x.demo_type === "online" ? me.meet_link ?? "" : "") })); }, [me]); // eslint-disable-line react-hooks/exhaustive-deps
  const s = useSubmit();
  const body = (): S.DemoIn => ({ ...f, at: istToIso(f.at), demo_type: f.demo_type as S.DemoIn["demo_type"], jobs_month: num(f.jobs_month) });
  return (
    <Modal open onClose={onClose} title={demo ? `Demo details - ${lead.company}` : `Schedule demo - ${lead.company}`} maxWidth="max-w-3xl">
      <form className="space-y-5" onSubmit={(e) => { e.preventDefault(); void s.run(async () => {
        if (demo) await S.updateDemo(demo.id, { action: "edit", details: body() });
        else await S.scheduleDemo(lead.id, body());
        onDone();
      }); }}>
        <div className="grid gap-4 sm:grid-cols-2">
          <Input label="Demo date and time (IST) *" type="datetime-local" value={f.at} onChange={(e) => setF({ ...f, at: e.target.value })} disabled={!!demo && demo.status !== "planned"} />
          <Select label="Demo type" value={f.demo_type} onChange={(e) => {
            const demo_type = e.target.value as "online" | "in_person";
            const link = me?.meet_link ?? "";       // the team's link comes and goes with "Online"
            setF({ ...f, demo_type, place: demo_type === "online" ? f.place || link : f.place === link ? "" : f.place });
          }}>
            <option value="online">Online</option><option value="in_person">In person</option>
          </Select>
          <PersonSelect label="Conducted by" value={f.with_id} onChange={(with_id) => setF({ ...f, with_id })} />
          <Input label={f.demo_type === "online" ? "Meeting link" : "Place"} value={f.place} onChange={(e) => setF({ ...f, place: e.target.value })} />
          <div className="space-y-3 rounded-lg border border-slate-200 p-3 sm:col-span-2">
            <label className="flex min-h-11 items-center gap-2.5 text-sm font-medium text-ink">
              <input type="checkbox" className="h-5 w-5" checked={f.remind} onChange={(e) => setF({ ...f, remind: e.target.checked })} />WhatsApp reminder to the customer, 1 hour before</label>
            {f.remind && (
              <div className="grid gap-3 sm:grid-cols-2">
                <Input label="Their name" value={f.remind_name} onChange={(e) => setF({ ...f, remind_name: e.target.value })} />
                <Input label="Their WhatsApp number *" inputMode="tel" value={f.remind_phone} onChange={(e) => setF({ ...f, remind_phone: e.target.value })} />
              </div>)}
          </div>
          <div className="sm:col-span-2"><Input label="Attendees" value={f.attendees} onChange={(e) => setF({ ...f, attendees: e.target.value })} placeholder="Mr. Kumar (MD), Priya (operations)" /></div>
          <div className="sm:col-span-2"><StreamPicker label="Shipment types to demonstrate" value={f.streams} onChange={(streams) => setF({ ...f, streams })} /></div>
          <ErpPicker value={f.erp} onChange={(erp) => setF({ ...f, erp })} />
          <Input label="Estimated monthly jobs" value={f.jobs_month} inputMode="numeric" onChange={(e) => setF({ ...f, jobs_month: e.target.value })} />
          <TextArea label="Current manual process" value={f.manual_process} onChange={(e) => setF({ ...f, manual_process: e.target.value })} />
          <TextArea label="Customer pain points" value={f.pain_points} onChange={(e) => setF({ ...f, pain_points: e.target.value })} />
          <div className="sm:col-span-2"><TextArea label="Demo notes" value={f.note} onChange={(e) => setF({ ...f, note: e.target.value })} /></div>
        </div>
        <ErrorText msg={s.error} />
        <Footer onClose={onClose} busy={s.busy} label={demo ? "Save" : "Schedule demo"} />
      </form>
    </Modal>
  );
}

export function DemoFeedbackModal({ demo, decider: was = "", onClose, onDone }: { demo: S.Demo; decider?: string; onClose: () => void; onDone: () => void }) {
  const { me } = useSales();
  const [outcome, setOutcome] = useState("");
  const [feedback, setFeedback] = useState("");
  const [needs, setNeeds] = useState<string[]>([]);
  const [decider, setDecider] = useState(was);
  const held = !!outcome && outcome !== "no_show";
  const [planNext, setPlanNext] = useState(true);
  const [v, setV] = useState({ kind: "call", due: istInput(2, 11), note: "Follow up after the demo", owner: "" });
  const s = useSubmit();
  return (
    <Modal open onClose={onClose} title={`Demo feedback${demo.company ? ` - ${demo.company}` : ""}`} maxWidth="max-w-xl">
      <form className="space-y-5" onSubmit={(e) => { e.preventDefault(); void s.run(async () => {
        await S.updateDemo(demo.id, { action: "feedback", outcome, feedback, needs: held ? needs : [], decider: decider.trim(),
          next: planNext && outcome !== "not_interested" ? nextBody(v) : null });
        onDone();
      }); }}>
        <Select label="Demo outcome *" value={outcome} onChange={(e) => setOutcome(e.target.value)}>
          <option value="">Choose</option>
          {S.DEMO_OUTCOMES.map((o) => <option key={o} value={o}>{OUTCOME_LABEL[o]}</option>)}
        </Select>
        {held && (
          <div className="space-y-3">
            <div>
              <p className="mb-1 text-sm font-medium text-slate-700">What do they need to decide?</p>
              <div className="flex flex-wrap gap-4">
                {S.DEMO_NEEDS.map((n) => (
                  <label key={n.key} className="inline-flex items-center gap-2 text-sm">
                    <input type="checkbox" className="accent-brand-600" checked={needs.includes(n.key)}
                      onChange={() => setNeeds((x) => (x.includes(n.key) ? x.filter((k) => k !== n.key) : [...x, n.key]))} />{n.label}
                  </label>
                ))}
              </div>
            </div>
            <Input label="Who decides" value={decider} onChange={(e) => setDecider(e.target.value)} placeholder="P.V. Nagaraj (MD)" />
            <p className="text-sm text-slate-600">Saving moves the lead to <b>Decision Pending</b>.</p>
          </div>
        )}
        <TextArea label="Feedback and requirements" value={feedback} onChange={(e) => setFeedback(e.target.value)} />
        {outcome !== "not_interested" && (
          <div className="space-y-3">
            <label className="inline-flex items-center gap-2 text-sm"><input type="checkbox" className="accent-brand-600" checked={planNext} onChange={(e) => setPlanNext(e.target.checked)} />Plan the next follow-up</label>
            {planNext && <NextFields v={v} set={setV} canAssign={!!me?.sees_all} />}
          </div>
        )}
        {outcome === "not_interested" && <p className="text-sm text-slate-600">To close the lead, use <b>Lost</b> on the lead page after saving.</p>}
        <ErrorText msg={s.error} />
        <Footer onClose={onClose} busy={s.busy} label="Save feedback" />
      </form>
    </Modal>
  );
}

export function DemoMoveModal({ demo, cancel, onClose, onDone }: { demo: S.Demo; cancel?: boolean; onClose: () => void; onDone: () => void }) {
  const [at, setAt] = useState(isoToIstInput(demo.at));
  const [reason, setReason] = useState("");
  const s = useSubmit();
  return (
    <Modal open onClose={onClose} title={cancel ? "Cancel demo" : "Reschedule demo"}>
      <form className="space-y-5" onSubmit={(e) => { e.preventDefault(); void s.run(async () => {
        await S.updateDemo(demo.id, cancel ? { action: "cancel", reason } : { action: "reschedule", at: istToIso(at), reason });
        onDone();
      }); }}>
        {!cancel && <Input label="New date and time (IST)" type="datetime-local" value={at} onChange={(e) => setAt(e.target.value)} />}
        <Input label={cancel ? "Why *" : "Why (optional)"} value={reason} onChange={(e) => setReason(e.target.value)} />
        <ErrorText msg={s.error} />
        <Footer onClose={onClose} busy={s.busy} label={cancel ? "Cancel demo" : "Reschedule"} variant={cancel ? "danger" : "primary"} />
      </form>
    </Modal>
  );
}

// ------------------------------------------------------------------ commercials and closing

function estimate(p: { platform_fee: number; price_page: number; price_page_above: number; tier_pages: number; est_pages: number }) {
  const usage = Math.min(p.est_pages, p.tier_pages) * p.price_page + Math.max(0, p.est_pages - p.tier_pages) * p.price_page_above;
  return p.platform_fee + usage;
}

export function ProposalModal({ lead, last, onClose, onDone }: { lead: S.Lead; last?: S.Proposal; onClose: () => void; onDone: () => void }) {
  const [pricing, setPricing] = useState<S.Pricing | null>(null);
  const [f, setF] = useState({ plan: last?.plan ?? "annual", platform_fee: String(last?.platform_fee ?? ""), price_page: String(last?.price_page ?? ""),
    price_page_above: String(last?.price_page_above ?? ""), tier_pages: String(last?.tier_pages ?? ""),
    est_pages: String(last?.est_pages ?? ((lead.jobs_month ?? 0) * 10 || "")), shared: false, expected_close: last?.expected_close ?? "", notes: "" });
  useEffect(() => {
    S.getPricing().then((p) => {
      setPricing(p);
      if (!last) setF((x) => ({ ...x, platform_fee: String(p.plans[0].platform_fee), price_page: String(p.price_page),
        price_page_above: String(p.price_page_above), tier_pages: String(p.tier_pages) }));
    }).catch(() => {});
  }, [last]);
  const n = (v: string) => Number(v) || 0;
  const est = estimate({ platform_fee: n(f.platform_fee), price_page: n(f.price_page), price_page_above: n(f.price_page_above), tier_pages: n(f.tier_pages), est_pages: n(f.est_pages) });
  const s = useSubmit();
  return (
    <Modal open onClose={onClose} title={last ? `New proposal version - ${lead.company}` : `Proposal - ${lead.company}`} maxWidth="max-w-2xl">
      <form className="space-y-5" onSubmit={(e) => { e.preventDefault(); void s.run(async () => {
        await S.addProposal(lead.id, { plan: f.plan, platform_fee: n(f.platform_fee), price_page: n(f.price_page), price_page_above: n(f.price_page_above),
          tier_pages: n(f.tier_pages), est_pages: n(f.est_pages), shared_at: f.shared ? todayIst() : null, expected_close: f.expected_close || null, notes: f.notes });
        onDone();
      }); }}>
        <p className="text-sm text-slate-500">Reference prices are filled in; change any of them for this customer. Amounts are before GST.</p>
        <div className="grid gap-4 sm:grid-cols-2">
          <Select label="Plan" value={f.plan} onChange={(e) => {
            const plan = e.target.value; const ref = pricing?.plans.find((p) => p.key === plan);
            setF({ ...f, plan, platform_fee: ref ? String(ref.platform_fee) : f.platform_fee });
          }}>
            {(pricing?.plans ?? [{ key: "annual", label: "Annual", platform_fee: 0 }]).map((p) => <option key={p.key} value={p.key}>{p.label} - {rupees(p.platform_fee)}/month</option>)}
          </Select>
          <Input label="Platform fee (₹ a month)" value={f.platform_fee} inputMode="decimal" onChange={(e) => setF({ ...f, platform_fee: e.target.value })} />
          <Input label="AI processing price a page (₹)" value={f.price_page} inputMode="decimal" onChange={(e) => setF({ ...f, price_page: e.target.value })} />
          <Input label="Price a page above the tier (₹)" value={f.price_page_above} inputMode="decimal" onChange={(e) => setF({ ...f, price_page_above: e.target.value })} />
          <Input label="Tier (pages a month)" value={f.tier_pages} inputMode="numeric" onChange={(e) => setF({ ...f, tier_pages: e.target.value })} />
          <Input label="Estimated pages a month" value={f.est_pages} inputMode="numeric" onChange={(e) => setF({ ...f, est_pages: e.target.value })} />
          <Input label="Expected closing date" type="date" value={f.expected_close} onChange={(e) => setF({ ...f, expected_close: e.target.value })} />
          <div className="flex flex-col justify-end rounded-xl bg-brand-50 px-4 py-3">
            <span className="text-xs font-medium text-brand-700">Estimated monthly revenue</span>
            <span className="text-2xl font-bold text-ink">{rupees(est)}</span>
          </div>
          <div className="sm:col-span-2"><TextArea label="Notes" value={f.notes} onChange={(e) => setF({ ...f, notes: e.target.value })} /></div>
        </div>
        <label className="inline-flex items-center gap-2 text-sm"><input type="checkbox" className="accent-brand-600" checked={f.shared} onChange={(e) => setF({ ...f, shared: e.target.checked })} />Shared with the customer today</label>
        <ErrorText msg={s.error} />
        <Footer onClose={onClose} busy={s.busy} label="Save proposal" />
      </form>
    </Modal>
  );
}

export function WonModal({ lead, last, onClose, onDone }: { lead: S.Lead; last?: S.Proposal; onClose: () => void; onDone: () => void }) {
  const [f, setF] = useState({ plan: last?.plan ?? "annual", platform_fee: String(last?.platform_fee ?? ""), price_page: String(last?.price_page ?? ""),
    est_revenue: String(last?.est_revenue ?? ""), start_date: todayIst(), streams: lead.streams, handover_notes: "" });
  const s = useSubmit();
  return (
    <Modal open onClose={onClose} title={`Won - ${lead.company}`} maxWidth="max-w-2xl">
      <form className="space-y-5" onSubmit={(e) => { e.preventDefault(); void s.run(async () => {
        await S.markWon(lead.id, { plan: f.plan, platform_fee: Number(f.platform_fee) || 0, price_page: Number(f.price_page) || 0,
          est_revenue: Number(f.est_revenue) || 0, start_date: f.start_date, streams: f.streams, handover_notes: f.handover_notes });
        onDone();
      }); }}>
        <p className="text-sm text-slate-500">This creates the customer record for onboarding (or completes the one made at the hand-over to Support). The lead keeps its whole history.</p>
        <div className="grid gap-4 sm:grid-cols-2">
          <Select label="Plan *" value={f.plan} onChange={(e) => setF({ ...f, plan: e.target.value })}>
            {Object.entries(PLAN_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </Select>
          <Input label="Agreed platform fee (₹ a month) *" value={f.platform_fee} inputMode="decimal" onChange={(e) => setF({ ...f, platform_fee: e.target.value })} />
          <Input label="Agreed price a page (₹) *" value={f.price_page} inputMode="decimal" onChange={(e) => setF({ ...f, price_page: e.target.value })} />
          <Input label="Estimated monthly revenue (₹)" value={f.est_revenue} inputMode="decimal" onChange={(e) => setF({ ...f, est_revenue: e.target.value })} />
          <Input label="Subscription start date *" type="date" value={f.start_date} onChange={(e) => setF({ ...f, start_date: e.target.value })} />
          <div className="sm:col-span-2"><StreamPicker label="Shipment types selected *" value={f.streams} onChange={(streams) => setF({ ...f, streams })} /></div>
          <div className="sm:col-span-2"><TextArea label="Handover notes for onboarding" value={f.handover_notes} onChange={(e) => setF({ ...f, handover_notes: e.target.value })} /></div>
        </div>
        <ErrorText msg={s.error} />
        <Footer onClose={onClose} busy={s.busy} label="Mark won" variant="accent" />
      </form>
    </Modal>
  );
}

export function LostModal({ lead, onClose, onDone }: { lead: S.Lead; onClose: () => void; onDone: () => void }) {
  const [f, setF] = useState({ reason: "", competitor: "", remarks: "" });
  const s = useSubmit();
  return (
    <Modal open onClose={onClose} title={`Lost - ${lead.company}`} maxWidth="max-w-lg">
      <form className="space-y-5" onSubmit={(e) => { e.preventDefault(); void s.run(async () => { await S.markLost(lead.id, f); onDone(); }); }}>
        <Select label="Loss reason *" value={f.reason} onChange={(e) => setF({ ...f, reason: e.target.value })}>
          <option value="">Choose</option>
          {S.LOST_REASONS.map((r) => <option key={r} value={r}>{LOST_LABEL[r]}</option>)}
        </Select>
        <Input label="Competitor (optional)" value={f.competitor} onChange={(e) => setF({ ...f, competitor: e.target.value })} />
        <TextArea label={f.reason === "other" ? "Remarks *" : "Remarks"} value={f.remarks} onChange={(e) => setF({ ...f, remarks: e.target.value })} />
        <ErrorText msg={s.error} />
        <Footer onClose={onClose} busy={s.busy} label="Mark lost" variant="danger" />
      </form>
    </Modal>
  );
}

/** Pick an open lead first - Schedule Demo, Add Follow-up and Add Customer on the list pages, since
 * every demo, follow-up and customer belongs to a lead. */
export function LeadPickerModal({ title, onClose, onPick }: { title: string; onClose: () => void; onPick: (lead: S.Lead) => void }) {
  const [q, setQ] = useState("");
  const [rows, setRows] = useState<S.Lead[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    const t = setTimeout(() => {
      S.listLeads({ q: q.trim(), stage: "open" }).then((r) => setRows(r.leads.slice(0, 30))).catch((e) => setError(apiError(e, "Could not load leads.")));
    }, 250);
    return () => clearTimeout(t);
  }, [q]);
  return (
    <Modal open onClose={onClose} title={title} maxWidth="max-w-xl">
      <div className="space-y-3">
        <Input label="Which lead?" autoFocus placeholder="Company, contact or mobile" value={q} onChange={(e) => setQ(e.target.value)} />
        <ErrorText msg={error} />
        <ul className="max-h-80 divide-y divide-slate-100 overflow-y-auto rounded-xl border border-slate-100">
          {rows === null ? <li className="px-3 py-2.5 text-sm text-slate-500">Loading…</li>
            : rows.length === 0 ? <li className="px-3 py-2.5 text-sm text-slate-500">No open lead matches. Add it on Leads first.</li>
            : rows.map((l) => (
              <li key={l.id}>
                <button type="button" onClick={() => onPick(l)} className="block w-full px-3 py-2.5 text-left hover:bg-slate-50">
                  <span className="block text-sm font-semibold text-ink">{l.company}</span>
                  <span className="block text-xs text-slate-500">{[l.contact_name, l.city, l.owner_name || "Unassigned"].filter(Boolean).join(" · ")}</span>
                </button>
              </li>
            ))}
        </ul>
      </div>
    </Modal>
  );
}


/** What the Sales admin sets per person (Sales > Team). */
export const TARGET_FIELDS: { key: keyof S.Targets; label: string; hint: string; max: number }[] = [
  { key: "daily_new", label: "New leads a day", hint: "Never-called New leads the phone's Today hands them each day (Ready ERP first).", max: 50 },
  { key: "calls", label: "Calls a week", hint: "Calls made, Monday to Sunday.", max: 500 },
  { key: "discussions", label: "Discussions a week", hint: "Leads moved to Discussion this week.", max: 500 },
  { key: "demos", label: "Demos booked a week", hint: "Demos they booked this week.", max: 500 },
  { key: "decisions", label: "Moved to Decision a week", hint: "Leads moved to Decision Pending this week.", max: 500 },
  { key: "handovers", label: "Handed over a week", hint: "Leads handed over to Support (Implementation Pending) this week.", max: 500 },
];

export function TargetsModal({ member, onClose, onDone }: { member: S.Member; onClose: () => void; onDone: () => void }) {
  const [v, setV] = useState<Record<string, string>>(() =>
    Object.fromEntries(TARGET_FIELDS.map((f) => [f.key, String(member.targets[f.key])])));
  const { busy, error, setError, run } = useSubmit();
  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    const body: Partial<S.Targets> = {};
    for (const f of TARGET_FIELDS) {
      const n = Number(v[f.key]);
      if (!Number.isInteger(n) || n < 0 || n > f.max) { setError(`${f.label}: a whole number from 0 to ${f.max}.`); return; }
      body[f.key] = n;
    }
    void run(async () => { await S.setTargets(member.id, body); onDone(); });
  };
  return (
    <Modal open onClose={onClose} title={`Targets for ${member.name}`} maxWidth="max-w-lg">
      <form onSubmit={submit} className="space-y-4">
        {TARGET_FIELDS.map((f) => (
          <div key={f.key}>
            <Input label={f.label} type="number" min={0} max={f.max} value={v[f.key]} onChange={(e) => setV((x) => ({ ...x, [f.key]: e.target.value }))} />
            <p className="mt-1 text-xs text-slate-500">{f.hint}</p>
          </div>
        ))}
        <ErrorText msg={error} />
        <Footer onClose={onClose} busy={busy} label="Save" />
      </form>
    </Modal>
  );
}


/** Hand over to Support (2026-12-22) - moving a lead to Implementation Pending, where sales ends. Makes the
 *  customer record and alerts the Support team (a ticket on their dashboard and a push to their phones). */
export function HandoverModal({ lead, onClose, onDone }: { lead: S.Lead; onClose: () => void; onDone: () => void }) {
  const [f, setF] = useState({ price_page: "2.50", platform_fee: "", start_date: todayIst(), streams: lead.streams, erp: lead.erp,
    jobs_month: lead.jobs_month ? String(lead.jobs_month) : "", setup_contact: lead.contact_name, setup_phone: lead.phone, notes: "" });
  const s = useSubmit();
  return (
    <Modal open onClose={onClose} title={`Hand over to Support - ${lead.company}`} maxWidth="max-w-2xl">
      <form className="space-y-5" onSubmit={(e) => { e.preventDefault(); void s.run(async () => {
        if (!(Number(f.price_page) > 0)) throw new Error("Give the price agreed a page.");
        await S.handOver(lead.id, { price_page: Number(f.price_page), platform_fee: Number(f.platform_fee) || 0, start_date: f.start_date,
          streams: f.streams, erp: f.erp, jobs_month: Number(f.jobs_month) || null, setup_contact: f.setup_contact, setup_phone: f.setup_phone,
          notes: f.notes });
        onDone();
      }); }}>
        <p className="text-sm text-slate-500">Sales&apos; job ends here. This moves the lead to Implementation Pending, makes the customer record and alerts the Support team to start the setup.</p>
        <div className="grid gap-4 sm:grid-cols-2">
          <Input label="Price agreed (₹ a page) *" value={f.price_page} inputMode="decimal" onChange={(e) => setF({ ...f, price_page: e.target.value })} />
          <Input label="Platform fee (₹ a month, if agreed)" value={f.platform_fee} inputMode="decimal" onChange={(e) => setF({ ...f, platform_fee: e.target.value })} />
          <Input label="Start date *" type="date" value={f.start_date} onChange={(e) => setF({ ...f, start_date: e.target.value })} />
          <Input label="Jobs a month" value={f.jobs_month} inputMode="numeric" onChange={(e) => setF({ ...f, jobs_month: e.target.value })} />
          <div className="sm:col-span-2"><StreamPicker label="Shipment types *" value={f.streams} onChange={(streams) => setF({ ...f, streams })} /></div>
          <ErpPicker value={f.erp} onChange={(erp) => setF({ ...f, erp })} />
          <div />
          <Input label="Client contact for setup *" value={f.setup_contact} onChange={(e) => setF({ ...f, setup_contact: e.target.value })} />
          <Input label="Their phone" value={f.setup_phone} onChange={(e) => setF({ ...f, setup_phone: e.target.value })} />
          <div className="sm:col-span-2"><TextArea label="Notes for Support" value={f.notes} onChange={(e) => setF({ ...f, notes: e.target.value })} placeholder="What goes live first, sample documents…" /></div>
        </div>
        <ErrorText msg={s.error} />
        <Footer onClose={onClose} busy={s.busy} label="Hand over to Support" />
      </form>
    </Modal>
  );
}
