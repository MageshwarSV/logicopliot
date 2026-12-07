/** Cargora ERP extension (Chrome on Live IMPEX) for one customer - SaaS Admin (Tenants > ERP
 *  extension, `canAllow`) and Tenant Admin. The switch (SaaS Admin, off by default), the browsers
 *  signed in (Revoke stops one at once) and today's learned saves. */
import { useCallback, useEffect, useState } from "react";
import axios from "axios";
import { Puzzle } from "lucide-react";
import * as api from "../api/erpExtension";
import type { ExtOverview } from "../api/erpExtension";
import { Button } from "./ui/Button";
import { Card } from "./ui/Card";
import { SectionHeading } from "./ui/SectionHeading";
import { Pill } from "./ui/StatusBadge";
import { Toggle } from "./ui/Toggle";
import { formatDateTime } from "../utils/dateTime";

function errText(e: unknown) {
  return axios.isAxiosError(e) && typeof e.response?.data?.detail === "string" ? e.response.data.detail : "Could not save. Try again.";
}

export function ErpExtensionPanel({ tenantId, canAllow }: { tenantId?: string; canAllow: boolean }) {
  const [d, setD] = useState<ExtOverview | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const load = useCallback(() => api.getOverview(tenantId).then(setD).catch((e) => setError(errText(e))), [tenantId]);
  useEffect(() => { void load(); }, [load]);

  async function act(key: string, fn: () => Promise<unknown>) {
    setBusy(key); setError(null);
    try { await fn(); await load(); } catch (e) { setError(errText(e)); } finally { setBusy(null); }
  }
  if (!d) return <Card className="p-6 text-sm text-slate-500">{error ?? "Loading…"}</Card>;
  return (
    <div className="space-y-4">
      {error && <p className="rounded-xl bg-rose-50 px-4 py-2.5 text-sm text-rose-700">{error}</p>}
      <Card className="p-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 className="font-semibold text-slate-900">Cargora ERP extension{canAllow ? ` for ${d.tenant_name}` : ""}</h3>
            <p className="mt-0.5 text-xs text-slate-500">
              Chrome extension on Live IMPEX: learns from every job saved there (the job form at Save only - never types,
              never saves, no other sites). Off by default; switching off stops every browser at once.
            </p>
          </div>
          {canAllow
            ? <Toggle checked={d.enabled} disabled={busy === "en"} label="Extension on" onChange={() => { void act("en", () => api.setEnabled(d.tenant_id, !d.enabled)); }} />
            : <Pill tone={d.enabled ? "emerald" : "slate"}>{d.enabled ? "On" : "Off"}</Pill>}
        </div>
        <div className="mt-4 grid grid-cols-3 gap-3 text-sm">
          <div className="rounded-xl bg-slate-50 p-3"><p className="text-xs text-slate-500">Saves learned today</p><p className="text-xl font-bold">{d.saves_today}</p></div>
          <div className="rounded-xl bg-slate-50 p-3"><p className="text-xs text-slate-500">Of them Cargora jobs</p><p className="text-xl font-bold">{d.cargora_jobs_today}</p></div>
          <div className="rounded-xl bg-slate-50 p-3"><p className="text-xs text-slate-500">Saves learned in all</p><p className="text-xl font-bold">{d.saves_total}</p></div>
        </div>
      </Card>
      <Card className="p-5">
        <SectionHeading icon={<Puzzle className="h-5 w-5" />} title={`Browsers signed in · ${d.devices.filter((x) => !x.revoked).length}`} />
        {d.devices.length === 0 ? <p className="py-3 text-sm text-slate-500">No browser has signed in yet.</p> : (
          <ul className="divide-y divide-slate-100">
            {d.devices.map((x) => (
              <li key={x.id} className="flex flex-wrap items-center justify-between gap-2 py-2.5 text-sm">
                <div>
                  <p className="font-medium text-slate-900">{x.user} <span className="font-normal text-slate-500">· {x.label} {x.version}</span></p>
                  <p className="text-xs text-slate-500">Last seen {x.last_seen_at ? formatDateTime(x.last_seen_at) : "never"}</p>
                </div>
                {x.revoked ? <Pill tone="slate">Stopped</Pill> : (
                  <Button variant="secondary" size="sm" isLoading={busy === x.id}
                    onClick={() => { if (window.confirm(`Stop ${x.user}'s browser?`)) void act(x.id, () => api.revokeDevice(x.id)); }}>Stop</Button>
                )}
              </li>
            ))}
          </ul>
        )}
      </Card>
    </div>
  );
}
