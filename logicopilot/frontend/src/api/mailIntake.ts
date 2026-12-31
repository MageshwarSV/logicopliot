import { apiClient } from "./client";

/** Mail intake / auto-forward (Super Admin): a customer's own mailbox that Cargora reads for
 *  pre-alerts. The app password goes in and never comes back out. */
export type IntakeMode = "watch" | "on" | "paused";

export interface IntakeTest {
  running?: boolean;
  error?: string;
  at?: string;
  days?: number;
  inbox?: number;
  would_forward?: number;
  by_rule?: Record<string, number>;
  manual?: number;
  manual_caught?: number;
  manual_missed?: string[];
  forward_not_manual?: number;
  examples_forward?: { sender: string; subject: string; rule: string }[];
  examples_skipped_close?: { sender: string; subject: string; why: string }[];
  /** Every mail the rules would forward (up to 500), newest first - the Email Preview. */
  matches?: { date: string; sender: string; subject: string; rule: string; destination: string }[];
}

export interface IntakeSource {
  id: string;
  tenant_id: string;
  tenant_name: string | null;
  /** A name people know it by; "" = none (the address is shown). */
  name: string;
  email: string;
  provider: string;
  folder: string;
  /** One customer mailbox = one shipment type; its rules forward only to that type's Cargora mailbox. null = added before 2026-12-12. */
  shipment_type: string | null;
  mode: IntakeMode;
  last_check_at: string | null;
  /** How often this mailbox is checked, in minutes; null = the server's default. */
  check_every_minutes: number | null;
  /** Mail before this moment is never copied; null = from the first check. */
  start_from: string | null;
  /** Forwarding approval, per rule: approved (every active rule approved), waiting (a new or edited rule waits for
   * its own approval - the others keep forwarding), none (no rule approved yet). */
  approval: "approved" | "waiting" | "none";
  /** Active rules that are new or edited since their approval. */
  rules_waiting: number;
  /** Mails held for a rule that waits for approval. */
  waiting_mails: number;
  /** Shipment check: off / watch / on (holds a mail naming an AWB / HAWB Cargora already has; flags possible misses). */
  shipment_check: ShipmentCheck;
  /** Skipped mails of the last 24 h naming a shipment number Cargora has not seen. */
  possible_misses_today: number;
  /** AI check: off / watch / on - asks the AI about mails no rule took (app/core/mail_ai.py). */
  ai_check?: AiCheck;
  /** Each check works on mail that arrived from this moment; null = every mail. */
  shipment_check_from?: string | null;
  ai_check_from?: string | null;
  /** A reply about a shipment with no job is sent on only with a file named as an invoice (or an AI yes). */
  reply_needs_invoice?: boolean;
  /** Ignore list: subject words, or senders (with "@"), never sent on - checked first, before the rules and the AI. */
  ignore_list?: string[];
  /** AI answers of the last 24 h. */
  ai_today?: Partial<Record<AiAnswer, number>>;
  /** Suggested rules waiting for a person. */
  suggestions_open?: number;
  approved_at: string | null;
  approved_by: string;
  last_forward_at: string | null;
  last_error: string | null;
  last_test: IntakeTest | null;
  rules: number;
  forwarded_today: number;
  watch_today: number;
  /** The Cargora mailboxes its active rules copy into. */
  forward_to: string[];
}

export interface IntakeRule {
  id: string;
  source_id: string;
  destination_mailbox_id: string;
  destination_email: string | null;
  name: string;
  must_contain: string[];
  any_of: string[];
  never_if: string[];
  senders_allowed: string[];
  senders_blocked: string[];
  to_contains: string[] | null;
  body_contains: string[] | null;
  has_attachment: boolean;
  attachment_name_contains: string[] | null;
  attachment_types: string[] | null;
  priority: number;
  active: boolean;
  // "Every mail in this thread is a new pre-alert": on since this moment (null = off)
  each_mail_new_from?: string | null;
  // sent when saving: switch it on / off (the server records the moment)
  each_mail_new?: boolean;
  /** Its own approval: off (switched off), new (never approved), approved, changed (edited since its approval). */
  approval?: RuleApproval;
  /** The copy that forwards today (null = never approved). */
  approved_version?: Record<string, unknown> | null;
  /** For a changed rule: the Cargora mailbox its approved copy forwards to. */
  approved_destination_email?: string | null;
  approved_at?: string | null;
  approved_by?: string;
  /** Mails it matched while waiting for approval. */
  waiting_mails?: number;
  /** Where it came from ("AI suggestion, approved by ... on ..."); "" = made by hand. */
  origin?: string;
  /** The last mail it took; quiet = approved, and no mail for 30 days (a clean-up candidate). */
  last_match_at?: string | null;
  quiet?: boolean;
}

