// What /api/v1/operator/app/* returns (app/api/v1/operator_app.py).
export type Counts = { igm: number; inward: number; port: number; cfs: number; no_be: number; attention: number };

export type AlertItem = {
  id: string;
  kind: string;
  title: string;
  body: string;
  shipment_id: string | null;
  erp_job_no: string;
  status: string;
  at: string;
};

export type Home = {
  name: string;
  role: string;
  sees_all: boolean;
  tracking_on: boolean;
  counts: Counts;
  total: number;
  alerts: AlertItem[];
};

export type ShipmentItem = {
  id: string;
  erp_job_no: string;
  party_name: string;
  mbl_no: string;
  hbl_no: string;
  eta: string | null;
  stage: string;
  group: string;
  igm_no: string;
  igm_date: string | null;
  line_no: string;
  be_no: string;
  needs_be: boolean;
  last_checked_at: string | null;
  be_status: string;
  erp_status: string;
  containers: string[];
};

export type Shipments = { tracking_on: boolean; total: number; items: ShipmentItem[] };

// The To do list (GET /operator/app/todo): jobs Cargora put into the ERP, checklist not sent yet.
export type TodoJob = {
  id: string; reference: string; erp_job_no: string; client: string; stream: string; branch: string;
  invoice_no: string; bl_no?: string; bl_label?: string; in_erp_at: string | null; created_at: string | null; checklist_sent_at: string | null;
  owner: string; mine?: boolean; reason?: string;
  // The job's status word exactly as the website shows it ("AI - ERP Submitted", "Failed", "GK1 Review"...)
  status?: string;
  tab?: string;      // the Jobs tab it is in: failed | submitted | review
};
// A manager's view: one row per operator (and "No owner"), busiest first.
export type TeamRow = { owner: string; todo: number; sent_today: number; oldest_in_erp_at: string | null };
export type Today = {
  received: number; in_erp: number; todo: number; needs_you: number; on_the_way: number; sent_today: number;
  no_owner?: number;
};
export type MyWorkRule = { clients: string[]; branches: string[]; streams: string[] };
export type Todo = {
  todo: TodoJob[]; needs_you: TodoJob[]; on_the_way?: TodoJob[]; sent_today: TodoJob[]; sees_all: boolean; team?: TeamRow[];
  name?: string; role?: string; today?: Today; my_work?: MyWorkRule & { chosen: boolean };
  gaps?: Gap[];
  // The Jobs tab (19 Dec 2026): every job not sent yet, newest mail first, with the tab counts.
  jobs?: TodoJob[]; counts?: { all: number; failed: number; submitted: number; review: number };
};
// A Shipment Type at a branch no operator follows (partly = only for some clients) - managers only.
export type Gap = { stream: string; branch: string; partly: boolean };
export type TeamWork = { operators: (MyWorkRule & { id: string; name: string; chosen: boolean })[]; gaps: Gap[] };
// My work (GET /operator/app/my-work): what I follow; nothing chosen = my login's Shipment Types.
export type MyWork = MyWorkRule & { chosen: boolean; can_pick: boolean; options: { streams: string[]; branches: string[] } };

// Help - tickets to Axiora's support team (GET /customer/tickets). The company sees its own
// tickets, our replies and status changes - never our internal notes.
export type TicketStatus = "open" | "in_progress" | "fixed";
export type TicketPriority = "blocker" | "critical" | "high" | "medium" | "low";
// The ticket's job, found by whatever number was given (job no., ERP job no., BL / AWB or invoice no.).
export type HelpJob = { reference: string; erp_job_no: string; bl_label: string; bl_no: string };
export type HelpTicket = {
  id: string; key: string; kind: "defect" | "requirement"; title: string; details: string; status: TicketStatus;
  job_ref: string; raised_by: string; mine: boolean; created_at: string; updated_at: string; fixed_at: string | null;
  archived?: boolean;   // Fixed a week ago or more, or archived by the support team
  job?: HelpJob | null; // null: no job given, or the number matched none of the company's jobs
};
export type HelpList = { items: HelpTicket[]; counts: Record<TicketStatus, number>; archived_count?: number };
export type HelpEntry = {
  id: string; kind: "created" | "status" | "reply" | "comment"; text: string; by: string; at: string;
  to_status?: TicketStatus;
};
export type HelpDetail = HelpTicket & {
  thread: HelpEntry[];
  files: { id: string; file_name: string; content_type: string; size: number; user_name: string; created_at: string }[];
};
export type HelpDraft = {
  kind: "defect" | "requirement"; title: string; details: string; priority: TicketPriority; module: string;
  job_ref: string; job: { id?: string; reference: string; status?: string; found: boolean } | null;
};
export type HelpTurn = { reply: string; ready: boolean; draft: HelpDraft; similar: { id: string; key: string; title: string; status: TicketStatus }[] };
export const TICKET_STATUS_LABEL: Record<TicketStatus, string> = { open: "Open", in_progress: "In Progress", fixed: "Fixed" };
export const TICKET_STATUS_TONE: Record<TicketStatus, "amber" | "blue" | "green"> = { open: "amber", in_progress: "blue", fixed: "green" };
