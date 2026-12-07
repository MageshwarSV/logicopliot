import { useCallback, useEffect, useState, type ReactNode } from "react";
import axios from "axios";
import {
  AlertTriangle, Anchor, CircleCheck, CircleStop, Clock, Container, FileCheck, Plus, Search, Settings2, Ship, Upload,
  Warehouse,
} from "lucide-react";
import { AppShell } from "../../components/AppShell";
import { Button } from "../../components/ui/Button";
import { Card, StatCard } from "../../components/ui/Card";
import { DataTable, type Column } from "../../components/ui/DataTable";
import { EmptyState } from "../../components/ui/EmptyState";
import { FilterBar, FilterField } from "../../components/ui/FilterBar";
import { Pagination } from "../../components/ui/Pagination";
import { Pill } from "../../components/ui/StatusBadge";
import { Tabs } from "../../components/ui/Tabs";
import { Alert } from "../../components/ui/Alert";
import { useAuth } from "../../auth/useAuth";
import * as api from "./api";
import { AddShipmentModal, FieldLabelsModal, ShipmentDetailModal, UploadListModal } from "./TrackingModals";
import { STAGE, fmtDate } from "./trackingText";
import { TrackingStatusLine } from "./TrackingHealth";

const PAGE_SIZE = 50;
const GROUPS: { key: api.TrackingGroup; label: string; tone: "amber" | "brand" | "cyan" | "violet" | "emerald" | "rose" | "accent"; icon: ReactNode }[] = [
  { key: "igm", label: "Waiting for IGM", tone: "amber", icon: <Clock size={20} strokeWidth={1.75} /> },
  { key: "inward", label: "IGM filed", tone: "brand", icon: <FileCheck size={20} strokeWidth={1.75} /> },
  { key: "port", label: "At the port", tone: "cyan", icon: <Anchor size={20} strokeWidth={1.75} /> },
  { key: "cfs", label: "At the CFS", tone: "violet", icon: <Warehouse size={20} strokeWidth={1.75} /> },
  { key: "done", label: "Delivered", tone: "emerald", icon: <CircleCheck size={20} strokeWidth={1.75} /> },
  { key: "attention", label: "Needs a look", tone: "rose", icon: <AlertTriangle size={20} strokeWidth={1.75} /> },
];

/** Tenant Admin / Manager > Container Tracking: every Sea Import shipment followed from the IGM to the CFS
 *  (logicopilot/tracking). Shipments arrive by themselves from jobs, the ERP job register and the ERP
 *  extension; a person can add one or upload a list. */
