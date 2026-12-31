import { useEffect, useState, type ReactNode } from "react";
import axios from "axios";
import { Boxes, CalendarCheck, FileText, IndianRupee, Ship } from "lucide-react";
import { Alert } from "./ui/Alert";
import { Card } from "./ui/Card";
import { Input, Select } from "./ui/Input";
import { SaveBar } from "./ui/SaveBar";
import { Pill } from "./ui/StatusBadge";
import { Tabs } from "./ui/Tabs";
import * as tenantsApi from "../api/tenants";
import type { Tenant } from "../types/tenant";

/** Customer pricing - CARGORA's platform plan (Monthly / Quarterly / Semi-Annually / Annually),
 *  platform fee and page rates, add-ons, the TrackContainer.in plan, GST and the billing start
 *  date, per customer. Edited by SaaS Finance (Pricing & Plans); moved out of Super Admin >
 *  Platform Settings on 2026-11-29. 31 Dec 2026: what the customer pays at a glance on top, then
 *  one group of fields per tab and one Save for all of them. Same fields and API as before. */
type Config = tenantsApi.TenantBillingConfig;
const inr = (n: number) => `₹${n.toLocaleString("en-IN", { maximumFractionDigits: 2 })}`;
const planOf = (c: Config) => c.platform_plans?.find((p) => p.key === c.platform_plan);
const longDay = (iso: string) => new Date(`${iso}T00:00:00`).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });
const TABS = [
  { key: "plan", label: "Plan & price", icon: <IndianRupee className="h-4 w-4" /> },
  { key: "pages", label: "Page rates", icon: <FileText className="h-4 w-4" /> },
  { key: "addons", label: "Add-ons", icon: <Boxes className="h-4 w-4" /> },
  { key: "tracking", label: "TrackContainer.in", icon: <Ship className="h-4 w-4" /> },
  { key: "billing", label: "GST & start date", icon: <CalendarCheck className="h-4 w-4" /> },
];

const Field = ({ hint, children }: { hint?: ReactNode; children: ReactNode }) => (
  <div>{children}{hint && <p className="mt-1.5 text-xs text-slate-500">{hint}</p>}</div>
);
const Fact = ({ label, value, note }: { label: string; value: ReactNode; note?: ReactNode }) => (
  <div className="min-w-0"><p className="text-xs text-slate-500">{label}</p>
    <p className="mt-0.5 truncate font-semibold tabular-nums text-ink">{value}</p>{note && <p className="text-xs text-slate-500">{note}</p>}</div>
);

