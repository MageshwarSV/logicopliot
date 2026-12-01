/** How the platform fee line reads on the billing screens - the plan and the months a fee
 *  covers (backend app/core/billing.py _platform_fee). */
import type { PlatformPlanKey } from "../api/tenants";

export const PLAN_LABEL: Record<PlatformPlanKey, string> = {
  monthly: "Monthly", quarterly: "Quarterly", semi_annual: "Semi-Annually", annual: "Annually",
};

const monthName = (iso: string) =>
  new Date(`${iso.slice(0, 7)}-01T00:00:00`).toLocaleDateString("en-IN", { month: "short", year: "numeric" });

export function platformFeeNote(u: {
  platform_fee: number; platform_fee_billed_days: number; platform_fee_month_days: number;
  platform_plan?: PlatformPlanKey | null; platform_cycle_start?: string | null; platform_cycle_end?: string | null;
  billing_started?: boolean;
}): string | null {
  if (u.billing_started === false) return "billing not started yet (before go-live)";
  if (u.platform_plan && u.platform_plan !== "monthly" && u.platform_cycle_start && u.platform_cycle_end) {
    const span = `${monthName(u.platform_cycle_start)} – ${monthName(u.platform_cycle_end)}`;
    return u.platform_fee ? `${PLAN_LABEL[u.platform_plan]} plan, ${span}` : `covered by the ${PLAN_LABEL[u.platform_plan]} plan, ${span}`;
  }
  if (u.platform_fee_billed_days < u.platform_fee_month_days) {
    return `pro-rated: ${u.platform_fee_billed_days} of ${u.platform_fee_month_days} days`;
  }
  return null;
}
