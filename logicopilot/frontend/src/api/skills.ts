import { apiClient } from "./client";

/** Skill Studio (backend: api/v1/skills.py, app/core/skill_library.py) - Super Admin only.
 *  Teach Cargora by voice or text; rules are kept as drafts, then approved or retired. */
export type ScopeKind = "universal" | "customer" | "erp";
export type RuleStatus = "draft" | "approved" | "paused" | "retired";
export type AppliesIn = "cargora" | "erp";
/** The level a skill is shown under: its narrowest part (backend: skill_scope.level). */
export type SkillLevel = "trade" | "import_export" | "stream" | "tenant" | "importer";

export interface Condition { field: string; op: string; value: string | number | string[] | null }
export interface RuleThen { field?: string; value?: string; check?: string; only_if_empty?: boolean }

export interface SkillItem {
  id: string; key: string; name: string; description: string; status: "active" | "proposed";
  rules: Partial<Record<RuleStatus | "builtin", number>>;   // "builtin": read-only built-in skills
}
export interface SkillSetItem { id: string; key: string; name: string; description: string; skills: SkillItem[] }
export interface SkillMeta {
  rule_types: Record<string, string>; ops: string[]; fields: Record<string, string>; streams: string[];
  customers: { id: string; name: string }[];
}
export interface RuleCard {
  skill_id: string | null; skill_key?: string; skill_name?: string | null;
  proposed_skill: { set_key: string; name: string; description: string } | null;
  rule_type: string; title: string; plain: string; when: Condition[]; then: RuleThen;
  scope_kind: ScopeKind; tenant_id?: string | null; applies_in: AppliesIn; erp_name: string | null;
  stream: string; party_name: string; job_field?: string; job_field_display?: string; example_job_id?: string | null;
  template_id?: string | null; template_name?: string; page_key?: string; page_name?: string; erp_screen?: string;
  where_done?: boolean;
  applies_to?: string; priority?: number; confidence?: number; unknown_fields?: string[];
}
export interface Understood { note_id: string; english: string; questions: string[]; rules: RuleCard[] }
export interface SkillRule {
  id: string; skill_id: string; skill_name: string; note_id: string | null; rule_type: string; title: string;
  plain: string; when: Condition[]; then: RuleThen; scope_kind: ScopeKind; tenant_id: string | null;
  tenant_name: string; applies_in: AppliesIn; erp_name: string | null; stream: string; party_name: string;
  direction: string; mode: string; level: SkillLevel; specificity: number; updated_at: string | null; origin: SkillOrigin | "builtin";
  job_field: string; job_field_display: string; example_job_id: string | null;
  template_id: string | null; template_name: string; page_key: string; page_name: string; erp_screen: string;
  tested_at: string | null; test_result: TestResult | null; testable: boolean; untestable_reason: string;
  example?: { job_id: string; reference: string; value: string | null } | null;
  applies_to: string; priority: number; status: RuleStatus;
  active: boolean;           // the skill's own switch: false = neither applied nor checked on jobs
  /** Phase 7: checks against the ERP's final values (right / wrong / waiting) and times applied. */
  use?: { right: number; wrong: number; waiting: number; applied: number; jobs?: number; last_at?: string | null };
  customer_applying?: boolean;
  /** A paused skill's proposed fix (backend app/core/skill_fix.py); only an open one is sent. */
  proposal?: SkillProposal | null;
  /** Plain wording written by the AI (or an admin) - display only; title / when / then stay as they are. */
  simple?: SkillSimple | null;
  /** Built-in skills only (GET /skills/builtin): a rule Cargora already follows, read-only -
   *  where it lives (a template setting or a code file:line). Never stored, never applied. */
  builtin?: { source: "code" | "template"; where: string };
  taught_by_name: string; approved_by_name: string | null; created_at: string | null;
  note?: { source: "voice" | "text" | "erp"; transcript: string; english: string; has_audio: boolean } | null;
}

