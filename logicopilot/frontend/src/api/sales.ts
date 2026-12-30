/** Sales CRM - Axiora's own pipeline of customs brokers (backend app/api/v1/sales.py).
 * Sales role + Super Admin only; each sales user has a level (admin / manager / executive). */
import { apiClient } from "./client";

export const STAGES = ["new", "trying", "discussion", "demo_scheduled", "decision_pending", "on_hold", "implementation_pending", "won", "lost"] as const;
export type Stage = (typeof STAGES)[number];
export const OPEN_STAGES: Stage[] = ["new", "trying", "discussion", "demo_scheduled", "decision_pending", "on_hold", "implementation_pending"];
export const STREAMS = ["Air Import", "Air Export", "Sea Import", "Sea Export"] as const;
export const SOURCES = ["reference", "website", "whatsapp", "linkedin", "cold_call", "event", "other"] as const;
export const BUSINESS_TYPES = ["cha", "customs_broker", "freight_forwarder", "logistics"] as const;
export const FOLLOWUP_KINDS = ["call", "whatsapp", "email", "meeting"] as const;
export type FollowUpKind = (typeof FOLLOWUP_KINDS)[number];
/** This many calls in a row not reached: WhatsApp, On Hold or Lost instead (the server's TRIES). */
export const TRIES = 3;
export const DEMO_OUTCOMES = ["very_interested", "interested", "another_demo", "technical_discussion", "not_interested", "no_show"] as const;
export const LOST_REASONS = ["pricing", "existing_solution", "no_budget", "not_interested", "requirements_not_met", "no_response", "other"] as const;
export const ONBOARDING = ["not_started", "in_progress", "live"] as const;
export type Level = "admin" | "manager" | "executive";

