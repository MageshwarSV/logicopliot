/** Tenant Admin > Live: today's shipments as they happen (refreshes every 30 seconds), and the TV
 *  screen links that show the same board on an office TV with no login (counts only). */
import { useEffect, useState } from "react";
import { Plus, Tv } from "lucide-react";
import { AppShell } from "../../components/AppShell";
import { Button } from "../../components/ui/Button";
import { SectionHeading } from "../../components/ui/SectionHeading";
import * as api from "../../api/liveDashboard";
import { apiError } from "../../api/onboardingTemplate";
import { formatDateTime } from "../../utils/dateTime";
import { LiveBoard } from "./LiveBoard";

export function LivePage() {
  const [d, setD] = useState<api.LiveData | null>(null);
  const [error, setError] = useState("");
  const [screens, setScreens] = useState<api.Screen[]>([]);
  const [fresh, setFresh] = useState<{ name: string; url: string } | null>(null);
  const [name, setName] = useState("Office TV");
  const load = () => api.getLive().then((x) => { setD(x); setError(""); }).catch((e) => setError(apiError(e, "Could not load today's numbers.")));
  const loadScreens = () => api.listScreens().then(setScreens).catch(() => undefined);
  useEffect(() => {
    void load(); void loadScreens();
    const t = window.setInterval(load, 30000);
    return () => window.clearInterval(t);
  }, []);
  const show = (s: api.Screen) => s.token && setFresh({ name: s.name, url: api.tvUrl(s.token) });
  const copy = (text: string) => { void navigator.clipboard?.writeText(text).catch(() => undefined); };
  return (
    <AppShell title="Live Job Monitoring" subtitle="Today's shipments as they happen - refreshes by itself every 30 seconds (India time).">
      {error && <p className="mb-3 text-sm text-rose-600">{error}</p>}
      {d ? <LiveBoard d={d} /> : !error && <p className="text-sm text-slate-500">Loading…</p>}
      {d && <p className="mt-2 text-xs text-slate-400">Updated {formatDateTime(d.updated_at)}</p>}

      <section className="mt-8 rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <SectionHeading icon={<Tv />} title="TV screens" className="mb-1" />
        <p className="mt-1 text-sm text-slate-500">Show this board on an office TV: open the screen link in the TV's browser and set it to full screen. The link needs no login, shows counts only (no client or staff names) and can be switched off or renewed at any time.</p>
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <input value={name} onChange={(e) => setName(e.target.value)} maxLength={100} aria-label="Screen name"
            className="rounded-lg border border-slate-200 px-3 py-2 text-sm focus:border-brand-500 focus:outline-none focus:ring-2 focus:ring-brand-500/30" />
          <Button onClick={async () => { try { const s = await api.addScreen(name); show(s); void loadScreens(); } catch (e) { setError(apiError(e, "Could not add the screen.")); } }}>
            <Plus className="h-4 w-4" /> Add a TV screen
          </Button>
        </div>
        {fresh && (
          <div className="mt-3 rounded-lg bg-amber-50 p-3 text-sm text-amber-900 dark:bg-amber-500/10 dark:text-amber-100">
            <p className="font-semibold">Screen link for {fresh.name} - copy it now, it is shown only once:</p>
            <div className="mt-2 flex flex-wrap items-center gap-2">
              <code className="min-w-0 flex-1 break-all rounded bg-white px-2 py-1 text-xs dark:bg-slate-900">{fresh.url}</code>
              <button type="button" className="rounded-lg border border-amber-300 px-2.5 py-1 text-xs font-semibold" onClick={() => copy(fresh.url)}>Copy</button>
              <a href={fresh.url} target="_blank" rel="noreferrer" className="rounded-lg border border-amber-300 px-2.5 py-1 text-xs font-semibold">Open</a>
            </div>
          </div>
        )}
        {screens.length > 0 && (
          <ul className="mt-3 divide-y divide-slate-100 text-sm dark:divide-slate-800">
            {screens.map((s) => (
              <li key={s.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 py-2">
                <span className="font-medium">{s.name}</span>
                <span className={`rounded px-1.5 py-0.5 text-[11px] font-semibold ${s.enabled ? "bg-emerald-100 text-emerald-800" : "bg-slate-200 text-slate-600"}`}>{s.enabled ? "on" : "off"}</span>
                <span className="text-xs text-slate-500">{s.last_used_at ? `last shown ${formatDateTime(s.last_used_at)}` : "not opened yet"}</span>
                <span className="ml-auto flex gap-2">
                  <button type="button" className="text-xs font-semibold text-brand-700 hover:underline"
                    onClick={async () => { const r = await api.renewScreen(s.id); show(r); void loadScreens(); }}>New link</button>
                  <button type="button" className="text-xs font-semibold text-slate-600 hover:underline"
                    onClick={async () => { await api.setScreen(s.id, !s.enabled); void loadScreens(); }}>{s.enabled ? "Switch off" : "Switch on"}</button>
                  <button type="button" className="text-xs font-semibold text-rose-600 hover:underline"
                    onClick={async () => { await api.deleteScreen(s.id); void loadScreens(); }}>Remove</button>
                </span>
              </li>))}
          </ul>
        )}
      </section>
    </AppShell>
  );
}
