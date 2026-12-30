// Sales in the phone app (2026-12-21): the same /sales API and words as the website's Sales portal
// (frontend/src/pages/sales/crm.tsx). A sales login sees only these screens; the server checks the
// sales role and the person's level on every call.
import { Linking } from "react-native";

import type { Tone } from "./ui";

export const STAGES = ["new", "trying", "discussion", "demo_scheduled", "decision_pending", "on_hold", "implementation_pending", "won", "lost"] as const;
export type Stage = (typeof STAGES)[number];
export const OPEN_STAGES: Stage[] = ["new", "trying", "discussion", "demo_scheduled", "decision_pending", "on_hold", "implementation_pending"];
export const STAGE_LABEL: Record<Stage, string> = {
  new: "New", trying: "Trying", discussion: "Discussion", demo_scheduled: "Demo Scheduled", decision_pending: "Decision Pending",
  on_hold: "On Hold", implementation_pending: "Implementation Pending", won: "Won", lost: "Lost",
};
export const STAGE_TONE: Partial<Record<Stage, Tone>> = {
  trying: "amber", demo_scheduled: "blue", decision_pending: "amber", implementation_pending: "blue", won: "green", lost: "red",
};
export type Kind = "call" | "whatsapp" | "email" | "meeting";
export const KINDS: Kind[] = ["call", "whatsapp", "meeting", "email"];
export const KIND_LABEL: Record<string, string> = {
  call: "Call", whatsapp: "WhatsApp", email: "Email", meeting: "Meeting", note: "Note",
};
export const KIND_ICON = { call: "call", whatsapp: "logo-whatsapp", email: "mail", meeting: "people", note: "document-text" } as const;
/** Quick outcomes after a talk (the note says the rest). */
export const OUTCOMES = ["Interested", "Asked for a quote", "Call back later", "Not now", "Ringing – Not Picked"];

/** After a call (2026-12-22): what happened, and the next step - a lead always has one (the server checks). */
export type CallResult = "spoke" | "no_answer" | "busy" | "wrong_number" | "not_interested";
export const RESULTS: { key: CallResult; label: string; icon: string }[] = [
  { key: "spoke", label: "Spoke", icon: "chatbubbles" }, { key: "no_answer", label: "Ringing – Not Picked", icon: "call-outline" },
  { key: "busy", label: "Busy, call back", icon: "time-outline" }, { key: "wrong_number", label: "Wrong number", icon: "close-circle-outline" },
  { key: "not_interested", label: "Not interested", icon: "thumbs-down-outline" },
];
export type NextStep = "call" | "demo" | "meeting" | "send_details" | "proposal" | "wait";
export const NEXT_STEPS: NextStep[] = ["call", "demo", "meeting", "send_details", "proposal", "wait"];
export const STEP_LABEL: Record<NextStep, string> = {
  call: "Call", demo: "Demo", meeting: "Meeting", send_details: "Send details", proposal: "Send proposal", wait: "Wait for them",
};
export const STEP_ICON = {
  call: "call", demo: "desktop-outline", meeting: "people", send_details: "paper-plane-outline", proposal: "document-text-outline",
  wait: "hourglass-outline",
} as const;
/** After a demo (2026-12-22): the result (the server's DEMO_OUTCOMES) and what they need to decide. */
export const DEMO_RESULTS: { key: string; label: string }[] = [
  { key: "very_interested", label: "Loved it" }, { key: "interested", label: "Liked it" },
  { key: "another_demo", label: "Needs another demo" }, { key: "technical_discussion", label: "Technical talk next" },
  { key: "not_interested", label: "Not a fit" }, { key: "no_show", label: "No show" },
];
export const DEMO_NEEDS: { key: string; label: string }[] = [
  { key: "proposal", label: "Price / proposal" }, { key: "trial", label: "Trial" },
  { key: "reference", label: "Talk to a customer" }, { key: "md_approval", label: "MD approval" },
];
/** This many calls with no answer in a row: try WhatsApp instead (the server says so too). */
export const TRIES = 3;

