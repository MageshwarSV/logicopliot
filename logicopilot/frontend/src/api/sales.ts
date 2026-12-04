/** Sales portal - Axiora's own pipeline (backend app/api/v1/sales.py). Sales role + Super Admin only. */
import { apiClient } from "./client";

export const STAGES = ["new", "called", "qualified", "appointment", "demo", "pilot", "won", "lost"] as const;
export type Stage = (typeof STAGES)[number];
/** The phone's four steps (backend app/core/sales_goal.py). */
export type Step = "hot" | "demo" | "confirm" | "won" | "lost";
export const STREAMS = ["Air Import", "Air Export", "Sea Import", "Sea Export"] as const;
export type Outcome = "no_answer" | "busy" | "call_back" | "interested" | "not_interested" | "wrong_number";

export interface Lead {
  id: string; company: string; cb_license: string; city: string; area: string; address: string; phone: string; alt_phone: string;
  email: string; website: string; contact_name: string; contact_role: string; source: string; source_ref: string; stage: Stage;
  owner_id: string | null; owner_name: string; streams: Record<string, number | boolean>; jobs_month: number | null; jobs_total: number; erp: string;
  data_entry_staff: number | null; decision_maker: string; interest: "" | "hot" | "warm" | "cold"; next_action_at: string | null;
  next_action_note: string; lost_reason: string; do_not_call: boolean; notes: string; score: number; monthly_value: number;
  created_by_name: string; created_at: string | null; updated_at: string | null;
  focus: boolean; referred_by: string; won_at: string | null; step: Step;
}
export interface Appointment {
  id: string; lead_id: string; at: string; place: string; with_id: string | null; with_name: string; booked_by_name: string;
  status: "planned" | "done" | "cancelled" | "no_show"; note: string; outcome_note: string;
  company?: string; phone?: string; contact_name?: string; address?: string; stage?: Stage;
}
export interface Activity { id: string; kind: string; outcome: string; note: string; by: string; at: string | null }
export type LeadFull = Lead & { activities: Activity[]; appointments: Appointment[] };
export type LeadIn = Partial<Omit<Lead, "id" | "streams" | "step">> & { company: string; streams?: Record<string, number | string | boolean> };
export interface Today { due: Lead[]; late: Lead[]; new: Lead[]; meetings: Appointment[]; me: string }
export interface Member { id: string; name: string; role: string }
export interface Analysis {
  assumptions: { pages_per_job: number; price_per_page: number }; leads: number; qualified_leads: number;
  market: { jobs_per_month_known: number; avg_jobs_per_lead: number; monthly_value_known: number; monthly_value_estimated_all: number };
  by_stage: Record<string, { count: number; monthly_value: number; jobs: number }>; open_pipeline_value: number; won_value: number;
  streams: { stream: string; jobs: number; leads: number }[]; erps: { erp: string; leads: number }[];
  lost_reasons: { reason: string; leads: number }[];
  people: { name: string; calls: number; interested: number; meetings_booked: number }[];
  funnel: { leads: number; called: number; qualified: number; meetings: number; demos: number; won: number }; calls_last_7_days: number;
}

const base = "/sales";
export const getToday = () => apiClient.get<Today>(`${base}/today`).then((r) => r.data);
export const listLeads = (p: { q?: string; stage?: string; owner?: string } = {}) =>
  apiClient.get<{ leads: Lead[]; total: number; stages: Record<string, number> }>(`${base}/leads`, { params: p }).then((r) => r.data);
export const getLead = (id: string) => apiClient.get<LeadFull>(`${base}/leads/${id}`).then((r) => r.data);
export const addLead = (b: LeadIn) => apiClient.post<Lead>(`${base}/leads`, b).then((r) => r.data);
export const importLeads = (leads: LeadIn[], source: "agent" | "import" = "import") =>
  apiClient.post<{ added: number; updated: number; skipped: number; skipped_list: { company: string; same_as: string }[] }>(`${base}/leads/import`, { leads, source }).then((r) => r.data);
export const patchLead = (id: string, b: Partial<Lead>) => apiClient.patch<Lead>(`${base}/leads/${id}`, b).then((r) => r.data);
export const logCall = (id: string, b: { outcome: Outcome; note?: string; call_back_at?: string }) =>
  apiClient.post<Lead>(`${base}/leads/${id}/call`, b).then((r) => r.data);
