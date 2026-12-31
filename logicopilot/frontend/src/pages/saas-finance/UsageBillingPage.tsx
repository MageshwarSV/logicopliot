import { useEffect, useState, type ReactNode } from "react";
import axios from "axios";
import { ChevronLeft, ChevronRight, FileText, IndianRupee, Layers, Receipt } from "lucide-react";
import { AppShell } from "../../components/AppShell";
import { Card, StatCard } from "../../components/ui/Card";
import { Button } from "../../components/ui/Button";
import { Alert } from "../../components/ui/Alert";
import { FilterSelect } from "../../components/ui/FilterBar";
import { SectionHeading } from "../../components/ui/SectionHeading";
import { Tabs } from "../../components/ui/Tabs";
import * as tenantsApi from "../../api/tenants";
import type { BillingUsage } from "../../api/tenants";
import type { Tenant } from "../../types/tenant";
import { currentMonthStr, formatInr, monthLabel, shiftMonth } from "./financeFormat";
import { platformFeeNote } from "../../utils/platformPlan";

/** Platform-wide "Usage & Billing": a customer and that customer's own figures, from the EXISTING
 *  getBillingUsage (tenants.ts). Deliberately a SEPARATE page from BillingUsagePage.tsx, the
 *  customer's own page. 31 Dec 2026 (Senthil): everything on one screen - the bill beside the
 *  pages - and no list of jobs. */
const fmtDay = (iso: string) =>
  iso ? new Date(`${iso}T00:00:00`).toLocaleDateString("en-IN", { day: "numeric", month: "short" }) : "";
const n = (v: number) => v.toLocaleString("en-IN");

const Line = ({ label, note, value, kind = "item" }: { label: ReactNode; note?: string | null; value: ReactNode; kind?: "item" | "sum" | "total" }) => (
  <div className={`flex items-baseline justify-between gap-4 py-1.5 ${kind === "item" ? "" : "border-t border-slate-200"} ${kind === "total" ? "text-base font-semibold" : ""}`}>
    <dt className={kind === "total" ? "text-ink" : "text-slate-600"}>{label}{note && <span className="ml-1.5 text-xs text-slate-500">{note}</span>}</dt>
    <dd className="shrink-0 font-medium tabular-nums text-ink">{value}</dd>
  </div>
);