/** ERP fit (2026-12-21): how fast Cargora goes live on the lead's ERP - the admin's ERP list on the website. */
export type ErpFit = "ready" | "coming" | "other" | "unknown";
export const FIT_LABEL: Record<ErpFit, string> = { ready: "Ready", coming: "Coming", other: "Other", unknown: "Unknown" };
export const FIT_TONE: Record<ErpFit, Tone | undefined> = { ready: "green", coming: "amber", other: undefined, unknown: undefined };
export type SalesErp = {
  id: string; name: string; aliases: string[]; fit: Exclude<ErpFit, "unknown">; pitch: string; reference_customer: string;
  golive_days: number | null; leads: number; demo_url: string; brochure_url: string;
};

export type FollowUp = {
  id: string; lead_id: string; kind: Kind; due_at: string; owner_id: string | null; owner_name: string;
  note: string; step: NextStep; status: "open" | "done" | "cancelled"; outcome: string; next_action: string;
  company?: string; contact_name?: string; phone?: string; stage?: Stage;
};
export type Lead = {
  id: string; company: string; city: string; area: string; address: string; phone: string; alt_phone: string;
  email: string; website: string; contact_name: string; contact_role: string; stage: Stage; owner_name: string;
  erp: string; erp_fit: ErpFit; streams: string[]; notes: string; next_followup: FollowUp | null; no_followup_reason: string;
  next_step_type: NextStep | ""; next_step_at: string | null; last_contact_at: string | null; no_answer_count: number;
  score: number; why: string[]; interest: "" | "hot" | "warm" | "cold"; source: string; referred_by: string;
  jobs_month: number | null; data_entry_staff: number | null; branches: number | null; decision_maker: string;
  created_at: string; updated_at: string;
};
export type Activity = { id: string; kind: string; outcome: string; note: string; by: string; at: string };
export type Contact = { id: string; name: string; role: string; phone: string; email: string; is_decision_maker: boolean };
export type Pricing = { plans: { key: string; label: string; platform_fee: number }[]; price_page: number; price_page_above: number; tier_pages: number };
/** A booked demo (online: place = the meeting link). status planned until "How did it go?" is answered. */
export type Demo = {
  id: string; lead_id: string; at: string; place: string; with_name: string; status: "planned" | "done" | "cancelled" | "no_show";
  demo_type: "online" | "in_person"; attendees: string; outcome: string; outcome_note: string;
};
/** A demo whose time has passed with no result yet - Today asks "How did it go?". */
export type DemoNoResult = Demo & { company: string; phone: string; erp: string; erp_fit: ErpFit; decision_maker: string };
export type LeadFull = Lead & {
  activities: Activity[]; followups: FollowUp[]; contacts: Contact[]; erp_info: SalesErp | null; pricing: Pricing;
  next_demo: Demo | null;
  /** made at the hand-over to Support (Implementation Pending) or at Won */
  customer: { id: string; handed_over_at: string | null; start_date: string | null; setup_contact: string } | null;
};
export const SHIPMENT_TYPES = ["Air Import", "Air Export", "Sea Import", "Sea Export"];
export const LOST_REASONS: { key: string; label: string }[] = [
  { key: "not_interested", label: "Not interested" }, { key: "existing_solution", label: "Has a solution" },
  { key: "pricing", label: "Price" }, { key: "no_budget", label: "No budget" },
  { key: "requirements_not_met", label: "Needs not met" }, { key: "no_response", label: "No response" }, { key: "other", label: "Other" },
];
export const SOURCE_LABEL: Record<string, string> = {
  reference: "Referral", whatsapp: "WhatsApp group", import: "Imported list", website: "Website", cold_call: "Cold call",
  event: "Walk-in / event", linkedin: "LinkedIn", agent: "Found online", other: "Other", manual: "Added by hand",
};
/** GET /sales/today: due now (best to call first), meetings today, hot / warm leads going cold. */
export type DueLead = Lead & { last_note: string };
export type Meeting = {
  lead_id: string; company: string; at: string; place: string; what: string; contact_name: string; phone: string;
  erp: string; erp_fit: ErpFit; followup_id: string | null;
};
/** One never-called New lead in today's batch (2026-12-22): Call or Skip (back to the pool). */
export type NewLead = Lead & { pick_id: string };
export type TodayData = {
  call_first: DueLead | null; due: DueLead[]; meetings: Meeting[]; cold: (Lead & { cold_days: number | null })[];
  new_leads: NewLead[]; new_batch: { done: number; target: number }; demo_results: DemoNoResult[];
  week: Record<"discussions" | "demos" | "decisions", Progress>; stuck: (Lead & { stuck: Stuck })[];
  counts: { due: number; meetings: number; cold: number; new: number; demo_results: number; stuck: number };
  /** my day so far (2026-12-23 Dashboard): calls made / connected, demos booked, leads won or handed over */
  done_today: { calls: number; connected: number; demos: number; conversions: number };
};
/** GET /sales/home, the two lists each morning starts with (30 Dec 2026): Discussion, late first; demos to get a
 *  result from, then demos to come (id "" = in Demo Scheduled with no demo booked). */
