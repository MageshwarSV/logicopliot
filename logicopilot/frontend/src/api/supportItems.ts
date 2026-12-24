import { apiClient } from "./client";

/** Production Support - Tickets (backend: api/v1/support_items.py). */
export type ItemKind = "requirement" | "defect";
export type ItemStatus = "open" | "in_progress" | "fixed";
export type ItemPriority = "blocker" | "critical" | "high" | "medium" | "low";

export interface SupportItem {
  id: string;
  key: string;
  number: number;
  kind: ItemKind;
  title: string;
  details: string;
  product: string;
  module: string;
  priority: ItemPriority;
  status: ItemStatus;
  tenant_id: string | null;
  customer: string;
  job_id: string | null;
  job_ref: string;
  assigned_to_id: string | null;
  assigned_to: string;
  raised_by: string;
  due_date: string | null;
  source: string;
  /** Raised by the customer in the Cargora AI app - they see our replies on it. */
  from_customer: boolean;
  /** Fixed and moved to Archived (pressed, or Fixed more than archive_after_days ago). */
  archived: boolean;
  created_at: string;
  updated_at: string;
  fixed_at: string | null;
}

export interface ItemNote {
  id: string;
  kind: "comment" | "created" | "status" | "assigned" | "edited";
  text: string;
  from_status: ItemStatus | null;
  to_status: ItemStatus | null;
  user_name: string;
  created_at: string;
  /** A reply the customer sees (only on from_customer tickets). */
  to_customer?: boolean;
  /** Written by the customer's own staff. */
  by_customer?: boolean;
}

export interface ItemFile {
  id: string;
  file_name: string;
  content_type: string;
  size: number;
  user_name: string;
  created_at: string;
}

export interface SupportItemDetail extends SupportItem {
  original_text: string;
  notes: ItemNote[];
  files: ItemFile[];
  job: { id: string; reference: string; status: string; erp_reason: string } | null;
}

export interface ItemList {
  items: SupportItem[];
  counts: Record<ItemStatus, number>;
  mine_open: number;
  /** Tickets in Archived for the same filters. */
  archived_count: number;
  archive_after_days: number;
}

export interface ItemOptions {
  people: { id: string; name: string; role: string }[];
  customers: { id: string; name: string }[];
  modules: string[];
  priorities: ItemPriority[];
  kinds: ItemKind[];
  statuses: { key: ItemStatus; label: string }[];
  me: string;
  /** The support manager: gets a new ticket when nobody is chosen (null = it stays with nobody). */
  default_owner_id: string | null;
}

export interface ItemInput {
  kind: ItemKind;
  title: string;
  details?: string;
  product?: string;
  module?: string;
  priority: ItemPriority;
  tenant_id?: string | null;
  job_ref?: string;
  assigned_to_id?: string | null;
  due_date?: string | null;
  source?: "chat" | "form";
  original_text?: string;
}

export interface ChatDraft {
  kind: ItemKind;
  title: string;
  details: string;
  priority: ItemPriority;
  module: string;
  product: string;
  tenant_id: string | null;
  customer: string;
  job_ref: string;
  job: { id?: string; reference: string; status?: string; erp_reason?: string; found: boolean } | null;
  assigned_to_id: string | null;
  assigned_to: string;
}

export interface ChatTurn {
  reply: string;
  ready: boolean;
  draft: ChatDraft;
  similar: { id: string; key: string; title: string; status: ItemStatus }[];
}

export const STATUS_LABEL: Record<ItemStatus, string> = { open: "Open", in_progress: "In Progress", fixed: "Fixed" };
export const KIND_LABEL: Record<ItemKind, string> = { requirement: "Requirement", defect: "Defect" };
export const PRIORITY_LABEL: Record<ItemPriority, string> = {
  blocker: "Blocker", critical: "Critical", high: "High", medium: "Medium", low: "Low",
};

export const listItems = (params: Record<string, string | undefined>) =>
  apiClient.get<ItemList>("/support/items", { params }).then((r) => r.data);
export const itemOptions = () => apiClient.get<ItemOptions>("/support/items/options").then((r) => r.data);
export const getItem = (id: string) => apiClient.get<SupportItemDetail>(`/support/items/${id}`).then((r) => r.data);
export const createItem = (body: ItemInput) => apiClient.post<SupportItem>("/support/items", body).then((r) => r.data);
export const updateItem = (id: string, body: Partial<ItemInput> & { clear?: string[] }) =>
  apiClient.patch<SupportItemDetail>(`/support/items/${id}`, body).then((r) => r.data);
export const setItemStatus = (id: string, status: ItemStatus, comment = "") =>
  apiClient.post<SupportItemDetail>(`/support/items/${id}/status`, { status, comment }).then((r) => r.data);
/** Archive a Fixed ticket now, or bring it back to the Fixed list (archived = false). */
export const archiveItem = (id: string, archived = true) =>
  apiClient.post<SupportItemDetail>(`/support/items/${id}/archive`, { archived }).then((r) => r.data);
export const addItemComment = (id: string, text: string, toCustomer = false) =>
  apiClient.post<SupportItemDetail>(`/support/items/${id}/comments`, { text, to_customer: toCustomer }).then((r) => r.data);
export function addItemFile(id: string, file: File) {
  const form = new FormData();
  form.append("file", file);
  return apiClient.post<SupportItemDetail>(`/support/items/${id}/files`, form, { timeout: 120000 }).then((r) => r.data);
}
export const fileUrl = (fileId: string) => `${apiClient.defaults.baseURL ?? ""}/support/items/files/${fileId}`;
export const chatItem = (messages: { role: "user" | "assistant"; content: string }[]) =>
  apiClient.post<ChatTurn>("/support/items/chat", { messages }, { timeout: 90000 }).then((r) => r.data);
export function voiceToText(blob: Blob, name: string) {
  const form = new FormData();
  form.append("file", blob, name);
  return apiClient.post<{ text: string }>("/support/items/chat/voice", form, { timeout: 180000 }).then((r) => r.data);
}

/** The Ticket dashboard (GET /support/items/dashboard): what to do first. */
export type DashboardWho = "me" | "all";
export interface TicketDashboard {
  who: DashboardWho;
  me: string;
  /** Not fixed after this many hours = late (the red age). */
  late_hours: number;
  totals: {
    open: number; in_progress: number; urgent: number; late: number; from_customer: number;
    raised_7d: number; fixed_7d: number;
  };
  /** Not started yet, in the order to take them. */
  do_first: SupportItem[];
  working: SupportItem[];
  people: { id: string; name: string; open: number; in_progress: number; urgent: number; late: number; fixed_7d: number }[];
  by_module: { name: string; count: number; late: number }[];
  trend: { date: string; raised: number; fixed: number }[];
  recent_fixed: SupportItem[];
}
/** who: "auto" = my own when I have something to do, else the whole team. */
export const ticketDashboard = (who: DashboardWho | "auto" = "auto") =>
  apiClient.get<TicketDashboard>("/support/items/dashboard", { params: { who } }).then((r) => r.data);
