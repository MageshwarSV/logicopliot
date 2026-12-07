/** Container Tracking - the SaaS Admin's switch per customer (Tenants > Container tracking). The module
 *  lives in its own folder (modules/tracking) and uses only the shared design-system pieces, so it can
 *  be lifted out as its own product. */
import { useCallback, useEffect, useState } from "react";
import axios from "axios";
import * as api from "./api";
import type { TrackingStatus } from "./api";
import { Card } from "../../components/ui/Card";
import { Pill } from "../../components/ui/StatusBadge";
import { Toggle } from "../../components/ui/Toggle";
import { TrackingHealthView } from "./TrackingHealth";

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
      {s.ready && s.enabled && <TrackingHealthView tenantId={tenantId} />}
    </Card>
  );
}