export type RuleApproval = "off" | "new" | "approved" | "changed";

export const ATTACHMENT_TYPES = ["pdf", "excel", "word", "image", "zip"] as const;

export type IntakeRuleInput = Omit<IntakeRule, "id" | "destination_email" | "each_mail_new_from" | "approval" | "approved_version"
  | "approved_destination_email" | "approved_at" | "approved_by" | "waiting_mails" | "origin" | "last_match_at" | "quiet">;

export type ShipmentCheck = "off" | "watch" | "on";
export type AiCheck = "off" | "watch" | "on";
export type AiAnswer = "yes" | "no" | "unsure";

export interface IntakeLog {
  id: string;
  source_id: string;
  uid: number | null;
  sender: string;
  subject: string;
  rule_name: string;
  // "repeat" = a reply to a mail already sent on for this shipment, held so one thread makes one job;
  // "waiting" = matched only by a rule that waits for approval - forwarded when that rule is approved
  decision: "forwarded" | "watch" | "waiting" | "skipped" | "repeat" | "error";
  reason: string;
  /** Shipment check: same_number (held), would_hold (Watch), new_number (possible missed pre-alert). */
  flag?: "" | "same_number" | "would_hold" | "new_number";
  /** AI check: yes / no / unsure ("" = not asked), and its reason. */
  ai_answer?: "" | AiAnswer;
  ai_note?: string;
  destination_email: string;
  created_at: string;
}

export async function listSources(tenantId?: string): Promise<IntakeSource[]> {
  const { data } = await apiClient.get<IntakeSource[]>("/mail-intake/sources", { params: tenantId ? { tenant_id: tenantId } : {} });
  return data;
}
/** The shipment types a customer mailbox can carry (the server accepts every template mode). */
export const SHIPMENT_TYPES = ["Air Import", "Air Export", "Sea Import", "Sea Export"];
/** A mailbox that gets more than one kind: each rule names its own Cargora mailbox (any shipment type). */
export const SEVERAL = "Several";
export const SEVERAL_LABEL = "Several (each rule says where)";

/** A Cargora mailbox rules can copy into, with its template and that template's shipment type. */
export interface IntakeDestination { id: string; email: string; tenant_id: string; group_id: string | null;
  group_name: string | null; shipment_type: string | null }
export async function listDestinations(tenantId?: string): Promise<IntakeDestination[]> {
  const { data } = await apiClient.get<IntakeDestination[]>("/mail-intake/destinations", { params: tenantId ? { tenant_id: tenantId } : {} });
  return data;
}

export async function addSource(tenantId: string, email: string, appPassword: string,
  opts: { name?: string; shipment_type: string; mode?: IntakeMode; check_every_minutes?: number; start_from?: string | null }): Promise<IntakeSource> {
  const { data } = await apiClient.post<IntakeSource>("/mail-intake/sources", { tenant_id: tenantId, email, app_password: appPassword, ...opts });
  return data;
}
export async function updateSource(id: string, patch: { name?: string; mode?: IntakeMode; app_password?: string; check_every_minutes?: number;
  start_from?: string; clear_start?: boolean; shipment_type?: string; shipment_check?: ShipmentCheck;
  ai_check?: AiCheck; checks_from?: string; reply_needs_invoice?: boolean; ignore_list?: string[] }): Promise<IntakeSource> {
  const { data } = await apiClient.patch<IntakeSource>(`/mail-intake/sources/${id}`, patch);
  return data;
}
export interface IgnoreTestRow { at: string; sender: string; subject: string; decision: string; rule: string; why: string }
export interface IgnoreTest {
  days: number; looked: number; would_ignore: number; by_entry: Record<string, number>;
  /** Mails the list would have stopped that WERE sent on to Cargora - check each is not a real pre-alert. */
  was_sent_on: IgnoreTestRow[];
  examples: IgnoreTestRow[];
}
/** Read-only: what this ignore list would have stopped in the mailbox's log of the last days. */
export async function testIgnoreList(id: string, ignoreList: string[], days = 30): Promise<IgnoreTest> {
  const { data } = await apiClient.post<IgnoreTest>(`/mail-intake/sources/${id}/ignore-test`, { ignore_list: ignoreList, days });
  return data;
}
export async function deleteSource(id: string): Promise<void> {
  await apiClient.delete(`/mail-intake/sources/${id}`);
}
export async function checkNow(id: string): Promise<Record<string, number>> {
  const { data } = await apiClient.post<Record<string, number>>(`/mail-intake/sources/${id}/check`);
  return data;
}
export interface IntakeRecheck { cleared: number; checked: Record<string, number> | null; error?: string }
/** Re-check from a time: today's rules again over the mail since then (skipped ones too); forwarded mails are never copied twice. */
export async function recheck(id: string, sinceIso: string): Promise<IntakeRecheck> {
  const { data } = await apiClient.post<IntakeRecheck>(`/mail-intake/sources/${id}/recheck`, { since: sinceIso });
  return data;
}
export async function testPast(id: string, days: number): Promise<void> {
  await apiClient.post(`/mail-intake/sources/${id}/test`, null, { params: { days } });
}
export async function listRules(sourceId: string): Promise<IntakeRule[]> {
  const { data } = await apiClient.get<IntakeRule[]>("/mail-intake/rules", { params: { source_id: sourceId } });
  return data;
}
export async function addRule(rule: IntakeRuleInput): Promise<IntakeRule> {
  const { data } = await apiClient.post<IntakeRule>("/mail-intake/rules", rule);
  return data;
}
export async function updateRule(id: string, patch: Partial<IntakeRuleInput>): Promise<IntakeRule> {
  const { data } = await apiClient.patch<IntakeRule>(`/mail-intake/rules/${id}`, patch);
  return data;
}
export async function deleteRule(id: string): Promise<void> {
  await apiClient.delete(`/mail-intake/rules/${id}`);
}
export async function listLog(sourceId: string, decision?: string, q?: string, period?: { since?: string; until?: string },
  flag?: string, ai?: string): Promise<IntakeLog[]> {
  const { data } = await apiClient.get<IntakeLog[]>("/mail-intake/log", { params: { source_id: sourceId, decision: decision || undefined, q: q || undefined,
    since: period?.since, until: period?.until, flag: flag || undefined, ai: ai || undefined } });
  return data;
}

