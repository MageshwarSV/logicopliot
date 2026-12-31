import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import axios from "axios";
import { Building2, FileText, Landmark, Mail, ReceiptText } from "lucide-react";
import { AppShell } from "../../components/AppShell";
import { Card } from "../../components/ui/Card";
import { Alert } from "../../components/ui/Alert";
import { Input, Select, Textarea } from "../../components/ui/Input";
import { SaveBar } from "../../components/ui/SaveBar";
import { Tabs } from "../../components/ui/Tabs";
import * as financeApi from "../../api/saasFinance";

type Settings = financeApi.InvoiceSettings;
const TABS = [
  { key: "company", label: "Company", icon: <Building2 className="h-4 w-4" /> },
  { key: "invoice", label: "Number & terms", icon: <ReceiptText className="h-4 w-4" /> },
  { key: "bank", label: "Bank & notes", icon: <Landmark className="h-4 w-4" /> },
  { key: "email", label: "Email", icon: <Mail className="h-4 w-4" /> },
];
const Field = ({ hint, children }: { hint?: ReactNode; children: ReactNode }) => (
  <div>{children}{hint && <p className="mt-1.5 text-xs text-slate-500">{hint}</p>}</div>
);

/** SaaS Finance -> Invoice settings: Axiora's own details on every Cargora tax invoice.
 *  Used for invoices raised from now on - one already raised keeps the details it was raised with.
 *  31 Dec 2026: one group of fields per tab, and where they stand on the invoice beside them. */
