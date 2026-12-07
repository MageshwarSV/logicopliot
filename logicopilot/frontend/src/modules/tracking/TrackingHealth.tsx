import { useEffect, useState } from "react";
import { Activity, AlertTriangle, CircleCheck } from "lucide-react";
import { DataTable, type Column } from "../../components/ui/DataTable";
import { Pill, type Tone } from "../../components/ui/StatusBadge";
import { SectionHeading } from "../../components/ui/SectionHeading";
import * as api from "./api";
import { SITE, fmtDate } from "./trackingText";

const STATE: Record<api.SiteHealth["state"], { label: string; tone: Tone }> = {
  ok: { label: "Answering", tone: "emerald" }, slow: { label: "Some errors", tone: "amber" },
  down: { label: "Not answering", tone: "rose" }, idle: { label: "No checks", tone: "slate" },
};
const SOURCE: Record<string, string> = {
  erp_register: "ERP job register", cargora: "Cargora jobs", extension: "ERP extension", manual: "Added by hand", upload: "Uploaded list",
};

/** The sites' last 24 hours and the worker keeping up (SaaS Admin panel, pilot). */
export function TrackingHealthView({ tenantId }: { tenantId: string }) {
  const [h, setH] = useState<api.TrackingHealth | null>(null);
  useEffect(() => { api.getHealth(tenantId).then(setH).catch(() => setH(null)); }, [tenantId]);
  if (!h) return null;
  const cols: Column<api.SiteHealth>[] = [
    { header: "Site", render: (r) => <span className="font-medium text-ink">{SITE[r.site] ?? r.site}</span> },
    { header: "State", render: (r) => <Pill tone={STATE[r.state].tone}>{STATE[r.state].label}</Pill> },
    { header: "Checks", render: (r) => r.checks.toLocaleString("en-IN") },
    { header: "Found", render: (r) => r.found.toLocaleString("en-IN") },
    { header: "Not yet", render: (r) => r.not_yet.toLocaleString("en-IN") },
    { header: "Errors", render: (r) => r.errors.toLocaleString("en-IN") },
    { header: "Avg time", render: (r) => (r.checks ? `${r.avg_seconds}s` : "—") },
    { header: "Last error", render: (r) => r.last_error
      ? <span className="text-xs text-slate-500" title={r.last_error}>{fmtDate(r.last_error_at, true)} · {r.last_error.slice(0, 60)}</span>
      : <span className="text-xs text-slate-500">—</span> },
  ];
  const c = h.customer;
  return (
    <div className="mt-5 flex flex-col gap-4">
      <SectionHeading icon={<Activity />} title="Sites, last 24 hours" className="mb-0"
        actions={<span className="text-xs text-slate-500">
          Last check {fmtDate(h.worker.last_check_at, true)} · {h.worker.active.toLocaleString("en-IN")} being tracked
          {h.worker.overdue ? ` · ${h.worker.overdue.toLocaleString("en-IN")} overdue` : ""}
        </span>} />
      <div className="overflow-hidden rounded-xl border border-slate-200">
        <DataTable columns={cols} rows={h.sites} keyFor={(r) => r.site} headClassName="bg-slate-50" />
      </div>
      {c && (
        <div className="grid gap-2 text-sm text-slate-700 md:grid-cols-2">
          <p><span className="font-medium text-ink">{c.shipments.toLocaleString("en-IN")}</span> shipments ·{" "}
            {Object.entries(c.by_source).map(([k, v]) => `${SOURCE[k] ?? k} ${v.toLocaleString("en-IN")}`).join(" · ") || "none yet"}</p>
          <p>Into the ERP: {Object.entries(c.writebacks).map(([k, v]) => `${k} ${v.toLocaleString("en-IN")}`).join(" · ") || "nothing yet"}</p>
          <p>No container no. yet: {c.without_container_no.toLocaleString("en-IN")} · no ERP job no.: {c.without_erp_job_no.toLocaleString("en-IN")}</p>
        </div>
      )}
    </div>
  );
}

/** One line for the customer's page top bar: are the sites answering? */
export function TrackingStatusLine() {
  const [h, setH] = useState<api.TrackingHealth | null>(null);
  useEffect(() => { api.getHealth().then(setH).catch(() => setH(null)); }, []);
  if (!h) return null;
  const down = h.sites.filter((x) => x.state === "down").map((x) => SITE[x.site] ?? x.site);
  return down.length ? (
    <span className="flex items-center gap-1.5 text-xs font-medium text-amber-700" title="Checks are retried by themselves">
      <AlertTriangle size={16} strokeWidth={1.75} /> {down.join(", ")} not answering
    </span>
  ) : (
    <span className="flex items-center gap-1.5 text-xs text-slate-500">
      <CircleCheck size={16} strokeWidth={1.75} className="text-emerald-600" /> Last check {fmtDate(h.worker.last_check_at, true)}
    </span>
  );
}