/** The master switch: Mail intake on / off for every customer mailbox at once. */
export interface IntakeSwitch { on: boolean; changed_by: string; changed_at: string | null; every_minutes: number }
export const CHECK_EVERY_CHOICES = [1, 3, 5, 10, 15, 30, 60] as const;

export async function getSwitch(): Promise<IntakeSwitch> {
  return (await apiClient.get<IntakeSwitch>("/mail-intake/switch")).data;
}

export async function setSwitch(on: boolean): Promise<IntakeSwitch> {
  return (await apiClient.put<IntakeSwitch>("/mail-intake/switch", { on })).data;
}

export interface IntakeApproval {
  source: string; mode: IntakeMode; start_from: string | null; check_every_minutes: number | null;
  state: IntakeSource["approval"]; approved_at: string | null; approved_by: string;
  rules: IntakeRule[];
  test: { at: string; days: number; inbox: number; would_forward: number; manual: number; manual_caught: number; forward_not_manual: number } | null;
}

export async function getApproval(id: string): Promise<IntakeApproval> {
  return (await apiClient.get<IntakeApproval>(`/mail-intake/sources/${id}/approval`)).data;
}

/** Approve every rule waiting for approval and switch the mailbox On; forwardWaiting also forwards their held mails. */
export async function approve(id: string, forwardWaiting = false): Promise<IntakeSource> {
  return (await apiClient.post<IntakeSource>(`/mail-intake/sources/${id}/approve`, { forward_waiting: forwardWaiting })).data;
}

export interface RuleApproveResult {
  rule: string; forwarded: number; discarded: number; error: string | null; left: number;
  rule_out: IntakeRule; source: IntakeSource;
}

/** Approve one rule as it stands; the other rules keep forwarding as before. forwardWaiting = also forward the
 * mails it matched while it waited (false = they are not forwarded). */
export async function approveRule(id: string, forwardWaiting: boolean): Promise<RuleApproveResult> {
  return (await apiClient.post<RuleApproveResult>(`/mail-intake/rules/${id}/approve`, { forward_waiting: forwardWaiting })).data;
}

// ------------------------------------------------------------------ Gap check (ERP jobs vs Cargora jobs)

export type GapReason = "no_number" | "not_in_mailbox" | "skipped" | "watch" | "waiting" | "repeat" | "error"
  | "forwarded_no_job" | "forwarded_late";

export interface GapMail {
  log_id: string; source_id: string; source_email: string; decision: IntakeLog["decision"]; rule_name: string;
  reason: string; subject: string; sender: string; at: string | null; destination_email: string;
}

export interface GapRow {
  erp_job_no: string; job_date: string | null; branch: string; party_name: string; customer: string;
  hawb: string; mawb: string; pending_for: string;
  in_cargora: boolean; matched_by: "" | "job_no" | "hawb" | "mail";
  job: { id: string; reference: string; status: string } | null;
  /** Why it is not in Cargora ("" when it is). */
  reason: "" | GapReason;
  /** The number the mail was found by. */
  found_by: "" | "hawb" | "mawb";
  mail: GapMail | null;
  mails_found?: number;
  /** For a forwarded mail with no job: what the email puller decided. */
  puller: { verdict: string; note: string } | null;
}

