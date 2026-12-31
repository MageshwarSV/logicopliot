/** Finance > Payment Reminders (31 Dec 2026): what we have to pay, soonest first - servers, rent, laptop EMIs - with one
 *  "Made payment" button that also records the expense. One form adds anything; a laptop also says who has it (empty =
 *  spare). Took the place of the Repeating tab of Income & Expense. Logic: backend app/core/expenses.py payments_due. */
import { useCallback, useEffect, useState, type FormEvent } from "react";
import { BellRing, CheckCircle2, Laptop, Pencil, Plus, Repeat } from "lucide-react";
import { AppShell } from "../../components/AppShell";
import { Card } from "../../components/ui/Card";
import { Button } from "../../components/ui/Button";
import { Input, Select } from "../../components/ui/Input";
import { Alert } from "../../components/ui/Alert";
import { Tabs } from "../../components/ui/Tabs";
import { Modal } from "../../components/ui/Modal";
import { Toggle } from "../../components/ui/Toggle";
import { SectionHeading } from "../../components/ui/SectionHeading";
import { Pill, type Tone } from "../../components/ui/StatusBadge";
import * as api from "../../api/expenses";
import { apiError } from "../../api/onboardingTemplate";
import { formatInr } from "./financeFormat";

const today = () => new Date().toLocaleDateString("en-CA");
const date = (iso: string) => new Date(`${iso}T00:00:00`);
const every = (n: number) => api.REPEAT_EVERY.find((x) => x.months === n)?.label ?? "";
const WHEN: { key: api.DueWhen; label: string; tone: Tone; edge: string }[] = [
  { key: "overdue", label: "Overdue", tone: "rose", edge: "border-l-rose-500" },
  { key: "today", label: "Today", tone: "accent", edge: "border-l-accent-500" },
  { key: "week", label: "Next 7 days", tone: "amber", edge: "border-l-amber-400" },
  { key: "month", label: "Later this month", tone: "brand", edge: "border-l-brand-500" },
  { key: "later", label: "After this month", tone: "slate", edge: "border-l-slate-300" },
];
const daysText = (n: number) => n < 0 ? `${-n} ${n === -1 ? "day" : "days"} late` : n === 0 ? "Today" : n === 1 ? "Tomorrow" : `In ${n} days`;

type Draft = {
  id: string | null; is_laptop: boolean; payee: string; description: string; person: string; category_id: string; amount: number;
  gst_amount: number; every_months: number; next_due: string; was_due: string; day_of_month: number; payments_left: string;
  payment_mode: api.PaymentMode; active: boolean;
};
type Paying = { row: api.Due; paid_on: string; amount: number; gst_amount: number };