export interface FollowUp {
  id: string; lead_id: string; kind: FollowUpKind; due_at: string; owner_id: string | null; owner_name: string; note: string; step?: NextStep;
  status: "open" | "done" | "cancelled"; outcome: string; next_action: string; done_at: string | null; done_by_name: string;
  created_by_name: string; created_at: string | null;
  company?: string; contact_name?: string; phone?: string; stage?: Stage;
}
/** Where a lead is on the map: its own exact pin, or worked out from the address; null = not known (2026-12-26). */
export interface Geo { lat: number; lng: number; how: "pin" | "plus_code" | "street" | "area" | "pin_code"; zone: string }
export interface MapInfo { zones: string[]; jumps: { name: string; box: [number, number, number, number] }[] }
export interface Lead {
  geo: Geo | null;
  id: string; company: string; cb_license: string; city: string; area: string; address: string; phone: string; alt_phone: string;
  email: string; website: string; contact_name: string; contact_role: string; business_type: string; source: string; source_ref: string;
  stage: Stage; owner_id: string | null; owner_name: string; streams: string[]; jobs_month: number | null; erp: string;
  erp_id: string | null; erp_fit: ErpFit;
  data_entry_staff: number | null; decision_maker: string; pain_points: string; interest: "" | "hot" | "warm" | "cold";
  referred_by: string; notes: string; do_not_call: boolean; lost_reason: string; lost_competitor: string; lost_remarks: string;
  no_followup_reason: string; won_at: string | null; next_followup: FollowUp | null; monthly_value: number;
  /** 2026-12-22: the phone app's call score (0-100) and why, the ONE next step, last contact, days in stage. */
  score: number; why: string[]; next_step_type: NextStep | ""; next_step_at: string | null; last_contact_at: string | null;
  no_answer_count: number; stage_at: string | null; branches?: number | null;
  created_by_name: string; updated_by_name: string; created_at: string | null; updated_at: string | null;
}
export interface Demo {
  id: string; lead_id: string; at: string; place: string; with_id: string | null; with_name: string; booked_by_name: string;
  status: "planned" | "done" | "cancelled" | "no_show"; note: string; outcome: string; outcome_note: string;
  demo_type: "online" | "in_person"; attendees: string; streams: string[]; erp: string; manual_process: string;
  jobs_month: number | null; pain_points: string; created_at: string | null; remind?: DemoPerson[];
  company?: string; contact_name?: string; phone?: string; email?: string; stage?: Stage;
}
export interface Proposal {
  id: string; lead_id: string; version: number; plan: string; platform_fee: number; price_page: number; price_page_above: number;
  tier_pages: number; est_pages: number; est_revenue: number; shared_at: string | null; expected_close: string | null; notes: string;
  created_by_name: string; created_at: string | null;
}
export type SetupStep = "start" | "nda" | "erp_login" | "setup" | "test" | "live";
export interface Customer {
  id: string; lead_id: string; company: string; contact_name: string; city: string; streams: string[]; plan: string;
  platform_fee: number; price_page: number; est_revenue: number; start_date: string | null; salesperson_id: string | null;
  salesperson_name: string; won_at: string | null; handover_notes: string; onboarding: (typeof ONBOARDING)[number];
  tenant_id: string | null; created_by_name: string; phone?: string; email?: string;
  /** the hand-over to Support at Implementation Pending (2026-12-22) */
  handed_over_at: string | null; erp: string; jobs_month: number | null; setup_contact: string; setup_phone: string;
  support_item_id: string | null;
  /** the implementation: the date each step was done, and what we wait for */
  setup: Partial<Record<SetupStep | "waiting_for", string>>;
  /** the lead's stage now (2026-12-23 Success: Implementation Pending / Won) */
  stage?: Stage;
}
export interface HandoverIn {
  price_page: number; platform_fee: number; start_date: string; streams: string[]; erp: string; jobs_month: number | null;
  setup_contact: string; setup_phone: string; notes: string;
}
export interface Activity { id: string; kind: string; outcome: string; note: string; by: string; at: string | null }
/** Someone at the customer who can get a demo's reminder or invite. */
export interface DemoPerson { name: string; phone: string; role?: string }
export interface Contact { id: string; lead_id: string; name: string; role: string; phone: string; email: string; is_decision_maker: boolean; added_by_name: string }
export type ContactIn = Pick<Contact, "name" | "role" | "phone" | "email" | "is_decision_maker">;
export type LeadFull = Lead & {
  activities: Activity[]; demos: Demo[]; followups: FollowUp[]; proposals: Proposal[]; customer: Customer | null;
  contacts: Contact[]; erp_info: SalesErp | null;
};
export interface Me { id: string; name: string; role: string; level: Level; sees_all: boolean; meet_link?: string; contact_name?: string; contact_phone?: string; join_name?: string; join_phone?: string }
/** Set by the Sales admin per person (Sales > Team): New leads the phone hands them a day, and weekly targets. */
export interface Targets { daily_new: number; calls: number; discussions: number; demos: number; decisions: number; handovers: number }
export interface Member { id: string; name: string; email: string; role: string; level: Level; targets: Targets }

export interface LeadIn {
  company: string; phone: string; website?: string; city?: string; business_type?: string; contact_name?: string; contact_role?: string;
  email?: string; jobs_month?: number | null; streams?: string[]; erp?: string; data_entry_staff?: number | null; pain_points?: string;
  source?: string; owner_id?: string | null; notes?: string; force?: boolean;
  // imports
  cb_license?: string; area?: string; address?: string; referred_by?: string; interest?: string;
}
export type LeadPatch = Partial<Omit<LeadIn, "company" | "phone">> & { company?: string; phone?: string; no_followup_reason?: string; do_not_call?: boolean };
export interface NextFollowUp { kind: FollowUpKind; due_at: string; note?: string; owner_id?: string | null }
export interface DemoIn {
  at: string; demo_type: "online" | "in_person"; with_id?: string | null; place?: string; attendees?: string; streams?: string[];
  erp?: string; manual_process?: string; jobs_month?: number | null; pain_points?: string; note?: string; remind?: boolean; remind_to?: DemoPerson[];
}
export interface ProposalIn {
  plan: string; platform_fee: number; price_page: number; price_page_above: number; tier_pages: number; est_pages: number;
  shared_at?: string | null; expected_close?: string | null; notes?: string;
}
export interface Pricing { plans: { key: string; label: string; platform_fee: number }[]; price_page: number; price_page_above: number; tier_pages: number }