export interface GapTotals {
  erp: number; in_cargora: number; missing: number; erp_with_hawb: number;
  matched_by: Record<string, number>; reasons: Record<string, number>;
  by_importer: { name: string; erp: number; cargora: number; missing: number }[];
  by_day: { day: string; erp: number; cargora: number; missing: number }[];
  mailboxes?: string[]; mails_read?: number;
}

export interface GapRun {
  id: string; tenant_id: string; shipment_type: string; branch: string; date_from: string; date_to: string;
  source_ids: string[]; run_by: string; created_at: string | null; totals: GapTotals; rows?: GapRow[];
}

export interface GapOptions {
  shipment_types: string[]; branches: string[]; latest_job_date: string | null; register_read_at: string | null;
  hawb_last_7_days: { shipment_type: string; jobs: number; with_hawb: number }[];
  mailboxes: { id: string; email: string; name: string; shipment_type: string | null; mode: IntakeMode }[];
}

export async function gapOptions(tenantId: string): Promise<GapOptions> {
  return (await apiClient.get<GapOptions>("/mail-intake/gap-check/options", { params: { tenant_id: tenantId } })).data;
}

export async function runGapCheck(body: { tenant_id: string; shipment_type: string; date_from: string; date_to: string;
  branch?: string; source_ids?: string[] }): Promise<GapRun> {
  return (await apiClient.post<GapRun>("/mail-intake/gap-check", body)).data;
}

export async function gapRuns(tenantId: string): Promise<GapRun[]> {
  return (await apiClient.get<GapRun[]>("/mail-intake/gap-check/runs", { params: { tenant_id: tenantId } })).data;
}

export async function gapRun(id: string): Promise<GapRun> {
  return (await apiClient.get<GapRun>(`/mail-intake/gap-check/runs/${id}`)).data;
}

/** Forward now one mail the rules did not forward, into one of the customer's Cargora mailboxes. */
export async function forwardNow(logId: string, destinationMailboxId: string): Promise<{ forwarded: number; destination_email: string }> {
  return (await apiClient.post(`/mail-intake/log/${logId}/forward`, { destination_mailbox_id: destinationMailboxId })).data;
}

export interface SuggestedRule { source_id: string; subject: string; sender: string; name: string;
  senders_allowed: string[]; must_contain: string[] }

export async function suggestRule(logId: string): Promise<SuggestedRule> {
  return (await apiClient.get<SuggestedRule>(`/mail-intake/log/${logId}/suggest-rule`)).data;
}

/** A rule Cargora suggests from 3+ pre-alerts the AI said yes to (or people forwarded by hand). */
export interface RuleSuggestionTestRow { log_id: string; sender: string; subject: string; decision: string; at: string | null; ai_note?: string }
export interface RuleSuggestion {
  id: string; source_id: string; name: string;
  senders_allowed: string[]; must_contain: string[]; never_if: string[];
  destination_mailbox_id: string | null; destination_email: string | null;
  examples: { log_id: string; sender: string; subject: string; at: string | null; by: string }[];
  /** The last 14 days of the log: what it would take, how many were not forwarded, the ones the AI said no to. */
  test: { days?: number; at?: string; matches?: number; already_forwarded?: number; new?: number;
    ai_no?: RuleSuggestionTestRow[]; examples?: RuleSuggestionTestRow[] };
  status: "open" | "approved" | "rejected"; rule_id: string | null; decided_by: string; decided_at: string | null; created_at: string;
}
export type SuggestionChanges = { destination_mailbox_id?: string; must_contain?: string[]; never_if?: string[] };

export async function listSuggestions(sourceId: string, status = "open"): Promise<RuleSuggestion[]> {
  return (await apiClient.get<RuleSuggestion[]>(`/mail-intake/sources/${sourceId}/suggestions`, { params: { status } })).data;
}
export async function testSuggestion(id: string, changes?: SuggestionChanges): Promise<RuleSuggestion> {
  return (await apiClient.post<RuleSuggestion>(`/mail-intake/suggestions/${id}/test`, changes ?? {})).data;
}
export async function approveSuggestion(id: string, changes?: SuggestionChanges): Promise<IntakeRule> {
  return (await apiClient.post<IntakeRule>(`/mail-intake/suggestions/${id}/approve`, changes ?? {})).data;
}
export async function rejectSuggestion(id: string): Promise<RuleSuggestion> {
  return (await apiClient.post<RuleSuggestion>(`/mail-intake/suggestions/${id}/reject`)).data;
}
