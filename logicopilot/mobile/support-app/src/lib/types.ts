// Shapes returned by /api/v1/support/app/* (backend app/api/v1/support_app.py).

export type HealthStatus = "ok" | "warning" | "down" | "unknown";

export type Activity = {
  id: string;
  kind: string;
  text: string;
  at: string;
  by: string | null;
  client: string | null;
  job_id: string | null;
  reference: string | null;
  outcome?: string | null;
  outcome_label?: string | null;
};

export type Home = {
  health: {
    status: HealthStatus;
    problems: { key: string; label: string; status: HealthStatus; detail: string }[];
    down: number;
    checked_at: string;
  };
  today: { total_jobs: number; submitted: number; failed: number; delayed: number; pages: number };
  stuck_in_ai: number;
  open_problems: number;
  open_by_kind: Record<string, number>;
  alerts: Activity[];
};

export type LastNote = {
  kind: string;
  outcome: string | null;
  outcome_label: string | null;
  by: string | null;
  at: string;
  text: string;
} | null;

export type Issue = {
  job_id: string;
  reference: string;
  client: string;
  type: string;
  template: string;
  kind: string;
  stage: string;
  reason: string;
  since: string | null;
  age_minutes: number | null;
  first_erp_at: string | null;
  since_first_erp_minutes: number | null;
  can_retry_erp: boolean;
  can_retry_extraction: boolean;
  handled: boolean;
  handled_note: string | null;
  issue_key: string;
  issue_title: string;
  known_fix: string | null;
  last_note: LastNote;
};

export type JobDetail = {
  job_id: string;
  reference: string;
  client: string;
  type: string;
  template: string;
  stage: string | null;
  problem: string | null;
  reason: string | null;
  since: string | null;
  age_minutes: number | null;
  handled: boolean;
  can_retry_erp: boolean;
  can_retry_extraction: boolean;
  erp_message: string | null;
  corrections: { field: string; needs: string; example: string; suggest: string; value: string }[];
  issue_key: string | null;
  issue_title: string | null;
  known_fix: string | null;
  timeline: { label: string; at: string }[];
  events: { at: string; status: string; note: string | null }[];
  notes: Activity[];
  erp_failures: { at: string; reason: string; status: string }[];
};

export type KnownGroup = {
  key: string;
  title: string;
  fix: string | null;
  count: number;
  jobs: { job_id: string; reference: string; client: string }[];
};

export const OUTCOMES: { key: string; label: string }[] = [
  { key: "investigating", label: "Investigating" },
  { key: "fixed", label: "Fixed" },
  { key: "customer_informed", label: "Customer informed" },
  { key: "erp_side", label: "ERP side issue" },
  { key: "not_our_issue", label: "Not our issue" },
];

// ------------------------------------------------------------------ Tickets (support_items.py)
export type TicketStatus = "open" | "in_progress" | "fixed";
export type TicketKind = "requirement" | "defect";
export type TicketPriority = "blocker" | "critical" | "high" | "medium" | "low";

export type Ticket = {
  id: string; key: string; number: number; kind: TicketKind; title: string; details: string;
  product: string; module: string; priority: TicketPriority; status: TicketStatus;
  tenant_id: string | null; customer: string; job_id: string | null; job_ref: string;
  assigned_to_id: string | null; assigned_to: string; raised_by: string; due_date: string | null;
  source: string; created_at: string; updated_at: string; fixed_at: string | null;
  from_customer?: boolean;   // raised in the customer's Cargora AI app
  archived?: boolean;        // Fixed and moved to Archived (pressed, or fixed 7+ days ago)
};

export type TicketDetail = Ticket & {
  original_text: string;
  notes: { id: string; kind: string; text: string; from_status: TicketStatus | null; to_status: TicketStatus | null;
    user_name: string; created_at: string; to_customer?: boolean; by_customer?: boolean }[];
  files: { id: string; file_name: string; content_type: string; size: number; user_name: string; created_at: string }[];
  job: { id: string; reference: string; status: string; erp_reason: string } | null;
};

export type TicketList = { items: Ticket[]; counts: Record<TicketStatus, number>; mine_open: number; archived_count?: number };

export type TicketOptions = {
  default_owner_id?: string | null;   // gets a new ticket when nobody is chosen
  people: { id: string; name: string; role: string }[];
  customers: { id: string; name: string }[];
  modules: string[];
  me: string;
};

export type ChatDraft = {
  kind: TicketKind; title: string; details: string; priority: TicketPriority; module: string; product: string;
  tenant_id: string | null; customer: string; job_ref: string;
  job: { id?: string; reference: string; status?: string; found: boolean } | null;
  assigned_to_id: string | null; assigned_to: string;
};

export type ChatTurn = {
  reply: string; ready: boolean; draft: ChatDraft;
  similar: { id: string; key: string; title: string; status: TicketStatus }[];
};

export const STATUS_LABEL: Record<TicketStatus, string> = { open: "Open", in_progress: "In Progress", fixed: "Fixed" };
export const PRIORITY_LABEL: Record<TicketPriority, string> = {
  blocker: "Blocker", critical: "Critical", high: "High", medium: "Medium", low: "Low",
};
export const STATUS_TONE: Record<TicketStatus, "amber" | "blue" | "green"> = { open: "amber", in_progress: "blue", fixed: "green" };
export const PRIORITY_TONE: Record<TicketPriority, "red" | "amber" | "blue" | undefined> = {
  blocker: "red", critical: "red", high: "amber", medium: "blue", low: undefined,
};

export type MailIntake = {
  status: "ok" | "warn" | "down"; last_cycle_at: string | null; last_cycle_stale: boolean;
  mailboxes_total: number; mailboxes_ok: number; mailbox_errors: string[];
  today_received: number; today_jobs: number; today_not_jobs: { key: string; label: string; count: number }[];
  recent_problems: { at: string | null; sender: string; subject: string; reason: string; note: string }[];
  waiting_route: number; waiting_route_since: string | null;
  held_duplicates: number; held_duplicates_since: string | null;
};
