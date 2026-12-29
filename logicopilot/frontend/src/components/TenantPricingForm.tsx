import { useEffect, useState } from "react";
import axios from "axios";
import { Button } from "./ui/Button";
import { FilterSelect } from "./ui/FilterBar";
import { Input } from "./ui/Input";
import * as tenantsApi from "../api/tenants";
import type { Tenant } from "../types/tenant";

/** Customer pricing - CARGORA's platform plan (Monthly / Quarterly / Semi-Annually / Annually),
 *  platform fee and page rates, the TrackContainer.in plan, GST and
 *  the billing start date, per customer. Edited by SaaS Finance (Pricing & Plans); moved out of
 *  Super Admin > Platform Settings on 2026-11-29. Same fields and API as before. */
const standardPrice = (c: tenantsApi.TenantBillingConfig) =>
  c.platform_plans?.find((p) => p.key === c.platform_plan)?.monthly_price ?? 0;
const standardLabel = (c: tenantsApi.TenantBillingConfig) =>
  c.platform_plans?.find((p) => p.key === c.platform_plan)?.label ?? "Monthly";

export function TenantPricingForm() {
  const [tenants, setTenants] = useState<Tenant[]>([]);
  const [billingTenantId, setBillingTenantId] = useState("");
  const [billingDraft, setBillingDraft] = useState<tenantsApi.TenantBillingConfig | null>(null);
  const [loadingBilling, setLoadingBilling] = useState(false);
  const [busyBilling, setBusyBilling] = useState(false);
  const [billingError, setBillingError] = useState<string | null>(null);
  const [billingSaved, setBillingSaved] = useState(false);

  useEffect(() => {
    tenantsApi.listTenants().then((ts) => {
      setTenants(ts);
      setBillingTenantId((cur) => cur || ts[0]?.id || "");
    }).catch(() => setBillingError("Could not load the customers."));
  }, []);

  useEffect(() => {
    if (!billingTenantId) {
      setBillingDraft(null);
      return;
    }
    let cancelled = false;
    setLoadingBilling(true);
    setBillingError(null);
    setBillingSaved(false);
    tenantsApi
      .getTenantBillingConfig(billingTenantId)
      .then((config) => {
        if (!cancelled) setBillingDraft(config);
      })
      .catch(() => {
        if (!cancelled) setBillingError("Could not load this tenant's pricing.");
      })
      .finally(() => {
        if (!cancelled) setLoadingBilling(false);
      });
    return () => {
      cancelled = true;
    };
  }, [billingTenantId]);

  function patchBillingDraft(patch: Partial<tenantsApi.TenantBillingConfig>) {
    setBillingDraft((prev) => (prev ? { ...prev, ...patch } : prev));
  }

  async function saveBillingConfig() {
    if (!billingTenantId || !billingDraft) return;
    setBusyBilling(true);
    setBillingError(null);
    setBillingSaved(false);
    try {
      const result = await tenantsApi.updateTenantBillingConfig(billingTenantId, billingDraft);
      setBillingDraft(result);
      setBillingSaved(true);
    } catch (err) {
      setBillingError(
        axios.isAxiosError(err) ? err.response?.data?.detail ?? "Could not save this tenant's pricing." : "Could not save this tenant's pricing.",
      );
    } finally {
      setBusyBilling(false);
    }
  }

  return (
    <div className="rounded-2xl border border-slate-200 bg-white shadow-sm dark:border-slate-800 dark:bg-slate-900">
        <div className="px-5 py-5">
          <h3 className="text-sm font-semibold text-slate-900 dark:text-slate-50">Tenant pricing</h3>
          <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
            The customer's platform plan, page rates and GST - every monthly invoice is worked out
            from these. Changes apply to invoices raised from now on; an invoice already raised
            is never changed.
          </p>
          <div className="mt-3 sm:max-w-xs">
            <label className="mb-1 block text-xs font-medium text-slate-700 dark:text-slate-300">Tenant</label>
            <select
              className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-brand-500 focus:outline-none focus:ring-1 focus:ring-brand-500 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
              value={billingTenantId}
              onChange={(e) => setBillingTenantId(e.target.value)}
            >
              <option value="">Choose a tenant…</option>
              {tenants.map((t) => (
                <option key={t.id} value={t.id}>{t.name}</option>
              ))}
            </select>
          </div>

          {loadingBilling && <p className="mt-3 text-xs text-slate-400">Loading…</p>}

          {billingDraft && !loadingBilling && (
            <div className="mt-4 flex flex-col gap-5">
              <div>
                <p className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
                  Platform plan
                </p>
                <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
                  {(billingDraft.platform_plans ?? []).map((p) => {
                    const on = billingDraft.platform_plan === p.key;
                    return (
                      <button
                        key={p.key}
                        type="button"
                        onClick={() => patchBillingDraft({ platform_plan: p.key, cargora_monthly_fee: p.monthly_price })}
                        className={`rounded-xl border p-3 text-left transition ${on
                          ? "border-brand-500 bg-brand-50 ring-1 ring-brand-500 dark:bg-brand-500/10"
                          : "border-slate-200 hover:border-brand-300 dark:border-slate-700"}`}
                      >
                        <div className="flex items-center justify-between">
                          <span className="text-sm font-semibold text-slate-900 dark:text-slate-100">{p.label}</span>
                          {p.discount_percent > 0 && (
                            <span className="rounded-full bg-emerald-50 px-2 py-0.5 text-[11px] font-semibold text-emerald-700 dark:bg-emerald-500/15 dark:text-emerald-300">
                              −{p.discount_percent}%
                            </span>
                          )}
                        </div>
                        <div className="mt-1 text-lg font-bold tabular-nums text-slate-900 dark:text-slate-50">₹{p.monthly_price.toLocaleString("en-IN")}<span className="text-xs font-normal text-slate-500"> /month</span></div>
                        <div className="text-xs text-slate-500 dark:text-slate-400">
                          {p.months === 1 ? "Billed every month" : `₹${p.billed_amount.toLocaleString("en-IN")} every ${p.months} months`}
                        </div>
                      </button>
                    );
                  })}
                </div>
                <p className="mt-2 text-xs text-slate-500 dark:text-slate-400">
                  Picking a plan fills its standard price. Change the price per month below for a negotiated deal, and set
                  Special price until if it is for a limited time. A plan longer than a month is billed in one go on the first month's
                  invoice; the other months show as covered.
                </p>
                <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2">
                  <div>
                    <Input
                      label="Special price until (optional)"
                      type="date"
                      value={billingDraft.special_price_until ?? ""}
                      onChange={(e) => patchBillingDraft({ special_price_until: e.target.value || "" })}
                    />
                    <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                      {billingDraft.special_price_until
                        ? `₹${billingDraft.cargora_monthly_fee.toLocaleString("en-IN")}/month up to ${new Date(`${billingDraft.special_price_until}T00:00:00`).toLocaleDateString("en-IN", { month: "short", year: "numeric" })}, then the ${standardLabel(billingDraft)} standard price of ₹${standardPrice(billingDraft).toLocaleString("en-IN")}/month.`
                        : "Leave empty to keep the price per month until it is changed."}
                    </p>
                  </div>
                  <div>
                    <Input
                      label="Plan starts"
                      type="date"
                      value={billingDraft.plan_start_date ?? ""}
                      onChange={(e) => patchBillingDraft({ plan_start_date: e.target.value || "" })}
                    />
                    <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                      Set to this month when the plan is changed. A longer plan's billing periods count from here (or go-live, if later).
                    </p>
                  </div>
                </div>
              </div>

              <div>
                <p className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
                  CARGORA
                </p>
                <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                  <Input
                    label="Price per month (₹ + GST)"
                    type="number"
                    min={0}
                    value={billingDraft.cargora_monthly_fee}
                    onChange={(e) => patchBillingDraft({ cargora_monthly_fee: Number(e.target.value) })}
                  />
                  <Input
                    label="Rate up to limit (₹/page + GST)"
                    type="number"
                    min={0}
                    step="0.01"
                    value={billingDraft.cargora_tier1_rate_per_page}
                    onChange={(e) => patchBillingDraft({ cargora_tier1_rate_per_page: Number(e.target.value) })}
                  />
                  <Input
                    label="Page limit"
                    type="number"
                    min={0}
                    value={billingDraft.cargora_tier1_page_limit}
                    onChange={(e) => patchBillingDraft({ cargora_tier1_page_limit: Number(e.target.value) })}
                  />
                  <Input
                    label="Rate above limit (₹/page + GST)"
                    type="number"
                    min={0}
                    step="0.01"
                    value={billingDraft.cargora_tier2_rate_per_page}
                    onChange={(e) => patchBillingDraft({ cargora_tier2_rate_per_page: Number(e.target.value) })}
                  />
                  <Input
                    label="OOC / LEO copy forwarding (₹/copy sent + GST, 0 = free)"
                    type="number"
                    min={0}
                    step="0.01"
                    value={billingDraft.ooc_copy_rate ?? 1}
                    onChange={(e) => patchBillingDraft({ ooc_copy_rate: Number(e.target.value) })}
                  />
                </div>
              </div>

              <div>
                <p className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500">
                  Add-ons – Ex-Bond and Bond Documents
                </p>
                <div className="grid gap-3 sm:grid-cols-2">
                  <label className="block text-xs font-medium text-slate-700">
                    <span className="mb-1 block">Billing</span>
                    <FilterSelect
                      value={billingDraft.addon_billing ?? "off"}
                      onChange={(e) => patchBillingDraft({ addon_billing: e.target.value as "off" | "usage" })}
                    >
                      <option value="off">Off – not billed</option>
                      <option value="usage">Usage based</option>
                    </FilterSelect>
                  </label>
                  <Input
                    label="Billed from (start date)"
                    type="date"
                    value={billingDraft.addon_start_date ?? ""}
                    onChange={(e) => patchBillingDraft({ addon_start_date: e.target.value || null })}
                  />
                  <Input
                    label="Ex-Bond (₹/ERP entry made + GST, 0 = free)"
                    type="number"
                    min={0}
                    step="0.01"
                    value={billingDraft.exbond_entry_rate ?? 10}
                    onChange={(e) => patchBillingDraft({ exbond_entry_rate: Number(e.target.value) })}
                  />
                  <Input
                    label="Bond Documents (₹/page + GST, 3 pages a job, 0 = free)"
                    type="number"
                    min={0}
                    step="0.01"
                    value={billingDraft.bond_page_rate ?? 2.5}
                    onChange={(e) => patchBillingDraft({ bond_page_rate: Number(e.target.value) })}
                  />
                </div>
                <p className="mt-2 text-xs text-slate-500">
                  Ex-Bond: each BOE the robot enters in the ERP with a job number back (failed, skipped and dry runs are free).
                  Bond Documents: once per job, the first time its bond pack is saved or printed. Every use is recorded
                  either way; it is billed only on Usage based, from the start date (and never before go-live).
                </p>
              </div>

              <div>
                <p className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
                  TrackContainer.in
                </p>
                <div className="mb-3 sm:max-w-xs">
                  <label className="mb-1 block text-xs font-medium text-slate-700 dark:text-slate-300">
                    Plan
                  </label>
                  <select
                    className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-brand-500 focus:outline-none focus:ring-1 focus:ring-brand-500 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
                    value={billingDraft.trackcontainer_plan ?? ""}
                    onChange={(e) =>
                      patchBillingDraft({
                        trackcontainer_plan: (e.target.value || null) as tenantsApi.TenantBillingConfig["trackcontainer_plan"],
                      })
                    }
                  >
                    <option value="">Not subscribed</option>
                    <option value="starter">Starter</option>
                    <option value="professional">Professional</option>
                  </select>
                </div>
                <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                  <Input
                    label="Starter price (₹ + GST)"
                    type="number"
                    min={0}
                    value={billingDraft.trackcontainer_starter_price}
                    onChange={(e) => patchBillingDraft({ trackcontainer_starter_price: Number(e.target.value) })}
                  />
                  <Input
                    label="Starter container limit"
                    type="number"
                    min={0}
                    value={billingDraft.trackcontainer_starter_container_limit}
                    onChange={(e) =>
                      patchBillingDraft({ trackcontainer_starter_container_limit: Number(e.target.value) })
                    }
                  />
                  <Input
                    label="Professional price (₹ + GST)"
                    type="number"
                    min={0}
                    value={billingDraft.trackcontainer_professional_price}
                    onChange={(e) =>
                      patchBillingDraft({ trackcontainer_professional_price: Number(e.target.value) })
                    }
                  />
                  <Input
                    label="Professional container limit"
                    type="number"
                    min={0}
                    value={billingDraft.trackcontainer_professional_container_limit}
                    onChange={(e) =>
                      patchBillingDraft({ trackcontainer_professional_container_limit: Number(e.target.value) })
                    }
                  />
                </div>
              </div>

              <div>
                <p className="text-xs font-medium uppercase tracking-wide text-slate-500 dark:text-slate-400">
                  Invoicing
                </p>
                <div className="mt-2 max-w-xs">
                  <Input
                    label="GST (%)"
                    type="number"
                    min={0}
                    step="0.01"
                    value={billingDraft.gst_percent}
                    onChange={(e) => patchBillingDraft({ gst_percent: Number(e.target.value) })}
                  />
                  <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                    Applied to this tenant's own CARGORA bill (platform fee + usage charges).
                  </p>
                </div>
                <div className="mt-4 max-w-xs">
                  <Input
                    label="Billing start date (go-live)"
                    type="date"
                    value={billingDraft.billing_start_date ?? ""}
                    onChange={(e) => patchBillingDraft({ billing_start_date: e.target.value || null })}
                  />
                  <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                    Billing starts on this date - nothing is billed and no invoice is raised before
                    it. Leave blank until the customer's work actually starts. A start partway
                    through a month pro-rates that month's platform fee; every month after bills in full.
                  </p>
                  {!billingDraft.billing_start_date && (
                    <p className="mt-1 text-xs font-medium text-amber-700 dark:text-amber-300">
                      Not billing yet - no go-live date set.
                    </p>
                  )}
                </div>
              </div>

              <div>
                <Button size="sm" onClick={saveBillingConfig} disabled={busyBilling}>
                  {busyBilling ? "Saving…" : "Save"}
                </Button>
              </div>
              {billingSaved && (
                <p className="rounded-lg bg-emerald-50 px-3 py-2 text-xs text-emerald-800 dark:bg-emerald-500/10 dark:text-emerald-300">
                  Saved.
                </p>
              )}
              {billingError && (
                <p className="rounded-lg bg-rose-50 px-3 py-2 text-xs text-rose-700 dark:bg-rose-500/10 dark:text-rose-300">
                  {billingError}
                </p>
              )}
            </div>
          )}
        </div>

    </div>
  );
}
