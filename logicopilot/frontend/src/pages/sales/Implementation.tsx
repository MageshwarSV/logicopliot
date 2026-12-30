/** A customer being set up (30 Dec 2026): how many days since they agreed / since the start, which step it is at, and
 * what we wait for. On the Dashboard's CEO view and on Success. Every step asks the real date it was done. */
import { useState } from "react";
import { Link } from "react-router-dom";
import { Check } from "lucide-react";
import * as S from "../../api/sales";
import { Button } from "../../components/ui/Button";
import { Card } from "../../components/ui/Card";
import { Input } from "../../components/ui/Input";
import { Modal } from "../../components/ui/Modal";
import { Pill } from "../../components/ui/StatusBadge";
import { JobsBadge, ErrorText, apiError, istDate, plainDate, todayIst } from "./crm";

const STEPS: { key: S.SetupStep; short: string; label: string }[] = [
  { key: "nda", short: "NDA", label: "NDA signed" }, { key: "erp_login", short: "ERP login", label: "ERP login received" },
  { key: "setup", short: "Set up", label: "Set up done" }, { key: "test", short: "Test jobs", label: "Test jobs done" }, { key: "live", short: "Live", label: "Live" },
];
const daysSince = (day: string) => Math.max(0, Math.round((Date.parse(todayIst()) - Date.parse(day)) / 86400000));
const istDay = (iso: string) => new Date(iso).toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });
const plural = (n: number) => `${n} day${n === 1 ? "" : "s"}`;

/** How long it takes: from the start, or - not started yet - from the day they agreed. */
export function setupDays(c: S.Customer): number {
  return daysSince(c.setup.start ?? istDay(c.handed_over_at ?? c.won_at ?? new Date().toISOString()));
}

