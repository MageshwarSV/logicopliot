/** Container Tracking - the SaaS Admin's switch per customer (Tenants > Container tracking). The module
 *  lives in its own folder (modules/tracking) and uses only the shared design-system pieces, so it can
 *  be lifted out as its own product. */
import { useCallback, useEffect, useState } from "react";
import axios from "axios";
import * as api from "./api";
import type { BeReader, TrackingStatus } from "./api";
import { Card } from "../../components/ui/Card";
import { Pill } from "../../components/ui/StatusBadge";
import { Toggle } from "../../components/ui/Toggle";
import { TrackingHealthView } from "./TrackingHealth";
import { fmtDate } from "./trackingText";

function errText(e: unknown) {
  return axios.isAxiosError(e) && typeof e.response?.data?.detail === "string" ? e.response.data.detail : "Could not save. Try again.";
}

export function TrackingSettingsPanel({ tenantId }: { tenantId: string }) {
  const [s, setS] = useState<TrackingStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => api.getStatus(tenantId).then(setS).catch((e) => setError(errText(e))), [tenantId]);
  useEffect(() => { void load(); }, [load]);
  if (!s) return <Card className="p-6 text-sm text-slate-500">{error ?? "Loading…"}</Card>;
  return (
    <Card className="p-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h3 className="font-semibold text-slate-900">Container tracking for {s.tenant_name}</h3>
          <p className="mt-0.5 text-xs text-slate-500">
            India side: IGM number and date, inward, port in / out, CFS in / out with CFS code. Off by default.
          </p>
        </div>
        {s.ready
          ? <Toggle checked={s.enabled} disabled={busy} label="Container tracking on"
              onChange={() => { setBusy(true); setError(null); api.setEnabled(tenantId, !s.enabled).then(setS).catch((e) => setError(errText(e))).finally(() => setBusy(false)); }} />
          : <Pill tone="amber">Not set up on this server</Pill>}
      </div>
      {!s.ready && <p className="mt-3 text-sm text-amber-800">{s.not_ready_reason}</p>}
      {error && <p className="mt-3 text-sm text-rose-700">{error}</p>}
      {s.ready && s.enabled && <BeReaderSwitch tenantId={tenantId} />}
      {s.ready && s.enabled && <TrackingHealthView tenantId={tenantId} />}
    </Card>
  );
}

/** T12: BE status from the ERP - the spare read-only ERP login reads the ERP's list screens (Import Job list,
 *  ICEGATE Communicator) at 9, 11 ... 21 o'clock; it never opens a job. The server needs its own switch too. */
function BeReaderSwitch({ tenantId }: { tenantId: string }) {
  const [b, setB] = useState<BeReader | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { api.getBeReader(tenantId).then(setB).catch((e) => setError(errText(e))); }, [tenantId]);
  if (!b) return error ? <p className="mt-3 text-sm text-rose-700">{error}</p> : null;
  const res = b.last_result;
  return (
    <div className="mt-4 border-t border-slate-200 pt-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <p className="text-sm font-medium text-slate-900">BE status from the ERP</p>
          <p className="mt-0.5 text-xs text-slate-500">
            Reads the ERP&apos;s ICEGATE messages (filed, query, rejected, assessed, examination, out of charge) for the {b.branch} branch
            at 9, 11, 13, 15, 17, 19 and 21 o&apos;clock with the spare read-only login. Never opens a job.
          </p>
        </div>
        <Toggle checked={b.on} disabled={busy} label="BE status from the ERP on"
          onChange={() => { setBusy(true); setError(null); api.setBeReader(tenantId, !b.on, b.branch).then(setB).catch((e) => setError(errText(e))).finally(() => setBusy(false)); }} />
      </div>
      {b.on && (
        <p className="mt-2 text-xs text-slate-500">
          {b.last_run ? `Last read ${fmtDate(b.last_run, true)}` : "Not read yet"}
          {res && !res.error ? ` · ${res.messages ?? 0} messages, ${res.new_events ?? 0} new, ${res.status_changed ?? 0} job statuses updated` : ""}
        </p>
      )}
      {b.on && res?.error && <p className="mt-1 text-xs text-rose-700">Last try failed: {res.error}</p>}
      {error && <p className="mt-2 text-sm text-rose-700">{error}</p>}
    </div>
  );
}