export function TrackingPage() {
  const { user } = useAuth();
  const isAdmin = user?.role === "tenant_admin";
  const [status, setStatus] = useState<api.TrackingStatus | null>(null);
  const [group, setGroup] = useState<string>("");
  const [q, setQ] = useState("");
  const [applied, setApplied] = useState("");
  const [page, setPage] = useState(1);
  const [data, setData] = useState<api.ShipmentList | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [openId, setOpenId] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [labels, setLabels] = useState(false);

  useEffect(() => { api.getStatus().then(setStatus).catch(() => setStatus(null)); }, []);

  const load = useCallback(() => {
    setLoading(true);
    api.listShipments({ group: group || undefined, q: applied || undefined, page, page_size: PAGE_SIZE })
      .then((d) => { setData(d); setError(""); })
      .catch((e) => setError(axios.isAxiosError(e) ? e.response?.data?.detail ?? "Could not load." : "Could not load."))
      .finally(() => setLoading(false));
  }, [group, applied, page]);
  useEffect(() => { if (status?.enabled) load(); }, [status?.enabled, load]);

  const columns: Column<api.ShipmentRow>[] = [
    { header: "Job no.", render: (r) => (
      <div className="min-w-0">
        <p className="font-medium text-ink">{r.erp_job_no || "—"}</p>
        <p className="truncate text-xs text-slate-500">{r.party_name}</p>
      </div>
    ) },
    { header: "MBL / HBL", render: (r) => (
      <div className="text-xs">
        <p className="text-slate-700">{r.mbl_no || "—"}</p>
        {r.hbl_no && r.hbl_no !== r.mbl_no && <p className="text-slate-500">{r.hbl_no}</p>}
      </div>
    ) },
    { header: "Containers", render: (r) => r.containers.length === 0
      ? <span className="text-xs text-slate-500">Not known yet</span>
      : (
        <div className="text-xs text-slate-700">
          {r.containers.slice(0, 2).map((c) => <p key={c.container_no}>{c.container_no}{c.size_type ? ` · ${c.size_type}` : ""}</p>)}
          {r.containers.length > 2 && <p className="text-slate-500">+{r.containers.length - 2} more</p>}
        </div>
      ) },
    { header: "IGM", render: (r) => r.igm_no
      ? <div className="text-xs"><p className="text-slate-700">{r.igm_no}{r.line_no ? ` / ${r.line_no}` : ""}</p><p className="text-slate-500">{fmtDate(r.igm_date)}</p></div>
      : <span className="text-xs text-slate-500">{r.eta ? `ETA ${fmtDate(r.eta)}` : "—"}</span> },
    { header: "Where it is", render: (r) => r.group === "stopped"
      ? <Pill tone="slate">Not tracked</Pill>
      : <Pill tone={STAGE[r.stage]?.tone ?? "slate"}>{STAGE[r.stage]?.label ?? r.stage}</Pill> },
    { header: "Last checked", render: (r) => <span className="text-xs text-slate-500">{fmtDate(r.last_checked_at, true)}</span> },
  ];

  const tabs = [{ key: "", label: "All", count: data?.all }, ...GROUPS.map((g) => ({ key: g.key, label: g.label, count: data?.counts[g.key] })),
    { key: "stopped", label: "Not tracked", count: data?.counts.stopped }];

  const actions = status?.enabled ? (
    <>
      <TrackingStatusLine />
      {isAdmin && <Button variant="ghost" size="sm" onClick={() => setLabels(true)}><Settings2 size={16} /> Field labels</Button>}
      <Button variant="secondary" size="sm" onClick={() => setUploading(true)}><Upload size={16} /> Upload list</Button>
      <Button size="sm" onClick={() => setAdding(true)}><Plus size={16} /> Add shipment</Button>
    </>
  ) : undefined;

  return (
    <AppShell title="Container Tracking" subtitle="Sea Import shipments from the IGM to the CFS, checked by themselves." actions={actions}>
      {status && !status.enabled ? (
        <Card>
          <EmptyState icon={<Ship />} title="Container tracking is not switched on"
            text={status.ready ? "Ask Axiora support to switch it on for your company." : status.not_ready_reason} />
        </Card>
      ) : (
        <div className="flex flex-col gap-6">
          <FilterBar onReset={applied ? () => { setQ(""); setApplied(""); setPage(1); } : undefined}>
            <FilterField label="Search" width="w-80">
              <input value={q} onChange={(e) => setQ(e.target.value)}
                onKeyDown={(e) => { if (e.key === "Enter") { setApplied(q); setPage(1); } }}
                placeholder="Job no., MBL, HBL, container or IGM no."
                className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-900 outline-none focus:border-brand-500 focus:ring-2 focus:ring-brand-500/30" />
            </FilterField>
            <Button size="sm" onClick={() => { setApplied(q); setPage(1); }}><Search size={16} /> Search</Button>
          </FilterBar>

          <div className="grid grid-cols-2 gap-4 md:grid-cols-3 xl:grid-cols-6">
            {GROUPS.map((g) => (
              <StatCard key={g.key} tinted tone={g.tone} icon={g.icon} label={g.label}
                value={(data?.counts[g.key] ?? 0).toLocaleString("en-IN")}
                active={group === g.key} onClick={() => { setGroup(group === g.key ? "" : g.key); setPage(1); }} />
            ))}
          </div>

          <Tabs items={tabs} value={group} onChange={(k) => { setGroup(k); setPage(1); }} />

          {error && <Alert>{error}</Alert>}

          <Card className="overflow-hidden">
            {data && data.all === 0 && !applied ? (
              <EmptyState icon={<Container />} title="No shipments yet"
                text="Sea Import jobs, the ERP job register and the ERP extension add shipments here by themselves. You can also add one, or upload a list."
                action={<Button size="sm" onClick={() => setAdding(true)}><Plus size={16} /> Add shipment</Button>} />
            ) : (
              <>
                <DataTable columns={columns} rows={data?.rows ?? []} keyFor={(r) => r.id} headClassName="bg-slate-50"
                  onRowClick={(r) => setOpenId(r.id)}
                  emptyMessage={loading ? "Loading…" : "No shipments match."} />
                {data && data.total > PAGE_SIZE && (
                  <div className="border-t border-slate-200 px-5 py-3">
                    <Pagination page={page} pageSize={PAGE_SIZE} total={data.total} onPageChange={setPage} noun="shipments" />
                  </div>
                )}
              </>
            )}
          </Card>
          <p className="flex items-center gap-2 text-xs text-slate-500">
            <CircleStop size={16} strokeWidth={1.75} />
            ICEGATE from 5 days before the ETA (daily when there is no ETA), then the terminal and the CFS. No IGM after 45 days moves a shipment to “Needs a look”.
          </p>
        </div>
      )}

      {openId && <ShipmentDetailModal id={openId} onClose={() => setOpenId(null)} onChanged={load} />}
      {adding && <AddShipmentModal onClose={() => setAdding(false)} onSaved={() => { setAdding(false); load(); }} />}
      {uploading && <UploadListModal onClose={() => setUploading(false)} onDone={load} />}
      {labels && <FieldLabelsModal onClose={() => setLabels(false)} />}
    </AppShell>
  );
}