export function SaasFinanceUsageBillingPage() {
  const [tenants, setTenants] = useState<Tenant[]>([]);
  const [tenantId, setTenantId] = useState<string | null>(null);
  const [month, setMonth] = useState(currentMonthStr());
  // Today / This week / a month - Today and This week are usage only (a bill is per month).
  const [period, setPeriod] = useState<"today" | "week" | "month">("month");
  const isRange = period !== "month";
  const [usage, setUsage] = useState<BillingUsage | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    tenantsApi.listTenants().then((ts) => {
      setTenants(ts);
      // 4S Logistics first by default; any other customer is one pick away.
      const fourS = ts.find((t) => /^\s*4\s*s\b/i.test(t.name) || /4s\s*logist/i.test(t.name));
      setTenantId((prev) => prev ?? fourS?.id ?? ts[0]?.id ?? null);
      if (!ts.length) setLoading(false);
    }).catch(() => { setError("Could not load the customers."); setLoading(false); });
  }, []);

  useEffect(() => {
    if (!tenantId) return;
    let alive = true;
    setLoading(true); setError(null);
    tenantsApi.getBillingUsage(tenantId, month === currentMonthStr() ? undefined : month, isRange ? (period as "today" | "week") : undefined)
      .then((u) => { if (alive) setUsage(u); })
      .catch((err) => {
        if (!alive) return;
        setUsage(null);
        const said = axios.isAxiosError(err) ? err.response?.data?.detail : null;
        setError(typeof said === "string" ? said : "Could not load billing.");
      })
      .finally(() => { if (alive) setLoading(false); });
    return () => { alive = false; };
  }, [tenantId, month, period, isRange]);

  const live = !isRange && month === currentMonthStr();
  const types = [...(usage?.by_shipment_type ?? [])].sort((a, b) => b.pages - a.pages);
  const most = Math.max(1, ...types.map((t) => t.pages));
  return (
    <AppShell title="Usage & Billing" icon={<Receipt className="h-6 w-6" />} subtitle="A customer's pages and bill, month by month.">
      <div className="flex flex-col gap-4">
        <Card className="flex flex-wrap items-center gap-x-5 gap-y-3 px-5 py-3">
          <div className="w-full sm:w-72">
            <FilterSelect aria-label="Customer" value={tenantId ?? ""} onChange={(e) => setTenantId(e.target.value || null)}>
              {tenants.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
            </FilterSelect>
          </div>
          <Tabs value={period} items={[{ key: "today", label: "Today" }, { key: "week", label: "This week" }, { key: "month", label: "Month" }]}
            onChange={(k) => { setPeriod(k as typeof period); if (k !== "month") setMonth(currentMonthStr()); }} />
          <div className="ml-auto flex items-center gap-1">
            {isRange ? (
              <p className="text-sm font-semibold text-ink">{usage?.range_from && !loading
                ? usage.range_from === usage.range_to ? fmtDay(usage.range_from) : `${fmtDay(usage.range_from)} – ${fmtDay(usage.range_to ?? "")}` : ""}</p>
            ) : (
              <>
                <Button variant="ghost" size="sm" aria-label="Month before" onClick={() => setMonth((m) => shiftMonth(m, -1))}><ChevronLeft className="h-4 w-4" /></Button>
                <p className="min-w-36 text-center text-sm font-semibold text-ink">{monthLabel(month)}</p>
                <Button variant="ghost" size="sm" aria-label="Month after" disabled={month === currentMonthStr()} onClick={() => setMonth((m) => shiftMonth(m, 1))}><ChevronRight className="h-4 w-4" /></Button>
              </>
            )}
          </div>
        </Card>

        {error && <Alert>{error}</Alert>}
        {loading && <p className="py-10 text-center text-sm text-slate-500">Loading…</p>}
        {!loading && usage && (
          <>
            <div className={`grid grid-cols-1 gap-4 min-[480px]:grid-cols-2 ${isRange ? "" : "lg:grid-cols-4"}`}>
              {!isRange && <StatCard tinted tone="brand" icon={<IndianRupee className="h-5 w-5" />} label={live ? "Bill so far (with GST)" : "Bill (with GST)"} value={formatInr(usage.total_amount)} />}
              {!isRange && <StatCard tinted tone="violet" icon={<Receipt className="h-5 w-5" />} label="Usage charges" value={formatInr(usage.usage_charges)} valueCaption="before GST" />}
              <StatCard tinted tone="cyan" icon={<Layers className="h-5 w-5" />} label="Pages" value={n(usage.total_pages)} />
              <StatCard tinted tone="emerald" icon={<FileText className="h-5 w-5" />} label="Jobs" value={n(usage.total_jobs)} />
            </div>
            <div className={`grid items-start gap-4 ${isRange ? "" : "lg:grid-cols-2"}`}>
              {!isRange && (
                <Card className="px-5 py-4">
                  <SectionHeading icon={<Receipt className="h-5 w-5" />} title={live ? "Bill so far" : "Bill"} />
                  <dl className="text-sm">
                    <Line label="Platform fee" note={platformFeeNote(usage)} value={formatInr(usage.platform_fee)} />
                    <Line label={usage.tier2_pages > 0 ? "Pages up to the limit" : "Pages"} note={`${n(usage.tier1_pages)} × ₹${usage.tier1_rate}`} value={formatInr(usage.tier1_amount)} />
                    {usage.tier2_pages > 0 && <Line label="Pages above the limit" note={`${n(usage.tier2_pages)} × ₹${usage.tier2_rate}`} value={formatInr(usage.tier2_amount)} />}
                    {(usage.ooc_copies ?? 0) > 0 && <Line label="OOC / LEO copies" note={`${usage.ooc_copies} × ₹${usage.ooc_rate}`} value={formatInr(usage.ooc_amount ?? 0)} />}
                    {(usage.exbond_entries ?? 0) > 0 && <Line label="Ex-Bond entries" note={`${usage.exbond_entries} × ₹${usage.exbond_rate}`} value={formatInr(usage.exbond_amount ?? 0)} />}
                    {(usage.bond_pages ?? 0) > 0 && <Line label="Bond Documents pages" note={`${usage.bond_pages} × ₹${usage.bond_page_rate}`} value={formatInr(usage.bond_amount ?? 0)} />}
                    <Line kind="sum" label="Before GST" value={formatInr(usage.subtotal)} />
                    <Line label={`GST ${usage.gst_percent}%`} value={formatInr(usage.gst_amount)} />
                    <Line kind="total" label="Total" value={formatInr(usage.total_amount)} />
                  </dl>
                </Card>
              )}
              <Card className="px-5 py-4">
                <SectionHeading icon={<Layers className="h-5 w-5" />} title="Pages" />
                {types.length === 0 ? <p className="py-4 text-sm text-slate-500">No pages in this period.</p> : (
                  <ul className="flex flex-col gap-2.5 text-sm">
                    {types.map((t) => (
                      <li key={t.shipment_type}>
                        <div className="flex justify-between gap-4"><span className="text-slate-700">{t.shipment_type}</span>
                          <span className="tabular-nums text-slate-500"><b className="font-medium text-ink">{n(t.pages)}</b> pages · {n(t.jobs)} jobs</span></div>
                        <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-slate-100"><div className="h-full rounded-full bg-brand-500" style={{ width: `${(t.pages * 100) / most}%` }} /></div>
                      </li>
                    ))}
                  </ul>
                )}
                {usage.pages_original !== null && (
                  <dl className="mt-3 grid grid-cols-3 gap-3 border-t border-slate-200 pt-3 text-sm">
                    <div><dt className="text-xs text-slate-500">First reading</dt><dd className="font-medium tabular-nums text-ink">{n(usage.pages_original)}</dd></div>
                    <div><dt className="text-xs text-slate-500">Read again</dt><dd className="font-medium tabular-nums text-ink">{n(usage.pages_rerun ?? 0)}</dd></div>
                    <div><dt className="text-xs text-slate-500">Of deleted jobs</dt><dd className="font-medium tabular-nums text-ink">{n(usage.deleted_pages ?? 0)}</dd></div>
                  </dl>
                )}
              </Card>
            </div>
            <p className="text-xs text-slate-500">{isRange ? "A bill is worked out for a whole month: choose Month to see it." : "Pages of deleted jobs are billed too."}</p>
          </>
        )}
      </div>
    </AppShell>
  );
}