export const getLibrary = () => apiClient.get<{ sets: SkillSetItem[] }>("/skills/library").then((r) => r.data.sets);
export const getMeta = () => apiClient.get<SkillMeta>("/skills/meta").then((r) => r.data);
export const sendVoice = (blob: Blob, filename: string) => {
  const form = new FormData();
  form.append("file", blob, filename);
  return apiClient.post<{ note_id: string; transcript: string; english: string; language: string }>("/skills/teach/voice", form, { timeout: 180000 })
    .then((r) => r.data);
};
export const translate = (text: string) =>
  apiClient.post<{ english: string; language: string }>("/skills/teach/translate", { text }, { timeout: 90000 }).then((r) => r.data);
/** `text` is the English the rules are built from; `original` what was said, in any language. */
export const understand = (text: string, original: string, note_id: string | null, customer_id: string | null) =>
  apiClient.post<Understood>("/skills/teach/understand", { text, original, note_id, customer_id }, { timeout: 180000 })
    .then((r) => r.data);
export const saveRules = (note_id: string | null, cards: RuleCard[]) =>
  apiClient.post<{ rules: SkillRule[] }>("/skills/rules", { note_id, cards }).then((r) => r.data.rules);
export const listRules = (params: { skill_id?: string; status?: string }) =>
  apiClient.get<{ rules: SkillRule[] }>("/skills/rules", { params }).then((r) => r.data.rules);
/** Read-only built-in skills: the template settings and code rules Cargora already follows. */
export const listBuiltin = () =>
  apiClient.get<{ rules: SkillRule[]; error?: string }>("/skills/builtin").then((r) => r.data.rules);
export const setRuleActive = (id: string, active: boolean) =>
  apiClient.put<{ id: string; active: boolean }>(`/skills/rules/${id}/active`, { active }).then((r) => r.data);
export const deleteRule = (id: string) =>
  apiClient.delete<{ deleted: string; checks: number; applied_jobs: number }>(`/skills/rules/${id}`).then((r) => r.data);
export const patchRule = (id: string, body: Partial<SkillRule>) =>
  apiClient.patch<SkillRule>(`/skills/rules/${id}`, body).then((r) => r.data);
export const audioUrl = (noteId: string) => `${apiClient.defaults.baseURL}/skills/notes/${noteId}/audio`;

export interface JobFieldOption { label: string; display: string; where: string }
export interface JobOption { id: string; reference: string; template: string; stream: string; created_at: string | null }
export const searchParties = (customer_id: string | null, q: string, template_id?: string | null) =>
  apiClient.get<{ names: string[] }>("/skills/parties", { params: { customer_id: customer_id || undefined, q, template_id: template_id || undefined } }).then((r) => r.data.names);
export const getJobFields = (customer_id: string, stream: string) =>
  apiClient.get<{ fields: JobFieldOption[] }>("/skills/job-fields", { params: { customer_id, stream } }).then((r) => r.data.fields);
export const searchJobs = (customer_id: string, q: string, stream: string) =>
  apiClient.get<{ jobs: JobOption[] }>("/skills/jobs", { params: { customer_id, q, stream } }).then((r) => r.data.jobs);
export interface TemplateOption { id: string; name: string; stream: string; status: string; documents: number; custom_fields: number; erp_scripts: string[] }
export interface TemplatePage { key: string; name: string; kind: string; fields: { label: string; display: string; code: string; asked: boolean }[] }
export interface TemplateDetail {
  id: string; name: string; stream: string; status: string; entry_mode: string; erp_scripts: string[];
  pages: TemplatePage[]; erp_screens: { name: string; script: string }[];
}
export const getTemplates = (customer_id: string) =>
  apiClient.get<{ templates: TemplateOption[] }>("/skills/templates", { params: { customer_id } }).then((r) => r.data.templates);
export const getTemplate = (id: string) => apiClient.get<TemplateDetail>(`/skills/templates/${id}`).then((r) => r.data);
export interface TestLine { job_id: string; reference: string; importer: string; now: string; rule: string; verdict: "agrees" | "differs" | "fills" | "keeps"; example: boolean }
/** keeps: the skill is used only when the documents leave the field empty, and this job has a value
 *  (kept). whole_stream: the skill covers every template of its stream (tested on all of them). */