function StepModal({ customer, step, label, onClose, onSaved }: { customer: S.Customer; step: S.SetupStep; label: string; onClose: () => void; onSaved: () => void }) {
  const had = customer.setup[step];
  const [on, setOn] = useState(had ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const save = async (value: string | null) => {
    setBusy(true); setError(null);
    try { await S.editCustomer(customer.id, { step, on: value }); onSaved(); } catch (e) { setError(apiError(e, "Could not save.")); setBusy(false); }
  };
  return (
    <Modal open onClose={onClose} title={`${label} - ${customer.company}`} maxWidth="max-w-md">
      <div className="space-y-4">
        <Input label={step === "start" ? "Which date did it start? *" : "Which date was it done? *"} type="date" max={todayIst()} value={on} onChange={(e) => setOn(e.target.value)} />
        <ErrorText msg={error} />
        <div className="flex flex-wrap justify-end gap-2">
          {had && <Button variant="secondary" disabled={busy} onClick={() => void save(null)}>Not done yet</Button>}
          <Button isLoading={busy} disabled={!on} onClick={() => void save(on)}>Save</Button>
        </div>
      </div>
    </Modal>
  );
}

function Waiting({ customer, onSaved }: { customer: S.Customer; onSaved: () => void }) {
  const had = customer.setup.waiting_for ?? "";
  const [text, setText] = useState(had);
  const [error, setError] = useState<string | null>(null);
  const save = async () => {
    try { await S.editCustomer(customer.id, { waiting_for: text }); setError(null); onSaved(); } catch (e) { setError(apiError(e, "Could not save.")); }
  };
  return (
    <form className="mt-4 space-y-2" onSubmit={(e) => { e.preventDefault(); void save(); }}>
      <div className="flex items-end gap-2">
        <div className="min-w-0 flex-1"><Input label="Waiting for" value={text} maxLength={300} placeholder="e.g. party list from them" onChange={(e) => setText(e.target.value)} /></div>
        {text.trim() !== had && <Button type="submit" variant="secondary">Save</Button>}
      </div>
      <ErrorText msg={error} />
    </form>
  );
}

export function ImplementationCard({ customer: c, onSaved }: { customer: S.Customer; onSaved: () => void }) {
  const [step, setStep] = useState<{ key: S.SetupStep; label: string } | null>(null);
  const started = c.setup.start;
  const live = c.setup.live;
  const next = STEPS.find((s) => !c.setup[s.key]);
  const days = setupDays(c);
  const last = STEPS.reduce((d, s) => (c.setup[s.key] && c.setup[s.key]! > d ? c.setup[s.key]! : d), started ?? "");
  return (
    <Card className="rounded-t-none border-t-4 border-t-accent-600 p-5">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="text-xs font-semibold text-accent-800">Implementation</p>
          <Link to={`/sales/lead/${c.lead_id}`} className="mt-0.5 block text-lg font-bold text-ink hover:underline">{c.company} <JobsBadge id={c.lead_id} /></Link>
          <p className="text-xs text-slate-500">{[c.erp || "ERP not known", c.salesperson_name].filter(Boolean).join(" · ")}</p>
        </div>
        <span className="shrink-0"><Pill tone={live ? "emerald" : started ? "accent" : "rose"}>{live ? "Live" : started ? "In progress" : "Not started"}</Pill></span>
      </div>
      <div className="mt-3 flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
        {live ? <p className="text-sm text-slate-600">Live since {plainDate(live)}. Mark the lead Won to count it as a customer.</p>
          : started ? <><p className="text-3xl font-bold text-accent-800">Day {days + 1}</p>
              <button type="button" className="min-h-10 text-sm text-slate-600 hover:underline" onClick={() => setStep({ key: "start", label: "Implementation started" })}>Started {plainDate(started)}</button></>
          : <p className="text-sm text-slate-600"><span className="mr-1.5 text-3xl font-bold tabular-nums text-rose-600">{days}</span>{days === 1 ? "day" : "days"} since they agreed, {istDate(c.handed_over_at ?? c.won_at)}</p>}
      </div>
      <ol className="mt-3 grid grid-cols-5 gap-1.5 text-center text-xs">
        {STEPS.map((s) => {
          const done = c.setup[s.key];
          const now = started && s === next;
          const bar = <><span className={`mb-1 block h-2.5 rounded-full ${done ? "bg-emerald-600" : now ? "bg-accent-500" : "bg-slate-200"}`} />{s.short}</>;
          return (
            <li key={s.key} className={done ? "font-medium text-emerald-700" : now ? "font-semibold text-accent-800" : "text-slate-500"}>
              {started ? <button type="button" className="min-h-11 w-full" title={done ? `${s.label} ${plainDate(done)}` : s.label} onClick={() => setStep(s)}>{bar}</button> : bar}
            </li>
          );
        })}
      </ol>
      {started && (
        <ul className="mt-2 divide-y divide-slate-100 text-sm">
          {STEPS.filter((s) => c.setup[s.key]).map((s) => (
            <li key={s.key} className="flex justify-between gap-3 py-2"><span className="text-slate-700">{s.label}</span><span className="text-slate-500">{plainDate(c.setup[s.key])}</span></li>
          ))}
        </ul>
      )}
      {!started ? <Button variant="accent" className="mt-4 w-full" onClick={() => setStep({ key: "start", label: "Start implementation" })}>Start implementation</Button>
        : next && !live && (
          <>
            <div className="mt-3 flex flex-wrap items-center justify-between gap-3 rounded-xl bg-accent-50 px-3.5 py-3 text-sm">
              <span className="text-accent-900"><b>Now: {next.short}</b> · {plural(daysSince(last))} here</span>
              <Button size="sm" onClick={() => setStep(next)}><Check className="h-4 w-4" />{next.label}</Button>
            </div>
            <Waiting key={`${c.id}-${c.setup.waiting_for ?? ""}`} customer={c} onSaved={onSaved} />
          </>
        )}
      {step && <StepModal customer={c} step={step.key} label={step.label} onClose={() => setStep(null)} onSaved={() => { setStep(null); onSaved(); }} />}
    </Card>
  );
}