export function SaasFinanceInvoiceSettingsPage() {
  const [s, setS] = useState<Settings>({});
  const [kept, setKept] = useState<Settings>({});
  const [tab, setTab] = useState("company");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const dirty = JSON.stringify(s) !== JSON.stringify(kept);

  useEffect(() => {
    financeApi.getInvoiceSettings().then((x) => { setS(x); setKept(x); })
      .catch(() => setLoadError("Could not load the invoice settings.")).finally(() => setLoading(false));
  }, []);

  const patch = (p: Partial<Settings>) => { setS((x) => ({ ...x, ...p })); setSaved(false); setError(null); };
  const text = (k: keyof Settings, label: string, placeholder?: string) => (
    <Input label={label} value={String(s[k] ?? "")} placeholder={placeholder} onChange={(e) => patch({ [k]: e.target.value })} />
  );

  async function save(e: FormEvent) {
    e.preventDefault();
    setSaving(true); setError(null);
    try {
      const x = await financeApi.saveInvoiceSettings(s);
      setS(x); setKept(x); setSaved(true);
    } catch (err) {
      const said = axios.isAxiosError(err) ? err.response?.data?.detail : null;
      setError(typeof said === "string" ? said : "Could not save.");
    } finally {
      setSaving(false);
    }
  }

  const due = s.due_rule === "days" ? `${s.due_days ?? 0} days after the invoice date` : "1st of next month";
  // The part of the invoice the open tab is about is marked.
  const part = (key: string) => `rounded-lg border px-3 py-2 ${tab === key ? "border-brand-300 bg-brand-50/60" : "border-transparent"}`;
  const none = <span className="text-slate-400">not set</span>;

  return (
    <AppShell title="Invoice Settings" icon={<FileText className="h-6 w-6" />} subtitle="Axiora's details on every Cargora tax invoice raised from now on.">
      {loadError && <Alert>{loadError}</Alert>}
      {loading ? <p className="py-6 text-center text-sm text-slate-500">Loading…</p> : !loadError && (
        <form onSubmit={save} className="flex flex-col gap-5">
          <Tabs items={TABS} value={tab} onChange={setTab} />
          <div className="grid items-start gap-5 lg:grid-cols-5">
            <Card className="p-5 lg:col-span-3">
              {tab === "company" && (
                <div className="grid gap-4 md:grid-cols-2">
                  <div className="md:col-span-2">{text("seller_name", "Legal name", "AXIORA LABS AI (OPC) PRIVATE LIMITED")}</div>
                  <Field hint="The first two digits set the state.">
                    <Input label="GSTIN" maxLength={15} value={s.gstin ?? ""} onChange={(e) => patch({ gstin: e.target.value.toUpperCase() })} />
                  </Field>
                  <Select label="State" value={s.state_code ?? ""} onChange={(e) => {
                    const st = financeApi.GST_STATES.find(([c]) => c === e.target.value);
                    patch({ state_code: e.target.value, state_name: st ? st[1] : "" });
                  }}>
                    <option value="">Choose</option>
                    {financeApi.GST_STATES.map(([c, n]) => <option key={c} value={c}>{n} ({c})</option>)}
                  </Select>
                  <div className="md:col-span-2">
                    <Textarea label="Address" rows={3} value={s.address ?? ""} placeholder={"Street, area\nCity - PIN"} onChange={(e) => patch({ address: e.target.value })} />
                  </div>
                  {text("country", "Country")}
                  {text("phone", "Phone")}
                  <div className="md:col-span-2">{text("email", "Email")}</div>
                </div>
              )}
              {tab === "invoice" && (
                <div className="grid gap-4 md:grid-cols-2">
                  <Field hint="Numbers start again each financial year.">{text("number_prefix", "Number prefix")}</Field>
                  {text("terms", "Terms", "Due on Receipt")}
                  <Select label="Due date" value={s.due_rule ?? "next_month_first"} onChange={(e) => patch({ due_rule: e.target.value as Settings["due_rule"] })}>
                    <option value="next_month_first">1st of next month</option>
                    <option value="days">Days after the invoice date</option>
                  </Select>
                  {s.due_rule === "days"
                    ? <Input label="Days" type="number" min={0} max={365} value={s.due_days ?? 0} onChange={(e) => patch({ due_days: Number(e.target.value) || 0 })} />
                    : <span className="hidden md:block" />}
                  {text("sac_platform", "SAC: platform fee", "998315")}
                  {text("sac_usage", "SAC: document processing", "998313")}
                </div>
              )}
              {tab === "bank" && (
                <div className="flex flex-col gap-4">
                  <Textarea label="Bank details" rows={4} value={s.bank_details ?? ""} placeholder="Bank, A/c no, IFSC" hint="At the bottom of the invoice (optional)."
                    onChange={(e) => patch({ bank_details: e.target.value })} />
                  <Textarea label="Notes" rows={4} value={s.notes ?? ""} onChange={(e) => patch({ notes: e.target.value })} />
                </div>
              )}
              {tab === "email" && (
                <div className="grid gap-4 md:grid-cols-2">
                  {text("email_from_name", "Sender name", "Axiora Labs")}
                  <Field hint="The billing mailbox set up on the server.">{text("email_from", "Sender email")}</Field>
                  <div className="md:col-span-2">
                    <Field hint="Several: separate with a comma.">{text("email_cc", "CC on every invoice email")}</Field>
                  </div>
                  <fieldset className="flex flex-col gap-3 rounded-xl border border-slate-200 p-4 md:col-span-2">
                    <legend className="px-1 text-sm font-medium text-ink">Sent by itself</legend>
                    {([["auto_invoice_email", "Monthly invoice", "Raised and emailed on the 1st, soon after 12:30 AM. In January the email goes on the 2nd, not on New Year's Day (2 January 2027: soon after 5:30 AM)."],
                       ["auto_receipt_email", "Payment receipt", "Emailed 2 minutes after an invoice is marked paid or paid online."]] as const).map(([k, l, h]) => (
                      <label key={k} className="flex items-start gap-3 text-sm">
                        <input type="checkbox" className="mt-0.5 h-4 w-4 accent-brand-600" checked={!!s[k]} disabled={!s.mail_ready && !s[k]}
                          onChange={(e) => patch({ [k]: e.target.checked })} />
                        <span><span className="font-medium text-ink">{l}</span><span className="block text-xs text-slate-500">{h}</span></span>
                      </label>
                    ))}
                    <p className="text-xs text-slate-500">{s.mail_ready
                      ? "Only for invoices and payments after you switch it on. They go to the customer's To and CC, and the CC above."
                      : "Not possible here: no billing mailbox is set up on this server."}</p>
                  </fieldset>
                  <p className="text-xs text-slate-500 md:col-span-2">Each customer's own To and CC are on Customers, under the customer's billing details.</p>
                </div>
              )}
            </Card>
            <Card className="p-5 text-sm text-slate-700 lg:col-span-2">
              <p className="mb-3 text-xs font-semibold uppercase tracking-wide text-slate-500">On the invoice</p>
              <div className={part("company")}>
                <p className="font-semibold text-ink">{s.seller_name || none}</p>
                <p className="whitespace-pre-line">{s.address}</p>
                <p>{[s.state_name, s.country].filter(Boolean).join(", ")}</p>
                <p>GSTIN {s.gstin || none}</p>
                <p className="break-words text-slate-500">{[s.email, s.phone].filter(Boolean).join(" · ")}</p>
              </div>
              <dl className={`mt-2 grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 ${part("invoice")}`}>
                <dt className="text-slate-500">Number</dt><dd className="text-right">starts with {s.number_prefix || none}</dd>
                <dt className="text-slate-500">Terms</dt><dd className="text-right">{s.terms || none}</dd>
                <dt className="text-slate-500">Due</dt><dd className="text-right">{due}</dd>
              </dl>
              <div className={`mt-2 ${part("bank")}`}>
                <p className="text-slate-500">Bank</p><p className="whitespace-pre-line break-words">{s.bank_details || none}</p>
                {s.notes && <><p className="mt-2 text-slate-500">Notes</p><p className="whitespace-pre-line break-words">{s.notes}</p></>}
              </div>
              <div className={`mt-2 ${part("email")}`}>
                <p className="text-slate-500">Emailed from</p><p className="break-words">{s.email_from || none}{s.email_from_name && ` (${s.email_from_name})`}</p>
                <p className="mt-1 text-xs text-slate-500">By itself: {[s.auto_invoice_email && "invoice", s.auto_receipt_email && "receipt"].filter(Boolean).join(" and ") || "nothing"}</p>
              </div>
            </Card>
          </div>
          <SaveBar submit dirty={dirty} saving={saving} saved={saved} error={error} onReset={() => { setS(kept); setError(null); }} />
        </form>
      )}
    </AppShell>
  );
}