export interface Dashboard {
  kpis: { total: number; new: number; demos_scheduled: number; demos_completed: number; active: number; won: number };
  pipeline: { stage: Stage; count: number; monthly_value: number }[];
  today: { calls_pending: number; demos: number; followups_due: number; overdue: number; items: FollowUp[]; demo_items: Demo[] };
  no_next_step: { id: string; company: string; stage: Stage; owner_name: string }[]; no_next_step_count: number;
  unassigned: number; recent: Lead[];
  people: { id: string | null; name: string; leads: number; open: number; demos: number; won: number; lost: number; conversion: number }[];
  upcoming_demos: Demo[];
  /** Leads created this month (IST) by source, most first. */
  sources_month: { source: string; leads: number }[];
  level: Level;
}
/** GET /sales/home - the website's Home (2026-12-22). */
export interface HomeMeeting {
  id: string; lead_id: string; at: string; company?: string; status: string; demo_type: string; place: string; note: string;
  area: string; step?: string; followup?: boolean; with_name?: string;
}
/** The CEO view of the Dashboard (30 Dec 2026). */
export interface Push { lead_id: string; company: string; stage: Stage; owner_name: string | null; note: string; why: string; late: number }
export interface CeoView {
  decision_late: number; attention_count: number; week_from: string; coming_count: number;
  implementation: Customer[]; attention: Push[]; deciding: Push[];
  people: { name: string; calls: number; connected: number; demos: number; won: number; lost: number; late: number }[];
  coming: Demo[];
}
export interface Home {
  ceo: CeoView;
  name: string; team: boolean;
  tiles: { customers: number; customers_month: number; ready: number; open: number; total: number; calls: number; connected: number;
    demos: number; demos_booked_today: number; no_next: number };
  first_calls: number; work_first: Lead[]; pipeline: Record<Stage, number>; fits: { ready: number; coming: number; other: number };
  discussion_pending: { count: number; leads: Lead[] };
  /** demos over with no result first; id "" = in Demo Scheduled with no demo booked */
  demo_pending: { count: number; demos: (Partial<Demo> & { id: string; lead_id: string; company: string; at: string | null; over: boolean })[] };
  meetings: HomeMeeting[]; past_demos: Demo[]; month: { leads: number; demos: number; won: number; value: number };
  meetings_today: number; due_today: number;
}
export const getHome = () => d(apiClient.get<Home>(`${base}/home`));
export interface Reports {
  by_source: { source: string; leads: number }[];
  by_person: { name: string; leads: number; demos: number; won: number; lost: number; revenue: number }[];
  pipeline: { stage: Stage; count: number }[];
  demo_conversion: { demos_done: number; won_after_demo: number; rate: number };
  lead_conversion: { leads: number; won: number; rate: number };
  won_lost: { won: number; lost: number; won_revenue: number; lost_reasons: { reason: string; leads: number }[] };
  expected_revenue: { total: number; leads: { lead_id: string; company: string; stage: Stage; owner_name: string; est_revenue: number; expected_close: string | null }[] };
  monthly: { month: string; leads: number; demos: number; won: number; revenue: number }[];
}
export const NEXT_STEPS = ["call", "demo", "meeting", "send_details", "proposal", "wait"] as const;
/** After a demo: what they need to decide (the server's DEMO_NEEDS). */
export const DEMO_NEEDS: { key: string; label: string }[] = [
  { key: "proposal", label: "Price / proposal" }, { key: "trial", label: "Trial" },
  { key: "reference", label: "Talk to a customer" }, { key: "md_approval", label: "MD approval" },
];
export type NextStep = (typeof NEXT_STEPS)[number];
export type CallResult = "spoke" | "no_answer" | "busy" | "wrong_number" | "not_interested";
/** What happened on a call + the next step, in one save (the same call as the phone app's after-call sheet). */
export interface AfterCallIn {
  kind: "call"; result: CallResult; next_step: NextStep | ""; when: string | null; note: string; erp: string; no_next_reason: string;
  demo: DemoIn | null; jobs_month: number | null;
  /** after TRIES attempts: On Hold (with a call-back date) or Lost (no response) */
  then?: "" | "on_hold" | "lost";
}
export const afterCall = (id: string, body: AfterCallIn) => d(apiClient.post<LeadFull>(`${base}/leads/${id}/after-call`, body));
export interface LeadFilters { q?: string; stage?: string; owner?: string; city?: string; source?: string; stream?: string; erp?: string; fit?: string; created_from?: string; created_to?: string;
  interest?: string; area?: string; contact?: string; sort?: string; due?: string }