export interface TestResult { testable: boolean; reason?: string; checked?: number; matched?: number; agrees?: number; differs?: number; fills?: number;
  keeps?: number; only_if_empty?: boolean; whole_stream?: boolean; lines?: TestLine[] }
export const testRule = (id: string) =>
  apiClient.post<{ result: TestResult; rule: SkillRule }>(`/skills/rules/${id}/test`, null, { timeout: 60000 }).then((r) => r.data);

/** Phase 7 - apply approved skills to a customer's ERP Excel (off = preview only). */
/** created = taught by a person; learned = suggested by Cargora from ERP corrections, then approved. */
export type SkillOrigin = "created" | "learned";
export interface ApplyKind { enabled: boolean; approved: number; paused: number; right: number; wrong: number; applied: number }
export interface ApplyCustomer { id: string; name: string; created: ApplyKind; learned: ApplyKind;
  /** My Skills: the customer's own Tenant Admin sees, tests, approves and applies its skills. */
  customer_access: boolean;
  /** Skills from Checklists: the customer's menu to compare its jobs with the final ERP checklists. */
  checklist_skills: boolean;
  /** The ERP script that downloads a job's latest checklist (no login steps; runs on the branch login). */
  checklist_script_id: string | null;
  checklist_scripts: { id: string; name: string; branch_field: string; action: string }[] }
export interface LearningState {
  on: boolean; changed_by: string; changed_at: string | null; hours: string; batch: number;
  last_run: { kind: string; status: string; counts: Record<string, number>; at: string | null } | null;
  every_minutes: number;
  schedule: LearningSchedule;
  current: LearningRun | null;            // a Run now request, or a run going now
  last_learning_run: LearningRun | null;  // the last finished learning run (night or Run now)
}
export interface ApplyOverview { learning: LearningState; customers: ApplyCustomer[]; trade_wide_approved: Record<SkillOrigin, number>; watch: { last: number; min_checks: number; min_accuracy: number } }
export const getApply = () => apiClient.get<ApplyOverview>("/skills/apply").then((r) => r.data);
/** The learning run's schedule (Skill Studio > Switches). Hours are India time; from > to runs across
 *  midnight. streams: stream -> days after sending (left out = not learned). */
export interface LearningSchedule {
  from_hour: number; to_hour: number; every_minutes: number; batch: number; streams: Record<string, number>; saved: boolean;
  branches: string[];          // ERP job-number branch codes (BLR, MAA, ...); empty = every branch (shared, before 5 Dec)
  stream_branches?: Record<string, string[]>;   // a shipment type's own branches ([] = every branch); missing = `branches`
  sent_from: string; sent_to: string;   // jobs sent to the ERP between these dates (YYYY-MM-DD); "" = the last 14 days
  windows: number;             // parallel ERP windows on the one login (1-4, default 3; daytime at most 2)
  daytime_run_now: boolean;    // Run now allowed outside the learning hours (testing); off = nights only
  customers?: Record<string, LearningCustomerPlan>;   // L4: per customer; never saved = every customer daily
  available_customers?: LearningCustomer[];
  lanes?: LearningLane[];
  borrowed_lanes?: boolean;    // L5: may learning borrow other ERP logins in their quiet hours (off by default)
  continuous?: boolean;        // Step 2: a night run works through every due job (one login per shipment type); default on
  branch_lanes?: boolean;      // Step 4: the branch logins download too, from their saved session (off by default)
  branch_codes?: Record<string, string>;   // branch name -> job-number code, beside the built-in ones
  waiting?: { jobs: number | null; first: string[]; oldest_days: number | null };
  tonight?: { since: string; downloaded: number | null; failed: number | null };   // since the learning hours last started
  available_streams: { stream: string; on: boolean; wait_days: number; supported: boolean; note: string; branches?: string[] }[];
  available_branches: { branch: string; jobs: number; on: boolean; by_stream?: Record<string, number> }[];
}
export type LearningCadence = "daily" | "weekly" | "off";
export interface LearningCustomerPlan { cadence: LearningCadence; weekday: number }   // weekday 0 = Monday ... 6 = Sunday
/** A customer on the learning schedule: how often it is learned, how far back its next run looks
 *  ("since the last run", 14-45 days), and whether tonight is its night. */
