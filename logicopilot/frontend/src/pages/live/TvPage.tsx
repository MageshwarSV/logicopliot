/** /tv/<link>: the live dashboard on an office TV - no login, counts only, refreshes every 30
 *  seconds, keeps the last numbers when the connection drops, dark to suit a screen left on all day. */
import { useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import * as api from "../../api/liveDashboard";
import { LiveBoard } from "./LiveBoard";

export function TvPage() {
  const { token = "" } = useParams();
  const [d, setD] = useState<api.LiveData | null>(null);
  const [live, setLive] = useState(true);
  const [off, setOff] = useState("");
  const [clock, setClock] = useState(new Date());
  useEffect(() => {
    let alive = true;
    const load = () => api.getTv(token).then((x) => { if (alive) { setD(x); setLive(true); setOff(""); } })
      .catch((e) => { if (!alive) return; if (e?.response?.status === 404) setOff(String(e.response.data?.detail || "This screen link was switched off.")); else setLive(false); });
    void load();
    const t = window.setInterval(load, 30000);
    const c = window.setInterval(() => setClock(new Date()), 15000);
    let lock: { release?: () => void } | null = null;                 // keep the TV awake where the browser allows it
    (navigator as unknown as { wakeLock?: { request: (t: string) => Promise<{ release: () => void }> } }).wakeLock?.request("screen")
      .then((l) => { lock = l; }).catch(() => undefined);
    return () => { alive = false; window.clearInterval(t); window.clearInterval(c); lock?.release?.(); };
  }, [token]);
  return (
    <div className="min-h-screen bg-[#0b1020] px-[3vw] py-[2.5vh] text-white">
      <header className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <div className="text-2xl font-bold">{d?.company || "Cargora"}<span className="ml-3 text-lg font-medium text-indigo-200/80">{d?.screen}</span></div>
        <div className="flex items-center gap-5 text-xl">
          <span>{clock.toLocaleDateString("en-IN", { weekday: "short", day: "numeric", month: "short" })}</span>
          <span className="font-semibold tabular-nums">{clock.toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit" })}</span>
          <span className={`flex items-center gap-2 rounded-full px-3 py-1 text-sm font-semibold ${live ? "bg-emerald-500/15 text-emerald-300" : "bg-slate-500/20 text-slate-300"}`}>
            <i className={`h-2.5 w-2.5 rounded-full ${live ? "bg-emerald-400" : "bg-slate-400"}`} />{live ? "Live" : "Reconnecting…"}
          </span>
        </div>
      </header>
      {off ? <p className="mt-24 text-center text-2xl text-indigo-100">{off}</p>
        : d ? <LiveBoard d={d} tv /> : <p className="mt-24 text-center text-2xl text-indigo-100">Loading…</p>}
    </div>
  );
}