export type ViewCounts = Record<"best" | "due" | "never" | "mine" | "parrys" | "all", number>;

/** The ERP list (2026-12-21): ERP fit = how fast Cargora goes live on that ERP. A lead's erp_fit also has "unknown". */
export type ErpFit = "ready" | "coming" | "other" | "unknown";
export interface SalesErp {
  id: string; name: string; aliases: string[]; fit: Exclude<ErpFit, "unknown">; pitch: string; reference_customer: string;
  golive_days: number | null; sort_order: number; demo_url: string; brochure_url: string; updated_by_name: string; leads: number;
}
export type ErpIn = Pick<SalesErp, "name" | "aliases" | "fit" | "pitch" | "reference_customer" | "golive_days" | "sort_order" | "demo_url" | "brochure_url">;

const base = "/sales";
const d = <T,>(p: Promise<{ data: T }>) => p.then((r) => r.data);

export const getMe = () => d(apiClient.get<Me>(`${base}/me`));
export const getTeam = () => d(apiClient.get<{ team: Member[] }>(`${base}/team`)).then((r) => r.team);
export const setTargets = (userId: string, t: Partial<Targets>) => d(apiClient.put<{ team: Member[] }>(`${base}/team/${userId}/targets`, t)).then((r) => r.team);
export const setLevel = (userId: string, level: Level) => d(apiClient.put<{ team: Member[] }>(`${base}/team/${userId}`, { level })).then((r) => r.team);
export const getDashboard = () => d(apiClient.get<Dashboard>(`${base}/dashboard`));

export const listLeads = (p: LeadFilters = {}) =>
  d(apiClient.get<{ leads: Lead[]; total: number; stages: Record<Stage, number>; cities: string[]; erps: string[]; fits: Record<ErpFit, number>;
    areas: { name: string; count: number }[]; sources: { key: string; count: number }[]; views: ViewCounts; map: MapInfo }>(`${base}/leads`, { params: p }));
/** Bulk bar + Home's "Plan first calls": owner, one next step (spread per working day with start + per_day), stage, my phone. */
export interface BulkIn {
  ids: string[]; owner_id?: string; stage?: string; to_phone?: boolean;
  next?: { step: NextStep; due_at?: string; start?: string; per_day?: number; time?: string };
}
export const bulkLeads = (b: BulkIn) =>
  d(apiClient.post<{ leads: number; assigned: number; planned: number; moved: number; to_phone: number; closed_skipped: number }>(`${base}/leads/bulk`, b));
export const listErps = () => d(apiClient.get<{ erps: SalesErp[] }>(`${base}/erps`)).then((r) => r.erps);
export const addErp = (b: ErpIn) => d(apiClient.post<SalesErp & { leads_changed: number }>(`${base}/erps`, b));
export const editErp = (id: string, b: ErpIn) => d(apiClient.put<SalesErp & { leads_changed: number }>(`${base}/erps/${id}`, b));
export const deleteErp = (id: string) => d(apiClient.delete<{ ok: boolean; leads_changed: number }>(`${base}/erps/${id}`));
export const getLead = (id: string) => d(apiClient.get<LeadFull>(`${base}/leads/${id}`));
/** Hand over to Support: the customer record, a Support ticket and a push; the lead moves to Implementation Pending. */
export const handOver = (id: string, b: HandoverIn) => d(apiClient.post<LeadFull>(`${base}/leads/${id}/handover`, b));
export const addLead = (b: LeadIn) => d(apiClient.post<Lead>(`${base}/leads`, b));
export const patchLead = (id: string, b: LeadPatch & { force?: boolean }) => d(apiClient.patch<LeadFull>(`${base}/leads/${id}`, b));
export const setLeadPin = (id: string, at: { lat: number; lng: number }) => d(apiClient.put<Lead>(`${base}/leads/${id}/pin`, { lat: at.lat, lng: at.lng }));
export const clearLeadPin = (id: string) => d(apiClient.delete<Lead>(`${base}/leads/${id}/pin`));
export const addActivity = (id: string, b: { kind: string; note: string; outcome?: string }) => d(apiClient.post<LeadFull>(`${base}/leads/${id}/activity`, b));
export const jobsOfLeads = () => d(apiClient.get<Record<string, number>>(`${base}/jobs`));
export const setJobs = (leadId: string, jobs_month: number) => d(apiClient.put<{ jobs_month: number }>(`${base}/leads/${leadId}/jobs`, { jobs_month }));
export const reminderPeople = (leadId: string) => d(apiClient.get<DemoPerson[]>(`${base}/leads/${leadId}/reminder-people`));
export const addContact = (leadId: string, b: ContactIn) => d(apiClient.post<Contact>(`${base}/leads/${leadId}/contacts`, b));
export const editContact = (id: string, b: ContactIn) => d(apiClient.put<Contact>(`${base}/contacts/${id}`, b));
export const deleteContact = (id: string) => d(apiClient.delete<{ ok: boolean }>(`${base}/contacts/${id}`));
export const setStage = (id: string, stage: Stage, note = "") => d(apiClient.post<LeadFull>(`${base}/leads/${id}/stage`, { stage, note }));
export const markWon = (id: string, b: { plan: string; platform_fee: number; price_page: number; est_revenue: number; start_date: string; streams: string[]; handover_notes: string }) =>
  d(apiClient.post<LeadFull>(`${base}/leads/${id}/won`, b));