export function PaymentRemindersPage() {
  const [due, setDue] = useState<api.DueList | null>(null);
  const [all, setAll] = useState<api.Recurring[]>([]);
  const [cats, setCats] = useState<api.ExpenseCategory[]>([]);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [paying, setPaying] = useState<Paying | null>(null);
  const [error, setError] = useState("");
  const [info, setInfo] = useState("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => {
    Promise.all([api.listDue(), api.listRecurring()]).then(([d, r]) => { setDue(d); setAll(r); })
      .catch((e) => setError(apiError(e, "Could not load the payments.")));
  }, []);
  useEffect(() => {
    load();
    api.listCategories().then((c) => setCats(c.filter((x) => x.active && x.kind === "other"))).catch(() => undefined);
  }, [load]);

  const act = async (work: () => Promise<void>, done: string) => {
    setBusy(true); setError(""); setInfo("");
    try { await work(); setInfo(done); setDraft(null); setPaying(null); load(); }
    catch (e) { setError(apiError(e, "Could not save.")); }
    finally { setBusy(false); }
  };
  const add = (is_laptop: boolean) => {
    setError("");
    setDraft({ id: null, is_laptop, payee: "", description: "", person: "", amount: 0, gst_amount: 0, every_months: 1, next_due: today(),
      was_due: "", day_of_month: 1, payments_left: "", payment_mode: "bank", active: true,
      category_id: (cats.find((c) => c.name === (is_laptop ? "Other" : "Servers & cloud")) ?? cats[0])?.id ?? "" });
  };
  const edit = (r: api.Recurring) => {
    setError("");
    setDraft({ id: r.id, is_laptop: r.is_laptop, payee: r.payee, description: r.description, person: r.person, category_id: r.category_id,
      amount: r.amount, gst_amount: r.gst_amount, every_months: r.every_months, next_due: r.next_due ?? "", was_due: r.next_due ?? "",
      day_of_month: r.day_of_month, payments_left: r.payments_left === null ? "" : String(r.payments_left), payment_mode: r.payment_mode, active: r.active });
  };
  const save = (ev: FormEvent) => {
    ev.preventDefault();
    if (!draft) return;
    const d = draft;
    void act(() => api.saveRecurring(d.id, {
      is_laptop: d.is_laptop, payee: d.payee, description: d.description, person: d.is_laptop ? d.person : "", category_id: d.category_id,
      amount: d.amount, gst_amount: d.gst_amount, every_months: d.every_months, payment_mode: d.payment_mode, active: d.active,
      payments_left: d.payments_left === "" ? null : Number(d.payments_left), start_month: d.next_due.slice(0, 7),
      // an untouched date keeps its day (the 31st shows as the 28th in February)
      day_of_month: d.next_due && d.next_due !== d.was_due ? Number(d.next_due.slice(8, 10)) : d.day_of_month,
    }), `Saved: ${d.payee}.`);
  };
  const pay = (ev: FormEvent) => {
    ev.preventDefault();
    if (!paying) return;
    const p = paying;
    void act(() => api.madePayment({ recurring_id: p.row.recurring_id, month: p.row.month, paid_on: p.paid_on, amount: p.amount, gst_amount: p.gst_amount }),
      `Paid: ${p.row.payee} - ${formatInr(p.amount + p.gst_amount)}. It is under Expenses now.`);
  };

  const rows = due?.rows ?? [];
  const laptops = all.filter((r) => r.is_laptop);
  const others = all.filter((r) => !r.is_laptop);
  return (
    <AppShell title="Payment Reminders" icon={<BellRing className="h-6 w-6" />} subtitle="Everything we have to pay, with its date - amounts with GST.">
      <div className="flex flex-col gap-5">
        {error && !draft && !paying && <Alert>{error}</Alert>}
        {info && <Card className="border-emerald-200 bg-emerald-50 px-4 py-2.5 text-sm text-emerald-800">{info}</Card>}

        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          {WHEN.slice(0, 4).map((w) => {
            const mine = rows.filter((r) => r.when === w.key);
            return (
              <Card key={w.key} className={`border-l-4 px-4 py-3 ${w.edge}`}>
                <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">{w.label}</p>
                <p className="mt-1 text-xl font-bold tabular-nums text-ink">{formatInr(mine.reduce((a, r) => a + r.total, 0))}</p>
                <p className="text-xs text-slate-500">{mine.length === 0 ? "Nothing to pay" : `${mine.length} ${mine.length === 1 ? "payment" : "payments"}`}</p>
              </Card>
            );
          })}
        </div>

        <Card className="px-5 py-4">
          <SectionHeading icon={<BellRing className="h-5 w-5" />} title="To pay" actions={
            <div className="flex gap-2">
              <Button size="sm" variant="secondary" onClick={() => add(true)}><Laptop className="h-4 w-4" /> Add laptop</Button>
              <Button size="sm" onClick={() => add(false)}><Plus className="h-4 w-4" /> Add payment</Button>
            </div>} />
          {WHEN.filter((w) => rows.some((r) => r.when === w.key)).map((w) => (
            <div key={w.key} className="mt-3 first:mt-0">
              <p className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-slate-500">{w.label}</p>
              <div className="grid gap-2">
                {rows.filter((r) => r.when === w.key).map((r) => (
                  <div key={`${r.recurring_id}-${r.month}`} className={`flex flex-wrap items-center gap-x-4 gap-y-2 rounded-xl border border-l-4 border-slate-200 px-4 py-3 ${w.edge}`}>
                    <div className="w-12 shrink-0 text-center leading-tight">
                      <p className="text-xl font-bold tabular-nums text-ink">{date(r.due).getDate()}</p>
                      <p className="text-xs text-slate-500">{date(r.due).toLocaleDateString("en-IN", { month: "short" })}</p>
                    </div>
                    <div className="min-w-40 flex-1">
                      <p className="flex items-center gap-1.5 font-semibold text-ink">{r.is_laptop && <Laptop className="h-4 w-4 text-slate-400" />}{r.payee}</p>
                      <p className="text-xs text-slate-500">{[r.is_laptop ? r.person || "Spare" : r.description, every(r.every_months)].filter(Boolean).join(" · ")}</p>
                    </div>
                    <Pill tone={w.tone}>{daysText(r.days_left)}</Pill>
                    <p className="w-28 text-right font-semibold tabular-nums text-ink">{formatInr(r.total)}</p>
                    <Button size="sm" variant={r.when === "later" ? "secondary" : "primary"}
                      onClick={() => { setError(""); setPaying({ row: r, paid_on: today(), amount: r.amount, gst_amount: r.gst_amount }); }}>
                      <CheckCircle2 className="h-4 w-4" /> Made payment</Button>
                  </div>))}
              </div>
            </div>))}
          {due && !rows.length && <p className="py-4 text-sm text-slate-500">Nothing to pay. Add a server, rent, subscription or laptop once - its date then comes up here by itself.</p>}
        </Card>

        <div className="grid items-start gap-5 lg:grid-cols-2">
          <Card className="px-5 py-4">
            <SectionHeading icon={<Laptop className="h-5 w-5" />} title={`Laptops (${laptops.length})`} />
            <ItemList rows={laptops} onEdit={edit} empty="No laptops added yet." />
          </Card>
          <Card className="px-5 py-4">
            <SectionHeading icon={<Repeat className="h-5 w-5" />} title={`Other repeating payments (${others.length})`} />
            <ItemList rows={others} onEdit={edit} empty="None yet." />
          </Card>
        </div>
      </div>

      <Modal open={paying !== null} onClose={() => setPaying(null)} title={paying ? `Made payment: ${paying.row.payee}` : ""} maxWidth="max-w-md">
        {paying && (
          <form className="grid gap-4 sm:grid-cols-2" onSubmit={pay}>
            {error && <div className="sm:col-span-2"><Alert>{error}</Alert></div>}
            <div className="sm:col-span-2"><Input label="Paid on" type="date" required value={paying.paid_on} onChange={(e) => setPaying({ ...paying, paid_on: e.target.value })} /></div>
            <Input label="Amount before GST (₹)" type="number" min={0} step="0.01" required value={paying.amount || ""} onChange={(e) => setPaying({ ...paying, amount: Number(e.target.value) || 0 })} />
            <Input label="GST (₹)" type="number" min={0} step="0.01" value={paying.gst_amount || ""} onChange={(e) => setPaying({ ...paying, gst_amount: Number(e.target.value) || 0 })} />
            <div className="flex items-center justify-between gap-2 sm:col-span-2">
              <p className="text-sm text-slate-600">Total <b className="tabular-nums text-ink">{formatInr(paying.amount + paying.gst_amount)}</b></p>
              <Button type="submit" disabled={busy}><CheckCircle2 className="h-4 w-4" /> Made payment</Button>
            </div>
          </form>
        )}
      </Modal>

      <Modal open={draft !== null} onClose={() => setDraft(null)} maxWidth="max-w-lg"
        title={draft ? `${draft.id ? "Change" : "Add"} ${draft.is_laptop ? "laptop" : "payment"}` : ""}>
        {draft && (
          <form className="grid gap-4 sm:grid-cols-2" onSubmit={save}>
            {error && <div className="sm:col-span-2"><Alert>{error}</Alert></div>}
            <Input label={draft.is_laptop ? "Laptop" : "Paid to"} required value={draft.payee} placeholder={draft.is_laptop ? "e.g. Dell Latitude 5440" : "e.g. SquareBrothers"}
              onChange={(e) => setDraft({ ...draft, payee: e.target.value })} />
            {draft.is_laptop ? (
              <div><Input label="Who has it (empty = spare)" value={draft.person} list="laptop-people" onChange={(e) => setDraft({ ...draft, person: e.target.value })} />
                <datalist id="laptop-people">{(due?.people ?? []).map((p) => <option key={p} value={p} />)}</datalist></div>
            ) : (
              <Input label="For what" value={draft.description} placeholder="e.g. server.cargora-db" onChange={(e) => setDraft({ ...draft, description: e.target.value })} />
            )}
            <Input label={draft.is_laptop ? "Each payment, before GST (₹)" : "Amount before GST (₹)"} type="number" min={0} step="0.01" required={!draft.is_laptop}
              value={draft.amount || ""} placeholder={draft.is_laptop ? "Empty = fully paid" : ""} onChange={(e) => setDraft({ ...draft, amount: Number(e.target.value) || 0 })} />
            <Input label="GST (₹)" type="number" min={0} step="0.01" value={draft.gst_amount || ""} onChange={(e) => setDraft({ ...draft, gst_amount: Number(e.target.value) || 0 })} />
            <div className="sm:col-span-2">
              <p className="mb-1.5 text-sm font-medium text-ink">Repeats every</p>
              <Tabs items={api.REPEAT_EVERY.map((x) => ({ key: String(x.months), label: x.label }))} value={String(draft.every_months)}
                onChange={(k) => setDraft({ ...draft, every_months: Number(k) })} />
            </div>
            <Input label="Next payment on" type="date" required={!draft.id} value={draft.next_due} onChange={(e) => setDraft({ ...draft, next_due: e.target.value })} />
            <Input label="Payments left (empty = no end)" type="number" min={0} max={600} value={draft.payments_left} placeholder="e.g. 12 for an EMI"
              onChange={(e) => setDraft({ ...draft, payments_left: e.target.value })} />
            <Select label="Expense type" value={draft.category_id} required onChange={(e) => setDraft({ ...draft, category_id: e.target.value })}>
              <option value="">Choose</option>{cats.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
            </Select>
            <Select label="Paid by" value={draft.payment_mode} onChange={(e) => setDraft({ ...draft, payment_mode: e.target.value as api.PaymentMode })}>
              {api.PAYMENT_MODES.map((m) => <option key={m.key} value={m.key}>{m.label}</option>)}
            </Select>
            <div className="flex items-center justify-between gap-2 sm:col-span-2">
              {draft.id ? <label className="flex items-center gap-2 text-sm text-slate-600">
                <Toggle checked={draft.active} label="Remind" onChange={() => setDraft({ ...draft, active: !draft.active })} /> Remind me</label> : <span />}
              <Button type="submit" disabled={busy}>Save</Button>
            </div>
          </form>
        )}
      </Modal>
    </AppShell>
  );
}