export type Morning = {
  discussion_pending: { count: number; leads: Lead[] };
  demo_pending: { count: number; demos: { id: string; lead_id: string; company: string; at: string | null; over: boolean; demo_type?: string }[] };
};
export const INTEREST_LABEL = { hot: "Hot", warm: "Warm", cold: "Cold" } as const;
export const INTEREST_TONE = { hot: "red", warm: "amber", cold: "blue" } as const;
export type PipeLead = {
  id: string; company: string; erp: string; erp_fit: ErpFit; interest: Lead["interest"]; owner_name: string; jobs_month: number | null;
  score: number; why: string[]; days_in_stage: number; next_step_type: NextStep | ""; next_step_at: string | null; phone: string;
  customer: boolean;
  stuck: Stuck | null;
};
/** Why a lead is stuck in its stage, and what moves it (server: _stuck). */
export type Stuck = { text: string; action: "book_demo" | "demo_result" | ""; demo?: { id: string; at: string; demo_type: string } };
export type Pipeline = {
  stages: { stage: Stage; count: number; jobs_month: number; slow: boolean; stuck: number; leads: PipeLead[] }[];
  customers: number; fits: Record<ErpFit, number>;
};
/** Weekly targets (set by the Sales admin on the website), counted from what happened this week. */
export type TargetKey = "calls" | "discussions" | "demos" | "decisions" | "handovers";
export type Progress = { done: number; target: number };
export const TARGET_LABEL: Record<TargetKey, string> = {
  calls: "Calls", discussions: "Discussions", demos: "Demos booked", decisions: "Moved to Decision", handovers: "Handed over",
};
export type WeekHint = { text: string; action: "book_demo" | "demo_result" | "call_new"; target: TargetKey; leads: { id: string; company: string; phone: string }[] };
export type Week = {
  from: string; calls: number; connected: number; demos: number; moved_forward: number; won: number;
  targets: Record<TargetKey, Progress>; hint: WeekHint | null;
};
export type FollowUpList = { followups: FollowUp[]; counts: Record<"today" | "overdue" | "upcoming", number> };
export type LeadList = {
  leads: Lead[]; total: number; stages: Record<Stage, number>; fits: Record<ErpFit, number>;
  areas: { name: string; count: number }[]; sources: { key: string; count: number }[];
};
export type CardFields = {
  company: string; contact_name: string; contact_role: string; phone: string; alt_phone: string; email: string;
  website: string; city: string; area: string; address: string;
};

const digits = (p: string) => (p || "").replace(/\D/g, "");
export function call(phone: string) {
  if (digits(phone)) Linking.openURL(`tel:${digits(phone)}`).catch(() => undefined);
}