export const markLost = (id: string, b: { reason: string; competitor: string; remarks: string }) => d(apiClient.post<LeadFull>(`${base}/leads/${id}/lost`, b));
export const reopenLead = (id: string) => d(apiClient.post<LeadFull>(`${base}/leads/${id}/reopen`));

export const scheduleDemo = (leadId: string, b: DemoIn) => d(apiClient.post<Demo>(`${base}/leads/${leadId}/demos`, b));
export const listDemos = (view: string) => d(apiClient.get<{ demos: Demo[]; counts: Record<string, number> }>(`${base}/demos`, { params: { view } }));
export const updateDemo = (id: string, b: { action: "reschedule" | "cancel" | "feedback" | "edit"; at?: string; reason?: string; outcome?: string; feedback?: string; details?: DemoIn; next?: NextFollowUp | null; needs?: string[]; decider?: string }) =>
  d(apiClient.patch<Demo>(`${base}/demos/${id}`, b));

export const noteInvite = (id: string, via: "whatsapp" | "email", to: string) => d(apiClient.post<Demo>(`${base}/demos/${id}/invite`, { via, to }));
export const setMeetLink = (b: { link: string; contact_name: string; contact_phone: string; join_name: string; join_phone: string }) => d(apiClient.put<{ meet_link: string; filled: number }>(`${base}/meet-link`, b));

export const planFollowUp = (leadId: string, b: NextFollowUp) => d(apiClient.post<FollowUp>(`${base}/leads/${leadId}/followups`, b));
export const listFollowUps = (view: string, owner = "") =>
  d(apiClient.get<{ followups: FollowUp[]; counts: Record<string, number | null> }>(`${base}/followups`, { params: { view, owner } }));
export const editFollowUp = (id: string, b: { kind?: string; due_at?: string; note?: string; owner_id?: string | null; status?: "cancelled"; reason?: string }) =>
  d(apiClient.patch<FollowUp>(`${base}/followups/${id}`, b));
export const completeFollowUp = (id: string, b: { outcome: string; next?: NextFollowUp | null; no_next_reason?: string }) =>
  d(apiClient.post<FollowUp>(`${base}/followups/${id}/done`, b));

export const getPricing = () => d(apiClient.get<Pricing>(`${base}/pricing`));
export const addProposal = (leadId: string, b: ProposalIn) => d(apiClient.post<Proposal>(`${base}/leads/${leadId}/proposals`, b));
export const editProposal = (id: string, b: { shared_at?: string | null; expected_close?: string | null; notes?: string }) =>
  d(apiClient.patch<Proposal>(`${base}/proposals/${id}`, b));

export const listCustomers = () => d(apiClient.get<{ customers: Customer[]; tenants: { id: string; name: string }[] }>(`${base}/customers`));
export const editCustomer = (id: string, b: { onboarding?: string; handover_notes?: string; start_date?: string | null; tenant_id?: string | null;
  step?: SetupStep; on?: string | null; waiting_for?: string }) =>
  d(apiClient.patch<Customer>(`${base}/customers/${id}`, b));
