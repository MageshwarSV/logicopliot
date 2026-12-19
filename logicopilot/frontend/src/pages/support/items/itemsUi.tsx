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

export function when(iso: string | null): string {
  if (!iso) return "—";
  return new Date(iso).toLocaleString("en-IN", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" });
}

export function errorText(err: unknown, fallback: string): string {
  const e = err as { response?: { data?: { detail?: unknown } } };
  const d = e?.response?.data?.detail;
  return typeof d === "string" ? d : fallback;
}