/** A call started from the app: when the person comes back, the after-call sheet opens (useAfterCall). */
type Pending = { leadId: string; fu?: string; at: number };
let pending: Pending | null = null;
export function callLead(leadId: string, phone: string, fu?: string) {
  if (!digits(phone)) return;
  pending = { leadId, fu, at: Date.now() };
  call(phone);
}
/** The call that just ended, if the person was away long enough for it to be a call (8 s+); read once. */
export function takeEndedCall(): (Pending & { secs: number }) | null {
  const p = pending;
  pending = null;
  if (!p) return null;
  const secs = Math.round((Date.now() - p.at) / 1000);
  return secs >= 8 && secs < 3 * 3600 ? { ...p, secs } : null;
}
/** Google Maps for a place (the address, or the company name and city). */
export function openMap(place: string) {
  if (place.trim()) Linking.openURL(`https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(place.trim())}`).catch(() => undefined);
}
/** WhatsApp chat with the number (India: 91 in front of a 10-digit mobile). */
export function whatsapp(phone: string, text?: string) {
  const d = digits(phone);
  const msg = text ? `?text=${encodeURIComponent(text)}` : "";
  if (d) Linking.openURL(`https://wa.me/${d.length === 10 ? `91${d}` : d}${msg}`).catch(() => undefined);
}

/** Is this time already past (late)? Read through here so screens don't call the clock while drawing. */
export function isPast(iso: string | null | undefined, orNow = false): boolean {
  if (!iso) return false;
  const t = new Date(iso).getTime();
  return orNow ? t <= Date.now() : t < Date.now();
}

/** A day `days` from today (India time) at `hour`:00, as ISO - never in the past (15 min from now at the earliest). */
export function dayAt(days: number, hour: number): string {
  const now = new Date();
  const ist = new Date(now.getTime() + 330 * 60000);
  const d = Date.UTC(ist.getUTCFullYear(), ist.getUTCMonth(), ist.getUTCDate() + days, hour, 0) - 330 * 60000;
  return new Date(Math.max(d, now.getTime() + 15 * 60000)).toISOString();
}

/** A due time for a quick choice: today 6 PM, tomorrow 11 AM, in 3 days / a week at 11 AM (India time). */
export function dueAt(choice: "today" | "tomorrow" | "3days" | "week"): string {
  const now = new Date();
  const ist = new Date(now.getTime() + 330 * 60000);                 // IST wall clock in UTC fields
  const days = { today: 0, tomorrow: 1, "3days": 3, week: 7 }[choice];
  const hour = choice === "today" ? 18 : 11;
  const d = Date.UTC(ist.getUTCFullYear(), ist.getUTCMonth(), ist.getUTCDate() + days, hour, 0) - 330 * 60000;
  return new Date(Math.max(d, now.getTime() + 15 * 60000)).toISOString();
}
export const DUE_CHOICES: { key: "today" | "tomorrow" | "3days" | "week"; label: string }[] = [
  { key: "today", label: "Today 6 PM" }, { key: "tomorrow", label: "Tomorrow" },
  { key: "3days", label: "In 3 days" }, { key: "week", label: "Next week" },
];

/** GET /sales/demos (2026-12-23 Demo tab): a booked demo with its lead. Planned + time passed = no result yet. */
export type DemoRow = Demo & { company: string; contact_name: string; phone: string; stage: Stage; booked_by_name: string };
export type DemoList = { demos: DemoRow[]; counts: Record<"upcoming" | "completed" | "cancelled", number> };
/** GET /sales/customers (2026-12-23 Success tab): made at the hand-over to Support, or at Won. */
export type Customer = {
  id: string; lead_id: string; company: string; contact_name: string; city: string; streams: string[]; plan: string;
  platform_fee: number | null; price_page: number | null; est_revenue: number | null; start_date: string | null;
  salesperson_name: string; won_at: string | null; handed_over_at: string | null; onboarding: string; erp: string;
  jobs_month: number | null; setup_contact: string; setup_phone: string; support_item_id: string | null;
  phone?: string; stage?: Stage;
};
