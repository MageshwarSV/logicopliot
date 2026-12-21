/** Sales website redesign (2026-12-22) - pieces shared by Leads, Home and Pipeline: the lead score, the ONE
 * next step (cell + "Set next step" dialog, also used to plan many calls N per working day), chip filters. */
import { useState, type SelectHTMLAttributes } from "react";
import * as S from "../../api/sales";
import { Button } from "../../components/ui/Button";
import { Input, Select } from "../../components/ui/Input";
import { Modal } from "../../components/ui/Modal";
import { ErrorText, apiError, istDateTime, istInput, istToIso, todayIst } from "./crm";

export const STEP_LABEL: Record<S.NextStep, string> = {
  call: "Call", demo: "Demo", meeting: "Meeting", send_details: "Send details", proposal: "Send proposal", wait: "Wait for them",
};
export const INTEREST_LABEL: Record<string, string> = { hot: "Hot", warm: "Warm", cold: "Cold" };

/** The lead score (0-100): how good a call it is now. */
export function ScoreBadge({ score }: { score: number }) {
  const tone = score >= 70 ? "bg-accent-50 text-accent-700 ring-accent-200" : score >= 50 ? "bg-amber-50 text-amber-700 ring-amber-200" : "bg-slate-100 text-slate-600 ring-slate-200";
  return <span className={`grid h-9 w-9 shrink-0 place-items-center rounded-full text-sm font-bold ring-1 ${tone}`}>{score}</span>;
}

const DAY = 86400000;
/** "2 days late" / "today" / "Tue 3 PM" for a next step's time. */
export function dueText(iso: string | null | undefined): { text: string; late: boolean } {
  if (!iso) return { text: "", late: false };
  const t = new Date(iso).getTime();
  const now = Date.now();
  const startToday = new Date(`${todayIst()}T00:00:00+05:30`).getTime();
  if (t < startToday) {
    const days = Math.max(1, Math.ceil((startToday - t) / DAY));
    return { text: `${days} day${days === 1 ? "" : "s"} late`, late: true };
  }
  if (t < startToday + DAY) return { text: t < now - 60000 ? "today, late" : "today", late: t < now - 60000 };
  if (t < startToday + 2 * DAY) return { text: "tomorrow", late: false };
  return { text: istDateTime(iso), late: false };
}

/** The Next step column: what and when, red when late; "+ Set next step" when an open lead has none. */
export function NextStepCell({ lead, onSet }: { lead: S.Lead; onSet: () => void }) {
  const open = S.OPEN_STAGES.includes(lead.stage);
  if (!lead.next_step_at) {
    if (!open) return <span className="text-slate-400">-</span>;
    return (
      <button type="button" className="text-sm font-semibold text-rose-600 hover:underline"
        onClick={(e) => { e.stopPropagation(); onSet(); }}>+ Set next step</button>
    );
  }
  const due = dueText(lead.next_step_at);
  const what = lead.next_followup?.note || STEP_LABEL[(lead.next_step_type || "call") as S.NextStep];
  return (
    <div className="leading-tight">
      <div className="text-sm text-ink">{what}</div>
      <div className={`text-xs ${due.late ? "font-semibold text-rose-600" : "text-slate-500"}`}>{due.text}</div>
    </div>
  );
}

/** "11 Dec" / "never" for the last contact. */
export const lastContact = (iso: string | null | undefined) =>
  iso ? new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Kolkata", day: "2-digit", month: "short" }).format(new Date(iso)) : "never";

/** A filter chip: a small rounded select; highlighted when set. */
export function Chip({ label, value, active, children, ...rest }: { label: string; active?: boolean } & SelectHTMLAttributes<HTMLSelectElement>) {
  const on = active ?? !!value;
  return (
    <select aria-label={label} value={value} {...rest}
      className={`cursor-pointer rounded-full border px-3 py-1.5 text-sm font-medium outline-none focus:ring-2 focus:ring-brand-500/30 ${on ? "border-emerald-300 bg-emerald-50 text-emerald-800" : "border-slate-200 bg-white text-slate-700 hover:bg-slate-50"}`}>
      {children}
    </select>
  );
}

/** Set the next step on one or many leads. `spread` (many leads): N a working day from a date, at a time. */
export function NextStepModal({ ids, title, spreadDefault, onClose, onDone }: {
  ids: string[]; title?: string; spreadDefault?: number; onClose: () => void; onDone: (msg: string) => void;
}) {
  const many = ids.length > 1;
  const [step, setStep] = useState<S.NextStep>("call");
  const [when, setWhen] = useState(istInput(1, 10));
  const [spread, setSpread] = useState(!!spreadDefault);
  const [perDay, setPerDay] = useState(String(spreadDefault ?? 10));
  const [start, setStart] = useState(istInput(1, 10).slice(0, 10));
  const [time, setTime] = useState("10:00");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const save = async () => {
    setBusy(true); setError(null);
    try {
      const next = spread
        ? { step, start, per_day: Math.max(1, Number(perDay) || 10), time }
        : { step, due_at: istToIso(when) };
      const r = await S.bulkLeads({ ids, next });
      onDone(`Next step set on ${r.planned} lead${r.planned === 1 ? "" : "s"}${r.closed_skipped ? ` (${r.closed_skipped} closed, left as they are)` : ""}.`);
    } catch (e) { setError(apiError(e, "Could not save.")); setBusy(false); }
  };
  const days = spread ? Math.ceil(ids.length / Math.max(1, Number(perDay) || 10)) : 0;
  return (
    <Modal open onClose={busy ? () => undefined : onClose} title={title ?? (many ? `Next step for ${ids.length} leads` : "Set next step")} maxWidth="max-w-lg">
      <div className="grid gap-4">
        <Select label="Next step" value={step} onChange={(e) => setStep(e.target.value as S.NextStep)}>
          {S.NEXT_STEPS.map((k) => <option key={k} value={k}>{STEP_LABEL[k]}</option>)}
        </Select>
        {many && (
          <label className="flex items-center gap-2 text-sm text-slate-700">
            <input type="checkbox" className="h-4 w-4 accent-brand-600" checked={spread} onChange={(e) => setSpread(e.target.checked)} />
            Spread them over the working days (Monday to Saturday)
          </label>
        )}
        {spread ? (
          <div className="grid gap-4 sm:grid-cols-3">
            <Input label="A day" inputMode="numeric" value={perDay} onChange={(e) => setPerDay(e.target.value.replace(/\D/g, ""))} />
            <Input label="From" type="date" value={start} onChange={(e) => setStart(e.target.value)} />
            <Input label="At" type="time" value={time} onChange={(e) => setTime(e.target.value)} />
            <p className="text-sm text-slate-600 sm:col-span-3">{ids.length} leads, {perDay || 10} a day: about {days} working day{days === 1 ? "" : "s"}.</p>
          </div>
        ) : (
          <Input label="When" type="datetime-local" value={when} onChange={(e) => setWhen(e.target.value)} />
        )}
        {many && <p className="text-xs text-slate-500">A lead has one next step: what is planned now is replaced.</p>}
        <ErrorText msg={error} />
        <div className="flex justify-end gap-2">
          <Button variant="secondary" onClick={onClose} disabled={busy}>Cancel</Button>
          <Button onClick={() => void save()} isLoading={busy}>Save</Button>
        </div>
      </div>
    </Modal>
  );
}