function ItemList({ rows, onEdit, empty }: { rows: api.Recurring[]; onEdit: (r: api.Recurring) => void; empty: string }) {
  if (!rows.length) return <p className="py-2 text-sm text-slate-500">{empty}</p>;
  return (
    <div className="divide-y divide-slate-100">
      {rows.map((r) => (
        <div key={r.id} className={`flex items-center gap-3 py-2.5 ${r.active ? "" : "opacity-60"}`}>
          <div className="min-w-0 flex-1">
            <p className="truncate font-medium text-ink">{r.payee}</p>
            <p className="truncate text-xs text-slate-500">
              {[r.is_laptop ? "" : r.description,
                r.next_due ? `${formatInr(r.amount + r.gst_amount)} · ${every(r.every_months)}` : r.is_laptop ? "Fully paid" : "Finished",
                r.payments_left ? `${r.payments_left} left` : ""].filter(Boolean).join(" · ")}</p>
          </div>
          {!r.active && <Pill>Stopped</Pill>}
          {r.is_laptop && (r.person ? <Pill tone="brand">{r.person}</Pill> : <Pill tone="emerald">Spare</Pill>)}
          <Button size="sm" variant="secondary" title="Change" onClick={() => onEdit(r)}><Pencil className="h-4 w-4" /></Button>
        </div>))}
    </div>
  );
}