export const getReports = (date_from = "", date_to = "") => d(apiClient.get<Reports>(`${base}/reports`, { params: { date_from, date_to } }));

export const importLeads = (leads: LeadIn[], source: "agent" | "import" = "import") =>
  d(apiClient.post<{ added: number; updated: number; skipped: number; skipped_list: { company: string; same_as: string }[] }>(`${base}/leads/import`, { leads, source }));

// ------------------------------------------------------------------ collecting agent (app/core/sales_collector.py)

export interface CollectRun {
  id: string; status: "running" | "done" | "failed"; started_by: string; started_at: string | null; finished_at: string | null;
  areas: string[]; terms: string[]; sources: ("google" | "osm")[]; max_searches: number; searches: number; found: number; websites_checked: number;
  added: number; updated: number; skipped: number; error: string; log: string[];
}
export interface CollectStatus {
  configured: boolean; max_searches: number; monthly_limit: number; used_this_month: number; left_this_month: number;
  areas: string[]; terms: string[]; runs: CollectRun[];
}
export const getCollect = () => d(apiClient.get<CollectStatus>(`${base}/collect`));
export const startCollect = (b: { areas: string[]; terms: string[]; max_searches: number; sources: string[] }) =>
  d(apiClient.post<CollectRun>(`${base}/collect`, b));
/** The Chennai Customs licensed-broker list PDF -> rows to check (nothing saved until importLeads). */
export const parseLicencePdf = (file: File) => {
  const form = new FormData();
  form.append("file", file);
  return d(apiClient.post<{ rows: LeadIn[]; count: number }>(`${base}/leads/parse-pdf`, form));
};

/** Phone notifications (backend /sales/push, app/core/sales_push.py). */
export interface PushStatus { configured: boolean; public_key: string; phones: number; this_phone: boolean; badge: number }
export interface PushSub { endpoint: string; keys: { p256dh: string; auth: string } }
export const getPush = (endpoint = "") => d(apiClient.get<PushStatus>(`${base}/push`, { params: { endpoint } }));
export const pushAction = (action: "subscribe" | "unsubscribe" | "test", subscription: PushSub) =>
  d(apiClient.post<{ ok: boolean }>(`${base}/push`, { action, subscription, user_agent: navigator.userAgent.slice(0, 255) }));

/** Why a lead is stuck in its stage, and what moves it (server: _stuck). */
export interface Stuck { text: string; action: "book_demo" | "demo_result" | ""; demo?: { id: string; at: string; demo_type: string } }
/** GET /sales/pipeline: each stage's leads (best first, stuck first, 100 a stage), as the phone's Follow up uses them. */
export interface PipeLead {
  id: string; company: string; erp: string; erp_fit: ErpFit; interest: Lead["interest"]; owner_name: string; jobs_month: number | null;
  score: number; why: string[]; days_in_stage: number; next_step_type: NextStep | ""; next_step_at: string | null; phone: string;
  customer: boolean; stuck: Stuck | null;
}
export interface Pipeline {
  stages: { stage: Stage; count: number; jobs_month: number; slow: boolean; stuck: number; leads: PipeLead[] }[];
  customers: number; fits: Record<ErpFit, number>;
}
export const getPipeline = () => d(apiClient.get<Pipeline>(`${base}/pipeline`));
/** GET /sales/today - the parts the Outreach page uses: today's batch of never-called New leads, and going cold. */
export interface Outreach {
  new_leads: (Lead & { pick_id: string })[]; new_batch: { done: number; target: number };
  /** open next steps due by today, best to call first */
  due: Lead[];
  cold: (Lead & { cold_days: number | null })[]; counts: { cold: number; new: number };
  done_today: { calls: number; connected: number; demos: number; conversions: number };
}
export const getToday = () => d(apiClient.get<Outreach>(`${base}/today`));
/** My own calls-a-day goal (1-50), set on the phone's Outreach. */
export const setMyGoal = (daily_new: number) => d(apiClient.put<{ daily_new: number }>(`${base}/me/goal`, { daily_new }));
export const skipPick = (pickId: string) => d(apiClient.post<Outreach>(`${base}/today/picks/${pickId}/skip`));
