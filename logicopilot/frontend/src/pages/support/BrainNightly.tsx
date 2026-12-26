/** Cargora Brain - Team: the nightly download of the final Excel files, its hours and how the last night went. */
import { useEffect, useState } from "react";
import * as brainApi from "../../api/brain";
import type { BrainNightly as Nightly } from "../../api/brain";
import { Button } from "../../components/ui/Button";
import { Toggle } from "../../components/ui/Toggle";

const TIME = "rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-sm text-slate-900 outline-none focus:border-brand-500";

function lastNight(l: Nightly["last"]): string {
  if (!l) return "Not run yet.";
  const day = l.started_at ? new Date(l.started_at).toLocaleDateString("en-GB", { day: "2-digit", month: "short", timeZone: "Asia/Kolkata" }) : "";
  if (l.status === "running") return "Running now.";
  if (l.status === "failed") return `Last run ${day}: stopped early. It tries again the next night.`;
  return `Last run ${day}: ${l.saved} downloaded${l.left ? `, ${l.left} left for the next night` : ", nothing left"}.`;
}

export function BrainNightly({ tenant, value, onSaved }: { tenant: string; value: Nightly; onSaved: () => Promise<void> }) {
  const [from, setFrom] = useState(value.from);
  const [to, setTo] = useState(value.to);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => { setFrom(value.from); setTo(value.to); }, [value.from, value.to]);
  const save = async (on: boolean) => {
    if (!from || !to || from >= to) { setError("The end must be after the start."); return; }
    setBusy(true); setError("");
    try { await brainApi.saveNightly({ tenant_id: tenant, on, start: from, end: to }); await onSaved(); }
    catch { setError("Not saved. Please try again."); } finally { setBusy(false); }
  };
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-2 rounded-xl border border-slate-200 bg-white px-4 py-3 text-sm shadow-sm">
      <Toggle label="Download the final Excel files every night" checked={value.on} disabled={busy} onChange={() => save(!value.on)} />
      <span className="font-medium text-slate-900">Download the final Excel files every night</span>
      <span className="flex items-center gap-2 text-slate-600">
        <input type="time" aria-label="Starts at" className={TIME} value={from} onChange={(e) => setFrom(e.target.value)} />
        to
        <input type="time" aria-label="Ends at" className={TIME} value={to} onChange={(e) => setTo(e.target.value)} />
        {(from !== value.from || to !== value.to) && <Button size="sm" onClick={() => save(value.on)} disabled={busy}>Save</Button>}
      </span>
      <span className="text-slate-600">{error ? <span role="alert" className="text-red-700">{error}</span> : lastNight(value.last)}</span>
    </div>
  );
}