export function TenantPricingForm() {
  const [tenants, setTenants] = useState<Tenant[]>([]);
  const [tenantId, setTenantId] = useState("");
  const [draft, setDraft] = useState<Config | null>(null);
  const [kept, setKept] = useState<Config | null>(null);            // as it is on the server
  const [tab, setTab] = useState("plan");
  const [saving, setSaving] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const dirty = JSON.stringify(draft) !== JSON.stringify(kept);

  useEffect(() => {
    tenantsApi.listTenants().then((ts) => {
      setTenants(ts);
      setTenantId((cur) => cur || ts[0]?.id || "");
    }).catch(() => setLoadError("Could not load the customers."));
  }, []);

  useEffect(() => {
    setDraft(null); setKept(null); setSaved(false); setSaveError(null);
    if (!tenantId) return;
    let alive = true;
    setLoadError(null);
    tenantsApi.getTenantBillingConfig(tenantId)
      .then((c) => { if (alive) { setDraft(c); setKept(c); } })
      .catch(() => { if (alive) setLoadError("Could not load this customer's pricing."); });
    return () => { alive = false; };
  }, [tenantId]);

  const patch = (p: Partial<Config>) => { setDraft((d) => (d ? { ...d, ...p } : d)); setSaved(false); setSaveError(null); };
  const num = (key: keyof Config, value: number, label: string, step?: string) => (
    <Input label={label} type="number" min={0} step={step} value={value} onChange={(e) => patch({ [key]: Number(e.target.value) })} />
  );

  async function save() {
    if (!tenantId || !draft) return;
    setSaving(true); setSaveError(null);
    try {
      const c = await tenantsApi.updateTenantBillingConfig(tenantId, draft);
      setDraft(c); setKept(c); setSaved(true);
    } catch (err) {
      const said = axios.isAxiosError(err) ? err.response?.data?.detail : null;
      setSaveError(typeof said === "string" ? said : "Could not save this customer's pricing.");
    } finally {
      setSaving(false);
    }
  }

  const plan = draft ? planOf(draft) : undefined;
  return (
    <div className="flex flex-col gap-5">
      {loadError && <Alert>{loadError}</Alert>}
      <Card className="px-5 py-4">
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div className="w-full sm:w-80">
            <Select label="Customer" value={tenantId} disabled={saving} onChange={(e) => {
              if (dirty && !window.confirm("Leave this customer without saving the changes?")) return;
              setTenantId(e.target.value);
            }}>
              <option value="">Choose a customer</option>
              {tenants.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
            </Select>
          </div>
          {draft && (draft.billing_start_date
            ? <Pill tone="emerald">Billing from {longDay(draft.billing_start_date)}</Pill>
            : <Pill tone="amber">Not billing yet: no start date</Pill>)}
        </div>
        {draft && (
          <div className="mt-4 grid grid-cols-2 gap-4 border-t border-slate-100 pt-4 lg:grid-cols-5">
            <Fact label="Platform fee" value={`${inr(draft.cargora_monthly_fee)} / month`} note={`${plan?.label ?? "Monthly"} plan`} />
            <Fact label="Page rate" value={`${inr(draft.cargora_tier1_rate_per_page)} / page`}
              note={`${inr(draft.cargora_tier2_rate_per_page)} above ${draft.cargora_tier1_page_limit.toLocaleString("en-IN")} pages`} />
            <Fact label="Add-ons" value={draft.addon_billing === "usage" ? "Billed by usage" : "Not billed"} />
            <Fact label="TrackContainer.in" value={draft.trackcontainer_plan === "starter" ? "Starter" : draft.trackcontainer_plan === "professional" ? "Professional" : "Not subscribed"} />
            <Fact label="GST" value={`${draft.gst_percent}%`} note="added on the invoice" />
          </div>
        )}
      </Card>

      {!draft && tenantId && !loadError && <p className="py-6 text-center text-sm text-slate-500">Loading…</p>}
      {draft && (
        <>
          <Tabs items={TABS} value={tab} onChange={setTab} />
          <Card className="p-5">
            {tab === "plan" && (
              <div className="flex flex-col gap-5">
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">
                  {(draft.platform_plans ?? []).map((p) => {
                    const on = draft.platform_plan === p.key;
                    return (
                      <button key={p.key} type="button" aria-pressed={on} onClick={() => patch({ platform_plan: p.key, cargora_monthly_fee: p.monthly_price })}
                        className={`rounded-xl border p-4 text-left transition ${on ? "border-brand-500 bg-brand-50 ring-1 ring-brand-500" : "border-slate-200 hover:border-brand-300"}`}>
                        <span className="flex items-center justify-between gap-2">
                          <span className="text-sm font-semibold text-ink">{p.label}</span>
                          {p.discount_percent > 0 && <Pill tone="emerald">−{p.discount_percent}%</Pill>}
                        </span>
                        <span className="mt-1 block text-lg font-bold tabular-nums text-ink">{inr(p.monthly_price)}<span className="text-xs font-normal text-slate-500"> / month</span></span>
                        <span className="block text-xs text-slate-500">{p.months === 1 ? "Billed every month" : `${inr(p.billed_amount)} every ${p.months} months`}</span>
                      </button>
                    );
                  })}
                </div>
                <div className="grid gap-4 md:grid-cols-3">
                  <Field hint="Before GST. Picking a plan fills its standard price; change it here for a special deal.">
                    {num("cargora_monthly_fee", draft.cargora_monthly_fee, "Price per month (₹)")}
                  </Field>
                  <Field hint={draft.special_price_until
                    ? `Then the ${plan?.label ?? "Monthly"} standard price, ${inr(plan?.monthly_price ?? 0)} a month.`
                    : "Optional. Empty: the price stays until it is changed."}>
                    <Input label="Special price until" type="date" value={draft.special_price_until ?? ""} onChange={(e) => patch({ special_price_until: e.target.value || "" })} />
                  </Field>
                  <Field hint="A longer plan is billed in one go, counted from this date (or from the billing start, if later).">
                    <Input label="Plan starts" type="date" value={draft.plan_start_date ?? ""} onChange={(e) => patch({ plan_start_date: e.target.value || "" })} />
                  </Field>
                </div>
              </div>
            )}
            {tab === "pages" && (
              <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
                <Field hint="Per page, up to the page limit.">{num("cargora_tier1_rate_per_page", draft.cargora_tier1_rate_per_page, "Rate up to the limit (₹)", "0.01")}</Field>
                <Field hint="Pages a month at the first rate.">{num("cargora_tier1_page_limit", draft.cargora_tier1_page_limit, "Page limit")}</Field>
                <Field hint="Per page, for the pages after the limit.">{num("cargora_tier2_rate_per_page", draft.cargora_tier2_rate_per_page, "Rate above the limit (₹)", "0.01")}</Field>
                <Field hint="Per OOC / LEO copy sent. 0 = free.">{num("ooc_copy_rate", draft.ooc_copy_rate ?? 1, "OOC / LEO copy (₹)", "0.01")}</Field>
              </div>
            )}
            {tab === "addons" && (
              <div className="flex flex-col gap-4">
                <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
                  <Select label="Billing" value={draft.addon_billing ?? "off"} onChange={(e) => patch({ addon_billing: e.target.value as "off" | "usage" })}>
                    <option value="off">Off: not billed</option><option value="usage">By usage</option>
                  </Select>
                  <Field hint="Never before the billing start date.">
                    <Input label="Billed from" type="date" value={draft.addon_start_date ?? ""} onChange={(e) => patch({ addon_start_date: e.target.value || null })} />
                  </Field>
                  <Field hint="Per ERP entry that got a job number. 0 = free.">{num("exbond_entry_rate", draft.exbond_entry_rate ?? 10, "Ex-Bond entry (₹)", "0.01")}</Field>
                  <Field hint="Per page, 3 pages a job, once per job. 0 = free.">{num("bond_page_rate", draft.bond_page_rate ?? 2.5, "Bond Documents page (₹)", "0.01")}</Field>
                </div>
                <p className="text-xs text-slate-500">Every use is recorded either way. Failed, skipped and dry-run Ex-Bond entries are free.</p>
              </div>
            )}
            {tab === "tracking" && (
              <div className="grid gap-4 md:grid-cols-2">
                <div className="md:col-span-2 md:w-1/2 md:pr-2">
                  <Select label="Plan" value={draft.trackcontainer_plan ?? ""} onChange={(e) => patch({ trackcontainer_plan: (e.target.value || null) as Config["trackcontainer_plan"] })}>
                    <option value="">Not subscribed</option><option value="starter">Starter</option><option value="professional">Professional</option>
                  </Select>
                </div>
                {([["Starter", "starter"], ["Professional", "professional"]] as const).map(([name, k]) => (
                  <div key={k} className={`rounded-xl border p-4 ${draft.trackcontainer_plan === k ? "border-brand-500 bg-brand-50/50" : "border-slate-200"}`}>
                    <p className="mb-3 text-sm font-semibold text-ink">{name}</p>
                    <div className="grid grid-cols-2 gap-3">
                      {num(`trackcontainer_${k}_price`, draft[`trackcontainer_${k}_price`], `${name} price (₹)`)}
                      {num(`trackcontainer_${k}_container_limit`, draft[`trackcontainer_${k}_container_limit`], `${name} containers`)}
                    </div>
                  </div>
                ))}
              </div>
            )}
            {tab === "billing" && (
              <div className="grid gap-4 md:grid-cols-2">
                <Field hint="Nothing is billed before this date. A start in the middle of a month bills only that month's remaining days. Leave it empty until the customer's work starts.">
                  <Input label="Billing start date (go-live)" type="date" value={draft.billing_start_date ?? ""} onChange={(e) => patch({ billing_start_date: e.target.value || null })} />
                </Field>
                <Field hint="On the customer's whole Cargora bill.">{num("gst_percent", draft.gst_percent, "GST (%)", "0.01")}</Field>
              </div>
            )}
          </Card>
          <SaveBar dirty={dirty} saving={saving} saved={saved} error={saveError} onSave={() => void save()}
            onReset={() => { setDraft(kept); setSaveError(null); }} />
          <p className="text-xs text-slate-500">Prices are before GST. Changes count for invoices raised from now on; an invoice already raised is never changed.</p>
        </>
      )}
    </div>
  );
}