export interface LearningCustomer extends LearningCustomerPlan { id: string; name: string; since_days: number; tonight: boolean }
/** One ERP login learning uses (a lane). Its login stays in the server's .env. */
export interface LearningLane {
  id: string; kind: "own" | "borrowed" | "branch"; label: string; branch: string;
  login_set: boolean | null;                 // null = not known on the website server (kept on the ERP server)
  hours: string; weekdays: number[];        // a borrowed lane's own hours and nights (empty = every night)
  used_now: boolean; why_not: string;       // e.g. "borrowing is off", "outside its hours", "... a branch login ..."
}
export const setLearningSchedule = (s: Pick<LearningSchedule, "from_hour" | "to_hour" | "every_minutes" | "batch" | "streams" | "branches" | "stream_branches" | "sent_from" | "sent_to" | "windows" | "daytime_run_now"> & { customers?: Record<string, LearningCustomerPlan>; borrowed_lanes?: boolean; continuous?: boolean; branch_lanes?: boolean }) =>
  apiClient.put<LearningSchedule>("/skills/learning/schedule", s).then((r) => r.data);
/** One learning run (night schedule or Run now) - app/core/erp_learning_scheduler.py. */
export interface LearningRun {
  id: string; status: "requested" | "running" | "done" | "failed" | "skipped"; trigger: "night" | "manual" | "";
  by: string; limit: number | null; stream?: string; counts: Partial<Record<"due" | "pulled" | "compared" | "suggested", number>>;
  error: string; requested_at: string | null; started_at: string | null; finished_at: string | null;
  /** "queue": its jobs went through the Redis learning queue (L2); resumed = times a restart was survived. */
  engine?: "classic" | "queue"; resumed?: number;
  progress?: { step: "sent" | "login" | "download" | "compare" | "suggest" | "resuming"; done?: number; total?: number; job?: string;
    jobs?: string[]; at?: string; results?: { job: string; ok: boolean; error: string; seconds?: number }[] } | null;
  result?: { due?: { job_no: string; age_days: number; sent?: string }[]; pulls?: { mode: string; error: string; jobs: { job_no: string; error: string; snapshot: string }[] }[]; skipped?: string } | null;
}
export const runLearningNow = (limit: number, stream = "") => apiClient.post<LearningRun>("/skills/learning/run-now", { limit, stream }).then((r) => r.data);
/** Jobs ready to learn from now with the saved schedule: the total (streams ticked) and per stream. */
export interface LearningEligible {
  total: number; streams: { stream: string; jobs: number; on: boolean; supported: boolean; branches?: string[] }[];
  branches: string[]; sent_from: string; sent_to: string; checked_at: string;
}
export const getLearningEligible = () => apiClient.get<LearningEligible>("/skills/learning/eligible").then((r) => r.data);
export const getLearningRuns = () => apiClient.get<{ runs: LearningRun[] }>("/skills/learning/runs").then((r) => r.data.runs);
export const setLearning = (on: boolean) =>
  apiClient.put<{ on: boolean; changed_by: string; changed_at: string }>("/skills/learning", { on }).then((r) => r.data);
export const setChecklistScript = (tenantId: string, scriptId: string | null) =>
  apiClient.put<{ id: string; checklist_script_id: string | null }>(`/skills/checklist-script/${tenantId}`, { script_id: scriptId }).then((r) => r.data);
export const applyAllOff = () => apiClient.post<{ switched_off: number }>("/skills/apply/all-off").then((r) => r.data);
export const setApply = (tenantId: string, kind: SkillOrigin | "customer" | "checklist", enabled: boolean) =>
  apiClient.put<{ id: string; kind: SkillOrigin | "customer" | "checklist"; enabled: boolean }>(`/skills/apply/${tenantId}`, { enabled, kind }).then((r) => r.data);
