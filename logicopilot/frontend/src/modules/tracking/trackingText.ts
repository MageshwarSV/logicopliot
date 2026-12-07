import type { Tone } from "../../components/ui/StatusBadge";

/** Screen words for the tracking stages and events (the module's own vocabulary, not template labels). */
export const STAGE: Record<string, { label: string; tone: Tone }> = {
  NEW: { label: "Waiting for IGM", tone: "amber" },
  WAIT_IGM: { label: "Waiting for IGM", tone: "amber" },
  WAIT_INWARD: { label: "IGM filed · waiting inward", tone: "brand" },
  WAIT_PORT_IN: { label: "Inward · waiting port in", tone: "brand" },
  WAIT_PORT_OUT: { label: "At the port", tone: "brand" },
  WAIT_CFS_IN: { label: "Left the port · waiting CFS", tone: "violet" },
  WAIT_CFS_OUT: { label: "At the CFS", tone: "violet" },
  DONE: { label: "Delivered", tone: "emerald" },
  STOPPED: { label: "Needs a look", tone: "rose" },
};

export const EVENT: Record<string, string> = {
  IGM: "IGM filed", INWARD: "Inward", PORT_IN: "Port in", PORT_OUT: "Port out", CFS_IN: "CFS in", CFS_OUT: "CFS out",
};

export const SITE: Record<string, string> = {
  icegate: "ICEGATE", ldb: "LDB", dpw: "DP World", citpl: "CITPL", adani_kattupalli: "Adani Kattupalli",
  adani_ennore: "Adani Ennore",
};

export const WRITEBACK: Record<string, string> = {
  igm_no: "IGM no.", igm_date: "IGM date", line_no: "Line no.", inward_date: "Inward date",
  be_no: "BE no. (read from the ERP)", be_date: "BE date (read from the ERP)",
};

export const FIELD: Record<string, string> = {
  mbl: "MBL", hbl: "HBL", containers: "Container numbers", container_types: "Container size / type", pod: "Port of discharge",
  vessel: "Vessel", voyage: "Voyage", eta: "ETA", mode: "Mode (air is left out)", be_no: "BE no.", be_date: "BE date",
};

/** Bill of Entry progress (T12, from the ERP's ICEGATE messages). */
export const BE: Record<string, { label: string; tone: Tone }> = {
  filed: { label: "BE filed", tone: "brand" },
  ack: { label: "BE no. received", tone: "brand" },
  assessed: { label: "Assessed", tone: "violet" },
  exam: { label: "Examination ordered", tone: "amber" },
  ooc: { label: "Out of charge", tone: "emerald" },
  gate_pass: { label: "Gate pass", tone: "emerald" },
  rejected: { label: "BE rejected", tone: "rose" },
  query: { label: "Customs query", tone: "rose" },
  amend_filed: { label: "Amendment filed", tone: "slate" },
  amend_ack: { label: "Amendment accepted", tone: "slate" },
};

const IST = "Asia/Kolkata";

/** A date (India time) as 26-Nov-2026, with the time when asked. */
export function fmtDate(v: string | null | undefined, time = false): string {
  if (!v) return "—";
  const d = new Date(v.endsWith("Z") || /[+-]\d\d:\d\d$/.test(v) ? v : `${v}Z`);
  if (Number.isNaN(d.getTime())) return "—";
  const day = d.toLocaleDateString("en-GB", { timeZone: IST, day: "2-digit", month: "short", year: "numeric" }).replace(/ /g, "-");
  return time ? `${day} ${d.toLocaleTimeString("en-GB", { timeZone: IST, hour: "2-digit", minute: "2-digit" })}` : day;
}
