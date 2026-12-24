/** Tickets - small shared bits (status / priority / type labels in the fixed tones). */
import { Pill, type Tone } from "../../../components/ui/StatusBadge";
import {
  KIND_LABEL, PRIORITY_LABEL, STATUS_LABEL, type ItemKind, type ItemPriority, type ItemStatus,
} from "../../../api/supportItems";

const STATUS_TONE: Record<ItemStatus, Tone> = { open: "amber", in_progress: "brand", fixed: "emerald" };
const PRIORITY_TONE: Record<ItemPriority, Tone> = {
  blocker: "rose", critical: "rose", high: "accent", medium: "slate", low: "slate",
};

export function StatusPill({ status }: { status: ItemStatus }) {
  return <Pill tone={STATUS_TONE[status]}>{STATUS_LABEL[status]}</Pill>;
}

export function PriorityPill({ priority }: { priority: ItemPriority }) {
  return <Pill tone={PRIORITY_TONE[priority]}>{PRIORITY_LABEL[priority]}</Pill>;
}

export function KindPill({ kind }: { kind: ItemKind }) {
  return <Pill tone={kind === "defect" ? "rose" : "violet"}>{KIND_LABEL[kind]}</Pill>;
}

/** Raised by the customer in the Cargora AI app (they see our replies on it). */
export function FromCustomerPill() {
  return <Pill tone="accent">From customer</Pill>;
}

export function ArchivedPill() {
  return <Pill tone="slate">Archived</Pill>;
}

/** 3 h, 2 days - whole units, so "2 days" means two full days have passed. */
export function spanText(from: string, to?: string | null): string {
  const min = Math.max(0, Math.floor(((to ? new Date(to) : new Date()).getTime() - new Date(from).getTime()) / 60000));
  if (min < 60) return `${min} min`;
  if (min < 24 * 60) return `${Math.floor(min / 60)} h`;
  const d = Math.floor(min / 1440);
  return `${d} day${d === 1 ? "" : "s"}`;
}

/** How long a ticket has been waiting: orange after 1 day, red after 2 days. Fixed: how long it took. */
export function AgePill({ item }: { item: { created_at: string; fixed_at: string | null; status: ItemStatus } }) {
  if (item.status === "fixed") return item.fixed_at ? <Pill tone="emerald">Fixed in {spanText(item.created_at, item.fixed_at)}</Pill> : <>—</>;
  const hours = (Date.now() - new Date(item.created_at).getTime()) / 3600000;
  return <Pill tone={hours >= 48 ? "rose" : hours >= 24 ? "accent" : "slate"}>{spanText(item.created_at)}</Pill>;
}

export const cameFrom = (source: string) => (source === "whatsapp" ? "WhatsApp" : "Others");

/** Files a browser can show as a picture. */
export const isPhoto = (contentType: string) => ["image/jpeg", "image/png", "image/webp", "image/gif"].includes(contentType);

export function when(iso: string | null): string {
  if (!iso) return "—";
  return new Date(iso).toLocaleString("en-IN", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" });
}

export function errorText(err: unknown, fallback: string): string {
  const e = err as { response?: { data?: { detail?: unknown } } };
  const d = e?.response?.data?.detail;
  return typeof d === "string" ? d : fallback;
}