/** A field learning never makes a skill of (e.g. IGM Date, filled later from tracking) - GET/POST/DELETE /skills/not-for-skills. */
export interface SkipField {
  id: string; job_field: string; standard_field: string; customer: string; template: string;
  scope: "all" | "customer" | "template"; reason: string; set_by: string; at: string | null;
}
export const getSkipFields = () => apiClient.get<SkipField[]>("/skills/not-for-skills").then((r) => r.data);
export const markNotForSkills = (b: { rule_id?: string; job_field?: string; scope: SkipField["scope"]; reason?: string }) =>
  apiClient.post<SkipField & { retired: number; approved_left: number }>("/skills/not-for-skills", b).then((r) => r.data);
export const unmarkNotForSkills = (id: string) => apiClient.delete<{ deleted: string }>(`/skills/not-for-skills/${id}`).then((r) => r.data);

/** A paused skill's proposed fix: code (one clear value) or AI (value, narrower importer, or retire). */
export interface SkillProposal {
  by: "code" | "ai"; action: "change_value" | "narrow" | "retire"; value: string; party_name: string; plain?: string;
  reason: string; at: string; right: number; checked: number; status: "open" | "used" | "dismissed";
  examples?: { job: string; importer: string; skill: string; final: string; verdict: string }[];
}
export const decideProposal = (id: string, use: boolean) =>
  apiClient.post<SkillRule>(`/skills/rules/${id}/proposal`, { use }).then((r) => r.data);
export const proposeFix = (id: string) => apiClient.post<SkillRule>(`/skills/rules/${id}/propose`, null, { timeout: 90000 }).then((r) => r.data);

/** The mailbox Skills notices go out from (Skill Studio > Switches > Mail). The password is never sent back. */
export interface SkillsMail {
  on: boolean; host: string; port: number; user: string; from_addr: string; password_saved: boolean;
  changed_by: string; changed_at: string | null; server_fallback: boolean;
}
export const getSkillsMail = () => apiClient.get<SkillsMail>("/skills/mail").then((r) => r.data);
export const setSkillsMail = (m: { on: boolean; host: string; port: number; user: string; from_addr: string; password?: string }) =>
  apiClient.put<SkillsMail>("/skills/mail", m).then((r) => r.data);
export const testSkillsMail = () => apiClient.post<{ sent_to: string; via: string }>("/skills/mail/test", null, { timeout: 60000 }).then((r) => r.data);

/** "Set by skill" on the job screen: what approved skills set in this job's ERP Excel, and why. */
export interface SkillMark {
  field: string; field_display: string; before: string; value: string; rule_id: string; title: string; plain: string;
  origin: string; party_name: string; verdict: "" | "right" | "wrong"; final: string;
}
export const getSkillMarks = (jobId: string) =>
  apiClient.get<{ marks: SkillMark[] }>(`/jobs/${jobId}/skill-marks`).then((r) => r.data.marks);

/** A skill's plain wording (app/core/skill_text.py): heading, what Cargora does, why, evidence. */
export interface SkillSimple { title: string; what: string; why: string; evidence?: string; by: "ai" | "admin"; edited_by?: string; at?: string }
export type WordingIn = { title: string; what: string; why: string };
export const getRule = (id: string) => apiClient.get<SkillRule>(`/skills/rules/${id}`).then((r) => r.data);
export const editWording = (id: string, w: WordingIn) => apiClient.put<SkillRule>(`/skills/rules/${id}/wording`, w).then((r) => r.data);
export const rewriteWording = (id: string) => apiClient.post<SkillRule>(`/skills/rules/${id}/wording/ai`, null, { timeout: 60000 }).then((r) => r.data);
export const editBuiltinWording = (id: string, w: WordingIn) => apiClient.put<SkillSimple>("/skills/builtin/wording", { id, ...w }).then((r) => r.data);
export const rewriteBuiltinWording = (id: string) => apiClient.post<SkillSimple>("/skills/builtin/wording/ai", { id }, { timeout: 60000 }).then((r) => r.data);