export const qualify = (id: string, b: { streams: Record<string, boolean>; jobs_month: number | null; erp: string; data_entry_staff: number | null; decision_maker: string;
  contact_name?: string; contact_role?: string; interest: string; note?: string }) => apiClient.post<Lead>(`${base}/leads/${id}/qualify`, b).then((r) => r.data);
export const book = (id: string, b: { at: string; with_id: string; place: string; note: string }) =>
  apiClient.post<Appointment>(`${base}/leads/${id}/appointments`, b).then((r) => r.data);
export const updateAppointment = (id: string, b: { status: Appointment["status"]; outcome_note?: string; interest?: string; at?: string }) =>
  apiClient.patch<Appointment>(`${base}/appointments/${id}`, b).then((r) => r.data);
export const setStage = (id: string, b: { stage: Stage; lost_reason?: string; note?: string }) =>
  apiClient.post<Lead>(`${base}/leads/${id}/stage`, b).then((r) => r.data);
export const addNote = (id: string, note: string) => apiClient.post<LeadFull>(`${base}/leads/${id}/note`, { note }).then((r) => r.data);
export const listAppointments = (mine = false) =>
  apiClient.get<{ appointments: Appointment[] }>(`${base}/appointments`, { params: { mine } }).then((r) => r.data.appointments);
export const getTeam = () => apiClient.get<{ team: Member[] }>(`${base}/team`).then((r) => r.data.team);
export const getAnalysis = () => apiClient.get<Analysis>(`${base}/analysis`).then((r) => r.data);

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
export const getCollect = () => apiClient.get<CollectStatus>(`${base}/collect`).then((r) => r.data);
export const startCollect = (b: { areas: string[]; terms: string[]; max_searches: number; sources: string[] }) =>
  apiClient.post<CollectRun>(`${base}/collect`, b).then((r) => r.data);
/** The Chennai Customs licensed-broker list PDF -> rows to check (nothing saved until importLeads). */
export const parseLicencePdf = (file: File) => {
  const form = new FormData();
  form.append("file", file);
  return apiClient.post<{ rows: LeadIn[]; count: number }>(`${base}/leads/parse-pdf`, form).then((r) => r.data);
};

/** Phone notifications (backend /sales/push, app/core/sales_push.py). */
export interface PushStatus { configured: boolean; public_key: string; phones: number; this_phone: boolean; badge: number }
export interface PushSub { endpoint: string; keys: { p256dh: string; auth: string } }
export const getPush = (endpoint = "") => apiClient.get<PushStatus>(`${base}/push`, { params: { endpoint } }).then((r) => r.data);
export const pushAction = (action: "subscribe" | "unsubscribe" | "test", subscription: PushSub) =>
  apiClient.post<{ ok: boolean }>(`${base}/push`, { action, subscription, user_agent: navigator.userAgent.slice(0, 255) }).then((r) => r.data);

/** The phone: Focus queue, one-button next step, the goal (backend /sales/focus, /next, /goal). */
export type FocusLead = Lead & { demo: Appointment | null };
export interface FocusQueue { leads: FocusLead[]; can_mark_won: boolean; won_by_names: string }
export interface Goal {
  target: number; start_date: string; end_date: string; days_left: number; started: boolean; won: number;
  steps: { hot: number; demo: number; confirm: number; won: number }; demos_this_week: number; demos_week_target: number;
  won_by: string[]; won_by_names: string; can_mark_won: boolean; can_edit: boolean;
  referrers: { name: string; referred: number; won: number }[];
}
export const getFocus = () => apiClient.get<FocusQueue>(`${base}/focus`).then((r) => r.data);
export const nextStep = (id: string, b: { action: "demo" | "confirm" | "won"; at?: string; with_id?: string; place?: string; note?: string }) =>
  apiClient.post<Lead>(`${base}/leads/${id}/next`, b).then((r) => r.data);
export const getGoal = () => apiClient.get<Goal>(`${base}/goal`).then((r) => r.data);
export const saveGoal = (b: { target: number; start_date: string; end_date: string; won_by: string[] }) =>
  apiClient.put<Goal>(`${base}/goal`, b).then((r) => r.data);
