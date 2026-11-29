import { AppShell } from "../../components/AppShell";
import { TenantPricingForm } from "../../components/TenantPricingForm";

/** SaaS Finance > Pricing & Plans: each customer's pricing - platform fee, page rates,
 *  TrackContainer.in plan, GST, billing start date. Finance edits it here (2026-11-29; it was
 *  read-only here and edited under Super Admin > Platform Settings > Pricing). */
export function SaasFinancePricingPlansPage() {
  return (
    <AppShell title="Pricing & Plans" subtitle="What each customer is charged - platform fee, page rates, TrackContainer.in plan and GST.">
      <div className="max-w-5xl">
        <TenantPricingForm />
      </div>
    </AppShell>
  );
}
